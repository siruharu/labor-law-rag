---
phase: 1
owner: codex
status: completed        # 2026-12-12 구현 완료, Claude 리뷰 조건부 통과 — Must-fix R1~R3 는 Phase 2 착수 전 처리 (docs/review/2026-12-12_phase1_review.md)
estimated: 1~1.5d
entry_criteria:
  - Phase 0 exit_criteria 전부 충족
  - ✅ Docker 환경에서 `make up` + `pg_isready` 통과 (Phase 0 이월 항목, 2026-12-12 확인)
exit_criteria:
  - `alembic upgrade head` 성공, `alembic downgrade -1` 성공
  - 제약 위반 insert 가 테스트에서 실패함을 확인
  - `chunk_embedding_cos_idx` (HNSW, cosine) 생성 성공
  - `document_version` exclusion constraint (시행 구간 겹침) 위반 테스트 통과
  - `chunk.version_id = provision.version_id` 불일치 insert 가 trigger/check 로 차단됨
touches:
  - migrations/**
  - src/labor_ai/db/models.py
  - src/labor_ai/db/repo.py
  - tests/db/test_models.py
  - tests/db/test_constraints.py
learning_notes:
  - docs/learning/pgvector_vs_relational.md
  - docs/learning/legal_versioning.md
  - docs/learning/embedding_version_swap.md
---

# Phase 1 — DB 스키마·마이그레이션

## 목적
법령 데이터를 **시간축이 있는 버전 모델** + **임베딩 모델 버전을 공존시킬 수 있는 링킹 구조** 로 저장한다 (MF-03, MF-04).

## 산출물
- Alembic 초기 마이그레이션: ARCHITECTURE §3 의 모든 테이블 + 모든 constraint.
    - `document_version` 에 raw/norm hash, index_state, **exclusion constraint** (gist, `daterange`).
    - `document_version.mst` (text NOT NULL, **UNIQUE 아님**) 추가 — 한 MST 가 여러 시행일 버전에 걸침 (2026-12-12 PoC, `ARCHITECTURE §3.1`). `legal_document.law_id` 는 법령ID.
    - **`chunk_embedding` 링킹 테이블** + `one_active_per_chunk` partial unique index.
    - `ingestion_job` 에 `kind, step, attempt, lease_until, idempotency_key` + 활성 unique constraint.
    - `answer_audit` 확장 필드.
- SQLAlchemy ORM 모델.
- `Repository` 추상 레이어 — **검색 SQL 은 Repository 밖(`retrieve/`)** 로 분리 (Codex §3.2 과설계 경고 반영).
- 제약 검증 테스트.

## 관련 요구사항
FR-ING-02 ~ FR-ING-08, FR-EMB-02, FR-EMB-04, FR-STATE-01, NFR-REP-01.

## 리스크
- PostgreSQL `btree_gist` extension 이 pgvector 이미지에 기본 포함되지 않을 수 있음 → 마이그레이션 첫 단계에서 `CREATE EXTENSION IF NOT EXISTS btree_gist, vector;`.
- 트리거 기반 `chunk.version_id = provision.version_id` 검증은 성능 부하가 있을 수 있으나 MVP 규모에서 무시 가능.
