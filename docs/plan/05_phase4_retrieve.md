---
phase: 4
owner: codex
status: ready_for_implementation        # 2026-12-12 사용자 승인 (Phase 3 리뷰 통과)
estimated: 0.5~1d
entry_criteria:
  - Phase 3 exit_criteria 전부 충족
  - 최소 1 개 법령의 version 이 `index_state='ready'`
exit_criteria:
  - `Retriever.search(vec, as_of, k)` SQL (ARCHITECTURE §3) 통과
  - `as_of` 를 바꾸면 결과 집합이 바뀌는 통합 테스트
  - 응답 `similarity` = `1 - distance` 로 통일되고, 내부 audit 는 distance 보존
  - `SIMILARITY_THRESHOLD` 미설정 시 거절 없음, 설정 시 임계치 아래 결과 제외
  - top-k context packing 이 토큰 예산을 넘지 않음 (`k * CHUNK_INPUT_MAX_TOKENS ≤ LLM_NUM_CTX - reserve - output_max`)
touches:
  - src/labor_ai/retrieve/**
  - tests/retrieve/**
learning_notes:
  - docs/learning/hnsw_vs_ivfflat.md
  - docs/learning/cosine_vs_l2.md
  - docs/learning/distance_vs_similarity.md
---

# Phase 4 — 검색

## 목적
질의 임베딩 → 기준일·활성 모델 필터 → top-k 검색을 수행하고, 외부 score 계약을 similarity 로 일관화한다 (MF-07).

## 산출물
- `Retriever.search(vec, as_of, k)` — ARCHITECTURE §3 SQL.
- Context packing (`top-k=10` 을 그대로 쓰지 않고, 토큰 예산 + 중복 chunk 기준으로 선별, Codex §3.6).
- 응답 직렬화 포맷 (chunk_id, version_id, law_name, article_no, 시행일, similarity, source_url).

## 관련 요구사항
FR-SRC-01 ~ FR-SRC-05, FR-STATE-01.

## Phase 3 이월 항목 (같은 PR 에 포함)
출처: `docs/review/2026-12-12_phase3_review.md` §7.
- T1. 재청킹 재빌드 회귀 테스트 (활성 chunk 수 = 이번 결과, 활성 model_version 1종).
- T2. Ollama digest 변경 시 `/health` `model_version_match=false` 테스트.
- R7b. CI `services.postgres.image` 를 compose 와 같은 digest 로 고정.
- 참고: 검색 대상 데이터는 현재 근로기준법 2개 버전 (v140 `[2026-12-10, 2027-06-10)`, v141 `[2027-06-10, ∞)`) 만 `ready`. 나머지 3개 MVP 법령은 아직 미수집.
