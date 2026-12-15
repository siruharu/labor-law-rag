---
phase: 12
owner: claude
status: final_pass_user_decision_complete
review: docs/review/2026-12-14_phase12_codex_review.md
decision: 최종 합격; 사용자 결정 완료 (2026-12-15): 다음 Phase에서 좁은 규칙 측정 후 적용, 다음 Phase 착수는 사용자 승인 대기
estimated: 1~2일
entry_criteria:
  - Phase 11 커밋 63a74f8가 완료되고 PR #8이 열렸으며, Phase 11 결과에 사용자 승인이 있다.
  - Phase 11의 테스트 간헐 실패 관찰, q046 분포, 과억제 미측정 한계를 선행 문서에서 확인한다.
  - Phase 12 범위가 사용자 승인되었다(테스트 DB 별도 데이터베이스, 과억제 문항 추가 및 `--repeats 3` 포함, q046 조사만).
exit_criteria:
  - 테스트가 개발 DB와 분리된 테스트 전용 DB를 사용하고, 평가 DB 분리는 이번 Phase의 범위에서 제외한다는 결정과 평가 audit 행의 식별·정리 절차가 문서화된다.
  - 전용 테스트 DB에서 autovacuum을 끈 통제 실험을 수행하고, 롤백 반복 횟수·검색 반환 건수·VACUUM 후 재측정 결과를 기록한다. 결과는 HNSW 원인의 지지·기각·미결정으로만 판정한다.
  - 과억제 후보 질문은 **생성 모델 호출 없이, 임베딩 호출만** 수행하여 dense 검색 결과를 먼저 측정하고, 정답 제재 조문 누락 여부와 seed의 무관 제재 조문 여부를 판정할 수 있는 자료가 남는다.
  - q046은 기존 `answer_audit` 행을 원자료로 조사하고, 검색 결과로 프롬프트를 재구성해 저장된 `prompt_hash`와 대조한 결과를 기록한다. 생성 구현·재호출은 별도 승인 없이는 하지 않는다.
  - 구현·측정 결과가 `docs/05_implementation/13_phase12.md`와 `docs/evaluation/phase12_*.md`에 실제 명령·환경·결과와 함께 기록된다.
  - `make check` 및 전용 테스트가 Claude의 실행 기록에서 통과한다. 수치 기준은 사전 목표로 선언하지 않고 관찰값으로만 기록한다.
touches:
  - tests/conftest.py
  - tests/audit/conftest.py
  - tests/db/conftest.py
  - tests/embedding/conftest.py
  - tests/ingest/conftest.py
  - tests/query/conftest.py
  - tests/retrieve/conftest.py
  - tests/api/
  - tests/retrieve/
  - tests/query/
  - src/labor_ai/core/config.py (테스트 전용 연결 설정이 필요할 때만)
  - compose.yml
  - Makefile
  - .env.example
  - eval/runs/*.json
  - eval/dataset.jsonl (0단계에서 과억제 후보가 확인되어 독립 문항을 추가할 때만)
  - docs/05_implementation/13_phase12.md
  - docs/evaluation/phase12_*.md
  - docs/learning/test_database_isolation_and_hnsw_maintenance.md
learning_notes:
  - docs/learning/test_database_isolation_and_hnsw_maintenance.md
---

# Phase 12 — 테스트·평가 저장소 격리와 제재 후보 과억제 측정

## 1. 범위 결정

이번 Phase는 사전 검토를 반영하되, MVP 범위를 좁혀 다음 세 축만 다룬다.

1. 테스트가 개발 상태를 오염시키지 않도록 테스트 전용 데이터베이스 경계를 분리한다. 평가 DB 분리는 이번 Phase에서 제외하고, 기존 평가 audit 행의 식별·정리 절차만 고정한다.
2. Phase 11의 억제 규칙이 “seed에는 무관한 제재 조문만 있고 정답 제재 조문은 dense 결과에 없는” 질문에서 필요한 보강을 놓치는지 **측정만 먼저** 한다.
3. q046의 생성 변동은 **원인 조사만** 한다. 조사 결과만으로 생성 프롬프트·모델·검색 규칙을 바꾸지 않는다.

근거: Phase 11 구현 노트 §7은 개발 DB 롤백과 HNSW 주변의 간헐 실패를 관찰했지만 인과는 확정하지 않았고, §9는 테스트 전용 DB·vacuum/reindex와 q046 조사를 후속 과제로 남겼다. Phase 11 평가 문서 §6은 과억제 유형을 측정하지 못했다고 명시한다. `compose.yml`은 `db` 서비스 하나와 `pgdata` 영속 볼륨만 정의하고, `tests/conftest.py`는 `TestClient` fixture만 정의한다. `Makefile`의 `check`는 테스트를 포함한다.

## 2. 제외 항목

| 항목 | 판정 | 근거 |
|---|---|---|
| README의 Phase 8~11 반영 | 제외 | 현재 품질 이슈의 재현성·검색 평가와 직접 연결되지 않는 문서 정비다. 별도 범위로 승인받는다. |
| LICENSE 추가·변경 | 제외 | 권리·기여 정책에 대한 사용자 결정이 필요하며 저장소 사실만으로 결정할 수 없다. 확인 못 함. |
| GitHub Actions CI | 제외 | 현재 Compose/Ollama/GPU 의존성과 CI 서비스 구성을 별도 설계해야 한다. 이번 Phase에서 공식 문서 확인·구현을 하지 않는다. |
| 옛 커밋 해시 정리 | 제외 | 문서 이력 정합성 작업이며 이번 측정의 exit criterion이 아니다. |
| q046 생성 로직·프롬프트·모델 변경 | 제외 | 이번 Phase는 `answer_audit` 원자료 조사와 prompt hash 대조만 한다. 생성 재호출·변경은 별도 승인 없이는 하지 않는다. |
| 제재 억제 규칙 자체의 변경 | 제외 | 먼저 실패 유형을 측정한다. 측정 전 threshold, seed 범위, 후보 선택을 바꾸지 않는다. |
| 운영 DB의 자동 vacuum/reindex 정책 | 제외 | 현재 색인은 추가 중심이며 운영 삭제·갱신 부하의 실측이 없다. 이번에는 전용 테스트 DB의 재현·정리 절차만 검토한다. |

## 3. 설계 계약

### 3.1 데이터베이스 경계

- 테스트용 연결은 개발 DB와 다른 데이터베이스 이름 또는 명시적으로 분리된 연결 설정을 사용한다. 테스트 fixture가 개발 DB로 되돌아가는 묵시적 fallback은 허용하지 않는다.
- 평가 DB 또는 별도 평가 스키마·연결은 이번 Phase에서 구현하지 않는다. 평가는 실제 색인이 필요하므로 기존 평가 실행 경계를 유지하되, run 파일의 `request_id`로 평가 audit 행을 식별하고 정리하는 절차를 문서화한다. 평가 audit 행이 테스트 DB 격리의 성공 조건이 되도록 혼합하지 않는다.
- Compose의 기존 개발 DB 기본값과 영속 볼륨을 함부로 바꾸지 않고, Claude가 구현 시 연결 변수의 실제 사용 경로를 확인한 뒤 전용 설정을 추가한다. 확인되지 않은 변수명은 계획 단계에서 확정하지 않는다.
- 테스트 teardown은 fixture가 만든 데이터만 정리한다. 전체 개발 데이터 삭제나 공유 볼륨 초기화는 계약에 포함하지 않는다.
- `db_session` fixture 연결 지점은 `tests/audit/`, `tests/db/`, `tests/embedding/`, `tests/ingest/`, `tests/query/`, `tests/retrieve/`의 각 `conftest.py`와 `tests/api/`의 자체 connection fixture를 모두 점검한다. 가능한 경우 공통 fixture로 모으고, 그렇지 않으면 각 지점에서 전용 DB 연결 검사를 강제한다.
- `Settings.database_url`만으로 테스트 전용 연결을 표현할 수 없는 경우에 한해 `src/labor_ai/core/config.py`에 별도 설정을 추가한다. 실제 변수명은 구현 시 확인하며 계획에서 임의로 확정하지 않는다.

근거: `compose.yml`, `tests/conftest.py`, `Makefile`; PostgreSQL 공식 문서는 `CREATE DATABASE`가 template에서 새 DB를 만든다고 설명한다([PostgreSQL Template Databases](https://www.postgresql.org/docs/current/manage-ag-templatedbs.html), [CREATE DATABASE](https://www.postgresql.org/docs/current/sql-createdatabase.html)). 애플리케이션의 실제 환경변수 이름과 테스트 DB 생성 방식은 현재 지정 파일만으로 확인 못 함이며 구현 전 Claude가 확인한다.

### 3.2 HNSW 정리·관찰

- 실험은 전용 테스트 DB에서만 수행한다. 대상 테이블의 autovacuum을 끈 뒤 같은 벡터 근처에 행을 넣고 롤백하기를 사전에 정한 N회 반복한다.
- 각 N 조건에서 동일한 k 검색의 반환 건수와 테스트 통과·실패를 기록하고, VACUUM 후 같은 검색을 다시 측정한다. 실험 결과와 함께 PostgreSQL·pgvector 버전, 검색 설정, 인덱스 식별자를 기록한다.
- 롤백 횟수에 따른 반환 건수 변화와 VACUUM 후 회복 여부가 함께 관찰되면 운영 가설을 지지하는 것으로, 변화가 없으면 기각하는 것으로 기록한다. 어느 경우에도 인덱스 내부 원인을 확정했다고 쓰지 않는다. autovacuum 설정 변경·VACUUM 명령은 실제 버전과 권한 확인 뒤 Claude가 확정한다.

근거: Phase 11 구현 노트 §7과 리뷰 §재리뷰·최종 판정은 관찰과 추정을 구분한다. pgvector 공식 README는 HNSW vacuum이 오래 걸릴 수 있어 먼저 `REINDEX INDEX CONCURRENTLY` 후 `VACUUM`하는 절차와 approximate/exact 검색 비교 관찰을 제시한다([pgvector README — Vacuuming and Monitoring](https://github.com/pgvector/pgvector#vacuuming)). 이 URL이 현재 Compose 이미지의 정확한 pgvector 패키지 버전과 완전히 일치하는지는 확인 못 함.

### 3.3 과억제 후보의 0단계

- Claude는 **생성 모델 호출 없이, 임베딩 호출만** 수행하여 후보 질문을 dense 검색에 넣고, 최종 `retrieved`에서 dense와 `origin=cross_article`를 분리해 기록한다.
- 각 후보에는 질문, 기준일, 법령 범위, embedding model tag, `k`, similarity threshold, seed 크기, dense 조문 순서, seed 내 제재 조문 제목, 정답 제재 조문 포함 여부, 기존 gold citation을 기록한다.
- `src/labor_ai/retrieve/pgvector.py`의 현재 계약상 cross-article 후보는 같은 `version_id`에서 제목이 `벌칙|과태료`에 맞고 본문이 seed 조문을 참조하는 provision이다. 이 판정은 `is_sanction_title`, `referenced_articles`, `_sanction_chunks`를 기준으로 재현한다.
- 0단계에서 “무관한 제재 seed만 있고 정답 제재 조문이 dense에 없음”이 실제로 확인된 문항만 평가 후보로 승격한다. 확인되지 않으면 새 dataset 문항을 만들지 않고 “후보 미확인”으로 종료한다.
- 후보 승격 뒤 dataset 변경이 필요하면 기존 dataset을 덮어쓰지 않고 별도 변경본·hash·gold 근거를 남긴다. 질문 설계와 dataset 수정의 최종 승인 주체는 AGENTS.md의 소유권 규칙을 따른다.

근거: `src/labor_ai/retrieve/pgvector.py`; Phase 11 평가 문서 §6; AGENTS.md §2의 `eval/dataset.jsonl` 공동 소유 규칙. 후보 질문의 dense 검색 순위는 현재 문서만으로 새로 확인할 수 없으므로 측정 전에는 주장하지 않는다.

### 3.4 q046 조사

- 기존 Phase 9~11 run과 `answer_audit`의 q046 행을 원자료로 삼아 반복별 dense 조문, 최종 인용, outcome/state, 필수 표현 결과를 한 표로 재정리한다. `retrieved_refs`, `retrieval_params`, `citations_resolved`, `answer`, `generation_attempts`, `failed_generations`를 확인한다.
- 각 반복의 검색 결과에서 프롬프트를 결정적으로 재구성하고 저장된 `prompt_hash`와 대조한다. 대조가 불가능한 필드는 원자료 부재로 기록한다. 생성 구현·재호출 없이 context의 dense/cross 구분, citation 검증 입력, refusal 판정 입력, provider/model 설정의 기록 가능 여부를 확인한다.
- 원자료에 없는 token 확률, 내부 sampling seed, 모델의 숨은 상태는 추정하지 않는다. 확인 못 함으로 기록한다.
- 조사 결과가 재현 가능한 코드 결함을 가리킬 때만 후속 변경안을 제시하며, 이번 Phase의 exit criterion은 원인 확정이나 수정 완료가 아니다.

근거: `docs/evaluation/phase11_sanction_candidate_control_2026-12-14.md` §4와 `eval/runs/*.json`; `src/labor_ai/retrieve/pgvector.py`는 검색 결과의 distance/similarity와 origin을 반환하지만 생성 변동 원인 자체를 증명하지 않는다.

## 4. 구현 순서

1. Claude가 현재 DB URL/config fixture의 실제 연결 경로를 읽고, 테스트·평가·개발의 충돌 지점을 구현 노트에 기록한다. `.env`는 읽지 않는다.
2. 6개 테스트 하위 `conftest.py`와 `tests/api/` connection fixture를 점검·통합하고, 전용 테스트 DB 연결과 fixture lifecycle을 추가한다. 개발 DB fallback은 명시적으로 실패시킨다. 첫 빈 DB 실행에서 드러난 실제 데이터 의존은 구현 노트에 기록한다.
3. 평가 DB 분리는 구현하지 않는다. 기존 평가 audit 행은 run 파일의 `request_id`로 식별·정리할 수 있는지 확인하고, 이 범위 제외 결정을 구현 노트에 남긴다.
4. 전용 테스트 DB에서 autovacuum을 끄고 롤백 N회 통제 실험을 실행한다. 각 조건의 반환 건수를 기록한 뒤 VACUUM 후 같은 검색을 재측정하고, 결과를 지지·기각·미결정으로 분류한다.
5. 과억제 후보 0단계를 **생성 모델 호출 없이, 임베딩 호출만** 수행하여 실행하고 후보 승격 여부를 결정한다. 확인된 후보는 `eval/dataset.jsonl`에 독립 문항으로 추가하고, 이번 Phase에서 `--repeats 3` 생성 평가까지 수행한다. q046은 원자료 조사만 한다.
6. q046 `answer_audit` 원자료를 조사하고, 프롬프트 재구성과 `prompt_hash` 대조 결과를 남긴다. 생성 재호출·prompt/model 변경은 하지 않는다.
7. Claude가 구현 파일·명령·결과를 `docs/05_implementation/13_phase12.md`에 기록하고, Codex가 리뷰할 상태로 넘긴다.

## 5. 측정 설계

### 5.1 격리·간헐 실패

- 동일 fixture·동일 검색 입력에 대해 기존 개발 DB 경로와 전용 테스트 DB 경로를 별도 조건으로 기록한다. 기존 경로를 의도적으로 유지할 수 없으면 과거 Phase 11 관찰값을 baseline으로 인용하고 새 조건만 측정한다.
- 각 조건에서 테스트 명령, 반복 횟수, 통과/실패 수, 반환된 dense 행 수, DB 식별자(비밀값 제외), PostgreSQL/pgvector 이미지 tag 또는 digest를 기록한다.
- 전용 DB에서 autovacuum off, 롤백 N회별, VACUUM 후의 결과를 별도 묶음으로 기록한다. 반환 건수와 테스트 통과·실패를 함께 적고, 실험은 전용 테스트 DB에서만 수행했음을 확인한다.
- 평가 DB 분리는 측정 대상에서 제외한다. 평가 audit은 run 파일의 `request_id`로 식별 가능한지와 정리 절차만 확인하며, 실측 행 수는 `docs/evaluation/phase12_*.md`에만 기록한다.

### 5.2 과억제 0단계

- 후보별로 dense top-k와 cross-article 추가분을 분리하고, `q041` 같은 보강 유지 사례와 Phase 11에서 과억제가 미측정이라고 남긴 사례를 섞어 판정 기준을 검증한다.
- 판정 결과는 `confirmed_missed_sanction`, `not_confirmed`, `insufficient_source` 중 하나로 기록한다. `insufficient_source`는 새 평가 문항으로 사용하지 않는다.
- 생성 모델 호출, refusal/citation 생성 점수, 성능 향상률은 0단계 측정에 포함하지 않는다. 임베딩 호출은 허용하며 그 모델 tag와 검색 파라미터를 기록한다.

### 5.3 q046

- Phase 9~11 run의 q046 반복별 outcome/state, 인용 조문, 필수 표현, dense rank를 동일 스키마로 비교한다.
- `answer_audit` 행과 검색 입력으로 프롬프트를 재구성하고 `prompt_hash`와 대조한다. 원문·입력 일부가 재구성되지 않으면 해당 필드만 “원자료 부재”로 분류한다. generation 재호출은 사용자 승인 없이는 하지 않으며, 이번 계획의 필수 측정도 아니다.

## 6. 위험과 완화

| 위험 | 완화 |
|---|---|
| 테스트 설정이 전용 DB를 가리키지 않고 개발 DB fallback으로 돌아감 | 6개 하위 `conftest.py`와 `tests/api/`의 연결 대상을 검사하고, 필수 연결값 누락 시 실패시킨다. 실제 변수명은 구현 전 확인한다. |
| 평가 DB 분리 범위가 운영 아키텍처 변경으로 커짐 | 평가 DB 분리는 제외하고, run의 `request_id` 기반 audit 식별·정리 절차만 둔다. |
| VACUUM 후 우연히 통과해 HNSW 인과로 오해함 | autovacuum off·롤백 N회·VACUUM 후 재측정의 통제 조건을 모두 기록하되, 인덱스 내부 원인 확정 문구는 금지한다. |
| 과억제 후보의 정답 조문을 문서 기억으로 판정함 | 동일 version의 provision title/text와 기존 gold를 함께 확인하고, 근거가 없으면 후보 승격을 막는다. |
| q046 변동을 억제 규칙 효과로 잘못 귀속함 | q046은 이번 Phase에서 생성 규칙을 바꾸지 않고, dense/cross 및 검색 비실행 경로를 분리해 보고한다. |
| 과억제 0단계가 생성 호출로 오염됨 | 단계 명령과 기록에서 “생성 모델 호출 없이, 임베딩 호출만”을 검사하고 생성 관련 평가지표를 제외한다. |

## 7. 사용자 결정 필요

사전 검토의 Claude 권고와 Codex 반영 권고를 나란히 적고, 합의되거나 범위에서 제외된 항목은 사용자 결정에서 제거했다.

| 남은 결정 | Claude 권고 | Codex 권고 | 현재 계획의 기본값 |
|---|---|---|---|
| Phase 12 범위 승인 | 테스트 DB 격리, HNSW 통제 실험, 과억제 0단계, q046 조사 | 동일 범위로 승인 | 사용자 승인 완료·구현 중 |
| 테스트 DB 경계 | 같은 서버의 별도 데이터베이스 | 별도 데이터베이스를 기본값으로 하되, 실제 권한·연결 경로 확인 후 확정 | 별도 DB, 구현 전 검증 |
| 과억제 후보 확인 시 문항·반복 평가 | 이번 Phase에 독립 문항 추가와 `--repeats 3` 진행 | 후보 확인 시 `eval/dataset.jsonl`을 별도 변경하고 생성 반복 평가까지 진행 | 사용자 승인 완료·이번 Phase에 포함 |
| q046 생성 재호출·prompt/model 실험 | 조사 후 별도 승인 | 이번 Phase에서는 하지 않고 별도 Phase/승인으로 분리 | 조사만, 재호출 금지 |

평가 DB 분리는 제외하기로 반영했으므로 별도 선택 항목으로 남기지 않는다. `answer_audit` hard failure 또는 별도 평가 저장소 redirect도 이번 Phase의 결정 대상에서 제외하고, run의 `request_id` 기반 식별·정리 절차만 문서화한다.

## 사전 검토 반영 — 2026-12-14

- 항목별 판정은 다음과 같다.

| 사전 검토 항목 | 판정 | 근거 |
|---|---|---|
| §1 테스트 DB 연결 지점과 touches | 수용 | 실제 fixture가 있는 6개 하위 `conftest.py`와 `tests/api/`를 명시하고, 설정 코드 변경은 필요할 때만 허용했다. |
| §2 빈 테스트 DB의 숨은 의존 | 수용 | 스키마만 있는 전용 DB의 첫 실행에서 드러난 실제 데이터 의존을 구현 노트에 기록하도록 구현 순서와 exit criteria에 넣었다. |
| §3 평가 DB 분리 | 수용 | 평가에는 실제 색인이 필요하고 이번 Phase의 핵심 관찰이 아니므로 평가 DB 분리는 제외하되, `request_id` 기반 audit 식별·정리만 남겼다. |
| §4 과억제 0단계 호출 경계 | 수용 | “생성 모델 호출 없이, 임베딩 호출만”으로 명시하고 생성 관련 지표를 제외했다. |
| §5 q046 원자료 | 수용 | `answer_audit` 필드 확인, 검색 결과 기반 프롬프트 재구성, `prompt_hash` 대조를 필수 조사로 반영했다. |
| §6 HNSW 통제 실험 | 부분 수용 | autovacuum off, 롤백 N회, 반환 건수, VACUUM 후 재측정을 전용 테스트 DB에서 수용했다. 다만 결과는 운영 가설의 지지·기각·미결정으로만 기록하고 HNSW 내부 원인을 확정하지 않는다. |
| §7 사용자 결정 항목 | 수용 | Claude 권고와 Codex 권고를 병기하고, 평가 DB 분리·audit hard failure처럼 제외된 결정은 남은 항목에서 제거했다. |

- §1은 6개 테스트 하위 `conftest.py`와 `tests/api/`를 touches에 추가하고, 필요할 때만 `src/labor_ai/core/config.py`를 건드리도록 반영했다.
- §2는 빈 테스트 DB 첫 실행에서 드러나는 실제 데이터 의존을 구현 노트에 기록하는 단계를 추가했다.
- §3은 평가 DB 분리를 제외하고 평가 audit 행의 `request_id` 식별·정리만 남겼다.
- §4는 0단계 문구를 “생성 모델 호출 없이, 임베딩 호출만”으로 고쳤다.
- §5는 q046 `answer_audit` 원자료, 프롬프트 재구성, `prompt_hash` 대조를 필수 측정으로 고쳤다.
- §6은 전용 테스트 DB에서 autovacuum off, 롤백 N회, 반환 건수 기록, VACUUM 후 재측정을 하는 통제 실험으로 고쳤다.
- §7은 Claude 권고와 Codex 권고를 병기하고, 평가 DB 분리 등 제외된 항목을 사용자 결정에서 제거했다.

## 0단계 결과와 문항 추가 — 2026-12-14

Claude가 생성 모델 호출 없이 임베딩 호출만으로 과억제 후보를 측정했다. 확인된 후보에서 named·unnamed 질문을 각각 2개씩 골라 기존 문항 뒤에 q055~q058을 추가했으며, 각 문항의 gold 제재 조문과 형량·금액 표현은 조문 본문으로 대조했다. 후보 측정 수치와 이후 `--repeats 3` 결과는 Claude가 평가 문서에 기록한다. q046은 원자료 조사만 수행한다.

