---
phase: 5
status: in_progress
---

# Phase 5 구현 기록

## 수정 파일

- `.env.example`
- `src/labor_ai/api/routes.py`
- `src/labor_ai/core/config.py`
- `src/labor_ai/generate/**`
- `src/labor_ai/query/**`
- `tests/generate/**`
- `tests/query/**`
- `tests/test_health.py`

## 구현 내용

- Ollama `/api/chat` provider를 추가하고 `think=false`, `num_ctx`, `num_predict`, `temperature`를 명시한다.
- Qwen tokenizer revision 고정 설정과 LLM tokenizer 기반 context packing을 연결했다.
- 시스템 프롬프트에서 retrieved 원문을 신뢰하지 않는 참고 자료로 격리하고 prompt injection 방어 문구를 적용했다.
- `[[N]]` 및 `[법령명 제N조]` citation 추출과 chunk·시행일·text 검증을 추가했다.
- grounding 실패 시 최대 1회 재생성하고, 실패하면 안전 응답과 audit을 저장한다.
- `/query`와 `answer_audit` 저장 흐름을 추가했다.
- Settings 검증 오류에서 OC 입력값이 노출되지 않도록 설정했다.

## 검증 결과

- `ruff check .`: 통과
- `mypy src`: 통과 — 27 source files
- `pytest -q`: 48 passed, warning 1건
- 실제 Ollama `/api/chat` 호출 완료: `qwen3:4b-instruct` 응답 생성 성공.
- 실제 전체 query 흐름 완료: 질문 임베딩 → 기준일 검색 → Qwen 생성 → citation 검증 → `answer_audit` 저장, 최종 `state=ok`.
- 실제 prompt budget 검증: 로컬 Qwen tokenizer 계산 875 tokens = Ollama `prompt_eval_count` 875.
