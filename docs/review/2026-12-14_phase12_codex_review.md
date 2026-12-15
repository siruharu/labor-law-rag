---
phase: 12
date: 2026-12-14
author: Codex
status: final_pass_user_decision_complete
decision: final_pass
---

# Phase 12 구현 리뷰

## 1. 판정 요약

판정은 **조건부 합격**이다. 테스트가 기본적으로 `_test` 데이터베이스를 사용하도록 경계를 만들고, 평가 문서의 HNSW 통제 실험·과억제 0단계·q046 조사 자료도 남겼다. 다만 테스트 DB 생성 경로와 병렬 실행 안전성은 운영 가능한 격리 계약으로 보기 어렵고, 억제 규칙은 이번 Phase에서 변경하지 않은 채 다음 Phase의 사용자 결정으로 넘겨야 한다.

이번 리뷰는 DB·Ollama 호출과 pytest 실행 없이 수행했다. JSON 원자료는 Python으로 직접 읽어 집계했다.

## 2. `tests/conftest.py` 검토

### 2.1 개발 DB로 되돌아갈 수 있는 경로

앱 import 전에 `_DEVELOPMENT_URL`을 읽고 `_TEST_URL`을 계산한 뒤 `DATABASE_URL`을 덮어쓰므로, 그 뒤 import되는 앱·Alembic·공통 fixture는 테스트 URL을 읽는다. `resolve_test_database_url()`도 데이터베이스명이 `_test`로 끝나지 않으면 거부한다. 삭제된 6개 하위 conftest의 `Settings().database_url` 직접 연결이 사라진 점은 격리 방향과 일치한다.

그러나 완전한 격리는 아니다. `TEST_DATABASE_URL`이 없으면 테스트 DB를 만들기 위해 `_DEVELOPMENT_URL`로 개발 DB에 접속한다. 현재 SQL은 `pg_database` 조회뿐이고 테스트 행을 쓰지는 않지만, 개발 DB 자격증명·가용성에 의존하는 경로다. `TEST_DATABASE_URL`이 있으면 `_TEST_URL`의 호스트에서 데이터베이스명만 `postgres`로 바꾼 관리 연결을 만든다. 이때 `postgres` 데이터베이스가 존재하고 같은 사용자에게 접속 권한이 있다는 가정이 코드에 고정되어 있다. 공식 PostgreSQL 문서는 `postgres`를 기본 데이터베이스로 설명하지만, 이 저장소의 모든 배포 환경에서 존재·접근 가능하다는 것은 확인 못 함이다. 따라서 `TEST_DATABASE_URL` 경로가 개발 DB로 되돌아가지는 않지만, 관리 연결이 실패할 때 원인을 “PostgreSQL unavailable”로 skip할 수 있는 오판 위험이 있다.

또한 이름 접미사 검사는 안전장치이지 서버·포트·사용자·스키마가 개발 대상과 다름을 보장하지 않는다. 같은 서버의 별도 DB라는 계획과는 맞지만, 명시 URL이 개발 DB와 같은 서버에 있는지 또는 권한이 적절한지는 현재 코드만으로 확인 못 함이다.

### 2.2 import 순서

`Settings`와 `get_settings`만 먼저 import하고, `Settings().database_url`로 개발 URL을 읽은 뒤 환경변수와 settings cache를 바꾸고 `labor_ai.main`을 import한다. 앱 import 이전에 환경변수를 바꾸는 의도는 충족한다. 다만 pytest가 root conftest보다 먼저 앱을 import하는 플러그인·수집 경로가 추가되면 이 보장은 깨질 수 있으며, 현재 저장소 설정에서 그런 경로가 없는지는 pytest를 실행하지 않아 확인 못 함이다. 이 부분은 테스트로 import 순서를 고정하거나, 앱 설정 주입을 fixture 외부의 명시적 bootstrap으로 검증하는 것이 안전하다.

### 2.3 세션 시작 시 `REINDEX`·`VACUUM`

세션 fixture는 migration 뒤 `REINDEX INDEX chunk_embedding_cos_idx`와 데이터베이스 전체 `VACUUM`을 autocommit 연결에서 실행한다. 전용 테스트 DB에만 실행된다는 점과, 계획보다 강한 정리 조치를 구현 노트에 기록한 점은 좋다. PostgreSQL에서 `CREATE DATABASE`는 transaction block 밖에서 실행해야 하므로 admin 연결의 autocommit 선택은 맞는 방향이다. pgvector 공식 README도 HNSW vacuum이 오래 걸릴 수 있어 먼저 reindex한 뒤 vacuum하는 절차와 exact/approximate 비교를 제시한다.

다만 다음 위험이 있다.

- 인덱스명이 migration과 항상 일치한다는 전제가 하드코딩되어 있다. 이름이 바뀌거나 빈 DB migration이 다른 이름을 만들면 세션 시작이 skip이 아니라 fixture error가 된다.
- `REINDEX INDEX`는 일반 형태라 쓰기 잠금 영향이 있다. 병렬 worker가 있으면 서로 정리 작업·migration·검색과 충돌할 수 있다.
- 매 테스트 세션마다 전체 `VACUUM`을 수행하므로 테스트 시작 비용과 권한 요구가 커진다. “비용이 작다”는 구현 노트의 서술은 현재 평가 문서의 측정으로 입증되지 않았다.
- `VACUUM` 후에도 현재 세션에서 새로 생기는 rollback dead tuple은 정리하지 않는다. 따라서 이것은 원인 제거가 아니라 세션 간 오염 완화다.

pgvector [공식 README](https://github.com/pgvector/pgvector#vacuuming-and-monitoring)로 HNSW vacuum/reindex 권고와 planner가 작은 테이블에서 sequential scan을 선택할 수 있다는 점을 확인했다. PostgreSQL [CREATE DATABASE 문서](https://www.postgresql.org/docs/16/sql-createdatabase.html)로 database 생성이 transaction block 밖에서 수행되어야 한다는 점도 확인했다. 이번 실험 결과가 Phase 11 실패의 원인이라는 인과, 또는 dead tuple이 HNSW 내부에서 정확히 어떤 경로로 반환 건수를 줄였는지는 확인 못 함이다.

### 2.4 DB가 없을 때 skip

admin 연결 자체의 `OperationalError`만 `pytest.skip`으로 바뀐다. 대상 테스트 DB가 없고 admin 연결이 가능하면 `CREATE DATABASE` 후 migration이 진행되므로 의도한 동작이다. 반대로 인증 실패, `postgres` DB 부재, 권한 부족, 잘못된 호스트·포트도 같은 `OperationalError`로 skip될 수 있다. 이 경우 테스트가 실행되지 않았는데 환경 불량을 “skip”으로 숨긴다. 대상 DB가 만들어진 뒤 migration·REINDEX·VACUUM에서 발생하는 오류는 skip되지 않는다.

권고는 “서버에 접속 불가”처럼 확실한 일시적 unavailable만 skip하고, admin DB 선택·권한·인증 오류는 fail하도록 오류를 구분하는 것이다. 현재 구현은 그 구분을 하지 않으므로 Must-fix로 둔다.

### 2.5 병렬 실행

worker별 데이터베이스명이나 락이 없다. 여러 pytest worker가 동시에 session fixture를 시작하면 모두 존재 확인 후 `CREATE DATABASE`를 시도할 수 있고, migration과 REINDEX·VACUUM도 경쟁한다. 테스트는 같은 `_test` DB의 같은 테이블을 공유하므로 각 worker의 rollback이 다른 worker가 관찰하는 dead tuple과 검색 결과에 영향을 줄 수 있다. `db_session`의 transaction rollback은 데이터 격리를 제공하지만 HNSW 인덱스의 dead entry를 transaction rollback만으로 제거하지 못한다는 본 Phase 실험의 관찰과 충돌한다.

따라서 병렬 실행 지원은 현재 구현에서 확인되지 않았다. 명시적으로 병렬을 금지하고 fail-fast하거나, worker별 DB를 만들고 migration·정리를 worker별로 수행해야 한다. “전체 테스트 10회 연속”은 병렬 검증이 아니므로 병렬 안전성의 근거가 아니다.

## 3. 평가 원자료 검증

### 3.1 HNSW 통제 실험

`docs/evaluation/phase12_hnsw_rollback_experiment.json`의 환경·요청 k·각 round·VACUUM 후 값을 직접 읽었다. 문서 §2 표의 핵심 값, 즉 planner 선택이 전 단계 exact이고 강제 HNSW에서 특정 round부터 3보다 적은 반환이 관찰되며 VACUUM 뒤 3으로 돌아오는 서술은 JSON과 일치한다. 원자료의 `n_dead_tup`, index size, `hnsw.*` 설정도 문서 환경과 일치한다.

판정은 계획이 요구한 **운영 가설 지지**다. 이는 “이 통제 조건에서 rollback된 행과 HNSW 강제 계획의 반환 부족이 함께 관찰되고 VACUUM 뒤 회복됨”이라는 뜻이다. 실제 Phase 11 실패가 HNSW 계획이었는지, planner가 운영 DB에서 언제 HNSW를 선택하는지, 인덱스 내부 원인이 무엇인지는 확인 못 함이다. 평가 문서의 관찰/해석 구분은 적절하다.

### 3.2 과억제 stage0

`docs/evaluation/phase12_missed_sanction_stage0.json`은 236개 객체이고 `class`를 직접 집계하면 다음과 같다.

| class | 직접 집계 | 평가 문서 §3.1 |
|---|---:|---:|
| `gold_added` | 74 | 74 |
| `confirmed_missed_sanction` | 63 | 63 |
| `gold_in_seed` | 60 | 60 |
| `suppressed_no_gold_lost` | 28 | 28 |
| `no_gold_reachable` | 11 | 11 |

따라서 §3.1 표는 원자료와 일치한다. JSON의 `named` 필드로 다시 나누면 `confirmed_missed_sanction`은 named 15, unnamed 48로 문서 표와도 맞는다. 236개가 기계적으로 만든 질문이라는 한계와 실제 사용자 질문 분포로 일반화하지 않는다는 제한도 적절하다.

### 3.3 `repeats.items` 검증

두 run의 `repeats.items`에서 q055~q058의 각 `attempts`를 직접 읽었다. 각 문항은 세 시도씩이며, A와 B 각각 12시도다. A는 q056의 세 시도와 q057의 두 시도, q058의 세 시도에서 정답 조문 표현이 확인되어 8시도이고, B에서는 정답 조문 인용이 확인되지 않아 0시도다. 따라서 §3.2의 `A 12회 중 8회`, `B 12회 중 0회`는 일치한다.

다만 run 파일의 `attempts` 객체에서 `citations`, `citations_resolved`, `retrieved_refs` 필드는 비어 있고, 조문 판단은 답변 문자열의 인용과 평가 문서의 gold/search 표를 함께 대조한 것이다. 그러므로 “A에서 붙은 조문/B에서 붙은 조문”이라는 표의 열 제목은 검색 반환 원자료와 생성 답변 인용을 혼동할 수 있다. 다음 평가부터는 attempt마다 retrieved refs와 resolved citations를 비어 있지 않게 저장하거나, 표 제목을 “평가 문서에서 확인한 검색·답변 근거”로 분리해야 한다.

### 3.4 q046

요청 범위에 따라 DB의 `answer_audit` 원행은 확인 못 함으로 둔다. 평가 문서 §4의 “관찰”과 “해석” 구분은 논리적으로 타당하다. 저장된 prompt hash가 동일하고 재구성 hash가 일치한다는 관찰에서 검색·프롬프트 구성의 변동을 원인으로 보기 어렵다고 말할 수는 있지만, temperature 표본 추출이 실제 원인이라고 확정할 수는 없다. 원칙 조항과 예외 조항이 함께 들어와 모델이 원칙 쪽으로 기운다는 문장도 답변 판독에 따른 해석으로 표시되어 있어 적절하다. temperature·근거 순서·프롬프트 문구 실험 없이는 원인 확정이 아니다.

## 4. 구현 노트 §4·§5 결정

### §4의 5건

1. **수용.** 재조회 값이 21개라는 정정은 이번 리뷰 범위의 DB 검증 없이도 평가 문서의 정정 기록과 일관된다. 단, 정정 주석의 근거가 되는 원자료를 계속 보존해야 한다.
2. **조건부 수용.** 세션 시작 REINDEX·VACUUM은 테스트 DB의 세션 간 dead entry 완화책으로 수용한다. 병렬 실행을 금지하거나 worker별 DB를 보장하기 전에는 충분한 격리책으로 승인하지 않는다.
3. **Should-fix.** 재현 스크립트를 저장소에 넣지 않은 것은 이번 touches 밖이므로 Must-fix는 아니다. 다음 측정부터는 명령·스크립트 버전·입력 파라미터를 실행 가능한 별도 경로에 남기는 편이 낫다.
4. **수용.** 평가 audit 정리 절차를 문서화하고 원자료 조사 중에는 삭제하지 않은 판단은 적절하다. 실제 삭제는 사용자 승인과 보존 기간 결정 뒤에만 수행한다.
5. **수용.** README 수정 제외는 plan 범위와 일치한다.

### §5의 3건

1. **Must-fix.** 억제 규칙 선택은 이 리뷰에서 구현하지 않는다. 아래 §5에서 사용자 결정을 요청한다.
2. **수용.** q055는 보강만으로 해결되지 않는 관찰 문항으로 유지할 수 있다. 단, gold가 질문의 “처벌” 의미와 정확히 맞는지 별도 문항 품질 검토를 다음 평가에 둔다.
3. **다음 Phase 후보.** q046의 temperature·근거 순서 실험은 생성 재호출과 비용·실험 설계 승인이 필요하므로 다음 Phase로 넘긴다.

## 5. 억제 규칙에 대한 권고와 사용자 결정

관찰된 사실은 현재 Phase 11 규칙이 seed에 무관한 제재 조문 하나만 있어도 보강을 끄며, 그 결과 q056·q057에서 정답 제재 조문 대신 다른 행위의 제재 조문을 근거로 답하거나 거절하게 된다는 것이다. 이는 평가 문서 §3.1·§3.2의 측정으로 지지된다. A/B 생성 결과는 4문항×3회에 불과하므로 전체 질문셋의 일반 성능으로 일반화하지 않는다.

세 선택지 중 권고는 **(b) 다음 Phase로 넘김**이다.

- (a) 이번 Phase에서 수정: 범위와 사용자 승인된 “측정만 먼저” 계약을 어긴다. 4문항 반복만으로 규칙을 고치면 회귀 위험을 측정하지 못한다.
- (b) 다음 Phase: 현재 결과를 보존하고, 규칙 후보를 dense-only와 생성 반복으로 분리 검증할 수 있다. 가장 추적 가능하다.
- (c) Phase 11 규칙 되돌리기: q054에서 확인된 불필요한 보강 억제 효과를 잃을 수 있고, 이번 측정만으로 전체 되돌림의 이득을 입증하지 못한다.

다음 Phase의 1차 후보는 평가 문서 §3.3의 좁은 규칙, 즉 **seed의 제재 조문이 seed의 다른 조문을 실제로 참조할 때만 억제**하는 규칙이다. 후보는 다음 조건을 함께 검토해야 한다.

- seed 제재 조문이 같은 법령 버전의 seed 행위를 참조하는지 `referenced_articles`로 판정한다.
- seed 제재 조문이 다른 법령·다른 행위를 참조하면 억제하지 않고 cross-article 후보를 유지한다.
- seed 자체가 정답 행위 조문인지, gold 제재 조문이 dense top-k 밖인지, 기존 q054 유형의 불필요한 보강을 줄이는지를 별도 열로 기록한다.

측정 설계는 (1) dense 검색만으로 seed를 고정, (2) 기존 규칙·좁은 규칙·보강 허용 baseline을 동일 embedding과 동일 k로 비교, (3) `gold_in_dense`, `gold_added`, `suppressed`, `wrong-sanction-in-answer`, `refusal`을 검색 단계와 생성 단계로 분리, (4) q022·q051~q058 및 기존 제재 문항을 포함한 회귀셋에 반복을 적용하는 것이다. 임계값과 seed 범위는 사전에 고정하고, 실제 생성 반복 수와 모델·temperature는 사용자 승인 후 정한다.

## 6. Exit criteria 판정

| 기준 | 판정 | 근거·남은 조건 |
|---|---|---|
| 테스트 DB 분리·평가 DB 제외·audit 식별/정리 문서화 | **조건부 충족** | `_test` 경계와 audit request_id 절차는 있다. admin 연결 가정, skip 오판, 병렬 안전성은 보완 필요. |
| autovacuum off 통제 실험·rollback·반환 건수·VACUUM 후 기록 | **충족** | HNSW 원인 확정이 아니라 운영 가설 지지로 제한했고 JSON 원자료가 있다. |
| 생성 없이 임베딩만으로 과억제 후보 자료 | **충족** | stage0 JSON과 class 집계가 있다. |
| q046 원자료·prompt hash 대조, 생성 변경 금지 | **조건부 충족** | 평가 문서 논리는 적절하다. DB 원행은 이번 리뷰에서 확인 못 함으로 남긴다. |
| 구현·측정 결과 기록 | **충족** | 구현 노트와 평가 문서에 기록되어 있다. |
| `make check`·전용 테스트 통과 | **조건부 충족** | Claude 실행 기록의 결과는 있다. 본 리뷰에서는 pytest를 실행하지 않았고 병렬 검증도 없다. |

종합 판정: **조건부 합격**. Must-fix를 해결하고 사용자에게 억제 규칙 선택을 받은 뒤 Phase 12를 종료한다.

## 7. Must-fix / Should-fix / Nitpick

### Must-fix

- `test_database`의 admin 연결 실패를 무조건 skip하지 말고, PostgreSQL unavailable과 인증·권한·`postgres` DB 가정 실패를 구분한다.
- 병렬 실행 정책을 명시하고 강제한다. 지원하지 않으면 병렬 실행을 fail-fast로 금지하고, 지원하면 worker별 DB 또는 동등한 격리를 구현·측정한다.
- 구현 노트와 평가 문서에 세션 시작 REINDEX·VACUUM이 세션 내 rollback dead tuple을 해결하지 않는다는 제한을 명시한다. 현재 평가 문서에는 일부 서술이 있으나 exit 판단에 반영되어야 한다.
- 다음 Phase로 넘길 억제 규칙 후보와 A/B 평가 설계를 사용자 승인 항목으로 확정한다. 이번 Phase 코드 수정은 하지 않는다.

### Should-fix

- 평가 run의 attempt에 retrieved refs·resolved citations를 저장해 검색 결과와 생성 답변 인용을 분리한다.
- 하드코딩 인덱스명과 데이터베이스 전체 VACUUM의 권한·비용·실패 동작을 문서화하고, 필요하면 migration에서 확인한 인덱스 식별자를 사용한다.
- HNSW 통제 실험과 stage0의 재현 명령·스크립트를 저장소 산출물로 남긴다.
- q055는 검색 보강 한계 문항으로 유지하되, gold 표현이 질문의 법적 의미와 일치하는지 평가셋 리뷰에서 확인한다.

### Nitpick

- 구현 노트의 “비용이 작아”는 실측이 없으므로 삭제하거나 정성적 표현으로 바꾼다.
- §3.2 표의 “붙은 조문” 열을 검색 결과와 생성 인용으로 나누어 명명한다.

## 재리뷰·최종 판정 — 2026-12-14

### 1. 재리뷰 범위와 결론

`tests/conftest.py`, `tests/db/test_models.py`, 구현 노트 §6 및 관련 계획·학습 노트를 다시 읽었다. DB·Ollama 호출과 pytest 실행은 하지 않았다. 구현 노트의 실행 기록은 사실 그대로 인용하되, 본 재리뷰의 판정은 코드와 문서의 정적 확인에 근거한다.

기존 Must-fix 3건은 해소되었다.

| Must-fix | 판정 | 확인 근거 |
|---|---|---|
| admin 오류 구분 | **해소** | `server_is_reachable()`가 TCP 연결 실패만 `False`로 반환하고 `test_database`가 그 경우만 `pytest.skip`한다. admin 연결·인증·권한·`CREATE DATABASE`·migration·REINDEX·VACUUM 오류는 별도 skip 처리 없이 fixture 오류로 전파된다. |
| 병렬 실행 금지 | **해소** | `refuse_parallel_run(os.environ)`이 앱 import 전에 실행되고 `PYTEST_XDIST_WORKER`가 있으면 `pytest.UsageError`를 발생시킨다. `test_parallel_workers_are_refused`가 정상·worker 환경을 각각 확인한다. |
| 세션 내 rollback 한계 명시 | **해소** | `test_database` 주석과 `db_session` 설명은 세션 시작 정리가 이전 세션의 상태만 줄이며, 실행 중 rollback으로 생긴 HNSW dead entry는 다음 세션까지 남을 수 있음을 명시한다. 학습 노트에도 같은 한계를 반영한다. |

새 버그는 확인하지 못했다. 테스트 DB 이름 접미사 검사는 여전히 같은 서버·사용자·스키마의 완전한 격리를 보장하지 않지만, 이는 기존 설계 계약의 한계이며 이번 Must-fix 대응으로 새로 생긴 결함은 아니다. 인덱스명 하드코딩, 전체 `VACUUM`의 비용·권한, `postgres` 관리 DB 가정도 남아 있으나 현재 코드가 이를 조용히 skip하거나 개발 DB에 행을 쓰는 경로는 확인되지 않았다.

### 2. Should-fix 미수행 항목의 후속 수용

다음 항목은 이번 Phase의 최종 합격을 막지 않는 후속 과제로 수용한다.

| 후속 항목 | 결정 | 후속 조건 |
|---|---|---|
| HNSW 통제 실험·stage0 재현 스크립트 보존 | **수용** | 다음 관련 측정 Phase에서 `eval/` 아래 실행 가능한 별도 스크립트와 입력·버전·파라미터를 함께 보존한다. 기존 결과 JSON과 방법 서술은 유지한다. |
| run별 retrieved refs·resolved citations 저장 | **수용** | 다음 반복 평가 스키마에서 검색 결과와 생성 인용을 별도 필드로 저장한다. |
| 인덱스명·VACUUM 권한·비용 문서화 | **수용** | 테스트 환경 변경 또는 유지보수 정책을 다루는 다음 작업에서 실패 동작과 측정값을 기록한다. |
| q055 gold 의미 재검토 | **수용** | 다음 평가셋 품질 검토에서 질문의 “처벌” 의미와 gold 조문을 다시 대조한다. |

이 후속 과제들은 현재 Phase 12의 exit criteria에 새 Must-fix으로 소급하지 않는다.

### 3. Exit criteria별 재판정

| 기준 | 최종 판정 | 근거 |
|---|---|---|
| 테스트 DB 분리·평가 DB 제외·audit 식별/정리 문서화 | **충족** | `_test` DB 경계, 평가 DB 제외, `request_id` 기반 audit 식별·정리 절차가 구현·문서화되어 있다. admin 오류 구분과 병렬 금지까지 보완되었다. |
| autovacuum off 통제 실험·rollback·반환 건수·VACUUM 후 기록 | **충족** | 평가 원자료와 관찰/해석 구분이 보존되어 있으며 HNSW 내부 원인으로 과장하지 않았다. |
| 생성 없이 임베딩만으로 과억제 후보 자료 | **충족** | stage0 자료와 후보 분류가 남아 있고, 생성 반복 결과는 별도 평가 자료로 기록되어 있다. |
| q046 원자료·prompt hash 대조, 생성 변경 금지 | **충족** | q046 조사 결과와 prompt hash 대조가 기록되어 있고 생성 구현·재호출을 하지 않았다. |
| 구현·측정 결과 기록 | **충족** | 구현 노트와 평가 문서에 변경 파일·명령·결과·결정 차이가 기록되어 있다. |
| `make check`·전용 테스트 통과 | **조건부 충족** | 구현 노트에 `341 passed, 3 skipped` 실행 기록이 있다. 본 재리뷰에서는 사용자 지시대로 pytest를 실행하지 않았다. 병렬 실행은 코드상 fail-fast 정책과 단위 테스트로 확인된다. |

### 4. 억제 규칙 사용자 선택지

억제 규칙은 이번 재리뷰에서 변경하지 않는다. 아래 선택은 사용자 결정 사항으로 남긴다.

| 선택지 | 의미 | Codex 권고 |
|---|---|---|
| 다음 Phase에서 좁은 규칙을 측정·적용 | seed 제재 조문이 같은 법령 버전의 seed 행위를 실제로 참조할 때만 억제하는 후보를 기존 규칙·보강 허용 baseline과 동일 조건으로 비교한 뒤 적용 여부를 결정 | **권고**. 현재 측정된 과억제와 q056·q057 유형을 다루면서 회귀를 측정할 수 있다. |
| Phase 11 규칙 즉시 되돌리기 | 현재 억제 규칙을 바로 제거하고 Phase 10 계열 동작으로 복귀 | 권고하지 않음. 이번 측정만으로 전체 되돌리기의 이득과 q054 유형 회귀를 입증하지 못했다. |
| 현 상태 유지 | 현재 규칙과 측정 자료를 보존하고 규칙 변경을 보류 | 단기 보존 선택으로는 가능하지만, 과억제 문제를 해결하지 않는다. |

권고는 **다음 Phase에서 좁은 규칙을 측정·적용**이다. 다음 Phase의 승인 전까지는 현재 구현을 유지한다.

### 5. Phase 12 최종 판정

**최종 합격.** 구현·측정 범위의 exit criteria와 기존 Must-fix 3건은 충족되었다. 재현 스크립트 보존·평가 스키마 보강·q055 품질 재검토는 후속 과제로 수용한다. 억제 규칙의 세 선택지는 사용자 결정으로 남기며, 그 결정 자체는 Phase 12 구현 합격을 번복하지 않는다.

## 사용자 결정 (2026-12-15)

사용자는 **다음 Phase에서 좁은 규칙을 측정한 뒤 적용**하기로 결정했다. 그때까지 현재 Phase 11 규칙을 유지하며, 다음 Phase 착수는 사용자 승인 대기다.

