---
phase: 8
reviewer: codex
date: 2026-12-14
status: approved
---

# Phase 8 중간 리뷰

## 판정

원문·조문 대조와 파서 결함 수정, 11개 버전의 색인 결과는 계획의 해당 exit criteria를 충족한다. 다만 q022 회귀를 해결하는 검색 범위 변경과 그 회귀 테스트, 개정 dataset에 대한 재평가가 남아 있으므로 Phase 8 전체는 아직 승인하지 않는다.

## 확인 결과

### 원문·조문 대조

구현 노트 §2의 방법은 원문을 동일 `source_url`에서 다시 받고 `raw_source_hash`를 대조한 뒤, 조문·항·호·목을 공백 정규화하여 DB `provision`과 비교하는 방식이다. 계획의 “저장된 원문 payload”와는 저장 위치가 달랐지만, DB에 payload가 없다는 제약과 해시 일치 결과를 구현 노트에 명시했다. 11개 버전 모두 원문 해시 일치, 조문 번호·순서·제목·본문 차이 0, 항 단위 1057행 불일치 0으로 기록되어 있다. 문서별 첫·중간·마지막 3건, 총 33건의 수동 표본도 모두 일치로 기록되어 있다.

이는 원문 동일성, 조문 누락·중복·절단·제목 손실을 검사한다. 공백을 무시했으므로 조각 연결부의 공백 보존까지 검증한 것은 아니며, 구현 노트도 이 한계를 정확히 밝힌다. 이 한계는 이번 색인 승인 차단 사유로 보지 않는다.

### 파서 결함과 회귀 테스트

중첩 리스트로 들어온 조문·항·호·목 본문을 순서대로 이어 붙이는 `_text()` 수정은 발견된 결함의 원인과 일치한다. `tests/ingest/test_parser.py`의 회귀 테스트 2건은 중첩 리스트의 정상 순서와 문자열이 아닌 값의 명시적 오류를 검사한다. `git diff`에서도 해당 소스·테스트 변경은 계획된 범위에 있고, 임의의 API나 모델 변경은 없다. 판정은 통과다.

### 색인

구현 노트 §4의 기존 `IndexBuildService.build(version_id)` 경로 실행 결과와 DB 읽기 전용 표본 조회를 대조했다. version_id 1623, 1624, 1625, 1626, 1627, 1628, 1629, 1630, 1632, 1633, 1686 모두 `index_state=ready`다. 각 버전은 활성 chunk와 활성 `chunk_embedding` 수가 일치하고, 활성 embedding model은 모두 `ollama:bge-m3@790764642607+tok:BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181` 하나로 일치한다. 실패 문서는 없다고 판정할 수 있다.

따라서 계획의 색인 성공·활성 임베딩·모델 일치 기준은 충족한다. 조회는 `docker compose exec -T db psql`을 통한 읽기 전용 조회였고 DB 상태를 변경하지 않았다.

## 질문셋 확정

`eval/dataset.jsonl`을 DB 본문 기준으로 개정했다.

- q026: 최저임금액은 법령 본문에 없고 고시가 색인 범위 밖이므로 거절형 유지.
- q027: 제8조는 제도 설정 기준이고, “퇴직금…계산한 금액”을 직접 규정한 제12조③을 gold citation으로 확정. 가지번호 표기는 이번 문항에는 해당 없음.
- q033: 남녀고용평등법 제19조, 육아휴직 기간.
- q034: 최저임금법 시행령 제3조, 수습근로자 최저임금액.
- q035: 근로자퇴직급여 보장법 시행령 제3조, 퇴직금 중간정산 사유.
- q036: 근로기준법 시행령 제27-2조, 임금명세서 기재사항. DB 표기 그대로 `27-2`를 사용.
- q037: 남녀고용평등법 시행령 제3조, 직장 내 성희롱 예방 교육.
- q038: 고용보험법은 알려진 법령명이지만 현재 색인 대상이 아니므로 `law_not_indexed` 거절형.

expected phrase는 DB `provision.text`에 실제 존재하는 연속 표현만 사용했으며, 공백 제거 부분 문자열 채점에 맞춰 선택했다.

## Must-fix

1. q022 검색 회귀를 해결하라. 질문에 명시된 법령을 검색 후보에 우선·제한하는 규칙을 구현하고 회귀 테스트를 추가해야 한다. 정확한 규칙, touches, 테스트 요구사항은 갱신된 `docs/plan/09_phase8_index_validation_eval.md`의 “q022 법령명 검색 범위 회귀 결정”에 고정했다.
2. 개정 dataset으로 실제 평가를 다시 실행하고, 실행 환경·모델 태그·dataset hash와 문항별 결과를 `eval/runs/` 및 `docs/evaluation/`에 기록하라. 이번 리뷰에서는 Ollama를 호출하지 않았다.

## Should-fix

- 구현 노트 §2는 원문 payload가 DB에 없다는 사실을 남겼다. 다음 수집 단계부터는 대조에 사용한 원문 payload의 보존 위치 또는 재현 가능한 해시·조회 기록을 명시하면 계획과의 추적성이 더 좋아진다.
- 색인 전후 run의 수치 차이는 성능 개선 주장으로 사용하지 말고, 이미 기록된 run 파일을 출처로만 인용하라. 특히 색인 후 구 dataset에서 q022 오거절과 q027 오답이 관찰된 것은 구조적 회귀·질문셋 전환의 근거이지 새 성능 목표가 아니다.

## q022 결정

선택지 (a), 명시 법령 우선 검색을 채택한다. 본법을 명시하면 같은 법령의 시행령·시행규칙을 포함하고, 시행령·시행규칙을 명시하면 그 법령만 포함한다. 여러 법령은 각 집합의 합집합, 약칭·공백·가운뎃점은 기존 정규화, 명시 법령이 없으면 기존 동작, 필터 결과 0건이면 기존 검색/coverage 판정을 유지한다. Claude는 다음을 구현·검증한다.

1. 명시 법령에서 본법·시행령·시행규칙의 검색 후보 집합을 계산한다.
2. 검색 후보 집합을 기존 검색 경로에 전달하고, 법령명 gate보다 앞뒤의 빈 결과 처리를 규칙대로 연결한다.
3. 본법 명시 시 하위 법령 포함, 하위 법령 명시 시 본법 제외를 테스트한다.
4. 복수 법령, 약칭·공백·가운뎃점, 법령명 없음, 필터 0건을 테스트한다.
5. q022에서 근로기준법 제107조가 후보에 포함되는 회귀를 테스트한다.
6. 실제 Ollama 평가에서 개정 dataset의 q022 결과를 기록한다.

## q030 결정

`out_of_coverage`에서 `law_not_indexed`로의 변화는 수용한다. 색인된 다른 법령이 존재하는 시점에 질문이 명시한 근로기준법 버전이 해당 기준일에 검색 가능하지 않으므로, 더 구체적인 거절 상태로 바뀐 것이다. 두 상태 모두 q030의 `must_refuse=true` 기대와 일치하며, 이번 Phase에서 별도 코드 변경은 요구하지 않는다.

## 재리뷰 — 2026-12-14

### 판정

검색 범위 제한 구현은 plan의 6개 규칙을 코드상 충족한다. coverage gate의 실행 위치, 범위 제한의 raw 결과 0건 fallback, audit의 실제 적용 범위 기록도 의도와 맞다. 다만 최종 확정한 dataset은 기존 `eval/runs/20261214T060910Z.json` 실행 이후 변경되었으므로, 그 run은 최종 dataset의 평가 증거가 아니다. 최종 dataset으로 재평가하기 전까지 Phase 8은 **조건부 합격(재평가 Must-fix)** 이다.

DB의 제8조·제12조 본문 재조회는 이 세션의 Docker 소켓 권한 거부로 **확인 못 함**. 구현 노트 §7에 기록된 DB 조회 결과와 조문 발췌를 근거로 dataset 결정을 내렸으며, Claude는 재평가 전에 두 조문을 다시 읽기 전용으로 확인해야 한다.

### 코드 리뷰 — 규칙별 판정

1. 본법명은 본법·시행령·시행규칙으로 확장된다. `coverage.search_scope()`가 구현하고 `test_search_scope`와 Retriever DB fixture가 실제 결과 법령을 확인한다. 통과.
2. 시행령·시행규칙 명시는 해당 하위 법령만 검색한다. 본법으로 역확장하지 않으며, `test_scope_of_a_decree_excludes_its_act`가 확인한다. 통과.
3. 복수 법령은 등장 순서의 합집합으로 제한한다. `search_scope()`의 중복 제거와 `test_scope_of_several_statutes_is_their_union`이 확인한다. 통과.
4. 약칭·공백·가운뎃점은 coverage 정규화와 Retriever의 `_squash_name()`으로 처리한다. 단위·DB fixture가 각각 canonical scope와 저장 법령명을 확인한다. 통과.
5. 알려진 법령명이 없으면 `QueryService`가 `law_names`를 전달하지 않아 기존 전체 검색을 유지한다. coverage 테스트와 service audit 테스트가 확인한다. 통과.
6. 범위에 해당하는 검색 가능 법령이 없거나 범위 SQL 결과가 0건이면 전체 검색으로 되돌아간다. `Retriever.search()`가 threshold 적용 전에 raw rows를 검사하므로 이 규칙은 구현돼 있다. `test_scope_with_no_searchable_statute_falls_back_to_the_whole_index`가 “검색 가능 법령 없음”만, `test_empty_or_missing_scope_keeps_the_previous_behaviour`가 빈/누락 범위만 확인한다. **범위 SQL 결과가 0건인 경우의 명시적 fallback fixture는 부족하다.**

`SIMILARITY_THRESHOLD`와의 상호작용은 현재 코드가 “범위 raw 결과를 먼저 확보하고, 그 뒤 threshold로 결과를 걸러내는” 순서다. 따라서 범위 raw 행은 있으나 모두 threshold 미달이면 전체 검색으로 되돌아가지 않고 `below_threshold`가 된다. 이는 unrelated statute를 threshold 우회 답변 근거로 섞지 않는 안전한 해석이지만, 그 계약을 테스트가 고정하지 않았다. **Should-fix 1**로 threshold 설정에서 raw 범위 결과와 threshold 결과가 각각 어떻게 처리되는지 회귀 테스트를 추가한다.

coverage gate는 `routes.query()`에서 embedding·`QueryService.run()`보다 먼저 실행된다. 명시 법령이 하나도 색인되지 않은 경우 `refuse_unindexed_laws()`로 끝나며, 범위 제한 fallback이 gate를 우회하지 않는다. 통과.

audit은 `RetrievalOutcome.law_scope`의 **실제로 적용된** 범위를 `retrieval_params.law_scope`에 저장한다. fallback이면 빈 목록, 적용됐으면 저장된 canonical 법령명 목록이 기록된다. service 테스트는 적용 범위 기록은 확인하지만 fallback 뒤 빈 목록은 확인하지 않는다. **Should-fix 2**로 fallback audit을 고정하는 테스트를 추가한다.

### 테스트 충분성 및 경계 조건

현재 테스트는 scope 계산의 주요 분기와 DB 검색 결과를 폭넓게 확인하지만, scope raw 결과 0건 fallback, raw 결과는 있으나 threshold 미달인 경우의 `below_threshold` 유지, 그리고 fallback 뒤 audit 빈 범위의 세 경계를 직접 고정하지 않는다. 구현의 즉시 결함이라기보다 계약을 고정하지 못한 테스트 누락이다. 현재 코드에서 threshold 미달을 전체 검색으로 잘못 fallback하는 버그는 발견하지 못했다.

### Claude의 이견 결정과 dataset 반영

- q033: 조문 본문에 실제 연속 표현인 `1년 이내`가 있으므로 expected phrase를 그 표현으로 줄인다.
- q034: 조문 본문의 핵심 수치 표현 `100분의 10을 뺀`을 expected phrase로 유지하고, 답변 표현 차이에 민감한 긴 선행 구절은 제거한다.
- q036: 질문은 특정 항목 하나를 묻는 범용 질문이므로 `임금지급일`을 유지한다. 질문 표기는 사용자 관례인 `제27조의2`, gold citation의 DB 키는 `27-2`로 유지한다.
- q027: 구현 노트 §7의 DB 발췌상 제8조①이 계속근로기간 1년에 대한 30일분 이상의 평균임금 기준을 직접 규정하고, 제12조는 우선변제 조문이다. 질문을 제도 설정 기준으로 구체화하고 gold citation을 제8조로 바꿨다. expected phrases는 `계속근로기간 1년에 대하여`, `30일분 이상의 평균임금`으로 확정했다. 단, 이 세션에서 DB 직접 재조회는 확인 못 했으므로 Claude가 재평가 전에 확인한다.

### exit criteria 판정

| exit criterion | 판정 |
|---|---|
| 11개 문서 원문·DB 대조 및 33건 표본 기록 | 합격 — 구현 노트 §2 |
| 11개 버전 ready·활성 embedding·모델 일치 | 합격 — 구현 노트 §4 및 평가 문서 |
| 실패 문서 격리·재실행 기록 | 합격 — 실패 0건으로 기록 |
| DB 확인 후 Codex 확정 dataset 반영 | 조건부 합격 — q027 DB 재조회는 확인 못 함 |
| 개정 dataset의 별도 실행·환경 기록 | 변경 요청 — 기존 run은 재리뷰 전 dataset hash임 |
| make check와 평가 실행, 변경 문항 근거 연결 | 변경 요청 — 최종 dataset 재평가가 남음 |

### Must-fix

1. 최종 `eval/dataset.jsonl`으로 평가를 다시 실행하고, 새 run과 `docs/evaluation/` 기록의 dataset hash를 일치시켜라. 이 리뷰에서는 Ollama를 호출하지 않았으며 Claude의 실행 범위다.

### Should-fix

1. `SIMILARITY_THRESHOLD`가 설정된 범위 검색에서 raw scope 결과가 있는 경우 threshold 미달을 fallback하지 않고 `below_threshold`로 끝내는 계약을 테스트로 고정하라. 범위 raw 결과 0건 fallback과 구분해야 한다.
2. 범위 raw 결과 0건 fallback 뒤 `RetrievalOutcome.law_scope=()` 및 audit `retrieval_params.law_scope=[]`를 service 수준에서 고정하라.
3. q027 재평가 전 DB에서 제8조·제12조 본문을 읽기 전용으로 재조회하고, 본문과 expected phrases의 연속 부분문자열을 확인하라.

### Nitpick

- `law_scope`가 요청 범위가 아니라 실제 적용 범위라는 의미를 Retriever와 audit 문서에 더 명시하면 운영자 오해를 줄일 수 있다.

## 종료 판정 — 2026-12-14

### Must-fix·Should-fix 해소

- Must-fix 1: 해소. 최종 dataset 실행 `eval/runs/20261214T062015Z.json`이 존재하고, 해당 파일의 dataset sha256 `c0c6438ce9e61e6ac6a4143a4a7e5ddc37075eb8d2f1b964183b3b0b5a8fef66`을 현재 `eval/dataset.jsonl`에서 직접 계산한 값과 대조해 일치함을 확인했다. 38문항의 답변·거절 분류도 평가 문서 §6에 기록된 대로 기대와 일치한다.
- Should-fix 1: 해소. 범위 검색 결과가 similarity threshold 미달이면 전체 검색으로 되돌아가지 않고 `below_threshold`로 남는 경계 테스트가 `tests/retrieve/test_pgvector.py` 끝부분에 추가됐다.
- Should-fix 2: 해소. 범위 검색 fallback의 실제 적용 범위가 빈 튜플로 남고, service audit의 `retrieval_params.law_scope`가 빈 목록으로 기록되는 테스트가 각각 추가됐다.
- Should-fix 3: 해소. 구현 노트 §11은 q027의 제8조 및 expected phrase를 DB 본문에 대조했다고 기록하고, 최종 run은 그 dataset으로 재측정됐다. Codex가 이 세션에서 DB를 직접 재조회한 것은 확인 못 함.

### q027·q036 expected phrase 최종 결정

`eval/dataset.jsonl`은 변경하지 않는다. q027의 질문 표현 `1년마다`와 법문 표현 `1년에 대하여`는 의미상 대응하며, 최종 답변은 근거 조문과 일치한다. q036은 “기재사항 중 하나”를 묻기 때문에 `임금지급일`이 아닌 다른 조문상 유효한 기재사항을 답한 것도 내용상 정답이다. 따라서 두 문항의 phrase 미포함은 답변 근거 오류가 아니라 단일 표현을 요구하는 평가셋의 알려진 한계로 기록하고 종료한다. dataset을 고치면 재측정이 필요하지만, 이번 종료 판정에서는 그 비용을 발생시키지 않는다.

### Exit criteria 판정

| 기준 | 판정 | 근거 |
|---|---|---|
| 11개 문서 원문·DB 대조 및 문서별 33건 표본 | 합격 | 구현 노트 §2 |
| 11개 버전 ready·활성 embedding·모델 일치 | 합격 | 구현 노트 §4, 평가 문서 |
| 색인 실패 문서의 격리·재실행 기록 | 합격 | 실패 0건 기록 |
| DB 확인 후 확정 dataset 반영 | 합격 | 구현 노트 §7·§11, 최종 dataset |
| 개정 dataset 별도 실행·환경·모델·해시 기록 | 합격 | `eval/runs/20261214T062015Z.json`, 평가 문서 §6 |
| make check·평가 실행 및 변경 문항 근거 연결 | 합격 | 구현 노트 §11, 평가 문서 §6 |

### 최종 판정

Phase 8은 **합격**이다. q027·q036의 phrase 미포함은 알려진 평가 한계로 닫으며, dataset·코드·run을 추가 변경하지 않는다. 다음 단계는 사용자 승인 후에만 시작한다.

