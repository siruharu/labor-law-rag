---
type: analysis
topic: Embedding + Vector DB
created: 2026-12-12
status: draft
sources:
  - https://huggingface.co/BAAI/bge-m3
  - https://github.com/pgvector/pgvector
---

# 02. BGE-M3 + pgvector

> **핵심 질문** — GTX 1660 SUPER(6GB VRAM) 환경에서 한국어 법령 조문 임베딩과 벡터 검색을 재현 가능하게 구축할 수 있는가.

## 1. BGE-M3 (BAAI/bge-m3)

### 1.1 확인된 스펙 (Hugging Face 모델 카드, 2026-12-12)

| 항목 | 값 |
|---|---|
| 임베딩 차원 | **1024** |
| 최대 입력 길이 | **8192 토큰** |
| 지원 언어 | **100+ 언어** (model card 명시, 다국어 학습) |
| 지원 모드 | Dense / Sparse(Lexical) / Multi-Vector(ColBERT) |
| 권장 호출 패키지 | `FlagEmbedding` (공식) 또는 `sentence-transformers` (dense 전용) |
| FP16 옵션 | `use_fp16=True` 로 추론 가속 가능 (정확도 약간 trade-off) |

### 1.2 설치 명령 (공식)
```bash
pip install -U FlagEmbedding
# 또는 dense 전용 사용 시
pip install -U sentence-transformers
```

### 1.3 VRAM / 메모리 가이드
- 모델 카드는 **명시적 VRAM 수치를 제공하지 않는다.**
- 일반적으로 BGE-M3는 568M 파라미터 수준의 XLM-RoBERTa 기반 → FP16 적재 시 약 1.2–1.5GB 가중치 + 활성화.
- **GTX 1660 SUPER(6GB)에서 FP16 dense-only 추론은 구동 가능으로 추정하되, 실측 전까지는 숫자를 주장하지 않는다.**
- CPU fallback 도 지원되며, 배치 수백~수천 건 단위 색인에는 GPU 가속이 유의미하다.

### 1.4 MVP 사용 방침 — Ollama 경로로 변경 (2026-12-12 측정 반영)

사용자 환경에서 BGE-M3 는 **Ollama `bge-m3` 태그** 로 적재되어 있다 (`docs/evaluation/env_baseline_2026-12-12.md`). 따라서 **Python-side `FlagEmbedding`/`sentence-transformers` 의존성 제거**, Embedder 는 `POST /api/embeddings` HTTP 클라이언트로 구현.

- **Dense 모드만** 사용 (1024-dim). Sparse/ColBERT 는 Ollama `bge-m3` 가 노출하는 범위 밖으로 가정 → Phase 2 이후 선택.
- 조문 길이는 **Chunker 단계에서 token 제한** (`CHUNK_INPUT_MAX_TOKENS`) 으로 강제. Ollama `bge-m3` 가 내부적으로 truncation 을 조용히 수행할 수 있으므로, **클라이언트에서 토큰 수를 선 검증** (MF-08) 하고 상한 초과 시 명시 실패.
- **L2 정규화 여부는 Ollama 응답 확인 전까지 가정 금지.** `/api/embeddings` 실 응답 벡터의 norm 을 Phase 3 에서 측정, 비정규화 시 클라이언트에서 정규화 후 저장 (코사인 ↔ 내적 동치 유지).

## 2. pgvector

### 2.1 확인된 스펙 (GitHub README, 2026-12-12)

| 항목 | 값 |
|---|---|
| 최신 릴리스 | **v1.0.0** (2026-12-08 릴리스) |
| PostgreSQL 호환 | **15 이상** (PG16 포함) |
| 지원 인덱스 | **HNSW**, **IVFFlat** |
| `vector` 타입 최대 차원 | **2,000** |
| `halfvec` 최대 차원 | 4,000 |
| `bit` 최대 차원 | 64,000 |

### 2.2 거리 연산자

| 연산자 | 의미 |
|---|---|
| `<->` | L2 거리 (유클리드) |
| `<=>` | 코사인 거리 |
| `<#>` | 음의 내적 (negative inner product) |

### 2.3 인덱스 비교

- **HNSW** — 그래프 기반. **쿼리 지연 짧고 recall 높음.** 빌드 느리고 메모리 사용 큼. MVP 기본값.
- **IVFFlat** — 리스트 분할 기반. 빌드 빠르고 메모리 작음. 데이터 추가·삭제가 잦은 대규모 색인에 유리. 100k 조문 수준의 소규모에서는 HNSW 가 거의 항상 유리하다.

### 2.4 예시 DDL
```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE chunk (
    id            BIGSERIAL PRIMARY KEY,
    -- 관계 필드 (document_version.id 등) 생략. 전체 스키마는 ARCHITECTURE.md
    text          TEXT NOT NULL,
    embedding     vector(1024) NOT NULL
);

-- 코사인 거리 기준 HNSW
CREATE INDEX chunk_embedding_cos_idx
    ON chunk USING hnsw (embedding vector_cosine_ops);
```

### 2.5 설계상 의미

- **1024 차원은 v1.0.0 `vector` 상한 2000 이내** — 안전.
- 연산자를 `<=>` 로 고정하고, 임베딩 저장 시 L2 정규화 → 코사인 거리 = 1 − 내적 로 단순화.
- HNSW 는 **빌드가 느린 대신 쿼리가 빠르다.** 조문 수 ~10k–100k 범위의 MVP 에서는 빌드 비용도 수십 초~수 분 수준으로 수용 가능. 실측값은 Phase 4(임베딩·색인) 완료 후 docs/learning/ 에 기록.

## 3. MVP 선택 요약

| 결정 | 값 | 근거 |
|---|---|---|
| 임베딩 모델 | BGE-M3 (dense only) | 다국어·한국어 성능 공식 지원, 8K context 로 조문 그대로 임베딩 가능 |
| 벡터 차원 | 1024 | 모델 카드 명시 |
| 벡터 DB | pgvector v1.0.0 | PostgreSQL 통합, SQLAlchemy 재사용, 추가 서비스 불필요 |
| 인덱스 | HNSW (vector_cosine_ops) | 100k 수준에서 쿼리 지연 최소화 |
| 정규화 | `normalize_embeddings=True` | 코사인 = 내적 동치, 디버깅 단순화 |
| 디바이스 | GPU(FP16) 시도 → 실패 시 CPU fallback | 6GB VRAM 실측 전까지 성능 수치 주장하지 않음 |

## 4. 확인 못 한 것

- [ ] BGE-M3 FP16 실제 VRAM 점유 (실측 필요)
- [ ] 100k 조문 색인 시 HNSW 빌드 시간 (실측 필요)
- [ ] `ef_construction`, `m` 등 HNSW 파라미터의 recall vs latency 트레이드오프 (Phase 5 튜닝)
- [ ] 동일 쿼리에 대해 dense-only vs hybrid(sparse) 의 recall 격차 (Phase 2 측정)

## 5. 출처

- [BAAI/bge-m3 Model Card](https://huggingface.co/BAAI/bge-m3)
- [pgvector README](https://github.com/pgvector/pgvector)
- [pgvector 릴리스 (v1.0.0, 2026-12-08)](https://github.com/pgvector/pgvector/tags)
