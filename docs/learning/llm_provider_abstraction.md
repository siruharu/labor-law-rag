---
phase: 7
topic: LLM provider 추상화 — Protocol 하나로 로컬 Ollama 와 Claude API 를 바꿔 끼우기
commits: 83a662a (generate/provider.py, generate/providers/ollama.py, generate/providers/claude.py, api/routes.py, query/service.py)
sources:
  - docs/REQUIREMENTS.md §7, FR-GEN
  - docs/ARCHITECTURE.md §6, §7.1
  - docs/05_implementation/08_phase7.md
  - docs/review/2026-12-13_phase7_codex_review.md
author: claude (초안 — Phase 7 plan 의 touches 에 포함. Codex 검토·보강 대상)
---

# LLM Provider 추상화 — "모델을 바꿔도 나머지 코드는 모른다"

## 1. 기본 개념

RAG 의 생성 단계는 결국 "메시지 목록을 주면 텍스트가 돌아온다" 는 한 가지 동작이다. 이 동작을 인터페이스로 고정하면, 그 뒤에 로컬 모델이 있든 외부 API 가 있든 검색·프롬프트·인용 검증 코드는 바뀌지 않는다.

```python
# generate/provider.py
@dataclass(frozen=True)
class Reply:
    text: str
    model_version: str
    provider: str

class LLMProvider(Protocol):
    model_version: str
    provider: str
    external: bool          # True 면 generate() 가 프롬프트를 이 머신 밖으로 보낸다
    def generate(self, messages: list[dict[str, str]]) -> Reply: ...
```

구현은 두 개다: `providers/ollama.py` 의 `OllamaProvider` (로컬, `external = False`) 와 `providers/claude.py` 의 `ClaudeProvider` (외부, `external = True`).

## 2. 왜 추상화하는가

- **기본은 로컬, 외부는 선택.** 이 프로젝트의 기본값은 `qwen3:4b-instruct` 다. Claude 는 품질 비교나 로컬 GPU 가 없을 때의 대안이다. 둘을 `if provider == ...` 로 서비스 코드 곳곳에 흩으면 인용 검증·재생성·audit 로직이 provider 마다 복제된다.
- **테스트.** `QueryService` 는 `LLMProvider` 만 알면 되므로, 테스트는 네트워크 없이 가짜 provider 를 넣는다 (`tests/query/test_service.py` 의 `ExternalProvider`, `tests/api/test_query_contract.py` 의 `FakeClaudeProvider`).
- **LangChain 을 쓰지 않는 이유.** MVP 규칙상 금지이기도 하지만, 필요한 것은 메서드 하나짜리 인터페이스다. 프레임워크의 추상화 계층을 들이면 "실제로 어떤 HTTP 요청이 나가는가" 가 가려진다.

## 3. 내부 동작 — 공통 계약과 provider 별 차이를 어디서 흡수하나

공통 계약은 세 가지다.

| 계약 | 의미 |
|---|---|
| 성공 | `Reply(text, model_version, provider)` |
| 답할 수 없음 | `text` 가 거절 토큰 (`REFUSAL_TOKEN`, 즉 `NO_ANSWER`) — 오류가 아니라 정상 응답 |
| 장애 | `LLMUnavailableError` → `/query` 는 503 `llm_unavailable` |

provider 마다 다른 것은 **provider 안에서** 이 세 가지로 번역한다.

| 차이 | Ollama | Claude |
|---|---|---|
| system 메시지 | `messages` 안에 `role=system` 으로 그대로 | 최상위 `system` 파라미터로 분리, 나머지만 `messages` |
| 샘플링 | `temperature` 등 옵션 전달 | `temperature` 를 보내지 않는다 (현재 모델이 거부). 깊이는 `output_config.effort` |
| 출력 길이 | `num_predict` | `max_tokens` (`CLAUDE_MAX_TOKENS`) |
| 모델 측 거절 | 해당 없음 | `stop_reason == "refusal"` → `NO_ANSWER` 로 번역 |
| 잘림 | 검사하지 않는다 — `num_predict` 에서 끊겨도 그대로 반환하고, 뒤의 인용 검증이 유일한 방어다 (알려진 비대칭) | `stop_reason == "max_tokens"` → `LLMUnavailableError` |
| 컨텍스트 초과 | HTTP 400 + "context" → `ContextOverflowError` (500 `context_overflow`) | 별도 처리 없음 (기타 상태 오류로 `LLMUnavailableError`) |
| GPU 직렬화 | `GPU_LOCK` 으로 임베딩과 생성이 겹치지 않게 | 해당 없음 |
| 오류 | httpx 예외 → `LLMUnavailableError` | SDK 예외 7종 (인증·권한·404·rate limit·기타 상태·연결·그 외) → 전부 `LLMUnavailableError` |

Claude 쪽에서 지킨 두 가지는 **"잘린 답변을 성공으로 내보내지 않는다"** 와 **"안전 분류기의 거절을 장애로 보고하지 않는다"** 다. 잘린 법률 답변은 인용이 빠진 채 그럴듯하게 보이고, 거절을 503 으로 돌려주면 사용자는 재시도만 반복한다.

오류 메시지에는 SDK 예외의 본문을 넣지 않는다. 고정 문구와 상태 코드만 남기고 원래 예외는 `from error` 로 연결한다 — 키나 요청 내용이 로그·응답으로 새지 않게 하기 위해서다 (`tests/generate/test_claude_provider.py` 가 키 미노출을 검사한다).

## 4. 실제 코드 흐름

```
POST /query {q, provider?}
  routes.py: provider = payload.provider or settings.llm_provider
           : provider == "claude" and not allow_external_llm → 403 provider_not_allowed  (provider 객체를 만들기 전)
           : ClaudeProvider(settings) 또는 OllamaProvider(settings)
  QueryService.run → Prompter.build → provider.generate(messages) → CitationVerifier
                   → 실패 시 재생성 1회 (같은 provider, 대화에 지시문 추가)
                   → audit: provider, llm_model_version, external_llm_used
```

- `ClaudeProvider` 는 SDK 클라이언트를 **첫 `generate()` 때** 만든다. 법률 자문 사전 거절처럼 생성 전에 끝나는 요청은 자격 증명이 없어도 동작한다.
- `external_llm_used = self._attempts > 0 and provider.external` (`query/service.py`). "provider 가 claude 로 선택됐다" 가 아니라 "프롬프트가 실제로 밖으로 나갔다" 를 기록한다. 검색 0건으로 끝난 요청은 `false` 다.
- 자격 증명은 `ANTHROPIC_API_KEY` 가 있으면 그것을, 없으면 SDK 의 자체 탐색 (`ant auth login` 프로필 등) 을 쓴다 (`build_client`).

## 5. 기존 백엔드 기술과의 차이

- 결제 PG 나 스토리지 어댑터를 인터페이스 뒤에 숨기는 것과 구조는 같다 (전략 패턴). 다른 점은 **같은 입력에 출력이 매번 다르다** 는 것이다. 그래서 인터페이스 계약에 "출력 형식" 을 넣을 수 없고, 형식 검증 (인용 검증) 을 provider 밖 공통 단계에 둔다.
- 일반 API 클라이언트는 2xx 면 성공이다. LLM 은 HTTP 200 안에 "거절", "잘림" 이 들어 있다. `stop_reason` 을 읽지 않으면 실패를 성공으로 처리한다.
- provider 를 바꾸면 비용·지연뿐 아니라 **데이터가 어디로 가는지** 가 바뀐다. 그래서 `external` 이 인터페이스의 일부다 ([external_llm_consent.md](external_llm_consent.md)).

## 6. 검증 상태 (있는 그대로)

- 가짜 클라이언트 기준 단위 테스트는 통과한다 (요청 형태, 오류 매핑, 거절·잘림 처리).
- **실제 Claude API 검증 (2026-12-14):** opt-in 통합 테스트 3건 통과, `/query` 를 `provider=claude` 로 1회 호출해 `state=ok`·인용 검증 통과·`external_llm_used=true` 를 확인했다. 응답에는 thinking 블록이 함께 오고 provider 는 text 블록만 쓴다. 재생성·거절·잘림 경로와 fallback 발동은 실제 API 에서 관측하지 못해 가짜 클라이언트 테스트로만 검증돼 있다 (`docs/05_implementation/08_phase7.md`).
- ARCHITECTURE §6 은 2026-12-13 에 실제 인터페이스 (`generate(messages)`, `external`) 로 맞춰졌다.

## 7. 예상 면접 질문

**Q. provider 추상화에서 인터페이스를 어떻게 잡았나요?**
A. 메시지 목록을 받아 텍스트·모델 버전·provider 이름을 돌려주는 메서드 하나와, 외부 전송 여부를 나타내는 `external` 속성입니다. 답할 수 없음은 거절 토큰으로, 장애는 예외 하나로 통일했고 provider 별 차이 (system 파라미터 위치, stop_reason, SDK 예외) 는 각 구현 안에서 그 계약으로 번역합니다.

**Q. 외부 API 가 HTTP 200 을 줬는데 실패로 처리해야 하는 경우는?**
A. 출력이 `max_tokens` 에서 잘린 경우와 텍스트 블록이 비어 있는 경우입니다. 잘린 답변은 인용이 빠진 채 완결된 것처럼 보일 수 있어서 장애로 올립니다. 반대로 안전 분류기의 거절은 장애가 아니라 "답변 없음" 으로 번역합니다.

**Q. 프레임워크 없이 직접 구현한 이유는?**
A. 필요한 추상화가 메서드 하나였고, 요청이 실제로 어떤 파라미터로 나가는지 테스트에서 직접 단언할 수 있어야 했습니다. 가짜 클라이언트로 `model`, `system`, `messages`, `output_config` 를 그대로 검사합니다.

**Q. `external_llm_used` 를 왜 설정값이 아니라 호출 횟수로 계산하나요?**
A. 감사 기록의 질문은 "데이터가 나갔는가" 입니다. provider 가 claude 로 선택됐어도 검색 결과가 없어 생성 전에 끝나면 아무것도 나가지 않았으므로 `false` 여야 합니다.

**Q. 가짜 클라이언트 테스트만으로 충분하지 않았던 이유는?**
A. 가짜 클라이언트 테스트는 "우리가 보내는 요청 형태" 만 증명하고 "API 가 그 요청을 받아 준다" 는 증명하지 못합니다. 그래서 opt-in 통합 테스트를 따로 두었고, 실제 호출이 성공하기 전에는 완료로 표시하지 않았습니다. 지금도 거절·잘림·fallback 발동 경로는 실제 API 에서 본 적이 없어 가짜 클라이언트 검증에 머물러 있습니다.
