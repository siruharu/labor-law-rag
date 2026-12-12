---
type: evaluation
category: environment_baseline
date: 2026-12-12
measured_by: user (manual)
status: verified
---

# 환경 베이스라인 측정값 — 2026-12-12

## 1. 하드웨어·OS

| 항목 | 값 |
|---|---|
| OS | Windows + WSL2 |
| RAM | 32 GB |
| GPU | NVIDIA GTX 1660 SUPER (**VRAM 6144 MiB**) |
| NVIDIA Driver | 572.83 |
| CUDA (드라이버 지원) | 12.8 |

## 2. Ollama 런타임

| 항목 | 값 |
|---|---|
| Ollama 버전 | **0.40.22** |
| 실행 방식 | `ollama serve` (systemd 미사용, 호스트 직접 실행) |
| API endpoint | `http://127.0.0.1:11434` |
| 네트워크 배치 | WSL2 호스트, Docker 밖. 컨테이너→Ollama 접근은 **별도 검증 TODO** |

## 3. 적재된 모델

| 역할 | Ollama 태그 |
|---|---|
| Generation | **`qwen3:4b-instruct`** |
| Embedding | **`bge-m3`** |

> **의미**: BGE-M3 임베딩도 **Ollama HTTP** 로 호출되는 구조. Python 측의 `FlagEmbedding` / `sentence-transformers` 의존성 **불필요**. Embedder 는 `/api/embeddings` HTTP 클라이언트로 단순화된다 (ARCHITECTURE 반영).

## 4. 생성 성능 측정 — 단발 요청 기준

| 항목 | 값 |
|---|---|
| num_ctx | **4096** |
| 출력 토큰 수 | 202 |
| 전체 추론 시간 | **3.23 s** |
| 측정 속도 | **67.36 tok/s** |
| GPU 메모리 피크 | **4130 / 6144 MiB** (약 67%) |

## 5. 설계 결정에 미치는 영향

### 5.1 GPU 순차 처리 — 강제 (NFR-GPU-01 재확정)
생성 단독으로 4.1 GB 가 점유되므로 BGE-M3 와 **동시 적재는 OOM 위험**. MVP 는 **임베딩과 생성을 순차** 로 처리 (asyncio.Lock). Codex Review §3.3 요구사항과 정렬.

### 5.2 LLM 컨텍스트 예산 — `LLM_NUM_CTX = 4096`
ARCHITECTURE §11 의 불변식 재계산:

```
reserve(system prompt) + top_k * chunk_tokens + max_output ≤ num_ctx
512 + k * chunk_tokens + 1024 ≤ 4096
k * chunk_tokens ≤ 2560
```

조합 예:
| k | chunk_tokens 상한 |
|---|---|
| 5 | ~ 512 |
| 8 | ~ 320 |
| 10 | ~ 256 |

**MVP 초기값**: `k=5`, `CHUNK_INPUT_MAX_TOKENS=512`, `CHUNK_SPLIT_THRESHOLD=400`. Phase 4/5 에서 측정 후 재튜닝.

### 5.3 "thinking" 모드
`qwen3:4b-instruct` 변형은 reasoning 블록이 기본 off 로 설계된 instruct-tuned 모델. MVP 는 이 전제를 그대로 쓰고, `/think` 토글은 Phase 7 이후 선택 사항으로 둔다.

### 5.4 Embedder 단순화
`Embedder` 는 `POST /api/embeddings {model:"bge-m3", prompt:...}` HTTP 호출로 구현. Python-side 모델 로더 제거 → Phase 0 pyproject 의존성에서 `FlagEmbedding/sentence-transformers` 삭제.

## 6. 아직 검증되지 않은 항목

- [ ] **동시 요청** 하에서의 성능·VRAM 피크·OOM 여부
- [ ] **긴 입력** (num_ctx 근접) 시의 tok/s·지연
- [ ] Ollama `bge-m3` 응답 벡터가 **L2 정규화**되어 반환되는지 (아니면 클라이언트에서 정규화 필요)
- [ ] Ollama `bge-m3` 가 노출하는 임베딩 **차원 수** — 1024 로 보이지만 `/api/embeddings` 실 응답 확인
- [ ] **Docker 컨테이너 → 호스트 Ollama** 접근 (host.docker.internal / host-gateway) 동작
- [ ] `num_ctx` 를 8192 / 16384 로 올릴 때의 VRAM 피크 — 현재 4096 기준으로 1 GB 여유만 있음
- [ ] 임베딩 호출과 생성 호출의 **순차 lock** 하에서의 end-to-end 지연 (Phase 5 측정)

## 7. 관련 문서 반영

- `docs/analysis/02_embedding_vectordb.md` — BGE-M3 Ollama 경로 전환
- `docs/analysis/03_local_llm.md` — qwen3:4b-instruct, Ollama 0.40.22, 측정 수치 인용
- `docs/ARCHITECTURE.md` §2 Embedder, §6 Provider, §11 Config, §12 GPU 동시성
- `docs/plan/01_phase0_env_contract.md` — pyproject 의존성 수정
- `docs/plan/04_phase3_index_build.md` — Embedder HTTP 전환
- `docs/plan/07_phase6_eval.md` — 결과 경로 `docs/evaluation/`
- `docs/REQUIREMENTS.md` §6 — 산출물 경로 일치


## DB 컨테이너 검증 (Phase 0 이월 항목, 2026-12-12 Claude 확인)

| 항목 | 결과 |
|---|---|
| Docker | 서버 29.10.1 (WSL2) |
| `make up` | 통과 — `labor-ai-db-1` Running, healthcheck `healthy`, `127.0.0.1:5432` 바인딩 |
| `pg_isready -U labor_ai -d labor_ai` | `accepting connections` |
| PostgreSQL | 16.16 (Debian 16.16-1.pgdg13+1) |
| pgvector (`pg_available_extensions.default_version`) | **1.0.0** — 기술 스택 확정값과 일치 |
| 이미지 | `pgvector/pgvector:pg16`, id `sha256:e6d8e5e37ceb…`, 생성 2026-12-08 |

> 리뷰 의견 (Codex 대상): `pg16` 태그는 움직이는 태그다. 재현성을 위해 compose 에서 pgvector 버전이 박힌 태그나 digest 로 고정할 것을 권고한다.
