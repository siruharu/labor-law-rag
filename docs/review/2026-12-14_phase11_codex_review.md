---
date: 2026-12-14
author: Codex (Architect / Reviewer)
phase: 11
status: 최종 합격 (사용자 승인 대기)
---

# Phase 11 구현 리뷰 — 제재 후보 억제와 반복 평가

## 1. 검토 범위와 방법

다음 문서·원자료·현재 diff를 읽었다: Phase 11 계획서, 구현 노트, 평가 문서, A/B run JSON, `src/`, `tests/`, `eval/dataset.jsonl` diff. pytest, make, DB, Ollama는 실행하지 않았다.

## 2. 코드·테스트 검토

`Retriever._sanction_chunks()`는 seed를 `(version_id, article_no)`로 deduplicate하고, 제목이 `벌칙|과태료`에 맞는 provision이 seed에 하나라도 있으면 `([], 0)`을 즉시 반환한다. 따라서 다음은 코드상 의도대로 동작한다.

- 법령 버전이 여러 개 섞여도 seed의 version_id와 article_no를 함께 비교하므로 다른 버전의 같은 조문 번호가 억제를 일으키지 않는다. 후보 조회와 참조 map도 version_id별이다.
- 제목이 없는 조문은 SQL에서 제외되고 `is_sanction_title(None)`도 거짓이므로 제재 후보 원천이 되지 않는다.
- 같은 조문의 여러 chunk는 seed·present를 조문 단위로 deduplicate한다. 후보는 provision별 첫 indexed chunk 하나만 추가한다.

다만 이 세 경계는 현재 테스트로 직접 증명되지 않았다. 현재 새 테스트는 seed 내 제재, seed 밖 제재, 양벌규정 제외의 세 경우뿐이다. 특히 서로 다른 version의 동일 article_no, title 없는 provision, 동일 provision의 여러 chunk에서 억제·추가·중복 제거가 유지되는지 fixture가 없다. 계획 §4의 off/max=0 경로는 기존 테스트가 있으나 새 억제 fixture와 결합되어 있지 않다.

추가로, 억제는 한 seed의 제재 조문만으로 모든 cross-article 후보를 0개로 만들기 때문에 질문과 무관한 제재 seed가 정답 보강을 막을 수 있다. 이는 계획이 승인한 거친 규칙이며 이번 run에는 그 실패 유형이 없다. 버그로 단정하지 않고 설계 한계로 기록한다.

## 3. 감사·API 계약

현재 `RetrievalOutcome`과 audit에는 `cross_article_triggered`, `cross_article_added`, `cross_article_dropped_count`가 있다. seed 제재로 억제된 경우와 후보 자체가 없었던 경우가 모두 `triggered=true, added=0, dropped=0`이 된다. API의 `retrieved`에는 dense 결과만 남으므로 결과 조문은 일관되지만, 억제 사건 자체는 식별할 수 없다.

구현 노트 §3의 “audit/API 계약에 일관되게 기록” exit criterion을 충족하지 못했다. 억제 여부를 별도 boolean으로 audit에 기록하는 것을 **Must-fix**로 결정한다. `RetrievalOutcome`에 상태를 전달하고 `query/service.py`가 audit의 `retrieval_params`에 기록해야 하므로 계획 `touches`에 `src/labor_ai/query/service.py`를 추가했다. API 응답에도 같은 상태를 공개할지는 기존 API 계약을 확인해 Claude가 제안하되, 최소한 audit과 내부 outcome의 값은 일치해야 한다.

## 4. 평가 문서 독립 검증

Python 3로 두 run의 `repeats.n`과 `repeats.items`를 직접 읽었다. A와 B 모두 54문항, 문항당 `n=3`, 총 162회다.

- §2: A에서 cross-article이 붙은 문항은 q041·q054, B는 q041뿐이다. q041의 반복 3회는 모두 제110조를 포함하고, q054의 B 반복 3회는 모두 제48조만 인용한다. q054의 A 원자료에는 제44조·제46조가 추가되어 있다. 이는 평가 문서 §2와 일치한다.
- §3: q036과 q048은 A/B 각각 3회 모두 phrase 통과다. q027은 A 2/3, B 3/3이다. 원자료의 q027 A `expected_phrase_all`은 `False 1, True 2`, B는 `True 3`이다. 문서 주장과 일치한다.
- §4: q026은 A/B 모두 `refused=3, no_match=3`이다. q046은 A `answered=3`, B `answered=2/refused=1`이며 B의 phrase 결과는 `False 2, True 1`이다. q017은 반복마다 동일한 과다 인용이다. 문서의 문항별 분포와 일치한다.
- §5: run의 첫 시도 `metrics`는 A `ok/no_match=46/4`, B `45/5`, A refusal accuracy `1.0`, B `0.9815`, A citation recall `1.0`, B `0.9783`이다. 문서 표와 일치한다. B의 차이는 q046 한 건이며 억제 대상 문항이 아니다.

단, “벡터 검색 결과 54문항 모두 같다”는 표현은 dense 결과로 한정해 읽어야 한다. 전체 `items[].retrieved`는 cross_article 추가분 때문에 q041·q054에서 다르다. 평가 문서의 §2 표와 §6의 설명은 dense 목록이 같다는 의미로는 맞지만, 향후에는 `dense`와 `retrieved`를 명시적으로 구분해야 한다.

## 5. 구현 노트 §4 세 건의 결정

1. **audit에 억제 여부를 따로 기록하지 않음:** 기각. **Must-fix**다. seed 제재 억제와 후보 없음은 운영 진단상 다른 사건이다. 별도 상태를 추가하고 `service.py`까지 연결한다.
2. **A 측정 중 make check 실행:** 수치 비교의 무효 사유로 보지는 않는다. 다만 A 지연시간에는 간섭 가능성이 있고, 평가 문서가 이미 이를 고지했으므로 **Should-fix**로 기록한다. 본 리뷰에서는 재측정하지 않는다.
3. **억제가 필요한 실패형 문항을 추가하지 않음:** 이번 Phase의 측정 범위를 벗어난 결정으로 **수용**한다. 다만 규칙의 과억제 위험은 미측정이며 평가 문서 §6에 남아 있어야 한다. 새 질문을 만들기보다 다음 평가셋 변경 시 독립 문항으로 승인받는다.

## 6. Exit criteria 판정

| 기준 | 판정 | 근거 |
|---|---|---|
| 억제 규칙 구현·단위 테스트·audit/API 기록 | **실패** | 구현과 기본 테스트는 있으나 억제 상태가 별도 기록되지 않음. |
| q041 유지, q054 처리 | **통과** | 평가 문서 §2 및 A/B run의 `repeats.items`. |
| q027·q036·q048 수정·hash·비교자료 | **통과** | 평가 문서 §1·§3, 두 run의 동일 dataset hash. |
| A/B 각 `--repeats 3` 및 문항별 분포 | **통과** | 평가 문서 §4, 두 run `repeats.n=3`, 각 54개 item. |
| make check 및 관련 테스트 | **조건부 통과** | 구현 노트의 실행 기록은 있으나 본 리뷰에서는 재실행하지 않음. |
| 구현 노트 handoff | **통과** | 수정 파일·검사·결정·한계가 기록됨. |

## 7. Phase 11 최종 판정

**변경 요청.** 핵심 검색 규칙과 A/B 측정은 재현되었지만, audit exit criterion이 미충족이고 계획에 명시한 경계(다중 version·무제목·다중 chunk)의 직접 테스트 증거가 부족하다. Must-fix 반영 후 관련 테스트와 `make check`를 Claude가 실행하고 재제출해야 한다.

## 8. Must-fix

- seed 제재로 cross-article이 억제되었음을 나타내는 별도 상태를 `RetrievalOutcome` → `query/service.py` audit까지 전달한다. API에 노출하지 않는다면 그 계약과 이유를 테스트/문서로 명확히 한다.
- 서로 다른 법령 version에 같은 article_no가 있는 fixture, title 없는 provision, 동일 article의 여러 chunk fixture를 추가해 억제·추가·중복 제거 경계를 테스트한다.

## 9. Should-fix

- 평가 문서의 “벡터 검색 결과 동일”을 dense 결과 동일로 명시한다.
- A의 지연시간은 make check 간섭 가능성이 있으므로 성능 비교 결론에 사용하지 않고, 다음 반복 평가에서는 평가 실행과 검사를 분리한다.
- seed 제재가 질문과 무관한 경우 정답 보강을 놓치는 측정 문항을 후속 평가셋 변경으로 추가 검토한다.

## 10. Claude가 할 일 / 사용자 결정

Claude는 Must-fix의 service·audit 연결과 경계 테스트를 구현하고, 지정된 테스트·`make check` 결과를 구현 노트에 추가한다. 사용자는 별도 audit 필드의 이름과 API 응답 노출 여부를 결정한다. 그 결정 전까지 Phase 11은 승인하지 않는다.

## 재리뷰·최종 판정 — 2026-12-14

### 1. 재리뷰 범위와 결과

`git diff HEAD -- src tests`를 직접 읽어 최초 리뷰의 Must-fix 2건과 새 변경을 확인했다. pytest·make·DB·Ollama는 이번 재리뷰에서 실행하지 않았다. Claude 구현 노트 §6의 실행 기록은 재실행 결과가 아니라 Claude가 남긴 기록으로 취급한다.

- **Must-fix 1 — audit 억제 원인 기록: 해소.** `RetrievalOutcome.cross_article_suppressed`가 추가됐고, `Retriever.search()`에서 `_sanction_chunks()`의 억제 여부를 받아 `QueryService`의 `retrieval_params`에 `cross_article_suppressed`로 기록한다. 억제됨(`true`)과 미실행·후보 없음(`false`)을 구분하는 서비스 테스트도 있다.
- **Must-fix 2 — 경계 테스트: 해소.** 서로 다른 법령의 seed 혼합, seed 밖 제재 조문, 제목 없는 조문·참조 없는 seed, 동일 조문의 여러 chunk, 요청하지 않은 경우와 억제의 구분을 테스트한다. 테스트 코드는 계획의 touches 범위 안에 있다.
- **새 코드 버그: 발견하지 못함.** `version_id`와 `article_no`를 함께 비교하고, 억제 시 `added`와 `dropped`를 0으로 반환하며, API의 `retrieved` 조각 목록에는 감사용 boolean을 섞지 않는 흐름이 일관된다. 단, 이번 판정은 실행 검증이 아니라 diff와 기존 실행 기록에 근거한다.

### 2. 결정 사항

1. **필드명·API 미노출: 수용.** `cross_article_suppressed`는 의미가 명확하고 기존 `retrieved` 응답은 조각·출처 목록이라는 계약이므로 boolean을 API 응답에 추가하지 않는다. 이 사건은 요청별 `AnswerAudit.retrieval_params`와 내부 outcome에 기록한다. 구현 노트 §6과 테스트가 이 계약을 명시한다.
2. **리뷰 뒤 재측정 없음: 수용.** 변경은 보강 조각 선택을 바꾸지 않고 억제 여부의 반환·audit 기록과 테스트를 추가한 것이다. 따라서 기존 A/B 결과를 다시 측정하지 않는 것을 수용한다. 다만 이번 재리뷰에서 성능·정확도 수치를 새로 확정하지 않는다.
3. **롤백 행과 HNSW 관찰: 이번 Phase 추가 조치 없음.** [pgvector 공식 README](https://github.com/pgvector/pgvector)의 HNSW·iterative scan·vacuuming 절은 HNSW가 근사 검색이므로 결과가 달라질 수 있고, `hnsw.max_scan_tuples`·메모리 한계 및 iterative index scan이 결과 수에 영향을 줄 수 있다고 설명한다. 또한 HNSW vacuum이 오래 걸릴 수 있어 reindex 후 vacuum 절차를 제시한다. 이 자료는 “죽은 항목이 누적되어 검색 결과가 부족해질 수 있다”는 추정을 뒷받침하지만, 트랜잭션 롤백 행이 반드시 HNSW에 죽은 항목으로 남는다는 인과를 직접 확인해 주지는 않는다. 따라서 §7의 `pg_stat_user_tables` 전후 관찰·반복 실패는 **확인된 관찰**, 죽은 HNSW 항목이 원인이라는 판단은 **개연성 있는 추정**으로 기록한다. fixture 축 분리는 현재 테스트의 재현성 완화책으로 수용하되, 원인 확정이나 운영 보증으로 해석하지 않는다. 테스트 전용 DB 분리와 vacuum/reindex 절차 검토는 후속 과제로 넘긴다.

### 3. Exit criteria 판정

| 기준 | 최종 판정 | 근거 |
|---|---|---|
| 억제 규칙 구현·테스트·요청별 audit/API 계약 구분 | **통과** | outcome와 audit에 `cross_article_suppressed`를 기록하고, API 응답에는 노출하지 않는 계약을 수용·테스트함 |
| q041 유지, q054 처리 | **통과** | Phase 11 평가 문서와 기존 A/B run에 기록된 문항별 결과 |
| q027·q036·q048 수정·hash·비교자료 | **통과** | Phase 11 평가 문서 §1·§3 |
| A/B 각 `--repeats 3` 및 문항별 분포 | **통과** | 두 run의 `repeats.n`·문항별 기록 |
| `make check` 및 관련 테스트 | **조건부 통과** | 구현 노트 §2·§6의 Claude 실행 기록에 의존하며, Codex는 실행하지 않음 |
| 구현 노트 handoff | **통과** | 수정 파일·명령 결과·결정·한계·§7 발견이 기록됨 |

### 4. Phase 11 최종 판정

**최종 합격 — 사용자 승인 대기.** 최초 Must-fix 2건은 diff상 해소됐고, 새 코드에서 추가 Must-fix는 확인되지 않았다. audit 전용 억제 필드, 리뷰 뒤 재측정 생략, HNSW 관찰의 후속 이관을 위 결정대로 수용한다. 단, 실행 검증은 Claude의 기록에 한정되므로 사용자 승인 시 그 사실을 함께 고려해야 한다.

### 4.1 최초 Should-fix 3건의 처리

- 평가 문서의 “벡터 검색 결과 동일”은 dense 결과 기준으로 명확히 했으므로 **수용·해소**.
- A 측정 중 검사 실행으로 인한 지연시간 간섭 가능성은 평가 결론에서 사용하지 않고 재측정도 하지 않기로 했으므로 **수용**. 다음 반복 평가에서 실행과 검사를 분리한다.
- 질문과 무관한 seed 제재 조문으로 인한 과억제 문항은 이번 Phase에 추가하지 않고 후속 평가셋 과제로 남겼으므로 **수용·이관**.

### 5. 남은 항목과 후속 과제

- 질문과 무관한 seed 제재 조문이 다른 cross-article 보강까지 막는 과억제 가능성은 후속 평가셋에서 별도 측정한다.
- 테스트 전용 DB 분리와 HNSW 테스트 데이터의 vacuum/reindex 절차를 후속 운영·테스트 과제로 설계한다.
- 운영 색인의 삭제·갱신이 추가되기 전까지 §7의 운영 영향은 관찰이 아니라 위험 가설로 유지한다.
