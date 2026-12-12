---
phase: 3
status: completed
---

# Phase 3 구현 기록

## 수정 파일

- `.env.example`
- `pyproject.toml`
- `src/labor_ai/api/routes.py`
- `src/labor_ai/core/config.py`
- `src/labor_ai/embedding/__init__.py`
- `src/labor_ai/embedding/index_service.py`
- `src/labor_ai/embedding/ollama_bge_m3.py`
- `src/labor_ai/ingest/chunker.py`
- `tests/embedding/**`
- `tests/ingest/test_chunker.py`
- `tests/fixtures/lawgokr/body.json`
- `tests/ingest/test_parser.py`
- `tests/ingest/test_service.py`
- `tests/test_health.py`
- `uv.lock`

## 구현 내용

- BGE-M3 Transformers tokenizer를 사용해 조문 헤더를 포함한 청크를 만들고, 긴 조문을 `CHUNK_INPUT_MAX_TOKENS` 기준으로 분할한다.
- 청크 분할 시 부모 조문 헤더를 각 서브청크에 재삽입하고, 특수 토큰 포함 토큰 수를 저장한다.
- Ollama `/api/embed` 클라이언트를 추가했다. 요청에 `truncate=false`, `num_ctx`, `num_batch`를 항상 포함한다.
- 임베딩 호출 전에 특수 토큰 2개를 예약해 입력 상한을 검사하고, 초과 시 HTTP 호출 없이 명시적 오류를 발생시킨다.
- 1024차원 벡터를 검증하고 비정규화 응답은 클라이언트에서 L2 정규화한다.
- GPU 호출 lock, 네트워크 오류, 토큰 상한 오류를 분리했다.
- `IndexBuildService`가 chunk → embed → activate 단계를 수행하고, 완료 시 `document_version.index_state=ready`와 활성 `chunk_embedding`을 만든다.
- 실패한 색인 job은 `failed` 상태와 오류를 기록하고 버전 상태도 `failed`로 남긴다.
- `POST /index/build` 엔드포인트를 추가했다.
- 배치 크기·HTTP timeout 설정을 추가하고, 배치마다 job 진행 수치와 lease를 갱신한다.
- 같은 모델의 기존 `chunk_embedding`은 재사용해 재색인 시 중복 임베딩을 만들지 않으며, `ready` 버전의 재색인 실패는 기존 상태를 유지한다.
- 재청킹으로 남은 버전 내 stale chunk와 연결 임베딩은 활성화 단계에서 정리한다.
- 실제 LawGoKr 응답의 퇴직급여법 제21조의2 fixture로 교체했다.
- 사용되지 않는 generic `Repository` 추상화를 제거하고, PostgreSQL 이미지 digest를 고정했다.
- tokenizer 인스턴스는 모델·revision별로 앱 프로세스에서 캐시하고, index job 생성 경쟁 시 기존 active job으로 수렴한다.
- Ollama digest와 고정된 BGE-M3 tokenizer revision을 포함한 model version을 사용한다.
- `/health`에서 활성 색인 model version 집합과 질의 embedder version의 일치 여부를 반환한다.
- 조문 가지번호를 사람이 읽는 `제43조의2` 형식으로 청크 헤더에 기록한다.
- Phase 2 이월 F2 검증을 위해 항이 없는 제1조 fixture와 parser/service 회귀 검사를 추가했다.

## 검증 결과

- `ruff check --fix .`: 통과
- `mypy src`: 통과 — 18 source files
- `pytest -q`: 32 passed, warning 1건
- 실제 캐시된 BGE-M3 tokenizer로 합성 장문을 검증: 17개 청크, 최대 511 tokens, 가지번호 헤더 `제43조의2(...)` 보존.
- 실제 Ollama 검증 완료: `bge-m3:latest`, digest `790764642607...`, 1024차원.
  - version 140: `ready`, 277개 현재 chunk, 활성 link 277개.
  - version 141: `ready`, 286개 chunk, 활성 link 286개.
  - 동일 version 재색인: 두 버전 모두 `embeddings=0`으로 재계산 없이 완료.
  - 실제 `/health`: DB/Ollama `ok`, `model_version_match=true`.
