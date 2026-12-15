---
phase: 14
owner: claude
status: ready_for_implementation
estimated: 1~2일
entry_criteria:
  - Phase 13이 current 유지·narrow 적용 실패로 종료되었고, 사용자가 2026-12-15에 seed별 억제 규칙을 네 번째 변형으로 측정하기로 승인했다.
  - 운영 기본값 `cross_article_suppression=current`를 유지한다. 측정 전후에 기본값을 변경하지 않는다.
  - Phase 13의 검색 원자료·생성 측정 방법·적용 판정 기준을 재사용하고, 기존 Phase 13 원자료를 덮어쓰지 않는다.
  - `.env`는 읽지 않으며, 확인되지 않은 API·모델명·버전·명령어를 계획에서 확정하지 않는다.
exit_criteria:
  - 236개 기계 생성 질문과 58문항 질문셋에 대해 동일한 dense 결과에 `current`, `narrow`, `none`, `per_seed` 네 변형을 적용한 새 stage0 원자료가 저장된다.
  - 변형 간 cross 후보, `cross_article_suppressed`, dropped, gold 도달 여부가 문항별로 비교 가능하고 Phase 13 원자료는 보존된다.
  - 후보가 달라지는 고정 11문항(q022,q041,q046,q051~q058)에 대해 `current`와 `per_seed`를 같은 생성 설정·같은 세션·`--repeats 3`으로 측정한 새 원자료가 저장된다.
  - Phase 13 §6의 조건 1~6과 조건 4의 후보 층·생성 층을 변경 없이 `per_seed`에 적용하고, 충족·미충족·불충분을 문항별로 기록한다.
  - `per_seed`를 기본값으로 변경하지 않고, 적용 또는 보류의 근거와 되돌리기 방법을 평가 문서에 남긴다.
  - 구현·측정 명령, 환경 태그, dataset/index 식별자, revision 및 dirty 상태가 Claude의 구현·평가 기록에 남아 Codex 리뷰가 가능하다.
  - 수치 목표나 성능 보장을 계획서에 선언하지 않는다. 수치는 `docs/evaluation/` 또는 `eval/runs/`의 실제 산출물에서만 인용한다.
touches:
  - src/labor_ai/core/config.py
  - src/labor_ai/retrieve/pgvector.py
  - .env.example
  - tests/retrieve/
  - tests/eval/
  - eval/sanction_stage0.py
  - eval/run.py
  - eval/runs/phase14_*.json
  - docs/05_implementation/15_phase14.md
  - docs/evaluation/phase14_*.md
learning_notes:
  - docs/learning/per_seed_sanction_suppression_measurement.md
---

# Phase 14 — seed별 제재 조문 억제 규칙 측정

## 1. 범위와 근거

이번 Phase는 Phase 13의 `current`, `narrow`, `none`을 변경하지 않고, seed 전체를 질의 단위로 억제하지 않는 `per_seed`를 네 번째 변형으로 구현·측정하는 범위다. 사용자 승인 범위에 따라 측정 결과가 나온 뒤에도 기본값은 `current`로 둔다. `per_seed`의 기본값 적용은 별도 사용자 승인 없이는 하지 않는다.

근거는 다음으로 한정한다.

- `docs/evaluation/phase13_narrow_suppression_2026-12-15.md` §1: `narrow`가 여전히 잃는 10개와, seed 안 제재 조문이 질문 조문이 아닌 다른 seed를 참조하는 실패 모양.
- 같은 문서 §5: `narrow`는 Phase 13 §6의 적용 기준 4를 충족하지 못했고 current 유지가 판정된 사실.
- 같은 문서 §6: `per_seed` 계산은 조문 번호만 사용한 추정이며 실제 chunk·cap·생성 측정이 아니므로 새 측정이 필요하다는 한계.
- `docs/review/2026-12-15_phase13_codex_review.md` §6~§8: 네 번째 변형의 별도 측정, current 유지, none 자동 fallback 금지, 별도 사용자 승인 원칙.
- `docs/05_implementation/14_phase13.md` §5~§8: 기존 구현·원자료·후속 과제의 경계.

이번 Phase는 기존 Phase 13 원자료를 재집계해 실측값으로 승격하지 않는다. 새 실행의 원자료와 실행 revision을 별도 파일로 보존한다.

## 2. 네 변형 계약

변형 이름은 `current`, `narrow`, `none`, `per_seed`로 고정한다. 설정의 기본값은 계속 `current`다. `current`, `narrow`, `none`의 정의와 후보 조회·동일 version·중복 제거·순서·`cross_article_max_articles` 상한은 Phase 13 계약을 그대로 유지한다.

`per_seed`는 다음 순서로 판정한다.

1. seed는 현재 코드와 같은 `context_seed_chunks` 범위의 dense 결과다. cross_article로 추가된 조문은 seed가 아니다.
2. seed 안에서 `is_sanction_title()`이 참인 조문을 제재 seed로 분류한다. 제재 seed 자신은 따라갈 seed 후보에서 제외한다.
3. 각 제재 seed가 참조하는 같은 `version_id`의 비제재 seed는 이미 seed 안 제재 조문으로 답해지는 seed로 보고 후보에서 제외한다. 제재 seed가 참조하지 않는 비제재 seed는 제외하지 않는다.
4. 남은 비제재 seed만 기존 후보 규칙으로 처리한다. 후보는 같은 version에서 찾고 dense에 이미 있는 조문을 제외한다. 먼저 cap 적용 전 후보 집합을 기존 순서로 확정한 뒤, 최종 반환에는 기존 `cross_article_max_articles` 상한을 적용한다.
5. `cross_article_suppressed`는 규칙 적용 전 따라갈 비제재 seed가 있었지만 2~3의 규칙으로 따라갈 seed가 하나도 남지 않은 경우에만 `true`다. 애초에 참조 후보가 없거나, 후보가 남아 정상적으로 처리된 경우에는 `false`다.
6. 제재 seed의 자기 참조, 제재 seed끼리의 참조, 다른 법령·다른 version의 같은 조문 번호는 `per_seed`의 억제 사유가 아니다. 참조 parser와 `is_sanction_title()` 자체의 품질 개선은 이번 범위에 넣지 않는다.

이 정의는 “제재 seed가 참조하는 같은 version의 비제재 seed를 따라가지 않는다”는 사용자 승인 문구를 후보 단위로 구현한 것이다. `per_seed`가 `none`의 cap 적용 전 후보 집합에 없는 조문을 새로 만들면 구현 계약 위반으로 기록하고 측정을 중단한다. cap 때문에 최종 반환 조문 집합이 달라지는 것은 위반으로 보지 않는다.

## 3. 측정 설계

### 검색만

`eval/sanction_stage0.py`를 네 변형으로 확장한다. 236개 기계 생성 질문과 `eval/dataset.jsonl` 58문항을 각각 새 `phase14` 파일로 실행한다. 질문마다 dense 검색은 한 번만 수행하고, 동일한 dense 결과에 네 변형을 적용해 seed 차이로 인한 교란을 제거한다. Phase 13의 `phase13_*` 원자료는 덮어쓰지 않는다.

원자료에는 질문·기준일·dataset hash·DB/index·embedding tag·k·seed 크기·threshold·cross 상한·변형별 dense/cross refs·source·reason·suppression·dropped·gold 분류·실행 revision과 dirty 상태를 남긴다.

### 생성

stage0에서 실제로 붙는 조문이 달라지는 고정 11문항 `q022,q041,q046,q051,q052,q053,q054,q055,q056,q057,q058`을 사용한다. `q046`은 제재 규칙의 후보 차이가 없는 통제 문항으로 유지한다.

생성은 `current`와 `per_seed`를 새로 같은 세션에서 각각 `--repeats 3`으로 실행한다. `none`을 다시 생성 측정하지 않는 이유는 다음과 같다.

- Phase 13에서 `none`의 동일 11문항·3회 원자료가 이미 보존되어 있다.
- 이번 질문의 승인 목적은 `per_seed`의 추가 후보가 `current`와 비교해 안전한지 확인하는 것이며, stage0에서 네 변형의 후보 층을 모두 비교한다.
- 세 번째 생성 변형을 추가하면 모델 변동과 호출 비용이 늘지만 `per_seed` 적용 기준에 필요한 새로운 비교축을 만들지 않는다.

따라서 생성 층의 직접 비교는 새로 같은 세션에서 실행한 `current` 대 `per_seed`로 하고, `none`은 Phase 13 원자료와 이번 stage0의 후보 층 기준으로만 참조한다. 동일 세션의 `current` 재측정은 Phase 13 생성 run을 그대로 baseline으로 간주하지 않기 위한 것이다.

각 attempt에 `retrieved_refs`, cross 출처·reason·suppression·dropped, 생성 cited refs, audit resolved citations, outcome/state를 남긴다. 생성 원자료가 누락되거나 두 변형의 dense 결과가 다르면 해당 문항은 생성 층 `불충분`으로 분류한다.

## 4. 회귀셋과 적용 기준

회귀셋과 보호 의미는 Phase 13과 같다.

- q041: 필요한 보강 유지.
- q022, q051~q054: 보호 사례에서 무관한 보강을 새로 만들지 않음.
- q055~q058: 확인된 gold 제재 조문에 도달할 후보 기회를 회복.
- q046: 제재 규칙과 무관한 생성 변동을 별도 기록.

Phase 13 §6의 조건 1~6을 `per_seed`에 문자 그대로 적용한다. 특히 조건 4는 다음 두 층으로 나눠 유지한다.

- 후보 층: cap 적용 전의 후보를 비교한다. `per_seed`의 최종 cross 조문 집합이 같은 질의의 `none` cap 적용 전 후보 집합의 부분집합인지 확인하고, `none`·`narrow`에도 cap 적용 전 후보 집합을 원자료에 남긴다. cap 이후 반환 집합끼리만 비교하지 않는다.
- 생성 층: 답변이 인용한 gold가 아닌 행위의 제재 조문 수가 `current`보다 늘지 않는지 확인한다.

Phase 13에서 q057처럼 근거가 같은 문항에서도 생성 1회 변동으로 비gold 제재 인용 수가 늘어 기준이 실패했다. 이번 Phase에서는 그 변동을 이유로 문항을 생성 층 비교에서 제외하지 않는다. 조건을 변경하면 사용자 승인 범위를 넘어가므로, 기존 기준을 그대로 적용하고 증가가 관찰되면 기준상 `회귀 있음`으로 기록한다. 다만 근거가 동일한데 결과만 달라진 경우에는 원인 귀속은 `생성 변동 가능성`으로 별도 표시하며, 적용 판정의 예외로 사용하지 않는다.

q055의 `confirmed` 상태는 Phase 13 기록을 입력으로 사용하되, 이번 Phase에서 외부 원문 대조를 새로 수행하지 않는다. 기존 상태가 바뀌었거나 gold가 불충분해지면 조건 6을 `불충분`으로 기록하고 dataset을 임의 변경하지 않는다.

## 5. 이월 후속 과제와 MVP 경계

| 과제 | 이번 Phase | 결정 |
|---|---|---|
| HNSW 통제 실험 스크립트 보존 | 제외 | `per_seed` 규칙의 후보 판정과 직접 관련이 없고, MVP 측정 변수를 늘리지 않는다. 기존 기록은 보존하고 별도 Phase로 이월한다. |
| q055 외부 원문 대조 | 제외 | Phase 13의 색인 본문 기준 `confirmed`를 재사용한다. 규칙 구현·측정과 gold 출처 재검증을 한 Phase에 섞지 않는다. |
| run 스키마 표기 개선 | 제외 | 기존 attempt/audit 필드가 이번 측정에 필요한 값을 담는지 확인하고, 명명 변경·과거 run 마이그레이션은 하지 않는다. |
| 미커밋 측정의 revision 기록 | 포함(최소) | 새 schema 기능은 추가하지 않는다. 기존 `git_commit`·`git_dirty` 기록을 유지하고, 구현 노트·평가 문서에 실행 시 revision/dirty 상태를 그대로 적는다. 확인할 수 없는 revision은 추정하지 않고 `확인 못 함`으로 기록한다. |

이번 Phase에서 `per_seed`를 기본값으로 바꾸거나 `none`을 fallback으로 선택하지 않는다. HNSW·q055·run schema 변경은 승인 범위를 넓히므로 구현하지 않는다.

## 6. 구현·측정 순서

1. Claude가 `sanction_chunks`의 seed·후보·suppression 출력과 stage0/run의 기존 필드를 확인하고 구현 노트에 변경 전 계약을 기록한다. `.env`는 읽지 않는다.
2. `sanction_chunks`에 `per_seed`를 추가하고 기본 인자·설정 기본값은 `current`로 둔다. 기존 세 변형의 동작은 변경하지 않는다.
3. 제재 seed가 참조하는 비제재 seed만 후보에서 제외하는 단위 테스트와, 자기 참조·제재 seed 참조·다른 version·후보 없음·전부 제외·max cap 경계를 추가한다.
4. `eval/sanction_stage0.py`를 네 변형으로 확장해 236개와 58문항을 별도 output으로 측정한다. 기존 output 존재 시 덮어쓰지 않는다.
5. stage0에서 차이가 확인된 11문항을 `current`와 `per_seed`로 같은 생성 설정·순서·세션에서 `--repeats 3` 측정한다. 각 변형 run 파일을 분리한다.
6. q055 상태와 field completeness를 확인하고, 후보 층·생성 층·보호 문항·q046을 문항별로 판정한다. 생성 변동은 예외 처리하지 않는다.
7. 조건을 모두 충족하더라도 결과를 별도 사용자 승인 전에는 기본값으로 반영하지 않는다. 하나라도 회귀·무관 후보·원자료 불충분이면 current를 유지한다.

## 7. 위험과 완화

| 위험 | 완화 |
|---|---|
| seed별 추정치를 실측값으로 오해 | 새 네 변형 stage0와 current/per_seed 생성 원자료를 별도 저장하고 Phase 13 추정표와 구분한다. |
| 제재 seed 자신 또는 참조된 비제재 seed가 잘못 따라감 | 후보 제외 단계와 최종 후보를 `(version_id, article_no)`로 기록하고 경계 테스트를 둔다. |
| 후보 cap·순서가 기존 규칙과 달라짐 | 후보 계산의 기존 경로를 재사용하고 per_seed는 seed 제외 집합만 변경한다. |
| 생성 변동을 규칙 효과로 과대해석 | 동일 세션 current/per_seed를 실행하고 retrieved/audit와 cited/resolved를 분리한다. 원인 귀속과 적용 판정을 분리하되 기준의 예외는 두지 않는다. |
| 이전 원자료를 덮어씀 | phase14 전용 파일명과 덮어쓰기 거부를 사용한다. |
| 측정 dirty 상태의 재현성 부족 | 기존 revision·dirty 필드를 보존하고 평가 문서에 그대로 기록한다. |

## 8. 사용자 결정 필요

없음. 사용자는 `per_seed`를 네 번째 변형으로 같은 방법·같은 적용 기준으로 측정하고, 기본값 변경은 측정 뒤 별도 승인하도록 이미 승인했다. 이 계획은 그 범위 안에서 `current`와 `per_seed` 생성 비교를 새로 수행하고, `none`은 검색 stage0 및 기존 생성 원자료를 기준으로 삼는다.

측정 후 별도 승인이 필요한 항목은 계획 결정이 아니라 결과 단계의 승인이다.

- `per_seed`를 기본값으로 변경할지 여부.
- 적용 기준을 충족하지 못했을 때 current 외의 규칙을 운영 fallback으로 선택할지 여부(본 계획의 기본은 current 유지).

## 9. 사전 검토 반영

`docs/analysis/CODEX_REVIEW.md`의 「Phase 14 계획 사전 검토 (Claude, 2026-12-15)」를 저장소 코드와 대조한 판정이다.

1. §1 `touches` 누락: **수용(계획 반영)**. `src/labor_ai/core/config.py`와 `.env.example`를 `touches`에 추가했다. 다만 검토문의 “`per_seed`를 고르려면 두 파일을 새로 수정해야 한다”는 사실 주장은 **기각**한다. 현재 `config.py`의 `cross_article_suppression`은 이미 `Literal["current", "narrow", "none", "per_seed"]`를 허용하고, `.env.example`도 `per_seed` 설명을 이미 포함한다. 따라서 이 계획에서 두 파일을 새로 변경하라는 의미가 아니라, 해당 설정 표면을 계획 범위에 명시하는 의미로만 반영한다.

2. §2 cap 전 후보 기준: **수용(계획 반영)**. `sanction_chunks`는 cap 전 후보를 만든 뒤 `cross_article_max_articles`를 적용하므로, cap 이후 반환 조문끼리의 부분집합 검사는 seed를 건너뛸 때 거짓 양성이 될 수 있다. 계획의 계약과 후보 층 측정에 cap 전 후보 집합 기록·비교를 명시했다.

3. §3 그 밖: **수용**. 현재 `sanction_chunks`는 `per_seed`를 허용하고, 제재 seed가 참조하는 같은 version의 비제재 seed와 제재 seed를 후속 대상에서 제외하며, 남은 seed만 처리하고, 남은 비제재 seed가 없을 때만 `suppressed`를 참으로 만든다. 생성 측정을 `current`·`per_seed`로 하고 기존 적용 기준을 유지하는 계획도 코드 동작과 일치한다. 일부 seed만 제외된 경우를 별도 audit flag로 확장하지 않고 검색 원자료에 seed·후보를 기록하는 현재 계획을 유지한다.

