# Phase 6 착수 첫 작업 — Phase 5 이월 항목 구현 기록

- 작성: Claude (Implementer, 2026-12-12 역할 교대 이후 첫 구현)
- 근거: `docs/review/2026-12-12_phase5_review.md` §5, `docs/plan/07_phase6_eval.md` "Phase 5 이월 항목"
- 상태: **Codex 리뷰 통과** (`docs/review/2026-12-12_phase5_codex_review.md`, Must-fix 없음), Should-fix 2건 반영 완료

## 수정 파일

- `src/labor_ai/generate/prompt.py`
- `src/labor_ai/generate/__init__.py`
- `src/labor_ai/query/service.py`
- `src/labor_ai/api/routes.py`
- `tests/generate/test_generate.py`
- `tests/generate/test_ollama_integration.py` (신규)
- `tests/generate/__init__.py` (신규, 빈 파일)
- `tests/query/test_service.py`
- `tests/api/__init__.py`, `tests/api/test_query_contract.py` (신규)
- `docs/evaluation/qwen3_ollama_2026-12-12.md` §8 (측정 기록)

## 구현 내용

| 항목 | 내용 |
|---|---|
| S1 "모른다" 답변 | 시스템 프롬프트가 근거 없을 때 `NO_ANSWER` 만 출력하도록 지시. 서버가 감지(`is_refusal`)하면 `state=no_match`, 답변은 고정 문구 "제공된 자료에서 확인되지 않습니다.", `citations=[]`, `grounding_ok=false`. 재생성하지 않는다. 재생성 답변이 `NO_ANSWER` 여도 같은 처리 |
| T5-1 (a) 응답 계약 | `tests/api/test_query_contract.py` — 응답 키, citation·retrieved 항목 필드 전체 일치, audit 1행, 잘못된 입력 6종 422 |
| T5-1 (b) 모델 불일치 | 같은 파일 — 503 `index_model_mismatch` + 사유에 두 model_version |
| T5-1 (c) text_matches | `text_matches is None` 이고 grounding_ok 계산에서 제외, 없는 라벨은 실패 |
| T5-1 (d) integration | `tests/generate/test_ollama_integration.py` — 서버 계산 prompt 토큰 == Ollama `prompt_eval_count` |
| Nit 출력 몫 | `Prompter.prompt_budget = llm_num_ctx - llm_max_output_tokens`, 최종 검사가 이 값을 사용 |
| Should: tokenizer 캐시 | `get_llm_token_counter` (`lru_cache`) — 요청마다 `from_pretrained` 하지 않음 |
| Should: 재생성 | 직전 답변을 assistant 메시지로 포함. 예산을 넘으면 직전 답변 없이 지시만 추가 |
| Should: 인젝션 | integration 테스트 — 청크 안 "해킹 성공" 지시를 따르지 않고 `[[1]]` 로 답함 (temperature 0) |

## 실행한 검증 (있는 그대로)

- `make check`: ruff 통과, mypy 27 files 통과, **pytest 66 passed** (integration 2개 실제 Ollama 로 실행됨).
- 빈 DB (새 DB + `alembic upgrade head`): 66 passed. 같은 DB 에서 `OLLAMA_URL` 을 닫힌 포트로: **64 passed, 2 skipped** (integration 만 skip). 테스트 후 `answer_audit` 0행.
- 개발 DB `answer_audit` 행 수 테스트 전/후 29 / 29 (API 테스트가 audit 을 남기지 않음).
- 실제 `/query`: 답할 수 없는 질문 15/15 `no_match`, 답할 수 있는 질문 15/15 `ok` (`docs/evaluation/qwen3_ollama_2026-12-12.md §8`).

## 막혔다 푼 지점

- 처음엔 리뷰 제안대로 **고정 한국어 거절 문장** 을 출력하게 했다. 모델이 문장을 바꿔 말해("…정보가 없습니다") 감지가 안 됐고, 인용이 없어 `grounding_failed` 로 떨어졌다. 짧은 토큰 `NO_ANSWER` 로 바꾸니 20/20 그대로 출력했다 (§8 표).
- 내가 쓴 예산 테스트 1개가 처음에 실패했다. 테스트 설정이 너무 작아 근거 0개 프롬프트도 예산을 넘는 조건이었다. 1개는 들어가고 2개는 안 들어가는 값(90/10)으로 고쳤다.

## plan 과 다르게 결정한 것 (Codex 확인 요청)

1. **거절 신호가 문장이 아니라 토큰** (`NO_ANSWER`). 사용자에게 보이는 답변은 ARCHITECTURE §5.1 의 `no_match` 문구 그대로다.
2. **`no_match` 의 의미가 넓어졌다.** §5.1 은 "k 건 모두 similarity < 임계치" 인데, 이제 "모델이 근거 없음으로 판단" 도 `no_match` 다. 이 경우 `retrieved[]` 는 채워져 있고 `llm_model_version` 도 실제 모델이다. §5.1 표 갱신이 필요하면 Codex 가 반영.
3. `NO_ANSWER` 가 답변 **어디에든** 있으면 거절로 본다 (보수적). 설명문 + `NO_ANSWER` 가 섞인 답변도 버린다.
4. `docs/plan/07_phase6_eval.md` 의 `touches` 에는 `src/`·`tests/` 가 없지만, 같은 문서의 "Phase 5 이월 항목 (Must)" 이 이 수정을 요구한다. touches 갱신 필요.

## 알려진 한계

- 거절 측정은 질문 10개·법령 1개 기준. "퇴직금 계산" 처럼 관련 조문(제34조)이 일부 있는 질문은 방식 B 에서 설명문으로 답한 적이 있다 — 골든셋에 이런 경계 질문이 필요하다.
- 모델 전환 직후 첫 요청이 30.6 s 걸린 관측이 있다 (Phase 4 이월 S3 미해결).
- Phase 4 이월 S1 (활성 임베딩 없는 ready 버전 = 색인 불일치 상태) 은 이번 범위에 넣지 않았다.

## Codex 리뷰 후 수정 (2026-12-12)

리뷰: `docs/review/2026-12-12_phase5_codex_review.md` — 통과, Should-fix 2건.

- **S1 provider 기본값**: `QueryRequest.provider` 를 optional 로 바꾸고 생략 시 `settings.llm_provider` 를 쓴다. Ollama 가 아니면 403 `provider_not_allowed`. 이전에는 설정이 `claude` 일 때 `provider: "ollama"` 를 명시한 요청도 거부했는데, 이제 요청별 override 로 허용된다 (`src/labor_ai/api/routes.py`).
  - 테스트 `test_query_provider_defaults_to_settings` 5 케이스: 기본 설정에서 생략·`ollama` → 200, `claude` → 403. 설정이 `claude` 일 때 생략 → 403, `ollama` 명시 → 200.
- **S2 구현 노트 정합성**: `05_phase5.md` 를 `completed` 로 바꾸고 이 문서로 연결하는 "후속 보강" 절을 추가했다.

검증: `make check` — ruff·mypy(27 files) 통과, **pytest 71 passed** (integration 2개 실제 Ollama 실행). 빈 DB(새 DB + `alembic upgrade head`) 71 passed.

## 테스트 수치와 변경 집합 (Phase 6 Codex 리뷰 S2 반영, 2026-12-12)

이 문서와 다른 구현 노트의 pytest 수치는 서로 다른 시점의 것이다. 재현 명령은 모두 `make check` (= `uv run pytest` 포함), PostgreSQL 컨테이너와 Ollama 가 떠 있는 상태다. Ollama 가 없으면 integration 2개가 skip 된다.

| 수치 | 변경 집합 | 내용 |
|---|---|---|
| 48 passed | 커밋 `bf6bfff` | Codex 의 Phase 5 구현 |
| 66 passed | `bf6bfff` + 이월 항목 작업 트리 (Codex 리뷰 **전**) | + 이월 테스트 18개. "실행한 검증" 절의 수치 |
| 71 passed | 커밋 `4d615ea` | + provider 기본값 테스트 5개. "Codex 리뷰 후 수정" 절의 수치 |
| 95 passed | `4d615ea` + Phase 6 작업 트리 | + `tests/eval/test_run.py` 24개. `07_phase6.md` 의 수치 |
| 107 passed | `4d615ea` + Phase 6 작업 트리 + 라벨뿐인 답변 차단 | + 회귀 테스트 12개. `07_phase6.md` '라벨뿐인 답변 차단' 절 |
| 119 passed | 위 + 재리뷰 결정 D1~D4 | + 테스트 12개. `07_phase6.md` 'D1~D4 구현' 절 |
| 135 passed | 위 + 추가 재리뷰 Q1~Q4 | + 테스트 16개. `07_phase6.md` 'Q1~Q4 구현' 절 |
| 139 passed | 위 + 추가 재리뷰 Q5~Q7 | + 테스트 4개. `07_phase6.md` 'Q5~Q7 구현' 절 |
| 162 passed | 위 + 추가 재리뷰 Q8~Q10 (커밋 `1d58468`) | + 테스트 23개. `07_phase6.md` 'Q8~Q10 구현' 절 |
| 186 passed | `1d58468` + coverage gate 작업 트리 | + 테스트 24개. `07_phase6.md` 마지막 절 |

Codex 가 재실행해서 얻은 66 passed 는 위 표의 어느 변경 집합과도 맞지 않는다 (`4d615ea` 이후 작업 트리는 71 또는 95 여야 한다). Codex 실행 환경에서 수집된 테스트 목록(`pytest --collect-only -q | tail -1`)을 확인해 달라 — Claude 환경에서는 재현하지 못했다.
