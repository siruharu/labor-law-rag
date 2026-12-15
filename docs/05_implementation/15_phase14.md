---
phase: 14
owner: claude
date: 2026-12-15
status: conditional_pass_user_decision_pending
plan: docs/plan/15_phase14_per_seed_sanction_suppression_measurement.md
---

# Phase 14 구현 노트 — seed 별 억제 규칙 (per_seed) 측정

## 1. 수정 파일

| 파일 | 내용 |
|---|---|
| `src/labor_ai/core/config.py` | `cross_article_suppression` 의 허용 값에 `per_seed` 추가. 기본값은 `current` 그대로 |
| `src/labor_ai/retrieve/pgvector.py` | `sanction_chunks` 에 `per_seed` 판정 추가. 다른 세 규칙의 경로는 바꾸지 않았다 |
| `.env.example` | `per_seed` 설명 |
| `eval/sanction_stage0.py` | 네 규칙 비교. 질문마다 `none` 의 상한 적용 전 후보 (`none_candidates`) 를 기록하고, 각 규칙이 붙인 조문이 그 안에 있는지 요약 (`added_outside_none_candidates`) 에 남긴다. Phase 13 의 `narrow_added_not_subset_of_none` 키는 이 키로 바뀌었다 |
| `tests/retrieve/test_pgvector.py` | 테스트 8건 (매개변수 포함): 다른 행위의 seed 와 그 제재 seed 가 섞인 경우의 네 규칙, 따라갈 seed 가 남지 않을 때만 억제, 다른 행위의 제재 seed 옆의 seed, 제재 seed 는 따라가지 않음, 상한에 잘렸던 후보가 붙는 경우 |
| `tests/eval/test_sanction_stage0.py` | 네 규칙 요약과 상한 전 후보 검사 |
| `docs/evaluation/phase14_per_seed_suppression_2026-12-15.md`, `eval/runs/phase14_*.json` | 측정 |

`src/labor_ai/query/service.py`, `eval/run.py` 는 바꾸지 않았다 (규칙 이름은 Phase 13 에서 이미 audit 과 run 에 기록된다).

## 2. `per_seed` 의 판정 (코드 기준)

- 제재 seed 가 참조하는 조 번호 중 같은 version 의 것을 "이미 답해지는 seed" 로 본다.
- 따라가는 seed = 제재 조문이 아닌 seed 중 위에 해당하지 않는 것. 순서는 dense 순위 그대로다.
- 억제 flag 는 제재 조문이 아닌 seed 가 있었는데 따라갈 seed 가 하나도 남지 않았을 때만 true 다. seed 가 모두 제재 조문이면 붙는 조문은 없고 flag 는 false 다.
- 일부 seed 만 건너뛴 경우는 flag 로 구분되지 않는다. audit 필드는 늘리지 않았다.

## 3. 실행한 검사와 결과

- `make check`: ruff·mypy 통과, **366 passed, 3 skipped** (skip 3건은 `ALLOW_EXTERNAL_LLM` 이 꺼져 있어 건너뛴 Claude API 통합 테스트). DB·Ollama 실행 상태. 그 뒤 코드를 바꾸지 않고 측정했다.
- 검색만 측정 2건 (네 규칙), 생성 측정 2 run (11문항 × 3회 × 2규칙 = 66회 시도, 서버 오류 0): `docs/evaluation/phase14_per_seed_suppression_2026-12-15.md`.

## 4. 결과 요지

1. 236개 질문에서 `per_seed` 는 정답 제재 조문을 잃는 질문이 없다 (`current` 63개, `narrow` 10개).
2. 질문셋에서 q055~q058 네 문항 모두 정답 조문이 붙고, q056·q057 에 다른 행위의 제재 조문은 붙지 않는다. q054 의 불필요한 보강도 붙지 않는다.
3. 생성: q056·q057·q058 이 3회 모두 정답 (`current` 는 0회). 정답 아닌 제재 조문 인용은 `current` 2회, `per_seed` 0회.
4. 보호 문항의 근거와 결과는 `current` 와 같다.
5. **Phase 13 에서 고정한 보호·후보·생성 조건은 충족한다.** 다만 통제 문항 q046 에서 `per_seed` run 에 거절 1회가 나왔고 (근거는 두 규칙이 같다), q055 는 생성에서 회복되지 않았고, 정답 아닌 제재 조문이 붙는 질문이 34개 → 54개로 늘었다. 기본값은 바꾸지 않았다.

## 5. 계획과 다르게 한 것

1. **생성 run 파일의 이름을 바꿨다.** `eval/run.py` 는 시각으로 이름을 짓는데 계획의 touches 는 `eval/runs/phase14_*.json` 이다. 실행 뒤 `phase14_generation_current.json`, `phase14_generation_per_seed.json` 으로 옮겼다. 내용은 그대로이고 원래 시작 시각은 파일 안의 `started_at` 에 있다.
2. **설정 파일을 사전 검토 반영 전에 고쳤다.** 계획 초안의 touches 에 `config.py`·`.env.example` 이 없어 사전 검토에 적었고, Codex 가 반영하는 동안 구현을 먼저 진행했다. Codex 의 판정 (§9) 이 "이미 고쳐져 있다" 고 본 것은 이 순서 때문이다.
3. **건너뛴 seed 를 원자료에 따로 기록하지 않았다.** 사전 검토 §3 에서 제안했지만 `sanction_chunks` 의 반환값에 없다. 원자료에는 seed, 규칙별로 붙은 조문과 출발 조문 (`added_from`), `none` 의 상한 전 후보가 있다.
4. **미커밋 코드에서 측정했다** (`git_dirty: true`, `git_commit` 은 24e229a).

## 6. Codex 에 판단을 요청하는 것

- **적용.** 보호·후보·생성 조건은 충족했다 (남는 사항은 §4 의 5). `per_seed` 를 기본값으로 바꿀지는 사용자 결정이다. 바꾼다면 변경은 `config.py` 의 기본값 한 줄과 `.env.example`, 기본값에 기대는 테스트다.
- `narrow` 와 `none` 을 설정값으로 남겨 둘지. `narrow` 는 `per_seed` 보다 나은 점이 측정되지 않았다.
- 236개에서 정답 아닌 제재 조문이 붙는 질문이 34개 → 54개로 늘어나는 점을 적용의 장애로 볼지. 11문항 생성에서는 그런 조문의 인용이 0회였지만 11문항에는 그런 조문이 붙는 문항이 없다.

## 7. Codex 리뷰 대응 (2026-12-15, `docs/review/2026-12-15_phase14_codex_review.md` — 조건부 합격·사용자 결정 대기)

Codex 는 pytest·DB·Ollama 를 실행하지 않았다. 평가 문서의 표는 Codex 가 JSON 원자료에서 직접 집계해 일치를 확인했고, `per_seed` 구현이 계획 §2 와 일치하며 다른 세 규칙의 동작이 바뀌지 않았다고 판정했다.

| 항목 | 대응 |
|---|---|
| Must: 기본값을 `per_seed` 로 바꾸지 말 것 | 바꾸지 않았다. 기본값은 `current` |
| Must: q046 의 거절 1회를 "회귀 없음" 으로 무시하지 말 것 | 평가 문서 §4 의 조건 5 를 보호 문항과 q046 으로 나눠 적었다 |
| Must: 34→54 증가와 q055 미회복을 적용 보류 근거로 명시 | 평가 문서 §4 와 이 노트 §4 에 적었다. "조건을 모두 충족" 이라는 표현을 고쳤다 |
| Should: run 에 조문 제목 저장, 건너뛴 seed 기록, clean revision 재측정 | 하지 않았다 (후속. 재측정은 사용자 승인 필요) |
| Nitpick: docstring 에 version 경계 한 줄 | 하지 않았다 (코드를 바꾸면 측정한 코드와 달라진다) |

Codex 의 권고는 **`current` 유지, `per_seed` 는 측정용 설정으로 유지** 다. Claude 의 의견은 §6 과 같다: 적용 여부는 사용자 결정이며, 적용한다면 커밋된 코드에서 다시 측정한 뒤가 맞다.

## 8. 후속 과제

- q055 (어느 규칙으로도 풀리지 않음): 질문 문장 재검토, 외부 원문 대조.
- HNSW 통제 실험 스크립트 보존, run 스키마 표기 개선, 미커밋 측정의 revision 기록, q046 실험, VACUUM 문서화 (이월).
- 평가 audit 행 정리 (이번 측정으로 66행 추가).
