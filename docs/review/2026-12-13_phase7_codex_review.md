---
phase: 7
reviewer: codex
date: 2026-12-13
status: passed
---

# Phase 7 Provider·운영 구현 리뷰

## 검토 범위

- `docs/plan/08_phase7_provider_ops.md`
- `docs/05_implementation/08_phase7.md`
- Claude provider, provider gate, `external_llm_used`
- audit 보존 CLI
- README 운영 가이드 및 테스트 기록

## 확인 결과

- 구현 기록상 `make check`는 218 passed로 기록되어 있다.
- Claude provider·audit retention·API 계약 테스트가 추가되어 있다.
- `ALLOW_EXTERNAL_LLM=false` 게이트와 provider별 응답 shape 테스트가 있다.
- 현재 세션의 독립 targeted 테스트 실행은 Ollama 통합 구간에서 장시간 정체되어 중단했으므로, 구현 기록의 218 passed를 독립적으로 재현한 것으로 간주하지 않는다.

## Must-fix

### M1. 실제 Claude API 검증 전 Phase 7 합격 불가

구현 기록이 명시한 대로 실제 Claude API 호출은 하지 않았다. 따라서 현재 검증된 것은 가짜 client에 대한 요청 shape와 예외 매핑뿐이며, 다음은 미검증이다.

- 실제 계정에서 `claude-opus-5-5` 요청이 수락되는지
- `output_config.effort`, `fallbacks`, beta header 조합이 실제 응답을 반환하는지
- 실제 text/thinking/fallback 응답이 citation verifier와 `/query` 계약을 통과하는지
- 실제 API 오류가 503으로 안전하게 매핑되는지

실제 API 호출은 비용·외부 전송 동의가 필요하므로 Codex가 임의로 수행하지 않는다. 사용자 승인과 자격 증명이 없으면 Phase 7 상태를 `implementation_verified_only`로 유지하고, exit criteria의 “provider 전환 완료”를 합격으로 표시하지 않는다.

### M2. 외부 전송 동의와 원문 전송 범위의 운영 확인 미완료

`ALLOW_EXTERNAL_LLM=true`는 게이트로 구현됐지만, 실제로 질문과 검색된 법령 원문이 외부 provider로 전송된다. NFR-LIC-01의 이용 조건·법령 원문 전송 가능 여부는 확인되지 않았다. README의 운영자 확인 문구만으로는 승인 근거가 되지 않는다.

Phase 7 완료 전 다음 중 하나가 필요하다.

- 공식 이용 조건 확인 및 확인일·URL을 운영 문서에 기록
- 외부 provider 테스트를 로컬 샘플/비공개 데이터로 제한하고 법령 원문 전송은 명시적으로 보류

## Should-fix

### S1. 계획의 `touches`와 실제 변경 파일 정합성

구현 기록이 설명한 대로 `api/routes.py`, `query/service.py`, provider protocol/Ollama, `pyproject.toml`, `uv.lock`, `.env.example`, `tests/**`까지 수정됐다. `docs/plan/08_phase7_provider_ops.md`의 `touches`에는 이 경로들이 없다. 구현 노트의 “plan과 다르게 결정한 것”만으로 끝내지 말고, Claude가 계획을 승인 전 상태에서 갱신하거나 변경 범위를 사용자에게 재승인 받아야 한다.

### S2. ARCHITECTURE의 provider 경로와 실제 코드 경로

ARCHITECTURE는 `providers/ollama.py`를 전제로 하지만 실제 Ollama 구현은 `src/labor_ai/generate/ollama.py`에 있고 Claude만 `generate/providers/claude.py`에 있다. provider interface의 실제 `generate(messages)` 시그니처, `external` 속성, 실제 모듈 경로를 문서와 일치시켜야 한다.

### S3. 학습 노트 누락

Phase 7 exit criteria의 `docs/learning/llm_provider_abstraction.md`, `docs/learning/external_llm_consent.md` 및 Phase 6 `rag_evaluation.md`가 아직 미착수다. Phase 7 합격 전 작성하거나, 소유권에 따라 Codex/Claude의 핸드오프를 명확히 해야 한다.

## 공식 문서 대조

Claude provider 기록에 적힌 서버 측 fallback beta와 모델 ID는 현재 Anthropic 공식 문서에서 확인된다: [서버 측 refusal fallback](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback), [모델 개요](https://platform.claude.com/docs/en/models/overview), [Messages API reference](https://platform.claude.com/docs/en/api/http/beta/messages/create). 다만 이는 코드가 실제 계정에서 성공했다는 뜻은 아니며 M1의 smoke test를 대체하지 않는다.

## 판정

**Phase 7 변경 요청.** 가짜 client 테스트는 유효하지만 실제 Claude API와 외부 원문 전송 조건이 검증되지 않아 현재 합격 처리할 수 없다. M1·M2를 사용자 승인 범위 안에서 해결하고, 문서·계획·학습 노트 정합성을 정리한 뒤 재리뷰한다.

## 재리뷰 — 2026-12-13 후속 기록

### 확인된 반영

- Ollama 구현 경로가 `src/labor_ai/generate/providers/ollama.py`로 이동되어 ARCHITECTURE의 모듈 경로 문제는 해소됐다.
- 실제 Claude 통합 테스트가 추가됐고, 잘못된 키가 `LLMUnavailableError`로 매핑되는 경로까지 테스트 대상에 포함됐다.
- 실제 호출도 시도했으나 Anthropic API가 `credit balance is too low`로 HTTP 400을 반환했다. 따라서 인증·네트워크 도달성은 확인됐지만 모델명, `output_config.effort`, beta fallback 조합의 성공 응답과 citation verifier 통과는 여전히 검증되지 않았다. 통합 테스트의 skip 또는 실패를 성공으로 간주하지 않는다.
- README에 외부 전송 사실, 기본 차단, 운영자 opt-in, 국가법령정보센터의 확인 URL과 확인하지 못한 범위가 기록됐다. 이는 운영 경고로는 충분하지만, 제3자/AI 서비스 전송의 명시적 허가 근거를 확인한 것은 아니다.

### 남은 Must-fix

1. **실제 provider 전환 exit criterion 미충족.** 크레딧 부족으로 실제 `/query` 경로 및 실제 생성 응답을 확인하지 못했다. Phase 7은 `implementation_verified_only`로 유지한다. 사용자가 비용·외부 전송을 승인하고 크레딧이 준비된 경우에만 통합 테스트와 최소 `/query` smoke를 재실행한다. 그 전에는 Phase 7 합격 또는 MVP 완료를 선언하지 않는다.
2. **외부 원문 전송의 법적 근거 미확정.** README가 확인 불가를 정직하게 표시한 점은 인정하지만, NFR-LIC-01의 완료 증거는 아니다. 공식 약관 확인 전까지 운영 기본값 `ALLOW_EXTERNAL_LLM=false`를 유지하고, 실제 검증은 비공개/합법적으로 전송 가능한 샘플로 제한하거나 사용자에게 명시적 리스크 수용을 받는다.
3. **exit criterion의 학습 노트 미충족.** `docs/learning/rag_evaluation.md`, `docs/learning/llm_provider_abstraction.md`, `docs/learning/external_llm_consent.md`가 아직 없다. Phase 7 계획의 요구사항과 구현 기록 모두 미완료다.

### 남은 Should-fix

- `docs/plan/08_phase7_provider_ops.md`의 `touches`가 실제 변경 파일(`routes.py`, `query/service.py`, provider protocol, `pyproject.toml`, `uv.lock`, `.env.example`, `tests/**`)과 불일치한다. 계획 소유자인 Claude가 변경 범위를 갱신하고 사용자 재승인을 받아야 한다.
- ARCHITECTURE §6은 `generate(messages, options)`를 명시하지만 실제 provider는 `generate(messages)`를 구현한다. `options`를 실제로 도입하거나 문서를 실제 인터페이스로 수정해야 한다. `external` 속성 및 audit 의미도 같은 절에서 계약으로 명시한다.

### 최종 판정

**변경 요청 유지 — Phase 7 미합격.** 코드 경로 정리는 확인됐으나, 실제 Claude 성공 응답 검증·외부 전송 조건·학습 노트·계획/아키텍처 정합성이 남아 있다. 현재 기록으로는 “구현 완료 및 fake/integration 준비 완료”까지만 판정한다.

## 재리뷰 — 승인 및 문서 보강 후

### 해소 또는 수용된 항목

- `docs/learning/rag_evaluation.md`, `llm_provider_abstraction.md`, `external_llm_consent.md`가 추가됐다. 초안의 사실관계는 구현 기록과 일치하며, 정량 주장을 새로 만들지 않아 S3는 해소로 판정한다.
- 사용자가 근로기준법 제26조 본문과 테스트 질문을 Anthropic으로 보내는 일회성 검증 및 계획 범위 밖 변경을 명시적으로 승인했다. 따라서 외부 전송은 **사용자 승인에 따른 수용된 잔여 리스크**로 기록할 수 있다. 다만 이것은 국가법령정보센터가 AI 서비스 전송을 명시적으로 허용한다는 법적 확인은 아니며, 운영 기본값 `ALLOW_EXTERNAL_LLM=false`는 유지해야 한다.

### 잔여 사항

1. **M1 유지 — 실제 Claude 성공 응답 미검증.** 기록된 호출은 모두 크레딧 부족 HTTP 400으로 끝났다. 인증·네트워크 도달성만 확인됐고, 모델/effort/fallback 조합의 성공 응답, 인용 검증, 실제 `/query` smoke는 확인되지 않았다. 크레딧이 확보된 뒤 통합 테스트와 실제 검색을 포함한 `/query` 1회를 실행하기 전에는 provider 전환 exit criterion을 충족으로 표시할 수 없다.
2. **ARCHITECTURE §6 불일치.** 실제 구현은 `generate(messages)`인데 문서는 `generate(messages, options)`를 계약으로 남기고 있다. 구현을 바꾸지 않는다면 문서를 실제 인터페이스(`generate(messages)`, `external`)에 맞춰 수정해야 한다.
3. **Phase 7 plan `touches` 미갱신.** 사용자가 추가 변경 범위를 승인했지만 `docs/plan/08_phase7_provider_ops.md`의 목록에는 여전히 실제 수정 경로가 빠져 있다. 승인 이력만으로 계획 정합성이 자동 충족되지는 않으므로 계획 파일에 반영해야 한다.

### 재판정

**Phase 7 미합격 유지 (`implementation_verified_only`).** 학습 노트와 사용자 승인 사항은 반영됐지만, 실제 Claude 성공 응답 검증이 유일한 Must-fix로 남아 있다. API 크레딧 확보 후 성공 smoke 결과가 추가되고 ARCHITECTURE §6 및 plan `touches`가 정리되면 종료 재리뷰한다.

## 문서 항목 재검토 — plan·ARCHITECTURE·learning

### 1. Phase 7 plan `touches`

현재 목록은 `claude.py`, `config.py`, `retention.py`, `README.md`, 학습 노트 2건만 포함한다. 실제 Phase 7 변경·추가 범위에는 다음도 포함된다.

- `src/labor_ai/api/routes.py`
- `src/labor_ai/query/service.py`
- `src/labor_ai/generate/provider.py`
- `src/labor_ai/generate/providers/ollama.py` (기존 모듈 이동)
- `pyproject.toml`, `uv.lock`, `.env.example`
- `tests/api/**`, `tests/query/**`, `tests/generate/**`, `tests/audit/**`
- `docs/learning/rag_evaluation.md`

사용자 승인 기록은 확인했지만, 계획 파일의 변경 대상 목록 자체는 아직 갱신되지 않았다. **Should-fix 유지**다. 계획 소유자가 목록과 `learning_notes`에 실제 산출물을 반영해야 한다.

### 2. ARCHITECTURE §6 provider 계약

문서:

```python
generate(messages, options) -> Reply
```

실제 Protocol 및 두 구현:

```python
generate(messages) -> Reply
external: bool
```

현재 `options`는 호출부에서 전달되지 않고 각 provider가 `Settings`에서 설정을 읽는다. 따라서 문서를 현재 구현에 맞춰 `generate(messages)`와 `external` 속성 계약으로 수정하는 것이 일관되며, 사용하지 않는 `options`를 코드에 추가할 필요는 없다. **Should-fix 유지**다.

### 3. 학습 노트

다음 세 문서는 존재하며 구현·평가 결과와 대조했다.

- `rag_evaluation.md`: 골든셋 지표, 반복 평가, 생성 시도 audit 연결이 `eval/run.py`와 일치한다.
- `llm_provider_abstraction.md`: Protocol, provider별 오류/거절/잘림 처리, 외부 호출 감사 기준이 실제 코드와 일치한다. 실제 Claude 성공 응답이 미검증이라는 제한도 명시돼 있다.
- `external_llm_consent.md`: 기본 차단·설정 검증·요청 게이트·감사·보존 CLI 흐름과 외부 전송 조건의 미확정 범위를 정확히 구분한다.

정량 수치를 새로 주장하지 않고 기준 문서로 연결한 점도 적절하다. 학습 노트 검토 결과는 **통과**다.

### 문서 검토 결론

학습 노트는 승인 가능하다. plan `touches`와 ARCHITECTURE §6은 실제 코드와 맞도록 수정해야 하며, 이 두 문서 정합성 문제와 실제 Claude 성공 smoke 미검증 때문에 Phase 7 종료 판정은 보류한다.

## 종료 재리뷰 — 2026-12-14

### 1. 직전 Must-fix·Should-fix 대조

- **M1 실제 Claude 성공 응답 검증: 해소.** `eb214d2`의 기록에 따르면 실제 계정으로 `claude-opus-5-5` 요청이 성공했고, `output_config.effort`, beta header, `fallbacks="default"` 조합이 `200` 응답을 반환했다. 실제 provider 통합 테스트 3건이 통과했고 답변의 인용 검증도 통과했다. 실제 `/query` smoke 1회도 `200 / state=ok / grounding_ok=true`와 `external_llm_used=true`를 기록했다.
- **S1 plan `touches`: 해소.** `4f34284`에서 실제 수정 범위와 `docs/learning/rag_evaluation.md`가 계획에 반영됐다. 사용자 승인 기록과 커밋의 변경 내용이 일치한다.
- **S2 ARCHITECTURE §6: 해소.** `4f34284`에서 실제 계약인 `generate(messages) -> Reply`, `external: bool`, Settings 기반 옵션, 오류·감사 의미와 구현 경로를 반영했다. 현재 provider 계약과 일치한다.

실제 API에서는 `stop_reason=refusal`, `max_tokens`, citation 실패 후 재생성, 서버 fallback의 실제 발동을 관측하지 못했고, 실제 API 장애가 `/query`에서 503으로 변환되는 경로도 실행하지 않았다. 이는 fake client 테스트와 provider 오류 매핑 코드·기존 API 계약 테스트로 검증된 비차단 한계로 **수용**한다. 실제 API가 해당 경로까지 검증됐다고 주장하지 않는다.

외부 원문 전송의 법적 허가 문구는 여전히 **확인 못 함**이다. 2026-12-13 사용자 승인으로 근로기준법 제26조와 테스트 질문을 이번 검증에 한해 전송했고, `ALLOW_EXTERNAL_LLM=false` 기본값과 요청 전 opt-in 게이트는 유지된다. 이를 잔여 리스크 수용 근거로 삼되, 국가법령정보센터가 모든 AI 전송을 명시적으로 허가했다는 판정은 하지 않는다.

### 2. Phase 7 exit criteria

| 기준 | 판정 | 근거·범위 |
|---|---|---|
| Claude 전환 후 `/query` 동일 인터페이스 | **충족** | 실제 `/query` 1회가 200/ok, 기존 응답 키, citation·grounding·audit을 확인했다. Claude 골든셋 전체 측정은 아님 |
| 외부 LLM 차단 시 403 `provider_not_allowed` | **충족** | API 계약 테스트와 provider 생성 전 gate 테스트 |
| `external_llm_used` 정확 기록 | **충족** | 실제 smoke에서 `true`, 생성 전 종료·실패 시도는 테스트로 확인 |
| Dockerfile 예시·Ollama 네트워크 가이드 | **충족** | README 및 구현 기록의 빌드·`/health` 확인 |
| audit 보존 CLI 삭제·마스킹 | **충족** | 테스트와 dry-run 기록 |
| 학습 노트 전체 체크 | **충족** | 세 학습 노트 존재·대조 완료 |

**최종 판정: 합격.** Phase 7은 `passed`로 종료한다. 위의 실제 API 미관측 경로와 단회 smoke·지연 측정은 제한사항으로 수용하며, 성능·거절 안정성·fallback 발동에 관한 일반화 주장은 하지 않는다.

### 3. 이월 결정

#### (a) 2026-12-13 수집 법령 11건의 색인과 골든셋

**보류.** 현재 11건은 `job.status=done`이나 `index_state=pending`이고 조문 파싱 정확성도 검토하지 않았다. 다음 작업에서 원문·조문 대조와 index build를 먼저 수행한 뒤 `eval/dataset.jsonl`을 별도 변경한다.

- q026은 최저임금이 색인되면 거절형이 아니라 답변형으로 바뀌므로 gold citation과 expected phrases를 새로 정한다.
- q027도 퇴직급여법이 색인되면 현재 `must_refuse=true`를 유지할 수 없으므로 정확한 조문 확인 후 gold citation·phrases를 추가한다.
- 색인 후에도 q029와 q031은 별도 정책 여부를 다시 평가한다.

#### (b) Ollama `num_predict` 잘림 검사

**보류.** Claude와 Ollama 사이의 잘림 처리 비대칭은 개선 후보지만 Phase 7 exit blocker는 아니다. Ollama 응답의 종료 신호가 실제 버전에서 잘림을 의미하는 조건을 공식 문서와 fixture로 먼저 고정한 뒤 provider와 회귀 테스트를 함께 수정한다.

#### (c) q026·q029·q031 거절 결정론화

- **q026: 보류.** 11건 색인 여부에 따라 기대 결과가 바뀌므로 색인·질문셋 결정 뒤 판단한다.
- **q029: 보류.** 존재하지 않는 조문 번호 판정 정책은 Phase 7 범위가 아니다. 실제 오답 관측 시 조문 존재성 gate의 범위를 다시 승인받는다.
- **q031: 하지 않는다.** 비법령 주제 전반을 분류기로 확장하는 것은 MVP 범위를 넓힌다. 현재 골든셋의 관측 한계로 남긴다.

### 4. REQUIREMENTS §6 MVP Done 대조

1. **충족.** `make up`으로 PostgreSQL+pgvector를 기동하고 `alembic upgrade head`가 성공한 기록이 있다.
2. **충족.** 4개 법령의 본법·시행령·시행규칙 12건이 `job.status=done`이다. 11건의 pending 색인은 수집 완료 조건과 다르다.
3. **충족.** `eval/run.py`가 32문항(요구사항의 최소 30문항)을 실행해 결과 JSON을 산출했다.
4. **충족.** `docs/evaluation/mvp_baseline_2026-12-12.md`에 실측값, 비교 대상, 하드웨어·Ollama 버전·모델 태그가 있다.
5. **충족.** `docs/learning/`에 Phase 1–6 학습 노트가 각 1개 이상 있다.
6. **충족.** Claude의 선행 리뷰 노트와 Codex의 Phase 리뷰 노트가 존재하며 본 절로 Phase 7 Codex 승인을 기록한다.

REQUIREMENTS §6의 여섯 항목은 현재 기록 기준 모두 충족한다. 이는 MVP Done의 재현 가능한 측정·문서·리뷰 조건을 판정한 것이며, 새 11건의 색인 완료나 Claude 골든셋 품질 측정을 의미하지 않는다.
