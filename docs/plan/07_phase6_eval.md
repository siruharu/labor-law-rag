---
phase: 6
owner: codex
status: pending_approval
estimated: 1d
entry_criteria:
  - Phase 5 exit_criteria 전부 충족
  - `eval/dataset.jsonl` 30 문항 이상 (Claude 작성, Codex 리뷰 완료)
exit_criteria:
  - `python eval/run.py --dataset eval/dataset.jsonl` 실행 성공
  - 결과 JSON 이 `eval/runs/<ts>.json` 에 저장
  - 측정값이 `docs/evaluation/mvp_baseline_<date>.md` 에 기록 (하드웨어·Ollama 버전·qwen3:4b-instruct·bge-m3·pgvector 버전·prompt_hash·num_ctx 포함)
  - 평가 스크립트가 빈 데이터·누락 필드·잘못된 gold citation 을 **명확히 실패**시킴 (Codex §3.9)
  - `SIMILARITY_THRESHOLD` 후보값을 골든셋 ROC 로 기록 (수치 사전 주장 금지, 측정만)
touches:
  - eval/dataset.jsonl                          # Claude 가 사전 작성
  - eval/run.py                                 # Codex 구현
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
