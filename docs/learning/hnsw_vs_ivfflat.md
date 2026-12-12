---
phase: 4
topic: 벡터 인덱스 — HNSW vs IVFFlat, 그리고 필터 결합
commits: Phase 4 (retrieve/pgvector.py, tests/retrieve/**)
sources:
  - https://github.com/pgvector/pgvector (README, v1.0.0 설치 안내 기준, 2026-12-12 확인)
---

# HNSW vs IVFFlat — 그리고 "WHERE 를 붙이면 결과가 줄어드는" 문제

## 1. 기본 개념

벡터 검색은 "질의 벡터와 가장 가까운 k 개" 를 찾는 문제다. 정확하게 하려면 모든 행과 거리를 계산해야 한다 (= 순차 스캔, exact). 행이 많아지면 느려지므로 **근사(approximate) 인덱스** 로 "거의 맞는 k 개" 를 빠르게 찾는다.

pgvector 가 제공하는 두 근사 인덱스 (README 원문 요약):

| | HNSW | IVFFlat |
|---|---|---|
| 구조 | "multilayer graph" — 가까운 벡터끼리 간선으로 연결된 다층 그래프 | 벡터를 여러 `lists`(군집)로 나누고, 질의와 가까운 일부 list 만 탐색 |
| 학습 단계 | 없음 → **빈 테이블에도 생성 가능** | 있음 → "Create the index *after* the table has some data" |
| 빌드 파라미터 | `m` (층당 최대 연결 수, 기본 16), `ef_construction` (빌드 후보 리스트, 기본 64) | `lists` (권장: 100만 행까지 `rows/1000`) |
| 검색 파라미터 | `hnsw.ef_search` (기본 40, 클수록 recall↑ 속도↓) | `ivfflat.probes` (기본 `sqrt(lists)`) |
| 트레이드오프 | speed-recall 우수, 빌드 느리고 메모리 많이 씀 | 빌드 빠르고 메모리 적음, 질의 성능은 낮음 |

## 2. 이 프로젝트가 HNSW 를 쓰는 이유

1. **데이터가 조금씩 들어온다.** 법령을 하나씩 수집·색인한다. IVFFlat 은 "데이터가 있은 뒤" 만들어야 하고, 군집이 초기 데이터에 맞춰지므로 데이터 분포가 바뀌면 재생성이 필요하다. HNSW 는 학습 단계가 없어 빈 테이블에서 시작해도 된다.
2. **데이터 규모가 작다.** MVP 4개 법령 수천 청크 수준이면 HNSW 의 메모리·빌드 비용이 문제가 되지 않는다.
3. 마이그레이션 `0001_initial.py`:
   ```sql
   CREATE INDEX ... ON embedding USING hnsw (vector vector_cosine_ops);
   ```
   `vector_cosine_ops` 는 이 인덱스가 `<=>` (cosine distance) 연산자로 정렬할 때 쓰인다는 뜻이다. **연산자와 ops class 가 안 맞으면 인덱스를 안 탄다** (`<->` 로 질의하면 이 인덱스는 무용).

## 3. 내부 동작 — 근사 인덱스 + WHERE 의 함정

우리 검색 SQL 은 "가까운 순서" 에 **필터** 가 붙는다:

```sql
... WHERE v.effective_date <= :as_of
      AND (v.end_date IS NULL OR v.end_date > :as_of)
      AND v.index_state = 'ready'
      AND ce.active AND ce.model_version = :mv
ORDER BY e.vector <=> :q
LIMIT :k;
```

HNSW 는 그래프를 따라가며 **가까운 후보를 `ef_search` 개 정도** 모은 뒤, Postgres 가 그 후보에 WHERE 를 적용한다. 후보 대부분이 다른 시행일 버전(예: v140 을 찾는데 v141 청크가 후보를 채움)이면 **필터 통과 후 k 개보다 적게** 남는다. README FAQ 의 "Why are there less results for a query after adding an HNSW index?" 가 이 현상이다.

우리 데이터는 이 함정이 특히 잘 생기는 모양이다: v140 과 v141 은 같은 법령의 연속 버전이라 **거의 같은 문장** 이 두 벌 있다. 질의와 가까운 후보가 두 버전에 반씩 나뉜다.

### pgvector 1.0.0 의 대응 — iterative index scan
- 필터 후 결과가 부족하면 인덱스를 **더 스캔** 하는 기능. README 는 "Before 1.0, enable iterative index scans" 라고 쓴다 — 1.0 부터는 켜는 작업이 필요 없다는 뜻으로 읽힌다.
- 실측 (2026-12-12, `SHOW`): `hnsw.ef_search=40`, `hnsw.iterative_scan=strict_order`, `hnsw.max_scan_tuples=20000`.
- `hnsw.max_scan_tuples` 는 "the max number of tuples to visit" (기본 20,000, 근사치, 초기 스캔에는 적용 안 됨). 이 상한을 넘으면 결과가 여전히 k 개보다 적을 수 있다.
- `strict_order` 의 정확한 의미는 README 에 명시돼 있지 않다 (확인 못 함). IVFFlat 쪽 `relaxed_order` 는 "결과가 거리순에서 약간 어긋날 수 있다" 고 설명돼 있어, `strict_order` 는 거리순을 지키는 쪽으로 추정된다.

### 그래서 테스트로 고정했다
Phase 4 통합 테스트는 **HNSW 를 강제한 상태에서** "적격 청크 ≥ k 이면 정확히 k 건" 을 검증한다:

```python
# tests/retrieve/test_pgvector.py (요지)
before = db_session.scalar(text("SHOW enable_seqscan"))
db_session.execute(text("SET LOCAL enable_seqscan = off"))   # 테스트 트랜잭션 안에서만
outcome = retriever.search(vec, date(2026, 12, 12), k=10)
assert len(outcome.results) == 10
assert {r.version_id for r in outcome.results} == {v140_id}
```

`SET LOCAL` 은 **현재 트랜잭션이 끝날 때까지** 유지된다. 테스트 fixture 는 트랜잭션을 롤백하므로 다른 테스트로 새지 않는다.

## 4. 리뷰에서 실제로 나온 실수 — 운영 코드에 플래너 강제

1차 구현은 `Retriever.search()` 안에서 매번 `SET LOCAL enable_seqscan = off` 를 실행했다 (리뷰 M1).

- 같은 트랜잭션의 **다른 쿼리 실행 계획까지** 바뀐다 (Phase 5 audit insert 등).
- 현재 규모(활성 563)에서 플래너는 **순차 스캔 = 정확 검색** 을 택한다. 강제로 HNSW 를 쓰게 하면 정확 검색을 근사 검색으로 바꾸는 것이라 품질 이득이 없다.
- 교훈: "테스트에서 근사 경로를 검증한다" 와 "운영에서 근사 경로를 강제한다" 는 다르다. **플래너가 고르게 두고, 데이터가 커졌을 때 생길 경로를 테스트가 미리 밟아 본다.**

## 5. 기존 백엔드 기술과의 차이

| | B-tree 인덱스 | HNSW |
|---|---|---|
| 결과 | 정확 (조건 만족 행 전부) | 근사 (가까운 것 "대부분") |
| WHERE 결합 | 인덱스 조건 그 자체 | 인덱스는 거리 순서만 담당, 필터는 사후 적용 → 결과 부족 가능 |
| 튜닝 대상 | 선택도·카디널리티 | `ef_search`, `m`, `max_scan_tuples` — recall 과 속도의 교환 |
| 검증 방법 | 결과가 맞는지 | **recall** (정확 검색 결과와 얼마나 겹치는지) — Phase 6 측정 대상 |

## 6. 코드 흐름 (Phase 4)

```
질의 텍스트 ─▶ OllamaBgeM3Embedder.embed()  (Phase 3, 1024-dim, L2 정규화)
            ─▶ Retriever.search(vec, as_of, k)
                 1) 활성 model_version 집합 == 질의 모델? 아니면 ModelVersionMismatchError
                 2) as_of 에 ready 버전 수 = 0 → status="no_eligible_versions"
                 3) 위 SQL (플래너가 seqscan/HNSW 선택)
                 4) similarity = 1 - distance, 임계치 필터 → "ok" | "below_threshold"
            ─▶ ContextPacker.pack()  (chunk_id 중복 제거, LLM 토큰 예산)
```

## 7. 예상 면접 질문

**Q1. HNSW 와 IVFFlat 중 무엇을 골랐고 왜?**
HNSW. 학습 단계가 없어 법령을 하나씩 추가해도 인덱스를 다시 만들 필요가 없고, pgvector 문서상 speed-recall 트레이드오프가 IVFFlat 보다 좋다. 대가는 빌드 시간과 메모리인데, MVP 규모에서는 문제가 안 된다.

**Q2. 벡터 검색에 WHERE 를 붙였더니 결과가 k 개보다 적게 나왔다. 왜인가?**
근사 인덱스는 거리 기준 후보를 일정 수(`ef_search`)만 모은 뒤 필터를 적용하기 때문이다. 후보 대부분이 필터에 걸리면 결과가 모자란다. pgvector 1.0 은 iterative scan 으로 더 스캔하지만 `max_scan_tuples` 상한이 있다. 이 프로젝트는 HNSW 를 강제한 통합 테스트로 "k 건 보장" 을 고정했다. 필터 조건이 매우 선택적이면 README 권장대로 partial index 나 파티셔닝, 또는 정확 검색이 대안이다.

**Q3. 인덱스를 만들었는데 EXPLAIN 에 안 나온다. 버그인가?**
아니다. 행 수가 적으면 플래너는 순차 스캔이 더 싸다고 판단한다. 이 프로젝트에서도 563 행에서는 seqscan 을 택했다. 강제로 인덱스를 쓰게 하는 건 테스트에서만 했다. 인덱스를 안 타는 다른 흔한 원인은 연산자와 ops class 불일치 (`<->` 질의에 `vector_cosine_ops` 인덱스).

**Q4. `ef_search` 를 올리면?**
후보를 더 많이 보므로 recall 이 오르고 느려진다. 값은 골든셋 recall 측정(Phase 6) 결과로 정해야 하고, 측정 없이 숫자를 고르지 않는다.
