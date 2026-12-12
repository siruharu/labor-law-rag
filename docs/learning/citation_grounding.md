---
phase: 5
topic: 인용 검증(citation grounding) — 서버 라벨, 3계층 검증, 거절 상태 설계
commits: Phase 5 (generate/citation.py, query/service.py, api/routes.py)
sources:
  - docs/REQUIREMENTS.md FR-VER-01~03, FR-EMB-05
  - docs/ARCHITECTURE.md §5, §5.1, §7.1
  - docs/review/2026-12-12_phase5_review.md
  - docs/evaluation/qwen3_ollama_2026-12-12.md §6
---

# Citation Grounding — "출처를 달았다" 가 아니라 "출처가 진짜다" 를 서버가 확인

## 1. 기본 개념

LLM 이 "[근로기준법 제26조]" 라고 쓰는 것과, 그 조문이 **실제로 검색된 근거 안에 있고 질문 기준일에 시행 중인 버전** 인 것은 다른 문제다. Grounding 검증은 답변의 인용을 서버가 검색 결과와 대조해 확인하는 단계다.

법률 도메인에서 특히 중요한 이유: 틀린 조문 번호나 폐지된 버전 인용은 "그럴듯한 오답" 이 되고, 사용자는 인용이 붙어 있으면 더 믿는다.

## 2. 왜 서버 라벨 `[[N]]` 인가

| 방식 | 문제 |
|---|---|
| 모델이 법령명·조문을 직접 씀 `[근로기준법 제26조]` | 번호를 지어낼 수 있음. "제26조" 가 어느 버전인지 모름. 표기 변형(제43조의2 / 제43-2조) |
| **서버가 `[[1]]`…`[[5]]` 를 붙여 주고 모델은 번호만 선택** | 번호 → packed 리스트 인덱스 → chunk_id·version_id·source_url 로 기계적으로 역추적 |

두 형식 모두 파싱한다 (FR-VER-03). 자연 인용은 `law_name` + `article_no` 로 packed 안에서 찾는다.

## 3. 내부 동작 — 3계층 검증

```python
# generate/citation.py (요지)
for c in extractor.extract(answer):                       # [[N]] 와 [법령명 제N조(의M)]
    cands = [packed[c.label-1]] if c.label else [x for x in packed if (x.law_name, x.article_no) == (c.law_name, c.article_no)]
    if not cands: chunk_ok = False; continue              # (1) chunk_in_set
    ch = cands[0]
    version_ok &= ch.effective_date <= as_of and (ch.end_date is None or as_of < ch.end_date)   # (2)
text_ok = None                                            # (3) 옵션 — 미구현이면 "미검사"
grounding_ok = chunk_ok and version_ok and (text_ok is None or text_ok)
```

1. **chunk_in_set** — 인용이 **LLM 에 실제로 보낸 청크(packed)** 안에 있는가. retrieved 전체가 아니라 packed 기준이라는 점이 중요하다: 검색됐지만 예산 때문에 프롬프트에 못 들어간 청크를 인용했다면 모델이 본 적 없는 근거다.
2. **version_asof_ok** — 그 청크의 버전이 `시행일 ≤ as_of < 종료일` 인가. 검색 SQL 이 이미 필터하므로 지금은 항상 참이지만, 검색 경로가 바뀌어도 깨지지 않게 하는 방어선이다.
3. **text_matches** (옵션) — 답변의 인용 발췌가 원문의 부분 문자열인가.

### 리뷰에서 나온 실수: "검사하지 않은 것을 통과로 기록"
1차 구현의 3계층은 `text_ok = bool(chunk.text)` 였다 — 청크가 비어 있지만 않으면 참. 항상 통과하는 검사를 "3계층 모두 통과" 라고 기록한 것이다 (리뷰 M2). 재작업 후 `None` = 미검사로 두고 grounding 계산에서 뺐다.

**검증 결과에는 세 값이 필요하다: 통과 / 실패 / 검사 안 함.** bool 하나로는 세 번째를 표현할 수 없다.

## 4. 실패 시 흐름 — 1회 재생성 후 안전 응답

```
generate → verify ── ok ─────────────▶ state=ok, 답변+인용
              └─ fail → 재생성 1회 → verify ── ok ─▶ state=ok
                                         └─ fail ─▶ state=grounding_failed, 고정 안전 문구, citations=[]
```
- 무한 재시도하지 않는다 (지연·비용 상한).
- 실패 답변 원문은 사용자에게 보내지 않고 audit 에만 남는다.

## 5. 거절·오류 상태 — "답이 없다" 의 이유를 구분

| 상태 | HTTP | 의미 | 사용자가 읽어야 할 것 |
|---|---|---|---|
| `ok` | 200 | 검증된 인용 있는 답 | 답 + 출처 |
| `no_match` | 200 | 검색은 됐으나 관련 근거 없음 (임계치 미달) | "자료에서 확인되지 않습니다" |
| `out_of_coverage` | 200 | 그 기준일에 수집된 버전 자체가 없음 | "해당 기준일 버전이 수집돼 있지 않습니다" — **"규정 없음" 이 아님** |
| `grounding_failed` | 200 | 답은 생성됐으나 인용 검증 실패 | 안전 문구 |
| `llm_unavailable` | 503 | Ollama 장애 | 나중에 재시도 |
| `index_model_mismatch` | 503 | 질의 임베더 ≠ 색인 모델 (FR-EMB-05) | 운영자 조치 필요 |
| `context_overflow` | 500 | packing 버그 | 운영자 조치 필요 |
| `provider_not_allowed` | 403 | 외부 LLM 미허용 | 설정 확인 |

1차 구현은 `out_of_coverage` 를 `no_match` 로 합쳤다 (리뷰 M5). as_of 2020-01-01 질문에 "근거를 찾지 못했습니다" 라고 답하면 사용자는 "법에 그런 규정이 없다" 로 읽는다. 실제로는 2020년 버전을 수집하지 않았을 뿐이다.

## 6. 남은 구멍 — "모른다" 도 인용을 달고 ok 로 나간다

"최저임금은 얼마인가요?" (최저임금법 미수집) → 모델은 "참고 자료에 명시되어 있지 않습니다 … 답변을 제공할 수 없습니다" 라고 정직하게 답했지만, 그 문장 안에 `[[1]]`~`[[5]]` 를 언급해서 **인용 검증을 통과** 했고 `state=ok`, 인용 제2조·제95조가 붙었다 (리뷰 §5).

교훈: 인용 검증은 "인용이 진짜 근거를 가리키는가" 만 본다. **"그 근거가 주장을 뒷받침하는가"** 는 보지 않는다. 해결 방향 (Phase 6 이월):
- 거절은 고정 문구로 하게 하고 서버가 감지해 `no_match` 로 매핑.
- 장기적으로는 주장–근거 함의(entailment) 검사가 필요하지만 MVP 범위 밖.

## 7. 기존 백엔드 기술과의 차이

일반 API 는 "응답 생성 성공 = 200" 이다. LLM 응답은 **형식적으로 성공해도 내용이 틀릴 수 있다.** 그래서:
- 출력 검증을 입력 검증만큼 중요하게 다룬다 (응답 후처리 = 별도 계층).
- 실패 상태가 많아진다 — 인프라 실패(503)와 **내용 실패**(200 + `grounding_failed`)를 구분.
- 감사 로그(`answer_audit`)에 질문·검색 결과(distance)·인용·prompt_hash·두 모델 버전을 남겨 나중에 "왜 이렇게 답했나" 를 재현한다.

## 8. 예상 면접 질문

**Q1. RAG 에서 환각 인용을 어떻게 막나?**
모델에게 조문 번호를 쓰게 하지 않고 서버가 붙인 라벨 `[[N]]` 을 고르게 한다. 답변 후 서버가 라벨을 실제로 프롬프트에 넣은 청크로 되돌려 존재 여부와 시행일 구간을 검증하고, 실패하면 1회 재생성 후 안전 응답으로 바꾼다.

**Q2. 왜 retrieved 가 아니라 packed 기준으로 검증하나?**
모델은 packed 만 봤다. 검색됐지만 예산 때문에 빠진 청크를 인용했다면 모델이 본 적 없는 근거를 지어낸 것이다.

**Q3. 인용 검증을 통과하면 답이 맞는 건가?**
아니다. 인용이 실제 근거를 가리킨다는 것만 보장한다. 실제로 "자료에 없다" 는 답이 라벨을 언급해 통과한 사례가 있었다. 주장–근거 일치는 별도 문제이고, 골든셋 평가(Phase 6)로 측정한다.

**Q4. 검색 결과가 없을 때 응답을 왜 여러 개로 나누나?**
"수집 범위 밖" 과 "관련 규정 없음" 은 사용자에게 정반대 의미다. 같은 문구로 답하면 "법에 규정이 없다" 는 잘못된 법률 정보를 주게 된다.
