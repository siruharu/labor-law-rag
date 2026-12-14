---
phase: 7
owner: claude        # 2026-12-12 역할 교대 (AGENTS.md §1)
status: completed        # 2026-12-14 종료 재리뷰 합격 (docs/review/2026-12-13_phase7_codex_review.md)
estimated: 0.5~1d
entry_criteria:
  - Phase 6 exit_criteria 전부 충족
exit_criteria:
  - `LLM_PROVIDER=claude` 로 전환해도 `/query` 가 동일 인터페이스 응답
  - `ALLOW_EXTERNAL_LLM=false` 일 때 `/query` 가 `provider_not_allowed` (403)
  - `answer_audit.external_llm_used` 가 요청 경로 기준으로 정확히 기록 (Codex §3.8)
  - 운영 Dockerfile 예시 + Compose 밖 Ollama 네트워크 가이드 (host-gateway, host.docker.internal) 문서화
  - audit 보존 기간 만료 레코드 삭제·마스킹 스크립트 (CLI) 동작
  - CLAUDE.md §4 학습 노트 전체 체크 — 누락분 보강
touches:
  - src/labor_ai/generate/providers/claude.py
  - src/labor_ai/core/config.py (gate 추가)
  - src/labor_ai/audit/retention.py
  - README.md
  - docs/learning/llm_provider_abstraction.md
  - docs/learning/external_llm_consent.md
  # 아래는 구현 중 추가된 범위 — 사용자 승인 2026-12-13 (docs/05_implementation/08_phase7.md "사용자 승인 기록")
  - src/labor_ai/api/routes.py
  - src/labor_ai/query/service.py
  - src/labor_ai/generate/provider.py
  - src/labor_ai/generate/providers/ollama.py (generate/ollama.py 에서 이동)
  - pyproject.toml
  - uv.lock
  - .env.example
  - tests/api/**
  - tests/query/**
  - tests/generate/**
  - tests/audit/**
  - docs/learning/rag_evaluation.md
learning_notes:
  - docs/learning/llm_provider_abstraction.md
  - docs/learning/external_llm_consent.md
  - docs/learning/rag_evaluation.md
---

# Phase 7 — Provider 추상화 + 운영 정리

## 목적
Claude API 를 선택적 Provider 로 붙이고 MVP 를 닫는다. 외부 LLM 사용의 opt-in 과 감사 흔적을 완성한다.

## 산출물
- `ClaudeProvider` — Anthropic SDK 호출, `ALLOW_EXTERNAL_LLM=true` gate, 요청 경로 audit.
- `/query` 의 `provider` 파라미터 처리 + 입력 validation.
- Audit 보존 정책 CLI.
- README 운영 가이드.

## 관련 요구사항
FR-GEN-05, FR-API-02, NFR-PRI-01, NFR-AUDIT-01, NFR-LIC-01.

## MVP Done 판정
본 Phase 완료 + REQUIREMENTS.md §6 모든 항목 충족 시 사용자에게 MVP Done 보고.
