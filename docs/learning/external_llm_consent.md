---
phase: 7
topic: 외부 LLM 전송 동의 — opt-in 게이트, 감사 기록, 법령 데이터 이용 조건
commits: 83a662a (core/config.py, api/routes.py, query/service.py, audit/retention.py, README.md)
sources:
  - docs/REQUIREMENTS.md NFR-LIC-01, NFR-AUDIT-01
  - docs/ARCHITECTURE.md §7.1
  - docs/05_implementation/08_phase7.md
  - README.md "법령 원문의 외부 전송과 이용 조건"
author: claude (초안 — Phase 7 plan 의 touches 에 포함. Codex 검토·보강 대상)
---

# 외부 LLM 전송 동의 — "쓸 수 있다" 와 "보내도 된다" 는 다른 질문

## 1. 기본 개념

로컬 RAG 에서 외부 LLM 을 켜면 두 가지가 이 머신을 떠난다: **사용자의 질문** 과 **검색된 법령 원문**. 질문에는 개인 사정이 담길 수 있고 (노동 분쟁 상담), 원문은 제3자에게서 받은 데이터다. 그래서 외부 provider 는 기능 스위치가 아니라 **동의가 필요한 데이터 흐름** 으로 다룬다.

## 2. 왜 설정 하나가 아니라 여러 겹인가

| 겹 | 위치 | 막는 것 |
|---|---|---|
| 기본값 꺼짐 | `ALLOW_EXTERNAL_LLM=false` | 아무것도 안 하면 외부 전송 없음 |
| 기동 시 검증 | `core/config.py` — `LLM_PROVIDER=claude` 인데 동의가 꺼져 있으면 설정 로드 실패 | 잘못된 조합으로 서버가 뜨는 것 |
| 요청 시 게이트 | `api/routes.py` — `provider=claude` 요청은 동의가 없으면 403 `provider_not_allowed` | 요청 본문으로 우회하는 것 |
| 감사 기록 | `answer_audit.external_llm_used` | 사후에 "무엇이 나갔나" 를 답할 수 없는 것 |
| 보존 정책 | `audit/retention.py` (delete 또는 mask) | 질문·답변이 무기한 쌓이는 것 |

요청 게이트는 **provider 객체를 만들기 전** 에 걸린다. 403 인 요청은 SDK 클라이언트도, 임베딩 호출도 만들지 않는다 (`tests/api/test_query_contract.py` 가 "403 시 provider 미생성" 을 검사).

동의 플래그와 자격 증명은 별개다. 키가 있다는 것은 "호출할 수 있다" 일 뿐이고, 플래그는 "운영자가 보내기로 결정했다" 는 기록이다. 통합 테스트도 둘 다 있어야 실행된다.

## 3. 내부 동작

```python
# api/routes.py
provider = payload.provider or settings.llm_provider
if provider == "claude" and not settings.allow_external_llm:
    raise HTTPException(status_code=403, detail={"state": QueryState.PROVIDER_NOT_ALLOWED})

# query/service.py
external_llm_used = self._attempts > 0 and getattr(self.provider, "external", False)
```

`external` 은 provider 구현이 스스로 선언한다 (`OllamaProvider.external = False`, `ClaudeProvider.external = True`). 서비스가 provider 이름 문자열을 비교하지 않으므로, 나중에 다른 외부 provider 가 추가돼도 감사 기록이 틀리지 않는다.

보존 CLI:

```bash
uv run python -m labor_ai.audit.retention --dry-run          # 대상 행 수만
uv run python -m labor_ai.audit.retention --mode mask --days 30
```

`mask` 는 행을 남기되 `question`·`answer` 를 `[masked]` 로 바꾸고 실패 원문을 지운다. 통계 (상태, 지연, provider) 는 유지하고 내용만 없앤다.

## 4. 법령 데이터의 이용 조건 — 확인한 것과 못 한 것 (2026-12-13)

| 확인한 내용 | 출처 |
|---|---|
| 「저작권법」 제7조 제1호: "헌법ㆍ법률ㆍ조약ㆍ명령ㆍ조례 및 규칙" 은 "이 법에 의한 보호를 받지 못한다" | 국가법령정보 Open API 로 조회한 저작권법 (시행 2026-10-29) |
| "제공된 법령정보는 영리 목적의 이용을 포함하여 자유로운 활용이 보장됩니다." | <https://open.law.go.kr/LSO/information/guide.do>, <https://www.law.go.kr/LSW/legalCopyright.do?menuId=803&subMenuId=79> |
| 출처를 표기하지 않거나 법제처 이외 기관으로 명기해 제공하는 행위, 위조·변조해 제공하는 행위는 금지 | <https://open.law.go.kr/LSO/information/guide.do> |
| "상업적 이용이 불가능한 API" 를 상업적으로 쓰면 이용이 제한될 수 있다 (어느 API 인지는 그 페이지에 없음) | 같은 페이지 |

- **확인하지 못한 것:** 외부 서비스·AI 로의 전송을 명시적으로 허용하거나 금지하는 문장은 위 페이지들에 없다. Open API 활용신청 시 API 별 개별 조건은 열어 보지 못했다.
- 따라서 이 프로젝트의 결론은 "허용이 확인됐다" 가 아니라 **"금지 근거는 찾지 못했고, 조문 본문은 저작권 보호 대상이 아니며, 출처 표시 의무가 있다"** 까지다. 이것은 법적 판단이 아니다. 기본값을 꺼 둔 이유가 이것이다.
- 수집 대상을 조문 본문으로 한정한 것도 관련이 있다. 별표·서식처럼 제3자 권리가 섞일 수 있는 자료는 수집하지 않는다.

## 5. 기존 백엔드 기술과의 차이

- 외부 API 연동에서 보통 묻는 것은 가용성과 비용이다. LLM 연동은 **요청 본문 자체가 민감 데이터** 라는 점이 다르다. 결제 API 에 카드 번호를 보내는 것과 비슷한 수준으로 "무엇을, 누구 동의로" 를 설계해야 한다.
- feature flag 와 모양은 같지만 의미가 다르다. feature flag 는 켜고 끄는 것이 되돌릴 수 있지만, 이미 전송된 데이터는 되돌릴 수 없다. 그래서 기본값이 꺼짐이고, 감사 기록이 함께 간다.

## 6. 예상 면접 질문

**Q. 외부 LLM 을 선택 기능으로 넣을 때 무엇을 고려했나요?**
A. 질문과 검색된 원문이 외부로 나간다는 점입니다. 기본값을 꺼 두고, 설정 로드·요청 처리 두 곳에서 막고, 실제로 프롬프트가 나갔는지를 감사 테이블에 기록했습니다.

**Q. 키가 설정돼 있으면 동의한 것으로 봐도 되지 않나요?**
A. 키는 다른 용도로 환경에 있을 수 있습니다. 자격 증명은 "가능" 이고 동의는 "결정" 이라 플래그를 분리했습니다.

**Q. 데이터 제공처의 약관에 외부 전송 조항이 없으면 어떻게 하나요?**
A. 없다는 사실을 그대로 기록하고, 확인된 범위 (저작권 비보호, 자유 활용 문구, 출처 표시 의무) 와 확인되지 않은 범위를 나눠 운영 문서에 남겼습니다. 결정은 운영자가 하도록 기본값을 꺼 두었습니다.

**Q. 감사 로그 자체가 개인정보가 되는 문제는?**
A. 보존 기간이 지나면 삭제하거나 내용만 마스킹하는 CLI 를 두었습니다. 마스킹은 상태·지연 같은 통계는 남기고 질문·답변 본문만 지웁니다.
