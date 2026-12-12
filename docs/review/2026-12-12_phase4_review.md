---
type: phase_review
phase: 4
date: 2026-12-12
author: Claude (Architect)
reviewee: Codex (Implementer)
target: docs/05_implementation/04_phase4.md, src/labor_ai/retrieve/pgvector.py, src/labor_ai/core/config.py, tests/retrieve/**, .github/workflows/ci.yml
verdict: 통과 (§6, 2026-12-12) — 재작업 2회. 이월 N1·N2·S1~S3 → Phase 5
---

# Phase 4 리뷰 — 검색

## 1. 재현 검증 (실제 DB·Ollama)

| 항목 | 결과 |
|---|---|
| `make check` | ✅ ruff·mypy(20 files), pytest 35 passed |
| as_of 분리 | ✅ "휴게시간" 2026-12-12 → v140 제54조① (similarity 0.71) 1위 |
| 적격 버전 없음 | ✅ as_of 2020-01-01 → `status=no_eligible_versions`, `eligible_versions=0` |
| similarity = 1 − distance | ✅ |
| 모델 버전 불일치 거부 | ✅ `ModelVersionMismatchError` (코드·테스트) |
| config 정렬 | ✅ `llm_num_ctx=4096`, `context_max_chunks=5` |
| R7b CI 이미지 | ✅ compose 와 같은 digest |
| 실제 질의 "해고 예고" | 1위 제26조 (0.757). 제27조③ 은 검색됐지만 **packing 에서 탈락** (M2) |

## 2. Must-fix

### M1. 운영 검색 경로에 `SET LOCAL enable_seqscan = off` — 세션 전체로 누출
- `Retriever.search()` 가 매 호출 실행. 리뷰 지시는 "**테스트에서** HNSW 를 강제해 k 건 보장을 검증" 이었다.
- 재현: search 후 같은 세션에서 `SHOW enable_seqscan` → `off`. 무관한 `SELECT count(*) FROM provision` 실행 계획도 바뀜. `SET LOCAL` 은 트랜잭션 끝까지 유지되므로 Phase 5 에서 같은 트랜잭션의 audit insert·기타 조회가 모두 영향받는다.
- 또한 소규모 데이터에서 플래너가 고른 **정확 검색**을 근사 검색으로 강제로 바꾸는 것이라 품질 면에서도 이득이 없다.
- 조치: 운영 코드에서 제거. HNSW 강제는 테스트 fixture 에서만 (`SET LOCAL` 을 테스트 트랜잭션 안에서).

### M2. Context packing 이 같은 조문의 다른 항을 버린다
- 중복 키가 `(version_id, article_no)` 라서, 항 단위 청크 중 같은 조문의 두 번째 항부터 탈락.
- 재현 (실제 top-10 → packed 5):
  - "해고 예고" 질의: **제27조③ 탈락** (해고사유 서면통지 시 예고로 간주하는 조항 — 질문과 직결), 제24조④ 탈락.
  - "휴게시간" 질의: 제50조②, 제59조① 탈락.
- 계획의 "중복 chunk 기준" 은 **같은 청크(또는 같은 provision 의 분할 조각)** 를 뜻했다. 항은 서로 다른 근거다.
- 조치: 중복 판정은 `chunk_id` 기준. 같은 provision 의 분할 조각이 여러 개 걸리면 순서대로 이어 붙이는 것은 선택 (Should). 회귀 테스트: 같은 조문 ①·③ 이 둘 다 상위면 둘 다 packed.

### M3. Packing 예산 단위가 틀렸다 — 설계 결함 (Claude 책임)
- `ContextPacker` 는 `chunk.token_count` (BGE 토큰) 로 `llm_num_ctx - reserve - output` 예산을 채운다. 그런데 LLM 은 자기 tokenizer 로 센다.
- 실측: 같은 청크를 qwen3:4b-instruct 는 BGE 대비 **1.06–1.47배** 토큰으로 센다 (`docs/evaluation/bge_m3_ollama_2026-12-12.md §8`). BGE 기준 2560 토큰을 꽉 채우면 LLM 기준으로는 넘칠 수 있다. (정정 2026-12-12: 처음엔 "Ollama 가 잘라서 처리할 수 있다" 고 썼으나 측정 없는 추정이었다. Ollama 0.40.22 는 초과 시 HTTP 400 으로 거부한다 — `docs/evaluation/qwen3_ollama_2026-12-12.md §2`.)
- 원인: ARCHITECTURE §11 의 "모든 토큰 수는 BGE 기준" 규칙. **수정 완료**: LLM 예산은 LLM tokenizer 기준.
- 조치 (Phase 4 범위): `ContextPacker` 가 **LLM 토큰 카운터를 주입**받도록 (`TokenCounter` 프로토콜 재사용). 질문·시스템 프롬프트 토큰도 예산에 포함할 수 있게 인자로 받는다. Phase 4 테스트는 가짜 카운터로, 실제 Qwen tokenizer 연결은 Phase 5 (그때 HF tokenizer revision 고정 또는 다른 방법을 Phase 5 계획에서 결정).

### M4. Phase 3 이월 회귀 테스트 T1·T2 미처리 (두 번째)
- T1 재청킹 재빌드 → 활성 chunk 수·model_version 1종, T2 digest 변경 → `/health` match=false. 테스트 목록에 없음. 이 두 버그는 Phase 3 에서 실제로 발생했다.

## 3. Should / Nit

| ID | 내용 |
|---|---|
| S1 | `eligible_versions > 0` 인데 활성 임베딩이 전혀 없으면 `below_threshold` 로 반환 → 실제로는 **색인 불일치 상태**. 별도 상태(예: `index_inconsistent`) 또는 예외. |
| S2 | `eligible_versions` 는 법령 구분 없이 전체 수. MVP 4개 법령이 들어오면 "근로기준법은 해당 기준일 버전이 없고 최저임금법만 있음" 같은 상황을 구분 못 함. Phase 5 안내 문구 설계 때 재검토. |
| S3 | 모델 전환 첫 LLM 요청이 300 s timeout 을 넘긴 적이 있다 (§8 관찰). Phase 5 계획에 timeout·전환 비용 측정 포함. |

## 4. 재검증 시 Claude 가 확인할 것
1. search 후 같은 세션 `SHOW enable_seqscan` = `on`(기본), HNSW 강제 테스트는 여전히 k 건.
2. "해고 예고" 질의 packed 에 제27조③ 포함.
3. 가짜 LLM 카운터(토큰 ×1.5) 주입 시 예산 초과 없음.
4. T1·T2 테스트 존재·통과.

---

## 5. 재작업 재검증 (2026-12-12, Claude — 실제 DB·Ollama)

| ID | 판정 | 근거 |
|---|---|---|
| M1 플래너 설정 | ✅ | 운영 코드에서 제거 (`grep enable_seqscan src` 0건). 실제 search 후 같은 세션 `SHOW enable_seqscan` = `on`. HNSW 강제는 테스트 트랜잭션 안에서만, 테스트가 전후 `on` 확인 |
| M2 항 탈락 | ✅ | 중복 키 `chunk_id`. "해고 예고" packed = 26, 24③, 27①, **24④**(이전 탈락), 51-2③. 27③ 은 6순위라 `context_max_chunks=5` 상한으로 빠진 것 (중복 판정 아님) |
| M3 예산 단위 | ✅ | `ContextPacker(settings, token_counter)` 주입, 질문·시스템 토큰을 예산에서 차감. BGE×1.5 비관적 카운터로 실제 결과 packing → 691 ≤ 2742, 빡빡한 예산(242·92) 에서도 초과 없음 |
| M4 T1·T2 | ✅ | T1: 옛 chunk 삭제 검증 (`test_index_service`), T2: `test_health_detects_digest_change` |
| `make check` | ✅ | ruff·mypy(20 files), pytest 37 passed |

### 새로 발견 — Phase 5 로 이월
- **N1 (보안). Settings 검증 실패 메시지에 OC 원문 노출.** 잘못된 설정으로 `Settings()` 가 `ValueError` 를 내면 pydantic 이 `input_value={'oc': '<원문>', ...}` 를 메시지에 넣는다 (`SecretStr` 이어도). 앱 시작 실패 로그로 키가 나간다. `model_config` 에 `hide_input_in_errors=True` 를 주면 입력값이 빠짐을 pydantic 2.14.4 에서 확인. 회귀 테스트 포함.
- **N2. 1순위 청크가 예산에 안 들어가면 조용히 건너뛴다.** 빡빡한 예산에서 제26조(1위) 대신 하위 청크가 들어갔다. Phase 5 에서 "최상위 근거 누락" 을 응답 상태나 로그로 드러낼 것.
- S1~S3 (§3) 유지.
- Phase 5 프롬프트에서 청크마다 붙는 라벨·메타데이터(`[[N]]`, 법령명·조문 표기) 토큰도 예산에 포함해야 한다 (현재 packer 는 청크 본문만 센다).

### M5 (Must, 신규). retrieve DB 테스트가 개발 DB 의 실데이터에 의존 — CI 에서 실패
- `test_search_filters_as_of_and_returns_exact_k_under_hnsw`, `test_search_rejects_model_mismatch_and_threshold` 는 개발 DB 에 수집·색인된 근로기준법 v140/v141 (version id **140·141 하드코딩**) 이 있어야 통과한다.
- 재현: 빈 DB 를 새로 만들고 `alembic upgrade head` 후 `DATABASE_URL=<빈 DB> pytest -q` → **2 failed, 35 passed** (`no_eligible_versions == 'ok'`, `no_eligible_versions == 'below_threshold'`). CI 는 정확히 이 조건(빈 DB + 마이그레이션 + pytest)으로 돈다.
- Phase 1 리뷰의 "테스트가 DB 상태에 의존" 문제의 재발.
- 조치: 테스트가 **자기 트랜잭션 안에서** 문서 1개·연속 버전 2개(`[d1, d2)`, `[d2, ∞)`)·버전당 청크 ≥ k+α 개·임베딩·활성 link 를 직접 만든다 (기존 `tests/embedding` fixture 패턴 재사용). version id 하드코딩 금지 — 만든 객체의 id 로 비교. HNSW 강제 테스트는 두 버전 벡터가 서로 가깝게(같은 문장 두 벌 상황 재현) 만들어 필터 후 부족 상황을 실제로 유발할 것.
- 검증 기준: 빈 DB 와 개발 DB 둘 다에서 전체 pytest 통과.

### 판정
**재작업 2차 필요 (M5).** M1~M4 는 해결 확인. N1·N2 는 Phase 5 이월 유지.

---

## 6. 재작업 2차 재검증 (2026-12-12, Claude)

| 항목 | 결과 |
|---|---|
| M5 실데이터 의존 | ✅ `tests/retrieve` 에 140·141 하드코딩 없음. `_seed_retrieval_data()` 가 트랜잭션 안에서 법령 1·연속 버전 2 (`[2026-01-01, 2027-01-01)`, `[2027-01-01, ∞)`)·버전당 청크 12 (k=10 초과)·활성 임베딩 생성. 두 버전 벡터가 **동일** → "같은 문장 두 벌" 상황에서 필터 후 k 건 보장을 HNSW 강제로 검증 |
| 빈 DB (CI 조건 재현) | ✅ 새 DB + `alembic upgrade head` + `pytest -q -rs` → **37 passed, skip 0**. 테스트 후 잔존 행 0 (version·chunk·embedding) |
| 개발 DB | ✅ `make check`: ruff·mypy(20 files)·37 passed. 실데이터 v140 277/277, v141 286/286 활성 유지 |

Nit: fixture 규모(24행)에서는 iterative scan 상한(`max_scan_tuples`)까지 가는 상황은 재현되지 않는다. 데이터가 커지는 Phase 6 측정에서 recall 과 함께 확인.

### 최종 판정
**Phase 4 통과.** 재작업 2회. 이월: N1(보안, Must)·N2·S1~S3 → Phase 5 (`docs/plan/06_phase5_generate.md` 하단).
