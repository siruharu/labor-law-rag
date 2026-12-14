# 반복 측정으로 RAG 평가의 변동을 다루는 법과 규칙 기반 후보 억제

## 해당 기술의 기본 개념

RAG 평가는 검색 결과와 생성 결과를 분리해 관찰해야 한다. 같은 질문도 생성 모델의 실행마다 답변·거절·인용·필수 표현이 달라질 수 있으므로, 한 번의 결과 대신 문항별 반복 분포를 기록한다. 규칙 기반 후보 억제는 검색 결과에 이미 제재 조문이 있으면 cross-article 보강 후보를 추가하지 않는 결정적 후처리다.

## 기술을 사용하는 이유

반복 측정은 한 번의 성공이나 실패를 시스템의 일반적 성능으로 과대해석하지 않게 한다. 후보 억제는 dense 검색이 이미 찾은 제재 조문과 다른 행위의 제재 조문이 함께 context에 들어가는 문제를 줄인다. Phase 11의 측정과 한계는 `docs/evaluation/phase11_sanction_candidate_control_2026-12-14.md` §2~§6과 두 run의 `repeats.items`에 기록돼 있다.

## 내부 동작 원리

`Retriever.search`가 기준일·활성 embedding·법령 범위로 dense 결과를 만든 뒤 threshold를 적용한다. cross-article이 켜져 있으면 `_sanction_chunks`가 seed 개수만큼 `(version_id, article_no)`를 deduplicate하고, 같은 version의 provision 제목을 `is_sanction_title`로 판정한다. seed 안에 제재 제목이 있으면 추가 후보를 만들지 않고, 없으면 같은 version에서 본문 참조를 추출해 제재 provision의 첫 indexed chunk를 상한까지 붙인다. 제목이 없는 provision은 제재 후보 원천이 아니며, 여러 chunk는 provision 단위로 하나만 선택된다.

평가 실행은 `eval/run.py --repeats 3`으로 문항별 시도를 `repeats.items`에 모은다. 각 시도에서 outcome·state·필수 표현 적중·인용을 저장하고, 첫 시도만 `metrics`로 집계한다. 따라서 전체 집계와 반복 분포를 혼동하지 않아야 한다.

## 기존 백엔드 기술과의 차이

일반적인 API 테스트는 한 요청의 상태 코드와 응답만 확인하는 경우가 많다. RAG는 검색 순위가 같아도 생성 결과가 달라질 수 있어, 반복별 답변과 인용을 함께 저장해야 한다. 또한 단순 필터와 달리 이 규칙은 법령 version과 조문 번호를 함께 키로 사용하고, 검색 seed와 보강 후보의 provenance를 구분한다.

## 실제 코드 흐름

1. `eval/dataset.jsonl`의 질문을 평가 실행기가 읽고 embedding·검색·생성을 문항별로 반복한다.
2. `Retriever.search`가 dense 결과를 만들고, 설정이 허용하면 `_sanction_chunks`를 호출한다.
3. `_sanction_chunks`는 seed를 조문 단위로 deduplicate하고 version별 provision 제목·본문을 조회한다.
4. seed에 제재 provision이 있으면 보강을 억제하고, 없으면 참조된 제재 조문의 첫 chunk를 `origin=cross_article`로 추가한다.
5. `QueryService`가 결과의 origin과 보강 통계를 API 응답·audit에 기록하고, `cross_article_suppressed`는 `AnswerAudit.retrieval_params`에만 기록한다. API의 `retrieved`는 조각 목록 계약이므로 억제 사건을 노출하지 않는다 (`docs/review/2026-12-14_phase11_codex_review.md` 재리뷰 절).
6. 평가 run의 `repeats.items`를 문항별로 읽어 분포를 확인하고, 평가 문서 §4의 불안정 문항과 §6의 한계를 함께 해석한다.

## 예상 면접 질문 및 답변

**Q. 왜 첫 시도 지표만으로 RAG 변경을 판단하면 안 되나요?**  
A. 생성은 같은 검색 context에서도 실행마다 답변·거절·인용이 달라질 수 있기 때문이다. 반복별 outcome과 state를 함께 보고 검색 변경과 생성 변동을 분리해야 한다.

**Q. seed 제재 조문이 있으면 왜 모든 보강을 억제하나요?**  
A. 현재 Phase의 계약은 dense가 이미 제재 근거를 찾은 질문에 다른 행위의 제재 조문을 추가하지 않도록 하는 보수적 규칙이다. 질문과 무관한 seed까지 억제하는 과잉 억제 위험은 `docs/evaluation/phase11_sanction_candidate_control_2026-12-14.md` §6에 기록된 후속 과제다.

**Q. version_id를 키에 포함해야 하는 이유는 무엇인가요?**  
A. 같은 법령의 같은 조문 번호가 여러 시행 버전에 존재할 수 있기 때문이다. version을 빼면 한 버전의 seed가 다른 버전의 제재 후보를 억제하거나 연결할 수 있다.

## 트랜잭션 롤백과 벡터 인덱스

확인된 관찰은 롤백을 사용하는 테스트를 반복할 때 HNSW 검색 결과가 요청한 수보다 적어지는 간헐 실패가 있었고, autovacuum 직후와 fixture 축을 분리한 뒤에는 재현되지 않았다는 것이다. 죽은 HNSW 항목 누적이 직접 원인이라는 것은 인덱스 내부를 검사하지 않은 추정이다. pgvector 공식 문서는 HNSW의 근사 검색, `hnsw.max_scan_tuples`·메모리 한계, iterative index scan, 그리고 HNSW vacuum 및 reindex 절차를 설명하지만, 롤백 행의 정확한 인과까지 확인해 주지는 않는다. 이번 Phase에서는 축 분리를 테스트 완화책으로 수용하고, 테스트 전용 DB 분리와 vacuum/reindex 절차를 후속 과제로 남긴다.
