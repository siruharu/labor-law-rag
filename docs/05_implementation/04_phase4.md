---
phase: 4
status: completed
---

# Phase 4 구현 기록

## 수정 파일

- `.github/workflows/ci.yml`
- `.env.example`
- `src/labor_ai/core/config.py`
- `src/labor_ai/retrieve/**`
- `tests/retrieve/**`

## 구현 내용

- pgvector cosine distance 기반 `Retriever.search()`를 추가했다.
- 기준일의 시행 구간과 `ready` 버전만 검색하고, 결과 외부 점수는 `similarity = 1 - distance`로 반환한다.
- `SIMILARITY_THRESHOLD` 설정 시 결과를 필터링하고, 적격 버전 부재와 threshold 미달을 서로 다른 상태로 반환한다.
- 활성 색인 model version과 질의 model version이 다르면 검색을 중단한다.
- `enable_seqscan=off`를 사용해 HNSW 강제 조건을 통합 테스트에 적용했다.
- context packing에서 중복 조문을 제거하고 LLM context·reserve·출력 토큰 예산을 넘지 않도록 제한한다.
- 운영 검색에서는 planner 설정을 변경하지 않고, HNSW 강제는 통합 테스트 트랜잭션에서만 수행한다.
- packing은 주입된 LLM tokenizer로 질문·시스템·출력 토큰을 제외한 예산을 계산하며, 중복 기준은 `chunk_id`다.
- Phase 3 이월 R7b로 CI PostgreSQL 이미지도 compose와 동일한 digest로 고정했다.
- `llm_num_ctx=4096`, `context_max_chunks=5`로 Phase 4 계획·아키텍처 예산과 정렬했다.
- retrieve 통합 테스트는 개발 DB의 법령·version ID를 참조하지 않고, 각 테스트 트랜잭션 안에서 연속 버전과 임베딩 데이터를 생성한다.

## 검증 결과

- `ruff check .`: 통과
- `mypy src`: 통과 — 20 source files
- `pytest -q`: 37 passed, warning 1건
- 실제 PostgreSQL HNSW 강제 검색 테스트: 기준일별 version 140/141 분리 및 `k=10` 정확히 반환
