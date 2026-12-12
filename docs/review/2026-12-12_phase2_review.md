---
type: phase_review
phase: 2
date: 2026-12-12
author: Claude (Architect)
reviewee: Codex (Implementer)
target: docs/05_implementation/02_phase2.md, src/labor_ai/ingest/**, src/labor_ai/api/routes.py, migrations/versions/0001·0003, tests/ingest/**, tests/fixtures/lawgokr/**
verdict: 통과 (§8, 2026-12-12) — 1차 재작업 필요 → 2차 조건부 → 최종 통과, 이월 F1·F2·R6·R7
---

# Phase 2 리뷰 — Raw Ingest

## 1. 재현 검증

| 항목 | 결과 |
|---|---|
| `make check` | ✅ ruff·mypy(15 files) 통과, pytest 17 passed |
| `pytest -m integration` (실 OC) | ✅ 1 passed — 단 목록 조회만 검증 |
| `alembic current` | `0003_end_date_strict (head)` |
| 실 수집 결과 (DB) | 근로기준법 version 94 `[2026-12-10, 2027-06-10)` 277 provisions, version 95 `[2027-06-10, ∞)` 286 provisions, MST 둘 다 `286771` — **버전 키·종료일 연결은 설계대로 동작** |
| `source_url` | `...lawService.do?target=eflaw&MST=286771&efYd=20261210&type=JSON` — OC 제거됨 ✅ |
| fixture OC | 없음 ✅ |

잘된 점: `target=eflaw` + `(MST, 시행일)` 키, 종료일 = 다음 시행일 (중간 삽입 시 앞·뒤 모두 연결), 본문 형태 기반 오류 판정, 법령명 정확 일치 필터, `NULLS NOT DISTINCT` ORM 반영(N1), R4·R5 처리.

**그러나 테스트가 통과한 이유는 fixture 가 손으로 만든 1.4 KB 예시라서 실제 응답의 까다로운 구조를 담지 않았기 때문이다.** 실제 응답으로 돌리면 아래 M1~M3 처럼 **법령 본문이 조용히 사라지거나 바뀐다.** RAG 의 근거 데이터 자체가 틀리는 결함이라 Phase 3 진입 전 반드시 고쳐야 한다.

## 2. Must-fix

### M1. 항이 있는 조문의 `조문내용` 본문 문장 손실 — **벌칙 문장이 사라짐**
- 재현: 실제 응답(근로기준법 MST=286771, efYd=20261210) 을 `LawParser` 로 파싱 → 제110조 provision text 에 "징역" **없음**. DB version 94 도 동일.
- 원인: 항이 있으면 `조문내용` 을 버리고 항·호만 이어 붙인다. 그런데 6개 조문(제26조 해고의 예고, 제63조, 제93조, 제100조, 제110조 벌칙 등)은 **핵심 문장이 `조문내용` 에 있고** 항에는 호만 있다 (`analysis/01 §1.4.4` 갱신).
- 영향: "근로기준법 위반 시 처벌은?" 에 대해 처벌 수위 없이 위반 조항 목록만 검색됨 → 근거 있는 답변 불가.
- 조치: `조문내용` 에서 `제N조(의M)?(제목)` 머리말을 제거한 나머지가 있으면 본문으로 보존 (조문 머리 provision 또는 첫 항 앞에 prefix — 어느 쪽이든 chunk 에서 복원 가능해야 함). 실제 제110조·제26조 fixture 회귀 테스트.

### M2. 목(目) 을 오류 없이 버림
- 재현: 근로자퇴직급여 보장법 (MST=284455, efYd=20260918) 실제 응답 파싱 → 191 provisions 로 **정상 종료**, 제21조의 `가.`·`나.` 목 내용은 어디에도 없음.
- 필드명 확인됨: `항 → 호 → 목[] {목번호, 목내용}` (`analysis/01 §1.4.4`).
- 계획 위반: `plan/03` 리스크 절 "알 수 없는 하위 키를 조용히 버리지 말고 실패".
- 조치: 목을 호 텍스트에 이어 붙임. 그리고 항·호·목 dict 에서 **알려진 키 집합 밖의 키가 나오면 `ValueError`** (조용한 손실 방지).

### M3. NFKC 정규화가 법령 문자를 바꿈 (설계 명세 모호 — 공동 책임)
- 재현: `①`→`1`, `ㆍ`→`ᆞ`(U+119E), `㎡`→`m2`, `Ⅱ`→`II`. DB version 94 제54조 ①항 text = `"1 사용자는 ..."`, `paragraph_no` 는 `"①"` 그대로 → 같은 행 안에서도 불일치.
- 영향: (a) Phase 5 인용 검증 "발췌 ⊂ chunk.text" 가 LLM 이 원문대로 `①` 을 인용하면 실패, (b) 공식 법령명 `남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률` 의 `ㆍ` 변형, (c) 사용자에게 보여주는 근거 원문 훼손.
- 원인 일부는 Claude 측: ARCHITECTURE·plan 에 "전각/반각 정규화" 라고만 써서 NFKC 해석 여지를 남김. **명세 수정 완료**: 원문 문자 보존 + 공백만 정규화, 호환 정규화 금지 (`ARCHITECTURE §2 Normalizer`, `plan/03 산출물`).
- 조치: `normalize_text` 에서 NFKC 제거. 회귀 테스트: `①`, `ㆍ`, `「」`, `㎡` 보존.

### M4. OC 유출 — job.error · API 응답 · 로그
- 재현 1: 목록 요청이 HTTP 500 → `httpx.HTTPStatusError` 메시지에 `...lawSearch.do?OC=<값>&...` 전체 URL 포함 → `service.run` 이 `str(error)` 를 `job.error` 에 저장 → `GET /ingest/{id}` 가 그대로 반환.
- 재현 2: `main.py` 가 root logger 를 `LOG_LEVEL=INFO` 로 설정 → httpx 의 `HTTP Request: GET ...?OC=<값>...` INFO 로그 출력.
- 계획 위반: `plan/03` exit_criteria "fixture·source_url·로그 어디에도 OC 값이 남지 않음".
- 조치: adapter 에서 httpx 예외를 잡아 **redact 된 URL 로 새 예외**를 던짐, httpx/httpcore logger 를 WARNING 이상으로 올리거나 redaction filter. 테스트: MockTransport 500 → `job.error`·캡처 로그에 OC 문자열 없음.

### M5. `POST /ingest` 가 이미 실행 중인 job 을 다시 실행
- 코드: `create_job` 은 활성(`pending/running/retrying`) job 이 있으면 그것을 반환 → route 는 `status != "done"` 이면 `service.run(target, job)` 호출 → **같은 법령을 두 요청이 동시에 수집**. MF-05 의 활성 job 유일성 의도를 우회.
- 조치: 기존 활성 job 이면 실행하지 말고 `{job_id, status, kind}` 반환 (ARCHITECTURE §4.2 "UNIQUE 위반 시 이미 진행 중 반환"). 동시 요청 테스트.

### M6. fixture 가 실제 응답이 아님
- `tests/fixtures/lawgokr/body.json` (1.4 KB) 은 손으로 쓴 예시. M1·M2 구조가 없어 테스트가 결함을 못 잡았다.
- 계획 위반: `plan/03` 리스크 절 "실제 응답 1 건 수집 즉시 fixture 로 커밋".
- 조치: 실제 응답에서 **조문단위를 발췌**한 fixture (값 수정 금지, 원문 바이트 그대로). 최소 포함: 전문(장 제목), 항 없는 조문, 항 list, 항 dict(번호 없음, 제110조), `조문내용` 본문+항(제26조), 가지번호(제43조의2), 목(퇴직급여법 제21조). 본문 응답에는 OC 가 없음을 확인했으나 목록 fixture 는 `법령상세링크` 의 OC 를 치환해야 함.

### M7. 재시작 시 orphan 복구가 연결되지 않음
- `recover_orphans()` 는 있지만 `src/` 어디에서도 호출되지 않음 (테스트에서만 직접 호출).
- 계획 위반: exit_criteria "프로세스 재시작 후 `status=running, lease_until<now()` 가 `orphaned` 로 복구됨".
- 조치: FastAPI lifespan 시작 시 1회 호출 + 테스트.

### M8. 이미 적용·커밋된 `0001_initial.py` 수정
- `ck_version_end_after_effective` 를 0001 에서도 `>` 로 바꿨고 0003 에서도 바꿈. 이미 0001 을 적용한 DB 에는 0001 수정이 반영되지 않으므로 의미가 없고, 새 DB 에서는 `0003 downgrade` 가 `>=` 를 복원해 "0001+0002 상태" 와 달라진다 (마이그레이션 이력 불일치).
- 조치: 0001 변경 되돌림. 0003 만으로 충분.

## 3. Should

| ID | 내용 |
|---|---|
| S1 | 같은 `(document, 시행일)` 재수집 시 **raw hash 가 다르면 즉시 실패**. 법제처가 응답 메타(`조문변경여부` 등)를 바꾸면 내용 변화 없이도 실패한다. **norm hash 가 같으면 동일 버전으로 보고 `fetched_at` 갱신**, norm 이 다를 때만 "원문 변경 감지" 실패로 구분 권장. |
| S2 | `ParsedLaw.mst = 법령키[:32]` — `법령키`(`0018722026060921784` = 법령ID+공포일자+공포번호) 는 MST 가 아니다. 저장에는 목록의 MST 를 써서 저장 데이터 피해는 없지만 norm hash 입력에 잘못된 값이 들어간다. 필드 제거 또는 이름 정정. |
| S3 | `/ingest` 가 요청 스레드에서 동기 실행 + 202 반환. ARCHITECTURE §4.2 는 BackgroundTask. M5 수정과 함께 정리. |
| S4 | `GET /ingest/{id}` 없는 id 에 200 + `detail` → 404. 요청마다 `create_engine` 생성 → 앱 수명 engine 재사용. |

## 4. Phase 1 이월 항목 상태

| ID | 상태 |
|---|---|
| N1 ORM `nulls_not_distinct` | ✅ |
| N2 개발 DB 테스트 잔여 행 | ❌ `source(name='test')` 4행 남음 |
| R4 `end_date > effective_date` | ✅ (0003) — 단 M8 |
| R5 음성 테스트 | ✅ trigger 불일치, 활성 job key 유일·done 후 재생성 |
| R6 미사용 Repository | ❌ 여전히 사용처 0 |
| R7 이미지 고정 | ❌ compose·CI 모두 `pg16` |

## 5. 재작업 후 데이터 정리 (중요)

현재 DB 의 version 94·95 provision 은 M1~M3 결함이 있는 텍스트다. 수정 후 같은 요청을 다시 보내면 **같은 `(document, 시행일)` 가 이미 있어 재파싱 없이 건너뛴다** → 잘못된 provision 이 그대로 남는다. 재검증 전에 근로기준법 version 94·95 와 provision 을 삭제하고 (`N2` 테스트 잔여 행 포함) 다시 수집해야 한다.

## 6. 재검증 시 Claude 가 확인할 것

1. 실제 근로기준법·퇴직급여법 응답으로 파싱 → 제110조에 "징역", 제21조에 목 `가.` 존재, `①`·`ㆍ` 보존.
2. MockTransport 500 → `job.error`·로그에 OC 없음.
3. 동시 `POST /ingest` 2건 → 수집 1회.
4. 앱 재시작 → 만료 lease job 이 `orphaned`.
5. `alembic downgrade base → upgrade head` 왕복.

---

## 7. 재작업 재검증 (2026-12-12, Claude 재현)

검증 스크립트는 롤백 트랜잭션 또는 검증 후 삭제 방식으로 실행 (개발 DB 잔여 없음).

| ID | 판정 | 근거 |
|---|---|---|
| M1 본문 문장 보존 | ✅ | 실제 응답 3건(근로기준법 20261210·20180701, 퇴직급여법 20260918) 의 모든 `항내용·호내용·목내용` 이 파싱 결과에 존재 (누락 0). 제110조 "징역", 제26조 "30일 전에 예고" 존재 |
| M2 목 | ✅ | 퇴직급여법 제21조의2 ①항에 `가. 투자목표시점…` 포함. 항·호·목 미지 키 → `ValueError` |
| M3 문자 보존 | ✅ | 제54조 `①` 보존, `ㆍ` 보존, DB 전체에서 `ᆞ` 또는 `^숫자 ` 로 시작하는 provision 0건 |
| M4 OC 유출 | ✅ | MockTransport 500 → 예외 메시지·`job.error` 에 `OC=[REDACTED]`, 앱 로깅 설정 후 httpx `HTTP Request` 로그 0줄 |
| M5 중복 실행 | ✅ | 별도 세션 8개 동시 `create_job_with_created` → created=True 1건, job id 1개. route 는 `created` 일 때만 실행 |
| M6 실제 fixture | ❌ | 아래 X2 |
| M7 orphan 복구 | ✅ | 만료 lease `running` job 을 만든 뒤 `TestClient(create_app())` 시작 → `orphaned` |
| M8 0001 원복 | ✅ | `git diff HEAD -- 0001_initial.py` 없음. `0003` 왕복 성공 |
| S2 법령키≠MST | ✅ | parser 에서 제거 |
| S4 404·engine | ✅ | 없는 job → 404, `app.state.engine` 재사용 |
| N2 잔여 행 | ✅ | `source` 는 `국가법령정보센터` 1행 |
| R6·R7 | ❌ | `Repository` 사용처 0, 이미지 `pg16` — Should 유지 |

실 DB: 근로기준법 `[2026-12-10, 2027-06-10)` 277 provisions, `[2027-06-10, ∞)` 286 provisions. `make check` 통과 (pytest 21 passed).

### 남은 Must-fix

#### X1. 원문은 같은데 정규화 결과가 달라지면 해시만 바뀌고 조문은 옛것 그대로 (재작업 중 새로 생김)
- 코드: `service._upsert` 의 기존 버전 분기 — `raw != AND norm !=` 일 때만 실패, 그 외에는 `raw_source_hash`·`norm_source_hash` 를 **새 값으로 덮어쓰고 provision 은 건드리지 않음**.
- 재현 (롤백 트랜잭션): 같은 원문을 파서 A 로 수집 → 텍스트가 다른 파서 B 로 재수집 → `norm_source_hash` 변경됨, **새 텍스트 provision 0건**.
- 의미: 이번처럼 파서를 고친 뒤 재수집하면 "해시는 최신, 내용은 구버전" 이 되어 `norm_source_hash` 가 저장 내용을 더 이상 설명하지 못한다. Phase 3 는 이 버전을 `index_state='pending'` 으로 보고 색인하므로 오류가 검색까지 전파된다.
- 조치 (택1, 명시적으로):
  - (a) norm 이 다르면 실패 (`"normalized content changed; reparse required"`) — 운영자가 삭제 후 재수집. **MVP 권장 (단순)**.
  - (b) `index_state` 가 `pending` 이면 같은 트랜잭션에서 provision 교체 + 해시 갱신, `ready` 이후면 (a).
  - 어느 쪽이든 "raw 만 다르고 norm 같음 → `fetched_at`·raw hash 갱신" 은 현재처럼 유지. 세 경우 모두 테스트.

#### X2. fixture 가 여전히 실제 응답의 발췌가 아님 (M6 미해결)
- `body.json` 5개 조문, `retirement_body.json` 1개 조문 모두 **실제 응답과 일치하는 조문 0개**. 조문 텍스트가 축약됐고 (`<개정 …>` 주석 제거, 제26조 괄호 삭제 등), `조문키·조문시행일자·조문변경여부·조문참고자료` 등 실제 키가 빠져 있다. 제1조는 "제1장 총칙" 으로 바뀌어 있다.
- 구조 케이스(전문, 항 dict, 본문+항, 가지번호, 목) 는 갖춰져 M1·M2 회귀는 잡는다. 그러나 실제 키·주석이 빠져 있어 **다음 번 구조 차이를 못 잡는** 원래 문제가 그대로다.
- 조치: 실제 응답의 `조문단위` 원소를 **값 수정 없이** 골라 담는다 (`json.dumps(unit, ensure_ascii=False)` 그대로). 테스트에 "fixture 조문은 원본과 키 집합이 같다" 수준의 자기 검증은 불필요 — 커밋 시 Claude 가 원본과 대조.

### 판정
**조건부 통과 → X1·X2 처리 후 통과.** 둘 다 범위가 작다. R6·R7 은 Phase 3 PR 로 넘겨도 된다.

---

## 8. 최종 재검증 (2026-12-12)

| ID | 판정 | 근거 |
|---|---|---|
| X1 stale provision | ✅ | 기존 버전 분기가 `norm_source_hash` 가 다르면 `ValueError("normalized content changed; reparse required")`. §7 재현 스크립트 재실행 → 예외 발생, 해시 미갱신. 회귀 테스트 `test_normalized_change_does_not_leave_stale_provisions` 추가 |
| X2 fixture 원문 발췌 | 🟡 부분 | `body.json` 4개 조문(제43조 앞 전문, 제26조, 제43조의2, 제110조) 은 실제 응답과 **바이트 수준 일치**. `retirement_body.json` 제21조의2 는 여전히 축약본 (실제 1601자·13키 → 346자·5키) |

`make check`: ruff·mypy 통과, pytest 22 passed.

### Phase 3 PR 로 이월 (차단 아님)
- F1. `retirement_body.json` 을 실제 응답 제21조의2 원소 그대로 교체 (목 경로의 원문 회귀). 목 파싱 자체는 Claude 가 실제 전체 응답으로 누락 0 을 확인함 (§7 M2).
- F2. `body.json` 에 항 없는 조문 1개 원문 추가 (예: 근로기준법 제1조) — 현재 fixture 에 그 분기가 없다.
- R6 미사용 `Repository`, R7 이미지 고정.

### 최종 판정
**Phase 2 통과.**
