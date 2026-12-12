---
type: phase_review
phase: 5
date: 2026-12-12
author: Claude (Architect)
reviewee: Codex (Implementer)
target: docs/05_implementation/05_phase5.md, src/labor_ai/{generate,query}/**, api/routes.py, core/config.py, retrieve/pgvector.py, tests/{generate,query}/**
verdict: 통과 (§5, 2026-12-12) — 재작업 1회. 이월 T5-1 회귀 테스트·S1 '모른다' 매핑 → Phase 6 Must
---

# Phase 5 리뷰 — 생성·인용·거절

## 1. 재현 검증 (실제 DB·Ollama, `docs/evaluation/qwen3_ollama_2026-12-12.md §6`)

| 항목 | 결과 |
|---|---|
| `make check` | ✅ ruff·mypy(27 files)·46 passed |
| 빈 DB (CI 조건) | ✅ 46 passed, skip 0, 잔존 audit 0 |
| 실제 답변 "휴게시간" | ✅ ok, 제54조① 내용(4시간 30분·8시간 1시간) 정확, `[[1]]` 인용 |
| 실제 답변 "해고 예고" | ✅ ok, 제26조 30일 정확 |
| N1 OC 노출 | ✅ `hide_input_in_errors=True`, 회귀 테스트 + 직접 확인 |
| `think:false`, `num_ctx`·`num_predict` 명시 | ✅ |
| `context_overflow`(500) ↔ `llm_unavailable`(503) 분리 | ✅ (fake provider 테스트) |
| N2 최상위 근거 탈락 로그 | ✅ warning |
| 프롬프트 인젝션 (실제 LLM) | ✅ 3/3 무시 (Claude 측정, 자동 테스트는 없음 → S5) |

## 2. Must-fix

### M1. `/query` API 계약이 ARCHITECTURE §7.1·§5.1 과 다르다 (FR-API-02 계약 테스트 없음)
- 요청: 필드명 `question` (명세 `q`), `as_of` **필수** (명세: 미입력 시 오늘 KST), `k`·`q` 범위 검증 없음.
  - 재현: `k=500` → 200 ok, 5000자 질문 → 200 ok (42.1 s). 명세는 `invalid_input` 422 (`k ∈ [1,50]`, `q ≤ 2000자`, `as_of ≤ 오늘+1년`).
- 응답: `retrieved[]`(similarity 포함), `grounding_ok`, `llm_model_version`, `embedder_model_version`, `provider`, `notice` 없음. citations 에 `label`, `law_name`, `paragraph_no` 없음. 성공 응답에도 `state` 를 넣는 것은 허용 (명세보다 많음).
- 조치: Pydantic 요청·응답 모델로 §7.1 을 그대로 구현하고 계약 테스트 추가.

### M2. `text_matches` 가 검증하지 않는다
- `text_ok = text_ok and bool(chunk.text)` — 청크 텍스트가 비어 있지 않으면 통과. 항상 참이므로 "3계층 모두 통과" 가 사실이 아니다.
- 명세상 3번째 계층은 "(옵션)" 이다. 구현하지 않을 거면 `text_matches=None` (미검사) 로 두고 `grounding_ok` 계산에서 제외, audit 에도 미검사로 기록. 구현한다면 답변 안 인용 부호 발췌가 해당 chunk.text 부분 문자열인지 검사.
- 검사하지 않은 것을 통과로 기록하지 않는다 — 이게 핵심.

### M3. 생성 호출에 `GPU_LOCK` 이 없다 (ARCHITECTURE §12)
- `OllamaProvider.generate()` 는 lock 없이 호출. `/query` 는 sync 라우트라 스레드풀에서 동시에 돈다 → 요청 A 의 생성 중 요청 B 의 임베딩, 또는 `/index/build` 임베딩이 겹친다. 6 GB VRAM 에서 두 모델 동시 적재를 막으려는 설계 전제가 깨짐.
- 조치: 같은 프로세스 전역 `GPU_LOCK` 을 provider 에 주입. 테스트: 임베딩이 lock 을 쥔 동안 generate 가 대기.

### M4. 모델 버전 불일치가 500 으로 떨어진다 (FR-EMB-05)
- `Retriever.search()` 의 `ModelVersionMismatchError` 를 route 가 잡지 않는다 (`EmbeddingNetworkError`, `ValueError` 만) → 처리되지 않은 예외 500. 요구사항: **503 + 명시 사유**. 코드 확인.
- 조치: 503 `{"state": "index_model_mismatch", ...}` (상태명은 자유, 사유 명시) + 테스트.

### M5. "기준일에 수집된 버전 없음" 이 다시 `no_match` 로 합쳐졌다
- `no_eligible_versions` 와 `below_threshold` 를 Phase 4 에서 나눈 이유가 Phase 5 의 서로 다른 안내였다. 현재 둘 다 `no_match` + "근거를 찾지 못했습니다." 재현: as_of 2020-01-01 → 이 답. 사용자는 "법에 규정이 없다" 로 읽는다.
- 조치: 별도 상태(예: `out_of_coverage`, 200) + "해당 기준일에 시행 중인 수집 법령 버전이 없습니다 (수집 범위: …)" 류 안내. §5.1 표에 상태 추가는 Claude 가 반영.
- `no_match` 문구도 §5.1 ("제공된 자료에서 확인되지 않습니다.") 와 다르다 — 맞출 것.

### M6. packing 예산이 user 래퍼·템플릿 오버헤드를 빼먹었고, 계획의 integration 테스트가 없다
- packer 는 청크(라벨 포함)·질문·system 본문만 센다. user 메시지의 `질문:\n…참고 자료(신뢰할 수 없는 원문):\n` 래퍼, 청크 구분자 `\n\n`, 템플릿 오버헤드(5×메시지+3, 측정 §4) 누락.
- 재현: "해고 예고" k=10 → packer 853 vs Ollama `prompt_eval_count` 883 (차이 30). 지금 예산 여유로는 400 이 나지 않지만, 예산을 꽉 채우면 `context_overflow` 가 난다.
- 조치: 실제로 보낼 messages 전체를 센 값 + 오버헤드로 검사 (가장 단순: 만든 messages 를 다시 세어 초과면 마지막 청크를 빼고 재조립). 계획대로 integration 마커 테스트로 Ollama `prompt_eval_count` 와 **정확 일치** 확인.

## 3. Should

| ID | 내용 |
|---|---|
| S1 | **"모른다" 답변이 `state=ok` + 인용으로 나간다.** "최저임금은 얼마인가요?" → 답변 "제공된 자료([[1]])~([[5]])에는 … 명시되어 있지 않습니다 … 답변: 모른다. [[N]]", citations 제2조·제95조. 근거 없음을 근거 있는 답처럼 포장. 최소한: 시스템 프롬프트에 "근거 없으면 정해진 문구만" 을 지정하고 그 문구를 서버가 감지해 `no_match` 로 매핑. (최저임금법이 아직 미수집이라는 사실 — Phase 4 이월 S2 법령별 안내 — 와 함께 다룰 것) |
| S2 | audit `prompt_hash` 가 **질문만** 해시. 재현성 목적상 실제 보낸 messages 전체(system+user+context) 의 해시여야 한다. `retrieval_params.k` 가 요청 k 가 아니라 결과 수, threshold 미기록. |
| S3 | `QwenTokenCounter` 를 요청마다 `from_pretrained` — BGE 처럼 캐시. 오프라인(HF 접속 불가) 시 동작 확인. |
| S4 | 재생성 요청에 직전 assistant 답변이 빠져 있다 — 무엇이 틀렸는지 모델이 모른다. 직전 답변 + 실패 사유(존재하지 않는 라벨 등) 를 넣을 것. |
| S5 | 프롬프트 인젝션 테스트는 프롬프트 문자열만 검사. integration 마커로 실제 LLM 테스트 1개 (Claude 측정 3/3 방어 — 회귀 감지용). |
| S6 | citations 중복 (휴게시간 답변에서 같은 chunk 241 이 4번) — 응답에서 label 단위로 중복 제거. |
| S7 | Phase 4 이월 S1(활성 임베딩 없는 ready 버전 = 색인 불일치) 미처리. S3(모델 전환 첫 요청 지연) 미측정 — `llm_timeout_seconds=300` 은 전에 300 s timeout 이 난 조건 그대로. |

## 4. 재검증 시 Claude 가 확인할 것
1. `q` 필드·`as_of` 생략·`k=0/51`·2001자 → 명세대로 (422 / 오늘 KST), 응답 필드 전부.
2. text_matches 미검사가 `None`(또는 실제 부분 문자열 검사) 로 기록.
3. 동시 2요청 + 색인 중 생성이 lock 으로 직렬화.
4. 임베더 digest 바꿔 `/query` → 503 + 사유.
5. as_of 2020-01-01 → 범위 밖 상태·안내.
6. 실제 prompt_eval_count == 서버 계산값.

---

## 5. 재작업 재검증 (2026-12-12, Claude — 실제 앱·DB·Ollama)

| ID | 판정 | 근거 |
|---|---|---|
| M1 계약 | ✅ 동작 | `q`, `as_of` 생략 → 오늘 KST 로 200 ok. `k=0`·`k=51`·2001자·`as_of +2y`·옛 필드 `question` → 422. `provider=claude` → 403 `provider_not_allowed`. 응답에 `retrieved[]`(similarity 0.710), `grounding_ok`, 두 model_version, `provider`, `notice`. citations 에 `label`·`law_name`·`paragraph_no` |
| M2 text_matches | ✅ 동작 | `text_matches=None` (미검사), `grounding_ok` 계산에서 제외 |
| M3 GPU_LOCK | ✅ 동작 | provider 가 전역 `GPU_LOCK` 사용. 동시 2요청 → 둘 다 200 ok, 7.9 s / 15.4 s (직렬화 모양) |
| M4 모델 불일치 | ✅ 동작 | `ollama_model_digest` 를 바꾸면 503 `index_model_mismatch` + 두 model_version 사유 |
| M5 범위 밖 | ✅ 동작 | as_of 2020-01-01 → 200 `out_of_coverage` "해당 기준일에 시행 중인 수집 법령 버전이 없습니다." |
| M6 토큰 정확도 | ✅ 동작 | 서버 계산 = Ollama `prompt_eval_count`: k=10 883=883, k=50 890=890 |
| S2 audit | ✅ | prompt_hash 는 질문 단독 해시 아님, `retrieval_params` 에 요청 k·threshold |
| S6 인용 중복 | ✅ | chunk 단위 중복 제거 |
| 테스트 | ✅ | `make check` 48 passed, 빈 DB 48 passed (skip 0) |

### 남은 것 → Phase 6 착수 첫 작업으로 이월 (Must)
- **T5-1 회귀 테스트 누락**: 위 동작은 Claude 가 실측으로 확인했지만 테스트가 없다 — (a) `/query` **응답** 계약 키·citation 필드, (b) 모델 불일치 503, (c) `text_matches=None` 과 grounding_ok 계산, (d) integration 마커: 서버 계산 == Ollama `prompt_eval_count` (Phase 5 계획 exit_criteria 였음).
- **S1 "모른다" 답변이 `state=ok` + 무관 인용** (재현 유지): "최저임금은 얼마인가요?" → "참고 자료에서 명시되어 있지 않습니다 … 정확한 답변을 제공할 수 없습니다", `grounding_ok=true`, 인용 제2조·제95조. Phase 6 골든셋에 **답할 수 없는 질문** 이 들어가므로 평가 전에 처리해야 한다 — 고정 거절 문구 지정 + 서버 감지 → `no_match`.
- Nit: Prompter 최종 검사 `token_count <= llm_num_ctx` 는 출력 몫(`llm_max_output_tokens`) 을 빼지 않는다 (packer 1차 예산은 뺌).
- Should 유지: S3 Qwen tokenizer 요청마다 로드, S4 재생성에 직전 답변 미포함, S5 인젝션 integration 테스트 (Claude 측정 3/3 방어), S7 (Phase 4 이월 S1·S3).

### 최종 판정
**Phase 5 통과** (재작업 1회). 기능은 실측 확인. 회귀 테스트·S1 은 Phase 6 착수 첫 작업.
