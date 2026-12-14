---
phase: 10
owner: claude
date: 2026-12-14
status: passed             # Codex 최종 판정 2026-12-14 합격 (docs/review/2026-12-14_phase10_codex_review.md)
plan: docs/plan/11_phase10_cross_article_evidence.md
---

# Phase 10 구현 노트 — 조문 간 참조를 이용한 제재 근거 확장

## 1. 수정 파일

| 파일 | 내용 |
|---|---|
| `src/labor_ai/query/intent.py` | `SANCTION_TERMS` (계획 §3.1 의 고정 목록 17개), `asks_about_sanction()` — 질문에 목록의 표현이 글자 그대로 있으면 True. **계획 touches 밖** (§5) |
| `src/labor_ai/retrieve/pgvector.py` | `referenced_articles()` (본문에서 같은 법령의 조문 번호 추출, 조 범위 전개), `is_sanction_title()`, `RetrievedChunk.origin`·`referenced_from` (기본 `dense`), `distance`·`similarity` 는 `None` 허용, `RetrievalOutcome.cross_article_added`·`cross_article_dropped`, `Retriever.search(..., cross_article=False)` 와 `_sanction_chunks()`, `ContextPacker` 가 보강 조각을 seed 뒤·sibling 앞에 배치 |
| `src/labor_ai/query/service.py` | 검색 전에 제재 질문 판별 → `cross_article=True` 전달. API `retrieved` 와 audit `retrieved_refs` 에 `retrieval_origin`, 보강 조각에는 `cross_article_from`·`cross_article_reason`. audit `retrieval_params` 에 `cross_article_enabled`·`triggered`·`max`·`added`·`dropped_count` |
| `src/labor_ai/core/config.py`, `.env.example` | `CROSS_ARTICLE_EVIDENCE_ENABLED` (기본 true), `CROSS_ARTICLE_MAX_ARTICLES` (기본 2, 0 이면 끔) |
| `eval/run.py` | 순위·유사도 지표는 `retrieval_origin` 이 `cross_article` 이 아닌 결과만으로 계산. 문항별 `cross_article_count`·`cross_article_gold`, 집계 `metrics.cross_article`, 환경에 설정값 기록 |
| `tests/query/test_intent.py` | 목록의 모든 표현, 일치·불일치 질문, 질문셋에서 판별되는 문항이 정확히 6개임 |
| `tests/retrieve/test_pgvector.py` | 참조 표기 14종, 제목 판별, DB 테스트 7건 (보강 순서·출처, 요청·설정 없으면 미작동, dense 결과 불변, 상한과 탈락 수, 이미 검색된 조문 중복 없음, 임계치 통과분만 따라감, 같은 법령 버전 안에서만), packer 4건 |
| `tests/query/test_service.py` | 제재 질문의 호출 인자·API·audit, 법령명 명시 + 제재, 비제재 질문, 설정으로 끈 경우 |
| `tests/generate/test_generate.py` | 유사도 없는 보강 조각이 프롬프트에 라벨로 들어가고 그 라벨 인용이 검증을 통과 |
| `tests/api/test_query_contract.py`, `tests/query/test_coverage.py` | 기대값만 갱신 (`retrieval_origin` 필드, q051·q053 의 법령명). **계획 touches 밖** (§5) |
| `docs/evaluation/phase10_cross_article_evidence_2026-12-14.md`, `eval/runs/2026121408*.json` 6개 | 측정 |

`eval/dataset.jsonl` 의 q051~q054 와 계획서·Phase 목록·`CLAUDE.md` 는 Codex 가 수정했다.

## 2. 동작

1. `QueryService.run()` 이 질문 문장에 제재 표현이 있는지 본다 (모델 호출 없음). 설정이 꺼져 있거나 상한이 0 이면 판별하지 않는다.
2. `Retriever.search()` 는 벡터 검색과 임계치 필터를 그대로 수행한 뒤, 남은 결과가 있고 `cross_article` 이 요청됐을 때만 `_sanction_chunks()` 를 부른다.
3. `_sanction_chunks()`: 검색된 결과의 법령 버전들에서 제목이 있는 조문을 읽어, 제목에 벌칙·과태료·양벌이 들어간 것의 본문에서 조문 번호를 뽑는다. 검색된 조문 번호를 참조하는 제재 조문을 "출발 조문의 검색 순위 → 제재 조문 번호" 순으로 모으고, 이미 검색 결과에 있는 조문은 뺀 뒤 상한까지 자른다. 조문마다 조각 1개를 붙인다.
4. 붙은 조각은 검색 결과 목록의 맨 뒤에 온다. `ContextPacker` 는 벡터 검색 결과로만 seed 를 채우고, 남은 자리와 토큰 예산 안에서 보강 조각을 넣고, 그 다음 기존 sibling 규칙을 적용한다.

참조 표기: `제N조`, `제N조의M`, 항이 붙은 표기 (항은 무시), `제N조부터 제M조까지` (정수 조 번호만 전개). `「민법」 제N조`, `법 제N조`·`영 제N조`·`규칙 제N조` 는 다른 법령의 번호로 보고 건너뛴다.

## 3. 실행한 검사

- `make check`: ruff·mypy 통과, **310 passed, 3 skipped** (Phase 9 종료 시 242 passed).
- 실제 색인에서 모델 호출 없이 확인: Phase 9 run 의 q041 검색 결과를 입력으로 `_sanction_chunks()` 를 부르면 근로기준법 제110조 (출발 제64조) 와 제114조 (출발 제67조) 가 붙고 1건이 상한으로 탈락한다.
- 끔 3회·켬 3회 측정 (54문항): `docs/evaluation/phase10_cross_article_evidence_2026-12-14.md`. 요지 — q041 이 끔에서 3회 모두 정답 조문 미인용, 켬에서 3회 모두 제110조 인용. 새 문항 4개는 끔에서도 정답. 비제재 48문항은 보강 미실행·벡터 검색 결과 동일. 부작용으로 q051 에서 붙은 양벌규정을 1회 함께 인용.
- 빈 DB 검사는 하지 않았다 (migration 변경 없음).

## 4. exit criteria 대조 (Claude 판단)

| 기준 | 근거 |
|---|---|
| 제재 표현이 있을 때만 실행, 목록·위치 고정 | `test_intent.py`, `test_service.py` 4건, 측정 §4 |
| 법령명 명시·미명시 모두, 같은 버전 안에서 | `test_sanction_question_that_names_a_statute_passes_both_options`, `test_cross_article_stays_inside_the_statute_version_of_the_result` |
| 참조 표기·조 범위 | `test_referenced_articles` |
| 제목 판별·정렬·상한·중복·예산 | `test_is_sanction_title`, DB 테스트, packer 테스트 |
| q041 유형에서 두 조문이 근거에 포함 | DB fixture (제64조 → 제110조), 실제 색인 확인, 측정의 q041 |
| origin·null 유사도·audit | `test_service.py`, `test_generate.py` |
| 임계치는 dense 에만 | `test_cross_article_follows_only_results_that_passed_the_threshold` |
| `eval/run.py` 의 dense 전용 지표 | 구현함. **`eval/run.py` 의 이 분기를 직접 검증하는 테스트는 추가하지 않았다** (`tests/eval/` 은 touches 밖). 측정 결과에서 켬·끔의 hit@k 가 같음으로만 확인 |
| 기존 테스트 회귀 없음, q041 gold 유지 | `make check`, dataset 미변경 |
| 전후 3회 반복 | 끔 3·켬 3. 단 "전" 은 설정 끔 (§5) |

## 5. 계획과 다르게 한 것

1. **기준선은 코드 변경 전이 아니라 설정을 끈 상태다.** 변경 전 코드로 재려면 작업 트리를 되돌리거나 별도 사본이 필요했고, 끈 상태의 동작이 변경 전과 같음은 테스트로 고정했다. 엄밀히 같은 것은 아니다 — 응답에 `retrieval_origin` 필드가 추가되는 등 코드 자체는 다르다.
2. **붙이는 조각은 "조문의 첫 chunk" 가 아니라 "그 조문 번호를 참조하는 첫 항의 첫 chunk" 다.** 과태료 조문은 항마다 대상이 다르다 (예: 근로기준법 제116조 ①·②). 조문의 첫 항을 붙이면 참조와 무관한 항이 근거에 들어간다. 테스트: `test_cross_article_appends_...` 의 제116조② 사례.
3. **touches 밖 파일 3개.** `src/labor_ai/query/intent.py` (판별 함수의 위치 — 계획이 `tests/query/test_intent.py` 를 touches 에 넣었으므로 의도된 위치로 보았다), `tests/api/test_query_contract.py`·`tests/query/test_coverage.py` (응답 필드 추가와 질문셋 추가로 깨진 기대값). 계획서 touches 갱신은 Codex 에게 요청한다.
4. **상한 0 도 "끔" 으로 처리한다** (`CROSS_ARTICLE_MAX_ARTICLES=0`).
5. **조 범위 전개에 길이 상한 200 을 두었다** (잘못된 본문으로 인한 과대 전개 방지). 계획에 없던 값이다.
6. **`이 법 제N조` 형태의 자기 참조도 건너뛴다.** `법 제N조` 를 다른 법령 참조로 보는 규칙의 부수 효과다. 색인된 제재 조문에서 이 형태가 실제로 쓰이는지는 확인 못 함.

## 6. Codex 에게 — 결정 요청

1. **양벌규정을 후보에 둘지.** 측정에서 붙은 양벌규정 (q022 제115조, q051 제30조) 은 질문에 답하는 조문이 아니었고, q051 에서 1회 잘못 인용됐다. 제목 판별에서 "양벌" 을 빼면 사라진다. 계획 §3.2 가 포함으로 정했으므로 그대로 구현했다.
2. **출발 조문을 어디까지 볼지.** 지금은 벡터 검색 k 건 전체의 조문에서 출발한다. q041 에 제114조가 붙은 것은 7~9위 조문 (제67조) 을 따라간 결과다. 근거에 실제로 들어가는 상위 seed (5건) 의 조문만 출발점으로 삼으면 무관한 벌칙이 줄 수 있다 — 측정하지 않은 추정이다.
3. **기본값을 켜 둘지.** 효과가 확인된 문항은 1개, 부작용이 관찰된 것은 1회다.
4. §5 의 차이 6건 수용 여부, 특히 기준선 방식 (1) 과 `eval/run.py` 분기의 테스트 부재 (§4).
5. q041 의 gold 에 제64조를 넣을지 (켬 2회에서 인용 정밀도 0.5 의 원인).

## 7. Codex 리뷰 대응 (2026-12-14, `docs/review/2026-12-14_phase10_codex_review.md` — 변경 요청)

| 항목 | 대응 |
|---|---|
| Must 1 다른 법령 참조 경계 | `referenced_articles()` 를 다시 썼다. 참조를 순서대로 읽으며, 바로 앞이 `」`·`법`·`영`·`령`·`칙` 으로 끝나면 다른 법령의 번호로 보고, 그 뒤에 목록으로 이어지는 번호 (`법 제39조 및 제42조`, `법 제39조제1항ㆍ제2항, 제42조`) 와 범위 (`법 제78조부터 제80조까지`) 도 함께 건너뛴다. 목록이 끊기면 (`…를 위반한 자와 제64조를…`) 다시 같은 법령으로 본다. branch 번호가 낀 조 범위는 양 끝도 수집하지 않는다. `test_referenced_articles` 26개 사례 |
| Must 2 API·audit 필드 | API `retrieved` 에 `distance` 추가, audit `retrieved_refs` 에 `law_name`·`paragraph_no`·`similarity` 추가. 보강 조각은 `distance`·`similarity` 모두 null. `test_service.py`, `test_query_contract.py` |
| Must 3 기준선 | 커밋 `475f77f` 의 소스를 `git archive` 로 꺼낸 사본으로 3회, 리뷰 반영 후 코드로 3회 다시 쟀다. 평가 문서 §6. 1차 측정 (설정 끔/켬) 은 §1~§5 에 기록으로 남겼다 |
| Must 4 `eval/run.py` 테스트 | `tests/eval/test_run.py` 에 3건: 보강 조각이 순위·유사도·gold recall 에서 빠지고 `cross_article_count`·`cross_article_gold`·집계에만 반영, 보강 없는 응답, null 유사도만 있는 거절 응답 |
| Must 5 양벌규정 제외 | 제목 판별을 `벌칙\|과태료` 로. `test_is_sanction_title`, `test_cross_article_never_adds_a_joint_liability_article` |
| Should 1 출발 조문 제한 | 검색 결과 상위 `context_seed_chunks` 건의 조문만 따라간다. `test_cross_article_follows_only_the_results_that_can_seed_the_context` |
| Should 2 탈락 수 | 색인된 chunk 가 있고 아직 결과에 없는 후보만 세어, 그중 상한으로 잘린 수를 기록한다 |
| Should 5 run 환경 기록 | `eval/run.py` 환경에 두 설정값 기록. 최종 측정의 변경 후 run 3개에 들어 있다 |
| Should 3·4 계획 반영 | Codex 가 계획서 touches 를 갱신했다. 계획 §3 의 문구 반영은 Codex 몫으로 남긴다 |

`make check`: ruff·mypy 통과, **325 passed, 3 skipped**.

실제 색인에서 모델 호출 없이 확인 (1차 측정 run 의 벡터 검색 결과를 입력으로): q041 → 제110조 1건, q054 → 제44조·제46조, q022·q051·q052·q053 → 없음. 최종 측정의 결과와 같다.

최종 측정 요지 (평가 문서 §6): q041 이 변경 전 3회 모두 정답 조문 미인용 → 변경 후 3회 모두 제110조 인용. 보강이 실행된 문항은 q041·q054 둘뿐. 비제재 48문항은 보강 미실행, 벡터 검색 결과는 54문항 모두 변경 전·후 동일.

### 남은 이견·한계

- q054 에는 정답이 아닌 벌칙 조문 2개가 붙는다. 인용되지는 않았다. "검색 상위 조문을 참조하는 벌칙이면 붙인다" 는 규칙의 한계다.
- q041 은 세 번 모두 제64조를 함께 인용해 인용 정밀도 0.5 다. Codex 는 gold 를 제110조 하나로 유지하기로 했다.
- `이 법 제N조` 형태의 자기 참조도 다른 법령으로 처리된다 (§5-6). 색인 조문에서의 실제 사용 여부는 확인 못 함.
- touches 밖이던 `tests/eval/test_run.py` 를 Must 4 에 따라 수정했다.

## 8. Codex 재리뷰 대응 (2026-12-14, 같은 리뷰 문서의 "재리뷰" 절 — 변경 요청 유지)

1차 Must-fix 5건 중 4건 해소 판정. 남은 Must-fix 와 대응:

| 항목 | 대응 |
|---|---|
| 다른 법령의 조 범위 뒤 참조가 계속 다른 법령으로 처리됨 (`「민법」 제5조부터 제7조까지, 제64조`) | 다른 법령의 **범위** 뒤에서는 상태를 해제해 다음 참조를 같은 법령으로 읽는다. 단일 참조 뒤의 목록 (`법 제39조 및 제42조`) 은 계속 다른 법령이다. 사례 2개 추가 |
| 조 범위가 201개까지 전개됨 | 전개 결과가 200개를 넘으면 수집하지 않는다. `제1조부터 제201조까지` → 없음, `제1조부터 제200조까지` → 200개 |
| `CROSS_ARTICLE_MAX_ARTICLES=0` 인데 `Retriever.search(cross_article=True)` 를 직접 부르면 후보를 읽고 탈락으로 셈 | `Retriever.search()` 에서 상한이 0 이면 `_sanction_chunks()` 를 부르지 않는다. `test_cross_article_is_off_unless_requested_and_enabled` 에 사례 추가 (추가 0, 탈락 0) |

`make check`: ruff·mypy 통과, **330 passed, 3 skipped**.

**재측정은 하지 않았다.** 근거:

- 수정한 `referenced_articles()` 와 최종 측정에 쓴 버전을 색인 조문 608개 전체에 적용한 결과가 **글자까지 같다** (두 버전의 출력을 파일로 떠서 `cmp` 로 비교). 즉 이번 수정이 바꾸는 입력 형태는 현재 색인에 없다.
- 상한 0 경로는 기본값 (2) 에서 실행되지 않는다.
- 따라서 평가 문서 §6 의 측정은 현재 코드의 동작과 같다. 다만 측정에 쓴 소스 사본과 현재 `src/` 는 이 세 수정만큼 다르다 (평가 문서 §6 의 "내용이 같다" 는 이 수정 전 시점의 확인이다).

Codex 가 수용한 것: q041 인용 정밀도 0.5 (gold 는 제110조 하나), `이 법 제N조` 처리, 기본값 켬. q054 에 정답 아닌 벌칙 2개가 붙는 것은 Should-fix 로 남았다 — 이번 Phase 에서는 고치지 않았다.

## 9. Codex 최종 판정 (2026-12-14) — Phase 10 합격

- 남은 Must-fix 3건 해소 판정. Codex 가 수정 전·후 파서 출력이 색인 조문 608개에서 같음을 직접 확인하고 재측정 면제를 수용했다.
- q054 유형 (검색 상위 조문을 참조하지만 질문과 무관한 벌칙 조문이 붙는 것) 은 Should-fix 로 다음 Phase 후보로 넘겼다.

## 10. 남은 한계

- 효과가 확인된 문항은 q041 하나다. 조건당 3회 측정이다.
- 질문과 무관한 벌칙 조문이 근거에 붙을 수 있다 (q054).
- 제재 질문 판별은 고정 표현 목록이다. 목록에 없는 표현의 처벌 질문은 보강되지 않는다.
- 항 단위는 구분하지 않는다. 다른 법령 (본법 ↔ 시행령) 사이의 참조는 따라가지 않는다.
- 실제 Claude API provider 로는 측정하지 않았다.
