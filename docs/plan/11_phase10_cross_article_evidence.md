---
phase: 10
owner: claude
status: draft_pending_user_approval
estimated: 1~2d
entry_criteria:
  - Phase 9 종료 판정과 이 계획을 사용자가 승인한다.
  - q041의 세 기준선 run과 `docs/review/2026-12-14_phase9_codex_review.md`가 보존돼 있다.
  - 기존 Retriever의 검색·citation·context packing 테스트가 기준선으로 통과한 상태를 Claude가 확인한다.
  - 조문 번호 참조 문법과 벌칙 조문 판별 규칙을 구현 전에 fixture로 명시한다. 확인하지 못한 규칙은 "확인 못 함"으로 남긴다.
exit_criteria:
  - 법령명이 없는 질의에서 dense 검색 결과에 포함된 조문 번호를 본문에서 참조하는 동일 법령의 후보를 제한적으로 찾는다. 대상은 우선 q041의 근로기준법 제64조→제110조 유형으로 고정하고, 일반 법령 관계 분류기로 확대하지 않는다.
  - 보강 후보는 기존 top-k 결과와 구분되며, 원래 dense 순위의 결과를 무조건 제거하지 않는다. 명시 법령 scope 검색에는 새 보강 규칙을 적용하지 않는다.
  - 보강 후보의 검색·context·citation·audit 노출 계약과 중복 제거·정렬·상한·본문 참조 실패 시 기존 동작으로 돌아가는 규칙을 테스트로 고정한다.
  - q041 fixture에서 제110조가 context seed 또는 명시된 보강 context에 들어오는지 검증한다. gold citation이 없는 문항과 복수 gold 조문 문항의 기존 보호도 검증한다.
  - 기준선과 같은 입력·DB 상태에서 보강 비활성화/활성화 Retriever 테스트를 실행하고, 기존 명시 법령 검색·citation 검증·context packing 테스트가 회귀하지 않는다.
  - `make check`가 통과한다. 실제 Ollama 측정은 사용자 승인 후에만 실행하며, 실행하면 기존 run을 덮어쓰지 않고 별도 `eval/runs/*.json`과 `docs/evaluation/` 기록을 남긴다.
  - 구현 파일·테스트 명령·결과·기준선과 다른 결정은 `docs/05_implementation/11_phase10.md`에 기록한다.
touches:
  - src/labor_ai/retrieve/pgvector.py
  - src/labor_ai/query/service.py
  - src/labor_ai/core/config.py
  - .env.example
  - tests/retrieve/test_pgvector.py
  - tests/query/**
  - eval/runs/**
  - docs/05_implementation/11_phase10.md
  - docs/evaluation/**
  - docs/learning/**
---

# Phase 10 — 조문 간 참조를 이용한 벌칙 근거 확장

## 1. 목표와 범위

Phase 9 q041에서 관찰된 실패는 법령 단위 다양성 부족이 아니라, 질문의 의미 조문(근로기준법 제64조)과 벌칙 조문(제110조)이 별도 Provision이고, 기준선 문서가 추정한 것처럼 벌칙 조문 본문이 참조 조문 번호 중심으로 작성된 경우 dense 유사도가 낮아지는 문제다. 이 본문 형태 자체는 이번 run JSON만으로는 확인 못 함이다. Phase 10은 이 좁은 실패 형태를 검증한다.

후보 방식은 검색된 Provision의 조문 번호를 추출한 뒤, 같은 DocumentVersion의 다른 Provision 중 그 조문 번호를 본문에서 참조하는 후보를 찾고, 벌칙 조문 후보만 제한적으로 보강하는 것이다. 실제 데이터의 참조 문법·제목·벌칙 조문 판별은 fixture와 저장된 원문을 확인한 뒤 정한다. 확인 전에는 함수명·정규식·성능 수치를 확정하지 않는다.

## 2. 최소 변경 원칙

- 새 임베딩 모델, BM25/full-text search, 법령 분류기, 본법·시행령 가족 병합은 도입하지 않는다.
- 기존 `_nearest()`의 dense 검색과 명시 법령 scope 계약은 유지한다.
- 보강은 법령명이 없는 질의 경로에만 적용한다. 명시 법령 검색은 Phase 8 계약을 유지한다.
- 보강 결과는 별도 후보로 표시하고, 원래 top-k 결과를 무조건 대체하지 않는다. context budget과 기존 sibling 규칙을 넘겨 무제한으로 추가하지 않는다.
- 참조를 해석하지 못하거나 후보가 없으면 기존 검색 결과를 그대로 사용한다.

## 3. 구현 전에 확정할 계약

1. `Provision.article_no`, `Provision.title`, `Provision.text`, `Chunk.text` 중 어느 값을 참조 탐색과 citation 표시에 사용할지 코드·fixture로 확인한다.
2. `제64조`, `제64조제1항`, 복수 조문 나열 등 저장 원문에서 확인되는 표기만 지원한다. 지원하지 않는 표기는 추측하지 않고 fixture 밖으로 확장하지 않는다.
3. 같은 DocumentVersion만 후보 범위로 삼을지, 법령 family를 묶을지는 별도 근거가 없으므로 같은 DocumentVersion으로 시작한다.
4. 후보 수·context seed 편입·citation verifier 입력·audit `retrieved_refs`의 표현을 정하고 테스트로 고정한다. 설정을 추가할 경우 기본값은 비활성화로 두고 `.env.example`에 기록한다.

## 4. 평가

검색만으로 q041의 원래 gold rank가 바뀌었다고 주장하지 않는다. 비교할 것은 기준선의 dense 결과와 보강 후 context/citation 결과다. q041에서 제110조가 보강 context에 들어오고 답변이 제110조를 인용하는지 확인한다. 보강으로 기존 q008·q023 또는 복수 gold 조문 문항의 context/citation이 악화되면 기본 활성화하지 않고 사용자 결정으로 돌린다.

실제 Ollama run은 코드·테스트 검증 뒤 별도 사용자 승인을 받아 실행한다. 수치 주장은 생성된 run과 evaluation 문서에만 기록한다.
