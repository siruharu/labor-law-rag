---
phase: 2
topic: 국가법령정보센터 Open API — 실제로 써 보고 알게 된 것
code_range: src/labor_ai/ingest/adapters/lawgokr.py, src/labor_ai/ingest/parser.py, src/labor_ai/ingest/normalizer.py
related: docs/analysis/01_lawgokr_api.md §1.4, docs/review/2026-12-12_phase2_review.md
---

# 국가법령정보센터 Open API — 문서보다 실제 응답을 믿어야 하는 이유

## 1. 기본 개념

국가법령정보센터(law.go.kr) 는 `DRF` 경로로 법령 데이터를 제공한다. 인증은 신청 시 받은 `OC` 값과 **등록된 IP** 의 조합이다.

| 용도 | 엔드포인트 | 핵심 파라미터 |
|---|---|---|
| 시행일 기준 연혁 목록 | `lawSearch.do` | `target=eflaw`, `query=<법령명>`, `type=JSON` |
| 특정 시행 버전 본문 | `lawService.do` | `target=eflaw`, `MST=<법령일련번호>`, `efYd=<시행일자>` |

식별자 세 가지를 구분해야 한다.
- **법령ID** (`001872`): 법 자체. 근로기준법은 개정돼도 그대로.
- **법령일련번호 = MST** (`286771`): 한 번의 공포 단위.
- **시행일자** (`20261210`): 효력이 생기는 날. **버전 키는 (MST, 시행일자)**.

## 2. 왜 이 API 인가

- 공식 출처라 RAG 답변의 근거 URL(`source_url`) 로 제시할 수 있다.
- 과거·현행·시행예정 버전을 모두 받을 수 있다. "기준일 답변"(`as_of`) 이 가능해진다.

## 3. 내부 동작 원리 — PoC 와 리뷰에서 실제로 부딪힌 것

### 3.1 `target` 하나 차이로 버전 조회가 안 된다
`target=law` 에 `efYd` 를 주면 **조용히 무시**하고 항상 같은 본문을 준다. 날짜 4개로 호출한 응답이 바이트까지 같았다. `target=eflaw` 여야 시행일별 본문이 나온다. 오류도 없이 틀린 데이터가 오는 유형이라, 응답의 `기본정보.시행일자` 를 확인하는 PoC 없이는 알 수 없었다.

### 3.2 `efYd` 는 "기준일"이 아니라 "정확한 시행일"
목록에 없는 날짜를 주면 HTML 오류 페이지가 온다. 그래서 "2025-03-01 기준 법" 은 서버에 묻지 않고 **우리가 목록에서 고른다**.
```python
# src/labor_ai/ingest/service.py
eligible = [v for v in versions if v.effective_date <= as_of]
return max(eligible, key=lambda v: v.effective_date)
```

### 3.3 오류가 HTTP 200 으로 온다
실패해도 200 + HTML 이나 `{}` 를 준다. `raise_for_status()` 만으로는 못 잡는다. adapter 는 **본문 모양으로** 판정한다.
```python
# src/labor_ai/ingest/adapters/lawgokr.py (요약)
if not response.content.lstrip().startswith(b"{"): raise ValueError("... not JSON")
if "법령" not in payload: raise ValueError("... has no 법령 root")
```

### 3.4 응답이 요청자의 키를 되돌려준다
목록의 `법령상세링크` 에 `OC=<내 키>` 가 들어 있다. 또 httpx 예외 메시지와 INFO 요청 로그에도 요청 URL 전체가 남는다. Phase 2 1차 구현에서는 이 경로로 키가 `job.error` → API 응답까지 흘러갔다 (리뷰 M4). 막은 방법:
- 저장 URL: 쿼리에서 `OC` 제거 (`redact_oc`).
- 예외: httpx 예외를 잡아 `OC=[REDACTED]` 로 바꾼 메시지로 다시 던짐 (`redact_error`).
- 로그: `httpx`·`httpcore` logger 를 WARNING 으로.

### 3.5 JSON 트리는 XML 을 기계적으로 바꾼 모양
```
조문단위[] → 항 (없음 | dict | list) → 호[] → 목[]
```
- **원소가 하나면 list 가 아니라 dict** 로 온다 → 파서는 항상 list 로 맞춘다 (`_as_list`).
- `조문여부="전문"` 은 조문이 아니라 "제1장 총칙" 같은 장 제목이다.
- **항이 있어도 `조문내용` 에 본문 문장이 있을 수 있다.** 제110조(벌칙)는 "…2년 이하의 징역…에 처한다" 가 `조문내용` 에 있고, 항에는 위반 조항 목록(호)만 있다. 1차 파서는 이 문장을 버렸다 (리뷰 M1). 검색은 되는데 처벌 수위가 빠진 답이 나오는 결함이다.
- 목(`목번호`, `목내용`) 은 근로기준법엔 없고 퇴직급여법에 있다. 1차 파서는 목을 **오류 없이 버렸다** (M2). 그래서 지금은 아는 키 밖의 키가 나오면 `ValueError` 로 멈춘다.

### 3.6 텍스트 정규화는 "공백만"
`unicodedata.normalize("NFKC")` 는 `①`→`1`, `ㆍ`→`ᆞ`, `㎡`→`m2` 로 바꾼다. 법령 원문을 훼손하고, 나중에 인용 검증(발췌가 원문에 있는가)을 깨뜨린다 (M3). 지금은 연속 공백만 한 칸으로 줄인다.

## 4. 기존 백엔드 기술과의 차이

| 보통의 REST API 연동 | 이 API |
|---|---|
| 상태코드로 성공/실패 판정 | **본문 형태**로 판정 (200 + HTML) |
| 잘못된 파라미터 → 400 | 잘못된 조합 → **조용히 다른 데이터** (`target=law`+`efYd`) |
| 스키마 문서 신뢰 | 실제 응답으로 계약 테스트. 단일 원소 dict/list 같은 변환 흔적 대응 |
| API 키는 헤더 | 키가 쿼리스트링 → URL 이 남는 모든 곳(로그·예외·저장 URL) 이 유출 경로 |

## 5. 실제 코드 흐름

```
POST /ingest {"law_name":"근로기준법","as_of":null}
 └ IngestService.run
    ├ LawGoKrAdapter.list_versions   lawSearch.do target=eflaw
    │    법령명 정확 일치 필터 (구 근로기준법 001769 제외), OC 제거한 source_url
    ├ _select_version                현행 또는 max(시행일 ≤ as_of)
    ├ LawGoKrAdapter.fetch           lawService.do target=eflaw MST efYd, 본문 형태 검사
    ├ LawParser.parse                전문 제외, 조문내용 본문 보존, 항·호·목 평탄화, 미지 키 실패
    ├ normalize_law                  공백 정규화, raw/norm SHA-256
    └ _upsert                        document → version(종료일 연결) → provision
```

## 6. 이 Phase 의 교훈 — 테스트가 초록인데 데이터가 틀렸다

1차 구현은 테스트 17개가 모두 통과했다. 하지만 fixture 가 손으로 쓴 작은 예시라서 실제 응답의 까다로운 구조가 없었다. 실제 응답 3건을 파서에 넣고 "원문의 모든 항·호·목 텍스트가 결과에 있는가" 를 세는 검증을 해서야 결함이 보였다. **외부 데이터 파서의 fixture 는 실제 응답을 수정 없이 발췌**해야 하는 이유다.

## 7. 예상 면접 질문

**Q. 외부 공공 API 를 연동하면서 어려웠던 점은?**
A. 문서와 실제 동작이 달랐습니다. 시행일 파라미터가 특정 target 에서만 동작했고, 다른 target 에서는 오류 없이 무시됐습니다. 오류도 HTTP 200 으로 와서, 응답의 시행일자를 확인하는 PoC 와 본문 형태 기반 오류 판정을 넣었습니다.

**Q. API 키가 로그에 남지 않게 어떻게 했나요?**
A. 키가 쿼리스트링에 들어가서 URL 이 남는 곳이 전부 유출 경로였습니다. 저장 URL 에서 파라미터 제거, HTTP 클라이언트 예외 메시지 마스킹, 클라이언트 라이브러리 로그 레벨 상향, 그리고 HTTP 500 을 흉내 낸 테스트로 job 오류 필드에 키가 없음을 검증했습니다.

**Q. 파서가 데이터를 조용히 잃는 것을 어떻게 막았나요?**
A. 두 가지입니다. 알려진 키 집합 밖의 키를 만나면 실패하게 했고, 실제 응답 전체를 넣어 원문의 모든 말단 텍스트가 결과에 들어 있는지 세는 검증을 했습니다. 테스트 통과만으로는 손으로 만든 fixture 의 한계를 못 넘는다는 걸 이번에 겪었습니다.

**Q. 왜 유니코드 정규화(NFKC)를 안 썼나요?**
A. 법령 원문의 `①` 이 `1` 로, 가운뎃점이 다른 문자로 바뀝니다. 근거 원문을 보여주고 인용을 검증하는 시스템이라 원문 문자를 보존하고 공백만 정리했습니다.
