---
phase: 1
topic: 법령 버전 모델링 (시간축 데이터)
code_range: migrations/versions/0001_initial.py, src/labor_ai/db/models.py, tests/db/test_constraints.py
related: docs/analysis/01_lawgokr_api.md §1.4, docs/ARCHITECTURE.md §3.1, docs/review/2026-12-12_phase1_review.md
---

# 법령 버전 모델링 — "언제 기준의 법인가"를 DB 가 보장하게 만들기

## 1. 기본 개념

법령은 덮어쓰기(update)되는 데이터가 아니라 **시간에 따라 버전이 쌓이는 데이터**다. "2025년 3월 기준 근로기준법 제54조"와 "오늘 기준 제54조"는 내용이 다를 수 있다. 그래서 Labor AI 는 법령을 두 층으로 나눈다.

| 테이블 | 의미 | 예 |
|---|---|---|
| `legal_document` | 논리적인 법 하나 (시간에 따라 안 바뀜) | 근로기준법, `law_id='001872'` |
| `document_version` | 특정 기간 동안 유효한 본문 한 벌 | `[2026-12-10, 2027-06-10)` 기간의 근로기준법 |

각 버전은 **유효 구간**을 가진다: `[effective_date, end_date)` — 시행일은 포함, 종료일은 제외 (반개구간). `end_date IS NULL` 이면 "아직 끝나지 않음".

## 2. 왜 이렇게 하는가

- **RAG 답변의 근거 시점 고정.** 사용자가 `as_of` 를 주면 그 날짜에 유효했던 조문만 검색해야 한다. 아니면 개정 전 조문으로 답하는 "그럴듯한 오답"이 나온다.
- **시행예정 법령 처리.** PoC 에서 근로기준법은 `현행(2026-12-10)` 과 `시행예정(2027-06-10)` 이 동시에 존재했다. 최신 수집본이 곧 현행이 아니다.
- **재현성.** 감사 로그(`answer_audit`)에 `version_id` 를 남기면, 나중에 법이 바뀌어도 "그때 어떤 본문을 근거로 답했는지" 재현된다.

## 3. 내부 동작 원리 — 불변식을 DB 가 강제한다

애플리케이션 코드가 "겹치지 않게 조심해서 넣는다"에 기대면, 버그 하나·동시 실행 하나로 데이터가 깨진다. Phase 1 은 이 규칙들을 **DB 제약**으로 내렸다.

### 3.1 시행 구간 겹침 금지 — exclusion constraint

```sql
-- migrations/versions/0001_initial.py
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE document_version
  ADD CONSTRAINT ex_document_version_effective_range
  EXCLUDE USING gist (
    document_id WITH =,
    daterange(effective_date, COALESCE(end_date, 'infinity'::date), '[)') WITH &&
  );
```

읽는 법: "**같은 `document_id`** 이면서(`=`) **기간이 겹치는**(`&&`) 두 행은 공존할 수 없다."

- UNIQUE 는 "값이 같다"만 검사한다. 구간 겹침은 `=` 로 표현할 수 없어서 exclusion constraint 가 필요하다.
- `&&` 는 range 연산자라 GiST 인덱스가 필요하다. 그런데 `document_id WITH =` (일반 정수 비교) 까지 같은 GiST 인덱스에 넣으려면 `btree_gist` 확장이 있어야 한다. 마이그레이션 첫 줄이 이것이다.
- `COALESCE(end_date, 'infinity')` — 현행 버전(종료일 NULL) 을 "무한대까지" 로 취급해 겹침 검사에 포함시킨다.

테스트가 이를 증명한다:
```python
# tests/db/test_constraints.py
create_version(..., effective_date=date(2020,1,1), end_date=date(2022,1,1))
with pytest.raises(IntegrityError):
    create_version(..., effective_date=date(2021,1,1), end_date=date(2023,1,1))  # 2021년이 겹침
```

### 3.2 반개구간 `[)` 을 쓰는 이유

API 는 종료일을 주지 않는다. 우리는 **다음 버전의 시행일을 이전 버전의 종료일로** 쓴다 (`ARCHITECTURE §3.1`).
- 닫힌 구간 `[]` 이면 `2026-12-10` 이 이전 버전의 마지막 날이면서 다음 버전의 첫날 → 겹침 → exclusion 위반.
- 반개구간 `[)` 이면 경계가 정확히 맞물린다. 검색 조건도 하나로 통일: `effective_date <= :as_of AND (end_date IS NULL OR end_date > :as_of)`.

함정 (Phase 1 리뷰 R4): `end_date = effective_date` 이면 `[d, d)` 는 **빈 구간**이라 어떤 날짜에도 매칭되지 않고 exclusion 검사에도 걸리지 않는 "유령 버전"이 된다. 그래서 체크 제약은 `>=` 가 아니라 `>` 여야 한다.

### 3.3 버전 간 섞임 금지 — 복합 외래키

`chunk` 는 검색 속도를 위해 `version_id` 를 직접 들고 있다 (비정규화). 위험: chunk 가 가리키는 provision 은 2020년 버전인데 chunk 의 `version_id` 는 2021년 버전 → 시점 필터가 거짓말을 한다.

Codex 의 해법은 trigger 대신 **복합 FK** 다:
```sql
CREATE TABLE provision (..., CONSTRAINT uq_provision_id_version UNIQUE (id, version_id));
CREATE TABLE chunk (...,
  CONSTRAINT fk_chunk_provision_version
    FOREIGN KEY (provision_id, version_id) REFERENCES provision(id, version_id));
```
`(provision_id, version_id)` 쌍이 provision 테이블에 **그 조합 그대로** 있어야만 insert 된다. trigger 는 끄거나 빠뜨릴 수 있지만 FK 는 선언적이라 우회가 어렵다.

### 3.4 버전 식별자 — MST 가 아니라 (MST, 시행일)

PoC 에서 같은 법령일련번호(MST) `286771` 이 시행일 두 개(2026-12-10, 2027-06-10) 에 걸쳐 서로 다른 본문을 돌려줬다. 한 번의 공포(MST)에 시행일이 다른 조항이 섞여 있기 때문이다. 그래서:
- `document_version.mst` 는 **UNIQUE 가 아니다**.
- 버전 유일성은 `UNIQUE(document_id, effective_date)` 로 건다.

## 4. 기존 백엔드 기술과의 차이

| 일반 CRUD | 법령 버전 모델 |
|---|---|
| `UPDATE` 로 최신값 덮어쓰기 | 새 행 `INSERT` + 이전 행 `end_date` 갱신 (append-only 에 가까움) |
| "현재 상태"만 조회 | 항상 `as_of` 기준 조회 |
| 유일성 = UNIQUE | 유일성 = UNIQUE + **구간 비겹침 (EXCLUDE)** |
| 소프트 삭제 `deleted_at` | 폐지 = `end_date` 설정 (구간 종료) |

비슷한 개념: SQL:2011 temporal table, SCD(Slowly Changing Dimension) Type 2. 차이는 여기서 시간축이 "DB 에 기록된 시각"이 아니라 **법적 효력 시각(valid time)** 이라는 점이다. 우리가 언제 수집했는지(`fetched_at`) 와 법이 언제 효력을 갖는지(`effective_date`) 는 별개의 축이다.

## 5. 실제 코드 흐름 (Phase 1 → Phase 2 에서 쓰일 모습)

```
Phase 2 수집 (예정, ARCHITECTURE §4.2)
  eflaw 연혁 목록 → [(mst, 시행일자), ...] 정렬
  각 버전 i 에 대해:
    end_date_i = 시행일자_{i+1}  (마지막은 NULL)
    트랜잭션:
      1) 직전 버전의 end_date 갱신   ← 먼저 해야 exclusion 에 안 걸림
      2) 새 document_version INSERT
      3) provision INSERT (복합 FK 의 상대편)

Phase 4 검색
  WHERE v.effective_date <= :as_of AND (v.end_date IS NULL OR v.end_date > :as_of)
```

## 6. Phase 1 에서 배운 함정

- **NULL 과 UNIQUE** (리뷰 R1): `UNIQUE(version_id, article_no, paragraph_no)` 는 `paragraph_no` 가 NULL 이면 중복을 막지 못한다. PostgreSQL 은 NULL 끼리 "다르다"고 본다. PG15+ 의 `UNIQUE NULLS NOT DISTINCT` 로 해결. ([PostgreSQL 16 CREATE TABLE](https://www.postgresql.org/docs/16/sql-createtable.html))
- **테스트의 commit** (리뷰 R2): 제약 테스트에서 `commit()` 하면 fixture 의 `rollback()` 이 못 되돌린다 → 개발 DB 오염.

## 7. 예상 면접 질문

**Q. 법령 개정 이력을 어떻게 저장했나요?**
A. 논리 문서(`legal_document`)와 버전(`document_version`)을 분리하고 각 버전에 `[시행일, 종료일)` 반개구간을 줬습니다. 덮어쓰지 않고 새 버전을 추가하며, 질의 시 `as_of` 로 그 날짜에 유효한 버전만 검색합니다.

**Q. 기간이 겹치는 버전이 들어가는 걸 어떻게 막나요?**
A. 애플리케이션 검사가 아니라 PostgreSQL exclusion constraint 로 막았습니다. `document_id` 는 `=`, `daterange` 는 `&&` 연산자로 비교하는 GiST 인덱스이고, 정수 컬럼을 GiST 에 넣기 위해 `btree_gist` 확장을 씁니다. 동시 수집이 있어도 DB 가 거부합니다.

**Q. 왜 반개구간인가요?**
A. 이전 버전의 종료일을 다음 버전의 시행일과 같은 값으로 두면 경계가 겹치지 않고 빈틈도 없습니다. 닫힌 구간이면 경계일에 두 버전이 동시에 유효해져 제약 위반이 됩니다.

**Q. 비정규화한 컬럼의 정합성은 어떻게 보장했나요?**
A. `chunk.version_id` 와 `chunk.provision_id` 를 묶은 복합 외래키가 `provision(id, version_id)` 를 참조하게 했습니다. 트리거보다 선언적이고 우회가 어렵습니다.

**Q. 법령ID 와 법령일련번호(MST) 는 어떻게 다른가요?**
A. 법령ID 는 법 자체의 식별자, MST 는 공포 단위 식별자입니다. 실제 API 를 호출해 보니 한 MST 가 시행일이 다른 두 본문을 가졌습니다. 그래서 버전 키는 MST 가 아니라 (법령, 시행일) 로 잡았습니다.
