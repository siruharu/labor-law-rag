# Labor AI — REQUIREMENTS

> 상태: **Draft v0 (2026-12-12)** · 사용자 승인 전. 모든 요구사항은 ID·우선순위·수용 기준·검증 방법을 가진다.

## 0. 범위

### 0.1 포함 (In Scope — MVP)
- 국가법령정보센터 Open API 로 **한국 고용·노동 핵심 법령 4건** 수집·버전 관리.
- 조문 단위 Chunking + BGE-M3 임베딩 + pgvector 저장.
- 사용자 질문에 대한 **인용 포함 한국어 답변 생성** (로컬 Qwen3 4B 기본, Claude API 선택적).
- 법령명·조문 번호·시행일·출처 URL 반환.
- 평가 골든셋 기반 자동 측정.

**MVP 수집 대상 (공식 명칭, FR-ING-01 seed) — 본법 + 시행령 + 시행규칙 세트**

4개 핵심 법령 각각에 대해 **법률 / 대통령령 (시행령) / 부령 (시행규칙)** 3단 세트를 모두 수집한다. 조문 참조가 시행령·시행규칙 조항을 자주 가리키므로 답변 근거 recall 확보 목적 (2026-12-12 사용자 확정).

| 핵심 법령 | 포함 구분 | 소관부처 |
|---|---|---|
| **근로기준법** 세트 | 법률 / 시행령 / 시행규칙 | 고용노동부 |
| **최저임금법** 세트 | 법률 / 시행령 / 시행규칙 | 고용노동부 |
| **남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률** 세트 | 법률 / 시행령 / 시행규칙 | 고용노동부 (공식 표기 ㆍ) |
| **근로자퇴직급여 보장법** 세트 | 법률 / 시행령 / 시행규칙 | 고용노동부 |

- 각 세트의 실제 `법령일련번호(MST)` 와 `법령ID` 는 Phase 2 수집 시 `lawSearch.do?target=eflaw&query=<법령명>` (시행일 기준 연혁 목록) 로 자동 해결. 근로기준법 세트는 PoC 로 확인됨 (`docs/analysis/01_lawgokr_api.md §5`).
- `legal_document.law_id` 는 본법·시행령·시행규칙 각각 **별도 레코드**. 상호 참조는 조문 텍스트에 유지 (관계 그래프는 MVP 범위 밖).

본문 범위: **본칙 조문 + 부칙**. **별표·서식** 은 MVP 제외 (Phase 2 후보).

### 0.2 제외 (Out of Scope — MVP)
- **법률 자문**. 답변은 "정보 제공" 이며 모든 응답에 그 고지를 포함.
- **사건·분쟁 상담, 개인정보 포함 질의**.
- **판례·행정해석·조례 수집** (Phase 2+ 후보).
- **다중 사용자 인증·테넌트 격리** (Phase 2+ 후보, 단일 로컬 사용자 전제).
- **모바일·네이티브 UI**. MVP 는 REST API 만, 선택적 Next.js UI 는 Phase 2.
- **학습·파인튜닝**. 임베딩·LLM 모두 사전학습 모델 그대로 사용.

### 0.3 비목표 (Non-Goals)
- 상용 수준의 응답 지연·동시성 최적화.
- 정답률 벤치마크 리더보드 1위.
- LangChain 생태계와의 호환.

## 1. 대상 사용자 (Personas)

| 코드 | 사용자 | 전제 |
|---|---|---|
| P1 | 본 저장소 개발자 (학습·면접 대비) | 로컬 환경에서 전체 흐름 재현 |
| P2 | 노무·HR 담당자 (예시 시나리오) | 조문 근거가 필요한 실무 질의 |
| P3 | 일반 근로자 (예시 시나리오) | 쉬운 말 질의 → 조문 근거 응답 |

> MVP 는 P1 전용으로 운영 (단일 사용자, 로컬). P2·P3 는 설계 상 고려만 하고 인증·권한은 구현하지 않는다.

## 2. 기능 요구사항 (FR)

우선순위: **M**(Must, MVP) · **S**(Should, Phase 2) · **W**(Won't, 이후 재검토).

### 2.1 데이터 수집

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-ING-01 | 국가법령정보센터 Open API 로 법령 목록·본문 조회 | M | `OC` 발급 후 근로기준법 1건에 대해 목록·본문 응답을 받아 파싱 성공 | 통합 테스트 |
| FR-ING-02 | 법령 메타데이터(법령ID, 법령명, 공포일, 시행일, 소관부처, **raw/norm hash**, 수집시각) 보존 | M | 테이블 `legal_document`, `document_version` 에 모두 저장 | 단위 테스트 + DB 쿼리 |
| FR-ING-03 | 동일 원문의 중복 수집 방지 | M | `(law_id, 시행일, raw_source_hash)` 유니크 + `ingestion_job.idempotency_key` 활성 유일성, 재실행 시 upsert | 멱등성 테스트 (MF-04) |
| FR-ING-04 | 수집 작업 상태 추적 + 재개 가능 | M | `ingestion_job` 에 `kind, step, attempt, lease_until, status` 기록. 프로세스 재시작 시 `orphaned` 복구 경로 존재 | 통합 테스트 (MF-05) |
| FR-ING-05 | 폐지·무효 법령 상태 전환 | S | `document_version.종료일` 설정 시 검색 제외 (반개구간 `[시행일, 종료일)`) | 통합 테스트 |
| FR-ING-06 | **시행일 지정 수집** (과거·미래 버전) | M | `target.as_of` 또는 `법령 연혁 본문 조회` 로 특정 시행일 버전 저장 가능. Phase 2 승인 블로커 (MF-02) | 통합 테스트 |
| FR-ING-07 | 시행 구간 중복 금지 | M | 같은 `document_id` 의 `[시행일, 종료일)` 구간 overlap 차단 | DB exclusion constraint |
| FR-ING-08 | 수집 완료 정의 분리 (MF-09) | M | `raw_ingest.status=done` → 원문 저장; `index_build.status=done` → 검색 가능 (`index_state=ready`) | 통합 테스트 |

### 2.2 정규화·Chunking

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-CHK-01 | 법령 본문을 조(條) 단위로 분할 | M | `제N조` 및 `제N조의M` 패턴 인식, 조문별 1 청크 | 단위 테스트 (조문 수 vs chunk 수) |
| FR-CHK-02 | 긴 조문은 항(項) 단위 서브청크 + 부모 헤더 재삽입 | M | 임계치(초안 1,200 토큰) 초과 시 분할, 각 서브청크 앞에 `제N조(제목)` | 단위 테스트 |
| FR-CHK-03 | 각 청크에 메타데이터(법령ID, 조문번호, 항번호, 시행일, 공포일, 소관부처) 저장 | M | `chunk` 테이블 필드 비어있지 않음 | DB 제약·테스트 |

### 2.3 임베딩·색인

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-EMB-01 | BGE-M3 dense 모드로 1024 차원 임베딩 생성 | M | shape 검증, L2 정규화 | 단위 테스트 |
| FR-EMB-02 | pgvector `vector(1024)` + HNSW (cosine) 색인 | M | 색인 생성 SQL 성공, 쿼리 가능 | DB migration + 테스트 |
| FR-EMB-03 | 임베딩 모델 버전·차원을 메타에 기록 | M | `embedding.model_version` 등 저장 | 단위 테스트 |
| FR-EMB-04 | **다중 모델 버전 공존 + 원자적 `active` 전환** | M | `chunk_embedding` 링킹 테이블. chunk 당 `active=true` **정확히 1 개**. 롤백은 flip 만으로 가능 (MF-03) | 통합 테스트 |
| FR-EMB-05 | 질의 임베더와 활성 색인 모델 버전 **런타임 일치 검증** | M | 불일치 시 `/query` 503 + 명시 사유 | 통합 테스트 (MF-03) |

### 2.4 검색

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-SRC-01 | 사용자 질의를 임베딩하여 top-k 검색 | M | `k ∈ [1,50]`, 기본 10 | 단위 테스트 |
| FR-SRC-02 | 기준일 필터 `시행일 ≤ as_of < 종료일` + `index_state='ready'` | M | `as_of` 는 KST 자정 기준 ISO date, 미입력시 오늘(KST) | 통합 테스트 (버전 분기) |
| FR-SRC-03 | 검색 결과에 `chunk_id, version_id, law_name, article_no, 시행일, similarity, source_url` 포함 | M | API 계약 테스트 (MF-06) |
| FR-SRC-04 | similarity 임계치 미달 결과는 `no_match` 상태로 응답 | S | `SIMILARITY_THRESHOLD` 환경변수. 수치는 **Phase 6 측정 후 확정**, 사전 숫자 주장 금지 (MF-07) | 단위 테스트 |
| FR-SRC-05 | `distance (내부) ↔ similarity=1-distance (외부)` 분리 계약 | M | 로그·audit 는 distance, API 응답은 similarity | 계약 테스트 (MF-07) |
| FR-SRC-06 | BM25 하이브리드 + RRF | W | 골든셋 측정 결과가 임계 미달인 경우에만 도입 결정 (사전 목표치 주장 금지) | Phase 2 |

### 2.5 답변 생성

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-GEN-01 | 검색 결과를 context 로 LLM 호출 | M | Qwen3 4B Ollama 경로로 응답 생성 | 통합 테스트 |
| FR-GEN-02 | 모든 주장에 `[법령명 제N조]` 형식 인용 | M | system prompt 강제, 정규식 추출 가능 | 단위 테스트 |
| FR-GEN-03 | context 에 근거 없으면 "자료에서 확인되지 않습니다" 로 거절 | M | 거절 트리거 조건 명세 | 평가 (must_refuse) |
| FR-GEN-04 | 답변에 **법률 자문 아님** 고지 포함 | M | 응답 포맷에 고정 문구 | 포맷 테스트 |
| FR-GEN-05 | LLM Provider 교체 가능 (Ollama / Claude API) | M | `LLM_PROVIDER` 설정으로 전환, 동일 인터페이스 | 통합 테스트 |

### 2.6 인용·근거 검증

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-VER-01 | **3계층 citation 검증** (MF-06) | M | (a) `chunk_id ∈ retrieved_set` (b) `version 의 시행일 ≤ as_of < 종료일` (c) 인용 발췌가 chunk.text 부분집합(옵션) | 단위 테스트 |
| FR-VER-02 | hallucinated citation 발견 시 최대 1회 재생성 → 그래도 실패시 안전 응답 | M | 응답에 `grounding_ok`, `state ∈ {ok, grounding_failed}` | 통합 테스트 |
| FR-VER-03 | 모델이 **서버 라벨 `[[N]]`** 과 **자연 인용 `[법령명 제N조]`** 둘 다 지원 | M | 추출기가 두 포맷 모두 파싱, 서버가 version/source_url 로 확장 | 단위 테스트 (MF-06) |

### 2.7 API

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-API-01 | `GET /health` | M | 200 OK, DB·Ollama·임베딩 로더 상태 + 활성 색인 model_version 반환. 시크릿 노출 금지 | 단위 테스트 |
| FR-API-02 | `POST /query` — 질문→답변+인용+출처 | M | 요청·응답 스키마: `docs/ARCHITECTURE.md §7.1` | 계약 테스트 |
| FR-API-03 | `POST /ingest` (raw_ingest 트리거) + `POST /index/build` (index_build 트리거) | M | 응답: `{job_id, status, kind}` (MF-09) | 계약 테스트 |
| FR-API-04 | `GET /ingest/{job_id}` — 수집 상태 조회 | M | 응답: `{status, kind, step, attempt, counts, error?}` (MF-05) | 계약 테스트 |
| FR-API-05 | 입력 제한 (`q` 길이, `k` 범위, `as_of` 범위, `provider` 허용값) | M | 위반 시 422 | 계약 테스트 |
| FR-API-06 | 로컬 단일 사용자 전제 — `/ingest`/`/index/build` 는 기본 `127.0.0.1` 바인딩, CORS 비활성 | M | 설정으로 개방 시 명시적 opt-in | 통합 테스트 |

### 2.8 평가

| ID | 요구사항 | 우선순위 | 수용 기준 | 검증 방법 |
|---|---|---|---|---|
| FR-EVAL-01 | 30 문항 이상 골든 JSONL (`eval/dataset.jsonl`) | M | ID·질문·as_of·gold_citations·expected_phrases·must_refuse 포함 | 리뷰 |
| FR-EVAL-02 | `retrieval@k`, `citation_precision`, `citation_recall`, `expected_phrase_hit`, `refusal_accuracy` 계산 스크립트 | M | `python eval/run.py --dataset eval/dataset.jsonl` 로 실행 가능, 결과 `eval/runs/<ts>.json` | 통합 테스트 |
| FR-EVAL-03 | Claude API faithfulness 샘플링 | S | 10% 샘플, 비용 로그 기록 | Phase 2 |

## 3. 비기능 요구사항 (NFR)

| ID | 분류 | 요구사항 | 수용 기준 |
|---|---|---|---|
| NFR-OBS-01 | 관측성 | 구조화 로깅 (JSON) | 모든 요청에 `request_id`, 모든 수집에 `job_id` |
| NFR-OBS-02 | 관측성 | 답변 감사 로그 (`answer_audit`) | 질문·as_of·retrieved_ids·model·prompt_hash·answer·grounding_ok 저장 |
| NFR-REP-01 | 재현성 | 동일 원문해시+모델버전 재색인은 동일 결과 | idempotency 테스트 |
| NFR-REP-02 | 재현성 | 모든 답변 로그에 프롬프트·모델·검색 파라미터 버전 기록 | `answer_audit` 필드 |
| NFR-SEC-01 | 보안 | 시크릿을 코드·compose 에 하드코딩하지 않음 | `.env` 주입, `.env.example` 만 커밋 |
| NFR-SEC-02 | 보안 | Prompt injection 차단 — retrieved 문서 내 "지시"를 명령으로 해석하지 않음 | system prompt 격리, 테스트 케이스 |
| NFR-SEC-03 | 보안 | 로그에 질의 본문 PII 마스킹 토글 (기본 OFF, 운영 ON) | 설정 |
| NFR-PRI-01 | 개인정보 | 사용자 질의는 로컬 DB 에만 저장, 외부 LLM Provider 사용 시 사전 동의 플래그 필요 | `.env` + 런타임 체크 |
| NFR-DAT-01 | 데이터 | 법령 원문·메타데이터는 공식 출처에서만 수집, 저작권 표기 유지 | 수집 어댑터에 표기 |
| NFR-PERF-01 | 성능 | p95 응답 지연 수치 **측정만**, 목표 수치 사전 주장 금지 | `docs/evaluation/` 에 기록 |
| NFR-RES-01 | 자원 | GPU 없는 환경에서 수집·DB·단위 테스트 통과 | CI 또는 CPU 모드 |
| NFR-RES-02 | 자원 | GTX 1660 SUPER(6GB) 에서 임베딩 생성 가능 — 측정만, OOM 시 CPU fallback | `docs/evaluation/` |
| NFR-REL-01 | 복원력 | Ollama 다운 시 `/query` 는 500 대신 명시적 503 + 사유 | 통합 테스트 |
| NFR-REL-02 | 복원력 | DB 재시작 시 앱 재연결 | 통합 테스트 |
| NFR-REL-03 | 복원력 | FastAPI 프로세스 재시작 시 `running` job 이 `orphaned` 로 복구 가능 | 통합 테스트 (MF-05) |
| NFR-CONF-01 | 설정 | 길이·토큰 Config 불변식 (§ARCHITECTURE §11) 를 Settings 생성 시 assert | 단위 테스트 (MF-08) |
| NFR-CONF-02 | 설정 | 임베더 호출 토큰 수가 상한 초과시 조용한 truncation 금지, 명시적 실패 | 단위 테스트 (MF-08) |
| NFR-GPU-01 | 자원 | GPU 동시 사용 lock — Ollama 생성과 BGE 임베딩이 동시에 GPU 점유 금지 | 통합 테스트 |
| NFR-SRC-01 | 외부 호출 | 수집 URL 은 `https://www.law.go.kr/` allowlist, redirect 최종 host·content-type·응답 크기 검증 | 단위 테스트 |
| NFR-LIC-01 | 라이선스 | 공식 이용 조건 미확인 시 원문 **재배포** 및 외부 provider 전송 차단 (opt-in 플래그 분리) | 통합 테스트 |
| NFR-AUDIT-01 | 감사 | 답변 audit 보존 기간·삭제 정책을 `.env` 로 설정 (기본 90일), 만료 시 자동 삭제 또는 마스킹 | 통합 테스트 |

## 4. 제약 / 가정

- **프레임워크**: LangChain / LangGraph / LlamaIndex 금지 (MVP).
- **외부 API**: 국가법령정보센터 Open API 는 `OC` 발급 완료 전에는 테스트 키(`OC=test`) 또는 stub 어댑터로 개발.
- **라이선스**: 수집 데이터 재배포 조건은 **구현 전에 재확인** 필요 (01_lawgokr_api.md §2 확인 못 한 것).
- **하드웨어**: GTX 1660 SUPER, 6GB VRAM — Qwen3 4B Q4 기준 적재 가능으로 **추정**, 실측 전까지 보장 아님.

## 5. 요구사항 ↔ 설계 추적

각 FR/NFR 은 `docs/ARCHITECTURE.md` 의 모듈·DB 필드·API 와 매핑된다. 추적표는 ARCHITECTURE §9 에 둔다. Phase 별 테스트는 `docs/evaluation/` 에서 요구사항 ID 로 역추적한다.

## 6. 성공 판정 (MVP Done 정의)

아래가 모두 충족될 때 MVP 완료로 본다.

1. `make up` 으로 PostgreSQL+pgvector 가 뜨고 `alembic upgrade head` 성공.
2. `POST /ingest` 로 **근로기준법·최저임금법·남녀고용평등법·근로자퇴직급여 보장법 4개** 수집 완료 (수집 완료는 `job.status=done`).
3. `eval/dataset.jsonl` 30 문항 모두에 대해 `python eval/run.py` 실행 성공, 결과 JSON 산출.
4. 수치가 포함된 `docs/evaluation/mvp_baseline_<date>.md` 가 커밋되어 있다 (실측값, 비교 대상, 하드웨어·Ollama 버전·모델 태그 명시). 환경 베이스라인(`docs/evaluation/env_baseline_2026-12-12.md`)과 동일 포맷.
5. `docs/learning/` 에 Phase 1–6 각 최소 1 개의 학습 노트.
6. Claude 와 Codex 가 승인한 리뷰 노트 (`docs/review/`) 존재.

**MVP 완료는 "숫자가 좋음" 이 아니라 "숫자가 재현 가능하게 측정됨" 이다.**
