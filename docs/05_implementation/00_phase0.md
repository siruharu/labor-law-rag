---
phase: 0
status: completed
---

# Phase 0 구현 기록

## 목적

애플리케이션을 실행하기 전에 설정, 상태 확인 API, 로컬 DB 네트워크, 테스트·CI 명령을 고정했다. 이후 단계는 이 계약 위에 DB 스키마와 RAG 기능을 추가한다.

## 구현 내용

- Pydantic Settings로 환경변수를 한 곳에서 읽고 길이·컨텍스트·provider 불변식을 검증한다.
- `/health`에서 DB, Ollama, 임베더 상태와 활성 모델 버전을 반환한다.
- 모든 HTTP 응답에 `X-Request-ID`를 추가하고 구조화 로그 포맷을 준비했다.
- PostgreSQL+pgvector를 `127.0.0.1`에만 노출하는 Compose 서비스를 추가했다.
- `make check`가 ruff, mypy, pytest를 같은 순서로 실행하도록 구성했다.
- `uvicorn`을 런타임 의존성에 추가하고, Compose 기본 PostgreSQL 비밀번호와 앱 기본 `DATABASE_URL`을 일치시켰다.

## 동작 원리

설정 객체가 생성될 때 잘못된 토큰 예산이나 외부 provider 설정을 즉시 거부한다. `/health`는 기능 요청과 분리된 진단 경로로 DB와 Ollama 연결 상태를 확인한다. Compose의 healthcheck는 PostgreSQL이 연결을 받을 준비가 되었는지를 `pg_isready`로 확인한다.

## 검증 결과

- `uv sync`: 성공
- `make check`: 성공
  - `ruff check .`: 통과
  - `mypy src`: 통과
  - `pytest`: 2 passed
- `make up`: 성공
  - `pgvector/pgvector:pg16` 이미지 pull 및 `labor-ai-db-1` 기동 성공
  - Compose healthcheck: `healthy`
  - `docker compose exec -T db pg_isready -U labor_ai -d labor_ai`: `accepting connections`
- `uv run uvicorn labor_ai.main:app`: 기동 성공 (`Application startup complete`)

테스트 환경의 `httpx.ASGITransport`가 최소 FastAPI 앱에서도 요청을 완료하지 못해 HTTP 클라이언트 기반 테스트는 계약 함수 테스트로 분리했다. 실제 HTTP 요청은 실행 세션 간 네트워크 네임스페이스가 분리되어 curl 검증을 완료하지 못했다.

pytest에서 현재 FastAPI/Starlette와 httpx 조합의 deprecation warning 1건이 발생하지만 테스트 결과에는 영향을 주지 않았다.
