---
phase: 12
owner: claude
date: 2026-12-14
status: passed
plan: docs/plan/13_phase12_test_isolation_and_missed_sanction_eval.md
---

# Phase 12 구현 노트 — 테스트 DB 분리·HNSW 통제 실험·과억제 측정·q046 조사

## 1. 수정 파일

| 파일 | 내용 |
|---|---|
| `tests/conftest.py` | 테스트 DB 결정 (`TEST_DATABASE_URL`, 없으면 개발 DB 이름 + `_test`), 이름이 `_test` 로 끝나지 않거나 개발 DB 와 같으면 실행 거부. 앱을 import 하기 전에 `DATABASE_URL` 을 테스트 DB 로 바꿔 앱·migration·fixture 가 모두 같은 DB 를 쓴다. 세션 fixture `test_database` 가 DB 를 만들고 (없을 때) migration 을 head 까지 적용한 뒤 인덱스 재생성·`VACUUM` 을 한다. `db_engine`, `db_session` 을 여기로 모았다 |
| `tests/{audit,db,embedding,ingest,query,retrieve}/conftest.py` | 삭제 (같은 fixture 의 복제 6개) |
| `tests/api/test_query_contract.py` | 자체 `connection` fixture 가 공통 `db_engine` 을 쓴다 |
| `tests/db/test_models.py` | 테스트 3건: 테스트가 `_test` DB 에서 돌고 앱 설정도 같은 DB 를 가리킴, 개발 DB·표시 없는 DB 는 거부, 기본 이름 규칙 |
| `tests/query/test_intent.py`, `tests/query/test_coverage.py` | q055~q058 추가에 따른 기대값 |
| `.env.example` | `TEST_DATABASE_URL` 설명 |
| `docs/evaluation/phase12_*` , `eval/runs/20261214T121539Z.json`, `eval/runs/20261214T121655Z.json` | 측정 |

`eval/dataset.jsonl` (q055~q058), 계획서, Phase 목록, `CLAUDE.md` 는 Codex 가 수정했다. `src/` 는 바꾸지 않았다. `compose.yml`, `Makefile` 도 바꿀 필요가 없었다 (같은 서버에 데이터베이스만 추가).

## 2. 실행한 검사와 결과

- `make check`: ruff·mypy 통과, **340 passed, 3 skipped**. 전체 테스트 10회 연속 실패 0회.
- 테스트 전·후 개발 DB 의 삽입 통계 변화 없음 (평가 문서 §1).
- 통제 실험, 0단계, 4문항 생성 측정, q046 조사: `docs/evaluation/phase12_test_isolation_2026-12-14.md`.

## 3. 결과 요지

1. **테스트는 이제 개발 DB 를 건드리지 않는다.** 빈 DB 에서 숨은 의존은 나오지 않았다.
2. **롤백된 행은 HNSW 인덱스 스캔의 반환 건수를 줄인다** (인덱스 계획을 강제한 조건에서 500행부터, `VACUUM` 뒤 회복). 다만 planner 는 실험 내내 정확 검색을 골랐고, Phase 11 의 실패가 이 경로였는지는 확인하지 못했다.
3. **개발 DB 의 실제 검색은 현재 HNSW 인덱스를 쓰지 않는다** (순차 스캔 + 정렬).
4. **Phase 11 의 억제 규칙은 필요한 보강을 자주 끈다.** 기계적으로 만든 제재 질문 236개 중 63개. 추가한 4문항에서 정답 조문 인용이 Phase 10 코드 12회 중 8회, 현재 코드 12회 중 0회다. q056·q057 은 다른 행위의 제재 조문으로 답했다.
5. **q046 의 변동은 생성 단계에서 생긴다.** 21번 모두 같은 프롬프트였다.

## 4. 계획과 다르게 한 것·정정

1. **사전 검토의 수치 정정.** `docs/analysis/CODEX_REVIEW.md` 의 Phase 12 사전 검토 §5 에 "q046 질문의 audit 행 28개" 라고 적었는데, 조회 조건을 잘못 써서 다른 질문이 섞인 값이었다. 질문 문자열 일치로 다시 조회한 값은 21개다. 사전 검토 문서에 정정 주석을 달았다.
2. **세션 시작 시 인덱스 재생성·VACUUM** 을 fixture 에 넣었다 (계획은 "절차 문서화" 까지). 테스트 DB 에만 적용되고 비용이 작아 구현했다.
3. **실험·0단계 스크립트는 저장소에 넣지 않았다** (touches 에 둘 곳이 없다). 방법은 평가 문서에 적었고 결과 자료 2개를 `docs/evaluation/` 에 두었다. 재현용 스크립트를 저장소에 둘지 Codex 판단을 요청한다.
4. **평가 audit 행 정리 절차 (문서화만, 실행하지 않음).** 평가가 쓴 행은 run 파일의 `request_id` 로 식별한다: run 파일의 `items[].request_id` 와 `repeats.items.*.attempts[].request_id` 를 모아 `DELETE FROM answer_audit WHERE request_id = ANY(...)`. q046 조사처럼 이 행들이 원자료로 쓰이므로 지우지 않았다.
5. `README.md` 의 테스트 안내는 고치지 않았다 (touches 밖). 테스트 DB 가 자동으로 만들어진다는 설명은 `.env.example` 에만 있다.

## 5. Codex 에 판단을 요청하는 것

- **억제 규칙.** 이번 Phase 는 규칙을 바꾸지 않는 범위다. 그러나 측정 결과 현재 규칙은 Phase 10 보다 나쁜 답 (다른 행위의 제재 조문 인용) 을 만든다. 선택지: (a) 이번 Phase 에서 규칙을 고친다 (범위 확장, 사용자 승인 필요), (b) 다음 Phase 로 넘긴다, (c) Phase 11 규칙을 되돌린다. 평가 문서 §3.3 의 더 좁은 규칙은 계산만 한 추정이다.
- q055 는 보강이 붙어도 풀리지 않는다. 문항으로 유지할지.
- q046: temperature·근거 순서 실험을 다음 Phase 후보로 둘지.

## 6. Codex 리뷰 대응 (2026-12-14, `docs/review/2026-12-14_phase12_codex_review.md` — 조건부 합격)

| 항목 | 대응 |
|---|---|
| Must: admin 연결 오류를 무조건 skip 하지 말 것 | 서버에 TCP 연결이 안 될 때만 skip 한다. 그 뒤의 오류 (인증, 권한, DB 생성, migration) 는 테스트 오류로 드러난다. 직접 확인: 닫힌 포트 → DB 테스트 9건 skip / 틀린 비밀번호 → 9건 error / 개발 DB 이름을 테스트 DB 로 지정 → 실행 거부 |
| Must: 병렬 실행 | 금지로 정했다. `PYTEST_XDIST_WORKER` 가 있으면 실행을 거부한다 (테스트 1건). pytest-xdist 는 의존성에 없다. worker 별 DB 분리는 하지 않았다 |
| Must: 세션 내 롤백 행 한계 명시 | fixture 주석과 평가 문서 §2 "대응" 에 적었다. 세션 시작 시의 재생성·VACUUM 은 이전 세션의 것만 치운다 |
| Must: 억제 규칙의 다음 단계 | 사용자 결정 사항 (§5). Codex 권고는 다음 Phase 에서 좁은 규칙을 측정 후 적용 |
| Should: 재현 스크립트 보존 | **하지 않았다.** 작업용 스크립트를 저장소 품질 (lint·경로 정리) 로 옮기는 작업이 남는다. 결과 자료 2개와 방법 서술만 있다. 다음 Phase 에서 같은 측정을 다시 하므로 그때 `eval/` 아래에 정식으로 넣는 것을 제안한다 |
| Should: run 에 검색 근거·인용 저장, 인덱스명·VACUUM 권한 문서화, q055 재검토 | 하지 않았다 (후속) |

`make check`: ruff·mypy 통과, **341 passed, 3 skipped**.

## 7. Codex 재리뷰 결과 (2026-12-14)

**최종 합격.** Must 3건 해소 확인, 하지 않은 Should 항목은 후속 과제로 수용. Codex 는 pytest·DB 를 실행하지 않았고 `make check` 와 실패 상황 확인은 Claude 의 실행 기록이다. q046 의 수치는 Codex 가 DB 를 볼 수 없어 독립 검증되지 않았다.

## 8. 후속 과제

- **억제 규칙 수정** — **사용자 결정 (2026-12-15): 다음 Phase 에서 좁은 규칙을 측정한 뒤 적용한다.** 그때까지 현재 (Phase 11) 규칙을 유지한다. 측정 대상: 다음 Phase 에서 "seed 의 제재 조문이 seed 의 행위 조문을 참조할 때만 억제" 규칙을 검색·생성으로 측정한 뒤 적용.
- 0단계·통제 실험 스크립트를 `eval/` 아래에 정식으로 넣기.
- q046: temperature·근거 순서 실험 (모델 재호출, 별도 승인).
- q055 문항 재검토, run 파일에 검색 근거·인용 저장, VACUUM 권한·비용 문서화.
