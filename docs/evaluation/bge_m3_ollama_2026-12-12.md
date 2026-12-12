---
type: measurement
date: 2026-12-12
measured_by: Claude (사용자 환경에서 직접 호출)
environment:
  hardware: GTX 1660 SUPER 6 GB (compute 7.5), WSL2 (Ubuntu)
  ollama: 0.40.22 (WSL 안에서 `ollama serve`)
  model: bge-m3:latest (id 790764642607) — `ollama show`: architecture bert, parameters 566.70M, context length 8192, embedding length 1024, quantization F16
endpoint: POST http://127.0.0.1:11434/api/embed
---

# BGE-M3 (Ollama) 임베딩 동작 실측

Phase 3 Embedder 설계 전제를 확인하려고 측정했다. 지연·검색 품질은 이번 측정 범위가 아니다.

## 1. 응답 형태

| 항목 | 결과 |
|---|---|
| 응답 키 | `model`, `embeddings`, `total_duration`, `load_duration`, `prompt_eval_count` |
| 차원 | **1024** (3개 입력 모두) |
| L2 norm | **1.000000** (3개 모두) → **Ollama 가 이미 정규화해서 반환**. 클라이언트 재정규화는 불필요하지만, 방어적으로 norm 검사는 유지 권장 |
| 결정성 | 같은 입력 2회 → 벡터 완전 일치 |
| 배치 | `input` 배열 3개 → `embeddings` 3개, `prompt_eval_count` = 단건 합 (23+19+17=59) |
| 특수 토큰 | `prompt_eval_count` 에 **입력당 2개**(시작·끝 토큰으로 추정) 포함. "근로자 " ×n → 2n+2 |
| 의미 확인 (참고) | cos(조문, 관련 질문) 0.7606 / cos(조문, 무관 문장) 0.4104 — 문장 3개짜리 sanity check 이며 검색 품질 지표가 아님 |

## 2. 입력 길이 상한 — 핵심 결과

| 요청 | 입력 토큰 (prompt_eval_count 기준) | 결과 |
|---|---|---|
| `truncate:false`, options 없음 | 2048 | 200 |
| `truncate:false`, options 없음 | 2049 이상 | **413/400** `{"error":"the input length exceeds the context length"}` |
| `truncate` 생략 (기본 true), 약 3000 토큰 이상 입력 | — | **200, `prompt_eval_count`=2048 → 오류 없이 잘림** |
| `truncate:false`, `options.num_ctx=8192` | 2049 이상 | **413** — `num_ctx` 만 올려서는 상한이 그대로 |
| `truncate:false`, `options={num_ctx:8192, num_batch:8192}` | 3002 / 6002 / 8002 | 200 / 200 / 200 |
| `truncate:false`, `options={num_ctx:8192, num_batch:4096}` | 3002 / 6002 | 200 / **413** |

**해석 (실측 기반, 공식 문서로는 확인 못 함)**: 입력 하나의 실효 상한 = `min(num_ctx, num_batch)` 로 관측된다. `num_batch` 기본값이 2048 이라 기본 설정에서는 **모델 컨텍스트 8192 와 무관하게 2048 토큰(특수 토큰 포함)** 이 상한이다.

설계 영향:
1. `truncate:false` 를 빼면 긴 청크가 2048 에서 **조용히 잘린다** (NFR-CONF-02 위반). 반드시 명시.
2. 상한이 Ollama 기본값에 묶이지 않도록 Embedder 는 **`options.num_ctx`·`options.num_batch` 를 우리 Config(`EMBEDDING_CALL_MAX_TOKENS`) 값으로 명시**해서 보낸다.
3. 토큰 예산은 **특수 토큰 포함**으로 계산한다. 본문 2048 토큰 청크 = 2050 → 기본 설정에서 실패.

## 3. GPU 메모리 (참고 — 프로세스별 값 아님)

| 시점 | `nvidia-smi` memory.used (전체) | `ollama ps` |
|---|---|---|
| Ollama 서버 미실행 (같은 날 앞선 확인) | 3330 MiB | — |
| bge-m3 적재, 기본 context | 3214 MiB | SIZE 689 MB, 100% GPU, CONTEXT 4096 |
| bge-m3, num_ctx 8192 | 4025 MiB | CONTEXT 8192 |
| bge-m3, num_ctx 8192 + num_batch 8192 | 4165 MiB | SIZE 789 MB |

- `memory.used` 는 **GPU 전체**(Windows 데스크톱 등 다른 사용 포함) 값이라 시점마다 다른 프로세스 영향이 섞인다. 모델 단독 점유로 읽으면 안 된다.
- `env_baseline_2026-12-12.md` 의 "생성 단독 4130 MiB" 도 같은 전체 값이다. Ollama 미실행 상태에서 이미 약 3.3 GB 가 사용 중이었음을 감안하면, **임베딩·생성 동시 적재 여유는 이 수치보다 작을 수 있다**. 순차 처리(gpu_lock) 결정은 유지하고, Phase 3 에서 `ollama ps` SIZE 기준으로 다시 측정한다.

## 4. 기타 관찰

- 설치된 생성 모델 태그는 `qwen3:4b-instruct` (2.5 GB). CLAUDE.md §6·`project_tech_stack` 의 확정값은 `qwen3:4b`. Phase 5 전에 어느 태그로 고정할지 결정 필요.

## 5. 재현 방법

```bash
curl -s http://127.0.0.1:11434/api/embed -d '{"model":"bge-m3","input":["..."],"truncate":false}'
curl -s http://127.0.0.1:11434/api/embed -d '{"model":"bge-m3","input":"<긴 입력>","truncate":false,"options":{"num_ctx":8192,"num_batch":8192}}'
ollama ps; nvidia-smi --query-gpu=memory.used,memory.total --format=csv
```

## 6. Phase 3 1차 구현 실측 (2026-12-12, Claude)

대상: 근로기준법 version 140 (`[2026-12-10, 2027-06-10)`, provision 277). 환경은 위와 동일, `Settings` 기본값 (split 400 / chunk 512 / call 2048).

| 항목 | 결과 |
|---|---|
| 청크 토큰 (특수 토큰 포함) | min 11 / median 64 / max 387 — 근로기준법 두 버전 모두 split 임계치(400) 초과 조문 **0개** |
| HF tokenizer (`BAAI/bge-m3`) vs Ollama `prompt_eval_count` | 277 청크 전부 **일치** (불일치 0) |
| HF tokenizer 로드 시간 | 7.4 s (1회, 캐시 있는 상태) |
| 277 청크를 **1 요청**으로 `/api/embed` | 60 s httpx timeout 으로 **실패** |
| 16개씩 18 요청 (DB 쓰기 없음) | 총 78.4 s, 요청당 1.6–6.1 s |
| `IndexBuildService.build(140)` (timeout 900 s 로 올림) | done, 80.1 s, chunk 277 / embedding 277 / 활성 link 277 |

1회 측정이며 지연은 GPU 상태·다른 프로세스에 따라 달라진다. 설계 판단(배치 분할 필요)의 근거로만 쓴다.

## 7. Phase 3 재작업 후 실측 (2026-12-12, Claude)

`EMBEDDING_BATCH_SIZE=16`, `EMBEDDING_TIMEOUT_SECONDS=60`, model_version `ollama:bge-m3@790764642607+tok:BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181`.

| 작업 | 결과 |
|---|---|
| `build(140)` (277 chunk 신규 임베딩) | done, 64.2 s |
| `build(141)` (286 chunk) | done, 60.6 s |
| `build(140)` 재실행 | done, 1.8 s, 신규 임베딩 0 |

1회 측정. 같은 날 §6 의 1차 구현 측정(80.1 s)과 조건이 달라 비교 지표로 쓰지 않는다.

## 8. LLM(Qwen) 토큰 수 vs BGE 토큰 수 (2026-12-12, Claude)

목적: context packing 예산이 어느 tokenizer 기준이어야 하는지 판단.

- 방법: 근로기준법 v140 청크 40개 (토큰 상위 10, 중간 20, 하위 10) 를 `qwen3:4b-instruct` `/api/generate` (`raw:true`, `num_predict:1`, `num_ctx:4096`) 로 보내 `prompt_eval_count` 를 읽고, 저장된 `chunk.token_count` (BGE-M3, 특수 토큰 포함) 와 비교.
- 결과: **qwen/bge 비율 min 1.06 / median 1.29 / max 1.47** (최악: bge 17 → qwen 25). 40개 소요 56 s.
- 관찰: 같은 날 첫 qwen 요청(bge-m3 적재 직후)은 300 s timeout, 이후 단건 요청은 적재 포함 3.6 s. 모델 전환 첫 요청이 길어질 수 있다 — Phase 5 timeout·gpu_lock 설계에 반영 필요. `ollama ps`: qwen3:4b-instruct SIZE 3.2 GB, CONTEXT 4096, 100% GPU.

해석: BGE 토큰으로 LLM 예산을 잡으면 이 샘플 기준 최대 약 1.47배를 과소평가한다. LLM 컨텍스트 예산은 **LLM tokenizer 기준**으로 계산해야 한다. 표본 40개·1회 측정이므로 비율을 상수로 쓰지 말 것.
