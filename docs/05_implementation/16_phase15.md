---
phase: 15
status: measured_apply_failed
plan: docs/plan/16_phase15_per_seed_apply_decision.md
---

# Phase 15 구현 노트 — per_seed 적용 판정

## 1. 측정 전 상태 (2026-12-15)

- 기준 브랜치: `master` (PR #9·#10·#11 병합 뒤), 작업 브랜치 `phase-15-per-seed-apply-decision`.
- 측정 전 계약: `cross_article_suppression` 허용 값 `current`·`narrow`·`none`·`per_seed`, 기본값 `current`. 측정 단계에서는 바꾸지 않는다.
- 적용 판정 기준은 계획 §5 를 그대로 쓴다. 이 노트는 기준을 다시 적지 않고, 판정 스크립트가 기준을 어떻게 옮겼는지만 적는다 (§3).
- `.env` 는 읽지 않았다.

## 2. 측정 지원 변경 (측정 전에 커밋)

| 파일 | 내용 |
|---|---|
| `eval/phase15_select_non_gold_sample.py` | 새 파일. stage0 원자료에서 `per_seed` 에만 비정답 조문이 붙는 문항을 모집단으로 잡고, id 정렬 뒤 균등 간격으로 8문항을 고른다. 선정 기록(JSON) 과 `eval/run.py` 용 dataset(JSON Lines) 을 쓴다. 기존 파일은 덮어쓰지 않는다. |
| `eval/phase15_judge.py` | 새 파일. 생성 run 4개·stage0 2개·표본 기록을 읽어 계획 §5 기준을 문항별로 판정한다. JSON 만 읽고 추정하지 않는다. |
| `eval/run.py` | attempt 의 audit 기록에 조문 제목(`title`) 을 함께 남긴다 (근거·해석된 인용 모두). `--out` 으로 출력 파일을 지정할 수 있고, 이미 있는 파일은 덮어쓰지 않는다. |
| `tests/eval/test_phase15.py`, `tests/eval/test_run.py` | 위 동작의 테스트. |

검색·생성 경로(`src/`) 는 건드리지 않았다.

## 3. 판정 스크립트가 기준을 옮긴 방식

계획 §5 의 문장을 코드로 옮기면서 정한 것이다. 모두 측정 전에 정했다.

- **제재 조문**: 조문 제목이 검색기의 `is_sanction_title` 에 해당하는 조문. 제목은 run 의 audit 기록에서 읽는다. 제목이 없는 기록이 있으면 `insufficient`.
- **gold 제재 조문**: 문항의 gold 조문. 고정 11문항 중 q046 을 뺀 10문항과 표본 문항의 gold 는 모두 제재 조문이다.
- **근거 비교**: attempt 번호가 같은 것끼리 `(version_id, article_no, chunk_id)` 정렬 목록을 비교한다. 5회 모두 같으면 `evidence_same_all_attempts`, 하나라도 다르면 `evidence_differs`.
- **기준 1**: run 4개와 stage0 2개의 `git_commit` 이 하나이고 모두 `git_dirty: false`. 같은 묶음의 두 run 은 환경 기록이 억제 규칙 값만 다르다. 반복 5회와 문항 id 가 계획과 같다. 이번 리비전의 stage0 에서 표본 선정을 다시 했을 때 모집단과 표본이 같다.
- **기준 2**: `per_seed` run 의 각 attempt 에 붙은 조문(`origin` 이 dense 가 아닌 것)이 같은 리비전 stage0 의 `none_candidates` 안에 있다. run 의 dense 결과가 stage0 의 dense 와 다르면 대조할 수 없으므로 `insufficient`.
- **기준 3**: q041 은 `per_seed` 5회 모두 근거에 gold 가 있다. q022·q051~q054 는 `per_seed` 근거에 `current` 근거에 없던 비정답 제재 조문이 없다. 생성 비교(gold 인용 attempt 수가 줄지 않고 거절 attempt 수가 늘지 않음)는 `evidence_differs` 인 문항에만 적용하며, q022·q051~q054 에 q041 을 더해 적용한다 (계획 문장보다 넓게 잡았다).
- **기준 4**: 고정 11문항과 표본 8문항 가운데 `evidence_differs` 인 문항마다, attempt 별로 조문 단위 중복을 없앤 비정답 제재 조문 인용 수의 5회 합이 `current` 보다 크지 않다.
- **기준 5**: q056~q058 은 `per_seed` 5회 모두 근거에 gold 가 있고, `evidence_differs` 이면 gold 인용 attempt 수가 `current` 보다 많다.
- **기준 6**: q046 의 두 규칙 결과를 `reported` 로 남긴다. 합격·실패에 넣지 않는다.
- **q055**: `deferred` 로 따로 남긴다. 기준 5 에는 넣지 않고, 기준 2·4 에는 다른 문항과 같이 들어간다.
- 서버 오류 attempt, audit 기록 없음, attempt 수가 5가 아님 → `insufficient`.

## 4. 실행한 테스트 (측정 전)

- `make check`: ruff·mypy 통과, 379 passed, 3 skipped (건너뛴 3개는 `ALLOW_EXTERNAL_LLM` 이 꺼져 있어 실행하지 않는 Claude API 통합 테스트).

## 5. 측정과 판정

- 측정 지원 커밋 `3ceeef9`, 표본 선정 커밋 `8841078`. 측정은 `8841078` 의 깨끗한 작업 트리에서 했다 (시작·종료 시점 모두 `git status --porcelain` 0줄).
- 측정 중 트리를 깨끗하게 두려고 출력은 저장소 밖 임시 폴더에 쓰고, 끝난 뒤 `eval/runs/phase15_*.json` 으로 복사했다. 표본 선정 파일은 Phase 14 원자료에서 결정적으로 나오므로 측정 전에 커밋했다.
- 생성 190회, 서버 오류 없음.
- `eval/phase15_judge.py` 판정: **fail**. 기준 1·2·3·5 통과, 기준 4 실패 (표본 3문항에서 비정답 제재 조문 인용 증가). 결과와 표는 `docs/evaluation/phase15_per_seed_apply_decision_2026-12-15.md`.
- 계획 §6 의 8번에 따라 적용 변경을 하지 않았다. `config.py`, `.env.example`, `pgvector.py` 는 그대로다.

## 6. 계획과 다르게 한 것·남은 것

- 기준 3 의 생성 비교에 q041 을 포함했다 (§3). 결과에는 영향이 없었다 (근거가 같아 비교 대상이 아님).
- 계획 §4 의 "seed, 변형별 dropped" 는 검색 비교 파일에 있고 생성 run 에는 없다. 판정에는 쓰이지 않는다.
- 평가용 audit 행이 190개 늘었다. 정리는 이전 Phase 에서 이월된 과제 그대로다.
- q055: `per_seed` 근거에 gold 가 5회 모두 있었지만 인용 0회. 후속 과제.
- q046: 근거가 같은데 거절이 `per_seed` run 에서 1회. Phase 14 와 같은 방향이지만 원인은 확인 못 함.
