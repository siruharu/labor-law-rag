---
phase: 3
owner: codex
status: completed        # 2026-12-12 리뷰 통과 (docs/review/2026-12-12_phase3_review.md §7). 이월 T1·T2·R7b → Phase 4
estimated: 1~1.5d
entry_criteria:
  - Phase 2 exit_criteria 전부 충족
exit_criteria:
  - `POST /index/build {"version_id":N}` 로 `chunk` + `embedding` + `chunk_embedding(active=true)` 생성
  - 완료 후 `document_version.index_state = 'ready'`
  - 질의 임베더 model_version 과 활성 색인 model_version 이 `/health` 에서 일치 확인
  - `CHUNK_INPUT_MAX_TOKENS` 초과 조문이 서브청크로 분할됐는지 샘플 검증
  - 임베더 호출 시 **입력 토큰 수 상한 초과 시 명시 실패** (Codex §3.3, NFR-CONF-02)
  - Embedder 요청 본문에 `truncate: false` 와 `options.num_ctx`·`options.num_batch` (= `EMBEDDING_CALL_MAX_TOKENS`) 가 항상 포함됨을 MockTransport 테스트로 고정 (`docs/evaluation/bge_m3_ollama_2026-12-12.md`)
  - 청크 토큰 수는 특수 토큰 포함으로 계산 — 경계 테스트: 본문 토큰 `EMBEDDING_CALL_MAX_TOKENS - 2` 는 통과, `-1` 은 호출 전 실패
  - `config.py` 토큰 기본값을 ARCHITECTURE §11 과 일치 (현재 코드: split 1024 / chunk 2048 / call 4096, 문서: 400 / 512 / 2048)
  - GPU 사용 시 `gpu_lock` 이 테스트에서 두 번째 호출을 블록함
touches:
  - src/labor_ai/ingest/chunker.py
  - src/labor_ai/embedding/**
  - src/labor_ai/api/routes.py (append /index/build)
  - tests/ingest/test_chunker.py
  - tests/embedding/test_bge_m3.py
learning_notes:
  - docs/learning/bge_m3_embedding.md
  - docs/learning/article_chunking.md
  - docs/learning/atomic_model_swap.md
---

# Phase 3 — Index Build (Chunking + 임베딩 + 활성화)

## 목적
Phase 2 가 저장한 조문을 검색 가능한 청크로 만들고, **활성 임베딩 모델** 로 임베딩을 저장한다. 모델 교체 시 원자적 swap 이 가능한 구조 (MF-03).

## 산출물
- `Chunker` — 조문 단위 + 긴 조문 서브 분할 + 부모 헤더 재삽입. 토큰 수는 **Python-side BGE-M3 tokenizer** (transformers) 로 선 측정.
- `Embedder` — **Ollama `POST /api/embed` HTTP 클라이언트** (model=`bge-m3`, `input` 은 배열 배치 가능). **반드시 `truncate=false`** — 기본값 `true` 는 컨텍스트 초과 입력을 오류 없이 자른다 ([Ollama API: embed](https://docs.ollama.com/api/embed), 2026-12-12 확인). `/api/embeddings` 는 구 엔드포인트라 쓰지 않는다. 응답 `prompt_eval_count` 를 로컬 tokenizer 토큰 수와 대조. 정규화 여부·차원은 문서에 없음 → 응답 벡터 norm·차원 측정 후 비정규화시 클라이언트 정규화. GPU 자체 fallback 은 Ollama 에 위임, 호출 레벨에서는 네트워크·토큰 초과·500 을 서로 다른 오류로 분리.
- 배치 임베딩 + `embedding` + `chunk_embedding(active=false)` upsert.
- `activate` 단계: 단일 트랜잭션으로 `active` flip + `index_state='ready'`.
- Config 불변식 테스트 (`CHUNK_SPLIT_THRESHOLD < CHUNK_INPUT_MAX_TOKENS <= EMBEDDING_CALL_MAX_TOKENS`).
- GPU 동시성 lock 테스트: Embedder 호출 중에 LLMProvider 호출이 `gpu_lock` 에 블록됨 (측정 근거: 생성 단독 4.1 GB / 6 GB VRAM — `docs/evaluation/env_baseline_2026-12-12.md`).

## 추가 측정 (`docs/evaluation/` 에 커밋)
- `bge-m3` 응답 차원 수 (1024 가정 검증), norm 평균·분산.
- 임베딩 배치 1·8·32 각각의 지연·VRAM 피크.
- 임베딩 → 생성 전환 시 Ollama 모델 교체 비용 (`OLLAMA_KEEP_ALIVE` 조정 전/후).

## 관련 요구사항
FR-CHK-01/02/03, FR-EMB-01/02/03/04/05, FR-CONF-01, FR-STATE-01, NFR-GPU-01, NFR-CONF-01/02.

## 리스크
- GTX 1660 SUPER (6GB) 에서 BGE-M3 를 Ollama 가 적재할 때의 VRAM 피크는 미측정. 생성과 동시 적재가 OOM 을 유발하면 `gpu_lock` + Ollama `OLLAMA_KEEP_ALIVE` 튜닝으로 대응. 실측 시간은 `docs/evaluation/` 에 기록.
- ~~`FlagEmbedding` vs `sentence-transformers`~~ — 임베딩은 Ollama 로 고정 (위 Embedder). Python 쪽은 **토큰 수 측정용 tokenizer 만** 쓴다 (`tokenizers` 또는 `transformers` 의 BGE-M3 tokenizer, revision 고정). Ollama GGUF 의 tokenizer 와 개수가 다를 수 있으므로 샘플에서 `prompt_eval_count` 와 대조해 `docs/evaluation/` 에 기록하고, 차이가 있으면 상한에 여유분을 둔다.
- Ollama 서버·모델 준비는 사용자 환경 작업: 2026-12-12 기준 Ollama 클라이언트 0.40.22 설치, **서버 미실행**, `bge-m3` 미확인. Phase 3 통합 테스트 전 `ollama serve` + `ollama pull bge-m3` 필요 (`bge-m3` 라이브러리 페이지: 567m, 8K context — [ollama.com/library/bge-m3](https://ollama.com/library/bge-m3)). 단위 테스트는 Ollama 없이 MockTransport 로 동작해야 한다 (CLAUDE.md §5).

## Phase 2 이월 항목 (같은 PR 에 포함)
출처: `docs/review/2026-12-12_phase2_review.md` §8.
- F1. `tests/fixtures/lawgokr/retirement_body.json` 을 실제 응답 제21조의2 원소 그대로 교체.
- F2. `body.json` 에 항 없는 조문 원문 1개 추가 (예: 근로기준법 제1조).
- R6. 미사용 `Repository` 추상화 정리. R7. compose·CI pgvector 이미지 버전 고정.
- 주의: Phase 2 파서 수정으로 같은 원문이라도 norm hash 가 달라지면 재수집이 `reparse required` 로 실패한다 (의도된 동작). 색인 전 버전 데이터는 현재 파서로 수집된 것이어야 한다.
