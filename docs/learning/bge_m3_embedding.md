---
phase: 3
topic: BGE-M3 임베딩을 Ollama 로 서빙할 때 알아야 할 것
code_range: src/labor_ai/embedding/ollama_bge_m3.py, src/labor_ai/embedding/index_service.py, src/labor_ai/api/routes.py (/health)
related: docs/evaluation/bge_m3_ollama_2026-12-12.md, docs/review/2026-12-12_phase3_review.md, docs/ARCHITECTURE.md §11·§12
note: plan/04 의 atomic_model_swap.md 내용을 §3.4 에 통합
---

# BGE-M3 + Ollama 임베딩 — "모델 카드 숫자"와 "실제 서빙 동작"은 다르다

## 1. 기본 개념

- **BGE-M3** (BAAI): 다국어 임베딩 모델. dense·sparse·multi-vector 세 방식을 지원하지만 우리는 **dense 만** 쓴다. 문장 하나 → 실수 1024개.
- **Ollama**: 로컬 모델 서버. llama.cpp 기반으로 GGUF 모델을 띄우고 HTTP API 를 제공한다. 임베딩은 `POST /api/embed`.
- 로컬 확인값 (`ollama show bge-m3`): architecture bert, 566.70M parameters, context length 8192, embedding length 1024, F16.

## 2. 왜 이 조합인가

- 한국어 법령 문장을 다룰 수 있는 다국어 모델이 필요했다 (분석 02).
- 생성 모델(Qwen3)과 **같은 Ollama 서버**에 둬서 운영 대상을 하나로 줄인다. Python 프로세스에 PyTorch 를 올리지 않는다 (Python 은 토큰 수를 세는 tokenizer 만 쓴다).

## 3. 내부 동작 원리 — 실측으로 확인한 것

### 3.1 상한은 8192 가 아니었다
모델 컨텍스트는 8192 인데, 기본 설정에서 입력 하나의 실효 상한은 **2048 토큰**이었다. `num_ctx` 만 8192 로 올려도 그대로였고 `num_batch` 까지 올려야 늘었다. 관측상 상한 = `min(num_ctx, num_batch)` 이다 (공식 문서로는 확인 못 함, `docs/evaluation/bge_m3_ollama_2026-12-12.md §2`).

이유를 추정하면: BERT 계열 임베딩은 문장 전체를 한 번에 봐야 한다 (생성 모델처럼 토큰을 나눠 이어 처리할 수 없다). 그래서 한 입력이 한 배치(`num_batch`) 안에 들어가야 한다.

### 3.2 조용한 잘림
`truncate` 기본값이 `true` 라서 상한을 넘는 입력을 **오류 없이 잘라** 임베딩한다. 긴 조문의 뒷부분(예: 단서 조항)이 벡터에서 사라져도 아무도 모른다. 그래서 세 겹으로 막았다.
```python
# src/labor_ai/embedding/ollama_bge_m3.py (요약)
content_limit = settings.embedding_call_max_tokens - 2          # [CLS]/[SEP] 2개 예약
if any(count > content_limit for count in counts):
    raise EmbeddingTokenLimitError(...)                         # 1) 호출 전 실패
payload = {"model": ..., "input": texts,
           "truncate": False,                                   # 2) 서버도 거부
           "options": {"num_ctx": limit, "num_batch": limit}}   # 3) 상한을 우리 Config 로 고정
if body["prompt_eval_count"] != sum(counts): raise EmbeddingError(...)  # 4) tokenizer 불일치 감지
```
`prompt_eval_count` 에는 입력당 특수 토큰 2개가 포함된다. 실제 청크 277개 전부에서 HF tokenizer 개수와 Ollama 개수가 일치했다.

### 3.3 정규화·결정성
반환 벡터는 이미 L2 norm 1.0 이다. 그래서 cosine distance(`<=>`) 와 내적 순위가 같다. 같은 입력은 같은 벡터를 돌려준다. 코드에는 norm 검사를 남겨 두고 1이 아닐 때만 재정규화한다 (서버 동작이 바뀔 때의 방어).

### 3.4 모델 버전과 원자적 교체 (atomic model swap)
`model_version` 은 **무엇으로 만든 벡터인가**를 식별해야 한다.
```
ollama:bge-m3@790764642607 + tok:BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181
        └ Ollama 가중치 digest          └ 토큰 수 계산에 쓴 tokenizer revision
```
- 태그 `bge-m3:latest` 는 다시 pull 하면 다른 가중치가 될 수 있다. 이름이 `"bge-m3"` 뿐이면 바뀐 걸 모른다 (리뷰 P7).
- 교체 절차 (MF-03): 새 버전으로 `chunk_embedding(active=false)` 백필 → 한 트랜잭션에서 version 내 전부 비활성 → 새 버전만 활성. 옛 link 는 비활성으로 남아 롤백할 수 있다.
- `/health` 는 **색인과 같은 함수로** embedder 버전을 계산해 활성 색인 버전과 비교한다. 하드코딩 문자열을 쓰면 같은 모델인데도 "불일치"가 나고, 모델이 바뀌어도 감지하지 못한다 (리뷰 Q2).

### 3.5 배치와 GPU lock
- 한 version 의 청크 전부(277개)를 요청 1번으로 보내면 60초 timeout 이 났다. 16개씩 나누니 끝났다 (측정 §6·§7). 배치마다 진행 수치와 lease 를 갱신한다.
- 6 GB GPU 에서 임베딩과 생성이 동시에 올라가지 않도록 **프로세스 전역 lock** 하나를 쓴다. 1차 구현은 인스턴스마다 lock 을 새로 만들어서, 요청끼리 서로 막지 못했다 (P5).

## 4. 기존 백엔드 기술과의 차이

| 보통의 외부 API 호출 | 로컬 모델 서버 호출 |
|---|---|
| 입력이 크면 400 | 기본값이 **잘라서 200** — 성공처럼 보이는 데이터 손실 |
| 응답은 결정된 계약 | 응답 의미(정규화·차원)를 실측으로 확인 |
| 버전 = API 버전 | 버전 = **가중치 digest + tokenizer revision**. 같은 이름이 다른 모델일 수 있음 |
| 동시성은 서버 몫 | 6 GB VRAM 을 나눠 쓰므로 **클라이언트가 직렬화** |

## 5. 실제 코드 흐름

```
POST /index/build {version_id}
 └ IndexBuildService.build
    ├ chunk: Chunker → (provision_id, text) 로 기존 chunk 재사용 또는 생성
    ├ embed: 같은 model_version link 가 없는 chunk 만, EMBEDDING_BATCH_SIZE 씩
    │        OllamaBgeM3Embedder.embed (선측정 → GPU_LOCK → /api/embed → 검증)
    │        embedding + chunk_embedding(active=false), 배치마다 commit·lease 연장
    └ activate (한 트랜잭션):
         이번 결과에 없는 같은 version chunk·link·embedding 삭제
         version 내 link 전부 비활성 → 현재 model_version 만 활성
         index_state='ready'
    실패: job failed, 이전에 ready 였으면 ready 유지
```

## 6. 예상 면접 질문

**Q. 임베딩 입력이 모델 최대 길이를 넘으면?**
A. Ollama 는 기본으로 조용히 자릅니다. 저는 실측해 보고 세 겹으로 막았습니다. 호출 전에 같은 tokenizer 로 특수 토큰까지 세서 넘으면 실패, 요청에 `truncate:false`, 그리고 서버 상한을 Config 값으로 명시합니다. 응답의 처리 토큰 수가 제 계산과 다르면 그것도 실패시킵니다.

**Q. 모델 컨텍스트가 8192 인데 왜 2048 로 잡았나요?**
A. 서빙 설정상 실효 상한이 `num_batch` 기본값 2048 에 묶여 있는 걸 측정으로 확인했습니다. 상한은 Config 로 명시해서 보냅니다. 법령 조문은 대부분 수백 토큰이라 청크 상한은 512 로 두었습니다.

**Q. 임베딩 모델을 바꾸면 기존 색인은?**
A. 모델 버전에 가중치 digest 와 tokenizer revision 을 넣고, 새 버전 벡터를 비활성으로 채운 뒤 한 트랜잭션에서 활성 플래그를 뒤집습니다. 헬스체크가 질의 임베더 버전과 활성 색인 버전을 같은 함수로 계산해 비교하므로, 불일치하면 바로 보입니다.

**Q. 왜 Python 에서 sentence-transformers 를 안 썼나요?**
A. 생성 모델과 같은 Ollama 서버로 GPU 를 한 곳에서 관리하고, API 서버에 PyTorch 를 올리지 않으려고 했습니다. 대신 토큰 수가 서버와 같다는 것을 실측으로 확인하는 비용을 냈습니다.
