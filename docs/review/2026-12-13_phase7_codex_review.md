---
phase: 7
reviewer: codex
date: 2026-12-13
status: changes_requested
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
