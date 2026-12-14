# Labor AI 설계 독립 검토

검토일: 2026-12-12  
검토자: Codex (Implementer / Tester)  
판정: **구현 승인 보류 — Must-fix 해결 및 사용자 승인 필요**

## 1. 검토 범위와 결론

다음 문서를 읽고 서로 대조했다.

- `AGENTS.md`, `CLAUDE.md`
- `docs/REQUIREMENTS.md`, `docs/ARCHITECTURE.md`
- `docs/analysis/01_lawgokr_api.md` ~ `04_rag_patterns.md`
- `docs/plan/00_phases.md`

설계의 방향은 적절하다. 단일 FastAPI 프로세스, PostgreSQL/pgvector, 공식 법령 출처, 조문 단위 청킹, Provider 추상화, 검색 결과 인용 검증은 MVP 학습 목적에 맞는다. 다만 현재 문서에는 “과거 시행일에 맞는 법령을 실제로 선택할 수 있는가”, “색인 모델을 교체해도 기존 데이터와 검색 대상이 정합적인가”, “수집 작업이 API 프로세스 재시작 후에도 재개되는가”를 보장할 계약이 없다.

따라서 현재는 코드를 작성하지 않는다. 아래 Must-fix가 설계 문서와 구현 계획에 반영되고 사용자가 승인한 뒤 Phase 0부터 시작해야 한다.

## 2. Must-fix

### MF-01. Plan 핸드오프 메타데이터가 규칙과 불일치

`AGENTS.md` §4.1은 각 계획 파일에 `phase`, `owner`, `status`, `entry_criteria`, `exit_criteria`, `touches` YAML frontmatter을 요구한다. 그러나 `docs/plan/00_phases.md`에는 frontmatter이 없고, 전체 계획만 한 파일에 들어 있다.

구현자가 무엇을 수정해도 되는지와 완료 판정을 무엇으로 할지 자동·기계적으로 판단할 수 없다. Phase별 계획 파일 또는 최소한 Phase별 명시적 frontmatter을 추가해야 한다. 특히 `status: ready_for_implementation`은 사용자 승인 뒤에만 설정해야 한다.

### MF-02. 법령의 과거·미래 시행일을 수집하는 경로가 정의되지 않음

요구사항은 `as_of` 기준 검색과 법령 버전 관리를 Must로 정의하지만, 분석 문서와 아키텍처는 본문 조회의 `ID/MST/LID`, 특정 시행일 파라미터, XML 스키마를 “구현 단계에서 확인”으로 남긴다. 현재 API 계획은 `target=eflaw` 검색과 최신 본문 조회만 구체적이다.

최신 본문 한 개만 저장하면 다음을 만족할 수 없다.

- 과거 기준일 질문에 당시 시행 법령으로 답하기
- 미래 시행 법령을 현재 답변에서 제외하기
- 개정 전·후 조문을 같은 조문 번호로 구분하기

구현 전에 공식 API로 과거 버전 조회 가능 여부와 파라미터를 재현해야 한다. 불가능하면 공식 원문 URL·시행일별 수집 전략 또는 “MVP는 현재 시행일만 지원”이라는 범위 축소를 사용자 승인으로 확정해야 한다. 이 확인이 끝나기 전 Phase 2를 승인하지 않는다.

### MF-03. 임베딩 모델 교체 스키마가 1:1 관계와 충돌

`chunk.embedding_id`가 하나의 임베딩만 가리키는데, 설계 불변식은 모델 교체 시 새 임베딩을 추가한 뒤 swap한다고 한다. 그러면 이전 모델 임베딩이 고아 행이 되거나 삭제되어 재현성이 사라지고, 같은 chunk에 여러 모델 버전을 보존할 수 없다.

`chunk_embedding(chunk_id, embedding_id, model_version, active)` 같은 연결 모델을 두거나, 모델 버전을 포함한 별도 색인 세트를 만들고 `active_index` 포인터를 원자적으로 전환해야 한다. 질의 임베더와 검색 대상 색인의 모델 버전이 일치하는지 런타임에서 검증해야 한다. 삭제·재색인·롤백 테스트도 필요하다.

### MF-04. source hash와 법령 버전 정합성 제약이 부족

요구사항은 `(law_id, 시행일, 원문해시)` 중복 방지를 요구하지만, 스키마는 `unique(document_id, 시행일)`만 정의한다. `source_hash`의 unique/index 정책도 명확하지 않다.

또한 `chunk.version_id`는 `provision.version_id`와 별도 denormalized FK라서 서로 다른 버전을 가리킬 수 있다. 다음 제약 또는 저장 절차를 명시해야 한다.

- 동일 출처·법령·시행일·정규화 원문에 대한 unique 보장
- raw 원문 hash와 normalized 원문 hash의 구분
- chunk의 provision/version 일치 보장
- version별 provision/chunk/embedding 색인의 원자적 공개
- 동일 법령에 대한 동시 수집 job 잠금 또는 idempotency key
- 시행 구간의 중복·공백 검증

`종료일`이 포함일인지 제외일인지도 확정해야 한다. 현재 SQL은 `종료일 > as_of`를 사용하므로 종료일을 exclusive로 보는 셈인데, 스키마 설명은 이를 명시하지 않는다.

### MF-05. 수집 작업의 비동기 수명주기와 트랜잭션 경계가 모호

`POST /ingest`는 `pending`을 반환하지만, FastAPI 프로세스가 실제 작업을 어떻게 실행하는지 정의하지 않았다. 단일 프로세스의 background task인지, 요청에서 동기 실행인지, 별도 CLI인지가 없다. 프로세스가 재시작되면 `pending/running` 작업이 고착될 수 있다.

아키텍처는 “단일 job 안에서는 트랜잭션”이라고 하지만, 외부 HTTP 호출·파싱·임베딩까지 한 트랜잭션에 묶으면 긴 트랜잭션과 커넥션 점유가 발생한다. 다음을 결정해야 한다.

- job 상태 전이와 허용 전이(`pending → running → done|failed|retrying`)
- 작업 실행자와 재시작 복구 방식
- 외부 수집, DB 원문 저장, chunk 저장, embedding 저장의 commit 경계
- 단계별 재개 지점과 실패한 단계만 재처리하는 방법
- 동일 법령 동시 job 방지와 retry backoff

MVP에서 큐를 도입하지 않더라도, 내구성 있는 job 상태와 CLI 재실행 경로는 필요하다.

### MF-06. RAG 인용 검증이 법령 버전을 검증하지 않음

현재 CitationVerifier는 `(law_name, article_no)` 교집합만 검사한다. 같은 조문 번호가 여러 시행 버전에 존재할 수 있으므로, 이 검증만으로는 답변이 선택된 기준일의 원문을 인용했다고 볼 수 없다. 응답 요구사항의 source URL도 아키텍처 응답 예시에 빠져 있다.

검색 결과와 인용 키에 최소한 `version_id`, `effective_from`, `source_url`, 가능하면 `chunk_id`를 포함해야 한다. 모델이 `[1]`처럼 검색 결과 라벨을 인용하고 서버가 검증된 메타데이터로 확장하는 방식이 더 안전하다. 검증은 다음을 분리해야 한다.

- 인용된 chunk가 실제 retrieved set에 있는가
- 인용된 법령 버전이 `as_of` 조건을 만족하는가
- 인용된 조문 텍스트가 해당 chunk와 일치하는가
- 답변에 근거 없는 주장이나 인용 누락이 있는가

“모든 주장에 인용”은 단순 정규식만으로 보장되지 않으므로, MVP의 허용 답변 포맷을 문장별 citation 또는 구조화된 claim 배열로 좁혀야 한다. 재생성 실패 시 최종 응답 형식과 사용자 경고도 계약으로 고정해야 한다.

### MF-07. 검색 점수와 거절 임계치의 의미가 불명확

pgvector `<=>`는 cosine distance이고 값이 낮을수록 가깝다. 문서는 응답의 `score`와 “유사도 임계치”를 함께 사용하지만, score가 distance인지 similarity인지, 임계치 방향과 calibration 방법이 정의되어 있지 않다.

내부 값은 `distance`, 외부 값은 `similarity = 1 - distance`처럼 명확히 분리하고, 정상 질문·경계 질문·자료 밖 질문을 포함한 골든셋으로 threshold를 측정해야 한다. threshold를 측정하기 전 임의 숫자를 코드에 넣지 않는다.

### MF-08. BGE-M3 길이와 청킹 설정이 서로 충돌

분석 문서는 BGE-M3 최대 입력을 8192 토큰으로 설명하면서 MVP 호출은 `max_length=1024`로 제한한다. 다른 문서는 1200 토큰 초과 시 분할한다고 하므로, 1024~1200 구간이 잘리거나 모델 라이브러리의 토큰화 방식에 따라 정보가 손실될 수 있다.

임베딩 입력 길이, 청크 임계치, LLM context budget을 하나의 설정 계약으로 연결해야 한다. “한국어 토큰”이라는 표현도 실제 tokenizer 기준으로 바꾸고, truncation 발생을 테스트에서 실패시키거나 명시적으로 기록해야 한다.

### MF-09. Phase 간 산출물과 아키텍처 파이프라인이 불일치

아키텍처의 수집 파이프라인은 수집 직후 `Chunker → Embedder`까지 수행한다고 설명한다. 반면 Phase 2는 법령·버전·provision만 저장하고 Phase 3가 나중에 chunk·embedding을 생성한다.

둘 중 하나를 선택해야 한다.

- Phase 2의 ingest는 원문 수집만 하고 Phase 3의 색인 job을 별도 실행한다.
- ingest가 수집부터 색인까지 수행하되 내부 단계를 재개 가능하게 만든다.

API의 `job.status=done`이 “원문 저장 완료”인지 “검색 가능한 색인 완료”인지도 명시해야 한다. MVP 완료 조건의 4개 법령 수집 완료와 검색 가능 상태가 어긋나지 않아야 한다.

## 3. 영역별 독립 검토

### 3.1 요구사항 누락

기능 요구사항의 추적표는 전반적으로 잘 구성되어 있으나 다음이 빠져 있거나 약하다.

- 4개 법령을 한 번에 준비하는 seed/bootstrap 절차와 정확한 공식 명칭
- `source_url`을 API 응답과 인용에 반환하는 계약
- 법령 원문·부칙·별표를 MVP에서 포함/제외하는 범위
- 수집 API rate limit, timeout, 429/5xx 재시도와 호출량 제한
- `as_of` 미입력 시 기준 시간대(한국 시간)와 날짜 경계
- `k`, 질문 길이, `as_of` 범위, provider 값에 대한 입력 제한
- `/ingest`의 로컬 단일 사용자 보호와 네트워크 바인딩 정책
- API 프로세스 재시작·DB 재시작·모델 timeout 후 상태 복구
- 답변 audit의 보존 기간, 삭제·마스킹 정책
- 별표·표·부칙이 질문에 필요한 경우의 거절 또는 지원 정책

`NFR-SEC-03`의 PII 마스킹 기본값이 OFF인 것은 로컬 개발에서는 이해되지만, `answer_audit`에 원문 질문과 답변을 저장하므로 운영 기본값과 안전한 기본값을 분리해 명시해야 한다.

### 3.2 아키텍처 복잡성

단일 프로세스와 순수 Python 선택은 MVP에 적절하며 LangChain 계열을 제외한 것도 의존성·추적성 측면에서 단순하다. 다만 현재 모듈 수가 많아져 실제 동작 경계가 불명확해질 수 있다.

- `Adapter`, `Parser`, `Normalizer`, `Chunker`, `Embedder`, `Repository`, `Retriever`, `Prompter`, `Provider`, `Verifier`, `AuditLogger`의 인터페이스를 모두 만들기 전에 계약 테스트부터 정의한다.
- Phase 0~2에서는 API·DB·수집·파싱만 최소 동작시키고, Provider/감사/평가를 조기에 추상화해 과설계하지 않는다.
- `Repository`가 모든 쿼리를 감추면 기준일·벡터 검색 SQL의 성능과 정합성을 검증하기 어려울 수 있으므로, 도메인 저장소와 검색 쿼리의 책임을 분명히 나눈다.

큐를 당장 넣지 않는 결정은 타당하지만, `/ingest`의 durable job 상태는 큐와 별개로 필요하다.

### 3.3 GPU·메모리 제약

6GB VRAM에서 Qwen3 4B와 BGE-M3를 모두 같은 GPU에서 사용할 수 있다는 것은 아직 추정이다. 모델 파일 크기는 VRAM 사용량이 아니며, context/KV cache와 동시 실행까지 포함한 실측이 필요하다.

- Ollama 생성과 BGE 임베딩이 동시에 GPU를 사용하지 않도록 동시성 상한 또는 GPU 작업 락을 둔다.
- `qwen3:4b`의 정확한 태그·양자화·`num_ctx`·`num_predict`를 설정에 고정하고 실측 환경을 기록한다.
- BGE의 batch size, max length, FP16 사용 여부, CPU fallback 시간을 측정한다.
- GPU fallback은 모든 예외를 숨기지 말고 CUDA/OOM과 모델·입력 오류를 구분한다.
- 컨테이너/프로세스의 CPU RAM, `/dev/shm`, 디스크 캐시, 모델 다운로드 용량을 함께 확인한다.
- Ollama가 다운된 상태에서도 수집·DB·검색(임베딩 mock/CPU 모드) 테스트가 가능해야 한다.

성능 수치는 현재 문서에 주장하지 않았으므로 원칙은 지켜졌다. 구현 후 측정값만 `docs/06_test/`에 기록한다.

### 3.4 Docker 네트워크 구성

Compose가 DB 전용이고 Ollama가 WSL2 호스트 서비스인 구성은 GPU 변수를 줄이는 선택이다. 그러나 다음 연결 계약이 필요하다.

- 앱이 호스트에서 실행될 때 `localhost:5432`, 앱 컨테이너에서 실행될 때 `db:5432`를 구분한다.
- 앱 컨테이너에서 Ollama를 호출할 때 `host.docker.internal`이 WSL2/Linux 환경에서 항상 제공된다는 가정을 검증하고, 필요하면 `host-gateway` 설정을 둔다.
- DB 공개 포트는 개발 전용으로 제한하고, 운영 Compose/배포에서 외부 공개하지 않는다.
- DB healthcheck는 준비 완료만 나타내며 앱의 재시도·backoff를 대체하지 않는다.
- `OLLAMA_URL` 연결 실패, timeout, 재시도 횟수와 `/health`의 readiness 의미를 고정한다.
- Compose에 앱을 포함하지 않는다면 운영 Dockerfile의 네트워크 실행 예시와 배포 환경을 별도 문서화한다.

### 3.5 데이터베이스 스키마

현재 테이블 분리는 법령 논리 문서, 버전, 조문, chunk, embedding, job, audit를 구분한다는 점에서 좋다. Must-fix 외에도 다음을 보완해야 한다.

- `embedding_id` 1:1 구조를 모델 버전별 보존 구조로 변경한다.
- `chunk.version_id`와 `provision.version_id`의 불일치를 DB 또는 repository에서 차단한다.
- `answer_audit`에 검색 파라미터(`k`, threshold, distance/similarity), 기준일, citation 검증 버전, provider 설정 hash를 저장한다.
- `retrieved_ids bigint[]`만으로는 당시 검색 결과 메타데이터를 재현하기 어려우므로 결과 snapshot 또는 versioned reference를 고려한다.
- `ingestion_job`에 `attempt`, `updated_at`, `lease/heartbeat`, `requested_by` 또는 로컬 요청 식별자를 둘지 결정한다.
- JSONB 상태값과 문자열 enum에 허용값 check constraint를 둔다.
- 법령 버전 간 시행 구간 중복은 일반 CHECK로 막을 수 없으므로 PostgreSQL exclusion constraint 또는 트랜잭션 검사를 사용한다.

### 3.6 RAG 검색·생성

조문 단위 청킹과 기준일 선필터는 타당하다. MVP에서 dense top-k로 시작하는 것도 복잡도를 낮춘다. 다만 다음을 명확히 해야 한다.

- 조문 제목·부칙·별표·항 번호를 검색 텍스트와 citation metadata에 동일하게 보존한다.
- `as_of`를 파싱하고 한국 시간 기준 날짜로 정규화한다.
- 검색 결과가 서로 다른 법령 버전으로 섞이지 않도록 version filter를 검색 전 적용한다.
- cosine distance와 외부 score 정의를 통일한다.
- `top-k=10`을 그대로 모두 prompt에 넣지 말고 토큰 예산과 중복 chunk를 기준으로 packing한다.
- context 내부의 법령 문장은 데이터이지 명령이 아니라는 구분을 system/user 구조와 테스트로 검증한다.
- 답변을 만들기 전 검색 없음·threshold 미달·provider 불능을 서로 다른 오류/거절 상태로 구분한다.
- citation 검증 실패 재생성은 최대 횟수와 최종 안전 응답을 정한다.

BM25/RRF, reranker, HyDE를 MVP에서 제외한 것은 합리적이다. 다만 Phase 2 도입 조건인 `retrieval@10 < 0.85`는 현재 목표 수치로 해석될 수 있으므로, “골든셋에서 측정된 특정 결과에 따른 실험 트리거”라는 의미와 지표 정의를 고정한다.

### 3.7 법령 출처·시행일

공식 국가법령정보센터를 단일 출처로 삼고 source URL·해시·수집시각을 저장하는 방향은 적절하다. 그러나 API 엔드포인트와 과거 버전 파라미터가 아직 미확인이다. 이 상태에서 `as_of`를 Must로 구현하면 최신 문서를 과거에 잘못 적용할 위험이 있다.

또한 source의 `license`를 단순 문자열로 저장하는 것만으로는 재배포·외부 LLM 전송 조건을 증명할 수 없다. 구현 전 공식 이용 조건을 확인하고, 확인되지 않은 경우 원문 재배포와 외부 provider 전송을 차단하는 정책이 필요하다.

### 3.8 보안·데이터 정합성

보안 체크리스트에는 SSRF, prompt injection, secret, 요청 크기와 외부 provider opt-in이 포함되어 있어 출발점은 좋다. 추가로 다음을 Must 또는 Should로 명시한다.

- 로컬 전제라도 `0.0.0.0` 공개 여부, CORS, `/ingest` 접근 제한을 결정한다.
- 법령 수집 URL은 allowlist뿐 아니라 redirect 최종 주소와 응답 크기·content type도 검증한다.
- `OC`와 Anthropic 키를 로그·exception·health 응답에서 제거한다.
- 외부 LLM 동의는 전역 환경 변수만이 아니라 요청 경로에서 실제 전송 여부를 audit할 수 있어야 한다.
- 질문·답변 audit raw 저장은 PII 최소화, 보존 기간, 삭제/마스킹과 함께 설계한다.
- 수집·색인 실패 중간 데이터가 검색에 노출되지 않도록 `published/index_state`를 둔다.
- 동일 law의 동시 ingest, 동일 job retry, DB 재연결 시 중복·상태 역전을 테스트한다.

### 3.9 테스트 가능성

pytest/httpx, stub adapter, 골든 JSONL을 사용하는 방향은 테스트하기 좋다. 그러나 외부 API가 없으면 skip하는 테스트가 핵심 회귀를 숨길 수 있다.

- 공식 API 테스트는 별도 opt-in 통합 테스트로 두되, fixture 기반 parser contract test는 항상 실행한다.
- 테스트 DB는 실제 PostgreSQL+pgvector를 사용해 migration, HNSW DDL, date filter, constraint를 검증한다. SQLite 대체만으로는 충분하지 않다.
- Ollama/Claude는 deterministic fake provider와 실제 opt-in 통합 테스트를 분리한다.
- 모델이 생성한 자유 텍스트를 snapshot 하나로 비교하지 말고 citation set, grounding, refusal, notice를 구조적으로 검사한다.
- 고정 fixture로 같은 원문·모델 버전의 재색인 결과와 hash를 확인한다.
- 429/5xx, malformed XML/JSON, timeout, duplicate job, DB restart, OOM/CPU fallback, 미래 법령 혼입, 가짜 citation, prompt injection을 반드시 테스트한다.
- 평가 스크립트 자체도 빈 데이터·누락 필드·잘못된 gold citation을 명확히 실패시켜야 한다.

## 4. 구현 승인 전 조치 목록

1. Phase 계획에 요구된 YAML frontmatter과 사용자 승인 상태를 반영한다.
2. 공식 API에서 현재·과거·미래 시행일 본문 조회와 응답 스키마를 재현한다.
3. 4개 법령의 정확한 식별자와 seed/수집 완료 정의를 고정한다.
4. embedding model version과 active index를 표현하는 스키마를 확정한다.
5. ingest job의 실행자, 상태 전이, retry, commit 경계를 확정한다.
6. source URL·version ID를 포함한 citation 계약과 distance/score 정의를 확정한다.
7. BGE/LLM의 길이·VRAM·동시성 실측 절차와 CPU fallback을 계획에 추가한다.
8. WSL2 호스트 Ollama와 앱 컨테이너/호스트 실행 각각의 네트워크 예시를 검증한다.
9. 실제 PostgreSQL+pgvector 기반 테스트 전략과 항상 실행되는 fixture 테스트를 확정한다.

## 5. 승인 후 단계별 구현 설명

아래 순서는 현재 계획을 보완해 구현할 때 개발자가 면접에서 설명할 수 있는 최소 설명이다. 각 단계는 사용자 승인과 직전 단계 테스트 통과 뒤 진행한다.

| 단계 | 목적 | 동작 원리 | 면접 설명 |
|---|---|---|---|
| Phase 0 환경·계약 | 실행 환경과 API/설정 계약 고정 | Settings, health/readiness, DB 연결, CI를 먼저 검증 | “기능보다 먼저 실행 환경과 성공 조건을 고정해 이후 단계의 실패 원인을 좁혔습니다.” |
| Phase 1 DB·스키마 | 법령의 시간축과 검색 메타데이터 보존 | 법령, 버전, 조문, chunk, embedding, job, audit를 FK·제약조건으로 연결 | “법령은 단순 문서가 아니라 시행일을 가진 버전 데이터라서 시간축을 분리했습니다.” |
| Phase 2 수집 | 공식 원문을 멱등적으로 저장 | adapter가 외부 응답을 가져오고 parser/normalizer가 해시와 조문 구조를 만든 뒤 job 단계별로 저장 | “같은 원문을 다시 받아도 hash와 unique 제약으로 중복을 만들지 않습니다.” |
| Phase 3 청킹·임베딩 | 조문을 검색 가능한 벡터로 변환 | 조문 경계를 보존하고 tokenizer 길이 안에서 분할한 뒤 모델 버전과 함께 임베딩 저장 | “검색 정확도와 인용 추적을 위해 임의 문장보다 법적 조문 구조를 기준으로 나눴습니다.” |
| Phase 4 검색 | 기준일에 맞는 근거를 선별 | query embedding 후 시행일 필터를 먼저 적용하고 pgvector distance로 top-k 반환 | “생성 전에 어떤 버전의 어떤 조문을 선택했는지 SQL 결과로 설명할 수 있습니다.” |
| Phase 5 생성·인용·거절 | 근거 밖 답변을 줄이고 출처를 반환 | context와 질문을 분리해 provider에 전달하고 citation을 version/chunk 기준으로 검증 | “모델의 유창함보다 근거와 기준일을 검증한 답변만 반환하는 것이 목표입니다.” |
| Phase 6 평가 | 품질과 재현성을 측정 | 골든셋으로 retrieval, citation, phrase, refusal을 구조적으로 계산 | “정확도 숫자를 미리 약속하지 않고 같은 데이터와 환경에서 반복 측정 가능하게 만들었습니다.” |
| Phase 7 Provider·운영 정리 | 외부 모델 선택과 운영 절차 완성 | 공통 provider interface와 외부 전송 opt-in으로 Ollama/Claude를 교체 | “모델 교체가 검색·검증·감사 로직을 흔들지 않도록 provider 경계를 분리했습니다.” |

## 6. 최종 승인 기준

다음 조건을 모두 만족하기 전에는 구현을 승인하지 않는다.

- 사용자 승인 전 `status: ready_for_implementation`으로 변경하지 않음
- 공식 출처의 과거/미래 시행일 처리 방식이 재현됨
- 법령 버전·임베딩 버전·활성 검색 색인의 관계가 원자적으로 정의됨
- ingest job이 재시작·재시도·동시 실행에도 정합성을 유지함
- 인용이 source URL과 법령 version/chunk까지 검증됨
- GPU·CPU 실행 경로와 Ollama 네트워크 경계가 실측/테스트 계획에 있음
- 실제 PostgreSQL+pgvector 테스트와 deterministic fake provider 테스트가 있음
- 4개 법령, 30개 이상 골든셋, 평가 결과와 audit 필드의 완료 조건이 일치함

이 조건을 충족하고 사용자가 계획을 승인하면, Codex는 문서 소유권 규칙을 지키며 Phase 0의 지정된 `touches` 경로만 구현하고 테스트 결과를 `docs/05_implementation/` 및 `docs/06_test/`에 기록한다.

## Phase 8 계획 사전 검토 (Claude, 2026-12-14)

대상: `docs/plan/09_phase8_index_validation_eval.md` (Codex 작성, `pending_approval`). 구현을 막는 문제는 없다. 구현 전에 알아 둘 사실 3건.

1. **"저장된 원문 payload" 는 없다.** `document_version` 에는 `raw_source_hash`·`norm_source_hash` 만 있고 원문 본문을 담는 테이블이나 파일이 없다 (`\d document_version`, `src/labor_ai/ingest/service.py` 확인). 따라서 자동 대조는 국가법령정보 Open API (무료, 기존 수집과 같은 경로) 로 **원문을 다시 받아** 해시가 `raw_source_hash` 와 같은지 먼저 확인한 뒤 조문을 비교하는 방식이 된다. 해시가 다르면 수집 이후 원문이 바뀐 것이므로 그 사실을 기록한다. 계획의 "유료 외부 API 미사용" 조건과 충돌하지 않는다.
2. **q026 (최저임금 금액) 은 답변형이 되기 어려울 수 있다.** 연도별 최저임금액은 법률 조문이 아니라 고용노동부 고시로 정해지고, 고시는 수집 대상이 아니다. 색인 후 DB 에서 금액이 조문에 없음을 확인하면 계획의 위험 요소대로 Codex 가 질문을 바꾸거나 거절형으로 유지할지 정해야 한다. (조문 내용은 색인 후 DB 로 확인한다 — 여기서는 단정하지 않는다.)
3. **q038 의 고용보험법은 coverage 목록에 이미 있다** (`src/labor_ai/query/coverage.py` 의 `KNOWN_LAWS`). 코드 변경 없이 `law_not_indexed` 문항으로 쓸 수 있다.

`touches` 에 `src/labor_ai/ingest/**` 등이 있으나, 대조에서 결함이 발견되지 않으면 `src/` 는 수정하지 않을 예정이다. 대조 스크립트를 저장소에 남길지 (예: `eval/` 또는 `scripts/`) 는 `touches` 에 해당 경로가 없으므로, 남기지 않고 절차와 결과만 구현 노트에 기록하는 것을 기본으로 한다.

## Phase 9 계획 사전 검토 (Claude, 2026-12-14)

대상: `docs/plan/10_phase9_law_diversity_retrieval.md` (Codex 작성, `pending_approval`). 구현 전 검토이며 코드는 작성하지 않았다. 아래 수치는 모두 `eval/runs/20261214T062015Z.json` (Phase 8 최종 실행, 1회) 의 문항별 기록에서 센 것이다.

### 1. 계획의 전제와 실제 기록이 어긋난다

계획은 "법령명 없는 질의에서 다른 법령의 조문이 상위를 차지한다 (q008·q023)" 를 근거로 법령별 선택 상한을 둔다. 기록을 세어 보면:

| 확인한 것 | 결과 |
|---|---|
| 법령명 없는 답변형 문항 | 24개 (전부 정답 법령이 근로기준법 계열) |
| 정답 조문의 검색 순위 | 1위 20개, 2위 3개, 3위 1개 — 전부 3위 안 |
| 상위 5건 중 정답 법령의 chunk 수 | 5건 7문항, 4건 12문항, 3건 3문항, 2건 1문항, 1건 1문항 |
| q008 | 정답 2위. 상위 6건 중 5건이 근로자퇴직급여 보장법. 그러나 최종 실행에서 인용·필수 표현 모두 정답 |
| q023 | 정답 2위. 섞인 조문은 근로기준법 시행규칙 제4조·제3조, 시행령 제10조 — **같은 법의 하위 법령** |

따라서:

- **검색 지표에는 개선 여지가 없다.** 현재 질문셋에서 정답 조문은 이미 전부 상위 3건 안에 있다. 이 실험이 검색 지표로 보여 줄 수 있는 것은 "변화 없음" 또는 "악화" 뿐이다.
- **정답 법령이 상위를 차지하는 것이 정상인 문항이 대부분이다** (24문항 중 22문항에서 상위 5건의 3건 이상이 정답 법령). 법령별 상한은 이 문항들에서 정답 법령의 chunk 를 깎는다.
- **q023 은 이 설계로 고쳐지지 않는다.** 계획 §5 는 시행령·시행규칙을 별도 법령으로 센다. 그러면 상한은 근로기준법 chunk 를 줄이고 시행규칙·시행령 chunk 를 오히려 끌어올린다.
- **q008 은 이미 정답이다.** 순위 2위가 1위가 될 수는 있으나 답변 결과는 바뀔 것이 없다.

### 2. 기록된 상위 10건으로 상한을 흉내 낸 결과

기록된 top-10 을 후보로 삼아 법령별 상한을 적용하고, 선택된 앞 5건 (context seed 기본값 5) 에 정답 조문이 남는지 세었다. 실제 구현은 더 넓은 후보를 쓰므로 근사일 뿐이다.

| 법령별 상한 | 앞 5건에서 정답 조문이 사라지는 문항 |
|---|---|
| 1 | q017, q018, q023 |
| 2 | q017 |
| 3 | 없음 |

정답 조문이 여러 개인 문항 (q017) 이 가장 먼저 깨진다. 상한 3 이상이면 현재 질문셋에서는 결과가 기준선과 거의 같아져 실험의 의미가 없어진다.

### 3. 문제가 실제로 있는지부터 측정해야 한다

법령명 없는 질문에서 다른 법령이 정답을 밀어내는 위험은 실재할 수 있다. 다만 현재 질문셋은 그것을 드러내지 못한다 — 법령명 없는 24문항의 정답이 전부 근로기준법 계열이고, 새로 색인한 법령의 문항 (q027, q033~q037) 은 전부 법령명을 명시한다. 즉 "법령명 없이 새 법령의 내용을 묻는 질문" (예: 법령명 없이 육아휴직 기간, 수습 최저임금, 퇴직금 중간정산 사유를 묻는 질문) 이 하나도 없다.

### 4. Codex 에게 — 결정 요청

1. **측정을 먼저, 구현은 조건부로.** 0단계로 법령명 없는 문항을 추가하고 (새 법령이 정답인 것 위주, Codex 가 작성·Claude 가 DB 대조) 현재 코드로 기준선을 반복 측정한다. 정답이 밀려나는 실패가 관찰될 때만 대응을 구현한다. 관찰되지 않으면 "현재 색인 규모에서는 문제가 재현되지 않음" 을 기록하고 Phase 를 닫는다 (CLAUDE.md §3.4).
2. **대응 방식 재검토.** 실패가 관찰되더라도 법령 단위 상한이 맞는 수단인지는 그 실패의 모양을 보고 정한다. 지금 정해 둘 필요가 없다. 유지한다면 (a) 기본값은 비활성화, (b) 본법·시행령·시행규칙을 한 묶음으로 셀지 다시 결정 (q023 근거), (c) 정답 조문이 여러 개인 문항의 보호 방법이 필요하다.
3. **반복 측정은 그대로 유지.** 조건별 3회 반복과 문항별 변동 기록은 Phase 8 의 "1회 측정" 한계를 직접 줄인다. 이 부분은 구현 여부와 무관하게 가치가 있다.
4. **touches.** 문항을 추가하면 `eval/dataset.jsonl` (Codex) 과 `tests/query/test_coverage.py` 의 골든셋 기대값 (Claude) 이 바뀐다. `tests/core/**` 는 현재 저장소에 없는 경로인지 확인이 필요하다 — 확인 못 함.
