---
phase: 1
status: completed
---

# Phase 1 구현 기록

## 수정 파일

- `pyproject.toml`
- `migrations/alembic.ini`
- `migrations/env.py`
- `migrations/versions/0001_initial.py`
- `migrations/versions/0002_nulls_not_distinct.py`
- `src/labor_ai/db/models.py`
- `src/labor_ai/db/repo.py`
- `tests/db/conftest.py`
- `tests/db/test_models.py`
- `tests/db/test_constraints.py`

## 구현 내용

- `source`, `legal_document`, `document_version`, `provision`, `chunk`, `embedding`, `chunk_embedding`, `ingestion_job`, `answer_audit` ORM 모델과 초기 Alembic 마이그레이션을 추가했다.
- PostgreSQL `btree_gist`, `vector` extension과 embedding HNSW cosine index를 생성한다.
- `document_version` 시행일 구간 overlap exclusion constraint를 추가했다.
- `chunk`의 `provision_id`와 `version_id`를 복합 FK로 묶어 서로 다른 버전 연결을 DB에서 차단한다.
- `chunk_embedding`의 chunk별 active partial unique index와 embedding model version 일치 trigger를 추가했다.
- 검색 SQL을 포함하지 않는 SQLAlchemy Repository 추상 레이어를 추가했다.
- 리뷰 Must-fix R1~R3를 후속 마이그레이션과 테스트 인프라에 반영했다.
  - `provision` 위치 유니크 제약을 `UNIQUE NULLS NOT DISTINCT`로 보강했다.
  - DB 테스트를 외부 트랜잭션에 결합해 테스트 내부 commit 이후에도 teardown rollback이 동작하도록 했다.
  - CI에 pgvector PostgreSQL 서비스와 `alembic upgrade head` 단계를 추가하고 DB 테스트 마커를 등록했다.

## 검증 결과

- `alembic upgrade head`: 성공
- `alembic downgrade -1`: 성공
- `alembic upgrade head` 재적용: 성공
- `make check`: 성공
  - `ruff check .`: 통과
  - `mypy src`: 통과 — 9 source files
  - `pytest`: 8 passed, warning 1건
- PostgreSQL 통합 테스트:
  - HNSW cosine index 생성 확인
  - 시행 구간 overlap insert 차단 확인
  - `chunk.version_id`와 `provision.version_id` 불일치 insert 차단 확인
  - chunk별 active embedding 중복 insert 차단 확인
- 리뷰 R1~R3 검증:
  - `paragraph_no IS NULL` 동일 위치 중복 insert 차단 확인
  - 테스트 전후 `source` 행 수가 4로 유지되어 테스트 데이터 누적 없음 확인
  - `downgrade -1 → upgrade head`에서 0002 마이그레이션 왕복 성공

