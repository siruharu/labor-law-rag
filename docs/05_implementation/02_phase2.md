---
phase: 2
status: completed
---

# Phase 2 구현 기록

## 수정 파일

- `migrations/versions/0001_initial.py`
- `migrations/versions/0003_end_date_strict.py`
- `src/labor_ai/db/models.py`
- `src/labor_ai/ingest/adapters/lawgokr.py`
- `src/labor_ai/ingest/parser.py`
- `src/labor_ai/ingest/normalizer.py`
- `src/labor_ai/ingest/service.py`
- `src/labor_ai/api/routes.py`
- `tests/fixtures/lawgokr/version_list.json`
- `tests/fixtures/lawgokr/body.json`
- `tests/fixtures/lawgokr/retirement_body.json`
- `tests/ingest/**`

## 구현 내용

- `target=eflaw` 목록 및 본문 요청을 수행하는 `LawGoKrAdapter`를 추가했다.
- 목록에서 정확한 법령명만 선택하고, `(MST, 시행일)`을 버전 키로 보존한다.
- `OC`가 포함된 상세 URL을 저장 전에 제거한다.
- `LawParser`가 조문 전문을 제외하고 조문·항·호를 `provision` 레코드로 정규화한다.
- `Normalizer`가 원문 문자를 보존한 채 공백만 정규화하고 raw/norm SHA-256 해시를 계산한다.
- `IngestService`가 pending → running → done/failed lifecycle, lease orphan 복구, 법령 버전 종료일 계산, 재수집 idempotency를 처리한다.
- `/ingest`, `/ingest/{job_id}` API를 추가했다.
- 실제 API 키 없이도 parser/adapter contract와 서비스 idempotency를 검증하는 fixture 테스트를 추가했다.
- 실패 job의 `retry()`와 running lease 만료 orphan 복구를 추가했다.
- Phase 2 리뷰 M1~M8을 재작업했다.
  - 조문 머리말 뒤의 본문을 항·호와 함께 보존하고 목(`목[]`)을 조문 text에 포함했다.
  - 항·호·목의 미지 키는 `ValueError`로 중단하며, NFKC를 제거하고 공백만 정규화한다.
  - adapter 예외·job.error·httpx 로그에서 OC를 redaction한다.
  - 활성 job을 재사용하고 새 실행을 하지 않으며, 동시 생성 race도 기존 job으로 수렴시킨다.
  - FastAPI lifespan에서 만료 lease job을 orphan으로 복구한다.
  - 이미 적용된 0001 migration의 수정은 되돌리고 0003에서 strict end-date 제약을 관리한다.
  - 실제 응답 구조를 반영한 fixture와 퇴직급여법 목 fixture를 추가했다.
- 조건부 합격 후속 X1~X2를 처리했다.
  - 정규화 hash가 달라지면 기존 provision을 유지한 채 hash만 갱신하지 않고 `normalized content changed; reparse required`로 중단한다.
  - fixture의 핵심 `조문단위` 원소를 실제 LawGoKr 응답 값·키 그대로 교체하고, 본문/항/호/목 회귀 테스트를 보강했다.

## 검증 결과

- `alembic upgrade head`: 성공 (`0003_end_date_strict`)
- `ruff check .`: 통과
- `mypy src`: 통과 — 15 source files
- `pytest`: 22 passed, warning 1건
- fixture에 실제 OC 값이 없음 확인
- 실제 LawGoKr gate: 통과
  - 목록 66개 버전 조회
  - 현행 MST `286771`, 시행일 `2026-12-10` 선택
  - 본문 277개 provision 파싱 및 저장
  - 동일 요청 재실행 후 `legal_document=1`, `document_version=1`, `provision=277` 유지
  - 동일 MST의 `2027-06-10` 시행예정 버전 추가 후 종료일 연결 확인

실제 API 통합 테스트는 OC가 없거나 `test`이면 명시적으로 skip하고, 설정된 OC가 있으면 실제 호출한다.

리뷰 재검증:

- 실제 DB의 기존 근로기준법 버전과 테스트 잔여 데이터를 정리 후 수정 parser로 재수집했다.
- 실제 DB 결과: `[2026-12-10, 2027-06-10)` 277 provisions, `[2027-06-10, ∞)` 286 provisions.
- 제26조의 30일 예고 문장, 제110조의 징역 문장, `①`·`ㆍ` 문자를 보존함을 SQL로 확인했다.
- 임시 PostgreSQL에서 `upgrade head → downgrade base → upgrade head` 성공.

