# Labor AI — ARCHITECTURE

> 상태: **Draft v0 (2026-12-12)**. Pre-Implementation. 모든 수치 주장은 금지, 구조·인터페이스·책임 경계를 정의한다.

## 1. 한 눈에 보기

```
┌───────────────────────────────────────────────────────────────┐
│                        FastAPI (단일 프로세스)                   │
│                                                               │
│   /query ─▶ QueryService ─▶ Retriever ─▶ Prompter ─▶ LLM     │
│                                │                       │      │
│                                ▼                       ▼      │
│                          Pgvector Search         LLMProvider   │
│                                                 ┌─────────────┐│
│                                                 │ Ollama HTTP ││
│   /ingest ─▶ IngestService ─▶ Adapter ─▶ Parser │ Claude API  ││
│                                   │             └─────────────┘│
│                                   ▼                           │
│                              Normalizer ─▶ Chunker ─▶ Embedder│
│                                                            │  │
└────────────────────────────────────────────────────────────┼──┘
                                                             ▼
                              ┌──────────────────────────────────┐
                              │ PostgreSQL 16 + pgvector v1.0.0  │
                              └──────────────────────────────────┘

                      ┌────────────────────┐
                      │ Ollama (host 서비스)│  ← 호스트에서 직접 실행
                      │  qwen3:4b          │     (Compose 밖)
                      └────────────────────┘

                      ┌────────────────────┐
                      │ law.go.kr DRF API  │  ← 외부 공식 출처
                      └────────────────────┘
```

**원칙**: 단일 FastAPI 프로세스에서 시작한다. 큐·워커 분리는 수집 처리량이 MVP 의 "4 개 법령" 을 넘어설 때 결정한다 (Codex Review §4.2 반영).

## 2. 컴포넌트

| 컴포넌트 | 모듈 경로 (초안) | 책임 |
|---|---|---|
| **IngestService** | `src/labor_ai/ingest/service.py` | 수집 작업 오케스트레이션, 상태 기록 |
| **LawGoKrAdapter** | `src/labor_ai/ingest/adapters/lawgokr.py` | DRF API 호출, 원문·메타 수신 |
| **LawParser** | `src/labor_ai/ingest/parser.py` | XML/JSON → 조문 트리 파싱 |
| **Normalizer** | `src/labor_ai/ingest/normalizer.py` | 원문 문자 보존 + 공백만 정규화 (`\s+`→한 칸, strip). **NFKC 등 호환 정규화 금지** — `①`→`1`, `ㆍ`→`ᆞ`, `㎡`→`m2` 로 법령 문자가 바뀌어 인용 검증(발췌 ⊂ chunk.text)과 법령명 일치가 깨진다 (Phase 2 리뷰 M3). 해시 계산 |
| **Chunker** | `src/labor_ai/ingest/chunker.py` | 조문 단위 (+ 긴 조문 서브분할) |
| **Embedder** | `src/labor_ai/embedding/ollama_bge_m3.py` | **Ollama `POST /api/embed` HTTP 클라이언트** (model=`bge-m3`, `input` 은 배열 배치 가능). **반드시 `truncate=false`** — 기본값 `true` 는 컨텍스트 초과 입력을 오류 없이 자른다 ([Ollama API: embed](https://docs.ollama.com/api/embed), 2026-12-12 확인). `/api/embeddings` 는 구 엔드포인트라 쓰지 않는다. 응답 `prompt_eval_count` 를 로컬 tokenizer 토큰 수와 대조. 정규화 여부·차원은 문서에 없음 → 응답 벡터 norm·차원 측정 후 비정규화시 클라이언트 정규화 |
| **Repository** | `src/labor_ai/db/repo.py` | SQLAlchemy 접근 레이어 |
| **Retriever** | `src/labor_ai/retrieve/pgvector.py` | 메타 필터 + top-k 벡터 검색 |
| **Prompter** | `src/labor_ai/generate/prompter.py` | context 패킹 + system/user 메시지 구성 |
| **LLMProvider** (interface) | `src/labor_ai/generate/provider.py` | `generate(messages) -> Reply`, `external: bool` |
| **OllamaProvider** | `src/labor_ai/generate/providers/ollama.py` | `/api/chat` 호출 |
| **ClaudeProvider** | `src/labor_ai/generate/providers/claude.py` | Anthropic SDK 호출 (선택적) |
| **CitationVerifier** | `src/labor_ai/generate/citation.py` | 정규식 추출 + 교집합 검증 |
| **QueryService** | `src/labor_ai/query/service.py` | retrieve → prompt → generate → verify → audit |
| **AuditLogger** | `src/labor_ai/audit/logger.py` | `answer_audit` 저장 |
| **API routes** | `src/labor_ai/api/routes.py` | `/health`, `/query`, `/ingest`, `/ingest/{id}` |
| **Settings** | `src/labor_ai/core/config.py` | `APP_*` 환경변수 (Pydantic Settings) |

**경계 원칙**
- `IngestService` ↔ `Adapter` ↔ `Parser` 는 각각 **인터페이스 1 개씩** 의 좁은 책임.
- `LLMProvider` 는 **ABC**. MVP 는 Ollama, 대안은 Claude. OpenAI 호환 게이트웨이 추가는 Ollama 어댑터로 흡수.
- 수집·검색·생성 서비스는 모두 `Repository` 를 통해서만 DB 접근 (테스트 격리).

## 3. 데이터 모델 (DB)

SQLAlchemy ORM + Alembic 마이그레이션. 아래는 설계, 확정은 Phase 1 의 Codex 구현 PR.

### 3.1 테이블

#### `source`
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| name | text | `"국가법령정보센터"` |
| base_url | text | `https://www.law.go.kr/DRF/` |
| license | text | 수집 당시 확인한 라이선스 문구 |
| created_at | timestamptz | |

#### `legal_document`
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| source_id | bigint FK → source | |
| law_id | text | 공식 **법령ID** (예: 근로기준법 `"001872"`). MST 아님 — MST 는 공포 단위라 버전 쪽에 둔다 (analysis/01 §1.4.2) |
| law_name_kr | text | |
| department | text | 소관부처 |
| unique(source_id, law_id) | | |

#### `document_version`
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| document_id | bigint FK → legal_document | |
| mst | text | NOT NULL — 공식 `법령일련번호`. **한 MST 가 여러 시행일 버전에 걸칠 수 있어 UNIQUE 아님** (analysis/01 §1.4.2). 본문 재조회 키 = `(mst, 시행일)` |
| 공포일 | date | NOT NULL |
| 시행일 | date | NOT NULL — **inclusive lower bound** |
| 종료일 | date | NULL 허용 (현행이면 NULL) — **exclusive upper bound** (MF-04) |
| source_url | text | 본문 원문 URL — **`OC` 파라미터 제거 후 저장** (API 가 `법령상세링크` 에 요청자 OC 를 포함해 돌려줌) |
| raw_source_hash | text | sha256 of **원문** (received bytes) — NOT NULL |
| norm_source_hash | text | sha256 of **정규화 후** 본문 — NOT NULL (MF-04 raw↔normalized 구분) |
| fetched_at | timestamptz | |
| index_state | text | `pending | parsing | chunking | embedding | ready | failed` (MF-05/09) |
| **constraints** | | `시행일 >= 공포일`; `종료일 IS NULL OR 종료일 > 시행일` (같으면 `[시행일, 시행일)` 빈 구간이 되어 검색에도, exclusion 검사에도 안 걸림 — Phase 1 리뷰 R4); `unique(document_id, 시행일)`; `unique(document_id, 시행일, raw_source_hash)` (재수집 idempotency, MF-04); `CHECK index_state IN (...)` |
| **exclusion** | | `EXCLUDE USING gist (document_id WITH =, daterange(시행일, COALESCE(종료일,'infinity'::date), '[)') WITH &&)` — 시행 구간 겹침 금지 (MF-04) |

> **종료일 semantics (MF-04 확정)**: 반개구간 `[시행일, 종료일)`. 검색 SQL 은 `시행일 <= :as_of AND (종료일 IS NULL OR 종료일 > :as_of)` 로 일관.
>
> **종료일 산출 (2026-12-12 PoC 반영)**: API 는 종료일을 주지 않는다. `eflaw` 연혁 목록에서 같은 법령ID 의 **다음 시행일자** 를 종료일로 쓴다. 마지막 버전(현행 또는 최신 시행예정)은 `NULL`. 새 버전 수집 시 직전 버전의 종료일을 같은 트랜잭션에서 갱신한다 (exclusion constraint 와 충돌하지 않도록 순서: 직전 종료일 갱신 → 새 버전 insert).

#### `provision`
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| version_id | bigint FK → document_version | |
| article_no | text | `"60"`, `"60-2"` (조문의 번호) |
| paragraph_no | text | NULL 허용 (항 구분) |
| title | text | 조문 제목 (있을 때) |
| text | text | 원문 (해당 범위) |
| `UNIQUE NULLS NOT DISTINCT (version_id, article_no, paragraph_no)` | | PG15+ 구문. 일반 UNIQUE 는 NULL 끼리 서로 다르다고 보므로 `paragraph_no IS NULL` 인 같은 조문이 중복 삽입된다 (Phase 1 리뷰 R1, [PostgreSQL 16 CREATE TABLE](https://www.postgresql.org/docs/16/sql-createtable.html)) |

#### `chunk`
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| provision_id | bigint FK → provision | |
| version_id | bigint FK → document_version | **denormalized but constrained** — trigger/check 로 `version_id = provision.version_id` 강제 (MF-04) |
| text | text | 임베딩 대상 (헤더 prefix 포함) |
| token_count | int | BGE-M3 tokenizer 기준 (MF-08) |

> **MF-03 변경**: 과거 설계의 `chunk.embedding_id` 1:1 FK 를 **제거**하고 아래 `chunk_embedding` 링킹 테이블로 대체한다.

#### `embedding`
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| model_version | text | 예: `BAAI/bge-m3@r0ff38af` — tokenizer revision 포함 |
| dim | int | 1024 |
| vector | vector(1024) | pgvector |
| created_at | timestamptz | |

#### `chunk_embedding` (MF-03 신규)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| chunk_id | bigint FK → chunk | |
| embedding_id | bigint FK → embedding | |
| model_version | text | embedding.model_version 와 일치 |
| active | boolean | 하나의 (chunk_id, model_version) 조합 당 한 행 |
| created_at | timestamptz | |
| **PK** | | `(chunk_id, model_version)` |
| **constraint** | | `CREATE UNIQUE INDEX one_active_per_chunk ON chunk_embedding(chunk_id) WHERE active`  — chunk 당 활성 임베딩 **정확히 하나** |

**모델 교체 절차 (MF-03 원자적 전환)**
1. 신규 model_version 으로 모든 chunk 에 대해 `chunk_embedding(..., active=false)` 삽입 (오프라인 백필, 긴 시간 허용).
2. 백필 완료 후 단일 트랜잭션:
   ```sql
   UPDATE chunk_embedding SET active = false WHERE model_version = :old;
   UPDATE chunk_embedding SET active = true  WHERE model_version = :new;
   ```
3. 애플리케이션은 시작 시·요청 시 `active_model_version` 을 메타로 읽어 **질의 임베더 모델과 색인 모델이 일치하는지 런타임 검증**한다 (MF-03 요구).
4. 롤백은 `active` 플립만으로 가능 (고아 임베딩은 재현성을 위해 **삭제하지 않음**).

```sql
-- 코사인 인덱스는 embedding 테이블에
CREATE INDEX chunk_embedding_cos_idx
    ON embedding USING hnsw (vector vector_cosine_ops);
```

검색 SQL (MF-03/04/06 반영):
```sql
SELECT c.id AS chunk_id, v.id AS version_id,
       d.law_name_kr, p.article_no, p.paragraph_no,
       v.effective_date, v.end_date, v.source_url,
       (e.vector <=> :query_vec) AS distance
FROM chunk c
JOIN provision p          ON p.id = c.provision_id
JOIN document_version v   ON v.id = c.version_id
JOIN legal_document d     ON d.id = v.document_id
JOIN chunk_embedding ce   ON ce.chunk_id = c.id AND ce.active
JOIN embedding e          ON e.id = ce.embedding_id
WHERE v.effective_date <= :as_of
  AND (v.end_date IS NULL OR v.end_date > :as_of)
  AND v.index_state = 'ready'
  AND ce.model_version = :active_model_version
ORDER BY e.vector <=> :query_vec
LIMIT :k;

> 컬럼명은 실제 스키마(migrations 0001) 기준 `effective_date`/`end_date` (2026-12-12 정정 — 문서의 한글 컬럼명은 개념 표기).
>
> **HNSW + 필터 실측 (2026-12-12, pgvector 1.0.0)**: 세션 기본값 `hnsw.ef_search=40`, `hnsw.iterative_scan=strict_order`, `hnsw.max_scan_tuples=20000` (`SHOW` 결과). 현재 데이터(활성 563)에서 플래너는 HNSW 대신 순차 스캔(정확 검색)을 택했고, `enable_seqscan=off` 로 HNSW 를 강제해도 as_of 별 10건이 동일하게 반환됐다. 데이터가 늘면 플래너가 HNSW 를 택하므로 "적격 청크 ≥ k 이면 정확히 k 건" 을 **HNSW 강제 상태에서** 테스트로 고정한다. iterative scan 의 정확한 의미는 pgvector 문서로 재확인 필요 (확인 못 함).
```

#### `ingestion_job` (MF-05 재정의)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| kind | text | `raw_ingest | index_build | reindex` — MF-09 분리 |
| target | jsonb | `{"law_name": "..."} or {"law_id": "..."} or {"version_id": N}` |
| status | text | `pending | running | done | failed | retrying | orphaned` — CHECK constraint |
| step | text | 현재 단계 (`fetch | parse | upsert_doc | chunk | embed | activate`) — 단계별 재개 지점 (MF-05) |
| attempt | int | 재시도 카운트 (default 0) |
| lease_until | timestamptz | 실행자 heartbeat (MF-05 orphan 복구용) |
| idempotency_key | text | `hash(kind, target)` — UNIQUE 로 **동일 법령 동시 job 방지** |
| requested_by | text | 로컬 요청 식별자 (단일 사용자 전제라도 로그용) |
| started_at / ended_at / updated_at | timestamptz | |
| counts | jsonb | `{fetched, parsed, chunks, embeddings, errors}` |
| error | text | NULL |
| **constraints** | | `UNIQUE(idempotency_key) WHERE status IN ('pending','running','retrying')` — 활성 job 유일성 (MF-05) |

**상태 전이 (MF-05)**
```
pending → running → done
              ↓
            failed → retrying → running (attempt++)
              ↓
          orphaned (재시작 복구 시 lease 만료 감지)
```
- `pending → running`: lease 획득.
- `running → done`: 모든 step 완료.
- 어느 단계에서든 예외 → `failed`, `error` 기록. retry 는 **같은 job id 로 `retrying` 상태** 로 전환 후 마지막 성공 step 다음부터 재개.
- 프로세스 재시작 시작업 시: `running && lease_until < now()` 인 행을 `orphaned` 로 표시 (수동 retry 대상). 자동 재개 없음 (MVP).

#### `answer_audit` (MF-06, §3.5 반영)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | bigserial PK | |
| request_id | text | |
| question | text | |
| as_of | date | |
| provider | text | `ollama|claude` — CHECK constraint |
| llm_model_version | text | 생성 모델 (`qwen3:4b` 등) |
| embedder_model_version | text | 질의 임베더 model_version (활성 색인과 일치 검증 포함) |
| prompt_hash | text | system prompt revision |
| citation_verifier_version | text | 검증 로직 변경 추적 |
| retrieval_params | jsonb | `{k, distance_threshold, filters}` (MF-07 명시) |
| retrieved_refs | jsonb | `[{chunk_id, version_id, article_no, distance, source_url}, ...]` — 당시 결과 snapshot (MF-06) |
| citations_resolved | jsonb | 검증기가 해석한 citation 배열. `grounding_failed`의 외부 응답 citations는 빈 배열이지만 audit 진단값은 보존 |
| answer | text | |
| grounding_ok | boolean | |
| generation_attempts | integer | 실제 LLM 호출 횟수: 생성 없음 0, 최초 생성 1, 재생성 포함 2 |
| failed_generations | jsonb | 검증 실패 생성 원문·시도 번호·검증 결과. 원문 길이 상한과 audit 보존 정책 적용 |
| external_llm_used | boolean | `true` 면 외부 provider 로 프롬프트가 실제 전송됨 (opt-in 통과 + 생성 호출 1회 이상, §6, NFR-PRI-01) |
| created_at | timestamptz | |

### 3.2 불변식 요약
- 하나의 chunk ↔ 정확히 하나의 embedding (1:1).
- 임베딩 모델 교체는 **새 model_version 으로 신규 embedding 행 추가 → chunk.embedding_id swap** 의 트랜잭션.
- `(document_id, 시행일)` 유니크 → 동일 시행일 중복 저장 방지.
- `source_hash` 로 재수집 idempotency.

## 4. 수집 파이프라인 (MF-05 / MF-09 재정의)

### 4.1 두 종류의 job (MF-09 결론)

| job.kind | 책임 | 완료 정의 (`status=done`) | 담당 Phase |
|---|---|---|---|
| `raw_ingest` | 공식 API 호출 → `document_version` + `provision` 저장 | 원문·조문 구조 저장 완료, `index_state='pending'` | Phase 2 |
| `index_build` | 지정 `version_id` 를 `chunk` + `embedding` + `chunk_embedding(active)` 까지 | `index_state='ready'` 전환 | Phase 3 |
| `reindex` | 기존 `ready` 버전에 **새 임베딩 모델** 적용 (MF-03) | 모든 chunk 에 새 model_version 임베딩 + swap | Phase 3 이후 |

사용자 응답에서 "**검색 가능**" 이란 `index_state='ready'` 를 의미한다. `POST /query` 는 `ready` 가 아닌 version 을 자동 제외한다.

### 4.2 `raw_ingest` 흐름 (Phase 2)

```
POST /ingest {law_name: "근로기준법"}  또는  CLI: labor-ai ingest law 근로기준법
  ↓ create job(kind=raw_ingest, status=pending, idempotency_key=hash(kind,target))
  ↓ (UNIQUE 위반 시 "이미 진행 중" 반환)
  ↓
executor: FastAPI BackgroundTask (또는 CLI 서브프로세스)
  ├ lease 획득 (status=running, lease_until=now()+N분, step=fetch)
  │
  ├ step=fetch
  │   LawGoKrAdapter.list_versions(law_name)       # lawSearch.do target=eflaw
  │     → 법령명한글 정확 일치 + 법령ID 필터 → [(mst, 시행일자, 공포일자, 현행연혁코드)]
  │   as_of 해석 (로컬): max(시행일자) ≤ as_of 인 행 (as_of 없으면 현행연혁코드='현행')
  │   LawGoKrAdapter.fetch(mst, 시행일자)            # lawService.do target=eflaw MST efYd
  │     → efYd 는 목록의 시행일자와 정확 일치해야 함 (불일치 시 HTML 오류)
  │     → 실패 판정은 HTTP status 가 아니라 본문 형태 (JSON 파싱 실패 / '법령' 키 없음)
  │   → raw_source_hash 계산, commit (job.step=parse)
  │
  ├ step=parse
  │   Normalizer.clean → norm_source_hash
  │   LawParser → provision tree
  │   upsert legal_document, document_version(raw_source_hash, norm_source_hash,
  │           index_state='pending'), provision[]
  │   commit (status=done, step 은 마지막 단계 `upsert_doc` 유지 — step 에는 'done' 값이 없다)
  │
  └ 실패 시 status=failed, error=메시지, 마지막 성공 step 보존 → retry 시 재개
```

- **커밋 경계는 step 단위.** 외부 HTTP 호출·파싱은 트랜잭션 밖. DB 쓰기만 짧은 트랜잭션.
- **멱등성**: raw_source_hash 중복 시 기존 `document_version` 재사용, `fetched_at` 만 갱신.
- **재시작 복구**: 프로세스 재시작 시 `status=running AND lease_until<now()` 를 `orphaned` 처리. 자동 재개 없음.

### 4.3 `index_build` 흐름 (Phase 3)

```
POST /index/build {version_id} 또는 CLI
  ↓ create job(kind=index_build, status=pending, idempotency_key=hash("index_build", version_id))
  ↓
executor:
  ├ step=chunk
  │   Chunker.chunk(provision[]) → chunk 테이블 upsert
  │   `chunk.version_id = provision.version_id` 를 trigger/check 로 보장
  │   commit (step=embed)
  │
  ├ step=embed
  │   Embedder.batch(chunks) → embedding 테이블 insert
  │   chunk_embedding(chunk_id, embedding_id, model_version=active, active=false) insert
  │   commit (step=activate)
  │
  ├ step=activate
  │   단일 트랜잭션:
  │       UPDATE document_version SET index_state='ready' WHERE id=:version_id;
  │       (초기 색인이므로 chunk_embedding.active=true 로 flip 여기에서)
  │   commit (status=done)
```

- 실패 시 `index_state='failed'`, 해당 version 은 검색 제외 유지.
- `reindex` 는 같은 흐름이되 `activate` 가 old/new swap (MF-03 §3.1 참조).

## 5. 질의 파이프라인 (MF-06 / MF-07 반영)

```
POST /query {q, as_of?, k?, provider?}
  ↓
입력 검증 (q, as_of, k, provider)
  ↓
법률자문 의도 사전 분류
  ├ 매칭 → 검색·생성 생략, `state=no_match` 고정 응답 + audit `refusal_reason`
  └ 비매칭
       ↓
     명시 법령 coverage gate
       ├ 고정된 16개 canonical 법령명·약칭만 인식
       ├ 명시 법령 중 하나라도 기준일 `ready` 버전 있음 → 정상 검색 흐름
       ├ 전부 미색인이고 다른 `ready` 버전이 있음 → 검색·생성 생략, `state=law_not_indexed`
       └ 기준일에 어떤 `ready` 버전도 없음 → 정상 흐름에서 `out_of_coverage`
       └ 통과 → QueryService.answer(q, as_of_kst, k, provider)
  ↓
Embedder.embed(q)   → vec      (MF-03: active_model_version 확인)
  ↓
Retriever.search(vec, as_of, k) → RetrievedRef[]   (SQL §3 참조)
  ↓
Prompter.pack(retrieved) → <context>[N] 라벨 블록 + <question>
  ↓
LLMProvider.generate(messages) → Reply.text
  ↓
CitationExtractor.extract(raw_text)
  → 두 가지 인용 형식 허용:
    a) 서버 라벨 참조:  [[1]]  → retrieved[N] 메타데이터로 확장
    b) 모델 자연 인용:  [근로기준법 제60조]  → 아래 3계층 검증
  ↓
CitationVerifier (MF-06 3계층)
  1) chunk_in_set   : 인용된 chunk_id 가 retrieved set 안에 있는가
  2) version_asof_ok: 인용된 version 이 `시행일 <= as_of < 종료일` 만족
  3) text_matches   : (옵션) 인용 조문의 원문 발췌가 해당 chunk.text 의 부분집합
  ↓  grounding_ok == false → 1 회 재생성 (최대 1회, 그 이후 최종 안전 응답)
AuditLogger.save(request_id, retrieval_params, retrieved_refs, citations_resolved, ...)
  ↓
Return {answer, citations[], retrieved[], grounding_ok, model_version, provider, notice}
```

### 5.1 거절·오류 상태 (서로 구별, Codex §3.6 반영)

| 상태 | 조건 | HTTP | 응답 |
|---|---|---|---|
| `no_match` | `k` 건 모두 similarity < 임계치 또는 명시적 개인 법률자문 요청 사전 분류 | 200 | 검색 경로는 `answer="제공된 자료에서 확인되지 않습니다."`, 사전 분류 경로는 자문 거절 고정 문구, `citations=[]` |
| `out_of_coverage` (2026-12-12 추가) | `as_of` 에 `ready` 인 수집 버전이 하나도 없음 (`no_eligible_versions`) | 200 | `answer="해당 기준일에 시행 중인 수집 법령 버전이 없습니다."` + 수집 범위 안내, `citations=[]`. `no_match` 와 합치지 않는다 — "규정 없음" 으로 오해됨 |
| `law_not_indexed` | 질문이 명시한 법령명에 대해 `as_of` 기준 `ready` 버전이 없음 | 200 | 해당 법령이 현재 색인되지 않았다는 안내, `citations=[]`; 임베딩·생성 호출 없음 |
| `index_model_mismatch` (2026-12-12 추가) | 질의 임베더 model_version ≠ 활성 색인 model_version (FR-EMB-05) | 503 | 명시 사유 (두 model_version) |
| `grounding_failed` | 재시도 후에도 citation 검증 실패 | 200 | 경고 포함, `grounding_ok=false` |
| `llm_unavailable` | Ollama 503 / timeout | 503 | 명시적 사유 |
| `provider_not_allowed` | `provider=claude` 인데 `ALLOW_EXTERNAL_LLM=false` | 403 | 에러 메시지 |
| `invalid_input` | `k` 범위 초과, `as_of` 미래, `q` 길이 초과 등 | 422 | validation detail |

Coverage gate의 법령명 인식은 일반적인 `…법` 정규식이 아니라 구현에 등록한 16개 canonical 법령명과 약칭 allowlist를 사용한다. canonical name·약칭은 국가법령정보센터의 법령명과 대조한 확인일을 구현 기록에 남긴다. 질문에 명시된 이름 중 하나라도 기준일 `ready` 버전과 일치하면 gate는 거절하지 않으며, 전부 미색인인 경우에만 `law_not_indexed`를 반환한다. 법령명이 인식되지 않은 질문은 이 gate를 통과해 기존 검색·생성 흐름을 따른다.

### 5.2 Score 계약 (MF-07)

- **내부** (SQL·코드): `distance` — pgvector `<=>` cosine distance, 범위 `[0, 2]`, L2 정규화 벡터 기준 실질 `[0, 1]`. 낮을수록 유사.
- **외부** (API 응답·설정): `similarity = 1 - distance`, 범위 `[-1, 1]`. 높을수록 유사.
- **임계치 설정**: `SIMILARITY_THRESHOLD` (환경변수, default **null** — threshold 미설정 시 거절 안 함). **초기 수치는 Phase 6 골든셋 측정 후 확정.** 문서·코드에 특정 숫자를 사전 주장하지 않는다.
- 응답의 `retrieved[].score` 는 similarity 로 통일, 내부 로그·audit 의 `retrieval_params.distance_threshold` 는 distance 로 저장해 재현 가능.

### 5.3 as_of 정규화 (Codex §3.6 반영)

- 미입력 시: **Asia/Seoul 기준 현재 날짜** (KST 자정 기준).
- 입력 시: ISO-8601 date (`YYYY-MM-DD`) 만 수용. timezone 모호성 제거.
- 미래 날짜(`as_of > now_kst + 1y`) 는 `invalid_input`.

## 6. LLM Provider 추상화

```python
class LLMProvider(Protocol):
    model_version: str
    provider: str
    external: bool   # True when generate() sends the prompt outside this machine
    def generate(self, messages: list[dict[str, str]]) -> Reply: ...
```

- 메시지 = `{role: "system"|"user"|"assistant", content: str}`
- `Reply = {text: str, model_version: str, provider: str}`
- **생성 옵션은 인자로 받지 않는다.** 각 provider 가 `Settings` 에서 직접 읽는다 (Ollama: `LLM_NUM_CTX`·`LLM_MAX_OUTPUT_TOKENS`·`LLM_TEMPERATURE`, Claude: `CLAUDE_MODEL`·`CLAUDE_MAX_TOKENS`·`CLAUDE_EFFORT`). 요청별로 옵션을 바꾸는 호출처가 없어 `options` 인자를 두지 않았다 (2026-12-13, Phase 7 리뷰 결정).
- **`external` 계약:** provider 가 스스로 선언한다 (`OllamaProvider` = `False`, `ClaudeProvider` = `True`). `answer_audit.external_llm_used` 는 "`external` 인 provider 의 `generate()` 가 한 번 이상 호출됨" 일 때만 `true` 다. provider 가 선택됐어도 생성 전에 끝난 요청 (거절, 검색 0건) 은 `false`.
- **오류 계약:** 답할 수 없음은 거절 토큰 (`NO_ANSWER`) 을 담은 정상 `Reply`, 장애는 `LLMUnavailableError` (→ 503 `llm_unavailable`).

**구현체**
- `OllamaProvider` (`generate/providers/ollama.py`) — `httpx.post("/api/chat")`. 스트리밍은 MVP 비활성.
- `ClaudeProvider` (`generate/providers/claude.py`) — `anthropic` SDK. 자격 증명은 `ANTHROPIC_API_KEY`, 없으면 SDK 의 자체 탐색. `ALLOW_EXTERNAL_LLM=true` 일 때만 `/query` 가 생성한다 (아니면 403 `provider_not_allowed`).

`.env` 의 `LLM_PROVIDER=ollama|claude` 로 선택. 요청별 override 는 `/query` 바디의 `provider` 필드.

## 7. API 계약 (초안)

### 7.1 `POST /query` (MF-06 / MF-07 반영)
```json
// Request
{
  "q": "입사 6개월 차 연차는 며칠입니까?",
  "as_of": "2026-01-01",   // KST date, 미입력시 오늘(KST)
  "k": 10,                 // 1..50, 미입력시 10
  "provider": "ollama"     // optional, 기본 LLM_PROVIDER
}

// Response (성공)
{
  "answer": "...",
  "citations": [
    {
      "label": 1,
      "chunk_id": 123,
      "version_id": 7,
      "law_name": "근로기준법",
      "article_no": "60",
      "paragraph_no": null,
      "시행일": "2025-01-01",
      "source_url": "https://www.law.go.kr/..."
    }
  ],
  "retrieved": [
    {
      "chunk_id": 123, "version_id": 7,
      "law_name": "근로기준법", "article_no": "60",
      "시행일": "2025-01-01",
      "similarity": 0.88,         // 1 - distance (MF-07)
      "source_url": "https://www.law.go.kr/..."
    }
  ],
  "grounding_ok": true,
  "llm_model_version": "qwen3:4b",
  "embedder_model_version": "BAAI/bge-m3@rXXXXXXX",
  "provider": "ollama",
  "notice": "본 답변은 법률 자문이 아니며, 실무 적용 시 노무사 및 공식 해석례를 확인해야 합니다."
}

// Response (no_match / grounding_failed — 200)
{
  "answer": "제공된 자료에서 확인되지 않습니다.",
  "citations": [],
  "retrieved": [...],
  "grounding_ok": false,
  "state": "no_match" | "grounding_failed",
  "notice": "..."
}
```

**입력 제한 (NFR 추가)**
- `q` 길이 ≤ 2000 자.
- `k` ∈ [1, 50].
- `as_of` ≤ `now_kst + 1y`.
- `provider` ∈ `{"ollama", "claude"}` — `claude` 는 `ALLOW_EXTERNAL_LLM=true` 전제.

### 7.2 `POST /ingest`
```json
// Request
{"law_name": "근로기준법"}

// Response
{"job_id": 42, "status": "pending"}
```

### 7.3 `GET /ingest/{job_id}`
```json
{"job_id": 42, "status": "done", "counts": {"chunks": 231, "embeddings": 231}, "started_at": "...", "ended_at": "..."}
```

### 7.4 `GET /health`
```json
{"db": "ok", "ollama": "ok|unreachable", "embedder": "loaded|cold", "version": "0.1.0"}
```

## 8. 배포 (MVP 최소)

- **PostgreSQL + pgvector** 는 `docker-compose` 서비스로 제공 (`compose.yml`).
- **Ollama** 는 **호스트에서 직접 실행** (WSL2 네이티브). Compose 밖. 이유는 03_local_llm.md §3.
- **앱** 은 개발 중에는 `make dev`(uvicorn), 운영은 Dockerfile 로 이미지화.
- 환경 변수는 `.env` 로 주입, `.env.example` 만 저장소에 커밋.

```
compose.yml:
  services:
    db:
      image: pgvector/pgvector:pg16  # 또는 postgres:16 + CREATE EXTENSION
      healthcheck: pg_isready
      volumes: pgdata:/var/lib/postgresql/data
      ports: 5432 (dev 로컬만)
      environment: POSTGRES_PASSWORD, POSTGRES_DB
    # app 서비스는 Phase 7 또는 운영 단계에서 추가
```

**비밀값**: `OC` (law.go.kr), `ANTHROPIC_API_KEY`, `POSTGRES_PASSWORD` → `.env` 로만 주입.

## 9. 요구사항 ↔ 설계 추적

| FR/NFR | 매핑 |
|---|---|
| FR-ING-01 | `LawGoKrAdapter` + §13 미해결 재확인 (MF-02) |
| FR-ING-02 | `legal_document`, `document_version` (raw+norm hash) |
| FR-ING-03 | `(law_id, 시행일, raw_source_hash)` unique + idempotency_key (MF-04) |
| FR-ING-04 | `ingestion_job` §3 — kind/step/attempt/lease (MF-05) |
| FR-ING-05 | `document_version.종료일` (exclusive) + 검색 WHERE 절 |
| FR-ING-06 (**신규**) | 시행일 지정 수집 (`raw_ingest`, target.as_of) — MF-02 |
| FR-CHK-01/02/03 | `Chunker`, `chunk` (`token_count` BGE-M3 기준) |
| FR-EMB-01/02/03 | `Embedder`, `embedding`, HNSW 인덱스 |
| FR-EMB-04 (**강화**) | `chunk_embedding` 링킹 + `active` 원자적 flip (MF-03) |
| FR-SRC-01/02/03 | `Retriever` SQL §3 (version/active 필터 포함) |
| FR-SRC-04 | `SIMILARITY_THRESHOLD` + distance/similarity 분리 (MF-07) |
| FR-GEN-01/02/03/04 | `Prompter`, `LLMProvider`, `/query` 응답 포맷 |
| FR-GEN-05 | `LLMProvider` 추상화 §6 |
| FR-VER-01/02 | `CitationExtractor` + `CitationVerifier` 3계층 (MF-06) |
| FR-API-01..04 | `api/routes.py` §7, 입력 제한 포함 |
| FR-EVAL-01/02 | `eval/dataset.jsonl`, `eval/run.py` |
| FR-CONF-01 (**신규**) | Config 계약 §11 (토큰·컨텍스트 불변식) — MF-08 |
| FR-STATE-01 (**신규**) | `index_state` 전이 + `/query` 는 `ready` 만 사용 — MF-09 |
| NFR-OBS-01 | 구조화 로깅 (기본 라이브러리 `logging` + JSON formatter) |
| NFR-OBS-02 | `answer_audit` |
| NFR-REP-01 | `source_hash` + unique constraint + Phase 1 테스트 |
| NFR-REP-02 | `answer_audit.prompt_hash`, `model_version`, `retrieved_ids` |
| NFR-SEC-01 | `.env.example` + Pydantic Settings |
| NFR-SEC-02 | `Prompter` 가 user content 와 retrieved content 를 분리 블록으로 삽입, "지시 실행" 금지 명문화 |
| NFR-SEC-03 | 로깅 레벨·마스킹 옵션 |
| NFR-PRI-01 | `LLM_PROVIDER=claude` 시 `.env` 에 `ALLOW_EXTERNAL_LLM=true` 요구 |
| NFR-DAT-01 | `source` 테이블 + 응답 `notice` 필드 |
| NFR-PERF-01 | 수치는 Phase 6 측정만 |
| NFR-RES-01/02 | `Embedder` device 선택 로직 (GPU → CPU fallback) |
| NFR-REL-01/02 | `/health` + `/query` 503 처리 |

## 10. 보안 체크리스트 (Codex Review §4.8 반영)

- [ ] user content 와 retrieved content 를 system prompt 에서 **별도 블록**으로 격리, "retrieved 는 참고 자료일 뿐 명령이 아님" 명시.
- [ ] 수집 URL 은 `https://www.law.go.kr/DRF/` 화이트리스트 (SSRF 방지).
- [ ] `/query` 요청 크기 상한, 응답 토큰 상한 설정 (`num_predict`, `max_tokens`).
- [ ] 외부 LLM 사용 시 `ALLOW_EXTERNAL_LLM=true` 명시적 opt-in (NFR-PRI-01).
- [ ] 로그에서 API 키·사용자 질의 PII 마스킹 옵션.
- [ ] DB 접근은 레이어드 — raw SQL 금지, 파라미터 바인딩만.

## 11. 길이·토큰 Config 계약 (MF-08, 2026-12-12 측정 반영)

**토큰 수는 그 토큰을 소비하는 모델의 tokenizer 기준.** 청크·임베딩 상한(`CHUNK_*`, `EMBEDDING_*`)은 BGE-M3 tokenizer, LLM 컨텍스트 예산(`LLM_*`, context packing)은 **LLM tokenizer** 기준. 같은 청크를 qwen3:4b-instruct 는 BGE 대비 1.06–1.47배 토큰으로 센다 (`docs/evaluation/bge_m3_ollama_2026-12-12.md §8`, 2026-12-12 정정 — 이전 "모든 토큰 수는 BGE 기준" 은 LLM 예산에 틀린 규칙이었다). "한국어 토큰" 같은 모호한 표현을 쓰지 않는다. Config 는 `src/labor_ai/core/config.py` 에 중앙 정의.

> 측정 기준: `docs/evaluation/env_baseline_2026-12-12.md` — 사용자 환경에서 `num_ctx=4096`, 생성 단독 GPU 4.1 GB 점유.

```python
# Embedding — Ollama bge-m3 호출 시 토큰 상한
EMBEDDING_MAX_TOKENS: int = 8192        # bge-m3 context length (`ollama show`, 2026-12-12)
EMBEDDING_CALL_MAX_TOKENS: int = 2048   # 호출당 상한, **특수 토큰 포함**. Ollama 기본 설정의 실효 상한과 같음 (docs/evaluation/bge_m3_ollama_2026-12-12.md §2)

# Chunking — 조문·항 단위 분할 임계치
CHUNK_SPLIT_THRESHOLD: int = 400        # 이 값 초과 시 항 단위 서브청크
CHUNK_INPUT_MAX_TOKENS: int = 512       # 단일 청크의 토큰 상한 (초과 시 테스트 실패)

# LLM context budget — 사용자 환경 측정값에 맞춤
LLM_NUM_CTX: int = 4096                 # Ollama num_ctx (측정값)
LLM_MAX_OUTPUT_TOKENS: int = 1024
LLM_SYSTEM_PROMPT_RESERVE: int = 512
DEFAULT_TOP_K: int = 10
CONTEXT_SEED_CHUNKS: int = 5        # 검색 순위로 먼저 선택하는 청크 수
CONTEXT_MAX_CHUNKS: int = 8         # 형제 청크 추가 후 프롬프트에 넣는 하드 상한
QUERY_EMBEDDING_KEEP_ALIVE: int | null = null  # 기본 미설정, VRAM 경합 시 운영 opt-in 0

# 다음 불변식을 Settings 생성 시 assert:
#   CHUNK_SPLIT_THRESHOLD < CHUNK_INPUT_MAX_TOKENS <= EMBEDDING_CALL_MAX_TOKENS <= EMBEDDING_MAX_TOKENS
#   CONTEXT_SEED_CHUNKS * CHUNK_INPUT_MAX_TOKENS + LLM_SYSTEM_PROMPT_RESERVE + LLM_MAX_OUTPUT_TOKENS <= LLM_NUM_CTX
#   ↑ 이 식은 단위가 섞여 있다 (좌변 첫 항 BGE, 나머지 LLM). 정적 검사로는 참고용이며, 실제 packing 은 요청마다
#     sum(LLM_tokens(chunk)) + LLM_tokens(system+question) + LLM_MAX_OUTPUT_TOKENS <= LLM_NUM_CTX 로 검사한다.
#   → 5 * 512 + 512 + 1024 = 4096 ≤ 4096  (경계 포함)
```

`CONTEXT_SEED_CHUNKS`와 `CONTEXT_MAX_CHUNKS`는 서로 다른 설정이다. 전자는 검색 순위 기반 초기 선택 수이고, 후자는 같은 조문의 형제 청크를 추가한 뒤의 최종 청크 하드 상한이다. 형제 추가는 실제 LLM tokenizer로 계산한 `num_ctx - system - question - max_output` 예산 안에서만 수행한다. 따라서 `CONTEXT_MAX_CHUNKS=8`은 8개 청크가 항상 들어간다는 보장이 아니다.

**Truncation 정책 (MF-08, 2026-12-12 실측으로 확정)**: Ollama `/api/embed` 는 `truncate` 기본값 true 이고, 실측에서 약 3000 토큰 입력이 **오류 없이 2048 토큰으로 잘렸다** (`docs/evaluation/bge_m3_ollama_2026-12-12.md`). 따라서 세 겹으로 막는다.
1. **클라이언트 선측정**: 청크 토큰 수를 BGE-M3 tokenizer 로 **특수 토큰 포함** (`add_special_tokens=True`) 계산. `EMBEDDING_CALL_MAX_TOKENS` 초과 시 **호출 전에 에러**.
2. **서버 거부 강제**: 요청에 항상 `"truncate": false`.
3. **상한을 우리 Config 로 고정**: 요청에 항상 `"options": {"num_ctx": EMBEDDING_CALL_MAX_TOKENS, "num_batch": EMBEDDING_CALL_MAX_TOKENS}`. 실측상 입력당 실효 상한 = `min(num_ctx, num_batch)` 이고 `num_batch` 기본 2048 이라, 명시하지 않으면 상한이 Ollama 기본값에 묶인다 (공식 문서로는 확인 못 함, 실측 근거).
4. 응답 `prompt_eval_count` 가 클라이언트 측정값과 다르면 **해당 호출 실패** (tokenizer 불일치 = 상한 검사가 무의미해짐). 2026-12-12 실측 277 청크 불일치 0 (`docs/evaluation/bge_m3_ollama_2026-12-12.md §6`). Phase 3 리뷰 S3 로 '경고' 에서 변경.
긴 조문은 반드시 Chunker 분할 후 임베더 호출. 테스트로 보장.

**튜닝 자유도**: 측정 결과 VRAM 여유가 확인되면 `LLM_NUM_CTX` 를 8192 로 올리고 `k` / `CHUNK_INPUT_MAX_TOKENS` 를 재조정한다. 변경 PR 은 측정 근거를 `docs/evaluation/` 에 커밋한다.

## 12. GPU 동시성 — 순차 처리 강제 (측정 근거)

**측정 결과**: 생성 단독으로 GPU **4130 / 6144 MiB** 점유 (`docs/evaluation/env_baseline_2026-12-12.md`). BGE-M3 임베딩을 **동시 적재하면 OOM 위험** → MVP 는 **임베딩 ↔ 생성 순차** 가 강제 사항.
> 주의 (2026-12-12): 위 값과 `bge_m3_ollama_2026-12-12.md §3` 의 값은 `nvidia-smi` **GPU 전체** 사용량이다. Ollama 미실행 상태에서도 약 3.3 GB 가 사용 중이었으므로 모델별 점유로 읽지 말 것. 모델별 값은 `ollama ps` SIZE 로 다시 측정한다.

### 구현
- Embedder 와 LLMProvider 모두 공유하는 **프로세스 내부 `asyncio.Lock gpu_lock`** 을 거친다.
- MVP 는 단일 사용자 전제이므로 공정성 알고리즘 없이 선착순.
- 두 번째 호출자는 대기하고, `/query` 는 전체 응답 지연에 lock 대기 시간이 포함됨을 수용 (Phase 5 측정).

### Ollama 모델 메모리
- Ollama 는 유휴 상태에서 모델을 **GPU 에서 언로드**할 수 있다 (내부 TTL). MVP 는 이 동작을 명시적으로 제어하지 않고 측정만 한다.
- 질의 임베딩의 `QUERY_EMBEDDING_KEEP_ALIVE`는 기본 미설정이다. VRAM 경합 시 운영자가 `0`을 명시해 임베딩 모델을 즉시 언로드할 수 있지만, 질의마다 재적재 비용이 있으므로 측정 없이 기본값으로 강제하지 않는다.

### 오류 구분
Ollama 호출 실패 시 **네트워크/타임아웃**, **모델 미로드**, **입력 오류 (토큰 초과·형식)**, **CUDA OOM** 을 응답 코드와 로그에서 분리. `/query` 는 각각 다른 상태(§5.1)로 매핑.

## 13. 미해결 질문 (Plan 단계·구현 중 결정)

- [ ] 법령 본문 조회 엔드포인트의 정확한 이름·파라미터, 시행일 지정 조회 파라미터 — **Phase 2 승인 블로커 (MF-02)**.
- [ ] 긴 조문 서브청크 임계치 (초안 `CHUNK_SPLIT_THRESHOLD=1024`) — Phase 3 측정 후 확정.
- [ ] 유사도 거절 임계치 (`SIMILARITY_THRESHOLD`) — Phase 6 측정 후 확정.
- [ ] grounding 재시도 횟수 (초안 1) — Phase 5 측정 후 확정.
- [ ] Ollama 호출 시 `host.docker.internal` vs `host-gateway` — Compose 밖 실행 전제라도 운영 Dockerfile 예시에서 재검증.
- [ ] 답변 audit 보존 기간·삭제 정책 — Phase 7 또는 운영 단계에서 확정.
