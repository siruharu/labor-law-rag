# 색인 검증과 RAG 평가셋 설계

## 해당 기술의 기본 개념

RAG 시스템의 색인은 원문 수집의 완료와 별개다. 문서 버전이 저장돼도 조문이 chunk와 embedding으로 연결되고 검색 가능한 상태가 아니면 질의 근거가 될 수 없다. 평가셋은 이 검색 가능성, 인용 조문, 답변에 포함돼야 할 본문 표현, 거절 조건을 문항별로 고정한 검증 입력이다.

## 기술을 사용하는 이유

법령은 시행일에 따라 여러 버전이 존재하고, 서로 다른 법령의 벌칙·과태료 문장이 비슷하다. 따라서 색인 전후에 조문 누락과 버전 상태를 확인하고, 법령명을 명시한 질문은 관련 법령군 안에서 검색해야 한다. 평가셋의 `gold_citations`와 `expected_phrases`는 검색 순위와 답변 근거를 같은 기준으로 점검하게 한다.

## 내부 동작 원리

수집 parser는 본문 필드를 `parser._text`로 정규화한다. 문자열은 유지하고 중첩 list는 순서를 보존해 이어 붙이며, 지원하지 않는 타입은 오류로 거부한다. 이 결과가 `provision.text`가 되고 이후 chunk와 embedding의 입력이 된다.

질의에서는 `coverage.search_scope`가 질문의 알려진 법령명을 canonical 이름으로 찾는다. 본법이면 본법·시행령·시행규칙을 범위에 넣고, 시행령·시행규칙을 직접 쓰면 해당 하위 법령만 넣는다. 알려진 법령명이 없으면 빈 범위로 두어 기존 전체 검색을 유지한다.

`Retriever.search`는 기준일에 시행 중이고 ready인 버전에서 요청 범위와 일치하는 법령을 고른 뒤 nearest-neighbor 검색을 수행한다. 범위 검색의 raw 결과가 없으면 전체 검색으로 되돌아가며, 결과가 있으면 `SIMILARITY_THRESHOLD`를 적용한다. 실제로 적용된 범위는 `RetrievalOutcome.law_scope`를 통해 audit의 `retrieval_params`에 기록된다. coverage gate는 검색 전에 명시 법령의 색인 여부를 판단한다.

## 기존 백엔드 기술과의 차이

일반적인 관계형 검색은 조건과 문자열 일치가 중심이지만, vector retrieval은 의미상 가까운 chunk를 거리로 정렬한다. 그러나 법령명과 시행일은 의미 유사도에 맡길 수 없는 결정적 조건이므로 SQL 조건과 coverage gate로 먼저 제한한다. 또한 평가셋은 단순 상태 코드 테스트가 아니라 검색 조문·인용·본문 표현을 함께 검증한다.

## 실제 코드 흐름

1. 수집 응답이 parser로 들어오면 `parser._text`가 조문·항·호·목의 문자열/list 구조를 평탄화한다.
2. API의 coverage gate가 명시 법령이 색인돼 있는지 기준일과 함께 확인한다. 통과한 요청은 `QueryService.run`으로 간다.
3. `QueryService.run`이 `coverage.search_scope` 결과를 `Retriever.search`에 전달한다. 법령명이 없으면 인자를 생략한다.
4. `Retriever.search`가 ready 버전, 활성 embedding, 법령 범위, 기준일을 SQL에 적용하고 nearest 결과를 반환한다. raw 범위 결과가 없을 때만 전체 검색으로 되돌린다.
5. 결과는 prompt context와 citation verifier를 거치고, 적용 범위와 검색 조건은 audit에 남는다.
6. 평가 실행은 `eval/dataset.jsonl`의 gold citation·expected phrase·must-refuse와 실제 응답을 비교한다. 관측 결과와 실행 환경은 `docs/evaluation/phase8_index_expansion_2026-12-14.md` 및 해당 run 파일에 기록한다.

## 예상 면접 질문 및 답변

**Q. 문서 수집이 성공했는데 왜 검색되지 않을 수 있나요?**  
A. 수집 완료는 원문과 조문 저장을 뜻할 뿐이다. chunk 생성, embedding 생성, 활성 model 연결, `index_state=ready`가 모두 충족돼야 Retriever가 검색한다.

**Q. 명시 법령 검색 범위가 필요한 이유는 무엇인가요?**  
A. 서로 다른 법령의 유사한 벌칙 문장이 embedding 상위 결과를 차지할 수 있기 때문이다. 법령명은 결정적 필터로 사용하고, 본법의 경우 관련 시행령·시행규칙을 함께 허용한다.

**Q. 범위 검색 결과가 없을 때 왜 전체 검색으로 되돌리나요?**  
A. 범위 제한이 answerable 질문을 빈 결과로 바꾸지 않도록 하기 위해서다. 다만 raw 범위 행이 존재하고 threshold만 넘지 못한 경우는 범위 밖 근거를 섞지 않고 `below_threshold`로 처리한다.

**Q. `expected_phrases`를 긴 문장으로 잡으면 어떤 문제가 있나요?**  
A. 모델이 같은 법적 내용을 조사나 어미만 다르게 표현해도 실패로 판정될 수 있다. 따라서 DB 조문 본문에 실제로 있는 짧고 의미 있는 연속 표현을 사용하고, 그 근거와 변경 이력을 평가 문서에 연결해야 한다.
