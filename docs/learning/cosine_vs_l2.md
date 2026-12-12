---
phase: 4
topic: 거리 함수 — cosine vs L2 vs inner product, distance vs similarity 계약, 토큰 예산 단위
commits: Phase 4 (retrieve/pgvector.py)
note: 계획의 learning_notes 중 distance_vs_similarity.md 는 이 노트 §4 로 통합
sources:
  - https://github.com/pgvector/pgvector (README, Querying / Distances 절, 2026-12-12 확인)
  - docs/evaluation/bge_m3_ollama_2026-12-12.md (§1~5 정규화·결정성, §8 Qwen/BGE 토큰 비율)
  - docs/review/2026-12-12_phase4_review.md (실제 질의 결과)
---

# Cosine vs L2 — 그리고 "점수" 를 밖에 어떻게 보여 줄 것인가

## 1. 기본 개념

pgvector 연산자 (README):

| 연산자 | 의미 | 값 범위 (정규화 벡터 기준) | 작을수록 |
|---|---|---|---|
| `<->` | L2 (유클리드) 거리 | 0 ~ 2 | 가깝다 |
| `<#>` | **음의** 내적 | −1 ~ 1 | 가깝다 |
| `<=>` | cosine distance = 1 − cos θ | 0 ~ 2 | 가깝다 |

`<#>` 가 음수인 이유 (README): "Postgres only supports ASC order index scans on operators" — 인덱스는 오름차순 정렬만 하므로 "큰 내적 = 가까움" 을 뒤집어 놓은 것.

## 2. 왜 cosine 인가 — 그리고 정규화가 왜 중요한가

길이가 1 인 벡터 a, b 에서:

```
|a − b|² = 2 − 2·(a·b)      → L2 거리, 내적, cosine 이 모두 같은 순서를 준다
cos θ    = a·b
```

즉 **정규화된 벡터에서는 셋 중 무엇을 써도 top-k 순위가 같다.** 차이는:
- 사람이 읽는 값의 의미 (cosine similarity 는 −1~1, 직관적).
- README: "If vectors are normalized to length 1, use inner product for best performance." — 내적이 계산이 가장 싸다.

이 프로젝트의 선택: **cosine (`<=>`, `vector_cosine_ops`)**.
- bge-m3 Ollama 응답은 이미 L2 정규화돼 있다 (`docs/evaluation/bge_m3_ollama_2026-12-12.md`). 그래도 Embedder 가 정규화를 검사한다 — 모델이나 서버가 바뀌어 정규화가 깨져도 cosine 은 **길이에 무관** 하므로 순위가 망가지지 않는다. 내적은 정규화가 깨지면 긴 벡터가 이긴다.
- 성능 차이(내적 vs cosine)는 이 규모에서 측정한 적 없다. 측정 없이 "내적이 빠르니 바꾸자" 를 하지 않는다.

## 3. 내부 동작 — 코드

```python
# src/labor_ai/retrieve/pgvector.py (요지)
distance = Embedding.vector.cosine_distance(vector).label("distance")   # SQL: vector <=> :q
rows = session.execute(select(..., distance).where(...).order_by(distance).limit(k))
RetrievedChunk(..., distance=d, similarity=1 - d)
```

- `ORDER BY` 식과 인덱스 ops class(`vector_cosine_ops`) 가 같은 연산자여야 HNSW 를 탈 수 있다.
- SQLAlchemy `cosine_distance()` 는 pgvector-python 이 `<=>` 로 렌더링한다.

## 4. distance vs similarity — 외부 계약 (MF-07, FR-SRC-05)

| 위치 | 값 | 이유 |
|---|---|---|
| DB·SQL·내부 audit | **distance** | 인덱스가 정렬하는 값 그대로. 재현·디버깅 시 SQL 결과와 바로 비교 |
| API 응답·임계치 | **similarity = 1 − distance** | "높을수록 관련" 이 사용자·평가 도구에 직관적 |

이렇게 나누는 이유: 같은 필드 이름 `score` 가 어떤 곳에선 낮을수록, 어떤 곳에선 높을수록 좋으면 **임계치 비교 부호를 반대로 쓰는 버그** 가 생긴다. 계약을 하나로 정하고 변환은 한 곳(`Retriever`)에서만 한다.

실제 값 예 (리뷰 §1·§2): "휴게시간" 질의 1위 제54조① similarity 0.71, "해고 예고" 질의 1위 제26조 0.757. 이 값은 **관련성 순위의 상대값** 이지 "71% 정답" 같은 확률이 아니다. 그래서 `SIMILARITY_THRESHOLD` 는 기본 미설정이고, 수치는 Phase 6 골든셋 측정 후에 정한다.

### 상태도 계약이다
검색 결과가 0건인 이유가 둘이다:
- `no_eligible_versions` — 그 기준일에 `ready` 인 버전이 없다 (예: as_of 2020-01-01, 수집 범위 밖).
- `below_threshold` — 버전은 있지만 관련 조문이 임계치 미달.

둘을 섞어 "자료에서 확인되지 않습니다" 로만 답하면, 2020년 기준 질문에 "법에 그런 규정이 없다" 로 오해하게 만든다.

## 5. 함께 배운 것 — 토큰 예산의 "단위"

Context packing 은 검색 결과를 LLM 프롬프트에 넣을 만큼 고른다. 1차 구현은 저장된 `chunk.token_count` (BGE-M3 tokenizer 기준) 로 LLM 예산을 채웠다. 그런데 LLM 은 **자기 tokenizer** 로 센다.

- 실측: 같은 청크를 `qwen3:4b-instruct` 는 BGE 대비 1.06–1.47배 토큰으로 센다 (`docs/evaluation/bge_m3_ollama_2026-12-12.md §8`, 청크 40개).
- 결과: BGE 기준으로 예산을 꽉 채우면 LLM 기준으로는 넘칠 수 있다.
- 수정: `ContextPacker(settings, token_counter)` — LLM 카운터를 주입받고, 질문·시스템 프롬프트 토큰을 예산에서 뺀다. 원래 설계 규칙("모든 토큰 수는 BGE 기준") 자체가 틀렸고, ARCHITECTURE §11 을 "그 토큰을 소비하는 모델의 tokenizer 기준" 으로 정정했다.

또 하나: 중복 제거 키를 `(version_id, article_no)` 로 잡아 **같은 조문의 다른 항** 이 버려졌다 ("해고 예고" 질의에서 제24조④ 등). 항은 서로 다른 근거다. 키를 `chunk_id` 로 바꿨다.

## 6. 기존 백엔드 기술과의 차이

일반 검색 API 의 정렬 키(가격, 날짜)는 의미가 고정돼 있다. 벡터 점수는 **모델·거리 함수·정규화 여부에 따라 스케일이 바뀐다.** 모델을 바꾸면 같은 문서의 similarity 가 달라지므로, 임계치도 모델 버전과 묶어 다시 측정해야 한다 (MF-03 의 model_version 고정과 같은 이유).

## 7. 예상 면접 질문

**Q1. cosine, L2, 내적 중 무엇을 쓰나?**
정규화된 임베딩에서는 세 거리의 순위가 같다. 이 프로젝트는 cosine 을 쓴다 — 정규화가 깨져도 순위가 안전하고 값의 해석이 쉽다. pgvector 문서는 정규화 벡터에 내적이 성능상 가장 좋다고 하지만, 이 규모에서 차이를 측정하지 않았으므로 바꾸지 않았다.

**Q2. `<#>` 는 왜 음수를 돌려주나?**
Postgres 인덱스 스캔은 연산자에 대해 오름차순만 지원한다. 내적은 클수록 가깝기 때문에 부호를 뒤집어 "작을수록 가깝다" 로 맞춘 것이다.

**Q3. similarity 0.7 은 좋은 점수인가?**
절대 기준이 없다. 같은 모델·같은 질의 안의 상대 순위일 뿐이다. 임계치는 골든셋에서 정답 근거와 오답의 분포를 측정해서 정한다. 그 전까지는 임계치를 끈다.

**Q4. RAG 에서 context 에 몇 개를 넣을지 어떻게 정했나?**
`context_max_chunks` 상한(5)과 토큰 예산 두 가지로 자른다. 예산은 LLM 의 num_ctx 에서 시스템 프롬프트·질문·출력 몫을 뺀 값이고, **LLM tokenizer 로 센다.** 임베딩 tokenizer 로 세면 실측상 최대 약 1.47배 과소평가했다.

**Q5. 검색 결과 0건을 어떻게 처리하나?**
원인별로 상태를 나눈다. 해당 기준일에 수집된 버전이 없는 경우와 관련 조문이 없는 경우는 사용자에게 다른 안내가 필요하다.
