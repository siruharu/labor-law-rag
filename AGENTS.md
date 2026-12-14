# AGENTS.md — Labor AI 멀티 에이전트 작업 규칙

본 저장소는 **Claude Code** 와 **Codex** 두 에이전트가 서로 다른 역할로 협업한다.
동일 파일을 동시에 수정하지 않는다. 역할·경계·핸드오프 절차는 아래 규칙을 따른다.

Codex 리뷰는 2026-12-14부터 Claude가 `codex exec`로 직접 실행한다 (사용자 지시).

## 1. 역할

| 에이전트 | 역할 | 주 책임 |
|---|---|---|
| Codex | **Architect / Reviewer** (2026-12-12 역할 교대 이후) | 요구사항·아키텍처·설계 문서, 코드 리뷰, 평가 설계, 학습 노트, 리팩터링 제안 |
| Claude Code | **Implementer / Tester** (2026-12-12 역할 교대 이후) | Python 소스 코드, 테스트 코드, Alembic 마이그레이션, Docker/Compose 작성, 실측·실행 |

> **역할 교대 (2026-12-12, 사용자 지시):** Phase 0~5 는 Claude = Architect/Reviewer, Codex = Implementer 로 진행했다. Phase 5 리뷰 통과 시점부터 두 역할을 맞바꾼다. 아래 표·규칙은 교대 후 기준이다. 그 이전 문서(`docs/review/**`, `docs/plan/**`, `docs/05_implementation/**`)의 작성자 표기는 당시 역할 그대로 둔다. `docs/analysis/CODEX_REVIEW.md` 는 파일명을 유지하되 이제 Implementer(Claude) 의 사전 검토 문서다.

사용자(Human) 는 **승인자** 다. 각 단계 결과는 사용자 승인 후에만 다음 단계로 간다.

## 2. 파일 소유권 (동시 수정 금지)

| 경로 | 수정 가능 에이전트 | 비고 |
|---|---|---|
| `docs/REQUIREMENTS.md` | Codex | Claude 는 읽기만 |
| `docs/ARCHITECTURE.md` | Codex | 〃 |
| `docs/analysis/**` | Codex (단 `CODEX_REVIEW.md` 는 Claude) | 상호 읽기 |
| `docs/plan/**` | Codex | 〃 |
| `docs/learning/**` | Codex 작성, Claude 보강 | 단, 같은 파일에 **동시 작업 금지** |
| `docs/05_implementation/**` | Claude | 구현 노트 (파일별 정본 1인) |
| `docs/evaluation/**` | Claude (환경 베이스라인·사용자 측정 기록은 Codex 도 작성 가능) | 테스트 결과·측정값 — 하드웨어·모델 태그·버전 포함 |
| `docs/review/**` | Codex | 리뷰 노트 |
| `AGENTS.md`, `CLAUDE.md` | Codex | 전역 규칙 |
| `src/**/*.py` | Claude | Codex 는 리뷰·주석 제안만, 직접 edit 금지 |
| `tests/**/*.py` | Claude | 〃 |
| `migrations/**` (Alembic) | Claude | 〃 |
| `compose.yml`, `Dockerfile`, `Makefile`, `pyproject.toml` | Claude | 〃 |
| `.env.example` | Claude | 시크릿·구성 변수 정의 |
| `eval/**` 데이터셋 | 공동 — 질문 설계 Codex, 실행·측정 Claude | **별도 파일로 분리** (`eval/dataset.jsonl` Codex, `eval/runs/*.json` Claude) |

## 3. 작업 흐름

Research → Analysis → Plan → **Review (Claude 사전 검토)** → **Approval (사용자)** → Implementation → Test → Evaluation → Learning.

```
Codex    Research → Analysis → Plan → (문서 커밋)
          │
          ▼
Claude     Review (docs/analysis/CODEX_REVIEW.md 로 반박·보완 요청)
          │
          ▼
Human     Approval (Plan 승인)
          │
          ▼
Claude     Implementation + Test
          │
          ▼
Codex    Code Review (docs/review/<date>_<topic>.md)
          │
          ▼
Codex    Learning Note (docs/learning/<topic>.md)
```

## 4. 핸드오프 프로토콜

### 4.1 Plan → Implementation (Claude 로 넘기기)
Codex 가 `docs/plan/XX_<phase>.md` 를 완성하면 아래 메타데이터가 반드시 있어야 한다.

```yaml
---
phase: 1
owner: claude
status: ready_for_implementation
entry_criteria:
  - 이전 단계 산출물 체크리스트
exit_criteria:
  - 통과해야 할 테스트 명령
  - 측정해야 할 수치 (수치 주장 금지, 측정만)
touches:
  - src/labor_ai/ingest/
  - migrations/
---
```

`touches` 에 명시되지 않은 경로를 Claude 가 수정하면 Codex 는 리뷰에서 거절한다.

### 4.2 Implementation → Review (Codex 로 넘기기)
Claude 는 `docs/05_implementation/XX_<phase>.md` 에 다음을 남긴다.
- 수정한 파일 목록
- 실행한 테스트 명령과 결과 (있는 그대로, 수치 포함)
- 막혔다 푼 지점
- 임의로 결정한 세부사항 (원래 plan 과 다른 부분)

### 4.3 Review 피드백
Codex 는 `docs/review/<date>_<topic>.md` 에 다음을 기록한다.
- Must-fix (머지 블로커)
- Should-fix (개선 권고)
- Nitpick (취향)
- 질문 (사용자 결정 필요)

Claude 는 Must-fix 만 해결 후 재제출.

## 5. 금지 사항

- **Codex 는 `src/`, `tests/`, `migrations/`, `compose.yml`, `Dockerfile`, `pyproject.toml`, `Makefile` 을 직접 수정하지 않는다.** 리뷰 노트로만 의견을 전달한다.
- **Claude 는 `docs/REQUIREMENTS.md`, `docs/ARCHITECTURE.md`, `docs/plan/**` 을 직접 수정하지 않는다.** 변경이 필요하면 `docs/analysis/CODEX_REVIEW.md` 또는 `docs/review/` 에 반박을 남기고, Codex 가 반영한다.
- **두 에이전트 모두 검증되지 않은 API, 모델명, 버전, 명령어를 임의로 작성하지 않는다.** 공식 문서 인용(URL) 없으면 "확인 못 함" 으로 남긴다.
- **두 에이전트 모두 실제 테스트 없이 성능 수치·정확도·recall 을 주장하지 않는다.** 숫자는 측정 산출물에만 등장한다.
- **LangChain, LangGraph, LlamaIndex 는 MVP 범위에서 사용 금지.** Phase 2 이후 비교 실험을 위해서만 도입 검토.

## 6. 커뮤니케이션 포맷

- 커밋 메시지: Conventional Commits, subject 는 한국어.
    - 예: `docs: 아키텍처 초안 작성`
    - 예: `feat(ingest): 국가법령정보센터 수집 어댑터 구현`
- PR 설명: "무엇·왜·검증 방법" 3 섹션.
- 모든 문서는 한국어. 코드·식별자·주석은 영어 (일반 규칙과 동일).

## 7. 충돌 해결

두 에이전트의 의견이 다를 때:
1. 각자 **근거 문서(공식 URL 또는 실측 결과)** 를 제시.
2. 근거가 있는 쪽을 따른다.
3. 둘 다 근거가 없으면 사용자 결정에 맡긴다.
4. "모범 사례" / "일반적으로" 같은 근거 없는 주장은 기각.
