---
type: analysis
topic: 순수 Python RAG 패턴 (No LangChain)
created: 2026-12-12
status: draft
---

# 04. 순수 Python RAG 구현 패턴

> **핵심 질문** — LangChain/LangGraph/LlamaIndex 없이, stdlib + FastAPI + SQLAlchemy + httpx + numpy 만으로 조문 단위 RAG 를 재현 가능하게 구현하려면 무엇을 선택하고 무엇을 뺄 것인가.

## 1. 청킹 — 조문 단위

### 1.1 왜 조문 단위인가
한국 법령은 `제N조 → 제N조의M → 항(①②③) → 호(1·2·3) → 목(가·나·다)` 의 **명시적 트리 구조**를 갖는다. 사용자 질의도 "근로기준법 제60조 연차휴가 일수"처럼 조문 단위로 들어온다. **청크·질의·인용이 같은 단위로 정렬**되어야 citation precision 이 자연스럽게 올라간다.

임의 길이 슬라이딩 윈도우(예: 512 토큰, overlap 64)는 조문 중간을 끊어 문맥을 손상시키고, 조문 번호 역추적을 어렵게 한다. **MVP 는 조문을 자연 경계로 사용**한다.

### 1.2 긴 조문의 서브 분할
- BGE-M3 는 **최대 8192 토큰**을 수용하므로 대부분 조문은 그대로 임베딩 가능.
- 조문 본문이 과도하게 길면(실측값으로 임계치 결정, 초안 1,200 한국어 토큰) **항(項) 단위로 분할**한다.
- 분할 시 각 서브청크 앞에 **부모 조문 헤더(`제N조(제목)`)를 재삽입**해 문맥을 복원한다 (context prefix 패턴).
- 단일 청크 크기 상한: `top-k × chunk_token ≤ LLM context budget − (system prompt + question + answer margin)`.
    - 4B LLM + `num_ctx=8192` 기준, `top-k=5 × 1,200 ≈ 6,000` → 여유 2,000. 합리적.

### 1.3 청크 메타데이터 (필수)

| 필드 | 이유 |
|---|---|
| `law_id` | 원문 조회 URL 구성, 중복 제거 |
| `law_name_kr` | 사용자에게 보여줄 인용 표시 |
| `article_no` | 예: `"60"`, `"60-2"` — 인용·필터 키 |
| `paragraph_no` | 항 단위 서브청크일 때 사용 |
| `시행일`, `공포일` | 버전 선택과 "미래 시행 법령" 거절 규칙 |
| `소관부처` | 필터·분석용 |
| `source_hash` | 재색인 idempotency |

## 2. 검색 (Retrieval)

### 2.1 Vector-only vs Hybrid
- **MVP 는 dense vector top-k=10** 로 시작.
- BGE-M3 는 다국어 dense 성능이 공식 모델 카드상 강하다고 주장되나, **MVP 는 수치를 주장하지 않고 골든셋으로 측정**한다.
- `retrieval@10 < 0.85` 로 측정될 때에만 BM25 하이브리드(+ RRF) 를 도입. Phase 2 후보.

### 2.2 MMR / 재랭커
- MMR — **MVP 제외.** 조문은 subject 가 서로 구별되므로 다양성 부족 문제가 적다.
- Cross-encoder 재랭커 — **MVP 제외.** 지연·메모리 비용 vs 품질 이득이 측정 전까지 불명.

### 2.3 Query preprocessing
- **MVP 는 질의를 그대로 임베딩.** 가장 단순·저렴·재현 가능.
- HyDE / LLM 쿼리 재작성은 Phase 2 이후 A/B.

### 2.4 기준일 필터
Codex Review 4.7 반영. **검색 전에 메타데이터 WHERE 로 필터링**한다.

```sql
SELECT ... FROM chunk c JOIN document_version v ON c.version_id = v.id
WHERE v.시행일 <= :as_of
  AND (v.종료일 IS NULL OR v.종료일 > :as_of)
ORDER BY c.embedding <=> :query_vec
LIMIT :k;
```

기본 `as_of = CURRENT_DATE`. 사용자가 명시하면 override.

## 3. 컨텍스트 패킹 + 프롬프트

### 3.1 포맷 (4B LLM 친화, 짧고 구조적)
```
<context>
[1] 근로기준법 제60조 (연차 유급휴가)   [시행 2026-xx-xx]
    ① 사용자는 1년간 80퍼센트 이상 출근한 근로자에게 ...
[2] 근로기준법 제60조의2 (연차휴가의 사용촉진)
    ...
</context>
<question>입사 6개월 차 연차는 며칠인가?</question>
```
- `[N]` 라벨을 인용 키로 재사용 → 모델 출력이 짧은 `[1]` 참조만 해도 서버에서 법령명+조문+시행일로 복원 가능.
- 각 조문 앞에 **시행일 각괄호**를 붙여 모델이 버전을 식별할 수 있게 한다.

### 3.2 인용 강제 system prompt (초안)
```
당신은 한국 노동법 전문가다. 아래 <context> 만 근거로 답하라.
1. 모든 주장은 반드시 [법령명 제N조] 형식으로 인용하라.
2. <context> 에 근거가 없으면 "제공된 자료에서 확인되지 않습니다" 라고 답하라.
3. 추측하지 말고, 조문 번호를 지어내지 마라.
4. 이 답변은 법률 자문이 아니며, 실무 적용 시 노무사·공식 해석례를 확인해야 한다.
```

### 3.3 Grounding 사후 검증 (정규식)
- 답변에서 `\[([^\]]+?)\s*제(\d+(?:조의\d+)?)조\]` 로 모든 인용을 추출.
- retrieved context 의 `(law_name, article_no)` 집합과 교집합 계산.
- **교집합 밖 인용 = hallucinated citation** → 경고 플래그 또는 재생성.
- Codex Review 4.6 "답변 후 인용된 조문이 실제 검색 결과와 일치하는지 자동 검증" 요구에 대응.

### 3.4 거절 규칙
- retrieval top-k 유사도 점수 상한이 임계치 미만 → "제공된 자료에서 확인되지 않습니다."
- 같은 질의에 **미래 시행 법령**과 현행 법령이 섞여 검색되면 → 기준일 필터로 강제 제거(2.4).

## 4. 평가 (Minimal, 라이브러리 의존 없이)

### 4.1 Golden JSONL (30 문항 초안)
```json
{
  "id": "LAB-001",
  "q": "연차휴가 산정 기준은?",
  "as_of": "2026-01-01",
  "gold_citations": [["근로기준법", "60"]],
  "expected_phrases": ["80퍼센트 이상 출근"],
  "must_refuse": false
}
```
- `must_refuse=true` 로 "자료 밖 질문" 거절 시나리오도 섞는다.
- git 에 커밋 → 회귀 추적.

### 4.2 지표 (numpy + regex, 라이브러리 없이)

| 지표 | 정의 |
|---|---|
| `retrieval@k` | `gold_citations ⊆ top-k` 비율 |
| `citation_precision` | 답변 인용 중 gold 집합에 포함된 비율 |
| `citation_recall` | gold 인용 중 답변에 등장한 비율 |
| `expected_phrase_hit` | normalize 후 substring 검사 |
| `refusal_accuracy` | `must_refuse` 시나리오에서 실제 거절했는가 |

### 4.3 LLM-as-judge (옵션)
- RAGAS 4 지표(faithfulness, answer_relevancy, context_precision, context_recall) 는 **라이브러리 없이 Claude API 로 재현 가능**. MVP 는 **faithfulness** 만 샘플링 적용.
- Phase 2 이후 비용·가치 측정 후 확대.

## 5. MVP 포함 / 제외 요약

| 항목 | MVP 포함 | MVP 제외 (Phase 2+) | 비고 |
|---|---|---|---|
| 조문 단위 청킹 | ✅ | | 기본 전략 |
| 긴 조문 → 항 분할 + header prefix | ✅ | | 임계치 1,200 토큰(초안) |
| 메타데이터(법령ID/시행일/공포일/부처/해시) | ✅ | | 버전 관리 필수 |
| dense top-k=10 | ✅ | | 가장 단순한 시작 |
| 기준일 필터 (`시행일 ≤ as_of < 종료일`) | ✅ | | Codex Review 4.7 |
| BM25 하이브리드 | | ⏸️ | retrieval@10 < 0.85 일 때 도입 |
| MMR 다양성 | | ⏸️ | 조문 중복 적음 |
| Cross-encoder 재랭커 | | ⏸️ | 지연·메모리 비용 |
| LLM 쿼리 재작성 / HyDE | | ⏸️ | A/B 기반 결정 |
| 구조화 XML + `[N]` 라벨 | ✅ | | 4B 친화 |
| 인용 강제 system prompt + 거절절 | ✅ | | 1차 hallucination 방어 |
| 정규식 citation grounding | ✅ | | 20 LOC 수준 |
| Golden JSONL 30 문항 | ✅ | | 반나절 작성 |
| retrieval@k / citation p·r / phrase / refusal | ✅ | | numpy 만으로 가능 |
| RAGAS 라이브러리 | | ⏸️ | 자체 구현 |
| Haiku faithfulness 샘플링 | △ | | 10% 샘플링, 선택적 |

**결론**: MVP = `조문 청킹 → 메타데이터 필터 + pgvector top-k → 구조화 프롬프트 → 정규식 citation check → JSONL 평가`. 각 단계 ≤100 LOC, 전체 ~500 LOC 수준의 순수 Python 구현을 목표.

## 6. 출처

- pgvector README 예제 (SQL 패턴)
- Anthropic Cookbook — Contextual Retrieval (context prefix 아이디어)
- 국가법령정보센터 법령 구조 (조·항·호·목)
- RAGAS 논문 (Es et al. 2023, 지표 정의)
