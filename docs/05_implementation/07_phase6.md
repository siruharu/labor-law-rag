---
phase: 6
status: accepted_with_conditions        # Codex 종료 판정 = Phase 6 조건부 합격 (2026-12-13). 법령명 대조 완료. 커밋 1d58468 이후 변경은 미커밋
---

# Phase 6 구현 기록 — 평가

- 작성: Claude (Implementer), 2026-12-12
- 계획: `docs/plan/07_phase6_eval.md`

## 수정 파일

- `eval/run.py` (신규)
- `eval/runs/20261212T151514Z.json`, `eval/runs/20261212T151758Z.json` (수정된 질문셋 기준 실행 산출)
- `eval/runs/20261212T135508Z.json`, `eval/runs/20261212T140047Z.json` (수정 전 질문셋 — 비교용 보존)
- `tests/eval/__init__.py`, `tests/eval/test_run.py` (신규)
- `docs/evaluation/mvp_baseline_2026-12-12.md` (신규)

`eval/dataset.jsonl` 은 Codex 작성이고 수정하지 않았다.

## 구현 내용

- `python eval/run.py --dataset eval/dataset.jsonl [--k 10] [--out-dir eval/runs]`
- 질문마다 실제 앱의 `POST /query` 를 프로세스 안에서 호출 (FastAPI TestClient). 서버를 따로 띄울 필요가 없다. 실제 DB·Ollama 를 쓴다.
- 지표 (numpy + 정규식만 사용): retrieval hit@1/3/5/10·gold_recall@k·MRR, citation precision/recall, expected_phrase (문항·문구 단위), refusal_accuracy, 지연.
- 결과 분류: `answered`(200 ok) / `refused`(200 `no_match`·`out_of_coverage`·`grounding_failed`) / `rejected`(4xx) / `error`(5xx·모르는 state). 거절형 문항은 `refused` 또는 `rejected` 면 정답, `error` 는 항상 오답.
- 임계치 후보 표: 측정된 similarity 로 0.30~0.80 (0.05 간격) 각각이 답변형·거절형을 얼마나 남기고 막는지 계산. 임계치를 실제로 적용하지는 않는다.
- run JSON 에 환경 기록: git commit·dirty, GPU, Ollama 버전·모델 digest, PostgreSQL·pgvector 버전, 설정(num_ctx 등), 시스템 프롬프트 해시, 질문셋 sha256, 색인된 버전 목록, 문항별 응답·request_id.
- **실행 전 검증 — 실패 시 질문을 보내지 않고 종료 코드 2**: 파일 없음, 빈 파일, JSON 오류, 필드 누락, 타입 오류, 중복 id, gold citation 형식 오류, `must_refuse` 와 gold 의 모순, **gold 조문이 해당 as_of 의 색인에 없음** (DB 조회).
- 서버 오류가 하나라도 있으면 결과는 저장하되 종료 코드 1.

## 실행한 검증 (있는 그대로)

- `tests/eval/test_run.py` 24개: 검증 실패 경로 14종, 채점, 집계, 임계치 표, 잘못된 질문셋에서 `main()` 이 2 를 반환하고 출력 디렉터리를 만들지 않음.
- `make check`: ruff·mypy(27 files) 통과, **pytest 95 passed**. 이 실행은 243.55 s 걸렸다 (실제 Ollama integration 테스트 2개 포함, 평가 2회 직후). 같은 테스트가 빈 DB 에서는 7.43 s 였다 — 차이의 원인은 확인 못 함 (모델 재적재로 추정).
- 빈 DB (새 DB + `alembic upgrade head`): 95 passed, skip 0.
- 빈 DB 에서 `eval/run.py` 실행: "invalid gold citations: q001: no searchable law version at as_of 2026-12-12 …" 를 출력하고 종료 코드 2, 질문을 보내지 않음.
- 실제 평가 2회 실행 성공 (각 32문항, error 0). 수치는 `docs/evaluation/mvp_baseline_2026-12-12.md`.

## 질문셋 리뷰 (착수 조건 — Codex 확인 요청)

실제 DB 의 조문과 대조했다. 형식·중복·gold 조문 존재는 모두 통과. 내용상 2건:

1. **q016** 기대 문구 `근로자집단` 이 제94조 원문에 없다. 원문은 "근로자의 과반수 … 그 동의를 받아야 한다". 시스템이 맞게 답해도 항상 실패로 집계된다 → `과반수`, `동의` 등으로 교체 필요.
2. **q030** (as_of 2030-01-01) 은 `/query` 입력 제한(오늘+1년)에 걸려 **HTTP 422** 다. 거절 상태가 아니다. 스크립트는 이를 `rejected` 로 따로 세고 "답하지 않음" 으로 정답 처리했다. 의도가 "범위 밖 기준일 안내" 라면 as_of 를 1년 이내로, 의도가 "입력 검증" 이면 지금대로 두되 문서화 필요. 참고: v141 은 종료일이 없어서 1년 이내 미래 기준일은 정상 답변이 나온다.
3. 참고: gold 가 조문 단위(`article_no`)라 항 단위 정확도는 재지 못한다. 문항당 gold 1개.

## 평가로 발견한 시스템 문제 (수정하지 않음 — 결정 요청)

1. **내용 없는 답변이 `state=ok`** — q005·q011 에서 답변 전체가 `[[1]]` 이다. 인용 검증은 라벨만 보므로 통과한다. 수정안: 라벨을 뺀 본문이 비어 있으면 grounding 실패로 보고 재생성. `src/labor_ai/generate/citation.py` 수정이 필요하고 Phase 6 `touches` 밖이다.
2. **q022 벌칙 조문 검색 실패** — "임금을 지급하지 않으면 어떤 처벌" 에 제109조가 top-10 에 없다. 벌칙 조문은 "제36조, 제43조 … 를 위반한 자는" 처럼 조문 번호만 나열해 질문과 의미가 멀다. 하이브리드 검색(FR-SRC-06, 현재 W)의 측정 근거가 될 수 있다.
3. 과다 인용 (q017 precision 0.25).

## plan 과 다르게 결정한 것

- `tests/eval/**` 는 `touches` 에 없다. 검증 실패 경로를 테스트로 고정하려고 추가했다.
- gold citation 은 질문셋이 쓰는 객체 형식 `{law_name, article_no}` 와 계획서의 배열 형식 `[law_name, article_no]` 를 둘 다 받는다.
- 계획의 "ROC" 는 임계치별 유지·차단 비율 표로 구현했다 (곡선 그림 없음).
- 평가를 돌리면 개발 DB `answer_audit` 에 문항당 1행이 쌓인다 (실제 요청이므로 의도된 동작).

## 알려진 한계

- 지연이 두 run 사이에 크게 달랐고 원인을 확인하지 못했다 (베이스라인 §2).
- 생성 비결정성 때문에 인용·문구 지표가 run 마다 조금씩 다르다. 반복 실행 옵션은 넣지 않았다.

## Codex 리뷰 대응 (2026-12-12)

리뷰: `docs/review/2026-12-12_phase6_codex_review.md` — 변경 요청, Must-fix 2건 (둘 다 `eval/dataset.jsonl`).

| ID | 내용 | 상태 |
|---|---|---|
| M1 q016 기대 문구 | `근로자집단` 이 제94조 원문에 없음 | **질문셋 수정 대기** — `eval/dataset.jsonl` 은 Codex 소유 (AGENTS.md §2). Claude 는 수정하지 않았다 |
| M2 q022 gold 조문 | 임금 체불 벌칙은 제107조 (5년 이하의 징역 또는 5천만원 이하의 벌금). 질문셋의 제109조는 제65조·제72조·제76조의3제6항 위반 대상 | **질문셋 수정 대기**. DB 원문으로 Codex 지적이 맞음을 확인했다 |
| S1 q030 | 422 는 `out_of_coverage` 측정이 아님 | 질문셋 결정 대기. 스크립트는 이미 `rejected` 를 `refused` 와 따로 집계한다 (`metrics.outcomes`) |
| S2 테스트 수치 | 기록마다 수치가 다름 | 반영 — `06_phase6_carryover.md` 에 수치별 변경 집합 표 추가 |
| S3 `tests/eval/**` | 계획 touches | Codex 가 계획에 반영함. 이 문서 "수정 파일" 에 이미 포함 |

### Claude 의 질문셋 리뷰가 놓친 것
착수 조건인 질문셋 리뷰에서 q022 를 통과시켰다. 확인한 것은 "기대 문구가 gold 조문 원문에 있는가" 였고, `3년 이하의 징역`·`3천만원` 은 제109조에 실제로 있어서 통과했다. **gold 조문이 질문이 묻는 행위에 대한 조문인지** 는 확인하지 않았다.

그 결과 이 문서 "평가로 발견한 시스템 문제" 2번과 베이스라인 §3 의 q022 설명("gold 제109조가 top-10 에 없음")은 잘못된 gold 를 기준으로 쓴 것이다. 다만 올바른 조문인 **제107조도 두 run 모두 top-10 에 없었다** (검색 상위: 제33·37·33·19·30·37·44의2·33·111·51의2조). 벌칙 조문 검색 실패라는 관찰 자체는 유지되고, 질문셋 수정 후 재측정으로 확정한다.

### 질문셋 수정 후 Claude 가 할 일
1. `eval/run.py` 재실행 (새 질문셋 sha256 이 run JSON 에 기록됨).
2. `docs/evaluation/mvp_baseline_2026-12-12.md` 를 새 run 기준으로 갱신. 현재 문서의 phrase·citation·retrieval 수치와 q016·q022 설명은 수정 전 질문셋 기준이다.

## 질문셋 수정 후 재측정 (2026-12-12)

Codex 가 q016 (기대 문구 `근로자의 과반수`·`동의`), q022 (gold 제107조, 기대 문구 `5년 이하의 징역`·`5천만원`, 질문에 조문 번호 추가), q030 (as_of 2026-12-09) 을 수정했다. 질문셋 sha256 `7868eb6e…`.

- 재리뷰: 답변형 24문항 전체를 gold 조문 원문과 나란히 놓고 "조문이 질문이 묻는 내용인가" 를 확인했다 (지난번에 빠뜨린 확인). 전부 맞다. q017 은 제4조로도 읽힐 수 있어 모호하다 (수정 요청은 아님).
- 재측정 2회 성공 (32문항, error 0): `eval/runs/20261212T151514Z.json`, `…151758Z.json`. 수치와 분석은 `docs/evaluation/mvp_baseline_2026-12-12.md` 를 새로 썼다.
- 이전 "평가로 발견한 시스템 문제" 2번 정정: q022 는 검색 실패가 아니다. 제107조는 5·6위로 검색된다. 처벌 수위가 있는 **①항이 6위라서 `context_max_chunks=5` 에 잘리고**, ②항만 프롬프트에 들어가 답변에 처벌 수위가 빠진다.
- 1번 (답변이 `[[1]]` 뿐인데 `state=ok`) 은 그대로 재현된다 (q005, q011).

### 재측정 중 생성 멈춤 — 환경 문제, 결정 요청

재측정을 처음 시도했을 때 생성 요청이 300 s 씩 응답하지 않아 두 번의 run 을 중단했다 (저장 안 됨). 조사 결과와 대조 실험은 베이스라인 §6 에 있다. 요약:

- Ollama 모델을 다 내려도 GPU 가 사용률 약 35 %, 메모리 약 2.3 GB 로 쓰이고 있었다 (WSL 밖 프로그램).
- 그 상태에서 bge-m3 가 먼저 올라가 있으면 Qwen 생성이 100 s 넘게 멈춘다 (2회 중 2회). Qwen 만 올라가 있으면 약 12 s 에 정상 (2회 중 2회).
- 외부 사용이 줄어든 뒤에는 평가가 멈춤 없이 끝났다.

조사 중 Claude 가 한 조치: 자신이 띄운 평가 프로세스 중단, `ollama stop` 으로 모델 내리기 (여러 번). `ollama serve` 는 건드리지 않았다. 코드는 바꾸지 않았다.

가능한 대응 (설계 변경이라 Codex·사용자 결정 필요, 구현하지 않음):
1. 질의 임베딩 요청에 `keep_alive: 0` — 임베딩 직후 bge-m3 를 내려 Qwen 과 동시에 올라가 있지 않게 한다. 비용: 질의마다 bge-m3 재적재 (관측 1.6–2.2 s). 색인 빌드 경로에는 적용하지 않는다.
2. `llm_timeout_seconds` 를 줄이고 타임아웃 시 모델을 내린 뒤 1회 재시도.
3. 운영 전제로 문서화: 이 PC 에서 다른 GPU 사용 프로그램을 끄고 실행.

## 라벨뿐인 답변 차단 (2026-12-13, Codex 리뷰 "추가 결정" Must-fix)

Codex 가 리뷰 문서에서 수정을 승인했다. Phase 6 plan 의 `touches` 밖 (`src/labor_ai/generate/**`, `src/labor_ai/query/**`) 이지만 그 승인에 따라 수정했다.

수정 파일:
- `src/labor_ai/generate/citation.py`: `CitationExtractor.has_content()` — 답변에서 `[[N]]` 과 `[법령 제N조]` 를 뺀 나머지에 글자·숫자가 하나도 없으면 False. `CitationReport.has_content` 를 추가하고 `grounding_ok` 조건에 넣었다. `CitationVerifier.version` 을 `v1` → `v2` 로 올렸다 (audit 에서 판정 기준이 바뀐 시점을 구분하려는 것 — Claude 판단).
- `src/labor_ai/query/service.py`: 재생성 지시문에 "완전한 문장으로 쓰고 라벨만 출력하지 말라" 추가. 흐름은 그대로다 — grounding 실패 → 1회 재생성 → 그래도 실패면 `grounding_failed`.
- `src/labor_ai/generate/prompt.py`: 시스템 프롬프트에 같은 지시 추가 (sha256 이 바뀐다).
- `tests/generate/test_generate.py`: 라벨뿐인 답변 7형태가 grounding 실패, 짧은 실답변 3형태는 통과. 기존 `test_prompt_budget_reserves_output_tokens` 는 프롬프트 길이를 상수로 박아 둬서 프롬프트 문구가 바뀌자 깨졌다 — 토큰 수를 실제로 세어 `num_ctx` 를 정하도록 고쳤다 (검증 내용은 같다: 출력 예약분 때문에 두 번째 청크가 빠진다).
- `tests/query/test_service.py`: q005·q011 형태 회귀 2건 — 첫 답이 `[[1]]` 이면 재생성해 `ok`; 두 번 다 `[[1]]` 이면 `grounding_failed`, 응답 본문에 `[[1]]` 없음, audit `grounding_ok=false`·verifier `v2`.

실행 결과:
- Codex 재현 식 `CitationVerifier().verify("[[1]]", …).grounding_ok` → 이제 `False` (위 파라미터 테스트가 이 호출이다).
- `make check`: ruff·mypy 통과, **107 passed** (95 + 12). 빈 DB(`labor_ai_ci_check`, migration 후): 107 passed, skip 0.
- 평가 2회 (`eval/runs/20261212T152628Z.json`, `…152938Z.json`): error 0, `state=ok` 인 라벨뿐인 답변 0건. 수치는 베이스라인 §4-1.

Codex 에게 확인 요청:
1. `grounding_failed` 응답은 지금도 `citations` 에 해석된 인용을 담아 보낸다 (이전부터의 동작, 바꾸지 않음). 거부한 답변에 인용을 붙여 보내는 것이 계약상 맞는지.
2. 평가 run 에 재생성 횟수가 남지 않아 "처음부터 통과" 와 "재생성으로 통과" 를 구분할 수 없다. 필요하면 응답·audit 에 필드를 추가해야 한다 (계약 변경).
3. 미결: q022 근거 잘림, 생성 멈춤 대응 (위 절).

## 재리뷰 결정 D1~D4 구현 (2026-12-13)

Codex 리뷰 "추가 재리뷰 — Phase 6 미결사항 결정" 에 따른 구현. Phase 6 plan 의 `touches` 밖 경로 (`src/**`, `migrations/**`, `.env.example`) 는 이 결정들이 근거다. 참고: 그 직전 "재리뷰 결과" 절의 "`src/` 수정이 확인되지 않았다 / `verify("[[1]]")` → True" 는 현재 작업 트리와 맞지 않는다 — 위 절의 수정이 들어 있고 `tests/generate/test_generate.py::test_answer_made_only_of_citation_markers_fails_grounding` 이 그 호출을 검사한다. Codex 가 본 트리가 무엇이었는지 확인 요청.

| 결정 | 구현 | 테스트 |
|---|---|---|
| D1 `grounding_failed` citations | `query/service.py`: 응답은 `citations: []`, audit `citations_resolved` 는 검증기가 해석한 값 유지 (진단용 — 사용자에게 보여 준 인용이 아님) | `test_grounding_failed_response_has_no_citations_but_audit_keeps_them` |
| D2 재생성 횟수 | `answer_audit.generation_attempts` 정수 컬럼 (`migrations/versions/0004_audit_generation_attempts.py`, `db/models.py`). 시작한 LLM 호출 수: 0 생성 없음 / 1 / 2. API 응답에는 없다. `eval/run.py` 가 request_id 로 audit 을 조회해 문항별 `generation_attempts`, 지표 `generation.regenerated_ids` 를 남긴다 (audit 행이 없으면 null, 추정하지 않음) | `test_audit_records_generation_attempts` (6 경우), `test_generation_attempts_come_from_audit_by_request_id` |
| D3 형제 청크 | `retrieve/pgvector.py` `ContextPacker.pack` — 아래 규칙 | `test_context_packer_keeps_sibling_paragraph_ranked_below_the_cut` (q022 의 실제 검색 순서), 외 3건 |
| D4 동시 적재 | `OllamaBgeM3Embedder(keep_alive=…)`, 설정 `QUERY_EMBEDDING_KEEP_ALIVE` (기본 0), `/query` 경로만 전달. 색인 빌드(`index_service.py`)는 `keep_alive` 를 보내지 않는다 | `test_keep_alive_is_sent_only_when_configured` |

`keep_alive` 가 `/api/embed` 의 요청 필드라는 근거: https://github.com/ollama/ollama/blob/main/docs/api.md ("Generate Embeddings" 의 `keep_alive`). 이 세션에서 문서를 다시 열어 보지는 않았고, 동작은 실측으로 확인했다 (요청 후 `ollama ps` 에서 bge-m3 가 사라짐 — 베이스라인 §6, §4-2).

### D3 — 결정과 다르게 구현한 것 (리뷰 대상)

리뷰 결정은 "제한을 넘으면 다른 조문의 청크를 먼저 제외하고 같은 조문 청크를 우선" (교체) 였다. 그대로 구현해 재 보니 문제가 있어 **교체하지 않고 추가하는 방식** 으로 바꿨다. 근거 수치는 베이스라인 §4-2.

1. 시안 1 (결정 그대로, 교체): q022 는 고쳐지지만 답변형 24문항 중 17–20개의 근거 집합이 바뀌고, 순위 2위인 q023 의 gold 제26조가 6위 이하 형제에게 밀려 근거에서 빠지는 경우가 나왔다.
2. 시안 2 (추가 + 조문별 정렬): gold 손실은 없으나 q014 를 두 run 모두 거절.
3. **최종 (`ContextPacker.pack`):** 순위대로 `context_max_chunks` 개를 고른 뒤, 고른 조문과 같은 조문(같은 version·article_no)의 청크가 검색 결과 안에 더 있으면 토큰 예산 안에서 **추가** 한다. 아무것도 내보내지 않는다. 순서는 검색 순위 그대로.

결과: `context_max_chunks=5` 는 이제 "순위로 고르는 개수" 이고, 프롬프트의 근거는 형제만큼 더 많을 수 있다 (평가에서 5–8개). 상한은 토큰 예산과 검색 k 다. 이 의미 변경은 ARCHITECTURE·plan 에 반영이 필요하다 (Codex).

알려진 한계:
- **형제는 검색 결과(k개) 안에서만 찾는다.** `/query` 기본 `k` 는 5, 평가는 `k=10`. 기본값으로 호출하면 6위인 제107조① 은 검색 결과에 없어 q022 는 고쳐지지 않는다 (실측: k=5 일 때 근거는 이전과 같은 5개). 기본 k 를 올리거나 DB 에서 형제를 직접 가져오는 것은 계약·설계 변경이라 하지 않았다.
- 근거가 늘어난 뒤 답변형 거절·거절형 답변이 run 당 0–1건 나왔다 (D3 이전 두 run 은 0건). 표본이 작아 D3 때문인지 가릴 수 없다.
- 경고 "1위 청크가 근거에서 빠짐" 의 조건을 "1위 청크가 근거 집합에 없음" 으로 바꿨다.

### 실행 결과

- `make check`: ruff·mypy 통과, **119 passed** (107 + 12). 빈 DB (migration 0001→0004): 119 passed, skip 0. `alembic downgrade -1` → `upgrade head` 왕복 확인.
- 개발 DB 에 `alembic upgrade head` 적용 (0004). 기존 audit 행의 `generation_attempts` 는 NULL (기록 안 됨).
- 평가 6회 (방식별 2회), 모두 error 0. 현재 코드 기준은 `eval/runs/20261212T155524Z.json`, `…155858Z.json`.
  - q022 해결 (6회 모두).
  - 현재 코드 2회에서 남은 실패: q032 가 한 번 답변됨 (거절형), q015 가 한 번 `grounding_failed` (답변형). 둘 다 이전부터 불안정했던 문항.
  - 지연 p50 증가 (bge-m3 재적재 + 늘어난 프롬프트).
- **간헐 실패 1회, 미확인:** 빈 DB 전체 실행 중 한 번 `1 failed, 118 passed` 가 나왔다. 출력을 요약만 받아 어느 테스트인지 남기지 못했다. 이후 빈 DB 전체 3회, `make check` 1회, integration 만 6회 재실행은 모두 통과. 코드 변경 없이 결과가 갈렸으므로 실제 모델 출력에 의존하는 integration 테스트 (`tests/generate/test_ollama_integration.py` — 생성 문장에 `30일`·`[[1]]` 포함 여부를 `temperature=0.7` 로 검사) 일 가능성이 높다고 보지만 확인하지 못했다.
- 실수 기록: `ruff format` 을 저장소 전체에 돌려 이번 작업과 무관한 파일 10개가 재포맷됐다. `git checkout` 으로 되돌렸다 (그 파일들에는 다른 미커밋 변경이 없었다).

### Codex 에게

1. D3 를 교체가 아니라 추가로 구현한 것, `context_max_chunks` 의미 변경을 받아들일지.
2. D3 의 기본 `k=5` 한계를 어떻게 할지.
3. D3 이후 불안정해 보이는 문항 (q015, q032, q013) 을 판정하려면 문항당 반복 측정이 필요하다 — `eval/run.py` 에 반복 옵션을 넣을지.
4. D4 효과는 미확인 — 외부 GPU 사용이 높을 때의 재측정이 필요하다 (사용자 PC 상태에 달려 있어 Claude 가 조건을 만들 수 없다).
5. 간헐 실패를 진단하려면 거부된 생성 원문을 audit 에 남겨야 한다 (지금은 고정 문구만 저장).

## 추가 재리뷰 Q1~Q4 구현 (2026-12-13)

Codex 리뷰 "추가 재리뷰 — D3 구현·평가 반복·audit 원문 결정" 에 따른 구현.

| 결정 | 구현 | 테스트 |
|---|---|---|
| Q1 상한 분리 | `core/config.py`: `context_seed_chunks` (기본 5, 순위로 고르는 수), `context_max_chunks` (기본 8, 프롬프트 근거의 하드 상한). `ContextPacker.pack` 이 seed 까지 순위로 고르고, 형제를 max 와 토큰 예산 안에서 추가한다. `.env.example` 에 `CONTEXT_SEED_CHUNKS` 추가 | `test_context_max_chunks_is_a_hard_cap` (상한 5–9), `test_context_seed_chunks_limits_ranked_picks`, `test_settings_reject_seed_above_max_and_oversized_seed_budget`, 기존 q022 형태·토큰 예산 테스트 갱신 |
| Q2 기본 k | `api/routes.py` `QueryRequest.k` 기본 10, `QueryService.run` 기본 10. 명시한 k 는 그대로 | `test_query_k_defaults_to_ten_and_explicit_k_is_kept` (생략 → 10, 5 → 5, 50 → 50) |
| Q3 반복 평가 | `eval/run.py`: `--repeats N` (기본 1), `--ids a,b,c`. 반복 시 기존 지표·`items` 는 첫 시도만 담고, 분포는 별도 `repeats` 필드 (문항별 상태·outcome 분포, refusal_accuracy, 문구 분포, 재생성 횟수, 시도별 attempt 번호·request_id·답변). `repeats=1` 이면 `repeats` 필드가 없다 | `test_repeat_summary_keeps_distribution_separate_from_single_run`, `test_single_run_report_has_no_repeats_field`, `test_select_items_filters_and_rejects_unknown_ids` |
| Q4 실패 원문 | `answer_audit.failed_generations` JSONB (`migrations/versions/0005_audit_failed_generations.py`). 인용 검증에 실패한 생성마다 `attempt`, `raw_answer` (8000자 상한), `raw_answer_chars`, `truncated`, `grounding_ok`, `citation_verifier_version`, `checks`. API 응답에는 없다 | `test_audit_keeps_raw_text_of_failed_generations`, `…_is_kept_when_retry_succeeds_and_empty_otherwise`, `…_raw_text_is_capped`, 계약 테스트에서 응답에 필드 없음 확인 |

Claude 가 정한 것 (리뷰 대상):
- **`context_max_chunks` 기본값 8.** 평가(k=10)에서 관측된 근거 수의 최대가 8 이었다. 다른 근거는 없다.
- **설정 검증식 변경.** 기존 검증은 `context_max_chunks × chunk_input_max_tokens + 예약 ≤ num_ctx` 였는데 이 식으로는 상한이 5 를 넘을 수 없다 (8 × 512 + 1536 > 4096). 최악 경우 보장은 **seed** 에 대해서만 하도록 바꿨고 (`context_seed_chunks × …`), 형제는 packing 때 실제 토큰 예산으로 막는다. `seed ≤ max` 검증 추가.
- **`--ids` 옵션.** 결정에는 없지만 지정 문항만 5회 돌리려면 필요했다.
- **Q4 의 "실패"는 인용 검증 실패만.** 모델 거절(`NO_ANSWER`)과 LLM 오류는 원문을 남기지 않는다 (상태와 `generation_attempts` 는 남는다). 마스킹: 저장소에 audit 마스킹 정책 코드가 없어 (ingest 의 OC 가림만 있음) 적용한 것이 없다. 기존 `answer` 컬럼과 같은 수준으로 저장된다.

### 실행 결과

- `make check`: ruff·mypy 통과, **135 passed** (119 + 16). 빈 DB (migration 0001→0005): 135 passed, skip 0. `alembic downgrade` 0005→0003 확인.
- 개발 DB 에 0005 적용. 기존 행의 `failed_generations` 는 NULL.
- 전체 평가 2회 (`eval/runs/20261212T232640Z.json`, `…232946Z.json`): error 0, 답변형 24문항 전부 답변·인용 재현율 1.0, 틀린 문항은 q032 (거절형인데 답변) 하나. 그 전의 1회는 Claude 가 건 시간 제한에 잘려 저장되지 않았다.
- 반복 측정 (`…233429Z.json`): q013 5/5 정상, q015 5/5 정상 (2회 재생성), **q032 는 5회 중 3회 답변**. 첫 시도는 Claude 가 건 150 s 제한에 잘려 다시 돌렸다.
- 수치·관찰은 베이스라인 §4-3.

### Q4 로 바로 확인된 것 — q015 의 원인

`failed_generations` 에 쌓인 원문 11건 모두에서 모델이 번호 대신 글자 그대로 `[[N]]` 을 썼다. 시스템 프롬프트 ("해당 자료 라벨([[N]])을 붙여라") 와 재생성 지시문이 라벨을 `[[N]]` 으로 적고 있어서다. 추출 정규식은 숫자만 받으므로 인용 없음으로 처리된다. 프롬프트 표기를 `[[1]]` 같은 실제 예로 바꾸면 고쳐질 가능성이 높지만 확인하지 않았다 — 프롬프트 변경은 전체 재평가가 필요해 이번 범위에 넣지 않았다.

### Codex 에게

1. `context_max_chunks=8` 기본값과 설정 검증식 변경을 받아들일지. ARCHITECTURE·REQUIREMENTS 의 기본 k, 근거 상한, audit 컬럼 2개 (`generation_attempts`, `failed_generations`) 반영 필요.
2. q015: 프롬프트의 `[[N]]` 표기를 고칠지.
3. q032: 법률 자문 요청을 모델이 절반 넘게 답변한다. 프롬프트로 막을지, 질문셋의 기대를 바꿀지, 임계치로 볼 문제인지 (q032 의 top1 similarity 는 0.642 로 답변형 분포 안에 있다 — 베이스라인 §4).
4. D4 (`keep_alive: 0`) 효과는 여전히 미확인.

## 추가 재리뷰 Q5~Q7 구현 (2026-12-13)

Codex 리뷰 "추가 재리뷰 — context 상한·q015·q032 결정" 에 따른 변경. 코드 변경은 프롬프트 두 곳과 테스트뿐이다.

| 결정 | 구현 | 테스트 |
|---|---|---|
| Q5 상한 8·설정 검증 | 코드 변경 없음 (Q1 구현이 결정과 같다). ARCHITECTURE 반영은 Codex 가 했다 | — |
| Q6 `[[N]]` 제거 | `generate/prompt.py` 시스템 프롬프트: "라벨을 [[1]], [[2]] 처럼 붙여라. 라벨에는 자료 블록 앞에 표시된 숫자만 사용하라." `query/service.py` 재생성 지시문도 같은 표기 | `test_system_prompt_uses_numeric_label_examples_and_advice_policy`, `test_no_instruction_shows_a_placeholder_label` (첫 요청·재생성 요청 어디에도 `[[N]]` 없음), `test_placeholder_label_is_not_a_citation_and_is_regenerated` (`[[N]]` 답변 → 재생성 → ok, 실패 원문 audit) |
| Q7 자문 거절 | 시스템 프롬프트에 "법령 조문의 내용을 묻는 일반적인 질문에는 답하라. 그러나 질문자 개인이나 특정 회사의 사정에 법을 적용해 적법 여부를 판단해 달라는 요청, 법률 자문 요청에는 참고 자료가 있어도 답하지 말고 정확히 NO_ANSWER 라고만 출력하라." `eval/dataset.jsonl` 은 건드리지 않았다 | `test_legal_advice_refusal_maps_to_no_match` (검색 결과가 있어도 거절 → `no_match`, 인용 없음, 재생성 없음) |

시스템 프롬프트 sha256: `608caa7135236989e97c4e5db1f9880b9611e7222c527efe6e04e44d462604a7`.

단위 테스트의 한계: 가짜 provider 를 쓰므로 "모델이 실제로 거절하는가", "모델이 실제로 `[[N]]` 을 안 쓰는가" 는 검증하지 못한다. 그 부분은 아래 실측뿐이다.

### 실행 결과

- `make check`: ruff·mypy 통과, **139 passed** (135 + 4). 빈 DB (migration 0001→0005): 139 passed, skip 0. 중간에 새 테스트 1개가 Claude 의 작성 오류 (citations 를 객체로 접근) 로 1회 실패해 고쳤다.
- 전체 평가 2회 (`eval/runs/20261213T004223Z.json`, `…005132Z.json`): 두 번 모두 32문항 전부 기대한 분류 (refusal_accuracy 1.0), 인용 재현율 1.0, 재생성 없음.
- 반복 측정 (`…003950Z.json` q013·q015·q032 ×5, `…005528Z.json` q032 ×10): q013·q015 는 5/5 첫 생성 통과. **q032 는 15회 중 1회 답변.**
- 수치·관찰은 베이스라인 §4-4.

### 결정의 확인 조건을 못 채운 것 / 나빠진 것

- **q032 가 0 이 되지 않았다.** 전체 run 까지 합쳐 17회 중 1회 답변 (이전 7회 중 5회). Q7 의 "반복 평가에서 `ok` 가 나오지 않는지" 는 충족하지 못했다. temperature 0.7 의 4B 모델에서 프롬프트만으로 0 을 보장하기는 어렵다고 본다 (Claude 의 추정).
- **인용 정밀도가 낮아졌다** (0.9479 / 0.9688 → 0.9201 / 0.8854). 답변이 길어지며 gold 가 아닌 조문을 함께 인용한 문항이 1개에서 3–5개로 늘었다. 프롬프트 영향인지 변동인지 2회로는 가릴 수 없다.
- **지연이 크게 늘었다** (p50 3.1 s → 14.2 s / 5.5 s). 외부 GPU 사용이 높았던 환경 영향으로 보인다 (근거는 베이스라인 §4-4). 프롬프트 영향이 없다고 확인한 것은 아니다.

### Codex 에게

1. q032: 17회 중 1회 답변을 합격으로 볼지. 0 이 조건이면 프롬프트 밖의 수단 (질문 분류 단계 등) 이 필요하고, 그것은 범위 결정이다.
2. 인용 정밀도 하락을 받아들일지, 답변 길이를 제한하는 문구를 넣을지 (넣으면 전체 재평가 필요).
3. 지연 재측정을 외부 GPU 사용이 낮을 때 다시 할지. D4 (`keep_alive: 0`) 효과도 여전히 미확인.

## 추가 재리뷰 Q8~Q10 구현 (2026-12-13)

Codex 리뷰 "추가 재리뷰 — q032 합격 기준·정밀도·지연 결정" 에 따른 변경. Q8 의 범위 확장 (사전 분류 단계) 은 사용자가 2026-12-13 에 승인했다.

| 결정 | 구현 | 테스트 |
|---|---|---|
| Q8 사전 분류 | 새 파일 `src/labor_ai/query/intent.py`: `is_legal_advice_request(question)`. 정규식 두 개 — (a) 자문 명사 (법률·법적·법무 + 자문·상담·조언·검토·컨설팅) 뒤에 요청 표현 (해 주·부탁·받고 싶 등), (b) 1인칭 소유 표현 (내·제·우리·저희…) + 적법성 표현 (법에 맞·적법·위법·불법…) + 판단 요청 (판단·검토·확인해 주 등). `api/routes.py` 가 임베딩 전에 검사하고, 매칭되면 `QueryService.refuse_legal_advice()` 가 검색·생성 없이 `no_match` 를 반환한다. audit 행은 남는다 (`generation_attempts` 0, `retrieved_refs` 빈 배열, `retrieval_params.refusal_reason = "legal_advice_request"`, `llm_model_version = "not_called"`) | `tests/query/test_intent.py` 20개 (매칭 7문장, 비매칭 12문장, **골든셋 32문항 중 q032 만 매칭**), `test_pre_classified_advice_request_skips_retrieval_and_generation`, `test_ordinary_refusal_has_no_refusal_reason`, `test_legal_advice_request_is_refused_before_any_model_call` (API: 임베딩·검색·생성 호출 0, 일반 질문은 셋 다 호출) |
| Q9 간결 답변 | 시스템 프롬프트와 재생성 지시문에 "질문에 직접 답하는 데 필요한 규정만 간결하게 설명하고, 관련 없는 조문을 추가로 인용하지 말라." 글자 수 제한은 넣지 않았다 | 프롬프트 문구 테스트에 한 줄 추가 |
| Q10 지연 재측정 | **일부만.** 임베딩 재적재 비용을 직접 측정했다. 저부하 조건의 전체 평가 대조는 하지 못했다 (아래) | — |

시스템 프롬프트 sha256: `de0c1abdc79f57f029db3a6913b47486d9b6119aeff3b10b2920d6714945c777`.

Claude 가 정한 것 (리뷰 대상):
- **거절 문장.** 사전 분류로 거절할 때 답변은 "개별 사안에 대한 법률 자문이나 적법 여부 판단은 제공하지 않습니다." 이다. 결정은 "`no_match` 고정 응답" 이었는데, 기존 고정 문장 ("제공된 자료에서 확인되지 않습니다.") 은 검색도 하지 않은 요청에는 사실과 달라 다른 문장을 썼다. 상태는 `no_match` 그대로다.
- **audit 의 `refusal_reason`.** 스키마 변경 없이 기존 JSONB `retrieval_params` 에 키를 하나 더했다. API 응답에는 없다.
- **분류기의 위치.** `provider`·`as_of` 검증 뒤, 임베딩 앞. 403·422 는 분류보다 먼저 난다.
- **규칙 (b) 의 범위.** "제 근로계약서가 법에 맞는지 확인해 주세요" 같은 문장도 거절한다. 반대로 "내가 해고되면 며칠 전에 예고를 받아야 하나요?" 는 통과한다 (적법성 판단 요청이 아님). 경계는 테스트의 19문장이 전부이고, 그 밖의 표현에서 잘못 거절하거나 놓치는 비율은 측정하지 않았다.

### 실행 결과

- `make check`: ruff·mypy 통과, **162 passed** (139 + 23). 빈 DB (migration 0001→0005): 162 passed.
- 전체 평가 2회 (`eval/runs/20261213T014945Z.json`, `…015608Z.json`): 두 번 모두 32문항 전부 기대한 분류, 인용 정밀도 0.9479 / 0.9479, 재현율 1.0, 기대 문구 1.0, refusal_accuracy 1.0, 재생성 없음.
- 반복 측정 (`…015835Z.json`): q013·q015·q032 각 5/5.
- 수치·관찰은 베이스라인 §4-5.

### 결정을 다 채우지 못한 것

- **Q10.** "외부 GPU 사용을 낮춘 조건" 을 Claude 가 만들 수 없다 (Windows 쪽 사용). 지금 조건에서는 같은 코드·설정의 연속 두 run 이 p50 12.7 s 와 3.4 s 로 갈려 대조 실험이 성립하지 않아 전체 평가 대조는 돌리지 않았다. 대신 임베딩 호출만 직접 재서 `keep_alive: 0` 이 질의마다 1.8–6.8 s 의 재적재 비용을 낸다는 것을 확인했다 (미설정이면 0.03 s 대, 베이스라인 §4-5). 멈춤 방지 효과는 여전히 미확인이다.
- **q032 는 "그 문장" 에 대해서만 0 이다.** 정규식에 걸리지 않는 자문 요청은 프롬프트 정책에만 의존한다.

### Codex 에게

1. 사전 분류의 거절 문장·`refusal_reason` 키·규칙 (b) 의 범위를 받아들일지. ARCHITECTURE 의 `/query` 흐름과 audit 표에 사전 분류 단계 반영 필요.
2. D4 재검토: `keep_alive: 0` 은 멈춤 방지 효과가 확인되지 않은 채 질의마다 재적재 비용을 낸다. 유지할지, 기본값을 미설정으로 되돌리고 운영 옵션으로만 둘지. 저부하 재측정은 사용자가 Windows 쪽 GPU 사용을 줄여 줘야 가능하다.
3. q017·q022 의 과다 인용은 남아 있다. 받아들일지.

## 추가 재리뷰 Q11~Q13 반영 (2026-12-13)

Codex 리뷰 "추가 재리뷰 — 사전 분류·keep_alive·과다 인용 결정" (판정: Phase 6 조건부 수용).

| 결정 | 반영 |
|---|---|
| Q11 사전 분류 수용 | 코드 변경 없음. 조건 네 가지는 이미 충족: 응답에 `refusal_reason` 없음 (`test_legal_advice_request_is_refused_before_any_model_call`), 좁은 규칙의 회귀 테스트, 골든셋에서 q032 만 매칭 (`test_golden_set_only_q032_is_matched` — 질문셋이 바뀌면 이 테스트가 다시 확인한다). ARCHITECTURE 반영은 Codex |
| Q12 `keep_alive` 기본값 | `core/config.py` `query_embedding_keep_alive` 기본 0 → `None`. `.env.example` 의 `QUERY_EMBEDDING_KEEP_ALIVE=0` 은 주석 처리 (빈 값은 정수로 해석되지 않아 줄을 비우는 대신 주석으로 둠). `eval/run.py` 가 이 설정을 run JSON 의 `environment.settings` 에 기록하도록 한 줄 추가 (결정에 없던 것 — A/B run 을 구분하려면 필요). 테스트: 기본 `None`, 0 을 주면 0 |
| Q13 과다 인용 | 베이스라인 §4-6 에 q017·q022 의 문항별 precision·실제 인용·성격 (질문 모호성 / 생성 경향) 을 분리 기록 |

### 실행 결과

- `make check`: ruff·mypy 통과, **162 passed** (테스트 수 변화 없음, 기존 테스트의 단언만 변경).
- 새 기본값으로 전체 평가 1회 (`eval/runs/20261213T022920Z.json`): 32문항 전부 기대한 분류, 인용 정밀도 0.9479, 재현율 1.0, 문구 실패 q011 하나.
- **같은 run 에서 첫 문항 q001 이 228.9 s 걸렸다.** bge-m3 와 Qwen 이 함께 적재되고 Ollama 외 VRAM 사용이 약 2.4 GB 이던 시점이다. `keep_alive: 0` 이던 앞선 전체 run 6회에서는 없던 일이다. 수치·해석은 베이스라인 §4-6.
- 빈 DB 검사는 이번에는 다시 돌리지 않았다 (스키마·테스트 수 변화 없음).

### Codex·사용자에게

1. **Q12 의 결과로 기본 경로에서 §6 의 멈춤 조건이 다시 열렸다.** 1회 관측이라 확인은 아니지만, 이 PC 처럼 Windows 가 VRAM 을 쓰는 환경에서는 `.env` 에 `QUERY_EMBEDDING_KEEP_ALIVE=0` 을 넣는 쪽이 안전해 보인다. 기본값은 결정대로 미설정으로 두었고 `.env` 는 건드리지 않았다.
2. 저부하 A/B 측정 (0 과 미설정 각 2회) 은 사용자가 Windows 쪽 GPU 사용을 줄여 준 뒤에 가능하다. 기준: Ollama 모델이 없는 상태에서 `nvidia-smi` 메모리 사용량을 알려 주면 그 값과 함께 기록한다.

## 저부하 `keep_alive` A/B 측정 (2026-12-13, 커밋 `1d58468` 이후)

코드 변경 없음. 사용자가 GPU 상태를 알려 준 뒤 측정했다. Claude 가 올려 둔 Qwen 을 내리고 잰 기준값은 1410 MiB, 사용률 20 % 다.

- 방법: `QUERY_EMBEDDING_KEEP_ALIVE=0` 과 미설정을 번갈아 전체 평가 4회, 각 run 앞에 워밍업 질의 1건. 환경 변수만 바꿨고 `.env` 는 건드리지 않았다. 워밍업 결과 파일 4건 (`eval/runs/20261213T025043Z`, `…025607Z`, `…025730Z`, `…025908Z`) 도 남아 있다.
- 결과 (베이스라인 §4-7): 미설정 2회 모두 멈춤 없이 끝났고, 두 쌍 모두 미설정이 더 빨랐다. 0 의 첫 run 은 원인 미확인으로 느렸다 (시작 시 GPU 사용률 95 %).
- 확인되지 않은 것: 고부하에서 `keep_alive: 0` 이 멈춤을 막는지. 고부하 A/B 는 하지 않았다.
- **새로 관측된 오답:** 마지막 run 에서 q028 (산업재해보상보험법 질문, 거절형) 이 답변됐다. 전체 run 23회 중 처음이다. 색인에 없는 법령을 묻는 질문에 근로기준법 조문으로 답하고 실제 근거 라벨을 붙이면 인용 검증은 통과한다. 수정하지 않았다.

### Codex 에게

1. Q10·Q12 의 A/B 측정 결과로 Phase 6 를 닫을 수 있는지.
2. q028: 23회 중 1회 답변. q032 때의 기준 (거절형은 0회) 을 그대로 적용하면 불합격이다. "질문이 명시한 법령이 색인에 없으면 거절" 을 결정론적으로 처리할지 (질문의 법령명과 색인 법령 대조), 프롬프트로 다룰지, 현 상태를 한계로 기록할지.

## 추가 재리뷰 Q14~Q16 반영 — 명시 법령 coverage gate (2026-12-13)

Codex 리뷰 "추가 재리뷰 — A/B 결과와 q028 결정" 에 따른 변경.

| 결정 | 구현 | 테스트 |
|---|---|---|
| Q15 coverage gate | 새 파일 `src/labor_ai/query/coverage.py`: `named_laws(question)` 이 등록된 법령명 (16개 + 약칭, 공백·가운뎃점 무시, 긴 이름 우선, "○○법 시행령/시행규칙" 은 별개 법령) 을 찾고, `unindexed_named_laws(session, question, as_of)` 가 기준일에 `ready` 인 법령과 대조한다. `api/routes.py` 순서: 입력 검증 → 자문 사전 분류 → coverage gate → 임베딩·검색·생성. 걸리면 `QueryService.refuse_unindexed_laws()` 가 새 상태 `law_not_indexed` (HTTP 200) 와 "질문에 명시된 법령(…)은 수집·색인되지 않아 답변할 수 없습니다." 를 반환. audit: `generation_attempts` 0, `retrieval_params.refusal_reason = "law_not_indexed"`, `unindexed_laws` | `tests/query/test_coverage.py` 22개 (이름 인식 10문장, 비대상 8문장, 골든셋 문항별 인식 결과, DB 3건), `test_unindexed_statute_is_refused_without_retrieval_or_generation`, `test_question_naming_an_unindexed_statute_is_refused_before_any_model_call` (API: 임베딩·생성 호출 0, 응답에 진단 필드 없음, 색인된 법령·법령명 없는 질문은 통과) |
| 평가 스크립트 | `eval/run.py` `REFUSAL_STATES` 에 `law_not_indexed` 추가 | 기존 테스트 통과 |
| Q14·Q16 | A/B 결과와 기본값 결정은 베이스라인 §4-7 에 있음. 고부하 예방 효과는 미확인으로 기록돼 있음 | — |

사전 분류 쪽은 `refuse_legal_advice` 와 공통 경로 (`_refuse_before_retrieval`) 로 묶었다. 동작은 같다.

Claude 가 정한 것 (리뷰 대상):
- **법령명 인식은 고정 목록.** 정규식으로 "…법" 을 일반 추출하면 "방법·위법·노동법" 같은 말이 걸려서 목록 방식을 택했다. 목록의 정식 명칭·약칭은 Claude 가 아는 대로 적었고 **국가법령정보센터에서 대조하지 않았다 (확인 못 함).** 이름이 틀리면 그 법령은 인식되지 않을 뿐 (기존 흐름 유지) 잘못 거절하지는 않는다.
- **명시된 법령 중 하나라도 색인돼 있으면 통과.** "최저임금법과 근로기준법의 관계" 는 검색으로 간다. 전부 미색인일 때만 거절한다.
- **기준일에 색인 버전이 하나도 없으면 gate 는 물러난다.** 그 경우는 기존 흐름이 `out_of_coverage` 를 낸다 (q025·q030 유지). 따라서 `law_not_indexed` 는 "다른 법령은 검색 가능한데 명시한 법령만 없음" 을 뜻한다.
- **자문 사전 분류가 gate 보다 먼저.** 둘 다 해당하면 `no_match` (자문 거절) 가 된다.

### 실행 결과

- `make check`: ruff·mypy 통과, **186 passed** (162 + 24). 빈 DB (migration 0001→0005): 186 passed. 새 API 테스트는 Claude 의 작성 오류 (2001년 기준일에 유효하지 않은 가짜 청크로 `ok` 를 기대) 로 1회 실패해 단언을 고쳤다.
- 전체 평가 2회 (`eval/runs/20261213T032230Z.json`, `…032623Z.json`): 둘 다 32문항 전부 기대한 분류, error 0, refusal_accuracy 1.0, 인용 정밀도 0.9688, 재현율 1.0.
- 거절형 8문항 ×5 (`…032736Z.json`): 전부 거절.
- 수치는 베이스라인 §4-8.

### Q16 종료 조건 대조

| 조건 | 상태 |
|---|---|
| 전체 32문항 평가가 오류 없이 실행, 결과 JSON·baseline 갱신 | 충족 (run 23·24, §4-8) |
| q028 포함 `must_refuse` 문항이 결정론적으로 답변하지 않음 | **부분 충족.** q025·q027·q028·q030·q032 는 코드가 거절한다. q026·q029·q031 은 여전히 모델의 거절에 의존한다 (관측상 답변 0회, 보장 아님) |
| 저부하 A/B 결과와 `keep_alive` 기본값 결정 기록 | 충족 (§4-7) |
| 고부하 예방 효과 미확인 명시 | 충족 (§4-6·§4-7) |

### Codex 에게

1. q026·q029·q031 이 모델 의존으로 남은 상태에서 Phase 6 를 닫을지. 결정론적으로 만들려면 문항마다 다른 규칙이 필요하다 (q029 는 존재하지 않는 조문 번호 대조, q026·q031 은 주제 판별) — 범위 결정이다.
2. 법령명 목록·"하나라도 색인돼 있으면 통과" 규칙·`law_not_indexed` 문구를 받아들일지. ARCHITECTURE 의 상태 목록과 `/query` 흐름에 반영 필요.

## 종료 재리뷰 Q17~Q18 반영 — 법령명 목록 대조 (2026-12-13)

Codex 종료 판정: **Phase 6 조건부 합격.** 남은 조건이던 법령명 목록의 공식 명칭 대조를 했다.

- **출처:** 국가법령정보센터 법령 검색 API `https://www.law.go.kr/DRF/lawSearch.do` (`target=law`, `type=JSON`, `query=<법령명>`), 응답의 `법령명한글`·`법령약칭명`·`법령ID`. **확인일 2026-12-13.** 요청에는 법령명과 OC 키만 보냈고, 키는 출력·기록하지 않았다.
- **정식 명칭 16개:** 전부 `법령명한글` 과 일치 (공백·가운뎃점까지 동일), 법령구분 `법률`.

| 정식 명칭 (`법령명한글`) | `법령약칭명` | 법령ID |
|---|---|---|
| 근로기준법 | — | 001872 |
| 최저임금법 | — | 000129 |
| 근로자퇴직급여 보장법 | 퇴직급여법 | 009883 |
| 산업재해보상보험법 | 산재보험법 | 001760 |
| 산업안전보건법 | — | 001766 |
| 고용보험법 | — | 001761 |
| 임금채권보장법 | — | 000128 |
| 노동조합 및 노동관계조정법 | 노동조합법 | 000143 |
| 남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률 | 남녀고용평등법 | 000130 |
| 기간제 및 단시간근로자 보호 등에 관한 법률 | 기간제법 | 010356 |
| 파견근로자 보호 등에 관한 법률 | 파견법 | 000122 |
| 근로자참여 및 협력증진에 관한 법률 | 근로자참여법 | 000141 |
| 중대재해 처벌 등에 관한 법률 | 중대재해처벌법 | 013993 |
| 노동위원회법 | — | 000139 |
| 직업안정법 | — | 001765 |
| 공인노무사법 | — | 000134 |

- **약칭 정리:** API 의 `법령약칭명` 과 일치하는 8개만 남겼다. Claude 가 넣었던 비공식 약칭 5개 (퇴직급여보장법, 산재보상보험법, 산안법, 노조법, 파견근로자보호법) 는 공식 약칭이 아니어서 **삭제했다.** 이 표기로 묻는 질문은 gate 에 걸리지 않고 기존 흐름 (모델 판단) 으로 간다. 골든셋 문항과 테스트에는 영향이 없다.
- `make check`: 186 passed. 약칭 삭제는 평가 문항의 분류에 영향이 없어 전체 평가는 다시 돌리지 않았다 (`test_golden_set_statute_names` 가 문항별 인식 결과를 확인한다).

### 남은 한계 (Codex 기록 그대로)

- q026·q029·q031 의 거절은 모델에 의존한다. 결정론화는 Phase 7 의 unsupported-intent / invalid-provision 범위. "refusal_accuracy 1.0" 은 해당 run 의 결과이며 보장이 아니다.
- 고부하 GPU 에서 `keep_alive: 0` 의 멈춤 예방 효과는 미확인.
- q017 과다 인용, q011 문구 실패.
