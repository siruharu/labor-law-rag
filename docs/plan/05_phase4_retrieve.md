---
phase: 4
owner: codex
status: completed        # 2026-12-12 리뷰 통과 (docs/review/2026-12-12_phase4_review.md §6). 이월 N1·N2 → Phase 5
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
  - **HNSW 강제(`SET enable_seqscan=off`) 상태에서** 적격 청크 ≥ k 이면 정확히 k 건 반환하는 통합 테스트 (필터 후 결과 부족 방지, ARCHITECTURE §3.1 실측 노트)
  - 검색 SQL 은 실제 컬럼명(`effective_date`/`end_date`) 사용 — ARCHITECTURE 검색 SQL 정정됨
  - as_of 에 해당하는 `ready` 버전이 하나도 없을 때(예: 현재 DB 에서 as_of=2020-01-01 → 0건) 와 버전은 있으나 임계치 미달을 **구분 가능한 결과**로 반환 (`eligible_versions=0` vs `below_threshold`). Phase 5 가 각각 다른 안내로 매핑
  - 질의 임베더 model_version ≠ 활성 색인 model_version 이면 검색하지 않고 명시 오류 (FR-EMB-05, Phase 3 `/health` 와 같은 계산 함수 재사용)
  - `config.py` 의 `llm_num_ctx`(현재 8192)·`context_max_chunks`(현재 3) 를 ARCHITECTURE §11 (4096 / `DEFAULT_TOP_K`=5) 과 일치시키거나, 다르게 할 근거를 `docs/evaluation/` 에 측정으로 남김. 현재 8192 를 뒷받침하는 측정 없음
touches:
  - src/labor_ai/retrieve/**
  - tests/retrieve/**
learning_notes:
  - docs/learning/hnsw_vs_ivfflat.md
  - docs/learning/cosine_vs_l2.md
  - docs/learning/distance_vs_similarity.md   # cosine_vs_l2.md §4 로 통합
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
