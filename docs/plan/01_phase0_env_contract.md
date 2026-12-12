---
phase: 0
owner: codex
status: completed        # 2026-12-12 사용자 완료 판정. `make up`/pg_isready 도 같은 날 Docker 설치 후 통과 (docs/evaluation/env_baseline_2026-12-12.md)
estimated: 0.5~1d
entry_criteria:
  - AGENTS.md, CLAUDE.md 머지됨
  - docs/REQUIREMENTS.md v1 머지됨
  - docs/ARCHITECTURE.md v1 머지됨
  - 사용자가 전체 Plan 승인
exit_criteria:
  - `make up` 성공, pg_isready 통과
  - `make check` (lint+typecheck+test) 통과
  - `GET /health` 응답 `{db,ollama,embedder,active_model_version,version}` 반환 (Codex §3.4 반영)
touches:
  - pyproject.toml
  - compose.yml
  - .env.example
  - Makefile
  - src/labor_ai/main.py
  - src/labor_ai/core/config.py
  - src/labor_ai/api/routes.py
  - tests/conftest.py
  - tests/test_health.py
  - .github/workflows/ci.yml
learning_notes:
  - docs/learning/fastapi_pydantic_settings.md
---

# Phase 0 — 환경·계약 고정

## 목적
요구사항·아키텍처가 코드로 번역되기 전에 실행 환경과 인터페이스 계약을 고정한다. 기능보다 먼저 "무엇을 성공으로 볼 것인가" 를 테스트로 박는다.

## 산출물
- `pyproject.toml`: FastAPI, SQLAlchemy 2.x, Alembic, httpx, pydantic-settings, pgvector-python, pytest, ruff, mypy, numpy, **transformers** (BGE-M3 tokenizer 용 — 임베딩 호출은 Ollama 로 하되 토큰 선 측정만 Python 에서).  
  **FlagEmbedding / sentence-transformers 제거** — 임베더가 Ollama HTTP 경로로 변경됨 (`docs/evaluation/env_baseline_2026-12-12.md`).
- `compose.yml`: `pgvector/pgvector:pg16` + healthcheck + volume + 포트 127.0.0.1 바인딩 (NFR-SEC/§3.4).
- `.env.example`: `DATABASE_URL`, `OC`, `OLLAMA_URL=http://127.0.0.1:11434`, `OLLAMA_LLM_MODEL=qwen3:4b-instruct`, `OLLAMA_EMBED_MODEL=bge-m3`, `LLM_PROVIDER=ollama`, `ANTHROPIC_API_KEY`, `ALLOW_EXTERNAL_LLM=false`, `SIMILARITY_THRESHOLD` (default null), `AUDIT_RETENTION_DAYS=90`, `BIND_HOST=127.0.0.1`, `LLM_NUM_CTX=4096`.
- `src/labor_ai/core/config.py`: Pydantic Settings + **Config 불변식 assert** (ARCHITECTURE §11).
- `src/labor_ai/main.py`, `/health` 라우트 (`active_model_version` 포함).
- `Makefile`: `install`, `dev`, `test`, `check`, `up`, `down`.
- CI workflow (ruff + mypy + pytest).

## 관련 요구사항
FR-API-01, FR-API-06, NFR-OBS-01, NFR-SEC-01, **NFR-CONF-01**, **NFR-CONF-02**.

## 리스크
- pgvector 이미지 태그(`pgvector/pgvector:pg16`) 가 v1.0.0 과 호환되는지 **실행 전 Docker Hub 에서 재확인** 필요.
- 컨테이너→호스트 Ollama (`host.docker.internal` / host-gateway) 접근은 **아직 검증되지 않음** (`docs/evaluation/env_baseline_2026-12-12.md §2`). Phase 0 의 `/health` 가 호스트 실행 환경에서 Ollama 를 reach 하는 테스트만 포함하고, 컨테이너 경로는 Phase 7 에서 확정.
