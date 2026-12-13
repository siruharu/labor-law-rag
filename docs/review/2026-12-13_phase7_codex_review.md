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
