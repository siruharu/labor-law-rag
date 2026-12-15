---
date: 2026-12-15
author: Codex (Architect / Reviewer)
phase: 13
status: final_pass_user_decision_complete
plan: docs/plan/14_phase13_narrow_sanction_suppression_measurement.md
---

# Phase 13 구현 리뷰 — 좁은 제재 조문 억제 규칙 측정

## 1. 판정 요약

**조건부 합격.** 구현은 계획의 세 변형 계약을 충족하고, 기본값은 `current`로 유지되어 기존 운영 동작을 바꾸지 않는다. 평가 원자료를 Python으로 직접 집계한 결과 평가 문서 §1~§3의 표와 불일치는 없었다.

다만 계획 §6의 적용 조건 4가 충족되지 않았다. `narrow`는 q055·q058만 회복했고 q056·q057은 여전히 억제했다. 생성 반복에서 정답이 아닌 제재 조문 인용도 `current` 2회에서 `narrow` 3회로 늘었다. 따라서 이번 Phase에서는 `narrow`를 기본값으로 적용하지 않고 `current`를 유지한다.

다음 규칙 실험이 필요하다면 seed 전체를 질의 단위로 묶어 억제하는 대신, seed별로 참조된 seed의 보강만 제외하는 규칙을 **네 번째 변형으로 별도 측정**하는 것을 권고한다. 구현 노트 §6의 추정치는 실제 코드·생성 측정이 아니므로 적용 근거로 사용할 수 없다.

## 2. 코드 검토

### 2.1 세 변형 계약

`src/labor_ai/retrieve/pgvector.py`의 `sanction_chunks()`는 `current`, `narrow`, `none`을 명시적으로 검증하고, 생략 시 `Settings.cross_article_suppression`을 사용한다.

- seed는 dense 결과 앞 `context_seed_chunks`건을 `(version_id, article_no)`로 deduplicate한다.
- 제재 조문은 기존 `is_sanction_title()`로 판정한다. 여러 provision으로 저장된 조문은 `penalties`에 참조 대상을 합친다.
- `current`는 seed 안 제재 조문이 하나라도 있으면 전체 보강을 억제한다.
- `narrow`는 제재 seed의 참조 대상 중 같은 `version_id`의 비제재 conduct seed가 있을 때만 억제한다. 제재 seed 간 참조, 자기 참조, 다른 version·법령의 같은 조 번호는 억제 사유가 아니다.
- `none`은 seed의 제재 조문 여부와 무관하게 기존 후보 계산을 진행한다.

후보 조회, 동일 조문 중복 제거, source 순서, provision의 첫 chunk 선택, `cross_article_max_articles` cap과 dropped 계산은 HEAD의 `_sanction_chunks()` 경로를 그대로 보존한다. `search()`의 기본 호출도 `self.sanction_chunks(results)`라서 설정 기본값 `current`를 따른다. HEAD와 비교한 현재 규칙의 출력 경로에는 행동 변경을 확인하지 못했다. 함수명이 private `_sanction_chunks`에서 `sanction_chunks`로 바뀐 것은 저장소 내 호출부가 모두 갱신되어 있고, 기존 저장소 계약상 외부 API로 문서화된 함수가 아니므로 이번 범위에서는 수용한다.

설정은 `Literal["current", "narrow", "none"]`과 기본값 `current`로 제한되고, audit·평가 run에는 선택된 규칙이 기록된다. 따라서 측정 중 `none` 또는 `narrow`를 사용해도 기본 운영 경로가 바뀌지 않는다.

### 2.2 평가 스크립트와 run 기록

`eval/sanction_stage0.py`는 한 번 만든 dense 결과에 세 규칙을 적용하므로 변형 간 seed가 동일하다. 생성 호출 없이 dense, seed, variant별 suppression·added·dropped·gold 분류를 보존한다. 기존 output을 덮어쓰지 않는 검사도 있다.

`eval/run.py`는 새 run의 환경에 규칙명·dataset hash·모델 tag를 남기고, 반복 시도별로 retrieved refs와 audit의 resolved citations를 보존한다. 세 생성 run의 `git_dirty: true`도 원자료에 남아 있어 미커밋 상태를 숨기지 않았다.

본 리뷰에서는 사용자 지시에 따라 pytest·DB·Ollama를 실행하지 않았다. 구현 노트의 `make check` 및 측정 실행 기록은 기록으로만 검토했다.

## 3. 평가 원자료 검증

다음 다섯 JSON을 직접 읽어 Python `Counter`와 반복 시도 순회로 집계했다.

- `eval/runs/phase13_stage0_generated.json`
- `eval/runs/phase13_stage0_dataset.json`
- `eval/runs/20261215T021536Z.json` (`current`)
- `eval/runs/20261215T021825Z.json` (`narrow`)
- `eval/runs/20261215T021947Z.json` (`none`)

### 3.1 색인 생성 236문항

| 분류 | current | narrow | none | 평가 문서 §1 |
|---|---:|---:|---:|---:|
| 정답 제재 조문이 seed에 있음 | 60 | 60 | 60 | 일치 |
| 정답 제재 조문이 보강으로 붙음 | 74 | 127 | 137 | 일치 |
| 억제되어 정답을 잃음 | 63 | 10 | 0 | 일치 |
| 억제됐지만 정답 손실 없음 | 28 | 4 | 0 | 일치 |
| 억제되지 않았고 정답에 닿지 못함 | 11 | 35 | 39 | 일치 |
| 억제된 질문 수 | 151 | 61 | 0 | 일치 |
| 정답이 아닌 제재 조문이 붙은 질문 수 | 34 | 49 | 62 | 일치 |

`narrow`의 added 집합이 `none`의 added 집합에 포함되지 않는 문항은 0개였다. `current` 대비 added가 달라진 문항은 57개, `none`은 80개로 직접 계산되었다. 이 두 값은 평가 문서의 표에 직접 표시되지는 않지만 원자료 summary와도 일치한다.

### 3.2 dataset 58문항

sanction trigger는 10문항이었다. q022·q041·q051~q054의 보호 사례와 q055~q058의 회귀 사례를 variant별 `suppressed`, `added`, `class`에서 대조했으며 평가 문서 §2의 모든 셀이 일치했다.

- q041: 세 변형 모두 제110조 보강.
- q054: `none`만 제44조·제46조를 보강하고 `current`·`narrow`는 보강하지 않음.
- q055: `current`는 억제, `narrow`·`none`은 제110조 보강.
- q056·q057: `current`·`narrow`는 억제, `none`은 각각 정답 제재 조문을 보강.
- q058: `current`는 억제, `narrow`·`none`은 제31조 보강.

### 3.3 생성 반복 11문항 × 3변형 × 3회

세 run의 `environment.settings`에서 k=10, seed=5, max articles=2, threshold=null, dataset hash, embedding/LLM tag와 system prompt hash가 동일하고 규칙명만 달랐다. 각 run의 dense refs를 직접 비교한 결과 11문항의 dense 조문·순서는 변형 간 같았다.

`repeats.items.*.attempts[].cited`를 직접 순회해 q055~q058의 정답 인용 시도를 세면 다음과 같다.

| 변형 | 정답 인용 시도 | 평가 문서 §3 |
|---|---:|---:|
| current | 0/12 | 일치 |
| narrow | 4/12 | 일치 |
| none | 8/12 | 일치 |

문항 단위로 한 번이라도 정답을 인용한 문항은 각각 0/4, 2/4, 4/4로 평가 문서와 일치한다. q056의 비정답 제재 제116조, q057의 비정답 제45조 인용을 직접 세면 current 2회, narrow 3회, none 2회로 §3의 표와 일치한다. narrow의 1회 증가는 q057에서 current와 동일한 억제·동일한 근거를 받은 생성 시도의 변동이다. 인과를 narrow의 검색 변경으로 확정하지는 않지만, 사전 고정 기준상 적용 조건은 충족하지 못한다.

## 4. Exit criteria 판정

| 기준 | 판정 | 근거 |
|---|---|---|
| 세 변형을 동일 조건에서 비교한 원자료 저장 | 충족 | stage0 2개와 생성 run 3개에 환경·dataset hash·모델 tag·규칙명이 있다. |
| narrow의 version·seed·실참조 경계 고정 | 충족 | 코드·단위 테스트·구현 노트에 반영되어 있다. |
| dense/cross/suppression/resolved citation 기록 | 충족 | 생성 run의 attempt audit에 기록되어 있고 stage0는 생성 없는 검색 경계를 지킨다. |
| q041, q022·q051~q054, q055~q058, q046 회귀 확인 | 조건부 충족 | 검색·생성 결과는 기록됐지만 q056·q057 회복과 적용 조건 4가 미충족이다. |
| 적용·보류·되돌리기 근거 기록 | 충족 | 평가 문서 §5가 `current` 유지와 narrow 미적용을 기록한다. |
| 구현·측정 결과와 재현 정보 기록 | 조건부 충족 | 기록은 충분하나 run이 미커밋 변경(`git_dirty: true`)에서 생성되었다. 이는 투명하게 기록됐고, 이번 리뷰에서는 커밋하지 않는다. |
| make check 및 전용 테스트 실행 기록 | 조건부 충족 | 구현 노트에 기록은 있으나 본 리뷰에서는 사용자 지시대로 pytest를 재실행하지 않았다. |

## 5. 구현 노트 §5의 계획과 다르게 한 5건

| 번호 | 차이 | 판정 |
|---|---|---|
| 1 | stage0 원자료를 `docs/evaluation` 대신 `eval/runs`에 저장 | **수용**. 이번 plan의 `touches`와 재현 산출물 경계에 맞고, 기존 원자료를 덮어쓰지 않았다. |
| 2 | 생성 측정 문항을 11개로 유지 | **수용**. stage0에서 변형 차이가 확인된 q054~q058이 모두 포함되고, 고정 회귀셋 전체가 유지되었다. 다만 11문항·3회 결과를 전체 성능으로 일반화하지 않는다. |
| 3 | HNSW 통제 실험 스크립트를 추가하지 않음 | **수용(후속)**. 이번 Phase의 억제 규칙 원인 변수가 아니며, 기존 통제 실험 원자료와 방법 기록을 보존하는 후속 과제로 남긴다. |
| 4 | 미커밋 코드에서 측정 | **조건부 수용**. `git_commit`과 `git_dirty`가 원자료에 기록되어 재현성 위험을 공개했다. 이번 사용자 지시상 커밋은 할 수 없으므로, 이 상태에서 narrow를 적용하지 않는 조건으로 수용한다. |
| 5 | seed별 규칙을 네 번째 변형으로 구현하지 않고 저장 결과로만 추정 | **수용**. 계획의 세 변형 계약을 먼저 측정한다는 범위를 지켰고, 문서도 추정치로 명시했다. 실제 적용 판단에 사용하지 않는다. |

## 6. 적용 판정과 권고

`narrow`의 검색 결과는 current보다 보호 문항을 악화시키지 않았고 q055·q058의 후보 도달을 회복했다. 그러나 q056·q057을 회복하지 못했고, 생성 단계의 사전 기준인 “비gold 제재 인용이 current보다 늘지 않음”도 2회→3회로 미충족이다. 그러므로 **narrow 적용은 권고하지 않는다.**

이번 Phase의 권고는 **current 유지**다. `none`은 q056·q057까지 후보를 회복하지만 q054에서 무관 보강을 만들고, 자동 fallback으로 삼지 않도록 계획에서 고정되어 있다.

다음 실험을 승인한다면 **seed별 규칙을 네 번째 변형으로 측정**하는 것이 적절하다. 저장된 계산은 q055~q058 정답 도달과 q054 무관 보강 억제를 동시에 보일 가능성을 제시하지만, 실제 chunk 존재·cap·생성 변동을 반영한 측정이 아니므로 아직 근거가 아니다. 네 번째 변형은 동일 dense 결과와 동일 생성 설정에서 후보 층과 생성 층을 분리해 측정한 뒤, 별도 승인 없이는 기본값으로 적용하지 않아야 한다.

## 7. Must-fix / Should-fix / Nitpick

### Must-fix

- 이번 Phase의 기본값을 `current`로 유지하고 `narrow`를 기본값으로 변경하지 않는다. 현재 코드·평가 문서의 보류 판정을 유지해야 한다.
- seed별 네 번째 변형을 실제 코드·검색·생성으로 측정할지 사용자 승인 없이 진행하지 않는다. 진행한다면 추정표를 실측 결과로 승격하지 말고 새 원자료를 남긴다.
- Phase 13을 종료할 때 q056·q057 미회복과 생성 비gold 인용 기준 미충족을 “적용 실패”로 명시하고, `none`을 자동 fallback으로 사용하지 않는다.

### Should-fix

- 다음 생성 run에서는 변형별 `retrieved_refs`, `citations_resolved`, 답변 cited refs를 현재처럼 모두 보존하되, 검색 단계의 비gold 제재 조문과 생성 단계의 비gold 인용을 표에서 더 명확히 분리한다.
- 미커밋 상태 측정의 재현성 한계를 줄이기 위해 다음 측정부터는 변경 파일 목록 또는 별도 revision 식별자를 원자료에 함께 기록한다.
- HNSW 통제 실험 스크립트와 q055의 외부 원문 대조는 별도 후속 작업으로 보존한다. 이번 Phase의 적용 판정을 소급해 바꾸지는 않는다.

### Nitpick

- 구현 노트의 “양벌규정은 ... 따로 테스트하지는 않았다”는 문장과 실제 plan의 `is_sanction_title()` 경계를 함께 두어, 이번 Phase에서 의도적으로 품질 개선하지 않은 영역임을 더 짧게 명시할 수 있다.
- `sanction_chunks`가 저장소 내부의 private 호출을 대체했다는 점을 구현 노트에 “내부 호출부 전부 갱신”으로 한 줄 덧붙이면 함수명 변경의 추적성이 좋아진다.

## 8. 사용자 결정 필요

1. `current` 유지와 `narrow` 미적용을 이번 Phase의 최종 상태로 승인할지.
2. seed별 규칙을 네 번째 변형으로 다음 Phase에서 실제 측정할지, 아니면 현재 자료만 보존하고 보류할지.
3. 네 번째 변형을 측정할 경우, q055~q058의 gold 상태와 동일한 후보·생성 층 적용 기준을 유지할지.
4. 이번 Phase의 후속 과제(HNSW 통제 스크립트, q055 외부 원문 대조, run 스키마 명명 개선)를 다음 Phase로 이월할지.

## 재리뷰·최종 판정 — 2026-12-15

### 1. Must-fix 대응 확인

`docs/05_implementation/14_phase13.md` §7을 확인했다. 기본값 `current`는 유지되었고 `narrow`는 기본값으로 적용되지 않았다. seed별 규칙은 구현·측정하지 않고 사용자 승인 이후의 다음 Phase 과제로 남겼다. 또한 q056·q057 미회복과 생성 비gold 제재 조문 인용 기준 미충족을 `narrow` 적용 실패로 명시했으며, `none`을 자동 fallback으로 선택하지 않았다. 따라서 Must-fix는 모두 해소되었다.

### 2. 사용자 결정 반영

사용자는 다음을 결정했다.

1. Phase 13은 `current` 유지·`narrow` 미적용(적용 실패)으로 종료하고 커밋·PR한다.
2. seed별 규칙은 다음 Phase에서 네 번째 변형으로 구현해 같은 방법과 같은 적용 기준으로 측정한다. 기본값 변경은 측정 뒤 별도 승인을 받는다.
3. HNSW 통제 실험 스크립트 보존, q055 외부 원문 대조, run 스키마 표기 개선은 후속 과제로 이월한다.

### 3. 최종 판정

**Phase 13 최종 판정: 종료 — `current` 유지, `narrow` 적용 실패·미적용.** 이번 Phase의 적용 후보인 `narrow`는 q056·q057을 회복하지 못했고 생성 비gold 제재 조문 인용 기준도 충족하지 못했으므로 적용하지 않는다. `none`은 자동 fallback으로 사용하지 않는다. 사용자 결정에 따라 네 번째 변형과 이월 과제는 별도 다음 Phase에서 다루며, 현재 저장소의 운영 기본값 변경은 측정 및 별도 승인 전까지 금지한다.

