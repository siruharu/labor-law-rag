---
phase: 13
owner: claude
status: final_pass_user_decision_complete
decision: current 유지·narrow 적용 실패로 미적용; seed별 규칙은 다음 Phase의 네 번째 변형으로 측정 후 별도 승인
estimated: 1~2일
entry_criteria:
  - Phase 12가 최종 합격되었고, 사용자가 2026-12-15에 다음 Phase에서 좁은 규칙을 측정한 뒤 적용하기로 결정했다.
  - 현재 Phase 11 억제 규칙은 변경하지 않은 상태로 유지한다.
  - `docs/evaluation/phase12_missed_sanction_stage0.json`의 0단계 자료와 `docs/evaluation/phase12_test_isolation_2026-12-14.md` §3.3의 추정은 측정 결과가 아니라 후보·추정으로 구분한다.
  - Claude가 구현 전에 현재 `cross_article` 경로, 평가 실행 경로, 세 변형을 선택·기록할 방법을 확인한다. 확인되지 않은 API·환경변수·모델명은 계획에서 확정하지 않는다.
exit_criteria:
  - 현재 규칙, 좁은 규칙, 억제 없음의 세 변형을 동일한 색인·기준일·k·embedding tag·질문·반복 조건으로 비교한 원자료가 저장된다. 측정 전에는 기본 동작을 좁은 규칙으로 바꾸지 않는다.
  - 좁은 규칙의 판정이 “같은 `version_id`의 dense seed 안에서 제재 조문이 다른 seed 행위 조문을 실제로 참조할 때만 보강을 억제”로 코드·단위 테스트·실행 기록에 고정된다. seed 밖의 제재 조문, 다른 법령 버전, 단순한 제목 일치만으로는 억제하지 않는다.
  - 비교 결과에 dense refs, cross-article refs, suppression 상태, resolved citations가 문항·반복·시도 단위로 남고, 현재 run 파일과의 호환 여부가 기록된다.
  - 사전 고정한 회귀셋에서 q041형 보강 유지, q054형 불필요한 보강 억제, q055~q058의 제재 gold 도달 여부, q046의 기존 변동을 변형별로 확인한다. q055 gold는 결과 해석 전에 원문과 질문 의미를 재검토하고 판정 상태를 기록한다.
  - 적용 판정 기준을 모두 충족하지 못하면 현재 규칙을 유지하고, 어느 변형도 안전하게 채택하지 못하면 억제 없음으로 되돌리지 않는다. 적용 또는 보류의 근거와 되돌리기 방법이 평가 문서에 남는다.
  - 구현·측정 결과가 `docs/05_implementation/14_phase13.md`와 `docs/evaluation/phase13_*.md`에 실제 명령·환경·결과와 함께 기록되고 Codex 리뷰가 가능한 상태로 넘겨진다.
  - `make check` 및 Phase 13 관련 테스트가 Claude의 실행 기록에 남는다. 이 계획서는 수치 목표를 선언하지 않으며, 수치는 `docs/evaluation/` 산출물에서만 인용한다.
touches:
  - src/labor_ai/retrieve/pgvector.py
  - src/labor_ai/query/service.py
  - src/labor_ai/core/config.py
  - .env.example
  - tests/retrieve/
  - tests/query/
  - tests/eval/
  - eval/run.py
  - eval/*.py
  - eval/runs/*.json
  - docs/05_implementation/14_phase13.md
  - docs/evaluation/phase13_*.md
  - docs/learning/*.md
learning_notes:
  - docs/learning/narrow_sanction_suppression_measurement.md
---

# Phase 13 — 좁은 제재 조문 억제 규칙 측정 후 적용

> 최종 결정 (2026-12-15): `current`를 유지하고 `narrow`는 적용 실패로 미적용한다. seed별 규칙은 다음 Phase에서 네 번째 변형으로 같은 방법·같은 적용 기준으로 측정하며, 기본값 변경은 측정 뒤 별도 승인한다. HNSW 통제 실험 스크립트 보존, q055 외부 원문 대조, run 스키마 표기 개선은 후속 과제로 이월한다.

## 1. 범위와 근거

이번 Phase의 목적은 Phase 11의 전면 억제 규칙을 곧바로 교체하는 것이 아니라, 좁은 후보를 현재 규칙 및 억제 없음과 같은 조건에서 측정하고 적용 여부를 결정하는 것이다. 승인 전까지 운영 기본값은 Phase 11 규칙으로 유지한다.

근거는 다음으로 한정한다.

- `docs/review/2026-12-14_phase12_codex_review.md` §5 및 재리뷰 §2·§4: 현재 규칙의 선택적 보존, 재현 스크립트·run 스키마 보강·q055 재검토 후속 과제, 다음 Phase에서 좁은 규칙을 측정한 뒤 적용하라는 권고.
- `docs/evaluation/phase12_test_isolation_2026-12-14.md` §3, 특히 §3.3: 0단계 236개 기계 생성 질문에서 현재 규칙이 필요한 보강을 억제했다는 측정과, 좁은 규칙 효과는 아직 구현·생성 측정하지 않은 추정.
- `docs/evaluation/phase12_missed_sanction_stage0.json`: 0단계 원자료. 이 파일의 관찰값만 출처로 사용하며, 추정된 좁은 규칙 결과를 실측값처럼 사용하지 않는다.
- `docs/05_implementation/13_phase12.md` §8: 정식 `eval/` 스크립트, run의 retrieved/resolved 기록, q055 gold, q046 실험, VACUUM 권한·비용 문서화 후속 과제.
- 현재 `src/labor_ai/retrieve/pgvector.py`, `src/labor_ai/query/service.py`, `eval/run.py`: 제재 제목·`referenced_articles`, seed 억제, `retrieval_origin`, audit의 retrieved/citations와 평가 결과의 현재 저장 경계를 확인하는 기준.

Phase 12 평가 문서의 생성 수치는 그 문서에서만 인용한다. 예를 들어 236개·63개와 q055~q058의 반복 결과는 `docs/evaluation/phase12_test_isolation_2026-12-14.md` §3에 기록된 관찰이며, 이번 Phase의 성능 보장이나 목표 수치가 아니다.

## 2. 변형 계약

세 변형은 이름과 의미를 측정 산출물에 그대로 기록한다.

변형 선택은 `Settings`의 측정용 설정 필드로 고정한다. 필드명은
`cross_article_suppression`으로 하고 허용값은 `current`, `narrow`, `none`으로
제한하며 기본값은 `current`로 둔다. `eval/run.py`는 실행 시 이 값을 명시적으로
기록하고, `answer_audit.retrieval_params`에도 같은 변형명을 남긴다. `none`은
비교 측정을 위한 값이며 운영 기본값으로 선택하지 않는다. `.env.example`에는
측정용 설정이라는 설명과 기본값만 기록하고, 비밀값이나 실제 `.env` 내용은
읽거나 저장하지 않는다.

| 변형 | 정의 | 기본값 변경 |
|---|---|---|
| `current` | 현재 Phase 11 규칙. `context_seed_chunks` 안에 같은 version의 제재 조문이 하나라도 있으면 모든 cross-article 보강을 억제한다. | 없음 |
| `narrow` | 같은 `version_id`의 dense seed 중 제재 조문이 있고, 그 제재 조문의 `referenced_articles`가 같은 seed 안의 비제재 행위 조문 번호와 교집합을 가질 때만 해당 질의의 보강을 억제한다. 그 밖에는 기존 후보 보강을 허용한다. | 측정 중에는 없음 |
| `none` | seed 안의 제재 조문 존재 여부로 보강을 억제하지 않는다. 기존 참조 후보·동일 version·중복 제거·max cap만 적용한다. | 측정 중에는 없음 |

세부 판정은 다음처럼 고정한다.

1. seed는 현재 코드와 같은 `context_seed_chunks` 범위의 **dense** 결과이며, cross-article로 추가된 조문은 seed가 아니다.
2. 제재 조문은 기존 `is_sanction_title()` 판정을 사용한다. `양벌규정` 처리, 제목 정규식, 참조 조문 parser를 이번 Phase의 별도 품질 개선 과제로 확장하지 않는다.
3. 좁은 규칙은 제재 seed와 비제재 seed가 같은 `version_id`이고, 제재 본문이 비제재 seed의 `article_no`를 실제로 참조할 때만 억제한다. 조문 번호가 우연히 같거나 다른 법령·버전의 조문을 참조하는 경우는 억제 사유가 아니다.
4. 제재 seed가 여러 개면 하나라도 위 조건을 만족할 때 `narrow`는 억제한다. 조건을 만족하지 않는 제재 seed만 있는 경우에는 보강 후보를 계산한다.
5. 세 변형에서 dense 검색, 후보 최대 개수, similarity threshold, prompt, provider/model, 생성 설정을 바꾸지 않는다. 변형은 후보 억제 결정만 다르게 한다.

## 3. 후속 과제의 범위 판정

| 후속 과제 | 이번 Phase | 근거 |
|---|---|---|
| 0단계·통제 실험 스크립트를 `eval/` 정식 산출물로 보존 | 포함 | 이번 Phase의 세 변형 비교를 재현하려면 질문 생성·dense/cross 분리·원자료 저장 경계가 필요하다. 생성 모델 호출 없이 임베딩만 쓰는 stage0와 생성 평가 실행을 분리하고, 기존 결과 파일을 덮어쓰지 않는다. Phase 12 평가 문서 §3.3의 추정은 이 스크립트의 출력으로 대체하지 않고 별도 재측정한다. |
| run에 `retrieved_refs`·`resolved citations` 저장 | 포함 | 현재 `eval/run.py`는 retrieved와 cited를 결과에 포함하지만, 반복 시도와 audit의 resolved 값을 동일한 명시 스키마로 보존하는 계약이 필요하다. 기존 run을 파괴하지 않고 새 필드를 추가하며, 누락된 과거 필드는 “원자료 부재”로 읽는다. |
| q055 gold 재검토 | 포함 | Phase 12 평가 문서 §3.2에서 보강 유무와 별개로 질문 의미·gold 조문 대응이 결과에 영향을 준다. 법령 원문·조문 제목·본문과 질문의 “처벌” 범위를 대조하고 `confirmed`, `revised`, `insufficient_source` 중 하나로 기록한다. gold 변경은 승인된 별도 dataset 변경으로만 한다. |
| q046 temperature·근거 순서 실험 | 제외 | Phase 12의 q046 조사는 동일 prompt hash를 확인했지만, temperature·근거 순서는 생성 원인 실험이며 억제 규칙 변형의 retrieval 효과와 교란된다. 모델 재호출 비용과 별도 승인 범위가 필요하므로 이번 MVP 규칙 판정의 필수 조건으로 넣지 않는다. q046은 변형별 retrieved/resolved/citation 결과와 기존 변동을 관찰하는 회귀 문항으로만 유지한다. |
| VACUUM 권한·비용 문서화 | 제외 | Phase 12에서 다룬 테스트 DB/HNSW 유지보수의 운영·권한·비용 문제는 이번 제재 규칙 비교의 원인 변수가 아니다. 운영 정책을 새로 결정하지 않고, 이번 Phase의 평가 DB·fixture에 VACUUM을 추가하지 않는다. 권한 오류가 실제 측정을 막으면 실패 원인만 기록하고 별도 DB 유지보수 Phase로 넘긴다. |

## 4. 회귀셋과 측정 지표

측정 전에 아래 회귀셋과 분류 규칙을 변경하지 않는다. q055 gold가 `insufficient_source`이면 q055는 gold 회귀 판정에서 제외하고, 그 사실 자체를 적용 판정의 보류 조건으로 기록한다.

| 묶음 | 문항 | 보호할 관찰 |
|---|---|---|
| 보강 유지 | q041 | seed에 정답 제재 조문이 없고 참조 보강이 필요한 경우 후보가 유지되는지 확인 |
| 불필요한 보강 억제 | q022, q051, q052, q053, q054 | dense seed에 이미 제재 근거가 있거나 Phase 11에서 무관 후보가 문제였던 경우 후보가 추가되지 않는지 확인 |
| 과억제 회복 | q055, q056, q057, q058 | gold 제재 조문이 dense에 없을 때 `narrow`가 `none`과 같은 후보·gold 도달 기회를 회복하는지 확인. q055는 gold 재검토 후 확정 |
| 생성 변동 통제 | q046 | 변형에 따라 검색 근거·resolved citation이 달라지는지와 기존 생성 분포를 분리 기록. temperature 원인 실험은 하지 않음 |

문항별·반복별로 다음을 기록한다.

- 검색: dense refs의 순서·similarity·origin, cross-article refs의 출처 조문·reason, cross count, suppression flag, dropped count, gold가 dense/cross 어느 경로에 있는지.
- 인용: `retrieved_refs`, 생성 답변의 cited refs, audit에서 resolved된 citation, citation precision/recall, expected phrase hit, outcome/state, refusal correctness.
- 변형 비교: `current` 대비 `narrow`의 회복·보존·새 무관 후보, `none` 대비 `narrow`의 도달 범위. 전체 평균 하나로 결론 내리지 않고 회귀셋 문항별 판정을 우선한다.
- 재현성: dataset hash, 코드 revision, DB/index 식별자, 기준일, k, threshold, seed 크기, embedding/LLM tag, 변형 이름과 실행 명령. 비밀값·`.env` 내용은 저장하지 않는다.

생성 모델이 없는 stage0는 검색 지표만 기록한다. 생성 측정은 고정 회귀셋에 대해서만 `eval/run.py --repeats 3`을 사용하고, 반복 수 자체를 일반화 근거로 삼지 않는다.

## 5. 구현·측정 순서

1. Claude가 현재 코드의 억제 입력·출력, `eval/run.py`의 결과 구조, audit join 경로를 확인하고 구현 노트에 변경 전 계약을 기록한다. `.env`는 읽지 않는다.
2. 현재 stage0 자료를 덮어쓰지 않는 정식 `eval/` 스크립트를 추가한다. 입력 후보·기준일·검색 파라미터·embedding tag를 명시하고, 생성 호출 없이 임베딩·검색만 수행하도록 경계를 둔다. 원자료 JSON과 실행 요약의 위치를 정한다.
3. `pgvector.py`에 세 변형을 선택할 수 있는 내부 계약을 추가하고, 기본 실행 경로는 `current`로 유지한다. `narrow`는 위 §2의 version·seed·참조 교집합만 사용한다. `none`은 비교용으로만 노출하며 기본값으로 설정하지 않는다.
4. `tests/retrieve/`와 필요한 `tests/query/`에 같은 version·다른 version·seed 안팎·다중 제재 seed·max/off 경계를 테스트한다. q041/q054 의미는 실제 fixture로 확인하고 조문 번호를 제목만으로 하드코딩하지 않는다.
5. `eval/run.py`의 새 run에 retrieved refs와 resolved citations를 attempt 단위로 저장한다. 기존 JSON을 재작성하지 않고, 과거 파일을 읽을 때 없는 필드는 원자료 부재로 구분한다.
6. q055 gold를 먼저 재검토한다. `confirmed`일 때만 q055를 gold 회귀셋에 넣고, `revised`이면 승인된 dataset hash를 새로 만들며, `insufficient_source`이면 적용 판정을 보류한다.
7. 동일한 DB·index·dataset·모델·k·생성 설정에서 `current`, `narrow`, `none`을 순서 효과가 생기지 않도록 실행 순서를 사전에 고정해 stage0와 회귀셋 생성 측정을 남긴다. 현재 규칙을 먼저 보존하고, 각 variant run은 별도 파일로 둔다.
   - 생성 측정 전 58문항 전체를 stage0로 검색해 변형별 cross 후보가 달라지는 문항을 식별한다. dense refs가 변형 간 다르면 해당 문항은 원자료 불충분으로 분류하고, dense가 동일한 문항과 사전 고정된 회귀셋에 한해 생성 측정을 한다.
   - 반복 시도마다 request_id로 audit의 suppression, retrieved_refs, citations_resolved를 join하며, run JSON의 첫 시도와 `repeats.attempts[]`에 동일한 검색·인용 필드를 남긴다.
8. 결과를 아래 적용 판정에 대입한다. 조건을 충족하면 별도 사용자 승인 후에만 `narrow`를 기본값으로 바꾼다. 미충족이면 코드 기본값을 유지하고, 어떤 조건에서 실패했는지 기록한다.

좁은 규칙의 경계는 구현 전에 다음처럼 고정한다. 자기 조문 참조(`target == article_no`)는 기존 parser처럼 제외한다. seed 안의 제재 조문도 `none`과 동일하게 출발 조문으로 처리한다. 행위 조문 seed는 `is_sanction_title()`이 거짓인 항목으로 정의하며, 양벌규정의 세부 분류를 새로 만들지 않는다. 교집합과 후보 비교의 키는 `(version_id, article_no)`이고, 다른 법령 또는 다른 버전의 같은 조 번호는 일치로 보지 않는다.

## 6. 적용·되돌리기 판정 기준

다음 조건은 측정 전에 고정한다.

### 적용 허용 조건

`narrow`를 기본값으로 적용하려면 모두 충족해야 한다.

1. 좁은 규칙 판정과 세 변형의 원자료가 재현 가능하고, 세 변형의 환경·질문·파라미터가 동일하다.
2. q041형 보강 유지 사례에서 `narrow`가 필요한 cross 후보를 잃지 않는다.
3. q022·q051~q054 보호 사례에서 `narrow`가 현재 규칙보다 무관한 cross 제재 조문을 새로 추가하지 않는다. dense gold 자체를 삭제하는 변경은 허용하지 않는다.
4. gold가 확인된 q055~q058에서 `narrow`가 현재 규칙의 확인된 missed-sanction을 회복하거나 적어도 `none`과 같은 후보 도달 기회를 만든다. 이 조건은 다음 두 층으로 독립 판정한다.
   - 후보 층: `narrow`의 cross 후보 집합이 같은 질의의 `none` 후보 집합의 부분집합인지 확인한다. 이 검사는 좁은 규칙이 새로운 후보 경로를 만들지 않았음을 뜻하며, `narrow`가 `none`과 같은 후보를 선택해야 한다는 뜻은 아니다.
   - 생성 층: 답변이 인용한 제재 조문 중 gold가 아닌 다른 행위의 제재 조문 수가 `current`보다 늘지 않는지 확인한다. 후보가 context에 들어왔다는 사실만으로 생성 인용 회귀를 판정하지 않는다.
5. 회귀셋에서 `narrow`가 `current`보다 불리한 보호 문항별 citation/state/outcome 회귀를 만들지 않는다. 반복 결과가 섞이면 “회귀 없음”, “회귀 있음”, “불충분” 중 하나로만 기록한다.
6. q055 gold 상태가 `confirmed` 또는 승인된 `revised`이고, `retrieved_refs`·resolved citations·변형 metadata가 누락되지 않는다.

### 보류·되돌리기 기준

- 위 조건 중 하나라도 “회귀 있음”, “무관 후보 확인”, “원자료 불충분”이면 기본값을 바꾸지 않고 현재 규칙을 유지한다.
- 이미 `narrow`를 적용한 뒤 보호 문항 회귀, 무관 제재 인용, audit/run 스키마 누락이 발견되면 동일 설정에서 `current`로 되돌리고, 관련 run과 원인 분류를 보존한다. 억제 없음으로의 전체 되돌리기는 별도 사용자 승인 없이는 하지 않는다.
- `none`은 비교 기준이지 자동 fallback이 아니다. `narrow`와 `current` 모두 판정 불충분이면 Phase 11 규칙을 유지하고 다음 실험을 별도 승인받는다.

## 7. 위험과 완화

| 위험 | 완화 |
|---|---|
| Phase 12의 좁은 규칙 추정을 실측값으로 오해 | stage0와 생성 평가를 새로 실행하고, 추정값은 baseline 참고로만 표시한다. |
| 제재 seed가 다른 행위 seed를 참조하는지 법령 버전 없이 판정 | `version_id`와 provision 본문·제목을 함께 확인하고, 근거가 없는 후보는 `insufficient_source`로 둔다. |
| q055 gold 오류가 규칙 회귀로 보임 | 생성 측정 전에 원문·질문·gold를 재검토하고 상태를 고정한다. |
| 생성 변동을 retrieval 규칙 효과로 잘못 귀속 | retrieved/cross/resolved와 outcome/citation을 분리 저장하고 q046 temperature 실험은 이번 Phase에서 하지 않는다. |
| 세 변형 run의 설정이 달라짐 | dataset hash·DB/index·모델·k·threshold·seed·실행 순서를 사전 고정하고 각 run metadata를 검증한다. |
| 정식 스크립트가 평가 DB를 오염 | Phase 12의 평가 audit 식별·정리 절차를 따르고, run의 request_id를 보존한다. 평가 DB 분리는 이번 Phase 범위에 넣지 않는다. |

## 8. 사용자 결정 필요

1. 본 계획의 Phase 13 범위(세 변형 측정, 정식 stage0 스크립트, run의 retrieved/resolved 보강, q055 gold 재검토)를 승인할지.
2. 좁은 규칙의 정확한 억제 조건(같은 version의 제재 seed가 같은 seed 행위 조문을 실제로 참조할 때만 억제), 설정 필드 `cross_article_suppression`의 세 값, `current` 기본값에 동의할지.
3. 적용 허용 조건 4를 후보 층(좁은 후보가 none의 부분집합)과 생성 층(비gold 제재 인용이 current보다 증가하지 않음)으로 나누어 판정하고, 적용 허용 조건을 모두 충족한 경우에만 `narrow`를 기본값으로 변경할지.
4. q055 gold가 `revised`로 판정될 때 승인된 새 dataset hash로 회귀셋을 갱신할지. `insufficient_source`이면 적용 판정을 보류하는 기본값을 승인할지.
5. q046 temperature·근거 순서 실험과 VACUUM 권한·비용 문서화를 이번 Phase에서 제외하고 각각 별도 후속 Phase로 두는 범위 결정을 승인할지.

사용자는 2026-12-15에 위 1~5 항목을 모두 승인했다. 단, `narrow`를 기본값으로 변경하는 것은 측정 뒤 별도 승인을 받는다.

## 사전 검토 반영

Claude의 `docs/analysis/CODEX_REVIEW.md` 「Phase 13 계획 사전 검토 (Claude, 2026-12-15)」 §1~§8을 코드·평가 원자료와 대조해 독립 판정했다. 이 절의 판정은 계획 수정에 반영했으며, 사용자는 2026-12-15에 §8의 1~5 항목을 모두 승인했다. 단, `narrow`를 기본값으로 변경하는 것은 측정 뒤 별도 승인을 받는다.

| 사전 검토 항목 | 판정 | 근거 및 반영 |
|---|---|---|
| §1 적용 허용 조건 4가 측정 전에 실패하는 문제 | 수정 수용 | `docs/evaluation/phase12_test_isolation_2026-12-14.md` §3.2의 q056·q057에서 억제 없음 경로가 정답과 다른 제재 조문을 함께 붙였고, 색인 본문 대조에서도 해당 조문이 질문의 행위 조문을 참조하지 않는다. 따라서 기존의 단일 조건은 `narrow`가 `none` 후보를 일부 선택하는 순간 사전 실패한다. 조건 4를 후보 층(좁은 후보가 none의 부분집합)과 생성 층(비gold 제재 인용이 current보다 증가하지 않음)으로 분리했다. |
| §2 변형 선택 방법과 touches 부족 | 수정 수용 | `src/labor_ai/retrieve/pgvector.py`에는 현재 전면 억제만 있고, `eval/run.py`는 변형 선택 필드와 반복별 검색·resolved citation을 저장하지 않는다. 설정 필드 `cross_article_suppression=current\|narrow\|none`을 도입하는 구현 경로를 확정하고 `src/labor_ai/core/config.py`, `.env.example`, `tests/eval/`을 touches에 추가했다. 기본값은 current, none은 측정용으로 고정했다. |
| §3 run 파일에 없는 값과 가져올 곳 | 수용 | `eval/run.py`의 `ItemResult`는 첫 시도의 retrieved/cited만 저장하고, 반복 summary에는 cited만 남긴다. API 응답에는 suppression/resolved가 없고 audit에 있으므로 request_id 기반 audit join을 확장해 attempt 단위 필드를 기록한다. API 계약 자체는 변경하지 않는다. |
| §4 세 변형 dense 결과 동일성 | 수용 | 세 변형은 dense 뒤의 억제 결정만 달라져야 한다. stage0는 한 번 얻은 dense seed에서 세 변형을 계산하고, 생성 측정 전 문항별 dense refs·version을 비교해 다르면 원자료 불충분으로 분류하도록 구현·평가 순서에 반영한다. |
| §5 회귀셋과 q051·전체 검색 범위 | 부분 수용 | q051의 flag 변화만으로 회귀를 판정하지 않고 실제 cross refs·citation을 비교하도록 반영한다. 생성 전 58문항 전체를 stage0로 비교해 변형별 후보가 달라지는 문항을 고정 회귀셋에 추가하는 절차도 반영한다. 다만 추가 문항의 생성 반복은 사전 고정 규칙과 사용자 승인 범위 안에서만 수행한다. |
| §6 q055 gold와 질문 의미 | 수용 | 색인 본문 조회에서 q055 gold 제110조가 제26조를 참조하는 것은 확인했지만, Phase 12에서 보강 뒤에도 모델이 제26조만 인용한 관찰이 있어 gold와 질문 의미를 별도로 `confirmed`/`revised`/`insufficient_source`로 고정한다. `insufficient_source`이면 적용 판정을 보류한다. |
| §7 좁은 규칙의 세부 경계 | 수용 | 자기 조문 참조 제외, seed 안 제재 조문도 기존 none 동작대로 출발점으로 허용, 행위 조문을 `is_sanction_title()`이 거짓인 seed로 정의, 교집합을 `(version_id, article_no)` 단위로 계산하도록 세부 판정에 명시한다. |
| §8 사용자 결정 항목 | 수정 수용 | 범위·정확한 억제 조건·적용/되돌리기 기준·q055 상태·q046/VACUUM 제외를 사용자 결정으로 유지하고, §2에서 확인된 설정 노출과 §1의 2층 조건을 결정 문항에 추가했다. |

### 사용자 승인 전 상태

- 사용자는 2026-12-15에 §8의 1~5 항목을 모두 승인했으며, 계획 `status`는 `ready_for_implementation`으로 전환한다.
- 세 변형의 설정 필드와 `current` 기본값, 조건 4의 2층 판정은 승인된 범위에 따라 구현·측정을 진행한다.
- `narrow`를 기본값으로 변경하는 것은 측정 뒤 별도 승인 후에만 허용한다.

