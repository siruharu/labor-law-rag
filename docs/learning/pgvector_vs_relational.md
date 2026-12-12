---
phase: 1
topic: pgvector — 관계형 DB 안에 벡터 검색을 넣는다는 것
code_range: migrations/versions/0001_initial.py (embedding, chunk_embedding, HNSW 인덱스), src/labor_ai/db/models.py (Vector(1024)), tests/db/test_models.py
related: docs/analysis/02_embedding_vectordb.md, docs/ARCHITECTURE.md §3.1, docs/learning/legal_versioning.md
---

# pgvector vs 관계형 — 한 DB 안에서 "의미 검색"과 "정확한 조건"을 같이 쓰기

## 1. 기본 개념

- **임베딩**: 문장을 고정 길이 실수 배열로 바꾼 것. Labor AI 는 BGE-M3 dense 벡터, **1024차원**.
- **벡터 검색**: 질문 벡터와 "가까운" 조문 벡터를 찾는 것. 가까움은 거리 함수로 정의한다 (우리는 cosine distance, pgvector 연산자 `<=>`).
- **pgvector**: PostgreSQL 확장. `vector(n)` 타입, 거리 연산자, 근사 최근접 인덱스(HNSW, IVFFlat)를 추가한다. 현재 DB 의 pgvector 는 1.0.0 (`docs/evaluation/env_baseline_2026-12-12.md`).

일반 관계형 인덱스(B-tree)는 "값이 같다/크다"에 답한다. 벡터 인덱스는 "**이것과 가장 비슷한 k 개**"에 답한다. 질문 종류가 다르다.

## 2. 왜 별도 벡터 DB 가 아니라 pgvector 인가

법령 RAG 의 검색은 **의미 유사도 + 정확한 조건**이 항상 같이 붙는다.

```sql
-- ARCHITECTURE §3.1 검색 SQL (요약)
... (e.vector <=> :query_vec) AS distance
FROM chunk c
JOIN document_version v ON v.id = c.version_id
JOIN chunk_embedding ce ON ce.chunk_id = c.id AND ce.active
JOIN embedding e        ON e.id = ce.embedding_id
WHERE v.effective_date <= :as_of AND (v.end_date IS NULL OR v.end_date > :as_of)
  AND v.index_state = 'ready'
ORDER BY distance LIMIT :k
```

- 시점 필터(`as_of`), 활성 모델 필터(`active`), 색인 완료 필터(`ready`)는 **관계형 조건**이다. 벡터 DB 를 따로 두면 이 메타데이터를 양쪽에 복제하고 동기화해야 한다.
- 한 DB 이면 **트랜잭션 하나**로 "새 버전 저장 + 임베딩 활성화"가 원자적으로 된다 (MF-03 모델 교체 flip).
- 로컬 단일 사용자·MVP 규모 → 운영할 시스템 수를 줄이는 쪽이 낫다 (CLAUDE.md §3-4 MVP 최소화).

대가: 대규모·고QPS 전용 벡터 DB 의 기능(분산, 고급 필터 인덱스)은 포기한다. 규모 판단은 Phase 6 실측 이후에 한다. 지금 수치로 주장하지 않는다.

## 3. 내부 동작 원리 (Phase 1 코드 기준)

### 3.1 벡터 컬럼과 차원 고정
```sql
CREATE TABLE embedding (
  id BIGSERIAL PRIMARY KEY,
  model_version TEXT NOT NULL,
  dim INTEGER NOT NULL CHECK (dim = 1024),
  vector vector(1024) NOT NULL, ...
);
```
```python
# src/labor_ai/db/models.py
vector: Mapped[list[float]] = mapped_column(Vector(1024), nullable=False)
```
`vector(1024)` 는 차원이 다른 벡터의 insert 를 타입 수준에서 거부한다. 다른 모델(예: 768차원)을 실수로 섞으면 쓰기 단계에서 실패한다.

### 3.2 HNSW 인덱스
```sql
CREATE INDEX chunk_embedding_cos_idx ON embedding USING hnsw (vector vector_cosine_ops);
```
- **HNSW (Hierarchical Navigable Small World)**: 벡터들을 여러 층의 그래프로 연결해 두고, 위층(드문드문)에서 대략 위치를 찾은 뒤 아래층(촘촘)으로 내려가며 이웃을 탐색한다. 전수 비교 대신 그래프를 따라가므로 빠르지만 **근사**다. 정답 이웃을 놓칠 수 있다.
- **operator class 가 거리 함수를 결정한다.** `vector_cosine_ops` 로 만든 인덱스는 `<=>` (cosine distance) 정렬에만 쓰인다. 쿼리에서 `<->` (L2) 를 쓰면 이 인덱스를 못 탄다. 인덱스 정의와 쿼리 연산자를 짝맞추는 것이 핵심이고, 테스트 `test_vector_index_is_hnsw_cosine` 가 이를 고정한다.
- HNSW vs IVFFlat 비교와 파라미터 튜닝은 Phase 4 학습 노트(`hnsw_vs_ivfflat.md`) 범위다.

### 3.3 임베딩 모델 교체를 위한 링킹 테이블 (MF-03)
```sql
CREATE TABLE chunk_embedding (
  chunk_id BIGINT REFERENCES chunk(id),
  embedding_id BIGINT REFERENCES embedding(id),
  model_version TEXT NOT NULL,
  active BOOLEAN NOT NULL DEFAULT false,
  PRIMARY KEY (chunk_id, model_version)
);
CREATE UNIQUE INDEX one_active_per_chunk ON chunk_embedding(chunk_id) WHERE active;
```
- `chunk.embedding_id` 같은 1:1 컬럼을 두면 모델을 바꿀 때 덮어써야 해서 **교체 도중 검색이 깨진다**.
- 링킹 테이블이면 새 모델 벡터를 `active=false` 로 미리 다 채운 뒤(백필), 한 트랜잭션에서 active 를 뒤집는다. 롤백도 다시 뒤집기만 하면 된다.
- **partial unique index** `WHERE active` — 활성 행에만 유일성을 건다. "chunk 당 활성 임베딩은 최대 하나"를 DB 가 보장한다 (`test_only_one_active_embedding_per_chunk`).
- trigger `enforce_chunk_embedding_model_version` — 링크의 `model_version` 이 실제 embedding 의 `model_version` 과 다르면 예외. 라벨과 실물이 어긋나는 것을 막는다.

## 4. 기존 백엔드 기술과의 차이

| 관계형 (B-tree) | 벡터 (HNSW) |
|---|---|
| 정확 일치·범위 | 근사 최근접 |
| 결과가 결정적, 항상 정답 | 근사 — 정답을 놓칠 수 있음 (recall 개념) |
| `WHERE` 로 줄이고 인덱스로 찾음 | 인덱스로 후보를 찾은 뒤 `WHERE` 필터가 붙으면 **결과가 k 개보다 적어질 수 있음** |
| 인덱스가 쿼리 연산자와 무관하게 대체로 쓰임 | **operator class ↔ 쿼리 연산자** 짝이 맞아야 인덱스 사용 |
| 정답 검증 = 기대값 비교 | 품질 검증 = 골든셋 기반 recall@k 측정 (Phase 6) |

세 번째 줄은 Phase 4 에서 반드시 다룰 주제다. 우리 검색은 `as_of`·`active`·`ready` 필터를 JOIN 뒤에 건다. pgvector 문서의 filtering 절을 확인하고 실측으로 판단할 예정이다 (Phase 1 리뷰 §4, [pgvector README — Filtering](https://github.com/pgvector/pgvector#filtering)).

## 5. 실제 코드 흐름 (Phase 1 범위)

```
alembic upgrade head  (migrations/versions/0001_initial.py)
  ├ CREATE EXTENSION vector, btree_gist
  ├ embedding(vector(1024))        ← 벡터 실물
  ├ chunk_embedding(PK chunk_id+model_version, active)
  │   ├ one_active_per_chunk (partial unique)
  │   └ trg_chunk_embedding_model_version (trigger)
  └ chunk_embedding_cos_idx (HNSW, vector_cosine_ops) on embedding

Phase 3 (예정): chunk 생성 → BGE-M3 → embedding INSERT → chunk_embedding(active=false) → flip
Phase 4 (예정): 질문 임베딩 → 위 검색 SQL → distance 를 similarity = 1 - distance 로 변환해 외부 노출 (MF-07)
```

## 6. 예상 면접 질문

**Q. 왜 Pinecone/Qdrant 같은 전용 벡터 DB 를 안 썼나요?**
A. 법령 검색은 시행일·활성 모델 같은 관계형 조건이 항상 같이 붙습니다. pgvector 를 쓰면 메타데이터를 한 곳에 두고 SQL JOIN 과 트랜잭션으로 정합성을 지킬 수 있습니다. 로컬 MVP 규모에서는 운영 대상을 줄이는 이점이 더 크다고 봤고, 규모 한계는 평가 단계에서 실측으로 판단합니다.

**Q. HNSW 인덱스를 만들 때 무엇을 주의했나요?**
A. operator class 와 쿼리 연산자의 짝입니다. `vector_cosine_ops` 로 만들었으면 쿼리도 `<=>` 로 정렬해야 인덱스를 탑니다. 이걸 테스트로 고정했습니다.

**Q. 임베딩 모델을 바꾸면 어떻게 하나요?**
A. `chunk_embedding` 링킹 테이블에 새 모델 벡터를 비활성으로 백필하고, 한 트랜잭션에서 활성 플래그를 뒤집습니다. partial unique index 로 chunk 당 활성 임베딩이 하나임을 DB 가 보장하고, 질의 임베더의 모델 버전이 활성 색인과 다르면 런타임에 거부합니다.

**Q. 벡터 검색에 WHERE 조건을 붙이면 생기는 문제는?**
A. 근사 인덱스는 후보를 먼저 뽑고 그 뒤에 필터가 적용될 수 있어서, 필터가 강하면 k 개보다 적게 나올 수 있습니다. 필터 선택도에 따라 탐색 범위를 넓히거나 다른 전략을 써야 하고, 저는 이걸 골든셋 recall 로 측정해서 결정하도록 계획했습니다.

**Q. cosine distance 와 similarity 를 왜 구분했나요?**
A. pgvector `<=>` 는 거리라 작을수록 가깝습니다. API 사용자에게는 클수록 좋은 similarity(1 - distance) 가 직관적이라 내부와 외부 표현을 분리했습니다. 임계치 숫자는 측정 전에 정하지 않았습니다.
