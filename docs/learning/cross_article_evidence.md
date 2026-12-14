# 조문 간 참조 기반 근거 보강

## 1. 기본 개념

RAG의 dense retrieval은 질문과 벡터적으로 가까운 chunk를 찾는다. 법령 질문에서는 행위 규정과 제재 규정이 서로 다른 조문에 있어, 검색된 행위 조문 본문을 제재 조문이 참조하는 관계를 이용해 근거를 보강할 수 있다. 이 기능은 일반적인 법령 관계 추론기가 아니라, 제재 표현이 있는 질문에 한해 같은 법령 버전의 제재 조문을 뒤에 추가하는 좁은 규칙이다.

## 2. 사용하는 이유

질문이 “어떤 처벌”을 묻더라도 dense 결과가 행위 요건 조문에 머물 수 있다. 제재 조문의 제목과 본문 참조를 이용하면 답변에 필요한 처벌 수준 조문을 context와 citation 후보에 포함할 수 있다. 다만 보강은 dense 결과를 재정렬하거나 similarity 점수를 만들어내지 않으며, 후보가 없거나 예산을 넘으면 기존 결과를 유지한다.

평가에서 관찰된 q041 유형과 제한사항은 `docs/evaluation/phase10_cross_article_evidence_2026-12-14.md` §2~§5를 참조한다. 이 노트에는 성능 수치를 새로 기록하지 않는다.

## 3. 내부 동작 원리

`referenced_articles()`는 제N조, 제N조의M, 항이 붙은 조문 표기와 정수 조 범위를 조 단위 번호로 바꾼다. 조 범위는 최대 200개 조문만 허용하는 계약이며, branch endpoint와 외국 법령 범위는 지원하지 않는다. `is_sanction_title()`은 `벌칙` 또는 `과태료` 제목만 제재 후보로 인정하고 양벌규정은 제외한다. `Retriever._sanction_chunks()`는 threshold를 통과한 dense 결과 중 `context_seed_chunks` 범위의 고유 `(version_id, article_no)`를 출발점으로 삼고, 같은 DocumentVersion에서 그 조문을 참조하는 첫 제재 provision의 첫 chunk만 찾아 중복 제거·정렬·상한 적용 후 붙인다. 보강 chunk에는 `origin=cross_article`, `distance=None`, `similarity=None`, 출발 조문 메타데이터를 둔다. `max_articles=0`은 보강을 완전히 끄는 설정 계약이다.

`ContextPacker`는 dense 결과를 seed로 먼저 채운다. 그 뒤 남은 chunk 수와 formatter가 계산한 token budget 안에서 보강 chunk를 넣고 sibling을 처리한다. 따라서 보강 chunk가 dense seed를 밀어내지 않는다. QueryService는 질문 원문에서 고정 제재 표현을 확인한 뒤 검색 옵션을 전달하고, API와 audit에 origin·출발 조문·사유를 기록한다. `eval/run.py`는 보강 항목을 rank/similarity 계산에서 제외하고 별도 count/gold 필드로 센다.

## 4. 기존 백엔드 기술과의 차이

일반적인 벡터 검색은 거리 순서와 임계치로 결과를 판단한다. 이 기능의 추가 결과는 벡터 검색 결과가 아니므로 거리나 similarity가 없다. 관계형 DB는 `Provision.version_id`, `article_no`, `Chunk.provision_id`를 이용해 같은 버전과 조문을 정확히 제한하고, Python 규칙은 본문 참조와 후보 순서를 결정한다. 즉 임베딩 재학습이나 별도 그래프 DB 없이 관계형 키와 규칙 기반 후처리를 결합한다.

## 5. 실제 코드 흐름

질문은 `src/labor_ai/query/intent.py`의 `asks_about_sanction()`을 거쳐 고정 표현 여부를 확인한다. `src/labor_ai/query/service.py`의 `QueryService.run()`은 `search_scope()` 뒤, `Retriever.search()` 전에 이 결과를 옵션으로 전달한다. Retriever는 dense 검색과 threshold 적용을 먼저 끝낸 뒤 `src/labor_ai/retrieve/pgvector.py`의 `_sanction_chunks()`를 호출한다. 결과는 ContextPacker와 Prompter를 거쳐 모델에 전달되고, CitationVerifier는 packed chunk의 label을 검증한다. QueryService의 `_finish()`가 API retrieved와 AnswerAudit.retrieved_refs를 직렬화한다. 평가는 `eval/run.py`가 API payload에서 cross_article origin을 분리해 기록한다.

API와 audit의 origin·null 점수 필드는 구현됐다. 다만 재리뷰에서 외국 조 범위 뒤 본법 조문을 잘못 제외하는 상태 유지 버그, 조 범위 상한의 201개 허용 가능성, Retriever 직접 호출에서 `max_articles=0`일 때 후보를 읽는 경로를 확인했다. 이 세 가지는 후속 Must-fix이며, 최종 구현은 `docs/review/2026-12-14_phase10_codex_review.md`의 재리뷰 절을 기준으로 한다.

## 6. 예상 면접 질문 및 답변

### Q1. 왜 보강 결과에 similarity를 넣지 않나?

보강 chunk는 질문 벡터와 직접 비교해 얻은 결과가 아니기 때문이다. 임의 점수를 넣으면 dense rank나 threshold를 통과한 것처럼 오해할 수 있다. 따라서 origin을 별도로 표시하고 distance/similarity는 null로 유지한다.

### Q2. 왜 version_id를 기준으로 제한하나?

같은 조문 번호가 다른 시행일의 DocumentVersion이나 다른 법령에도 존재할 수 있다. dense 출발점의 version_id를 후보 조회 조건으로 사용해야 현재 기준일과 법령 범위를 넘지 않는다.

### Q3. 보강 chunk가 seed가 되면 안 되는 이유는 무엇인가?

보강은 dense 검색으로 질문과 직접 관련성이 확인된 결과가 아니다. seed를 먼저 보존하고 남은 슬롯에만 보강해야 기존 검색 근거가 보강 후보 때문에 탈락하지 않는다.

### Q4. 조문 참조 정규식의 가장 큰 위험은 무엇인가?

다른 법령의 조문 번호를 같은 법령의 번호로 오인하는 것이다. 단일 조문뿐 아니라 조 범위, `시행령 제N조`, 인용부호와 공백 변형을 같은 경계 규칙으로 처리해야 한다.

### Q5. 양벌규정을 자동으로 붙이면 안 되는 이유는 무엇인가?

양벌규정은 행위자에게 직접 적용되는 처벌 조문과 질문의 답이 다를 수 있다. 자동으로 context에 넣으면 모델이 질문과 무관한 조문을 함께 citation할 수 있으므로, 직접 제재 근거와 별도 의미를 구분하거나 자동 후보에서 제외해야 한다.

### Q6. q054의 비정답 벌칙 조문 두 개와 q041의 정밀도 0.5는 어떻게 해석하나?

q054의 후보는 현재의 seed 참조·동일 버전·제재 제목 계약에는 맞지만 질문 관련성을 추가로 보장하지 않는다. 이번 단계의 Must-fix로 올리지는 않고 Should-fix로 남긴다. q041의 정밀도 0.5는 제64조 출발 근거와 제110조 정답을 함께 인용한 결과이며, gold는 제110조 하나로 유지한다. 제64조를 gold에 추가하지 않는다.

### Q7. 평가에서 dense rank와 보강 존재를 왜 분리하나?

보강 결과는 벡터 검색 순위가 아니므로 rank metric에 섞으면 검색 성능과 관계 후처리 효과를 구분할 수 없다. dense-only 지표와 cross-article count/gold를 별도 기록해야 각 경로의 역할을 해석할 수 있다. 실제 측정의 제한사항은 `docs/evaluation/phase10_cross_article_evidence_2026-12-14.md` §5에 있다.
