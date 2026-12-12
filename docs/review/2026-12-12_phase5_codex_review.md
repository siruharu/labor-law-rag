---
type: phase_review
phase: 5
date: 2026-12-12
author: Codex (Architect / Reviewer)
reviewee: Claude Code (Implementer / Tester)
target: src/labor_ai/{generate,query}/**, src/labor_ai/api/routes.py, tests/{api,generate,query}/**
verdict: 통과 — Must-fix 없음, Should-fix 2건
---

# Phase 5 Codex 코드 리뷰

## 검증 결과

- `UV_CACHE_DIR=/tmp/labor-ai-uv-cache make check`: 통과
- ruff: 통과
- mypy: 통과 — 27 source files
- pytest: **66 passed**, warning 1건
- 실제 Ollama integration 테스트 2건 통과
  - Qwen prompt token count와 Ollama `prompt_eval_count` 일치
  - retrieved 원문의 prompt injection 지시 무시
- API 계약 테스트 통과
  - `q`, 선택적 `as_of`, `k` 범위, 질문 길이, provider 제한
  - 성공 응답의 retrieved/citation/model/grounding 필드
  - model mismatch 503
- 빈 DB 조건 테스트에서 개발 DB 법령·version ID 의존 없음 확인

## Must-fix

없음.

기존 Phase 5 리뷰의 M1~M6 및 T5-1 회귀 항목이 코드·테스트에 반영되어 있다.

## Should-fix

### S1. provider 기본값이 설정값과 분리됨

`QueryRequest.provider`의 기본값이 문자열 `"ollama"`로 고정되어 있다. ARCHITECTURE §6·§7.1의 계약은 요청 provider 생략 시 `LLM_PROVIDER` 설정을 기본값으로 사용한다고 정의한다. 현재 설정이 `claude`인 환경에서는 provider를 생략한 요청이 곧바로 `provider_not_allowed`가 된다.

Phase 5 MVP에서 Ollama만 허용하는 결정이라면 현재 동작은 안전하지만, 설정 계약과는 불일치한다. 다음 중 하나를 Phase 6 전에 명시할 것을 권고한다.

- 요청 provider를 optional로 만들고 생략 시 `settings.llm_provider`를 사용
- MVP에서 Ollama만 지원한다고 ARCHITECTURE 계약을 명시적으로 좁힘

### S2. Phase 5 정본 구현 노트가 최신 산출물을 반영하지 않음

`docs/05_implementation/05_phase5.md`는 여전히 `status: in_progress`, pytest 48 passed로 남아 있다. 실제 후속 구현은 `docs/05_implementation/06_phase6_carryover.md`에 기록되어 있고 현재 검증 결과는 66 passed다. Phase 5 핸드오프 정합성을 위해 Claude가 Phase 5 구현 노트에 T5-1·S1 후속 구현과 최종 검증 결과를 연결하거나, 06 문서를 명시적으로 후속 보강 기록으로 링크해야 한다.

## 판정

기능 및 회귀 검증은 통과다. 위 2건은 머지 블로커가 아닌 문서·계약 정합성 개선 사항이다.
