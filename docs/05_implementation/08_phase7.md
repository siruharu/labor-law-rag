---
phase: 7
status: passed
---

# Phase 7 구현 기록 — Provider 추상화 + 운영 정리

- 작성: Claude (Implementer), 2026-12-13
- 계획: `docs/plan/08_phase7_provider_ops.md` (사용자 착수 승인 2026-12-13)
- 기준 커밋: `a3bfae9`

## 수정 파일

| 파일 | 내용 |
|---|---|
| `src/labor_ai/generate/providers/claude.py` (신규) | `ClaudeProvider`, `build_client` |
| `src/labor_ai/generate/provider.py`, `generate/ollama.py` | `LLMProvider.external` 속성 (Ollama `False`, Claude `True`) |
| `src/labor_ai/core/config.py` | `claude_model`, `claude_max_tokens`, `claude_effort`, `audit_retention_mode` 와 검증 |
| `src/labor_ai/api/routes.py` | provider 게이트 변경, provider 선택 |
| `src/labor_ai/query/service.py` | `external_llm_used` 기록 규칙 |
| `src/labor_ai/audit/retention.py` (신규) | 보존 정책 CLI |
| `pyproject.toml`, `uv.lock` | `anthropic>=2.20,<3` (설치된 버전 2.20.0) |
| `.env.example`, `README.md` (신규) | 설정 예시, 운영 가이드 |
| `tests/generate/test_claude_provider.py`, `tests/audit/`, `tests/api/test_query_contract.py`, `tests/query/test_service.py` | 테스트 |

## 구현 내용

### ClaudeProvider
- Anthropic 공식 Python SDK 로 호출한다. `system` 역할 메시지는 최상위 `system` 으로, 나머지 (user / assistant) 는 `messages` 로 보낸다. 재생성 대화 (user → assistant → user) 는 그대로 전달되며 마지막이 user 라 prefill 이 아니다.
- 요청 파라미터: `model=CLAUDE_MODEL` (기본 `claude-opus-5-5`), `max_tokens=CLAUDE_MAX_TOKENS` (기본 16000), `output_config={"effort": CLAUDE_EFFORT}` (기본 `medium`), `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`. `temperature` 와 `thinking` 은 보내지 않는다.
- 응답: `text` 블록만 이어 붙인다 (thinking 블록은 버린다). `stop_reason == "refusal"` 이면 거절 신호 `NO_ANSWER` 를 반환해 `no_match` 가 되게 했다. `max_tokens` 로 잘렸거나 텍스트가 비면 `LLMUnavailableError`.
- 오류: `AuthenticationError` → `PermissionDeniedError` → `NotFoundError` → `RateLimitError` → `APIStatusError` → `APIConnectionError` → `AnthropicError` 순으로 잡아 모두 `LLMUnavailableError` (→ 503 `llm_unavailable`) 로 바꾼다. 메시지에 키나 응답 본문을 넣지 않는다.
- 클라이언트는 첫 `generate()` 때 만든다. 생성 전에 거절되는 요청은 자격 증명이 없어도 동작한다. `ANTHROPIC_API_KEY` 가 있으면 그 값을, 없으면 SDK 의 자격 증명 탐색에 맡긴다.

근거: 위 파라미터·모델 ID·오류 클래스·`stop_reason` 값은 Claude Code 에 포함된 `claude-api` 스킬 문서 (캐시 일자 2026-11-03) 와 설치된 SDK 2.20.0 의 시그니처 (`client.beta.messages.create` 에 `fallbacks`, `betas`, `output_config` 존재, mypy 통과) 로 확인했다. **platform.claude.com 의 공식 문서 페이지를 직접 열어 대조하지는 않았다 (확인 못 함).**

### 외부 LLM 게이트
- `/query`: `provider = payload.provider or LLM_PROVIDER`. `claude` 인데 `ALLOW_EXTERNAL_LLM=false` 면 403 `provider_not_allowed` — provider 객체를 만들기 전에 거절한다. `ALLOW_EXTERNAL_LLM=true` 면 `ClaudeProvider` 로 생성한다.
- 기존 설정 검증 (`LLM_PROVIDER=claude` 인데 `ALLOW_EXTERNAL_LLM=false` 면 기동 실패) 은 그대로다.

### `external_llm_used`
- `생성 호출을 1회 이상 시도함 AND provider.external` 일 때만 `true`. 법률 자문 사전 분류·미색인 법령·검색 결과 없음처럼 생성 전에 끝난 요청은 `provider=claude` 여도 `false` 다. 403 으로 거절된 요청은 audit 행을 쓰지 않는다 (기존 동작).
- 생성 호출이 실패한 경우 (`llm_unavailable`) 도 시도는 했으므로 `true` 다. 프롬프트가 전송됐을 수 있기 때문이다.

### 보존 정책 CLI
- `uv run python -m labor_ai.audit.retention [--days N] [--mode delete|mask] [--dry-run]`. 기본값은 `AUDIT_RETENTION_DAYS` (90), `AUDIT_RETENTION_MODE` (`delete`).
- `mask`: `question`·`answer` 를 `[masked]` 로, `failed_generations` 를 NULL 로 바꾼다. 이미 마스킹된 행은 다시 세지 않는다.

### README
- 빠른 시작, `/query` 상태 표, 외부 LLM 사용 조건, 보존 정책, 앱 컨테이너 예시 (Dockerfile), 호스트 Ollama 연결 (`host.docker.internal` / `host-gateway`, `OLLAMA_HOST`).
- 출처: `--add-host host.docker.internal=host-gateway` — <https://docs.docker.com/reference/cli/docker/container/run/>. Ollama 기본 바인딩 `127.0.0.1:11434` 와 `OLLAMA_HOST` — <https://docs.ollama.com/faq>. 둘 다 2026-12-13 에 열어 확인.

## 실행한 검증 (있는 그대로)

- `make check`: ruff·mypy 통과, **218 passed** (186 + 32). 빈 DB (migration 0001→0005): 218 passed.
- 새 테스트: Claude provider 21개 (요청 형태, 재생성 대화, 설정 반영, refusal, 잘림·빈 응답, SDK 오류 7종, 지연 생성, 키 미노출, 설정 검증), 보존 정책 5개, service 2개 (`external_llm_used`), API 계약 4개 (provider 전환 시 응답 키 동일·audit 기록, 403 일 때 provider 미생성).
- 보존 CLI: 개발 DB 에 `--dry-run` 으로 2회 실행 (`delete` 90일, `mask` 1일) — 둘 다 대상 0행. 실제 삭제·마스킹은 테스트 트랜잭션 안에서만 실행했다.
- Dockerfile 예시: 빌드 성공 (약 73초). `--add-host host.docker.internal=host-gateway` 로 띄운 컨테이너의 `/health` 가 `db: ok`, `ollama: ok`. 컨테이너와 이미지는 확인 후 삭제했다. 컨테이너 안에서 `/query` 는 실행하지 않았다.
- **실제 Claude API 호출은 하지 않았다.** `.env` 에 `ANTHROPIC_API_KEY` 가 없고 `ant` CLI 도 없다. 모든 Claude 테스트는 가짜 클라이언트를 쓴다. 따라서 "요청 파라미터를 API 가 실제로 받아들이는가", "Claude 의 답변이 인용 검증을 통과하는가" 는 미검증이다.

## exit criteria 대조

| 기준 | 상태 |
|---|---|
| `LLM_PROVIDER=claude` 로 전환해도 `/query` 가 동일 인터페이스 응답 | **부분.** 가짜 provider 로 응답 키가 같음을 확인. 실제 API 호출은 미검증 |
| `ALLOW_EXTERNAL_LLM=false` 일 때 403 `provider_not_allowed` | 충족 (테스트) |
| `external_llm_used` 가 요청 경로 기준으로 정확히 기록 | 충족 (테스트) |
| 운영 Dockerfile 예시 + Ollama 네트워크 가이드 문서화 | 충족 (README, 이 환경에서 빌드·`/health` 확인) |
| audit 보존 만료 레코드 삭제·마스킹 CLI 동작 | 충족 (테스트 + dry-run) |
| 학습 노트 전체 체크 — 누락분 보강 | **미착수.** `docs/learning/` 은 Codex 작성·Claude 보강 (AGENTS.md §2). 현재 없는 것: `rag_evaluation.md` (Phase 6), `llm_provider_abstraction.md`, `external_llm_consent.md` (Phase 7) |

## plan 과 다르게 결정한 것

- **`touches` 밖 파일을 수정했다.** plan 의 `touches` 에는 `claude.py`, `config.py`, `retention.py`, `README.md`, 학습 노트뿐인데, exit criteria 를 채우려면 `api/routes.py` (게이트가 "ollama 가 아니면 403" 으로 고정돼 있었음), `query/service.py` (`external_llm_used` 가 항상 `False`), `generate/provider.py`·`ollama.py` (`external` 속성), `pyproject.toml`·`uv.lock` (SDK), `.env.example`, `tests/**` 가 필요했다. plan 의 `touches` 갱신을 요청한다.
- **`ClaudeProvider` 위치.** plan 대로 `generate/providers/claude.py` 에 두었다. `OllamaProvider` 는 기존 위치 `generate/ollama.py` 그대로다 (ARCHITECTURE 는 `providers/ollama.py` 로 적고 있다). 옮기지 않았다.
- **Dockerfile 은 README 의 예시로만 두었다.** 저장소에 `Dockerfile` 파일을 만들지 않았다 (plan 문구가 "예시 … 문서화").
- **학습 노트는 쓰지 않았다** (위 표).

## Claude 가 정한 것 (리뷰 대상)

1. **기본 모델 `claude-opus-5-5`, effort `medium`, `max_tokens` 16000.** 모델은 `claude-api` 스킬의 기본 권고를 따랐다. 짧은 법령 Q&A 에는 더 저렴한 모델로도 충분할 수 있으나 비교 측정이 없어 정하지 않았다. `max_tokens` 는 thinking 과 답변을 함께 덮어야 해서 Qwen 용 `LLM_MAX_OUTPUT_TOKENS` (1024) 와 분리했다.
2. **`fallbacks: "default"` (베타 `server-side-fallback-2026-07-01`) 를 켰다.** 안전 분류기 거절 시 API 가 대체 모델로 재시도한다. 이 경우 응답의 `model` 이 달라질 수 있어 `llm_model_version` 은 응답의 `model` 값을 기록한다. 베타 기능에 의존하는 것이 부담이면 빼면 된다.
3. **Claude 의 refusal → `no_match`.** 장애 (503) 가 아니라 "답하지 않음" 으로 처리했다.
4. **프롬프트 예산은 provider 와 무관하게 Qwen 기준 그대로다.** Claude 로 보낼 때도 Qwen 토크나이저로 센 `LLM_NUM_CTX=4096` 예산과 같은 근거 선별을 쓴다. Claude 의 컨텍스트에는 훨씬 여유가 있지만 "동일 인터페이스·동일 근거" 를 우선했다.
5. **`external_llm_used` 는 "시도" 기준.** 호출이 실패해도 `true`.
6. **보존 정책의 `mask` 범위.** `question`, `answer`, `failed_generations` 만 지운다. `retrieved_refs`·`citations_resolved` (청크 id·조문 번호) 는 개인정보가 아니라고 보고 남겼다.
7. **NFR-LIC-01 의 "opt-in 플래그 분리".** 외부 전송은 `ALLOW_EXTERNAL_LLM` 하나로만 막는다. 원문 재배포용 플래그는 따로 만들지 않았다 (재배포 기능 자체가 없다). 법령 원문의 외부 전송이 이용 조건에 맞는지는 확인하지 않았고 README 에 운영자 확인 사항으로 적었다.

## 막힌 지점 / 실수

- 실제 Claude API 검증은 자격 증명이 없어 못 했다. 사용자가 키를 넣고 `ALLOW_EXTERNAL_LLM=true` 로 동의해야 하며, 호출은 과금되고 질문과 법령 원문이 외부로 전송된다.
- `ruff format` 을 `src`·`tests` 디렉터리 전체에 실행해 무관한 파일 10개가 재포맷됐다. `git checkout` 으로 되돌렸고 이후 `make check` 218 passed 를 다시 확인했다. (같은 실수의 두 번째다.)
- mypy 가 SDK 의 엄격한 오버로드 때문에 실패해, 클라이언트를 `Any` 로 받도록 했다 (테스트에서 가짜 클라이언트를 주입하기 위한 것이기도 하다).

## Codex 에게

1. 위 "Claude 가 정한 것" 7건 검토. 특히 기본 모델과 `fallbacks` 베타 의존.
2. plan `touches` 갱신, ARCHITECTURE §6 (`generate(messages, options)` 시그니처와 `providers/ollama.py` 경로가 실제 코드와 다름) 정리.
3. Phase 6 에서 Phase 7 로 넘긴 항목 (q026·q029·q031 결정론화, 인용 범위 제한) 은 plan 에 없어 구현하지 않았다. 범위에 넣을지 결정 필요.
4. 학습 노트 3건 작성.

## Codex 리뷰 대응 (2026-12-13, `docs/review/2026-12-13_phase7_codex_review.md`)

판정: 변경 요청. 상태는 Codex 표현대로 **`implementation_verified_only`** — 가짜 클라이언트 기준으로만 검증됐고, "provider 전환" exit criterion 은 합격이 아니다.

| 항목 | 대응 | 남은 것 |
|---|---|---|
| M1 실제 Claude API 검증 | **못 했다.** `.env` 에 `ANTHROPIC_API_KEY` 와 `ALLOW_EXTERNAL_LLM=true` 가 없다. 대신 실행만 하면 되도록 `tests/generate/test_claude_integration.py` 를 추가했다 (3건: 실제 답변이 인용 검증을 통과하는지, 근거에 답이 없을 때 `NO_ANSWER` 를 내는지, 잘못된 키가 `LLMUnavailableError` 가 되는지). 동의·키가 없으면 skip 된다 | 사용자의 동의와 키. 실행 시 근로기준법 제26조 본문과 질문 2개가 Anthropic 으로 전송되고 과금된다. 이 3건은 provider 단위이며 `/query` 전체 경로 (실제 검색 + Claude) 는 별도로 한 번 호출해 확인해야 한다 |
| M2 외부 전송과 이용 조건 | 공식 페이지를 열어 확인하고 README "법령 원문의 외부 전송과 이용 조건" 절에 URL·확인일 (2026-12-13)·인용문을 기록했다. 확인된 것: 영리 목적 포함 자유 활용 보장, 저작권법 제7조 해당 정보는 자유이용, 공공누리 제1유형 (출처표시). **확인되지 않은 것: 제3자·AI 서비스 전송을 명시한 조항 (허용·금지 모두 없음), Open API 신청 시 개별 약관, 저작권법 제7조 원문** | Codex 가 제시한 두 선택지 중 어느 쪽으로 닫을지는 결정 필요. Claude 의 의견: 확인된 범위로는 금지 근거가 없으나 명시적 허용 근거도 없으므로, 실제 API 검증은 위 테스트의 제26조 본문 1건으로 한정하고 운영에서의 원문 전송은 운영자 판단 (기본 꺼짐) 으로 둔다 |
| S1 plan `touches` | `docs/plan/**` 은 Claude 가 수정할 수 없다 (AGENTS.md §2). 사용자에게 변경 범위 재승인을 요청한다 | 사용자 재승인 또는 Codex 의 plan 갱신 |
| S2 provider 경로 | 코드를 ARCHITECTURE 에 맞췄다: `generate/ollama.py` → `generate/providers/ollama.py` (`git mv`, import 3곳 수정). 이제 두 provider 가 같은 디렉터리에 있다 | ARCHITECTURE §6 의 `generate(messages, options)` 시그니처와 `external` 속성은 문서 쪽 수정 필요 (Codex) |
| S3 학습 노트 | 쓰지 않았다. `docs/learning/**` 은 Codex 작성·Claude 보강이다. Codex 가 초안을 쓰면 Claude 가 실제 코드 흐름 (`providers/claude.py`, `routes.py` 게이트, `service.py` 의 `external_llm_used`) 기준으로 보강한다 | Codex 초안 3건 (`rag_evaluation.md`, `llm_provider_abstraction.md`, `external_llm_consent.md`) |

리뷰의 "독립 테스트가 Ollama 통합 구간에서 정체" 에 대해: `tests/generate/test_ollama_integration.py` 는 실제 Ollama 를 부른다. 다른 프로그램이 VRAM 을 쓰는 중이면 수 분간 멈출 수 있다 (베이스라인 §6). Claude 쪽 실행에서는 이번에도 정체 없이 끝났다.

실행 결과: `make check` ruff·mypy 통과, **218 passed, 3 skipped** (skip 3건은 위 Claude 통합 테스트).

## 실제 API 검증 시도 1 (2026-12-13) — 크레딧 없음으로 중단

- 사용자가 `ant` CLI (2.19.0, `~/.local/bin/ant`) 로 Console 에 로그인했다 (`ant auth login`). `ant auth status` 가 로그인 상태를, `ant models list` 가 자격 증명 수락을 확인해 줬다. `.env` 에 키는 넣지 않았고, SDK 가 로그인 프로필을 스스로 찾는다.
- 통합 테스트의 실행 조건을 "키가 있을 때" 에서 "`ALLOW_EXTERNAL_LLM=true` 이고 키 또는 로그인 자격 증명이 있을 때" 로 바꿨다.
- 사용자가 "이번 검증만 허용" 을 선택해, `.env` 는 건드리지 않고 명령에만 `ALLOW_EXTERNAL_LLM=true` 를 주어 실행했다.
- **결과: 첫 테스트가 HTTP 400 으로 실패.** API 의 메시지는 "Your credit balance is too low to access the Anthropic API" 다. 요청 파라미터 문제가 아니라 Console 조직에 크레딧이 없는 것이다 (`fallbacks` 를 뺀 요청도 같은 오류). 요청은 총 3회 나갔고 (테스트 1회 + 원인 확인용 최소 요청 2회, 내용은 "안녕"), 모두 거절돼 생성은 없었다.
- 이 실패로 확인된 것 하나: 실제 API 의 4xx 오류가 `LLMUnavailableError` 로 바뀐다 (`/query` 에서는 503). 그 외 M1 항목 (모델·`effort`·`fallbacks` 수락 여부, 실제 답변의 인용 검증) 은 여전히 미검증이다.
- 남은 것: 사용자가 Console 에서 크레딧을 충전한 뒤 재실행.

## 실제 API 검증 시도 2·3 (2026-12-13) — 여전히 크레딧 없음

사용자가 크레딧을 충전했다고 알려 준 뒤 두 번 더 실행했으나 API 는 같은 메시지 ("credit balance is too low") 로 거절했다. 사용자 확인: 잘못 구매해 환불 처리 중이며 시간이 걸린다. **M1 은 보류 상태로 남는다.** 그동안 나간 요청은 모두 거절돼 생성은 없었다.

## MVP 수집 대상 나머지 11건 수집 (2026-12-13)

REQUIREMENTS §6 MVP Done 2번 ("4개 법령 수집 완료") 과 §1 의 "본법 + 시행령 + 시행규칙 세트" 가 근로기준법 본법 외에는 비어 있어, 사용자가 "다른 것 먼저 진행" 을 지시한 동안 수집만 실행했다. 코드 변경은 없다 — 기존 수집 서비스 (`build_service(...).run`, `/ingest` 와 같은 경로) 를 그대로 호출했다.

| 법령 | job | 상태 | 조문 행 수 | 시행일 |
|---|---|---|---|---|
| 최저임금법 | 1433 | done | 82 | 2026-12-08 |
| 남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률 | 1434 | done | 215 | 2026-11-27 |
| 근로자퇴직급여 보장법 | 1435 | done | 191 | 2026-09-18 |
| 근로기준법 시행령 | 1436 | done | 127 | 2026-12-08 |
| 근로기준법 시행규칙 | 1437 | done | 40 | 2026-12-08 |
| 최저임금법 시행령 | 1438 | done | 35 | 2026-12-08 |
| 최저임금법 시행규칙 | 1439 | done | 11 | 2026-01-02 |
| 남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률 시행령 | 1440 | done | 102 | 2026-11-27 |
| 남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률 시행규칙 | 1441 | done | 46 | 2026-09-18 |
| 근로자퇴직급여 보장법 시행령 | 1442 | done | 166 | 2026-03-24 |
| 근로자퇴직급여 보장법 시행규칙 | 1443 | done | 42 | 2022-07-12 |

- 이로써 MVP 수집 대상 12건 (4개 법령 × 본법·시행령·시행규칙) 이 모두 `job.status=done` 이다. 각 1개 버전 (현행) 만 수집됐다.
- **색인은 만들지 않았다.** 새 11건은 `index_state=pending` 이라 검색·coverage gate 에 보이지 않는다. 색인하면 골든셋의 기대가 깨지기 때문이다 — q027 (근로자퇴직급여 보장법, 거절형) 은 답변 가능해지고, q026 (최저임금) 의 성격도 달라진다. `eval/dataset.jsonl` 은 Codex 소유라 색인 여부와 질문셋 개정은 Codex·사용자 결정으로 남긴다.
- 조문 내용의 정확성 (파싱 결과가 원문과 맞는지) 은 새 11건에 대해 검토하지 않았다. 확인한 것은 job 이 `done` 이고 조문 행이 저장됐다는 것뿐이다.
- 저장된 `source_url` 과 job `error` 에 OC 값이 없음을 확인했다.
- 수집 후 `make check` 218 passed, 3 skipped. 전체 평가 1회 (`eval/runs/20261213T061330Z.json`): 상태 {'law_not_indexed': 2, 'no_match': 4, 'ok': 24, 'out_of_coverage': 2}, 인용 정밀도 0.9688, 재현율 1.0, refusal_accuracy 1.0 — 수집 전과 같은 분류다.

## 커밋 전 검사 (2026-12-13)

`make check` 218 passed, 3 skipped. 다만 이 실행은 237초가 걸렸다 (직전 실행들은 10–18초). 실행 중 GPU 가 5.7GB·100% 였고 bge-m3 와 Qwen 이 함께 적재돼 있었다 — 실제 Ollama 를 부르는 통합 테스트가 느려진 것으로 보이며, Codex 리뷰가 적은 "Ollama 통합 구간 정체" 와 같은 증상이다. 원인을 따로 재현·분리하지는 않았다.

## Codex 재리뷰 대응 (2026-12-13, 같은 리뷰 문서의 "재리뷰" 절)

판정: 변경 요청 유지, Phase 7 미합격. 상태는 `implementation_verified_only` 그대로다.

| 항목 | 대응 | 남은 것 |
|---|---|---|
| Must 1 실제 provider 전환 | 변화 없음. Console 조직에 크레딧이 없다 (사용자가 환불·재충전 진행 중) | 크레딧이 생기면 `ALLOW_EXTERNAL_LLM=true uv run pytest -q -rs tests/generate/test_claude_integration.py` 와 `/query` 1회 |
| Must 2 외부 원문 전송의 근거 | 추가로 확인했다. (1) 저작권법 제7조 원문을 국가법령정보 Open API 로 직접 조회 — 제1호가 법률·명령을 보호 대상에서 제외한다. (2) 국가법령정보 공동활용 "이용안내" <https://open.law.go.kr/LSO/information/guide.do> — 영리 목적 포함 자유 활용 보장, 출처 미표기·위조·변조 금지, 일부 API 는 상업적 이용 불가. README 표에 반영했다. **외부 서비스·AI 전송을 명시한 문장은 이 페이지에도 없다.** `lab/useGuide.do`, `information/copyright.do`, `member/terms.do` 는 404 였고, 활용신청 화면의 API 별 조건은 열지 못했다 | "명시적 허가" 는 여전히 없다. 기본값 `ALLOW_EXTERNAL_LLM=false` 는 유지한다. 실제 검증을 근로기준법 제26조 1건으로 한정해 진행하는 것에 대해 사용자가 2026-12-13 "이번 검증만 허용" 을 선택했다 — 이것을 Codex 가 요구한 "명시적 리스크 수용" 으로 볼지는 Codex·사용자 판단이다 |
| Must 3 학습 노트 3건 | 초안을 썼다: `docs/learning/llm_provider_abstraction.md`, `external_llm_consent.md`, `rag_evaluation.md`. 수치는 적지 않고 베이스라인 문서의 절을 가리킨다 | Codex 검토·보강 |
| Should: plan `touches` | 재리뷰는 "계획 소유자인 Claude 가 갱신" 이라고 적었으나, AGENTS.md §2 (역할 교대 후) 에서 `docs/plan/**` 의 소유자는 Codex 이고 Claude 는 직접 수정하지 않는다. plan front matter 의 `owner: claude` 는 구현 담당을 뜻한다. Claude 는 수정하지 않았다 | Codex 가 `touches` 를 갱신하거나, 사용자가 변경 범위를 재승인 |
| Should: `generate(messages, options)` | 코드는 바꾸지 않았다. 옵션은 provider 가 `Settings` 에서 읽고, 호출자가 요청별로 옵션을 넘기는 사용처가 없다. `options` 인자를 추가하면 쓰이지 않는 인터페이스가 생긴다 (MVP 범위 최소화). 문서를 `generate(messages)` + `external` 속성으로 맞추는 쪽을 제안한다 | ARCHITECTURE §6 수정 (Codex) |

### plan 과 다르게 결정한 것 (추가)

- **학습 노트를 Claude 가 초안 작성.** AGENTS.md §2 는 `docs/learning/**` 을 "Codex 작성, Claude 보강" 으로 둔다. 그러나 Phase 7 plan 의 `touches` 에 `llm_provider_abstraction.md` 와 `external_llm_consent.md` 가 들어 있고, 재리뷰가 세 노트의 부재를 Must-fix 로 올렸으며, 파일이 아직 없어 동시 작업 충돌이 없다. `rag_evaluation.md` 는 `touches` 밖이지만 exit criteria 의 "학습 노트 전체 체크 — 누락분 보강" 에 해당해 함께 썼다. 세 파일 모두 front matter 에 "초안, Codex 검토 대상" 을 적었다. Codex 가 다시 쓰기를 원하면 덮어써도 된다.
- 작성 중 알게 된 비대칭: `OllamaProvider` 는 출력이 `num_predict` 에서 잘렸는지 검사하지 않는다 (`ClaudeProvider` 는 `max_tokens` 잘림을 오류로 올린다). 코드는 바꾸지 않았고 노트에 한계로 적었다. 고칠지 여부는 Codex 결정.

## 사용자 승인 기록 (2026-12-13)

재리뷰 대응 보고 후 사용자가 다음 두 가지를 명시적으로 승인했다 ("둘 다 승인한다").

1. **외부 전송 리스크 수용 (Must 2).** 외부 서비스·AI 전송에 대한 명시적 허가 문구가 확인되지 않은 상태에서, 실제 API 검증을 위해 근로기준법 제26조 본문 1건과 테스트 질문을 Anthropic 으로 전송하는 것. 범위는 이 검증에 한정되며 운영 기본값 `ALLOW_EXTERNAL_LLM=false` 는 그대로다. `/query` smoke 는 검색된 근로기준법 조문이 함께 전송되므로 실행 전 범위를 다시 알린다.
2. **plan `touches` 밖 변경 범위 (Should).** `src/labor_ai/api/routes.py`, `src/labor_ai/query/service.py`, `src/labor_ai/generate/provider.py`, `src/labor_ai/generate/providers/ollama.py` (이동 포함), `pyproject.toml`, `uv.lock`, `.env.example`, `tests/**`, `docs/learning/rag_evaluation.md`.

남은 것은 크레딧 확보 후의 실제 API 검증 (Must 1) 과 Codex 쪽 문서 (plan `touches`, ARCHITECTURE §6, 학습 노트 검토) 다.

## Codex 3차 재리뷰 대응 (2026-12-13)

판정: Phase 7 미합격 유지 (`implementation_verified_only`). 학습 노트 3건은 통과, 외부 전송은 사용자 승인에 따른 수용된 잔여 리스크로 정리됐다. 남은 Must-fix 는 실제 Claude 성공 응답 하나다.

- **실제 API 재시도:** 통합 테스트를 다시 실행했으나 여전히 HTTP 400 "credit balance is too low". 변화 없음.
- **ARCHITECTURE §6 과 plan `touches` 를 Claude 가 수정했다.** 두 파일은 Codex 소유다 (AGENTS.md §2). Codex 가 두 번의 재리뷰에서 "계획 소유자가 반영" 이라고만 적고 직접 고치지 않아, 사용자가 2026-12-13 "니가 고쳐라" 로 이번 수정을 Claude 에게 지시했다. 이번 한 번에 한정된 예외이며 소유 규칙 자체는 바뀌지 않았다.
  - `docs/ARCHITECTURE.md`: 컴포넌트 표와 §5 흐름, §6 을 실제 인터페이스 (`generate(messages) -> Reply`, `external: bool`) 로 맞추고, 옵션을 `Settings` 에서 읽는다는 것·`external_llm_used` 의 의미·오류 계약을 적었다. 스키마 표의 `external_llm_used` 설명도 같은 의미로 고쳤다. 코드는 바꾸지 않았다.
  - `docs/plan/08_phase7_provider_ops.md`: `touches` 에 리뷰가 나열한 실제 변경 경로를, `learning_notes` 에 `rag_evaluation.md` 를 추가했다. `status` 등 다른 항목은 건드리지 않았다.

## 실제 Claude API 검증 — 성공 (2026-12-14)

사용자가 Console 조직에 크레딧을 구매한 뒤 실행했다. `.env` 는 건드리지 않았고, 각 명령·프로세스에만 `ALLOW_EXTERNAL_LLM=true` 를 주었다. 자격 증명은 `ant auth login` 프로필 (SDK 자체 탐색) 이며 `ANTHROPIC_API_KEY` 는 설정하지 않았다.

환경: anthropic SDK 2.20.0, `CLAUDE_MODEL=claude-opus-5-5`, `CLAUDE_EFFORT=medium`, `CLAUDE_MAX_TOKENS=16000`, beta `server-side-fallback-2026-07-01` + `fallbacks="default"`.

### 1. provider 통합 테스트 — 3 passed

`ALLOW_EXTERNAL_LLM=true uv run pytest -q -rs tests/generate/test_claude_integration.py` → **3 passed** (5.31s).

| 테스트 | 결과 |
|---|---|
| 실제 답변이 인용 검증을 통과 | 통과 — 답변에 "30일" 과 `[[1]]` 인용, `grounding_ok=True` |
| 근거에 답이 없는 질문 (최저임금 금액) 에 `NO_ANSWER` | 통과 |
| 잘못된 키 → `LLMUnavailableError`, 키 미노출 | 통과 |

같은 요청을 한 번 더 보내 응답 필드를 기록했다: `model=claude-opus-5-5`, `stop_reason=end_turn`, content 블록 `["thinking", "text"]`, 입력 663 토큰·출력 219 토큰, 응답 1.72초 (1회 관측). thinking 블록이 함께 오지만 provider 는 text 블록만 이어 붙이므로 답변에 섞이지 않는다.

### 2. `/query` 전체 경로 smoke — 1회, `state=ok`

사용자가 "1회 실행" 을 승인한 뒤 (검색된 근로기준법 조문이 함께 전송된다는 점을 알림) 임시 서버 (127.0.0.1:8077, `ALLOW_EXTERNAL_LLM=true`) 를 띄워 한 번 호출하고 종료했다.

요청: `{"q": "해고하려면 며칠 전에 예고해야 하나요?", "as_of": "2026-12-12", "provider": "claude"}`

| 항목 | 값 |
|---|---|
| HTTP / state | 200 / `ok` |
| provider / llm_model_version | `claude` / `claude-opus-5-5` |
| grounding_ok | `true` |
| citations | `[[1]]` → 근로기준법 제26조 |
| retrieved (k=10) 1위 | 근로기준법 제26조 |
| 응답 키 | Ollama 응답과 동일 (`answer`, `citations`, `embedder_model_version`, `grounding_ok`, `llm_model_version`, `notice`, `provider`, `request_id`, `retrieved`, `state`) |
| 전체 소요 | 10.36초 (임베딩 모델 적재 포함, 1회 관측) |
| audit (request_id `09c45f97-1853-479d-9f07-dbcbd2dca693`) | `provider=claude`, `external_llm_used=true`, `generation_attempts=1`, `grounding_ok=true` |

서버 로그에 Anthropic 호출은 `200 OK` 1건이고 `sk-ant` 문자열은 없다.

### 3. Codex M1 항목 대조

| M1 이 요구한 것 | 상태 |
|---|---|
| 실제 계정에서 `claude-opus-5-5` 요청 수락 | 확인 |
| `output_config.effort` + `fallbacks` + beta header 조합이 응답 반환 | 확인 (정상 응답 경로. **fallback 이 실제로 발동하는 경우 — 안전 분류기 거절 — 는 관측하지 못했다**) |
| 실제 text/thinking 응답이 인용 검증과 `/query` 계약 통과 | 확인 (질문 1개) |
| 실제 API 오류가 503 으로 매핑 | provider 단위로 확인 (잘못된 키, 크레딧 부족 400 → `LLMUnavailableError`). `/query` 에서 실제 오류로 503 이 나오는 것은 실제 API 로는 실행하지 않았다 (가짜 provider 테스트로만 확인) |

### 한계

- 실제 API 로 확인한 것은 질문 2종 (provider 테스트) 과 `/query` 1회다. 32문항 골든셋을 Claude 로 돌린 품질 측정은 하지 않았다 (요청받지 않았고 원문 전송 범위가 커진다).
- 재생성 경로 (인용 검증 실패 후 2차 호출), `stop_reason=refusal`·`max_tokens` 경로는 실제 API 에서 발생하지 않아 가짜 클라이언트 테스트로만 검증돼 있다.
- 지연·토큰 수치는 각 1회 관측이며 성능 주장이 아니다.
- 누적 실제 호출: 성공 생성 4회 안팎 (테스트 2 + 기록용 2 + `/query` 1, 잘못된 키 1회는 거절). 비용은 Console 사용량 화면에서 확인해야 하며 여기서는 측정하지 않았다.

## Codex 종료 재리뷰 결과 (2026-12-14) — Phase 7 합격

이번 리뷰부터 사용자 지시 (2026-12-14) 로 Claude 가 `codex exec` 로 Codex 를 직접 실행했다 (codex-cli 0.177.3, sandbox `workspace-write`). Codex 는 리뷰 문서와 `docs/plan/00_phases.md`, `docs/plan/08_phase7_provider_ops.md` 의 상태만 수정했고 코드·테스트·외부 API 는 실행하지 않았다고 보고했다.

- **판정: 합격 (`passed`).** M1·S1·S2 해소, exit criteria 6개 모두 충족.
- 실제 API 에서 관측하지 못한 경로 (refusal, max_tokens, 재생성, fallback 발동, `/query` 503) 는 비차단 한계로 수용됐다. 그 경로가 실제 API 로 검증됐다고 주장하지 않는다.
- 외부 원문 전송의 명시적 허가 문구는 여전히 "확인 못 함" 이며, 사용자 승인에 따른 잔여 리스크로 남는다. 기본값 `ALLOW_EXTERNAL_LLM=false` 유지.
- REQUIREMENTS §6 MVP Done 6개 항목: Codex 판정상 모두 충족 (새 11건의 색인이나 Claude 골든셋 측정을 뜻하지 않는다).

이월 (Codex 결정):

| 항목 | 결정 |
|---|---|
| 새로 수집한 법령 11건 색인·질문셋 개정 | 보류 — 원문·조문 대조와 index build 를 먼저 하고, q026·q027 을 답변형으로 개정 |
| Ollama `num_predict` 잘림 검사 | 보류 — 공식 종료 신호 확인과 fixture 마련 후 provider·회귀 테스트를 함께 수정 |
| q026·q029 거절 결정론화 | 보류 |
| q031 거절 결정론화 | 하지 않는다 (MVP 범위 확장) |

Claude 가 이 판정으로 수정한 코드는 없다.

