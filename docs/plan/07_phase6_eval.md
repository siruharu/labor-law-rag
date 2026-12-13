---
phase: 6
owner: claude        # 2026-12-12 역할 교대 (AGENTS.md §1)
status: pending_approval
estimated: 1d
entry_criteria:
  - Phase 5 exit_criteria 전부 충족
  - `eval/dataset.jsonl` 30 문항 이상 (Codex 작성, Claude 리뷰 완료 — 2026-12-12 역할 교대)
exit_criteria:
  - `python eval/run.py --dataset eval/dataset.jsonl` 실행 성공
  - 결과 JSON 이 `eval/runs/<ts>.json` 에 저장
  - 측정값이 `docs/evaluation/mvp_baseline_<date>.md` 에 기록 (하드웨어·Ollama 버전·qwen3:4b-instruct·bge-m3·pgvector 버전·prompt_hash·num_ctx 포함)
  - 평가 스크립트가 빈 데이터·누락 필드·잘못된 gold citation 을 **명확히 실패**시킴 (Codex §3.9)
  - `SIMILARITY_THRESHOLD` 후보값을 골든셋 ROC 로 기록 (수치 사전 주장 금지, 측정만)
touches:
  - eval/dataset.jsonl                          # Codex 작성, Claude 리뷰
  - eval/run.py                                 # Codex 구현
  - tests/eval/**                               # Codex 구현 검증
  - eval/runs/**                                # Codex 실행 산출
  - docs/evaluation/mvp_baseline_<date>.md      # Codex 기록
learning_notes:
  - docs/learning/rag_evaluation.md
---

# Phase 6 — 평가

## 목적
MVP 품질을 **재현 가능하게 측정**한다. 수치는 측정값으로만 존재, 목표 수치 사전 주장 금지 (CLAUDE.md §3-3).

## 산출물
- `eval/dataset.jsonl` — 30 문항 이상, 각 항목: `{id, q, as_of, gold_citations[[law_name, article_no]], expected_phrases[], must_refuse}`.
- `eval/run.py` — retrieval@k, citation_precision/recall, expected_phrase_hit, refusal_accuracy. numpy + regex 만 사용.
- `eval/runs/<ts>.json` — 측정 결과.
- `docs/evaluation/mvp_baseline_<date>.md` — 측정 환경·수치 스냅샷 + SIMILARITY_THRESHOLD 후보 분석. 베이스라인(`docs/evaluation/env_baseline_2026-12-12.md`)과 포맷 정렬.

## 관련 요구사항
FR-EVAL-01/02, FR-SRC-04 (threshold 측정 기반 확정).

## 비주장
- MVP Done 정의는 "재현 가능한 측정" 이지 "특정 수치 달성" 이 아님 (REQUIREMENTS.md §6).

## Phase 5 이월 항목 (Phase 6 착수 첫 작업, Must)
출처: `docs/review/2026-12-12_phase5_review.md` §5.
- T5-1 회귀 테스트: (a) `/query` 응답 계약 키·citation 필드 (b) 모델 불일치 503 `index_model_mismatch` (c) `text_matches=None` 과 grounding_ok 계산 (d) integration 마커 — 서버 계산 prompt 토큰 == Ollama `prompt_eval_count`.
- S1 "근거 없음" 답변이 `state=ok` + 무관 인용으로 나가는 문제: 시스템 프롬프트에 고정 거절 문구 지정, 서버가 감지해 `no_match` (citations 비움). 골든셋의 답할 수 없는 질문 평가 전 필수.
- Nit: Prompter 최종 토큰 검사에 `llm_max_output_tokens` 차감.
- Should: Qwen tokenizer 캐시, 재생성 시 직전 답변 포함, 인젝션 integration 테스트.

## Phase 5 문서·계약 정합성 반영

- `POST /query`의 `provider` 생략 시 `LLM_PROVIDER` 설정을 기본값으로 사용한다. 요청에 provider가 있으면 허용된 provider인지 검증하고, 외부 provider가 비허용이면 `provider_not_allowed`로 거절한다.
- Phase 5 정본 구현 기록은 `docs/05_implementation/05_phase5.md`에 완료 상태와 최종 검증 수치를 유지하고, 역할 교대 후 보강 내용은 `docs/05_implementation/06_phase6_carryover.md`에 연결한다. 평가 실행 전 두 문서의 테스트 수치와 실제 `make check` 결과가 일치하는지 확인한다.
- Codex가 작성한 평가 질문셋은 [`eval/dataset.jsonl`](../../eval/dataset.jsonl)이며, 답변 가능·기준일 범위 밖·미수집 법령·존재하지 않는 조문을 분리한다.
- q030은 API 입력 제한을 시험하지 않는다. 색인 최초 시행일(2026-12-10) 하루 전인 2026-12-09를 사용해, 유효한 요청이 `out_of_coverage`로 분류되는지 측정한다.
