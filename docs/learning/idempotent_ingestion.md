---
phase: 2
topic: 멱등 수집과 내구성 있는 job lifecycle
code_range: src/labor_ai/ingest/service.py, src/labor_ai/api/routes.py, src/labor_ai/main.py (lifespan), migrations/versions/0001_initial.py (ingestion_job)
related: docs/ARCHITECTURE.md §3.1 ingestion_job, §4.2, docs/review/2026-12-12_phase2_review.md
note: plan/03 의 durable_job_lifecycle.md 내용을 이 노트 §3.3~3.5 에 통합
---

# 멱등 수집 — 같은 요청을 몇 번 보내도 결과가 하나

## 1. 기본 개념

- **멱등성(idempotency)**: 같은 작업을 여러 번 실행해도 결과가 한 번 실행한 것과 같다.
- 수집에서 멱등이 깨지는 경로는 세 가지다.
  1. 재시도·재요청으로 **같은 버전이 두 번 저장**된다.
  2. 동시 요청으로 **같은 수집이 두 번 실행**된다.
  3. 프로세스가 죽어 **영원히 "실행 중"인 job** 이 남는다.

## 2. 왜 필요한가

- 법령 수집은 외부 API·파싱·DB 쓰기가 섞인 긴 작업이라 중간 실패가 정상적으로 일어난다. 실패하면 "그냥 다시 보내면 되는" 시스템이어야 한다.
- 중복된 조문은 검색 결과를 중복시키고, 인용 개수와 평가 지표를 왜곡한다.

## 3. 내부 동작 원리

### 3.1 데이터 수준 — 버전 키 + 해시 3분기
같은 `(document, 시행일)` 이 이미 있으면 새로 넣지 않는다. 다시 받은 원문을 해시로 비교한다.

```python
# src/labor_ai/ingest/service.py (요약)
if existing is not None:
    if existing.norm_source_hash != norm_hash:
        raise ValueError("normalized content changed; reparse required")
    existing.raw_source_hash = raw_hash      # 바이트만 다르고 내용 같음 → 허용
    existing.fetched_at = now
    return
```

| raw | norm | 의미 | 동작 |
|---|---|---|---|
| 같음 | 같음 | 완전히 같은 재수집 | `fetched_at` 만 갱신 |
| 다름 | 같음 | 응답 바이트만 바뀜 (메타 필드 등) | 허용, raw hash 갱신 |
| * | 다름 | 내용이 바뀜 **또는 파서가 바뀜** | **명시적 실패** → 삭제 후 재수집 |

두 해시를 따로 두는 이유: raw 만 쓰면 무의미한 바이트 변화에도 실패한다. norm 만 쓰면 원본 변화를 추적할 수 없다.

리뷰에서 잡은 함정 (X1): 재작업 중간 버전은 "norm 이 다르면 해시만 새 값으로 바꾸고 조문은 그대로" 였다. **"해시는 최신, 내용은 구버전"** 인 상태가 되어 해시가 저장 내용을 설명하지 못했다. 멱등 처리에서 "조용히 갱신"은 위험하다. 모르면 실패시키는 게 안전하다.

DB 쪽 안전망: `UNIQUE(document_id, effective_date)`, provision `UNIQUE NULLS NOT DISTINCT (version_id, article_no, paragraph_no)` (Phase 1 R1).

### 3.2 job 수준 — 활성 job 은 하나
```sql
CREATE UNIQUE INDEX uq_ingestion_job_active_idempotency
  ON ingestion_job(idempotency_key)
  WHERE status IN ('pending','running','retrying');
```
- `idempotency_key = sha256("raw_ingest|<법령명>|<as_of>")`.
- **partial unique index**: 활성 상태에만 유일성을 건다. 끝난(`done`/`failed`) job 은 여러 개여도 되므로 나중에 다시 수집할 수 있다.
- 동시 요청 경쟁 처리:
```python
# create_job_with_created (요약)
existing = SELECT ... WHERE key = :k AND status IN (활성)
if existing: return existing, False          # 실행하지 않음
INSERT job
try: commit; return job, True
except IntegrityError:                       # 다른 요청이 한발 먼저 INSERT
    rollback; return (다시 SELECT 한 기존 job), False
```
SELECT 후 INSERT 사이에 다른 요청이 끼어들 수 있다 (check-then-act race). 최종 판정을 **DB 유니크 제약에 맡기고**, 위반이면 이긴 쪽 job 을 돌려준다. route 는 `created=True` 일 때만 실행한다. 리뷰 재현에서 동시 8요청 → 생성·실행 1건.

1차 구현의 결함 (M5): 기존 활성 job 을 돌려받은 뒤 route 가 그 job 을 **다시 실행**했다. 락은 걸었는데 열쇠를 같이 넘겨준 셈이다.

### 3.3 상태 전이
```
pending ─▶ running ─▶ done
              │
              ├─▶ failed ─▶ retrying ─▶ running ...
              └─(lease 만료 + 재시작)─▶ orphaned
```
- `step` 은 `fetch → parse → upsert_doc`, 단계마다 commit 해서 어디까지 갔는지 남긴다.
- 외부 HTTP·파싱은 트랜잭션 밖. DB 쓰기만 짧은 트랜잭션 (ARCHITECTURE §4.2).

### 3.4 lease — "살아 있음"의 증거에 기한을 둔다
`running` 으로 바꿀 때 `lease_until = now + 5분`. 프로세스가 죽으면 상태는 `running` 으로 남지만 lease 는 만료된다. 그래서 "`running` 이면서 lease 만료" = 주인 없는 job.

### 3.5 orphan 복구는 앱 시작 시
```python
# src/labor_ai/main.py (lifespan 요약)
with Session(engine) as session:
    build_service(session, settings).recover_orphans()
# UPDATE ingestion_job SET status='orphaned'
#  WHERE status='running' AND lease_until < now()
```
- 자동으로 다시 실행하지 않고 `orphaned` 로 표시만 한다. 원인을 모른 채 재실행하면 같은 실패를 반복할 수 있다.
- 1차 구현은 함수만 있고 아무도 호출하지 않았다 (M7). "기능이 있다"와 "연결돼 있다"는 다르다. 검증은 앱을 실제로 띄워서 했다 (`TestClient(create_app())` 시작 → `orphaned`).

## 4. 기존 백엔드 기술과의 차이

| 흔한 방식 | 여기서의 선택 | 이유 |
|---|---|---|
| Celery/RQ 같은 작업 큐 | DB 테이블 + BackgroundTask/동기 실행 | 단일 사용자 로컬 MVP, 운영 대상 최소화 (CLAUDE.md §3-4) |
| 분산 락 (Redis) | **partial unique index** | DB 하나로 충분, 트랜잭션과 같은 경계 |
| `Idempotency-Key` 헤더 (결제 API) | 요청 내용에서 key 도출 | 같은 법령·기준일 = 같은 작업이라는 도메인 정의 |
| heartbeat 로 lease 연장 | 고정 5분 lease | MVP. 긴 작업이 생기면 연장 필요 (Phase 3 임베딩에서 재검토) |

## 5. 실제 코드 흐름

```
POST /ingest
 └ create_job_with_created(target)
     ├ 활성 job 있음 → {job_id, status} 반환 (실행 안 함)
     └ 새로 생성 → run()
          running, lease_until=now+5m, step=fetch  [commit]
          list_versions → select → fetch            (트랜잭션 밖)
          step=parse                                 [commit]
          parse → normalize
          step=upsert_doc                            [commit]
          _upsert (해시 3분기, 종료일 연결)
          status=done, lease=NULL                    [commit]
          예외 → rollback, status=failed, error=redact(msg) [commit]

GET /ingest/{id} → {status, step, attempt, counts, error} | 404
앱 시작 → recover_orphans()
```

## 6. 예상 면접 질문

**Q. 같은 수집 요청이 동시에 두 번 오면?**
A. 요청 내용으로 idempotency key 를 만들고, 활성 상태 job 에만 걸리는 partial unique index 로 DB 가 하나만 허용하게 했습니다. 먼저 조회하고 없으면 INSERT 하는데, 그 사이 경쟁은 유니크 위반 예외를 잡아 이긴 쪽 job 을 돌려주는 식으로 처리합니다. 실행은 새로 만든 쪽만 합니다.

**Q. 작업 도중 서버가 죽으면?**
A. job 에 lease 기한이 있어서, 재시작 시 "실행 중인데 lease 가 지난" job 을 orphaned 로 표시합니다. 자동 재실행은 하지 않습니다. 단계별로 commit 해서 어디까지 진행됐는지 남습니다.

**Q. 같은 법령을 다시 수집하면 데이터가 중복되지 않나요?**
A. 버전은 (법령, 시행일) 유니크라 새로 생기지 않습니다. 원문 해시와 정규화 해시를 따로 두고, 정규화 결과가 같으면 수집 시각만 갱신합니다. 정규화 결과가 다르면 조용히 덮지 않고 실패시킵니다. 해시만 바뀌고 내용은 옛것인 상태를 실제로 만들었다가 리뷰에서 잡았기 때문입니다.

**Q. 왜 Celery 같은 큐를 안 썼나요?**
A. 로컬 단일 사용자 MVP 라 운영할 컴포넌트를 늘리지 않았습니다. 필요한 보장(중복 방지, 상태 추적, 장애 복구)은 PostgreSQL 제약과 job 테이블로 충족했습니다. 동시 작업자가 늘면 그때 큐를 검토합니다.
