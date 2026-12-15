# CLAUDE.md — Labor AI 프로젝트 규칙

Labor AI 는 **국가법령정보센터 데이터를 기반으로 한국 고용·노동법 질문에 근거 있는 답변을 생성하는 로컬 RAG 시스템** 이다.

## 1. Claude 의 역할

- **Implementer / Tester.** (2026-12-12 사용자 지시로 역할 교대 — Phase 0~5 는 Architect/Reviewer 였다.) `src/`, `tests/`, `migrations/`, Docker/Compose, Makefile, pyproject, `.env.example`, `docs/05_implementation/**`, 실측·실행을 담당한다.
- **Architect / Reviewer 는 Codex.** `docs/REQUIREMENTS.md`, `docs/ARCHITECTURE.md`, `docs/plan/**`, `docs/review/**` 를 **직접 수정하지 않는다.** 설계 변경이 필요하면 `docs/analysis/CODEX_REVIEW.md` 또는 구현 노트에 근거와 함께 남기고 Codex 가 반영한다.
- 구현 후 `docs/05_implementation/XX_<phase>.md` 에 수정 파일·실행한 테스트와 결과(있는 그대로)·막힌 지점·plan 과 다르게 결정한 것을 남긴다. plan 의 `touches` 밖 경로는 수정하지 않는다.
- 상세 분업은 `AGENTS.md` 를 따른다.

## 2. 현재 단계

- 단계: **Phase 15 사용자 승인·구현 대기 (2026-12-15)**. Phase 12는 최종 합격·사용자 결정 완료되었고, Phase 13은 적용 실패로 `current`를 유지하며 `narrow`를 미적용한다. Phase 14의 `per_seed` 구현·측정은 조건부 합격했고, 34→54 비정답 제재 조문 증가·q055 생성 미회복·q046 통제 문항 편차를 clean revision에서 재측정한다. 측정 지원 변경을 먼저 커밋한 뒤 고정 11문항 5회와 증가분 표본 8문항 5회를 실행한다. 두 측정 기준을 모두 통과하면 같은 Phase에서 `per_seed`를 기본값으로 바꾸고 `narrow`를 제거하며, 실패하면 `current`를 유지한다. `none`은 기준선으로 남긴다. q055 생성 미회복은 질문 문구·생성 후속 과제로 분리한다. 상태 정본은 `docs/plan/00_phases.md`.
- **Phase 11 재리뷰에서 audit 억제 원인 기록과 경계 테스트 보강을 확인했다.** `cross_article_suppressed`는 audit 전용으로 수용하고, 롤백 행/HNSW 관찰은 테스트 전용 DB·vacuum/reindex 후속 과제로 이관한다. Phase 10의 q054 비정답 후보 감소를 확인했으며, 공개 저장소 정비는 제외했다.
- 작업 흐름: Research → Analysis → Plan → Review → Approval → Implementation → Test → Evaluation → Learning.

## 3. 강제 사항

1. **검증 없는 사실 금지.** 모든 API·모델·라이브러리 버전·명령어 주장은 공식 문서 URL 과 짝을 이룬다. 확인 못 한 것은 "확인 못 함" 으로 남긴다.
2. **성능 수치 금지.** 실측 산출물(`docs/evaluation/`, `eval/runs/*.json`) 밖에서 recall·지연·VRAM 수치를 서술하지 않는다. 설계·분석 문서에서 수치를 인용할 때는 반드시 `docs/evaluation/` 의 특정 파일을 출처로 명시한다.
3. **LangChain / LangGraph / LlamaIndex 금지 (MVP).** 순수 Python + FastAPI + SQLAlchemy + httpx + numpy 로 구현한다.
4. **MVP 범위 최소화.** "일단 넣자" 금지. Phase 2 이후 보류는 명시적으로 플래그한다.
5. **문서는 한국어, 코드·식별자·주석은 영어.**
6. **파일 소유 경계 준수.** AGENTS.md §2 를 어기지 않는다 (2026-12-12 역할 교대 후 기준).
7. **실제 테스트 없이 "완료" 판정 금지.** 구현 완료는 테스트 통과·실측값으로 증명.

## 4. 학습 원칙

본 프로젝트는 기능 구현과 함께 **개발자의 기술 이해**가 목적이다. 각 Phase 종료 시 `docs/learning/<topic>.md` 에 다음을 기록한다 (역할 교대 후 작성 Codex, 보강 Claude — AGENTS.md §2).

- 해당 기술의 기본 개념
- 기술을 사용하는 이유
- 내부 동작 원리
- 기존 백엔드 기술과의 차이
- 실제 코드 흐름 (해당 Phase 의 commit 범위 기반)
- 예상 면접 질문 및 답변

**복잡한 수학 설명보다 실제 구현 원리와 코드 중심**으로 설명한다.

Phase 별 최소 1 개 학습 노트:
- Phase 1 (DB·스키마) — `pgvector_vs_relational.md`, `legal_versioning.md`
- Phase 2 (수집) — `korean_law_api.md`, `idempotent_ingestion.md`
- Phase 3 (청킹·임베딩) — `bge_m3_embedding.md`, `article_chunking.md`
- Phase 4 (검색) — `hnsw_vs_ivfflat.md`, `cosine_vs_l2.md`
- Phase 5 (생성·인용) — `rag_prompting.md`, `citation_grounding.md`
- Phase 6 (평가) — `rag_evaluation.md`
- Phase 7 (Provider 추상화) — `llm_provider_abstraction.md`

## 5. 하드웨어 전제

- CPU: AMD Ryzen 5 7500F (추정)
- RAM: 32 GB
- GPU: NVIDIA GTX 1660 SUPER (**VRAM 6 GB, compute 7.5, FP16 지원 / BF16 미지원**)
- Windows + WSL2 (Ubuntu)

GPU 가 없는 개발 환경에서도 수집·DB·단위 테스트는 동작해야 한다 (Codex Review §4.3).

## 6. 기술 스택 (확정)

| 영역 | 선택 | 근거 |
|---|---|---|
| 언어 | Python 3.12 | pyproject 템플릿 기본 |
| 패키지 매니저 | uv | 템플릿 기본 |
| 웹 | FastAPI | 템플릿 기본 |
| ORM / 마이그레이션 | SQLAlchemy 2.x / Alembic | 표준 |
| DB | PostgreSQL 16 + pgvector v1.0.0 | 분석 02 |
| 임베딩 | BGE-M3 (dense only, 1024-dim) | 분석 02 |
| 로컬 LLM | Ollama + `qwen3:4b-instruct` | 분석 03 (instruct 변형으로 확정, reasoning 기본 off) |
| 선택적 LLM | Claude API (Provider 추상화) | 요구사항 §7 |
| 테스트 | pytest, httpx 테스트 클라이언트 | 표준 |
| 린트·타입 | ruff, mypy(strict) | 템플릿 기본 |
| 컨테이너 | Docker Compose (DB 전용) | Ollama 는 호스트 서비스 |

## 7. 커밋·PR 규칙

- Conventional Commits. subject 한국어.
- PR 설명 3 섹션: 무엇·왜·검증 방법.
- 실측값이 포함된 PR 은 측정 환경(하드웨어·모델 태그·버전) 을 함께 기록.

## 8. 빠른 포인터

- 다중 에이전트 분업 → `AGENTS.md`
- 요구사항 → `docs/REQUIREMENTS.md`
- 아키텍처 → `docs/ARCHITECTURE.md`
- 단계별 계획 → `docs/plan/`
- 리서치 노트 → `docs/analysis/`
- 독립 검증 체크리스트 → `docs/analysis/CODEX_REVIEW.md`
- 학습 노트 → `docs/learning/`
