---
phase: 13
owner: claude
date: 2026-12-15
status: passed
plan: docs/plan/14_phase13_narrow_sanction_suppression_measurement.md
---

# Phase 13 구현 노트 — 좁은 제재 억제 규칙 측정

## 1. 수정 파일

| 파일 | 내용 |
|---|---|
| `src/labor_ai/core/config.py` | 설정 `cross_article_suppression` (`current` \| `narrow` \| `none`, 기본값 `current`). 다른 값은 설정 검증에서 거부된다 |
| `src/labor_ai/retrieve/pgvector.py` | `_sanction_chunks` → `sanction_chunks(dense, suppression=None)`. 세 규칙을 한 함수에서 판정한다. 규칙을 인자로 줄 수 있어 한 번의 dense 결과에 세 규칙을 적용할 수 있다. 기본 동작 (`current`) 은 바뀌지 않았다. 저장소 안의 호출부 (`Retriever.search`) 는 새 이름으로 바꿨고 다른 호출부는 없다 |
| `src/labor_ai/query/service.py` | audit `retrieval_params` 에 `cross_article_suppression` (규칙 이름) 기록. API 응답은 바꾸지 않았다 |
| `.env.example` | `CROSS_ARTICLE_SUPPRESSION` 설명 (`none` 은 측정용) |
| `eval/run.py` | 시도마다 `audit` 필드 저장: 규칙 이름, 억제 여부, 보강 수, audit 의 `retrieved_refs`, `citations_resolved`. 반복 시도 (`repeats.items.*.attempts[]`) 에 `retrieved` 와 `audit` 추가. 환경 정보에 규칙 이름 추가 |
| `eval/sanction_stage0.py` | 새 파일. 생성 없이 임베딩·검색만으로 세 규칙을 비교한다. 색인에서 질문을 만들거나 (`--dataset` 없음) 질문셋을 쓴다. 이미 있는 출력 파일은 덮어쓰지 않는다 |
| `tests/retrieve/test_pgvector.py` | 테스트 7건: 다른 행위의 제재 seed, seed 를 참조하는 제재 seed (참조가 다른 항에 있는 경우 포함), 자기 참조·제재 seed 끼리의 참조, 다른 법령의 같은 조 번호, seed 밖의 제재 조문, 한 dense 결과에서 세 규칙 계산, 설정 기본값·거부 |
| `tests/query/test_service.py` | audit 의 규칙 이름 |
| `tests/eval/test_run.py`, `tests/eval/test_sanction_stage0.py` | audit 필드의 시도별 저장, 이전 audit 행 (규칙 이름 없음) 읽기, 질문 생성·분류·요약, 덮어쓰기 거부 |
| `docs/evaluation/phase13_narrow_suppression_2026-12-15.md`, `eval/runs/phase13_stage0_*.json`, `eval/runs/20261215T02*.json` | 측정 |

`eval/dataset.jsonl` 은 바꾸지 않았다 (q055 는 confirmed).

## 2. 좁은 규칙의 판정 (코드 기준)

- seed 는 dense 결과의 앞 `context_seed_chunks` 건이고, (`version_id`, `article_no`) 단위로 본다.
- 제재 조문은 `is_sanction_title()` 이 참인 provision 이 하나라도 있는 조다. 한 조가 여러 provision (항) 으로 저장돼 있으면 참조 대상을 합친다.
- `narrow` 는 제재 seed 가 참조하는 조 번호가 **같은 version 의, 제재 조문이 아닌 seed** 에 있을 때만 억제한다. 자기 참조는 무시한다. 제재 seed 끼리의 참조, 다른 법령의 같은 조 번호는 억제 사유가 아니다.
- 억제되지 않으면 `none` 과 같은 경로로 붙인다. 이때 제재 seed 자신도 출발 조문이다.
- 양벌규정은 `is_sanction_title()` 이 거짓이다 (정규식이 "벌칙\|과태료" 만 본다). seed 에 있으면 제재 조문이 아닌 seed 로 취급된다. 이 경우를 따로 테스트하지는 않았다.

## 3. 실행한 검사와 결과

- `make check`: ruff·mypy 통과, **358 passed, 3 skipped** (skip 3건은 `ALLOW_EXTERNAL_LLM` 이 꺼져 있어 건너뛴 Claude API 통합 테스트). DB·Ollama 실행 상태.
- 검색만 측정 2건, 생성 측정 3 run (11문항 × 3회 × 3규칙 = 99회 시도, 서버 오류 0): `docs/evaluation/phase13_narrow_suppression_2026-12-15.md`.
- 생성 측정은 `make check` 를 통과한 코드로 실행했고, 그 뒤 코드를 바꾸지 않았다.

## 4. 결과 요지

1. 새 스크립트의 `current` 결과가 Phase 12 0단계와 같다 (236개 중 손실 63개).
2. `narrow` 는 그 63개 중 53개를 되찾고 10개를 여전히 잃는다.
3. 질문셋에서 `narrow` 는 q055·q058 을 되찾고 **q056·q057 은 되찾지 못한다.** seed 안의 제재 조문이 질문과 다른 seed 조문을 참조하면 억제가 유지된다.
4. 생성: q058 은 `current` 거절 3회 → `narrow` 정답 3회. q056·q057 은 `narrow` 에서도 다른 행위의 제재 조문 인용이나 거절이다.
5. 보호 문항 (q022, q041, q051~q054) 은 `narrow` 에서 근거와 결과가 `current` 와 같다.
6. **계획 §6 의 적용 조건을 모두 충족하지 못했다** (조건 4). 기본값은 `current` 그대로 두었다.

## 5. 계획과 다르게 한 것

1. **검색만 측정의 원자료를 `eval/runs/` 에 두었다.** Phase 12 는 `docs/evaluation/*.json` 에 두었지만 이번 계획의 touches 는 `docs/evaluation/phase13_*.md` 와 `eval/runs/*.json` 이다.
2. **생성 측정 문항을 늘리지 않았다.** 58문항 검색 비교에서 규칙에 따라 붙는 조문이 달라지는 문항 (q054~q058) 이 모두 고정 11문항 안에 있었다.
3. **HNSW 통제 실험 스크립트는 넣지 않았다.** 계획 §3 의 표는 "0단계·통제 실험 스크립트" 를 함께 적었지만 통제 실험은 이번 측정에 쓰이지 않는다. 0단계 스크립트만 넣었다.
4. **미커밋 코드에서 측정했다.** run 파일의 `git_commit` 은 계획 문서 커밋 (b140b48) 이고 `git_dirty` 가 true 다. 커밋은 사용자 승인 뒤에 하기 때문이다.
5. **평가 문서 §6 의 "seed 별 규칙" 은 계획에 없는 계산이다.** 저장된 검색 결과로 계산만 했고 코드에 넣지 않았다.

## 6. Codex 에 판단을 요청하는 것

- **적용 판정.** 사전에 고정한 기준으로는 `narrow` 를 적용할 수 없다 (평가 문서 §5). 다만 미충족 사유 둘은 성격이 다르다. (a) q056·q057 미회복은 규칙의 한계다. (b) 정답 아닌 제재 조문 인용 2회 → 3회는 `narrow` 와 `current` 의 근거가 같은 문항 (q057) 에서 생긴 차이다.
- **다음 단계 후보.** (1) `current` 유지. (2) `narrow` 적용 — 검색 단계에서 `current` 보다 나빠진 문항은 없지만 기준 미충족이고 q056·q057 을 풀지 못한다. (3) seed 별 규칙 (평가 문서 §6) 을 네 번째 변형으로 구현해 같은 방법으로 측정 — 추정으로는 q055~q058 을 모두 되찾고 q054 의 불필요한 보강도 없다.
- 설정값 `none` 과 `narrow` 를 코드에 남겨 둘지. 지금은 기본값이 아니어서 운영 동작에 영향이 없다.
- q055 는 규칙 비교에 거의 기여하지 않는다. 질문 문장을 고칠지.

## 7. Codex 리뷰 대응 (2026-12-15, `docs/review/2026-12-15_phase13_codex_review.md` — 조건부 합격)

Codex 는 pytest·DB·Ollama 를 실행하지 않았다. 평가 문서 §1~§3 의 표는 Codex 가 JSON 원자료에서 직접 집계해 일치를 확인했다.

| 항목 | 대응 |
|---|---|
| Must: 기본값 `current` 유지, `narrow` 미적용 | 코드 기본값은 `current` 다. 바꾸지 않았다 |
| Must: seed 별 규칙의 측정은 사용자 승인 뒤에만 | 구현하지 않았다. 평가 문서 §6 은 계산만 한 추정으로 표시돼 있다 |
| Must: 종료 시 "적용 실패" 로 명시, `none` 을 자동 fallback 으로 쓰지 않음 | **이번 Phase 의 `narrow` 적용 판정은 실패다** (q056·q057 미회복, 정답 아닌 제재 조문 인용 2회 → 3회). `none` 은 설정값으로만 있고 어떤 경로에서도 자동으로 선택되지 않는다 |
| Should: 검색·생성 단계의 표 분리, 미커밋 측정의 revision 기록, HNSW 스크립트·q055 외부 원문 대조 | 하지 않았다 (후속) |
| Nitpick: 호출부 갱신 한 줄 | §1 에 적었다 |

## 8. 후속 과제 (이번 Phase 에서 하지 않은 것)

- q046 temperature·근거 순서 실험, VACUUM 권한·비용 문서화 (계획에서 제외).
- HNSW 통제 실험 스크립트의 정식 보존.
- 평가 audit 행 정리 (이번 측정으로 99행이 늘었다. 절차는 Phase 12 구현 노트 §4).
