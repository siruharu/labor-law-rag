---
type: phase_review
phase: 1
date: 2026-12-12
author: Claude (Architect)
reviewee: Codex (Implementer)
target: docs/05_implementation/01_phase1.md, migrations/versions/0001_initial.py, src/labor_ai/db/**, tests/db/**
verdict: 통과 (2026-12-12 후속 검증 §7) — 초기 판정은 조건부 통과
---

# Phase 1 리뷰 — DB 스키마·마이그레이션

## 1. 재현 검증 (Claude 가 직접 실행)

| exit_criteria | 결과 | 방법 |
|---|---|---|
| `alembic upgrade head` / `downgrade -1` 성공 | ✅ | `uv run alembic -c migrations/alembic.ini downgrade -1` → public 테이블 1개(`alembic_version`)만 남음 → `upgrade head` 재적용 |
| 제약 위반 insert 가 테스트에서 실패 | ✅ | `make check` → ruff·mypy 통과, pytest 7 passed |
| `chunk_embedding_cos_idx` (HNSW, cosine) | ✅ | `test_vector_index_is_hnsw_cosine` |
| `document_version` 시행 구간 overlap 차단 | ✅ | `test_overlapping_document_versions_are_rejected` |
| `chunk.version_id = provision.version_id` 강제 | ✅ | 복합 FK `(provision_id, version_id) → provision(id, version_id)` — trigger 보다 단순하고 우회 불가. 좋은 선택 |

ARCHITECTURE §3.1 과의 일치도 높음 (`mst` 컬럼, 반개구간 exclusion, `one_active_per_chunk`, model_version 일치 trigger, 활성 job idempotency partial unique 모두 반영).

## 2. Must-fix (Phase 2 착수 전)

### R1. `provision` 유니크 제약이 `paragraph_no IS NULL` 중복을 막지 못함 — 설계 결함 (Claude 책임)
- 재현: 같은 `(version_id, article_no='1', paragraph_no=NULL)` 2행 insert → **둘 다 성공** (롤백 트랜잭션에서 확인).
- 원인: PostgreSQL 일반 UNIQUE 는 NULL 을 서로 다른 값으로 본다. ARCHITECTURE 의 정의를 그대로 옮긴 것이라 Codex 잘못이 아님. ARCHITECTURE §3.1 은 수정 완료.
- 영향: Phase 2 PoC 에서 근로기준법 조문 146개 중 항이 없는 조문이 다수 확인됨 (`analysis/01 §1.4.4`) → 재수집 시 provision 이 조용히 중복될 수 있음 (FR-ING-03 idempotency 위반).
- 조치: `0002` 마이그레이션에서 `uq_provision_location` 을 `UNIQUE NULLS NOT DISTINCT (version_id, article_no, paragraph_no)` 로 교체. 이 DB(PG 16.16)에서 구문 동작 확인함. 회귀 테스트 추가.

### R2. DB 테스트가 개발 DB 에 데이터를 커밋하고 정리하지 않음
- 재현: 테스트 전 `source` 6행 → downgrade/upgrade 후 `make check` 1회 + `pytest tests/db` 1회 → 4행. **실행마다 2행 누적.**
- 원인: `test_overlapping_*`, `test_chunk_version_mismatch_*` 가 `db_session.commit()` 호출. fixture 의 `rollback()` 은 커밋된 데이터를 되돌리지 못함.
- 영향: Phase 2 부터 개발 DB 에 실데이터가 들어가면 테스트 잔여물과 섞임. 고정 `law_id="law-test"` 와 새 source 조합이라 지금은 충돌하지 않지만 우연에 기대는 구조.
- 조치 (둘 다 권장):
  1. fixture 를 "외부 트랜잭션에 Session 합류" 패턴으로 변경 — connection 에서 `begin()` 후 `Session(bind=conn, join_transaction_mode="create_savepoint")`. 테스트 안의 `commit()` 은 savepoint 만 해제하고 바깥 트랜잭션은 teardown 에서 롤백. 참고: [SQLAlchemy 2.0 — Joining a Session into an External Transaction](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html#joining-a-session-into-an-external-transaction-such-as-for-test-suites)
  2. 테스트 전용 DB (`TEST_DATABASE_URL`, 예: `labor_ai_test`) 분리.

### R3. CI 에 PostgreSQL 이 없어 `tests/db` 가 push 즉시 실패할 것
- `.github/workflows/ci.yml` 은 `uv run pytest` 만 실행. DB 서비스도 `alembic upgrade head` 도 없음. → `tests/db/*` 는 연결 실패 예상 (로컬에서만 통과). **추론이며 CI 실행으로는 확인 못 함** (아직 push 전).
- CLAUDE.md §5 "GPU 없는 환경에서도 DB·단위 테스트 동작" 과도 연결.
- 조치: CI job 에 `services: postgres` (이미지는 compose 와 동일한 pgvector 이미지) + `alembic upgrade head` 단계 추가. 로컬 DB 없는 개발자를 위해 DB 테스트에 `pytest.mark.db` 마커 + 연결 불가 시 명시적 skip 사유 출력 (조용히 통과 금지).

## 3. Should

| ID | 내용 | 근거 |
|---|---|---|
| R4 | `ck_version_end_after_effective` 를 `end_date > effective_date` 로 강화. `=` 이면 `[d, d)` 빈 구간 → 검색에도 exclusion 에도 안 걸리는 유령 버전. ARCHITECTURE 수정 완료 (설계 쪽 결함) | 롤백 트랜잭션에서 `end_date = effective_date` 업데이트 허용 + `isempty()=true` 확인 |
| R5 | 미검증 제약에 음성 테스트 추가: (a) `chunk_embedding.model_version ≠ embedding.model_version` → trigger 예외, (b) 같은 `idempotency_key` 활성 job 2개 → 차단, (c) 같은 key 라도 `done` 이후 재생성은 허용 | exit_criteria 밖이지만 MF-03·MF-05 핵심 불변식 |
| R6 | `repo.py` 의 `Repository` ABC + `SqlAlchemyRepository` 는 현재 **어디서도 사용되지 않음**. Codex 리뷰 §3.2 ("Phase 0~2 조기 추상화 금지") 에 따라 Phase 2 에서 실제 사용처가 생길 때 도입 권장 | `grep -rn Repository src tests` → 정의 외 사용 0건 |
| R7 | `pgvector/pgvector:pg16` 이동 태그 → 버전 고정 태그 또는 digest | `docs/evaluation/env_baseline_2026-12-12.md` |

## 4. Phase 4 로 넘기는 설계 메모 (지금 조치 불필요)

- HNSW 인덱스가 `embedding` 테이블 전체(비활성 모델 버전 포함)에 걸려 있고, 검색 SQL 은 `active`·시행일·`index_state` 를 **JOIN 후 필터**한다. 근사 인덱스 스캔 뒤 필터가 붙으면 필터에 걸러진 만큼 top-k 가 모자랄 수 있다. pgvector 문서의 filtering / iterative index scan 절을 Phase 4 에서 확인하고, 실측(`docs/evaluation/`)으로 판단한다. 수치는 지금 주장하지 않는다. 참고: [pgvector README — Filtering](https://github.com/pgvector/pgvector#filtering)
- `embedding_id` 에 UNIQUE 가 없어 한 임베딩을 여러 chunk 가 공유할 수 있다. 의도한 것이 아니라면 Phase 3 에서 `UNIQUE(embedding_id)` 검토.

## 5. 문서 측 후속 (Claude, 완료)

- `ARCHITECTURE.md §3.1` — provision `NULLS NOT DISTINCT`, `종료일 > 시행일`.
- `ARCHITECTURE.md §4.2` — "job.step=done" 표기 오류 수정 (`step` 허용값에 `done` 없음; 완료는 `status=done`). Codex 구현(`step` CHECK)이 맞고 문서가 틀렸음.

## 6. 판정

**조건부 통과.** 스키마 핵심 불변식은 DB 레벨에서 강제되고 재현 가능하다. R1~R3 를 `0002` 마이그레이션 + 테스트 인프라 수정으로 처리하면 Phase 2 승인 요청 가능. R4~R7 은 같은 PR 에 포함 권장.

---

## 7. 후속 검증 — Must-fix R1~R3 (2026-12-12, Claude 재현)

| ID | Codex 조치 | Claude 재현 | 판정 |
|---|---|---|---|
| R1 | `0002_nulls_not_distinct` — `uq_provision_location` 을 `UNIQUE NULLS NOT DISTINCT` 로 교체 + `test_null_paragraph_location_is_unique` | `pg_get_constraintdef` = `UNIQUE NULLS NOT DISTINCT (version_id, article_no, paragraph_no)`. `downgrade -1 → upgrade head` 왕복 성공, head=`0002_nulls_not_distinct` | ✅ |
| R2 | fixture 를 외부 트랜잭션 + `join_transaction_mode="create_savepoint"` 로 변경 | `make check` + `pytest tests/db` 연속 실행 전후 `source` 4 → 4 (누적 없음) | ✅ |
| R3 | CI 에 `services: postgres` (pgvector 이미지) + `alembic upgrade head` 단계, `db` 마커 등록, 연결 불가 시 사유 포함 skip | 연결 불가 DB URL 로 실행 → `6 skipped` + 사유 출력. CI 는 pytest 앞 `alembic upgrade` 단계가 DB 부재 시 먼저 실패하므로 "skip 으로 초록불" 경로 없음. **실제 GitHub Actions 실행은 확인 못 함** (push 전) | ✅ (CI 실측은 첫 push 때) |

`make check`: ruff 통과, mypy 통과(9 files), pytest 8 passed.

### 남은 Nit (Phase 2 PR 에 포함 권장)
- N1. **ORM 메타데이터와 마이그레이션 불일치** — `models.py` 의 `UniqueConstraint("version_id","article_no","paragraph_no")` 에 `postgresql_nulls_not_distinct=True` 가 없다. 설치된 SQLAlchemy 2.1.10 에서 이 kwarg 가 `UNIQUE NULLS NOT DISTINCT` DDL 을 생성함을 확인했다. 향후 `alembic revision --autogenerate` 나 `metadata.create_all` 기반 테스트 DB 에서 R1 이 되살아나지 않도록 맞춘다.
- N2. 개발 DB 에 수정 전 테스트가 남긴 `source`/`legal_document`/`document_version` 잔여 행(각 4)이 있다. Phase 2 실데이터 수집 전에 정리 (`TRUNCATE ... CASCADE` 또는 볼륨 재생성).
- Should R4~R7 은 미처리 상태로 유지 (Phase 2 PR 권장).

### 최종 판정
**Phase 1 통과.** Phase 2 승인 요청 가능.
