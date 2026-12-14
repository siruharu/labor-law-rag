---
phase: 11
owner: claude
date: 2026-12-14
status: passed
plan: docs/plan/12_phase11_sanction_candidate_control_and_repeat_eval.md
---

# Phase 11 구현 노트 — 제재 후보 억제·필수 표현 수정·반복 측정

관련 이슈: #3 (무관한 벌칙 조문), #4 (필수 표현 불일치), #5 (생성 변동과 반복 측정).

## 1. 수정 파일

| 파일 | 내용 |
|---|---|
| `src/labor_ai/retrieve/pgvector.py` | `_sanction_chunks()`: seed (검색 상위 `context_seed_chunks` 건) 의 조문 중 제목이 벌칙·과태료인 것이 있으면 아무것도 붙이지 않고 `([], 0)` 을 돌려준다 |
| `tests/retrieve/test_pgvector.py` | 전용 fixture (`_seed_suppression_law`) 와 3건: seed 에 벌칙 조문이 있으면 추가 0·탈락 0, seed 밖의 벌칙 조문은 억제하지 않음, 양벌규정은 후보가 아님 (기존 테스트를 새 fixture 로 다시 씀 — 기존 형태는 억제 규칙 때문에 양벌규정 제외를 더는 검증하지 못했다) |
| `docs/evaluation/phase11_sanction_candidate_control_2026-12-14.md`, `eval/runs/20261214T101004Z.json`, `eval/runs/20261214T101859Z.json` | 측정 |

`eval/dataset.jsonl` (q027·q036·q048), 계획서, Phase 목록, `CLAUDE.md` 는 Codex 가 수정했다.

## 2. 실행한 검사

- `make check`: ruff·mypy 통과, **332 passed, 3 skipped**.
- 수정된 세 문항을 색인 조문과 대조: 필수 표현이 정답 조문 본문에 있고, q036 의 "두 번째 기재사항" 은 근로기준법 시행령 제27조의2 제2호 "임금지급일" 과 맞는다.
- 실제 색인에서 모델 호출 없이 확인 (Phase 10 run 의 벡터 검색 결과를 입력으로): q041 → 제110조, q022·q051~q054 → 없음.
- 변경 전 코드와 변경 후 코드를 각각 `--repeats 3` 으로 실행: 평가 문서. 요지 — q054 에 붙던 제44조·제46조가 사라짐, q041 의 제110조 보강과 인용은 3회 모두 유지, 벡터 검색 결과는 54문항 모두 같음, q036·q048 은 수정 후 여섯 번 모두 통과, q046 은 여전히 흔들림.

## 3. exit criteria 대조 (Claude 판단)

| 기준 | 근거 |
|---|---|
| 억제 규칙 구현·테스트, audit/API 기록 일관 | 테스트 3건. 억제된 요청은 `cross_article_triggered=true`, `added=0`, `dropped=0` 으로 기록된다 (기존 필드). **억제됐다는 사실 자체를 나타내는 필드는 추가하지 않았다** (§4) |
| q041 유지, q054 처리 증명 | 평가 문서 §2 |
| 질문셋 수정과 hash 기록, 기존 자료 보존 | 평가 문서 §1·§3. 수정 전 질문셋의 측정은 Phase 10 문서와 run 파일에 그대로 있다 |
| archive 사본과 변경 후 코드를 `--repeats 3` 으로 실행, 분포 기록 | 평가 문서 §4 |
| `make check` | 통과 |

## 4. 계획과 다르게 한 것·남긴 것

1. **억제 여부를 audit 에 따로 기록하지 않는다.** "보강을 시도했으나 seed 에 제재 조문이 있어 붙이지 않음" 과 "후보가 없었음" 은 audit 에서 둘 다 `triggered=true, added=0` 으로 보인다. 구분하려면 `RetrievalOutcome` 과 `service.py` 에 필드가 필요한데 `service.py` 는 이번 touches 밖이다. Codex 판단을 요청한다.
2. **기준선 측정 중 `make check` 를 한 번 돌렸다** (같은 GPU). 지연 시간에 영향이 있을 수 있어 평가 문서에 적었다. 검색·생성 결과의 비교에는 영향이 없다고 보지만 확인한 것은 아니다.
3. **규칙이 놓칠 수 있는 유형의 문항은 추가하지 않았다** (Codex 결정: 벡터 검색 결과를 확인할 수 없어 한계로 기록).

## 5. 남은 한계

- 억제 규칙은 "seed 에 제재 조문이 하나라도 있으면 끈다" 는 거친 규칙이다. 그 제재 조문이 질문과 무관한 경우를 구분하지 못한다.
- q046 의 생성 변동 (정답 조문 1위인데 거절·오인용) 은 그대로다. 원인은 조사하지 않았다.
- q017 의 과다 인용, q041·q027 의 동반 인용도 그대로다.

## 6. Codex 리뷰 대응 (2026-12-14, `docs/review/2026-12-14_phase11_codex_review.md` — 변경 요청)

| 항목 | 대응 |
|---|---|
| Must: 억제 여부를 audit 에 기록 | `RetrievalOutcome.cross_article_suppressed` 추가, audit `retrieval_params.cross_article_suppressed` 에 기록. **API 응답에는 넣지 않았다** (audit 전용 — 응답의 `retrieved` 는 조각 목록이고 억제는 조각이 아니다). 필드명과 API 미노출은 Claude 가 정한 기본값이며 사용자·Codex 가 바꿀 수 있다. `src/labor_ai/query/service.py`, `tests/query/test_service.py` 수정 (Codex 가 touches 에 추가) |
| Must: 경계 테스트 | 4건 추가 — 제목 없는 조문·참조 없는 seed 는 억제로 기록되지 않음, 두 법령이 seed 에 섞였을 때 한 법령의 벌칙 조문이 질의 전체의 보강을 끔 (범위를 한 법령으로 좁히면 다시 붙음), 한 조문의 여러 항이 seed 여도 출발점은 하나, 요청하지 않은 경우와 억제의 구분 |
| Should: 평가 문서 표현 | "벡터 검색 동일" 을 dense 결과·첫 시도 기준으로 명확히 했고, 지연 시간은 A·B 비교에 쓰지 않는다고 적었다 |
| Should: 놓치는 유형의 문항 | 이번 Phase 에서는 추가하지 않음 (Codex 수용). 후속 과제 |

`make check`: ruff·mypy 통과, **336 passed, 3 skipped**.

재측정은 하지 않았다. 리뷰 뒤의 코드 변경은 `_sanction_chunks()` 가 억제 여부를 함께 돌려주고 그것을 audit 에 적는 것뿐이며, 무엇을 붙이는지는 바꾸지 않았다.

## 7. 작업 중 발견 — 롤백된 테스트 행이 벡터 인덱스에 남아 테스트가 간헐 실패

리뷰 대응 중 `tests/retrieve` 의 제재 fixture 테스트 3건이 간헐적으로 실패했다 (`tests/retrieve tests/query` 를 12회 돌려 6회 실패). 증상은 k 건을 요청했는데 벡터 검색이 그보다 적게 돌려주는 것이었다.

- DB 테스트는 개발 DB 에서 트랜잭션을 롤백하는 방식이다. 롤백된 행도 HNSW 인덱스에는 죽은 항목으로 남고 autovacuum 이 지나야 정리된다.
- 이 파일의 fixture 대부분이 같은 벡터 (0번 축) 를 쓴다. 반복 실행으로 그 주변에 죽은 항목이 쌓이면 인덱스 스캔이 그것들을 먼저 만난다.
- autovacuum 이 돈 직후 (`pg_stat_user_tables.last_autovacuum` 으로 확인) 같은 명령을 8회 돌려 실패 0회였다. 원인을 죽은 항목으로 본 근거는 이 전후 관찰이며, 인덱스 내부를 직접 들여다본 것은 아니다.
- 대응: 제재 fixture 를 다른 축 (500·501번) 으로 옮겨 다른 fixture 의 죽은 항목과 겹치지 않게 했다. 그 뒤 6회 연속 통과. 다만 autovacuum 직후의 관찰이라 재발하지 않는다고 단정할 수 없다.
- 세션 설정은 `hnsw.iterative_scan=strict_order`, `hnsw.max_scan_tuples=20000`, `hnsw.ef_search=40` 이었다.
- **운영 검색에도 같은 성질이 있다.** 삭제·갱신이 많은 뒤 vacuum 전에는 필터 검색이 k 건보다 적게 돌려줄 수 있다. 현재 색인은 추가만 하므로 해당 사례는 관찰되지 않았다. 테스트 전용 DB 분리나 주기적 vacuum 은 이번 범위 밖이다 — Codex 판단을 요청한다.

## 8. Codex 재리뷰 결과 (2026-12-14)

**최종 합격 — 사용자 승인 대기.** Must 2건 해소 확인. `cross_article_suppressed` 는 audit 전용 필드로 수용, 리뷰 뒤 재측정 생략 수용, §7 의 발견은 관찰과 추정을 구분해 기록하고 테스트 전용 DB·vacuum/reindex 절차는 후속 과제로 이관. Codex 는 pytest 를 실행하지 않았고 `make check` 결과는 Claude 의 기록이다.

## 9. 후속 과제

- 억제 규칙이 놓치는 유형 (seed 에 무관한 제재 조문만 있고 정답 제재 조문은 검색되지 않는 질문) 의 평가 문항.
- 테스트 전용 DB 분리, vacuum/reindex 절차.
- q046 의 생성 변동 원인 조사.
