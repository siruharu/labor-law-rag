---
phase: 5
owner: codex
status: completed        # 2026-12-12 리뷰 통과 (docs/review/2026-12-12_phase5_review.md §5). 이월 T5-1·S1 → Phase 6
estimated: 1~1.5d
entry_criteria:
  - Phase 4 exit_criteria 전부 충족
exit_criteria:
  - `POST /query` 가 Ollama 로 실제 응답 생성 성공
  - Ollama 미동작 시 503 명시적 응답 (`llm_unavailable` 상태)
  - Citation 추출이 `[[N]]` 과 `[법령명 제N조]` 두 포맷 모두 파싱
  - CitationVerifier 3계층 (chunk_in_set / version_asof_ok / text_matches) 모두 통과하는 happy path 테스트
  - `grounding_ok=false` 에서 최대 1 회 재생성 후 실패 시 `state=grounding_failed` 최종 안전 응답 테스트
  - 거절 상태 4종 (`no_match | grounding_failed | llm_unavailable | provider_not_allowed`) 분기 테스트
  - prompt injection 테스트 통과 (retrieved context 안의 "지시" 문구를 LLM 이 실행하지 않음)
touches:
  - src/labor_ai/generate/**
  - src/labor_ai/query/**
  - src/labor_ai/audit/**
  - src/labor_ai/api/routes.py (append /query)
  - tests/generate/**
  - tests/query/**
learning_notes:
  - docs/learning/rag_prompting.md
  - docs/learning/citation_grounding.md
  - docs/learning/prompt_injection_defense.md   # rag_prompting.md §5 로 통합
---

# Phase 5 — 생성 + 인용 + 거절

## 목적
retrieved context 를 LLM 에 넘겨 **버전·출처·조문까지 검증된 인용** 답변을 만든다 (MF-06). 거절·오류 상태를 서로 다른 응답 상태로 구분 (Codex §3.6).

## 산출물
- `Prompter` — system/user 블록 분리, retrieved 는 "참고 자료" 로 명시 (프롬프트 인젝션 방어).
- `LLMProvider` ABC + `OllamaProvider` (`/api/chat` 네이티브).
- `CitationExtractor` — `[[N]]` 라벨 + `[법령명 제N조]` 두 포맷.
- `CitationVerifier` — 3계층 검증 + deterministic fake provider 를 이용한 단위 테스트.
- `POST /query` 라우트 + `answer_audit` 저장.

## 관련 요구사항
FR-GEN-01 ~ FR-GEN-05, FR-VER-01/02/03, FR-API-02, FR-API-05, NFR-OBS-02, NFR-SEC-02.

## 리스크
- Qwen3 4B 가 인용 포맷을 안정적으로 지키지 않을 수 있음 → prompt 교체, few-shot 예시 추가, 서버 라벨 `[[N]]` 우선 유도.

## Phase 4 이월 항목 (같은 PR 에 포함)
출처: `docs/review/2026-12-12_phase4_review.md` §3·§5.
- N1 (보안, Must). `Settings.model_config` 에 `hide_input_in_errors=True` — 검증 실패 메시지에 OC 원문 노출 방지. 회귀 테스트.
- N2. 최상위 근거가 예산 초과로 빠지면 응답 상태·로그로 드러냄.
- 프롬프트의 청크 라벨·메타데이터 토큰을 packing 예산에 포함. LLM 토큰 카운터는 실제 Qwen tokenizer 기준 (ARCHITECTURE §11 정정, `docs/evaluation/bge_m3_ollama_2026-12-12.md §8`).
- S1 활성 임베딩 없는 ready 버전 = 색인 불일치 상태로 구분, S2 법령별 적격 버전 안내, S3 모델 전환 첫 요청 지연(300 s timeout 관측) 을 timeout·gpu_lock 설계에 반영하고 측정.
- 생성 모델 태그: `qwen3:4b-instruct` (analysis/03 확정, env_baseline 측정 태그).

## 착수 전 실측 반영 (2026-12-12, Claude — `docs/evaluation/qwen3_ollama_2026-12-12.md`)
exit_criteria 에 추가:
- **LLM 토큰 카운터 = HF `Qwen/Qwen3-4B-Instruct-2507` tokenizer, revision `cdbee75f17c01a7cc42f958dc650907174af0554` 고정** (Ollama `prompt_eval_count` 와 청크 40/40 일치, §3). BGE tokenizer 와 같은 방식(이름+revision 을 config 로). Ollama 에 tokenize API 없음.
- 프롬프트 토큰 = Σ(메시지 content HF 토큰) + 5 × 메시지 수 + 3 (§4 실측). 이 식으로 packing 예산을 검사하고, **integration 마커 테스트** 하나가 실제 Ollama `prompt_eval_count` 와 일치를 확인한다 (모델 태그·템플릿이 바뀌면 깨지도록).
- 요청마다 `options.num_ctx = LLM_NUM_CTX`, `options.num_predict = LLM_MAX_OUTPUT_TOKENS` 를 **명시**. 서버 기본값에 의존하지 않는다.
- Ollama HTTP 400 `exceeds the available context size` 는 `llm_unavailable` 이 아니다. packing 버그이므로 별도 사유(예: `context_overflow`) 로 500 + audit 기록. 연결 실패·타임아웃만 `llm_unavailable`(503). fake provider 로 두 분기 테스트.
- `think: false` 명시 (현재 태그는 thinking 미출력 확인 §1, 태그가 바뀌어도 reasoning 텍스트가 답변·인용 추출에 섞이지 않게). 응답에 `message.thinking` 이 있으면 무시하고 경고 로그.
- 생성 파라미터(temperature 등)는 config 로 명시. 모델 기본값은 temperature 0.7 (§환경). temperature 0 의 결정성은 확인 못 함 — 테스트는 fake provider 로 결정성 확보.
