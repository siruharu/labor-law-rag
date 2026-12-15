---
phase: 15
owner: claude
status: ready_for_implementation
estimated: 1~2일
entry_criteria:
  - Phase 14 구현 리뷰가 조건부 합격으로 끝났고, 사용자가 2026-12-15에 clean revision 재측정과 적용 판정을 같은 Phase에서 진행하기로 승인했다.
  - 현재 브랜치는 PR #9, #10, #11이 master에 병합된 상태이며, 측정 전 운영 기본값은 `current`로 유지한다.
  - Phase 14 stage0 원자료와 생성 원자료를 보존하고, 새 측정은 기존 Phase 14 파일을 덮어쓰지 않는 별도 파일에 저장한다.
  - `.env`는 읽지 않는다. GTX 1660 SUPER 6GB에서 실행 가능한 반복 횟수로 고정한다.
exit_criteria:
  - 측정에 필요한 표본 선정·원자료 기록·판정 코드가 먼저 커밋되고, 그 커밋의 clean revision에서 측정된다.
  - clean revision에서 고정 11문항(q022,q041,q046,q051~q058)의 `current`와 `per_seed` 생성이 같은 설정으로 각각 5회 실행되고, 검색·생성 원자료와 revision/dirty 상태가 저장된다.
  - Phase 14 stage0에서 `per_seed`의 비정답 제재 조문이 `current`에 비해 새로 붙은 문항을 재현 가능하게 선정하고, 선정된 8문항의 `current`·`per_seed` 생성이 각각 5회 실행된다.
  - 적용 기준은 측정 전에 이 문서 §5에 고정하고, 측정 결과에 맞춰 기준을 완화하거나 추가하지 않는다.
  - 기준을 모두 통과하면 같은 Phase 안에서 기본값을 `per_seed`로 변경하고 `narrow` 설정값·전용 분기를 제거한다. `none`은 측정 기준선으로 남긴다.
  - 기준을 하나라도 통과하지 못하거나 원자료가 불충분하면 기본값 `current`를 유지하고 Phase 15를 적용 없이 닫는다. `none`을 운영 fallback으로 자동 선택하지 않는다.
  - q055의 생성 미회복은 억제 규칙의 적용 기준에서 분리하고, 질문 문구·생성 문제 후속 과제로 기록한다. q046은 통제 문항 변동으로 별도 기록한다.
  - 구현·측정·적용 결과가 `docs/05_implementation/16_phase15.md`, `docs/evaluation/phase15_*.md`, `eval/runs/phase15_*.json`에 실제 명령·환경·revision·dirty 상태와 함께 남는다.
  - 수치 목표나 성능 보장을 계획서에 선언하지 않는다. 측정 수치는 `docs/evaluation/` 또는 `eval/runs/` 원자료에서만 인용한다.
touches:
  - src/labor_ai/core/config.py
  - src/labor_ai/retrieve/pgvector.py
  - .env.example
  - tests/retrieve/
  - tests/query/
  - tests/eval/
  - eval/phase15_select_non_gold_sample.py
  - eval/phase15_judge.py
  - eval/sanction_stage0.py
  - eval/run.py
  - eval/runs/phase15_*.jsonl
  - eval/runs/phase15_stage0_*.json
  - eval/runs/phase15_*.json
  - docs/05_implementation/16_phase15.md
  - docs/evaluation/phase15_*.md
  - docs/review/2026-12-15_phase14_codex_review.md
---

# Phase 15 — per_seed 적용 판정과 기본값 변경

## 1. 범위와 근거

이번 Phase는 Phase 14에서 구현된 `per_seed`를 병합된 master 기준의 clean revision에서 재측정하고, 사전에 고정한 기준에 따라 기본값 적용 여부를 결정하는 범위다. 사용자는 2026-12-15에 다음을 승인했다.

- Phase 14와 같은 11문항을 `current`와 `per_seed`로 재측정하되, q046 생성 편차를 가리기 위해 반복을 3회에서 5회로 늘린다.
- Phase 14 stage0의 34→54 증가분 중 일부를 재현 가능하게 표본 선정해 생성까지 확인한다.
- 두 측정을 모두 통과하면 `per_seed`를 기본값으로 바꾸고 `narrow` 설정값을 제거한다. `none`은 측정 기준선으로 유지한다.
- 실패하면 `current`를 유지하고 적용 없이 종료한다.

근거 문서는 `docs/evaluation/phase14_per_seed_suppression_2026-12-15.md`, `docs/review/2026-12-15_phase14_codex_review.md`, `docs/05_implementation/15_phase14.md`로 한정한다. Phase 14의 34→54는 stage0 원자료의 `added_non_gold` 질문 수이며, 이 Phase의 표본 모집단은 그 원자료에서 직접 계산한다.

측정 코드와 표본 선정 스크립트는 먼저 커밋한다. 그 커밋을 clean revision으로 확인한 뒤에만 생성 측정을 시작한다. 측정 결과에 따라 적용 코드가 추가되면 적용 변경도 별도 커밋하고, 적용 후 검증은 측정 revision과 구분해 기록한다.

## 2. 계약과 변경 범위

측정 단계에서는 `current`, `narrow`, `none`, `per_seed`의 검색 계약을 Phase 14와 동일하게 유지한다. `current`가 기본값이며, `none`은 비교·기준선이다.

적용 단계의 성공 조건은 다음과 같다.

1. `src/labor_ai/core/config.py`의 기본값을 `per_seed`로 바꾼다.
2. `.env.example`의 설명과 허용 설정에서 `narrow`를 제거하고 `per_seed`를 기본으로 표시한다.
3. `src/labor_ai/retrieve/pgvector.py`에서 `narrow` 전용 분기를 제거하되 `current`, `none`, `per_seed`의 계약은 유지한다.
4. `tests/`의 설정·검색·평가 기대값을 현재 계약에 맞게 갱신하고, `none` 기준선과 `per_seed` 기본값을 각각 검증한다.

적용 단계는 clean revision 측정과 같은 커밋에 섞지 않는다. 측정 결과 보고 후 사용자의 별도 재확인을 요구하지 않고, 이 계획에 포함된 “두 측정 통과 시 적용” 사전 동의에 따라 같은 Phase에서 적용한다. 다만 적용 전 Claude는 평가 문서에 기준별 판정을 완성하고, 실패 시에는 적용 변경을 만들지 않는다.

## 3. 측정 설계

### 3.1 고정 11문항

`q022,q041,q046,q051,q052,q053,q054,q055,q056,q057,q058`을 사용한다. `current`와 `per_seed`는 동일한 dataset, 기준일, k, embedding tag, 생성 설정, 실행 순서와 세션 조건으로 각각 실행하고 `--repeats 5`를 사용한다. 두 run은 별도 파일로 저장하며, 각 attempt에 retrieved refs, 규칙 이름, cited refs, resolved citations, outcome/state를 남긴다.

적용 판정에서 q055의 “후보가 붙었지만 생성이 정답을 인용하지 않음”은 규칙 실패로 세지 않는다. q055는 질문 문구 또는 생성 경로 문제의 후속 조사 대상으로만 기록한다. q046은 제재 규칙의 영향을 받지 않는 통제 문항이므로 결과 차이를 숨기지 않고 생성 변동으로 별도 보고한다.

### 3.2 34→54 증가분 표본

표본 선정은 `eval/phase15_select_non_gold_sample.py`로 고정한다.

1. 입력은 `eval/runs/phase14_stage0_generated.json`의 `questions`다. `per_seed.variants.added_non_gold`가 비어 있지 않고 `current.variants.added_non_gold`가 비어 있는 질문만 모집단에 넣는다. 즉 Phase 14의 `current` 대비 `per_seed` 신규 비정답 제재 조문 질문만 포함한다.
2. 질문 ID를 유니코드 사전순으로 정렬하고, 모집단을 `N`개라 할 때 `i=0..7`에 대해 `floor(i*N/8)` 위치의 8개를 선택한다. 중복 위치가 생기면 다음 위치로 이동한다. 모집단이 8개보다 작으면 전부 선택하고, 실제 모집단·선택 ID·입력 SHA-256을 출력 원자료에 기록한다.
3. 출력은 `eval/runs/phase15_non_gold_sample.jsonl`으로 저장하고, 동일한 ID 목록을 `eval/run.py` 생성 명령에 전달한다. stage0 재생성·표본 입력·생성 입력 등 평가용 JSON Lines 산출물은 `eval/runs/phase15_*.jsonl` 패턴으로 보존한다. 기존 Phase 14 원자료는 변경하지 않는다.

선정된 표본은 `current`와 `per_seed`를 각각 5회 생성한다. GTX 1660 SUPER 6GB에서 고정 11문항 110회(11×5×2)와 표본 8문항 80회(8×5×2), 총 190회 시도(두 변형 합계)로 제한한다. 서버 오류·원자료 누락·설정 불일치는 해당 측정을 불충분으로 판정하고 임의 보간하지 않는다.

## 4. 기록할 비교 지표

- 검색층: seed, cap 적용 전 `none` 후보, 변형별 added/dropped/suppressed, gold 도달 여부, 신규 비정답 제재 조문.
- 생성층: 문항·변형·반복·attempt별 cited/resolved 조문, 비정답 제재 조문 인용, 거절·필수 표현·outcome/state.
- 재현성: dataset hash, DB/index·embedding 식별자, 모델 태그, 생성 설정, 실행 시 `git_commit`, `git_dirty`, 하드웨어 태그.

Phase 14의 비정답 제재 조문 분류가 JSON만으로 재집계되지 않았으므로, 이번 측정에서는 가능한 경우 제목 또는 판정 근거를 원자료에 함께 기록한다. 기존 스키마를 바꾸지 못하면 평가 문서에 분류 근거와 한계를 명시한다.

## 5. 측정 전에 고정하는 적용 판정 기준

다음 조건은 생성 실행 전에 이 문서와 구현 노트에 고정한다. 조건의 일부만 충족하면 적용하지 않는다.

1. **재현성:** 두 생성 측정과 표본 선정 원자료가 clean revision에서 실행되고, 환경·질문·파라미터·revision/dirty 상태가 완비된다.
2. **후보 안전성:** 11문항과 8문항 표본에서 `per_seed`가 붙인 조문은 같은 질의의 `none` cap 적용 전 후보의 부분집합이다. 이를 벗어난 조문이 하나라도 있으면 실패다.
3. **보호 문항:** q041의 필요한 보강은 `per_seed`의 5회 모든 attempt 근거에 있어야 한다. q022·q051~q054에서는 `per_seed`가 `current`에 없던 무관 제재 조문을 근거에 추가하지 않아야 하며, 생성 비교 대상 문항에서는 `per_seed`의 정답 제재 조문 인용 attempt 수가 `current`보다 적거나 거절 attempt 수가 많으면 안 된다.
4. **주요 생성 안전성:** 비정답 제재 조문은 각 attempt의 `citations_resolved`에서 조문 단위 중복을 제거한 뒤 센다. 5회 합계를 문항별로 비교해 `per_seed`가 `current`보다 커서는 안 된다. 합계만 낮고 한 문항에서 증가하는 경우는 실패다.
5. **회복 문항:** q056~q058 각각에서 `per_seed`의 5회 모든 attempt 근거에 gold 제재 조문이 있어야 한다. `evidence_differs`인 문항에서는 gold 제재 조문을 인용한 attempt 수가 `current`보다 커야 한다. `evidence_same_all_attempts`인 문항에서는 이 인용 수 차이를 기준의 합격·실패에 세지 않고 변동으로 보고한다. q055의 생성 인용 실패는 이 조건에서 제외하고 후속 과제로 남긴다.
6. **통제 문항 보고:** q046의 5회 결과는 적용 성공 조건에 유리하게 제외하지 않는다. 규칙 근거가 같다는 사실과 결과 차이를 평가 문서에 별도 기록한다. q046 단독 생성 변동을 per_seed 원인으로 단정하지도, 숨기지도 않는다.

기준 3~5의 생성 비교에는 다음의 사전 고정 규칙을 적용한다. 각 문항의 각 repeat에서 `retrieved_refs`를 `(version_id, article_no, chunk_id)` 정렬 목록으로 정규화한다. `current`와 `per_seed`의 5개 repeat가 모두 같으면 그 문항은 `evidence_same_all_attempts`로 표시하고, 생성 cited/state 차이는 기준 3~5의 합격·실패 계산에 세지 않는다. 다만 차이와 각 attempt 결과는 숨기지 않고 별도 보고한다. 5개 중 하나라도 정규화 근거가 다르면 `evidence_differs`로 표시하고, 그 문항의 5회 생성 결과 전체를 기준 3~5에 포함한다. 이 판정은 q046에만 적용하지 않고 모든 문항에 동일하게 적용한다.

기준 3의 "citation/state 회귀"는 `evidence_differs` 문항에서만 계산한다. `per_seed`의 gold citation attempt 수가 `current`보다 작거나, refusal attempt 수가 많으면 실패다. 기준 4의 비정답 제재 조문 수와 기준 5의 gold citation attempt 수는 위 정규화·포함 규칙에 따라 `phase15_judge.py`가 문항별로 계산한다. 판정 스크립트는 기준 적용 전에 커밋하고, 입력 누락·repeat 수 불일치·정규화 불가가 있으면 수치를 추정하지 않고 `insufficient`를 출력한다. 조건 2~5의 결과는 `docs/evaluation/phase15_*.md` 또는 `eval/runs/phase15_*.json`을 출처로 인용한다. 계획서에는 목표 정확도·recall·성능 수치를 쓰지 않는다.

## 6. 구현·측정·적용 순서

1. Claude가 현재 HEAD와 Phase 14 원자료 스키마를 확인하고, `.env`를 읽지 않은 상태로 구현 노트에 변경 전 계약을 기록한다.
2. 표본 선정 스크립트와 필요한 원자료 필드·테스트를 구현한다. 측정 단계에서 `narrow`와 기본값 `current`는 유지한다.
3. 표본 선정·고정 11문항·생성 원자료의 필드와 적용 판정 로직을 테스트하고, `make check` 및 관련 테스트를 실행한다.
4. `eval/phase15_judge.py`를 먼저 구현해 §5의 기준 2~5와 `evidence_same_all_attempts`/`evidence_differs` 규칙을 기계적으로 판정하도록 한다. `eval/sanction_stage0.py`를 clean revision에서 다시 실행해 `none`의 cap 적용 전 후보와 dense 결과를 `eval/runs/phase15_stage0_*.json`에 남긴다. 표본 dataset과 실행 입력은 `eval/runs/phase15_*.jsonl`로 보존한다.
5. **측정 지원 변경을 먼저 커밋한다.** 커밋 ID를 확인하고 working tree가 clean인지 확인한 뒤 그 revision에서 stage0 재현·표본 선정·생성 측정을 실행한다.
6. 11문항과 8문항 표본의 `current`·`per_seed` run을 저장하고, 환경·revision·dirty 상태를 평가 문서에 기록한다.
7. `phase15_judge.py`로 §5 기준을 문항별로 판정한다. q055는 후속 과제로 분리하고, q046은 통제 문항 결과로 별도 기록한다.
8. 기준을 모두 통과하면 `config.py`, `.env.example`, `pgvector.py`, 관련 테스트에서 `per_seed` 기본값과 `narrow` 제거를 구현하고 별도 커밋한다. 적용 후 `make check`와 설정 기본값 테스트를 실행한다.
9. 하나라도 실패하거나 원자료가 불충분하면 적용 변경을 하지 않고 `current` 유지로 평가·구현 노트를 닫는다. `none`을 fallback으로 바꾸지 않는다.

## 7. 위험과 완화

| 위험 | 완화 |
|---|---|
| dirty revision에서 다시 측정 | 지원 코드 커밋 후 clean 여부를 확인하고, 원자료에 revision/dirty를 기록한다. |
| 34→54 증가분을 임의 표본으로 선택 | 입력 파일·필터·정렬·균등 간격·표본 크기를 스크립트와 원자료에 고정한다. |
| 8문항 생성 비용이 GTX 1660 SUPER 6GB에 과함 | 표본을 8문항, 변형당 5회로 제한하고 고정 11문항과 합쳐 총 190회로 상한을 둔다. |
| 후보 안전성을 생성 결과만으로 판단 | `none` cap 적용 전 후보와 변형별 후보를 검색 원자료에서 비교한다. |
| q055 실패를 억제 규칙 실패로 오인 | q055를 적용 기준에서 분리하고 질문 문구·생성 후속 과제로 기록한다. |
| q046 편차를 규칙 회귀로 단정 | 5회 반복 통제 결과를 별도 보고하고, 근거가 같다는 사실과 원인 미확정을 함께 적는다. |
| 적용 후 narrow 호환성 파손 | 제거 전 허용값·기본값·분기·테스트를 검색해 함께 갱신하고 `none` 기준선을 유지한다. |

## 8. 사용자 결정 반영

사용자는 2026-12-15에 Phase 15 시작과 §3~§7의 적용 방향을 승인했다. 따라서 측정 결과 보고 후 별도 적용 승인 대기를 두지 않는다. §5의 모든 기준을 통과하면 같은 Phase에서 `per_seed` 기본값 변경과 `narrow` 제거를 진행하고, 실패하면 `current` 유지로 닫는다.

Phase 14 리뷰에 사용자 결정을 기록한 내용은 `docs/review/2026-12-15_phase14_codex_review.md` §8에 남긴다.

## 9. 사전 판단 — q055 분리의 타당성

q055는 Phase 14에서 `per_seed`가 후보를 보강했는데도 생성이 같은 비정답 조문을 선택한 사례다. 억제 규칙이 후보에서 제재 조문을 제거했는지의 질문과, 생성기가 후보 중 어느 조문을 답변에 인용하는지의 질문은 서로 다른 층이다. 따라서 q055 생성 미회복을 이번 적용 판정에서 분리하는 것은 타당하다.

다만 이를 성공으로 재분류하지 않는다. q055는 “검색 후보 기회는 유지되지만 생성 회복은 확인되지 않은 후속 과제”로 평가 문서에 명시하고, 질문 문구 재작성·생성 프롬프트/출력 선택 경로 검토 없이는 원인을 확정하지 않는다.

## 10. Phase 15 계획 사전 검토 반영

`docs/analysis/CODEX_REVIEW.md`의 「Phase 15 계획 사전 검토 (Claude, 2026-12-15)」 1~5항에 대한 사전 판정은 다음과 같다.

1. **수용.** `touches`에 `eval/phase15_judge.py`와 `eval/runs/phase15_*.jsonl`을 추가했다. 판정 스크립트는 run·stage0 원자료를 읽어 §5 기준을 문항별로 JSON으로 남기며, 표본 dataset·실행 입력은 JSON Lines로 보존한다. `eval/runs/phase15_stage0_*.json`도 cap 전 후보와 dense 동일성 검증 원자료로 명시했다.
2. **수용.** 근거가 같은데 생성만 다른 경우의 처리 규칙을 측정 전에 고정했다. 5개 repeat 모두의 정규화된 `retrieved_refs`가 같으면 생성 차이는 기준 3~5의 합격·실패에 세지 않고 별도 보고하며, 한 repeat라도 다르면 해당 문항의 5회 생성 결과를 판정에 포함한다.
3. **수용.** 비정답 제재 조문은 attempt별 `citations_resolved`에서 조문 단위 중복을 제거해 세고, 기준 3의 인용·거절 회귀와 기준 5의 gold 도달을 attempt 수로 정의했다. 기준 5는 모든 attempt의 gold 근거 도달을 요구하고, 근거가 달라지는 문항에서만 gold 인용 attempt 수 증가를 요구한다. 근거가 모든 attempt에서 같으면 인용 수 차이는 별도 변동으로만 기록한다.
4. **수용.** clean revision에서 stage0를 다시 실행하고, `none`의 cap 적용 전 후보·dense 결과·표본 선정 입력을 `phase15_*` 원자료로 보존하도록 §3.2, §4, §6과 `touches`에 반영했다. Phase 14 원자료는 덮어쓰지 않는다.
5. **수용.** q055 분리, q046 통제 문항 보고, 같은 Phase 내 측정 커밋과 적용 커밋 분리, 적용 후 `make check` 및 기본값 테스트를 유지한다. 측정 전 확정된 기준을 측정 결과에 맞춰 완화하거나 추가하지 않는다.

따라서 이 검토에서 기각한 항목은 없다. 특히 2~3항의 생성 변동 예외는 결과를 본 뒤의 임의 제외가 아니라, 모든 문항에 동일하게 적용되는 사전 판정 규칙이다.
