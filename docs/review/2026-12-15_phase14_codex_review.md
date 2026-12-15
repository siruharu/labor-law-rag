---
date: 2026-12-15
author: Codex (Architect / Reviewer)
phase: 14
status: conditional_pass_user_decision_pending
plan: docs/plan/15_phase14_per_seed_sanction_suppression_measurement.md
---

# Phase 14 구현 리뷰 — seed별 제재 조문 억제 규칙 측정

## 1. 판정 요약

**조건부 합격.** `per_seed`의 구현 계약과 기존 `current`·`narrow`·`none` 경로는 계획 §2와 일치한다. 새 stage0와 생성 원자료를 Python으로 직접 집계한 결과 평가 문서 §1~§3의 주요 수치도 일치한다.

다만 **운영 기본값 변경은 권고하지 않는다.** `per_seed`는 q056·q057·q058의 생성 회복을 개선했지만 q055는 세 번 모두 제26조를 인용해 회복되지 않았다. 또한 236개 기계 생성 질문에서 정답이 아닌 제재 조문이 붙은 질문이 `current` 34개에서 `per_seed` 54개로 늘었고, 이 후보들이 11문항 생성 측정 밖에서 인용되지 않는다는 근거는 없다. q046도 `current`의 3회 응답에 비해 `per_seed`에서 1회 거절이 발생했다.

평가 문서 §4의 적용 조건을 문자 그대로 읽으면 후보 층 조건, 생성 비gold 제재 인용 조건, 보호 문항 조건은 충족한다. 그러나 q046은 회귀셋의 통제 문항이므로 “회귀 없음”으로 일반화할 수 없고, **통제 문항 결과 차이로 별도 기록해야 한다.** 따라서 이번 결과의 정확한 판정은 “측정 변형으로는 조건부 합격, 운영 적용은 사용자 승인 전 보류”다.

## 2. 코드 검토

### 2.1 `per_seed` 계약

`src/labor_ai/retrieve/pgvector.py`의 `sanction_chunks()`는 `current`, `narrow`, `none`, `per_seed`만 허용하고 설정 기본값은 `current`다.

- seed는 기존과 같이 dense 결과 앞 `context_seed_chunks`건을 `(version_id, article_no)`로 중복 제거한다.
- `is_sanction_title()`과 기존 parser를 그대로 사용한다. 여러 provision으로 저장된 같은 조문은 `penalties`에 참조 대상을 합친다.
- `per_seed`는 제재 seed 자신과, 그 제재 seed가 참조하는 같은 `version_id`의 비제재 seed를 후속 source에서 제외한다. 제재 seed가 참조하지 않는 비제재 seed는 남긴다.
- 남은 source만 기존 `referring` 후보 계산, dense 중복 제거, provision 첫 chunk 선택, 순서, `cross_article_max_articles` cap 경로에 넣는다. 따라서 per-seed 후보는 같은 dense 결과의 `none` cap 전 후보의 부분집합이다.
- `suppressed`는 원래 비제재 seed가 있었지만 제외 후 남은 source가 없을 때만 true다. seed가 모두 제재 조문인 경우, 자기 참조·제재 seed 간 참조, 다른 version의 같은 조 번호는 억제 사유가 되지 않는다.

반례를 코드 흐름에 대입해도 계약 위반은 보이지 않는다.

| 반례 | 판정 |
|---|---|
| 여러 version에 같은 article 번호 | `(version_id, article_no)`로 비교하므로 교차 억제하지 않음 |
| 제재 seed만 존재 | `conduct_seeds`가 비어 `suppressed=False`, 후보 없음 |
| 일부 source만 제외 | 남은 source만 처리하고 전체 질의를 억제하지 않음 |
| 전부 제외되는 비제재 source | `suppressed=True`, 빈 추가 목록 반환 |
| 제재 seed 자기 참조 | parser에서 자기 조문 target을 제거하므로 억제하지 않음 |
| 제재 seed끼리 참조 | `conduct_seeds`가 아니므로 억제 대상이 아님 |
| cap 경계 | cap 전 후보를 만든 뒤 기존 cap을 적용하므로 후보 subset 검사가 유효함 |

기존 세 변형은 추가 branch 앞뒤의 source·candidate 계산과 cap 경로가 HEAD와 동일하다. `current`는 제재 seed가 하나라도 있으면 전체 억제하고, `narrow`는 같은 version의 비제재 conduct seed를 참조할 때만 전체 억제하며, `none`은 항상 후보를 계산한다. 기본 호출도 계속 설정 기본값 `current`를 따른다.

### 2.2 구현 노트 §5의 차이 4건

| 항목 | 판정 |
|---|---|
| 생성 run 파일을 실행 후 `phase14_*.json`으로 이동 | 수용. 파일 내부 시작 시각과 원자료가 보존되어 있고 기존 run을 덮어쓰지 않았다. |
| 사전 검토 반영 전 설정 파일을 먼저 변경 | 수용. 최종 diff와 계획 touches는 일치하며 기능 범위를 넓히지 않았다. |
| 건너뛴 seed를 별도 원자료 필드로 기록하지 않음 | 조건부 수용. 현재 seed·added_from·none 후보로 결과는 검증 가능하지만, 일부 seed만 제외됐다는 이유를 직접 audit할 수 없다. 후속 schema 개선으로 남긴다. |
| dirty working tree에서 측정 | 조건부 수용. `git_commit=24e229a`, `git_dirty=true`가 원자료에 공개되어 있어 숨김은 없지만, 운영 적용 근거로는 재현성 한계가 있다. |

## 3. 원자료 독립 집계

`phase14_stage0_generated.json`, `phase14_stage0_dataset.json`, `phase14_generation_current.json`, `phase14_generation_per_seed.json`을 Python으로 직접 읽어 집계했다. Phase 13 비교 원자료의 dense·변형 결과도 질문별로 대조했다.

### 3.1 stage0 236문항

| 분류 | current | narrow | none | per_seed | 평가 문서 |
|---|---:|---:|---:|---:|---|
| gold 제재 조문이 seed에 있음 | 60 | 60 | 60 | 60 | 일치 |
| gold 제재 조문이 보강으로 붙음 | 74 | 127 | 137 | 137 | 일치 |
| 억제로 gold를 잃음 | 63 | 10 | 0 | 0 | 일치 |
| 억제됐지만 gold 손실 없음 | 28 | 4 | 0 | 1 | 일치 |
| 억제되지 않고 gold에 닿지 못함 | 11 | 35 | 39 | 38 | 일치 |
| 억제된 질문 수 | 151 | 61 | 0 | 12 | 일치 |
| 정답이 아닌 제재 조문이 붙은 질문 수 | 34 | 49 | 62 | 54 | 일치 |

`added_outside_none_candidates`는 네 변형 모두 비어 있었다. 따라서 후보 층에서 per_seed가 none의 cap 전 후보 밖의 조문을 새로 만들었다는 반례는 없다. 다만 34→54는 비gold 후보가 붙은 **질문 수** 증가이며, 후보 subset 조건과 모순되지는 않지만 운영 안전성의 별도 위험이다.

### 3.2 질문셋 58문항

직접 집계한 분류는 평가 문서 표와 일치했다. 제재 질문의 per_seed 결과는 q055·q056·q057·q058 모두 gold 조문 보강, q054는 보강 없음이다. q056의 제109조와 q057의 제46조 같은 다른 행위의 제재 조문도 per_seed에는 붙지 않았다.

### 3.3 생성 11문항 × 3회

q055~q058의 `repeats.items.*.attempts[].cited`와 audit resolved citation을 직접 순회했다.

| 지표 | current | per_seed |
|---|---:|---:|
| gold 제재 조문을 인용한 시도 | 0/12 | 9/12 |
| 비gold 제재 조문 인용 시도 | 2/12 | 0/12 |

비gold 제재 인용 2회는 q057의 퇴직급여법 제45조다. q056의 제8조는 조문 제목상 제재 조문이 아니므로 세지 않았다. 생성 JSON에는 조문 제목 필드가 없으므로, 이 분류는 `cited`/`citations_resolved`와 stage0의 제목 판정 결과 및 Phase 13의 제목 대조표를 함께 사용했다. 이 스키마 공백은 수치 불일치가 아니라 후속 run schema 개선 사항이다.

q055는 per_seed에서 제110조가 보강됐지만 세 번 모두 제26조를 인용했다. 따라서 “후보 도달 기회 회복”은 충족하나 “생성 답변 회복”은 충족하지 않는다.

## 4. Phase 13 §6 적용 조건의 문자 그대로 판정

| 조건 | 판정 | 근거 |
|---|---|---|
| 1. 원자료 재현 가능·환경/질문/파라미터 동일 | 충족(조건부) | metadata와 dirty 상태가 기록됨. 다만 미커밋 측정이다. |
| 2. q041 보강 유지 | 충족 | 두 규칙 모두 제110조 보강. |
| 3. q022·q051~q054 보호 사례에서 새 무관 제재 후보 없음 | 충족 | 질문셋과 생성 보호 문항에서 per_seed의 새 제재 보강·인용 없음. |
| 4-후보. q055~q058 후보가 none cap 전 후보의 부분집합 | 충족 | 236·58문항 모두 `added_outside_none_candidates` 비어 있음. |
| 4-생성. 비gold 제재 인용이 current보다 늘지 않음 | 충족 | 2회→0회. |
| 5. 보호 문항별 citation/state/outcome 회귀 없음 | 충족(보호 문항 한정) | q022, q041, q051~q054에는 회귀 없음. 단 q046 통제 문항에서 per_seed 1회 거절이 발생했다. |
| 6. q055 상태 confirmed·필드 완비 | 충족 | Phase 13의 confirmed를 재사용했고 attempt/audit 필드가 있다. |

따라서 계획의 보호·후보·생성 조건을 좁은 의미로는 모두 충족한다. 그러나 평가 문서의 “사전에 고정한 조건을 모두 충족”이라는 문장은 q046 차이를 별도 제한 없이 읽으면 유리한 표현이다. q046은 보호 문항은 아니지만 회귀셋 통제 문항이므로, 정확한 표현은 **“보호 조건은 충족; q046 통제 문항은 1회 거절로 결과 차이 관찰”**이어야 한다. 이를 per_seed의 원인으로 단정할 수는 없지만, 회귀 없음으로 삭제해서도 안 된다.

## 5. 권고와 되돌리기

### 권고

**기본값은 `current`를 유지하고 `per_seed`는 측정용 설정으로 남길 것을 권고한다.** 근거는 다음과 같다.

- q056·q057·q058의 생성 회복과 비gold 제재 인용 2→0은 긍정적이다.
- q055는 여전히 생성에서 회복되지 않는다.
- 비gold 제재 조문이 붙는 질문이 34→54로 증가했다. 이 범위의 생성 인용 부작용은 11문항 측정만으로 배제되지 않는다.
- q046에서 1회 거절이 관찰되어, 규칙 효과와 생성 변동을 구분할 추가 근거가 필요하다.
- 측정이 dirty tree에서 이루어져 운영 기본값을 바꿀 재현성 근거로는 약하다.

### 적용 시 필요한 변경

사용자가 적용을 승인하면 최소한 다음을 별도 변경으로 남겨야 한다.

1. `src/labor_ai/core/config.py`의 설정 기본값을 `per_seed`로 변경한다.
2. `.env.example`의 기본값 설명을 `per_seed`로 맞춘다.
3. 기본 설정을 전제로 하는 테스트·운영 문서의 기대값을 갱신하고, 설정 metadata에 `per_seed`가 기록되는지 확인한다.
4. 변경 후 clean revision에서 최소한 전용 테스트와 기존 검증 절차를 실행해, 이번 dirty run과 적용 revision을 분리한다. 본 리뷰에서는 사용자 지시대로 pytest·DB·Ollama를 실행하지 않았다.

### 되돌리기

동일 설정 표면의 기본값을 `current`로 되돌리고, `per_seed` 측정 원자료와 변경 사유를 보존하면 된다. `none`을 자동 fallback으로 선택하지 않는다. 되돌림은 `config.py` 기본값과 `.env.example` 설명을 함께 원복하는 설정 변경이며, `per_seed` 코드 자체를 삭제할 필요는 없다.

## 6. Must-fix / Should-fix / Nitpick

### Must-fix

- 운영 기본값을 `per_seed`로 변경하지 말고 이번 리뷰를 사용자 결정 대기로 남긴다.
- Phase 13 §6 조건 5의 판정을 보호 문항과 q046 통제 문항으로 분리해 해석한다. q046의 per_seed 1회 거절을 “회귀 없음”으로 무시하지 않는다.
- 34→54 후보 증가와 q055 생성 미회복을 적용 보류 근거로 평가 문서와 사용자 결정에서 명시한다. 후보 층 조건 충족을 운영 안전성 전체 충족으로 확대 해석하지 않는다.

### Should-fix

- 후속 run schema에서 retrieved/resolved citation에 조문 제목 또는 제목 판정 결과를 보존해 비gold 제재 인용을 JSON만으로 재집계할 수 있게 한다.
- per_seed에서 제외된 seed의 `(version_id, article_no)`와 제외 이유를 audit 또는 stage0 원자료에 기록한다.
- clean revision에서 per_seed를 재현하는 별도 측정을 승인할지 결정한다.

### Nitpick

- 구현 노트의 “조건을 모두 충족했다”는 표현을 “보호·후보·생성 조건은 충족했으나 q046 통제 차이와 34→54 후보 증가가 남음”으로 좁히면 판정 문서와 일관된다.
- `sanction_chunks` docstring에 `per_seed`의 `(version_id, article_no)` 경계를 한 줄로 명시하면 계획과 코드의 추적성이 좋아진다.

## 7. 사용자 결정 필요

1. `current` 유지·`per_seed` 기본값 미적용으로 Phase 14를 종료할지.
2. 34→54 후보 증가를 허용 가능한 운영 위험으로 볼지, 아니면 제목 포함 run schema와 더 넓은 생성 측정을 먼저 요구할지.
3. q046 1회 거절과 q055 생성 미회복을 추가 실험 없이 기록된 변동으로 수용할지.
4. `per_seed` 기본값 적용을 승인할 경우, clean revision에서 필요한 테스트·측정을 별도 승인할지.
5. `narrow`와 `none`을 설정값으로 유지할지, 후속 호환성 기간 뒤 제거할지.

## 8. 사용자 결정 기록 (2026-12-15)

사용자는 Phase 15 시작을 승인했고, 위 질문에 대해 다음과 같이 결정했다.

1. PR #9, #10, #11이 병합된 master의 clean revision에서 `current`와 `per_seed`를 q022, q041, q046, q051~q058의 같은 11문항으로 재측정한다. q046 생성 편차를 확인하기 위해 반복은 3회가 아니라 5회로 한다.
2. Phase 14 stage0의 `current` 34개→`per_seed` 54개 증가분 중 일부를 재현 가능한 방법으로 표본 선정해 생성까지 측정한다. GTX 1660 SUPER 6GB에 맞춰 표본 크기와 생성 횟수는 Phase 15 계획에 고정한다.
3. 두 측정이 모두 적용 기준을 통과하면 같은 Phase에서 `per_seed`를 기본값으로 바꾸고 `narrow` 설정값을 제거한다. `none`은 측정 기준선으로 유지한다. 통과하지 못하면 `current`를 유지하고 적용 없이 닫는다. 별도 재확인 단계는 두지 않는다.
4. q055의 생성 미회복은 억제 규칙 실패로 합산하지 않는다. 후보 도달과 생성 선택은 다른 층이므로, 질문 문구·생성 문제 후속 과제로 분리한다. q046은 통제 문항 변동으로 숨기지 않고 별도 기록한다.

이에 따라 Phase 15 계획을 `docs/plan/16_phase15_per_seed_apply_decision.md`에 작성하고, 측정 지원 코드·표본 선정 변경을 먼저 커밋한 뒤 clean revision에서 측정하도록 한다. Phase 14의 기본값은 계속 `current`이며, Phase 15 측정 결과 전에는 `per_seed` 적용이나 `narrow` 제거를 수행하지 않는다.
