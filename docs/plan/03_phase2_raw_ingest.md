---
phase: 2
owner: codex
status: completed        # 2026-12-12 리뷰 통과 (docs/review/2026-12-12_phase2_review.md §8). 이월 F1·F2·R6·R7 → Phase 3
estimated: 1.5~2d
entry_criteria:
  - Phase 1 exit_criteria 전부 충족
  - MF-02 PoC 통과:
      a. ✅ `OC` 발급 + 등록 IP 확인 완료 (2026-12-12)
      b. ✅ 목록 API 파라미터·응답 스키마 확정 (`docs/analysis/01_lawgokr_api.md §1.4.1`)
      c. ✅ 본문 API 파라미터 확정 — `MST + efYd` (시행일 지정) 응답에 자동 노출됨 (§1.4.2)
      d. ✅ 본문 JSON 응답 트리 스키마 확인 (조문·항·호 확정, 목은 근로기준법에 없어 미확인) — `§1.4.4` (2026-12-12)
      e. ✅ 과거 버전 실반환 확인 — 단 `target=eflaw` 에서만. `target=law` 는 efYd 무시 — `§1.4.2~1.4.3` (2026-12-12)
      f. ✅ d·e 결과 `docs/analysis/01_lawgokr_api.md` 반영 완료 → 2026-12-12 사용자 승인
exit_criteria:
  - `POST /ingest {"law_name":"근로기준법","as_of":"YYYY-MM-DD"?}` 로 DB 에 `legal_document`, `document_version`, `provision` 생성
  - 동일 요청 재실행 시 raw_source_hash 로 중복 없음 (idempotent)
  - job 상태 전이가 `pending → running → done` + 실패시 `failed → retrying` 동작
  - 프로세스 재시작 후 `status=running, lease_until<now()` 가 `orphaned` 로 복구됨
  - raw XML/JSON 응답 샘플이 `tests/fixtures/lawgokr/` 에 커밋되어 parser contract test 가 **항상** 실행됨 (OC 없어도)
  - fixture·`source_url`·로그 어디에도 OC 값이 남지 않음 (목록 응답의 `법령상세링크` 에 OC 포함 — 커밋 전 치환 + 테스트로 검증)
  - 같은 MST 의 두 시행일 버전(예: 286771 의 20261210·20270610) 이 별개 `document_version` 으로 저장되고 종료일이 다음 시행일로 채워짐
  - 실 API 통합 테스트는 `OC` 유무로 gate (gracefully skip, Codex §3.9)
touches:
  - src/labor_ai/ingest/**  (service, adapters/lawgokr.py, parser.py, normalizer.py)
  - src/labor_ai/api/routes.py (append /ingest, /ingest/{id})
  - tests/ingest/**
  - tests/fixtures/lawgokr/**
  - docs/analysis/01_lawgokr_api.md (PoC 결과 갱신)
learning_notes:
  - docs/learning/korean_law_api.md
  - docs/learning/idempotent_ingestion.md
  - docs/learning/durable_job_lifecycle.md
---

# Phase 2 — Raw Ingest (원문·조문 저장)

## 목적
공식 API 에서 법령을 멱등적으로 받아 `document_version` + `provision` 까지만 저장한다. 색인(chunk/embedding) 은 Phase 3 의 책임 (MF-09).

## 산출물
- `LawGoKrAdapter` — `lawSearch.do?target=eflaw` (연혁 목록) + `lawService.do?target=eflaw&MST&efYd` (본문). as_of → 시행일자 해석은 로컬. 오류는 HTTP 200 + HTML/`{}` 로 오므로 본문 형태로 판정 (`analysis/01 §1.4.3`).
- `LawParser` — JSON → `provision` 트리 (조문·항·호·목). `조문여부='전문'`(장·절 제목) 은 조문 아님, `항` dict|list 정규화, `조문가지번호` → `"43-2"` (`analysis/01 §1.4.4`).
- `Normalizer` — 원문 문자 보존 + 공백만 정규화 (`\s+`→한 칸, strip). **NFKC 등 호환 정규화 금지** — `①`→`1`, `ㆍ`→`ᆞ`, `㎡`→`m2` 로 법령 문자가 바뀌어 인용 검증(발췌 ⊂ chunk.text)과 법령명 일치가 깨진다 (Phase 2 리뷰 M3). 해시 계산 (raw hash 와 normalized hash 를 각각 계산).
- `IngestService` — job lifecycle (fetch → parse → upsert) 단계별 커밋, lease/heartbeat.
- `POST /ingest` + `GET /ingest/{job_id}`.
- 샘플 응답 기반 contract test + idempotency test + concurrent-job 차단 test + orphan recovery test.

## 관련 요구사항
FR-ING-01 ~ FR-ING-08, FR-API-03, FR-API-04, NFR-REL-03, NFR-SRC-01.

## 리스크
- ~~MF-02 PoC 미통과 시 축소 모드~~ → 2026-12-12 통과, 해당 없음.
- `목` 필드명 미확인 — 다른 법령 fixture 수집 시 확정, 그 전까지 파서는 알 수 없는 하위 키를 **조용히 버리지 말고 실패**시킨다.
- 응답 스키마가 fixture 가정과 다를 수 있음 → parser contract test 를 **실제 응답 1 건** 수집 즉시 fixture 로 커밋.

## Phase 1 이월 항목 (같은 PR 에 포함)
출처: `docs/review/2026-12-12_phase1_review.md` §3, §7.
- N1. `models.py` provision `UniqueConstraint` 에 `postgresql_nulls_not_distinct=True` — 마이그레이션 0002 와 일치시킴.
- N2. 개발 DB 의 Phase 1 테스트 잔여 행 정리 (실데이터 수집 전).
- R4. `ck_version_end_after_effective` → `end_date > effective_date` (새 마이그레이션). Phase 2 의 종료일 산출 로직과 직결.
- R5. 음성 테스트: model_version 불일치 trigger, 활성 job idempotency 중복 차단, `done` 이후 재생성 허용.
- R6. 미사용 `Repository` 추상화 — Phase 2 에서 실제로 쓰면 유지, 아니면 제거.
- R7. compose·CI 의 `pgvector/pgvector:pg16` 이미지를 버전 고정 태그 또는 digest 로.

## 구현 시 필수 참조
- `docs/analysis/01_lawgokr_api.md §1.4.2~1.4.4` — `target=eflaw` 목록/본문, efYd 정확 일치, 오류 판정, JSON 트리, OC 노출.
- `docs/ARCHITECTURE.md §3.1, §4.2` — `mst` 컬럼, 종료일 = 다음 시행일 (직전 종료일 갱신 → 새 버전 insert 순서).
- OC 는 Settings 의 `OC` 로 읽는다. 사용자 `.env` 도 `OC=` 로 정리됨 (2026-12-12).
