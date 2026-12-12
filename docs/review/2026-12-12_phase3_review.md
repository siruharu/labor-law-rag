---
type: phase_review
phase: 3
date: 2026-12-12
author: Claude (Architect)
reviewee: Codex (Implementer)
target: docs/05_implementation/03_phase3.md, src/labor_ai/embedding/**, src/labor_ai/ingest/chunker.py, src/labor_ai/core/config.py, src/labor_ai/api/routes.py, tests/embedding/**, tests/ingest/test_chunker.py
verdict: 통과 (§7, 2026-12-12) — 재작업 2회. 이월 T1·T2·R7b → Phase 4
---

# Phase 3 리뷰 — Index Build

## 1. 재현 검증

Codex 구현 기록은 "Ollama 실서버 호출: 미실행" 이었다. Claude 가 실제 Ollama(WSL, `bge-m3:latest` 790764642607) 와 실제 DB(근로기준법 version 140·141) 로 돌렸다. 수치는 `docs/evaluation/bge_m3_ollama_2026-12-12.md §6`.

| 항목 | 결과 |
|---|---|
| `make check` | ✅ ruff·mypy(19 files), pytest 28 passed |
| 요청 계약 | ✅ `truncate:false`, `options.num_ctx/num_batch = 2048`, 특수 토큰 2개 예약 후 호출 전 실패 |
| config ↔ ARCHITECTURE §11 | ✅ 400 / 512 / 2048 로 정렬 |
| tokenizer 일치 | ✅ 실제 277 청크 전부 HF tokenizer 수 = Ollama `prompt_eval_count` |
| **실제 색인 `build(140)`** | ❌ **60 s ReadTimeout 으로 실패**, version 140 `index_state=failed` |
| timeout 만 올려 재시도 | done, 80.1 s, chunk·embedding·활성 link 각 277, `ready` |
| **같은 version 재색인** | ❌ 80 s 재임베딩 후 `pk_chunk_embedding_model` 위반, **`ready` → `failed` 로 강등** |
| 긴 조문 분할 (2586 토큰 합성 입력, 실제 tokenizer) | ❌ `chunk exceeds chunk_input_max_tokens` |

**현재 DB 상태**: version 140 은 임베딩·활성 link 가 정상이지만 마지막 재색인 실패로 `index_state=failed` 다. 재작업 후 다시 색인하면서 정리한다.

## 2. Must-fix

### P1. 버전 전체를 요청 1번으로 임베딩 → 실제 환경에서 timeout
- `IndexBuildService.build` 가 `embedder.embed([all chunks])` 를 한 번 호출. 277개 → 60 s httpx 기본 timeout 초과.
- 16개씩 나누면 요청당 1.6–6.1 s, 총 78.4 s 로 완료 (1회 측정).
- 조치: `EMBEDDING_BATCH_SIZE` (Config, 기본값은 측정 근거로 정하고 `docs/evaluation/` 에 기록) 로 분할. timeout 도 Config. 배치마다 진행 상황을 `job.counts` 에 반영 (긴 작업의 관측성). lease(10분) 가 배치 진행보다 짧아질 수 있으면 배치마다 lease 연장.
- 테스트: MockTransport 로 배치 수·순서 검증, 중간 배치 실패 시 job failed + 이미 만든 link 는 `active=false` 로 남음.

### P2. 재색인이 실패하고, 멀쩡한 버전을 `failed` 로 강등
- 기존 chunk 는 재사용하지만 `Embedding`·`ChunkEmbedding` 을 무조건 새로 insert → PK `(chunk_id, model_version)` 위반.
- 그 전에 전체 재임베딩(80 s)을 먼저 한다. 그리고 예외 처리에서 `index_state='failed'` 로 바꾼다. 검색은 `ready` 만 보므로 **재요청 한 번에 그 법령이 검색에서 사라진다.**
- 조치:
  - 같은 `model_version` 의 `chunk_embedding` 이 이미 있는 chunk 는 임베딩을 건너뛴다 (idempotent). 이미 `ready` 이고 모든 chunk 가 활성 link 를 가지면 job 을 바로 `done`.
  - 실패 시 버전 상태: **직전 상태가 `ready` 였으면 유지**하고 job 만 `failed`. `failed` 는 한 번도 ready 가 된 적 없는 버전에만.
  - 테스트: 성공 후 재색인 → embedding 수 불변, `ready` 유지. 재색인 중 실패 주입 → `ready` 유지.

### P3. 긴 조문 분할이 항상 실패 — 헤더 재삽입분을 예산에서 빼지 않음
- `TransformersTokenCounter.split` 은 `max_tokens - 2` 로 자르고, `Chunker` 가 두 번째 조각부터 `"{header} "` 를 다시 붙인다 → 헤더 토큰만큼 상한 초과 → `ValueError`.
- 재현: 2586 토큰 합성 조문 → 실패. 테스트 `test_long_provision_is_split_with_article_header` 는 가짜 tokenizer 라 통과.
- 근로기준법에는 400 초과 조문이 없어 아직 터지지 않았을 뿐, 다른 3개 법령·시행령에서 나올 수 있다.
- 조치: split 예산 = `chunk_input_max_tokens - 2 - header_tokens`. 실제 BGE-M3 tokenizer 로 경계 테스트 (모든 조각 ≤ 상한, 원문 문장 전부 보존). FR-CHK-02 는 "항 단위 서브청크" 이므로, 1차 분할은 이미 항 단위인 provision 이고 그래도 넘치면 토큰 윈도 — 현재 방향은 유지하되 문장 중간 절단을 줄이려면 문장 경계 우선 분할 (Should).

### P4. 청크 헤더 표기 `제43-2조` — 법령 표기는 `제43조의2`
- `article_no` 는 내부 키(`"43-2"`)이고, 사람이 읽는 표기는 `제43조의2` 다 (FR-CHK-01 "`제N조의M` 패턴", FR-CHK-02 "`제N조(제목)`").
- 영향: 임베딩 텍스트와 질문 표기 불일치("제43조의2 체불사업주 명단공개"), Phase 5 자연 인용 `[법령명 제N조의M]` 검증과 표기 불일치.
- 조치: `article_no` → 표시 문자열 변환 함수 하나 (Phase 5 인용 검증에서도 재사용).

### P5. `gpu_lock` 이 인스턴스마다 새로 생김
- `OllamaBgeM3Embedder(gpu_lock=None)` → `Lock()` 새로 생성. `from_settings` 가 요청마다 새 embedder 를 만들므로 **요청 간 직렬화가 없다.** Phase 5 LLMProvider 와도 공유할 수 없다.
- ARCHITECTURE §12: "Embedder 와 LLMProvider 모두 공유하는 프로세스 내부 lock". 테스트 `test_gpu_lock_blocks_second_embedding_call` 은 같은 인스턴스 안에서만 검증.
- 조치: 프로세스 전역 lock 1개 (모듈 수준 또는 `app.state`) 를 주입. 서로 다른 embedder 인스턴스 2개가 같은 lock 에 막히는 테스트.

### P6. `/health` 의 모델 버전 일치 확인 미구현 (exit_criteria)
- exit_criteria: "질의 임베더 model_version 과 활성 색인 model_version 이 `/health` 에서 일치 확인". 현재는 `settings.active_model_version` (정적 문자열 `"bge-m3"`) 을 그대로 반환.
- 조치: `/health` 가 DB 의 활성 `chunk_embedding.model_version` 집합을 조회해 embedder 의 model_version 과 비교한 결과를 반환 (`index_model_versions`, `embedder_model_version`, `match: bool`). FR-EMB-05 의 런타임 일치 검증과 같은 함수 재사용.

### P7. `model_version = "bge-m3"` — 모델이 바뀌어도 같은 이름
- ARCHITECTURE §3.1 `embedding.model_version`: "예: `BAAI/bge-m3@r0ff38af` — tokenizer revision 포함". 태그 `bge-m3:latest` 는 다시 pull 하면 다른 가중치가 될 수 있다. 이름이 같으면 MF-03 교체·일치 검증이 의미를 잃는다.
- tokenizer 도 `AutoTokenizer.from_pretrained("BAAI/bge-m3")` revision 미고정 (실측 시 `_commit_hash` 조회 불가).
- 조치: `model_version = "ollama:bge-m3@<digest 12자리>+tok:BAAI/bge-m3@<revision>"` 형태로 **Ollama digest + tokenizer revision** 을 포함. digest 는 `/api/show` 또는 `/api/tags` 에서 읽는다. tokenizer 는 `revision=` 고정 (Config).

## 3. Should

| ID | 내용 |
|---|---|
| S1 | `IndexBuildService.from_settings` 가 요청마다 tokenizer 를 로드 (실측 7.4 s). 앱 수명 동안 1회 로드 후 재사용. |
| S2 | chunk 를 `(provision_id, text)` 로 찾는다 → 청킹 규칙이 바뀌면 옛 chunk 가 활성 link 를 가진 채 남아 검색 중복. 버전 단위 재청킹 시 이전 chunk 정리 정책 필요 (P2 와 함께). |
| S3 | `prompt_eval_count` 불일치를 **즉시 실패**로 구현 — ARCHITECTURE §11 은 "경고 로그" 였다. 실측 불일치 0 이고, 실패가 조용한 잘림보다 안전하므로 **Codex 쪽 동작을 채택**, ARCHITECTURE 를 수정함. |
| S4 | 청크 헤더에 법령명이 없다. MVP 대상이 4개 법령이라 "퇴직금" 같은 질문에서 법령 구분 신호가 본문에만 있다. 넣을지는 Phase 6 평가로 판단 (지금 추가 강제하지 않음). |
| S5 | index_build job 생성에 Phase 2 와 같은 동시 생성 경쟁 처리(IntegrityError → 기존 job) 없음. |

## 4. 이월 항목 상태

| ID | 상태 |
|---|---|
| F1 `retirement_body.json` 원문 교체 | ❌ 미변경 |
| F2 항 없는 조문 원문 | ✅ 제1조 추가 |
| R6 미사용 Repository | ❌ |
| R7 이미지 고정 | ❌ |

## 5. 재검증 시 Claude 가 확인할 것

1. 실제 Ollama 로 version 140·141 색인 완료, `ready`, 활성 link = chunk 수.
2. 같은 version 재색인 → 임베딩 재계산 없음, 수 불변, `ready` 유지.
3. 실제 tokenizer 로 긴 합성 조문 분할 → 모든 조각 ≤ 512, 문장 보존, 헤더 `제N조의M(제목)`.
4. 서로 다른 embedder 인스턴스가 같은 lock 에 막힘.
5. `/health` 가 활성 색인 model_version 과 embedder model_version 일치 여부 반환. model_version 에 digest·tokenizer revision 포함.

---

## 6. 재작업 재검증 (2026-12-12, Claude — 실제 Ollama·실제 DB)

Codex 기록은 이번에도 "Ollama 실서버 호출: 미실행". Claude 가 실제로 실행했다 (`docs/evaluation/bge_m3_ollama_2026-12-12.md §7`).

| ID | 판정 | 근거 |
|---|---|---|
| P1 배치 분할 | ✅ | `EMBEDDING_BATCH_SIZE=16`, 배치마다 counts·lease 갱신. version 140 64.2 s, 141 60.6 s 완료 |
| P2 재색인 | ✅ | 재실행 1.8 s, 신규 임베딩 0, `ready` 유지. 실패 시 이전 `ready` 유지 로직 확인 (코드) |
| P3 분할 상한 | ✅ | 실제 tokenizer, 합성 장문 → 6 청크, 최대 511 토큰 |
| P4 표기 | ✅ | `display_article_no` → 모든 조각 `제43조의2(체불사업주 명단 공개)` 로 시작 |
| P5 lock | ✅ | 모듈 전역 `GPU_LOCK`, 서로 다른 embedder 인스턴스가 같은 lock |
| P6 `/health` | ❌ | 아래 Q2 |
| P7 model_version | ✅ (색인 쪽) | `ollama:bge-m3@790764642607+tok:BAAI/bge-m3@5617a9f…` — digest 는 `/api/show` 에서 조회, tokenizer revision 고정 |
| `make check` | ✅ | pytest 32 passed |

### 남은 Must-fix

#### Q1. 버전의 옛 청크가 활성 상태로 남음 — 실데이터에서 발생 (리뷰 S2 가 현실화)
- 재현: version 140 은 이번 빌드 결과가 277 청크인데 DB 에는 **청크 326개가 모두 활성**. 차이 49개는 1차 구현 빌드 때 만든 `제43-2조…` 헤더 청크로, 옛 model_version `"bge-m3"` 링크가 `active=true` 그대로다.
- 원인: activate 단계가 **이번 빌드의 chunk_ids 만** 비활성→활성 처리. 같은 version 에서 이번 결과에 없는 chunk 는 건드리지 않는다. 청킹 규칙(헤더 표기)이 바뀌면 옛 청크가 남는다.
- 영향: 검색 중복 (같은 조문이 두 헤더로 두 번), 한 version 안에 model_version 혼재 → FR-EMB-05 (질의 임베더 ↔ 활성 색인 일치) 위반. 옛 벡터와 새 질의 벡터는 같은 모델이라 거리 계산은 되지만, 이름이 다른 모델로 기록돼 교체 절차(MF-03)가 꼬인다.
- 조치: activate 트랜잭션에서 **해당 version 의 모든 chunk** 에 대해 `active=false` 후, 이번 빌드 chunk × 현재 model_version 만 `active=true`. 이번 결과에 없는 옛 chunk 는 비활성으로 남기거나 삭제 (MVP: 비활성 유지, 정리 CLI 는 Phase 7). 테스트: 청킹 규칙이 바뀐 상황(헤더 다름) 재빌드 → 활성 chunk 수 = 이번 빌드 chunk 수, 활성 model_version 1종.
- 수정 후 version 140 재빌드로 현 DB 의 옛 활성 49개가 정리되는지 확인.

#### Q2. `/health` 의 embedder model_version 이 실제 계산값이 아닌 하드코딩 문자열
- `health_payload` 는 `settings.active_model_version` 을 쓰는데 이 값은 `.env.example`·config 기본값에 박힌 `ollama:bge-m3@790764642607+tok:BAAI/bge-m3@main`. 색인은 `model_version_from_settings()` 로 **tokenizer revision `5617a9f…`** 를 넣는다.
- 결과: 실제 `/health` → `model_version_match=False`. Q1 의 옛 버전을 지워도 `@main` ≠ `@5617a9f…` 라서 **항상 불일치**. 반대로 Ollama 모델이 바뀌어도 하드코딩 문자열은 그대로라 감지 못 한다.
- 조치: `/health` 는 색인과 **같은 함수**(`resolve_ollama_digest` + `model_version_from_settings`) 로 embedder model_version 을 계산. `ACTIVE_MODEL_VERSION` 설정은 제거하거나 "기대값" 으로만 쓰고 계산값과 다르면 별도 필드로 보고. 테스트: digest 가 바뀐 Mock Ollama → match=False.

### 처리 요청 (세 번째 이월, 이번에 닫는다)
- F1 `retirement_body.json` 원문 교체, R6 미사용 `Repository` 정리, R7 이미지 버전 고정 — 두 Phase 연속 미처리. 각각 작은 변경이라 Phase 3 종료 조건에 포함한다.

### Should (유지)
- 토큰 윈도 분할이 문장 중간을 자른다: 합성 장문 79 문장 중 5개가 청크 경계에 걸침 (내용은 보존). 문장 경계 우선 분할 권장.
- S1 tokenizer 요청마다 로드, S5 index job 동시 생성 경쟁 처리.

### 판정
**조건부 — Q1·Q2 와 이월 3건 처리 후 통과.**

---

## 7. 최종 재검증 (2026-12-12, Claude — 실제 DB·Ollama)

| ID | 판정 | 근거 |
|---|---|---|
| Q1 옛 청크 | ✅ | activate 단계가 같은 version 의 이번 결과 밖 chunk 와 그 link·embedding 을 삭제 후, version 전체 비활성 → 현재 model 만 활성. DB: v140 chunk 277 / 활성 277 / 활성 model 1종, v141 286 / 286 / 1종, `제N-M조` 헤더 chunk 0 |
| Q2 `/health` | ✅ | 실제 `/health`: embedder·index 모두 `ollama:bge-m3@790764642607+tok:BAAI/bge-m3@5617a9f…`, `model_version_match=true` |
| F1 | ✅ | `retirement_body.json` 제21조의2 = 실제 응답 원소와 일치 |
| R6 | ✅ | `repo.py` 삭제, 사용처 0 |
| R7 | 🟡 | compose 는 `pgvector/pgvector@sha256:e6d8e5e3…` (레지스트리에서 resolve 확인). **CI 는 여전히 `pg16`** |
| S1·S5 | ✅ | tokenizer 프로세스 캐시, index job 생성 경쟁 수렴 (구현 기록) |
| `make check` | ✅ | ruff·mypy(18 files), pytest 32 passed |

참고: `embedding` 791행 중 활성 563. 나머지 228은 텍스트가 안 바뀐 chunk 에 남은 옛 model_version(`bge-m3`) 비활성 link 의 벡터로, MF-03 교체 구조상 의도된 잔존 (롤백 가능). 정리 CLI 는 Phase 7.

### Phase 4 로 이월 (차단 아님 — 동작은 실측 확인됨)
- T1. Q1 회귀 테스트: 청킹 결과가 바뀐 재빌드 → 활성 chunk 수 = 이번 결과 수, 활성 model_version 1종.
- T2. Q2 회귀 테스트: Mock Ollama digest 변경 → `/health` `model_version_match=false`.
- R7b. CI 서비스 이미지를 compose 와 같은 digest 로.

### 최종 판정
**Phase 3 통과.**
