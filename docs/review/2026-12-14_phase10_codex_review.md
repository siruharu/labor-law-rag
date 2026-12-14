---
phase: 10
reviewer: codex
date: 2026-12-14
status: completed
plan: docs/plan/11_phase10_cross_article_evidence.md
---

# Phase 10 구현 리뷰 — 조문 간 참조를 이용한 제재 근거 확장

## 판정 요약

**변경 요청 유지. Phase 10은 미합격**이다. 구현의 dense 결과 보존, 같은 `version_id` 안의 후보 제한, 보강 결과의 `origin`·`None` 유사도, context seed 우선이라는 큰 방향은 코드와 테스트가 대체로 맞다. 그러나 다른 법령 참조 제외 계약을 우회하는 정규식 경로, audit 필드 누락, 계획과 다른 기준선, 평가 분기 직접 테스트 부재가 남아 있다.

이 리뷰에서는 DB·Ollama·pytest를 실행하지 않았다. 구현 노트의 `make check` 결과는 기록으로 검토했으며, 평가 주장은 6개 run JSON을 `python3`로 직접 읽어 문서 §2~§4와 대조했다.

## 1. 직접 확인한 코드 경로

### 1.1 참조 정규식 경계

`src/labor_ai/retrieve/pgvector.py:34-56`의 `_ARTICLE_RANGE`는 lookbehind를 전혀 적용하지 않는다. 따라서 `「민법」 제1조부터 제3조까지` 같은 다른 법령의 조 범위가 `1, 2, 3`으로 전개된다. 단일 조문용 `_ARTICLE_REF`가 `「민법」 제767조`, `법 제116조`, `영 제7조`, `규칙 제7조`를 일부 제외하더라도 범위 경로에서 계약이 깨진다.

또한 `_ARTICLE_REF`의 한 글자 제외 목록은 `시행령 제7조`·`시행규칙 제7조`의 `령 `·`칙 ` 경계를 제외하지 못한다. `다른법령 시행령 제7조`도 같은 문제다. `법 제N조`처럼 바로 앞의 단어가 `법`인 경우만 잡는 현재 lookbehind는 “다른 법령 참조 제외”의 충분한 구현이 아니다.

조 범위 자체는 계획에 명시된 `제N조부터 제M조까지`를 inclusive로 전개한다. 다만 `제78조의2부터 제80조의3까지`는 범위 정규식이 실패한 뒤 단일 정규식이 양 끝의 branch 조문을 수집하므로, 주석의 “하이픈 조 번호 범위 미지원”이라는 의도와도 일관되지 않는다. 지원하지 않는 표기를 명시적으로 무시할지, 지원 범위를 확장할지 결정하고 fixture를 추가해야 한다.

### 1.2 `_sanction_chunks()`

`src/labor_ai/retrieve/pgvector.py:289-396`은 dense 결과에서 `(version_id, article_no)` 출발점을 한 번만 만들고, 후보 provision을 `version_id`로 제한하며, dense 결과 뒤에 article 숫자 순으로 붙인다. 따라서 dense 결과가 여러 법령 버전을 섞어도 후보는 각 결과의 `version_id`별로 분리된다. 현재 코드에서 다른 버전의 제재 조문이 섞이는 경로는 확인하지 못했다.

상한과 중복은 `picked`를 `(version_id, article_no)`로 dedupe한 뒤 `len(picked)-limit`을 탈락 수로 계산하므로 cap 초과 후보 수는 맞다. 다만 cap 안에 든 provision에 활성 chunk가 없거나 row 조회 뒤 dense chunk와 충돌해 추가되지 않는 경우는 `cross_article_dropped`에 반영되지 않는다. audit의 이름이 “cap 밖 후보 수”인지 “선택되지 않은 모든 후보 수”인지 계약을 명확히 하고, 후자라면 실제 추가 수와 탈락 수를 끝까지 계산하는 테스트가 필요하다.

조각 선택은 provision별 `Chunk.id` 최소 row를 사용한다. 계획의 “조문의 첫 chunk”와는 다르고 구현 노트 §5의 “참조하는 첫 항의 첫 chunk” 결정과는 맞는다. 이 변경은 의미상 수용하되, 계획 §3.3을 갱신하고 항·chunk 순서 fixture를 유지해야 한다.

### 1.3 ContextPacker와 기존 경로

`ContextPacker.pack()`의 dense-only 입력에서는 첫 번째 seed loop가 기존 동작과 같고, 두 번째 loop는 모두 건너뛰며, sibling loop가 기존 순서로 실행된다(`src/labor_ai/retrieve/pgvector.py:143-190`). 따라서 기본 `origin="dense"`의 기존 packing 결과를 바꾸는 직접 경로는 발견하지 못했다. 보강 결과는 seed로 사용하지 않고 남은 슬롯·token budget에만 들어가므로 계획의 dense seed 보존 계약과 맞는다.

다만 `ContextPacker`는 `result.origin`을 직접 읽는다. 현재 `RetrievedChunk`에는 기본값이 있어 내부 경로는 안전하지만, 별도 fake/호환 객체를 packer에 전달하는 기존 호출 계약이 있다면 깨질 수 있다. 저장소 전체 호출은 `RetrievedChunk` 기준으로 확인되며, 추가 회귀 fixture를 두는 것이 바람직하다.

### 1.4 `None` similarity/distance 전파

`rg`로 `src/`와 `eval/run.py` 전체의 float·비교 사용을 확인했다. `pgvector.py:264-265`의 float 변환은 DB dense distance이고, `eval/run.py:248`, `261`은 `cross_article` 항목을 먼저 제거한 dense-only 목록에만 적용된다. `similarity=None`을 float로 변환하는 남은 호출은 확인하지 못했다.

API 응답(`service.py:413-425`)은 보강 결과의 `similarity: null`을 노출하지만 `distance` 키 자체는 노출하지 않는다. audit `retrieved_refs`(`service.py:362-371`)에는 `distance`만 있고 `similarity`가 없다. 계획 §3.4가 API와 audit JSON 모두에 distance/similarity null을 요구하므로, 현재 두 직렬화 경로 모두 계약을 충족하지 않는다. `law_name`·`paragraph_no`도 audit 참조에서 빠져 있어 조문 식별 관측성이 API보다 약하다.

### 1.5 audit·API·eval 필드

API의 보강 항목에는 `retrieval_origin`, `cross_article_from`, `cross_article_reason`, `similarity: null`이 들어가지만 `distance`는 빠져 있다. audit에는 origin/from/reason과 `distance: null`, added/dropped 파라미터가 들어가지만 `similarity`가 빠져 있다. 두 경로의 누락을 함께 고쳐야 한다. `eval/run.py`는 origin을 기준으로 dense-only rank/similarity를 계산하고 보강 count/gold를 별도 기록한다. 이 분기의 구현은 읽어서 확인했지만, 구현 노트 §4가 인정하듯 이 분기를 직접 호출하는 단위 테스트는 없다.

## 2. 평가 문서 주장 직접 검증

다음 명령으로 지정된 6개 JSON을 직접 읽었다. 파일 목록은 평가 문서 §1의 6개와 일치했다.

```text
python3 -c 'import json,glob,os; ...'
```

직접 확인한 사실은 다음과 같다.

- 끔 3개 run의 `metrics.cross_article.added_ids`는 빈 목록이고, 켬 3개는 `q022,q041,q051,q052,q053,q054`이다. 비제재 문항에는 6개 run 모두 보강 count가 없다. 이는 평가 문서 §3~§4의 해당 주장과 일치한다.
- q041은 끔 2회에서 제64조를 인용했고 1회는 거절했다. 켬 3회는 모두 제110조를 인용했고 `cross_article_gold=true`였다. 이는 평가 문서 §3의 핵심 주장과 일치한다.
- q051의 양벌규정 제30조 동반 인용은 켬 세 번째 run의 `items[q051].cited`에만 나타난다. 문서의 부작용 기록과 일치한다.
- 6개 run의 dense `hit@1`, `hit@5`, `hit@10` 값은 동일하다. `eval/run.py`의 cross_article 제거 분기와도 일치한다.
- 평가지표 표의 일부 항목은 문서 표에 “같음”으로 축약되어 있으므로, 모든 숫자를 표만으로 재계산한 것은 아니다. 재현 가능한 원자료는 각 run JSON이다.

중요한 한계도 직접 확인했다. 여섯 run의 `environment.settings`에는 구현 노트와 평가 문서가 말하는 끔/켬 설정값이 기록돼 있지 않다. 평가 문서 §1의 주석과 `metrics.cross_article.added_ids`로 상태를 구분할 수는 있지만, run 자체의 환경 필드만으로 설정 재현성을 확인할 수는 없다. 또한 각 run의 `environment.run.repeats`는 1이며, 이는 “조건별 세 파일”이라는 반복 측정 구조를 나타낼 뿐 한 run 안의 반복 실행은 아니다.

## 3. 테스트와 exit criteria 판정

| exit criterion | 판정 | 근거 |
|---|---|---|
| 제재 표현·판별 위치·비제재 fallback 고정 | 부분 충족 | intent/service 테스트와 run은 확인되나 literal 목록의 경계 한계가 남음 |
| 명시·미명시 질의, 동일 version 제한 | 충족 | `Retriever._sanction_chunks()`의 version별 조회와 DB fixture |
| 조·항·조 범위 fixture 및 다른 법령/버전 배제 | **미충족** | 범위 정규식이 다른 법령 표기를 우회하고 시행령/시행규칙 표기를 놓침 |
| 제목·유일성·정렬·상한·중복·예산 | 부분 충족 | 관련 DB/packer 테스트 존재. cap 밖 이외 탈락 수 의미와 missing chunk 경계가 미고정 |
| q041 dense와 동일 버전 제재 조문이 packed/citation 가능 | 충족 | packer/generate 테스트와 q041 run 원자료 |
| origin·null similarity/distance·audit 관측성 | **미충족** | API는 similarity null이나 audit retrieved_refs에 similarity 키가 없음 |
| threshold는 dense에만 적용, eval metric 분리 | 부분 충족 | 구현 분기는 맞으나 eval/run.py 직접 테스트 없음 |
| 기존 경로·비제재 회귀 없음, q041 gold 유지 | 부분 충족 | 기록된 check와 6개 run은 지지하나 본 리뷰에서는 pytest를 실행하지 않음 |
| 실제 코드 전/후 동일 입력·DB·k 반복 | **미충족** | 평가 문서 §1과 구현 노트 §5가 변경 전 코드가 아닌 설정 off임을 인정 |
| make check 통과 | 기록상 충족, 독립 실행 안 함 | 구현 노트 §3의 `310 passed, 3 skipped` 기록. 사용자 지시에 따라 실행하지 않음 |
| 구현 노트·평가 기록 | 충족 | 지정 문서 존재. touches 밖 변경은 계획 갱신 필요 |

## 4. Must-fix

1. **참조 정규식의 다른 법령 경계 수정.** 조 범위에도 동일한 제외 규칙을 적용하고, `시행령 제N조`·`시행규칙 제N조`와 인용부호/공백 변형을 fixture로 고정하라. 지원하지 않는 branch 조 범위는 양 끝만 잘못 수집하지 않도록 명시적으로 처리하라. 범위 후보에서 다른 법령 제재 조문이 연결되면 법령·버전 경계 계약이 깨진다.
2. **API/audit retrieved 필드 완성.** dense와 cross_article 모두에 `distance`와 `similarity`를 기록하고, 보강 항목은 두 값 모두 `null`이 되게 하라. 조문 식별을 위해 API와 동일하게 `law_name` 또는 동등한 식별 필드와 `paragraph_no`를 audit에 남길지 계약을 확정하고 테스트하라.
3. **기준선 재현성 보완.** 현재 3개 “끔” run은 코드 변경 전 기준선이 아니라 변경된 코드의 설정 off다. 계획 exit criterion을 충족하려면 변경 전 소스 기준선 3회와 현재 코드 켬 3회를 동일 입력·DB·k로 다시 기록해야 한다. 불가능하면 해당 exit criterion을 “코드 변경 후 off/on 비교”로 계획에서 명시적으로 낮추고 사용자 승인을 받아야 하며, 두 상태를 기존 dense 결과 동일성으로 대체 주장하지 말라.
4. **`eval/run.py` 분기 직접 테스트 추가.** cross_article 항목이 rank/similarity/gold recall에서 제외되고, `cross_article_count`·`cross_article_gold`에만 반영되는 synthetic payload 테스트를 추가하라. `None` similarity를 포함한 보강 payload도 테스트에 포함하라.
5. **양벌규정 자동 후보를 제거하거나 별도 명시적 계약으로 제한.** 현재 계획은 양벌을 후보에 포함하지만 평가 문서 §3에서 q051 제30조가 무관한 인용을 유발했다. 리뷰 결정은 자동 제재 근거에서 `양벌`을 제외하는 것이다. 이 변경은 dataset gold를 바꾸지 않으며, 보강 후보·dropped count·회귀 평가를 재측정해야 한다.

## 5. Should-fix

1. 출발 조문은 dense k 전체가 아니라 실제 seed 범위(`context_seed_chunks`)로 제한하는 안을 채택 검토하라. q041의 제114조처럼 낮은 순위 출발점에서 무관한 제재 후보가 생기는 관측과 맞는다. 다만 이는 계획 변경이므로 구현·재측정 없이 효과를 주장하지 말라.
2. 후보 provision은 cap·활성 chunk 조회 이후 실제 추가 여부까지 dropped 관측을 일관되게 계산하라. 현재 값은 cap으로 잘린 `picked`만 센다.
3. 구현 노트 §5의 “첫 항의 첫 chunk”, 조 범위 길이 200, `max_articles=0` 의미를 계획 §3의 계약과 테스트 설명에 반영하라.
4. 실제로 변경된 `intent.py`, API/coverage 테스트, run 파일 glob, 학습 노트를 plan touches에 반영했다. `eval/dataset.jsonl`은 Codex가 추가한 문항 설계 파일이므로 Claude 구현 touches와 분리해 소유자를 문서에 표시하라.
5. run 환경에 실제 `cross_article_evidence_enabled`와 `cross_article_max_articles`를 반드시 기록하라. 현재는 metrics로 간접 구분한다.

## 6. 구현 노트 §6 결정 요청

| 요청 | 결정 | 조치 |
|---|---|---|
| 1. 양벌규정 후보 | **제외** | Must-fix 5. 제목 정규식·fixture·평가 재측정 수정 |
| 2. 출발 조문 범위 | **context seed 범위로 제한 검토를 채택** | Should-fix 1. 구현 후 q041·무관 후보 회귀 측정 필요 |
| 3. 기본값 | **조건부 기본 활성화 유지** | 제재 표현·양벌 제외·동일 version 조건을 전제로 유지. 전체 품질 개선 주장은 하지 않음 |
| 4. §5 차이 6건 및 eval 테스트 | **기준선은 Must-fix, eval 테스트는 Must-fix, 나머지는 조건부 수용** | §4 Must-fix 3~4 및 Should-fix 3~5 반영 |
| 5. q041 gold에 제64조 추가 | **추가하지 않음** | 질문의 정답은 제재 조문 제110조로 유지. 제64조는 dense/context 출발 근거이지 gold citation이 아님 |

### 구현 노트 §5의 차이 6건

| 차이 | 결정 |
|---|---|
| 1. 변경 전 코드 대신 설정 off를 기준선으로 사용 | **수용하지 않음.** Must-fix 3을 해결하거나, off/on 비교만 허용하도록 사용자 승인을 받아 exit criterion을 낮춘다. |
| 2. 조문 첫 chunk 대신 참조 항의 첫 chunk를 사용 | **조건부 수용.** 의미상 더 직접적인 근거이므로 유지하되 plan §3.3과 항·chunk fixture를 정합화한다. |
| 3. `intent.py`와 API/coverage 테스트가 기존 touches 밖 | **수용.** plan frontmatter에 실제 변경 경로를 추가했다. |
| 4. `max_articles=0`을 끔으로 처리 | **수용.** 설정 의미를 plan과 테스트에 명시한다. |
| 5. 조 범위 전개 길이 200 상한 | **조건부 수용.** malformed 입력 보호로 유지하되 상한·초과 fallback fixture를 추가한다. |
| 6. `이 법 제N조` 자기 참조를 다른 법령 표기로 건너뜀 | **조건부 수용.** 실제 색인 원문에서의 사용 여부는 확인 못 함. 법령 경계 정규식 수정 시 자기 참조와 다른 법령 참조를 분리해 fixture로 확정한다. |

따라서 §5의 여섯 차이를 모두 무조건 승인한 것은 아니다. 1번은 Must-fix, 2·5·6번은 조건부 수용, 3·4번은 수용이다.

## 7. 학습 노트 판정

`docs/learning/cross_article_evidence.md` 초안은 이 리뷰와 함께 작성했다. CLAUDE.md §4의 여섯 항목을 포함하고, 코드 흐름은 `intent.py → QueryService.run() → Retriever.search() → _sanction_chunks() → ContextPacker → API/audit/eval` 순서로 설명한다. 성능 수치는 새로 적지 않고 평가 문서 §2~§5를 가리킨다.

## 최종 판정

**Phase 10 변경 요청 유지.** 위 Must-fix 1~5 해결, 관련 단위 테스트와 구현 후 재측정, 계획·구현 노트 정합성 갱신 후 재리뷰한다. 사용자에게 필요한 결정은 기준선 exit criterion을 실제 코드 전/후로 계속 요구할지, 아니면 off/on 비교로 낮출지 하나다.

## 재리뷰 — 2026-12-14

### 재리뷰 범위와 방법

현재 `git diff HEAD`에서 지정된 `pgvector.py`, `query/service.py`, `eval/run.py`, 테스트 변경을 직접 읽었다. DB·Ollama 호출과 pytest는 하지 않았다. `referenced_articles`는 `UV_CACHE_DIR= uv run python`으로 `PYTHONPATH=src` 환경에서 DB 없이 import해 경계 입력을 실행했다. 원문 전체 검사는 저장소 밖 임시 파일 (기준일 2026-12-12 색인 조문을 DB 에서 내보낸 목록)의 608개 조문에 대해 제목에 `벌칙` 또는 `과태료`가 포함된 21개 조문(양벌 제외)을 대상으로 수행했다.

### 1차 Must-fix 재판정

| 항목 | 판정 | 근거 |
|---|---|---|
| 다른 법령 참조 경계 | **부분 해결, Must-fix 잔여** | 단일 참조·외국 목록·외국 범위·시행령/시행규칙 표기는 대부분 제외한다. 그러나 `「민법」 제5조부터 제7조까지, 제64조`는 `제64조`까지 외국 목록의 연속으로 잘못 제외한다. 또한 `제1조부터 제201조까지`가 201개를 반환해 상한 200 계약을 넘긴다. |
| API/audit null·식별 필드 | 해결 | `QueryService._finish()`의 API와 `retrieved_refs` 모두 `distance`, `similarity`, `law_name`, `paragraph_no`, origin 및 보강 출처를 기록한다. 서비스 테스트도 dense/cross_article의 null·비null을 확인한다. |
| 코드 전/후 기준선 | 해결(측정 절차 기준) | §6의 `085707`~`090901`은 커밋 `475f77f` 사본, `091443`~`092655`는 리뷰 반영 사본으로 명시돼 있다. 여섯 run의 입력·DB·k·모델 설정은 문서와 JSON에서 대조됐다. run의 git_commit은 모두 같고 dirty이므로 소스 차이는 run 메타데이터만으로 증명되지 않지만, 평가 문서가 사본 실행 절차를 명시하고 변경 전 `metrics.cross_article` 부재·후 존재가 이를 보조한다. |
| eval/run.py 분기 테스트 | 해결 | `tests/eval/test_run.py`에 cross_article의 rank/similarity/gold 분리, 무보강, similarity null 거절 케이스가 추가돼 있다. |
| 양벌규정 자동 후보 | 해결 | `_SANCTION_TITLE`은 `벌칙|과태료`만 매칭하고 양벌 fixture가 제외됨을 확인했다. |

### 2차 구현 직접 판정

`_sanction_chunks()`는 dense 결과를 보존하고, `context_seed_chunks` 범위만 출발점으로 삼으며, 동일 `version_id` 안에서 제재 제목 조문을 찾고, 출발 조문을 참조하는 첫 provision의 첫 chunk를 붙인다. `cross_article_added/dropped`는 실제 인덱스 chunk가 있고 dense 결과와 중복되지 않는 후보를 기준으로 계산한다. API/audit의 보강 similarity와 distance는 모두 `null`이다. 이 부분은 1차 리뷰의 Must-fix와 Should-fix를 해결했다.

다만 `max_articles=0`의 계약은 QueryService 경로에서는 `cross_article` 호출 자체를 막지만, `Retriever.search(..., cross_article=True)`를 직접 호출하면 `_sanction_chunks()`가 후보를 읽고 전부 dropped로 세는 경로가 남아 있다. “0 = 끔”을 Retriever 공개 계약으로 해석하면 **Must-fix**다. 구현 노트의 직접 fixture는 `cross_article=False` 또는 enabled false만 확인하고 max=0 + requested true를 확인하지 않는다.

### `referenced_articles`와 색인 원문 검증

직접 실행한 대표 입력은 단일 조문, `제N조의M`, 항/항 범위, 정수 조 범위, `법·영·령·칙`, 인용부호, branch 조 범위였다. 정상적으로 제외된 사례가 늘었지만 다음은 실제 결함이다.

- `「민법」 제5조부터 제7조까지, 제64조` → 현재 결과 `set()`; 계약상 결과는 `{"64"}`여야 한다. 외국 범위를 건너뛴 뒤 쉼표로 시작하는 본법 참조의 foreign 상태를 해제해야 한다.
- `제1조부터 제201조까지` → 현재 201개 반환. `_MAX_RANGE=200`을 “전개 결과 최대 200개”로 해석하려면 200개를 넘는 범위는 거부해야 한다.
- `제78조의2부터 제80조까지, 제82조` → `{"82"}`, `제78조부터 제80조의2까지` → `set()`으로 branch 범위는 의도대로 무시된다.

색인 608개 전체에서 제재 제목 조문은 양벌 제외 21개였다. 모든 결과 번호를 같은 법령의 조문 번호 집합과 대조했을 때 유일한 미존재 번호는 근로기준법 제116조 본문의 `제44조의4`였다. 해당 본문에는 실제로 그 표기가 있으나 제공된 색인 파일에는 근로기준법 제44조의4가 없으므로, 이는 parser가 만든 허위 번호가 아니라 색인 원문/조문 집합의 불일치로 기록한다. 누락된 범위 전개는 별도로 발견하지 못했다.

### 3차 최종 run 주장 검증

지정된 여섯 JSON을 직접 읽었다. 전 3개에는 `metrics.cross_article`가 없고 후 3개에는 `{"added_ids": ["q041", "q054"], "gold_added_ids": ["q041"]}`가 있다. 후 run의 `environment.settings`에는 `cross_article_evidence_enabled=true`, `cross_article_max_articles=2`가 기록되어 있다. q041은 전 3회에서 제64조만 인용하고 후 3회에서 모두 제110조를 인용하며 제64조도 함께 인용한다. q054는 후 3회 모두 제44조·제46조가 추가되지만 인용되지는 않는다. q022/q051/q052/q053에는 후 보강 chunk가 없다. dense-only rank/similarity 분리는 코드와 후 run의 origin 필드로 일치한다.

따라서 평가 문서 §6의 핵심 주장(변경 전/후 구분, q041 보강, q054의 비정답 후보, 양벌규정 재발 없음)은 run 원자료와 일치한다. 다만 전 run에는 새 환경 설정 필드가 없고, 여섯 파일의 `git_commit`이 모두 동일하며 `git_dirty=true`이므로 run JSON만으로 소스 사본 차이를 완전히 재현할 수 없다는 한계는 유지한다.

### 4차 이견 결정

- **q054의 비정답 벌칙 2개:** 추가 Must-fix로 올리지는 않는다. 현재 계약은 seed 조문이 참조하는 같은 버전의 제재 조문을 최대 2개 붙이는 좁은 보강이며, 제44조·제46조는 그 계약에 부합하고 실제 답변에 인용되지 않았다. 다만 품질 위험이므로 Should-fix로 남긴다. Claude는 다음 변경에서 후보의 질문 관련성 또는 citation 오염을 줄일 방안을 제안·측정해야 한다.
- **q041 인용 정밀도 0.5:** 추가 조치 불필요. q041 gold는 정답 제110조 하나로 유지한다. 제64조는 dense 출발 근거라서 gold에 추가하지 않으며, 보강 성공의 핵심은 제110조 citation 가능성이다. 전체 인용 정밀도 개선 수치로 포장하지 않는다.
- **`이 법 제N조` 처리:** 현재처럼 다른 법령 prefix와 동일하게 건너뛰는 것은 수용한다. 색인 전체 검사에서 `이 법 제...`는 시행령/시행규칙 문맥에만 나타났고, 본법 제재 후보의 자기참조로 확인되지 않았다. 다만 “이 법”의 법령 동일성 해석은 확정하지 않았으므로 후속 범위로 남긴다.
- **기본값:** `cross_article_evidence_enabled=true`를 유지한다. 제재 표현 trigger, 양벌 제외, 동일 version, seed 제한, null 점수 분리가 전제이며, 전체 품질 향상 주장은 하지 않는다.

### Exit criteria 재판정

| 기준 | 최종 판정 | 근거 |
|---|---|---|
| 제재 trigger와 비제재 fallback | 충족 | intent/service 테스트와 후 run에서 비제재 48문항 보강 0 |
| 명시·미명시 질의 및 version 제한 | 충족 | QueryService scope 전달과 version fixture |
| 조·항·범위·외국 법령 배제 | **미충족** | 외국 범위 뒤 본법 참조 오제외, 200 상한 off-by-one |
| 제재 제목·정렬·seed·중복·예산 | 충족 | 직접 코드 및 DB/packer fixture 기록. max=0 공개 경로는 Must-fix |
| q041 packed/citation | 충족 | fixture와 §6 q041 3회 |
| origin/null/audit | 충족 | API/audit 코드와 서비스 테스트 |
| threshold/eval 분리 | 충족 | Retriever threshold 순서와 eval 테스트 |
| 기존 회귀 및 q041 gold | 충족(독립 pytest 미실행) | 기록된 make check와 §6 run |
| 코드 전/후 3회 측정 | 충족(재현성 한계 기록) | §6 지정 6개 JSON |
| 구현 노트·평가 기록 | 충족 | 지정 문서와 본 재리뷰 |

### 최종 판정

**Phase 10은 재리뷰에서도 변경 요청 유지(미합격)다.** 1차 리뷰의 5 Must-fix 중 4건은 해결됐다. 남은 Must-fix는 (1) foreign range 뒤 본법 참조 상태 해제 및 조 범위 최대 200개 보장, (2) `max_articles=0`을 Retriever 직접 호출에서도 완전한 끔으로 처리하는 것이다. q054는 Should-fix, q041 precision 0.5와 `이 법` 처리는 수용한다. 계획·학습 노트·상태 문서는 아래 결정과 실제 구현을 반영해 갱신했다.

## 최종 판정 — 2026-12-14

지정 diff를 재확인하고, DB·Ollama·pytest 없이 현재 `src`와 측정에 사용한 소스 사본 (저장소 밖 임시 디렉터리)를 각각 별도 프로세스에서 import했다. `p9_articles.jsonl` 608개 조문에 대한 `referenced_articles` 출력의 SHA-256은 두 버전 모두 `092b3e2370dae90b967d3f4be2bf9c5d6a480d9c7ce764a9deee830582f52782`였고, 비어 있지 않은 출력은 모두 189건이었다. 따라서 수정 전·후 출력이 동일하다는 Claude의 근거를 직접 확인했으며, 이 변경에 대한 별도 전체 재측정 면제를 수용한다.

현재 버전 경계 입력도 확인했다. `「민법」 제5조부터 제7조까지, 제64조`는 `{"64"}`, `제1조부터 제200조까지`는 200개, `제1조부터 제201조까지`는 빈 집합, branch 범위 사례는 의도대로 처리됐다. `Retriever.search()`의 `cross_article_max_articles > 0` guard도 확인했으므로 `max_articles=0` 직접 호출은 보강하지 않는다.

### Exit criteria 최종 판정

| 기준 | 판정 | 근거 |
|---|---|---|
| 제재 trigger/fallback | 충족 | trigger, 양벌 제외, 평가 기록 |
| 질의 유형·동일 version 제한 | 충족 | QueryService와 Retriever 코드·fixture |
| 조·항·범위·외국 법령 배제 | 충족 | 경계 입력 및 608개 전체 전후 동일성 |
| 제목·정렬·seed·중복·예산 | 충족 | 구현·fixture·직접 off 경로 |
| q041 packed/citation | 충족 | 평가 원자료 |
| origin/null/audit | 충족 | API·audit 구현과 기록된 테스트 |
| threshold/eval 분리 | 충족 | 구현과 eval 테스트 기록 |
| 회귀 및 q041 gold | 충족(본 재리뷰 pytest 미실행) | 구현 노트와 평가 원자료 |
| 코드 전·후 재측정 | 면제 수용 | 608개 전체 파서 출력 SHA-256 완전 일치 |
| 문서 정합성 | 충족 | 계획·평가·학습 내용 확인 |

**Phase 10 최종 판정: 합격.** 남은 Must-fix 3건은 모두 해결 확인했다. 실제 pytest는 사용자 지시대로 실행하지 않았으며 구현 노트의 실제 실행 결과를 증거로 사용했다.

q054의 비정답 제재 후보 두 조문은 현재 계약에는 맞지만 관련성을 보장하지 않는 Should-fix로 남긴다. 다음 Phase 후보로 이관하며, 후보 관련성 또는 citation 오염 감소 방안을 설계·측정한다. q041 precision 0.5, `이 법 제N조` 처리, q041 gold는 변경하지 않는다.
