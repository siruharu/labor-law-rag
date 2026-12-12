---
type: review_response
date: 2026-12-12
author: Claude (Architect)
reviewer: Codex (Implementer)
responding_to: docs/analysis/CODEX_REVIEW.md
---

# Codex Must-fix 대응 추적표 (v1 → v2 변경 기록)

## 요약
Codex 리뷰의 **Must-fix 9건 전부 반영**. 설계 문서 3건 (REQUIREMENTS.md, ARCHITECTURE.md, docs/plan/) 과 리서치 노트 1건 (analysis/01_lawgokr_api.md) 을 갱신했다. Codex §3 영역별 Should 항목도 대부분 반영하되, **사전 수치 주장 금지 원칙은 유지**한다.

| MF | 결론 | 반영 위치 |
|---|---|---|
| MF-01 Plan frontmatter | ✅ 반영 — Plan 을 Phase 별 파일로 분할, 각 파일에 YAML frontmatter(`phase/owner/status/entry_criteria/exit_criteria/touches/learning_notes`). `status: pending_approval`, 사용자 승인 시 `ready_for_implementation` 로 전환. | `docs/plan/00_phases.md` + `01_phase0.md ~ 08_phase7.md` |
| MF-02 과거·미래 시행일 수집 | ✅ 설계 가능성 확인. 공식 가이드에 **"현행법령(시행일) 목록·본문 조회"**, **"법령 연혁 목록·본문 조회"**, **"신구법 조회"**, **"법령 변경이력"**, **"일자별 조문 개정 이력"** 카테고리 존재. 정확한 파라미터는 OC 발급 후 PoC 로 확정. **Phase 2 승인은 MF-02 PoC 통과를 전제**. 불가능 판정 시에만 "현행 버전만" 축소. | `docs/analysis/01_lawgokr_api.md §1.4, §2`, `docs/plan/03_phase2_raw_ingest.md entry_criteria`, `FR-ING-06` 신규 |
| MF-03 임베딩 모델 교체 스키마 | ✅ **`chunk.embedding_id` 1:1 제거** → **`chunk_embedding(chunk_id, embedding_id, model_version, active)` 링킹 테이블** + `one_active_per_chunk` partial unique index. 모델 교체는 백필 → 단일 트랜잭션 flip. 롤백은 flip 만으로 가능. 질의 임베더 ↔ 활성 색인 model_version **런타임 일치 검증**. | `docs/ARCHITECTURE.md §3.1 (chunk_embedding, embedding 교체 절차, 검색 SQL)`, `FR-EMB-04 강화`, `FR-EMB-05 신규` |
| MF-04 hash/version 정합성 제약 | ✅ `raw_source_hash` + `norm_source_hash` 분리 (NOT NULL). `UNIQUE(document_id, 시행일, raw_source_hash)`. `document_version` 에 **gist exclusion constraint** (`daterange(시행일, 종료일)` overlap 금지). `chunk.version_id = provision.version_id` 를 trigger/check 로 강제. `ingestion_job.idempotency_key` 활성 유일성. **`종료일` semantics 확정: exclusive**. | `docs/ARCHITECTURE.md §3.1 (document_version, chunk)`, `FR-ING-03/07 갱신` |
| MF-05 수집 job lifecycle | ✅ `ingestion_job` 확장: `kind, step, attempt, lease_until, idempotency_key, updated_at`. 상태 전이 `pending → running → done|failed → retrying|orphaned` 와 각 허용 전이. **실행자는 FastAPI BackgroundTask (또는 동등 CLI)**. 외부 HTTP/파싱은 트랜잭션 밖, DB 쓰기는 step 단위 짧은 트랜잭션. 프로세스 재시작 시 `lease_until<now()` 를 `orphaned` 로 복구, 자동 재개 없음. | `docs/ARCHITECTURE.md §3.1 (ingestion_job), §4.1~4.3`, `FR-ING-04 갱신`, `NFR-REL-03 신규` |
| MF-06 citation version 검증 | ✅ 3계층 검증: (a) `chunk_id ∈ retrieved_set`, (b) `시행일 ≤ as_of < 종료일`, (c) 인용 발췌가 chunk.text 부분집합. 두 포맷 지원 (`[[N]]` 서버 라벨, `[법령명 제N조]` 자연 인용). 응답과 audit 에 `chunk_id, version_id, source_url, 시행일` 포함. retrieved_refs snapshot 저장. | `docs/ARCHITECTURE.md §5, §7.1, §3.1 (answer_audit)`, `FR-VER-01/02/03 갱신`, `FR-SRC-03 갱신` |
| MF-07 distance/similarity 계약 | ✅ **내부 `distance`** (pgvector `<=>` cosine distance, 낮을수록 가까움) vs **외부 `similarity = 1 - distance`** 분리. 임계치는 `SIMILARITY_THRESHOLD` (환경변수, default null). **초기 수치는 Phase 6 측정 후 확정**, 문서·코드에 숫자 사전 주장 금지. | `docs/ARCHITECTURE.md §5.2`, `FR-SRC-04/05 갱신` |
| MF-08 BGE 길이·청킹 config | ✅ 단일 Config 계약 (ARCHITECTURE §11) + Settings 생성 시 불변식 assert. 모든 토큰 수는 **BGE-M3 tokenizer 기준**. 조용한 truncation 금지, 상한 초과 시 명시 실패. | `docs/ARCHITECTURE.md §11`, `FR-CONF-01 신규`, `NFR-CONF-01/02 신규` |
| MF-09 Phase 2/3 경계 | ✅ `ingestion_job.kind` 를 **`raw_ingest / index_build / reindex`** 로 분리. `raw_ingest.status=done` = 원문 저장 완료, `index_build.status=done` = 검색 가능 (`index_state='ready'`). `/query` 는 `ready` 가 아닌 version 을 자동 제외. | `docs/ARCHITECTURE.md §4.1~4.3`, `FR-ING-08 신규`, `FR-STATE-01 신규`, `docs/plan/03_phase2_raw_ingest.md`, `docs/plan/04_phase3_index_build.md` |

## Should 영역 대응

| Codex §3 | 반영 |
|---|---|
| §3.1 seed/bootstrap 명칭 | ✅ REQUIREMENTS §0.1 에 4개 법령 공식 명칭표 (ㆍ 유니코드 포함) + 본문·부칙 포함, 별표·서식 제외 |
| §3.1 source_url 응답 | ✅ ARCHITECTURE §7.1 응답 스키마에 `source_url` 추가 |
| §3.1 rate limit/timeout/retry | ⏸️ OC 발급·공식 rate 문서 확인 후 Phase 2 PoC 때 fixture + config 로 추가 |
| §3.1 KST timezone | ✅ ARCHITECTURE §5.3 as_of 정규화 KST 명시 |
| §3.1 입력 제한 | ✅ ARCHITECTURE §7.1, FR-API-05 |
| §3.1 로컬 바인딩·CORS | ✅ FR-API-06 (`BIND_HOST=127.0.0.1`), NFR-SEC-01 유지 |
| §3.1 audit 보존 | ✅ NFR-AUDIT-01 (기본 90일 + 삭제·마스킹 CLI, Phase 7) |
| §3.1 NFR-SEC-03 마스킹 기본값 | ✅ NFR-AUDIT-01 로 통합. 운영 기본값은 Phase 7 에서 재확정 |
| §3.2 과설계 경고 | ✅ Repository 가 모든 쿼리를 감추지 않도록 **검색 SQL 은 `retrieve/`** 분리. Phase 0~2 에서 Provider/Audit/Evaluator 조기 추상화 금지 |
| §3.3 GPU 동시성 | ✅ ARCHITECTURE §12 `gpu_lock` + CPU fallback 오류 구분 + Phase 3 exit_criteria 에 lock 테스트 |
| §3.4 Compose 네트워크 | ✅ Phase 7 산출물에 host-gateway / host.docker.internal 가이드. DB 포트는 127.0.0.1 바인딩 |
| §3.5 enum CHECK constraint | ✅ ARCHITECTURE §3.1 `status`, `step`, `kind`, `provider` 에 CHECK |
| §3.5 retrieved snapshot | ✅ `answer_audit.retrieved_refs` jsonb snapshot |
| §3.5 attempt/updated_at/lease | ✅ `ingestion_job` 확장 |
| §3.6 context packing 토큰 예산 | ✅ Phase 4 exit_criteria + ARCHITECTURE §11 불변식 |
| §3.6 prompt injection 테스트 | ✅ Phase 5 exit_criteria |
| §3.6 retrieval@10 "목표 수치" 오해 | ✅ FR-SRC-06 을 "골든셋 측정 결과가 임계 미달인 경우에만 도입 결정" 으로 표현, 수치 제거 |
| §3.7 license | ✅ NFR-LIC-01, OC 발급 후 재확인 |
| §3.8 SSRF / content-type / 크기 검증 | ✅ NFR-SRC-01 |
| §3.8 로그 secret 제거 | ✅ NFR-SEC-01/03 유지 + `/health` 응답에 시크릿 노출 금지 (FR-API-01 보강) |
| §3.8 published/index_state | ✅ `document_version.index_state`, 검색 WHERE 에 `ready` 만 |
| §3.9 PG 실 테스트 | ✅ Phase 1/2/3 exit_criteria 가 실제 PostgreSQL+pgvector 통합 테스트를 요구. SQLite 대체 금지 |
| §3.9 deterministic fake provider | ✅ Phase 5 — `LLMProvider` ABC 와 테스트용 fake, 실 Ollama 는 opt-in 통합 테스트 |
| §3.9 평가 스크립트 입력 검증 | ✅ Phase 6 exit_criteria |

## 승인 요청

본 대응표와 갱신된 문서 세트:
- `docs/REQUIREMENTS.md` (v1 → v2)
- `docs/ARCHITECTURE.md` (v1 → v2)
- `docs/plan/00_phases.md` + `01_phase0 ~ 08_phase7.md`
- `docs/analysis/01_lawgokr_api.md` (MF-02 반영)

을 사용자가 승인하면 Codex 는 **Phase 0 부터** 구현을 시작한다. Phase 2 의 `status: ready_for_implementation` 전환은 **MF-02 PoC 통과 후**에만 가능.


## 후속: MF-02 PoC 종결 (2026-12-12)

- ✅ **해결.** `target=eflaw` 목록 → `(MST, 시행일자)` → `target=eflaw&MST&efYd` 본문으로 과거·현행·시행예정 버전 수집 확인. `target=law` 는 efYd 를 무시함.
- 설계 영향: `document_version.mst` 추가 (UNIQUE 아님), `legal_document.law_id` = 법령ID, 종료일 = 다음 시행일자, `source_url`·fixture 에서 OC 제거.
- 근거: `docs/analysis/01_lawgokr_api.md §1.4.2~1.4.4`. Codex 는 Phase 1 착수 전 `ARCHITECTURE.md §3.1` 변경분 확인 요청.
