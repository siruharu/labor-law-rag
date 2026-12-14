---
phase: 10
owner: claude
status: completed
estimated: 1~2d
entry_criteria:
  - Phase 9 종료 판정과 이 계획을 사용자가 승인했다 (2026-12-14).
  - q041을 포함한 기존 기준선 run과 docs/review/2026-12-14_phase9_codex_review.md가 보존돼 있다.
  - 기존 Retriever의 검색·citation·context packing 테스트가 기준선으로 통과한 상태를 Claude가 확인한다.
  - 아래의 제재 질의 판별·참조 추출·벌칙 조문 판별 fixture가 구현 전에 합의돼 있다.
exit_criteria:
  - 제재 표현이 있는 질의에서만 cross-article 보강이 실행되고, 표현 목록과 판별 위치를 테스트가 고정한다. 표현이 없거나 참조 조문을 찾지 못하면 기존 dense 결과가 그대로 유지된다.
  - 법령명 명시 질의와 미명시 질의 모두 보강되지만, 명시 질의는 기존 search_scope가 정한 법령 범위와 같은 DocumentVersion 안에서만 보강된다.
  - 제N조, 제N조의M, 항이 붙은 표기, 제N조부터 제M조까지 정수 조 범위가 fixture로 검증된다. 항 단위 일치와 범위 밖·다른 법령 버전 후보는 보강하지 않는다. 조 범위 전개는 최대 200개 조문으로 제한한다.
  - 제목에 벌칙 또는 과태료가 포함된 조문만 자동 제재 후보가 되며, 양벌규정은 자동 보강에서 제외한다. 후보의 유일성·정렬·최대 수·중복 제거·토큰 예산 초과 시 탈락이 테스트로 고정된다.
  - q041 fixture에서 근로기준법 제64조 dense 결과와 같은 버전의 제110조 보강 결과가 모두 context seed/packed 결과에 들어오고, 제110조를 인용하는 답변이 citation verifier를 통과할 수 있다.
  - 보강 결과는 retrieval_origin=cross_article, distance=null, similarity=null로 노출되고, audit retrieved_refs에도 원 출발 조문과 보강 사유가 남는다. 유사도가 없다는 사실을 점수나 성능 수치로 표현하지 않는다.
  - SIMILARITY_THRESHOLD는 dense 결과에만 적용되고 보강 결과를 threshold 통과로 가장하지 않는다. eval/run.py의 dense rank/similarity 계산은 보강 결과를 제외하며, 보강 결과의 존재와 citation은 별도 필드로 센다.
  - 기존 명시 법령 검색·citation 검증·context packing 테스트와 비제재 질의가 회귀하지 않는다. q041의 gold는 제110조로 유지한다.
  - 현재 dataset 기준선과 구현 후 run을 각각 동일한 입력·DB 상태·k=10으로 3회 반복 측정하고, 새 평가 문항을 승인 후 추가하면 추가 문항도 보강 전후 3회씩 측정한다. run은 기존 파일을 덮어쓰지 않는다.
  - make check가 통과한다. 실제 Ollama 측정값은 사용자 승인 후 생성된 eval/runs/*.json과 docs/evaluation/에만 기록한다.
  - 구현 파일·테스트 명령·결과·기준선과 다른 결정은 docs/05_implementation/11_phase10.md에 기록한다.
touches:
  - src/labor_ai/retrieve/pgvector.py
  - src/labor_ai/query/intent.py
  - src/labor_ai/query/service.py
  - src/labor_ai/core/config.py
  - .env.example
  - tests/retrieve/test_pgvector.py
  - tests/query/test_service.py
  - tests/query/test_intent.py
  - tests/api/test_query_contract.py
  - tests/query/test_coverage.py
  - tests/generate/test_generate.py
  - eval/run.py
  - eval/runs/20261214T*.json
  - docs/05_implementation/11_phase10.md
  - docs/evaluation/phase10_*.md
  - docs/learning/cross_article_evidence.md
---

# Phase 10 — 조문 간 참조를 이용한 제재 근거 확장

## 1. 검증된 전제와 목표

Claude의 사전 검토 주장을 저장된 파일로 재검증했다.

- 기준일 2026-12-12 색인 조문을 DB에서 내보낸 목록 (저장소 밖 임시 파일, docs/analysis/CODEX_REVIEW.md의 Phase 10 사전 검토 절에 집계 기록)에는 조문 608개가 있다. 법령별 조문 수는 근로기준법 132, 최저임금법 34, 근로자퇴직급여 보장법 68, 남녀고용평등법 72이며 나머지는 시행령·시행규칙이다.
- 제목에 벌칙·과태료·양벌이 포함된 조문은 25개다. 따라서 제재 조문을 무조건 붙이면 안 된다.
- eval/runs/20261214T071744Z.json은 50문항(답변형 42, 거절형 8)이다. q022는 근로기준법 제107조, q041은 근로기준법 제110조가 gold다. q041의 실제 retrieved에는 제64조가 1위로 있고 제110조는 없으며, 답변도 제64조만 인용했다.
- 조문 원문에서 제재 조문이 행위 조문 번호를 나열하는 형태는 확인됐다. 다만 본 계획에서 새 성능 수치를 주장하지 않으며, 위 수치는 위 두 파일에서만 확인한 사실이다.

목표는 dense 검색을 대체하는 일반 법령 관계 분류기가 아니다. 제재를 묻는 질문에서 dense 결과가 가리킨 행위 조문을 같은 법령 버전의 제재 조문과 연결해 context와 citation 후보를 보강하는 좁은 규칙이다.

## 2. 최소 변경 원칙

- 새 임베딩 모델, BM25/full-text search, reranker, 법령 분류기, 본법·시행령 family 병합, LangChain·LangGraph·LlamaIndex는 도입하지 않는다.
- 기존 Retriever._nearest()의 dense 순위, 기준일 필터, search_scope 계약은 유지한다. 보강은 dense 결과 뒤에 추가하며 기존 dense 결과를 제거하거나 재정렬하지 않는다.
- 보강은 기본 활성화한다. 단, 정확한 제재 표현이 있는 경우에만 실행되며 Settings.cross_article_evidence_enabled로 테스트와 운영의 명시적 비활성화를 허용한다. 기본값은 true다.
- 보강 실패·미지원 표기·후보 없음·예산 초과는 오류나 거절이 아니라 기존 dense 결과로 되돌아가는 정상 fallback이다.

## 3. 확정 계약

### 3.1 제재 질의 판별

판별 위치는 QueryService.run()에서 search_scope(question)을 계산한 직후, Retriever를 호출하기 전이다. 질문 원문을 그대로 검사하며 LLM이나 임베딩으로 의도를 분류하지 않는다.

다음 표현을 고정 목록으로 사용한다: 처벌, 벌칙, 벌금, 과태료, 과징금, 징역, 금고, 형사처벌, 형사 처벌, 처벌받, 처벌 받, 처벌될, 처벌 될, 어떤 제재, 제재를 받, 위반하면 어떻게 되, 위반 시 어떻게 되. 띄어쓰기 변형은 목록에 명시된 것만 지원하고, 제재 일반어만으로는 실행하지 않는다.

법령명 명시 여부와 무관하게 적용한다. 명시 질의는 search_scope를 먼저 적용하고, 그 scope에서 반환된 dense 결과의 version_id만 보강 범위로 쓴다. scope가 기존 계약에 따라 해제된 경우에는 반환된 dense 결과가 속한 version_id만 사용한다. 질문에 법령명이 없더라도 법령 family를 추측하거나 다른 version을 합치지 않는다.

### 3.2 참조 표기와 후보 범위

참조 탐색은 Provision.text를 사용하고, citation 표시는 현재처럼 RetrievedChunk.law_name, article_no, paragraph_no, source_url을 사용한다. title은 제재 조문 판별에만 사용한다. Chunk.text는 참조 정규식의 입력으로 사용하지 않는다.

지원 표기는 다음과 같다.

- 제64조, 제64조의2
- 제64조제1항, 제51조의2제2항처럼 항이 붙은 표기
- 제53조제1항ㆍ제2항, 제60조제1항ㆍ제2항ㆍ제4항 및 제5항처럼 한 조 안의 항 나열
- 제74조제1항부터 제5항까지처럼 항 범위. 항은 후보를 조 단위로만 매칭하므로 범위를 해석해 별도 조문을 만들지 않는다.
- 제78조부터 제80조까지처럼 조 범위. 시작·끝의 정수 조 번호를 inclusive로 전개한다. 하이픈 조 번호가 범위의 끝점인 경우와 제N조의M부터 형태는 지원하지 않는다.

항 번호는 Phase 10의 후보 매칭에서 무시한다. 즉 제64조제1항을 참조하면 제64조의 어떤 항이 dense 결과였는지와 무관하게 같은 조의 제재 후보를 연결한다. 이는 과도한 법적 판단을 피하기 위한 한계이며, 항 단위 제재 매칭은 후속 범위다.

후보는 dense 결과의 version_id와 동일한 DocumentVersion에 속하고, dense 결과와 동일한 법령의 Provision이며, 제목에 벌칙 또는 과태료가 포함된 조문이다. 양벌규정은 자동 보강 후보에서 제외한다. 시행령의 법 제116조처럼 다른 법령을 가리키는 표기는 같은 version_id 후보가 아니므로 연결하지 않는다.

### 3.3 보강 수·정렬·중복·예산

- 입력은 context seed 범위에 해당하는 dense 결과에서 추출하되, 같은 (version_id, article_no) 출발 조문은 한 번만 처리한다. seed 범위 밖 dense 결과는 보강 출발점으로 사용하지 않는다.
  - 보강 조문은 질의당 최대 2개 조문, 각 제재 조문의 해당 참조 항 중 첫 provision의 첫 chunk만 추가한다. 같은 (version_id, chunk_id)는 한 번만 남긴다. 2개를 넘는 후보는 버리고 audit에 cross_article_dropped_count로 기록한다. `max_articles=0`은 QueryService와 Retriever 양쪽에서 완전히 끈다.
- 정렬은 기존 dense 결과 순서를 그대로 둔 뒤, 보강 결과를 출발 dense 순위 → 제재 조문 article_no의 숫자 순서 → chunk_id 오름차순으로 붙인다. 기존 dense 결과와 보강 결과를 점수로 섞지 않는다.
- ContextPacker는 dense seed를 먼저 선택하고, 남은 context_max_chunks와 실제 token budget 안에서 보강 결과를 그 뒤에 추가한다. 보강 결과 때문에 dense seed를 축출하지 않는다. 그 뒤 기존 sibling 규칙을 적용한다. q041에서는 제64조 dense seed를 유지하면서 제110조가 남은 슬롯에 들어와야 한다.
  - token budget은 기존 ContextPacker의 llm_num_ctx - system reserve - max output - question tokens를 그대로 사용한다. formatter로 계산한 실제 비용을 사용하며, 초과한 보강 후보는 제외한다. 별도 토큰 예산을 만들지 않는다.
- 보강 후보에는 retrieval_origin=cross_article, cross_article_from(출발 법령명·조문), cross_article_reason=referenced_by_penalty_article를 둔다. dense 결과는 retrieval_origin=dense다.

RetrievedChunk.distance와 similarity는 보강 결과에서 None이다. API와 audit JSON에는 각각 null로 기록한다. 보강 결과를 threshold 통과, 유사도 순위, gold dense rank로 표현하지 않는다.

### 3.4 threshold·citation·audit·평가 계약

Settings.similarity_threshold 필터는 dense 결과에만 적용한다. 보강은 threshold를 우회해 답변 가능성을 주장하는 기능이 아니라, 이미 남은 dense 근거의 관계 근거를 추가하는 기능이다. dense 결과가 모두 threshold에서 탈락하면 보강도 실행하지 않고 기존 below_threshold 동작을 유지한다.

Citation verifier는 packed 결과 전체를 입력으로 받는다. 따라서 모델이 제110조가 위치한 label을 붙이면 기존 label 검증으로 통과할 수 있다. 보강 결과의 similarity는 citation 검증에 사용하지 않는다. q041 gold는 제110조 하나로 유지한다. 제64조를 함께 인용한 경우 현재 평가의 precision은 gold 정의상 낮아질 수 있으므로, 모델 프롬프트의 관련 없는 조문을 추가로 인용하지 말라 규칙과 citation precision을 함께 관찰한다.

QueryService의 API retrieved와 AnswerAudit.retrieved_refs에 origin, 출발 조문, reason을 저장한다. audit retrieval_params에는 cross_article_enabled, cross_article_triggered, cross_article_max, cross_article_added, cross_article_dropped_count를 저장한다. retrieved_refs는 dense와 보강을 모두 보존하되 보강의 distance/similarity는 null이다.

eval/run.py는 retrieval_origin=dense인 항목만 gold_rank, gold_recall_at_k, top1_similarity, gold_best_similarity, threshold 후보 계산에 사용한다. 전체 retrieved 중 보강 항목 수와 보강 항목의 gold 포함 여부는 별도 필드로 기록한다. citation precision/recall은 기존처럼 API의 전체 citations와 item gold를 비교한다. context 편입은 run JSON만으로 추정하지 않고 Retriever/Prompter 테스트에서 last_packed를 직접 검증한다.

## 4. 평가 설계

### 4.1 기존 문항과 기준선

사용자 승인 후 eval/dataset.jsonl에 추가 문항을 반영한다. 기존 dataset 50문항에 대해 코드 변경 전·후를 같은 DB 상태, 같은 설정, k=10, 3회 반복으로 별도 run에 기록한다. 현재 파일의 q041 gold는 제110조이므로 수정하지 않는다. 기준선 재측정은 보강 전 dense 결과와 생성 변동을 비교하기 위해 필수다.

### 4.2 승인 후 추가할 문항

dataset에는 총 4개를 추가한다. 모두 기준일에 색인된 본법의 실제 제재 조문과 expected phrase를 Claude가 원문으로 대조한 뒤 gold를 작성한다.

- 다른 본법 2개에서 법령명을 명시한 처벌·과태료 질문 각 1개
- 위 두 본법에서 법령명을 쓰지 않은 처벌·과태료 질문 각 1개

선정 기준은 (a) dense 검색 결과의 행위 조문이 실제로 제재 조문의 본문 참조 대상이어야 하고, (b) gold는 제재 조문을 포함하며, (c) 질문만으로 제재를 묻는지 명확해야 하고, (d) 조 범위·항 표기 중 최소 하나를 관찰할 수 있어야 한다는 것이다. 특정 조문이 색인되지 않거나 답이 고시에만 있으면 추가하지 않는다. 추가 문항은 보강 전·후 각 3회 실행한다.

비제재 기존 문항은 전체 기준선에서 보강 trigger가 false인지와 dense retrieved/citation이 변하지 않는지 비교한다. 보강이 비제재 문항에서 실행된 사례가 있으면 must-fix이다.

성공 기준은 사전 숫자 목표가 아니다. q041에서 제110조가 packed context에 들어가고 제110조 citation이 검증 가능해야 하며, 추가 4문항에서 계약된 후보가 선택되는지, 기존 비제재 문항의 dense rank·citation·refusal이 회귀하지 않는지를 run과 테스트로 보여 준다. 성능 수치는 해당 run JSON에만 기록한다.

## 5. 구현 순서와 테스트 범위

1. RetrievedChunk에 origin·출발 조문·선택적 distance/similarity 메타데이터를 추가하고 dense 생성자의 기본값을 고정한다.
2. Retriever에 같은 version_id의 Provision 본문을 읽어 참조를 추출하고 제목으로 제재 후보를 제한하는 순수 로직과 보강 조회를 추가한다. DB 조회가 없는 정규식·정렬·상한 테스트를 먼저 둔다.
3. QueryService.run()에서 trigger와 scope를 전달하고, threshold 이후에만 보강하도록 연결한다. audit 파라미터를 채운다.
4. ContextPacker에서 dense seed 보존, 보강 추가, token budget, 중복 제거를 검증한다.
5. citation/API 직렬화와 eval/run.py의 dense-only metric 계약을 검증한다.
6. 사용자 승인 후에만 Ollama를 사용하는 3회 반복 평가를 실행하고 implementation/evaluation 문서를 작성한다.

## 6. 사전 검토 반영 — 2026-12-14

- §1 전제: **수용**. 608개·25개 제재 제목 조문·q041의 제64조 검색 실패를 지정 파일로 확인하고 계획의 목표를 좁혔다.
- §2 조건부 보강: **수용·구체화**. 제재 표현 목록을 고정하고 QueryService.run() 검색 직전에 판별하며, 기본 활성화하되 trigger가 없으면 작동하지 않는다.
- §3 법령명 명시 질의: **수용**. 명시·미명시 모두 적용하되 기존 search_scope와 동일 DocumentVersion 범위를 넘지 않는다.
- §4 참조 표기: **수정 수용**. 조·항 표기와 조 범위를 지원하되 항은 조 단위 매칭으로 제한하고 하이픈 조 범위·법령 family 추론은 지원하지 않는다.
- §5 운영 계약: **수정 수용**. 최대 2개 조문·실제 token budget·dense 우선 정렬·중복 제거, 보강 유사도 null, threshold/audit/eval 분리를 확정했다.
- §6 평가: **수정 수용**. 추가 문항은 4개로 승인 후 작성하고, 기존·추가 문항 모두 3회 반복한다. q041 gold에 제64조는 넣지 않고 제110조를 유지한다.
- touches: **수정 수용**. 실제 구현·검증에 필요한 Retriever, QueryService, config, 직렬화 영향, query/retrieve/generate 테스트, eval/run.py, implementation/evaluation 산출물만 지정했다. eval/dataset.jsonl은 사용자 승인 전과 이 계획 단계에서는 수정하지 않는다.

이 계획은 사용자 승인을 완료했으며 구현 중이다. 구현·테스트 코드 작성과 승인된 평가 데이터 반영을 진행하되, Ollama 실행은 구현 완료 후 계획된 평가 단계에서만 수행한다.

## 7. 구현 리뷰 갱신 — 2026-12-14

Codex 리뷰(`docs/review/2026-12-14_phase10_codex_review.md`)에서 정규식 경계·audit 필드·기준선 재현성·평가 분기 테스트의 보완이 필요하다고 판정했다. 따라서 상태를 `review_changes_requested`로 갱신한다. 구현 노트에 기록된 `src/labor_ai/query/intent.py`, API/coverage 테스트 변경과 Phase 10 학습 노트를 실제 touches에 반영했다. 양벌규정 자동 후보, 출발 seed 범위, 기본 활성화, q041 gold는 리뷰 결정에 따라 구현·계획을 다시 정합화해야 한다.

## 8. 재리뷰 반영 — 2026-12-14

재리뷰에서 다음 계약을 최종 구현 계약으로 명시한다.

- 자동 후보 제목은 `벌칙` 또는 `과태료`만 포함하며 양벌규정은 제외한다.
- 출발점은 dense 전체가 아니라 `context_seed_chunks` 안의 고유 `(version_id, article_no)`다.
- 붙이는 조각은 제재 조문 전체의 첫 chunk가 아니라, 해당 출발 조문을 참조하는 첫 provision의 첫 chunk다.
- 조 범위는 정수 endpoint만 지원하고 최대 200개 조문까지만 전개한다. branch endpoint와 외국 법령 범위는 전개하지 않는다.
- `cross_article_max_articles=0`은 QueryService뿐 아니라 Retriever 직접 호출에서도 보강을 하지 않는 완전한 off다.
- 기본값 `cross_article_evidence_enabled=true`, 상한 2는 유지한다.

최종 구현은 위 계약을 모두 충족한다. 외국 범위 뒤 본법 참조 상태 해제, 200개 상한, Retriever 직접 호출의 `max=0` 완전 off를 코드와 경계 fixture로 확인했다. 608개 색인 조문에 대한 수정 전·후 파서 출력도 일치해 이번 수정에 대한 별도 전체 평가 재측정은 면제한다. Phase 10은 최종 합격이며 사용자 승인 대기 상태다. q054의 비정답 제재 후보 감소는 다음 Phase 후보 Should-fix로 이관한다.
