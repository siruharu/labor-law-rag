---
phase: 11
owner: claude
status: 최종 합격 — 사용자 승인 대기 (2026-12-14)
estimated: 0.5~2일
entry_criteria:
  - Phase 10이 사용자 승인되고 `docs/review/2026-12-14_phase10_codex_review.md`의 최종 판정이 유지된다.
  - 현재 색인·Ollama·DB 평가 환경과 Phase 10의 조건을 Claude가 확인한다.
  - 아래의 질문셋 변경안과 보강 후보 억제 규칙을 사용자가 승인한다.
exit_criteria:
  - `#3` 보강 후보 억제 규칙이 구현·단위 테스트되고, 보강된 조문·탈락 조문·seed 제재 조문으로 인한 억제가 요청별 audit에 구분되어 기록된다. API의 `retrieved`는 조각 목록 계약을 유지하므로 `cross_article_suppressed`를 노출하지 않는다.
  - `q041`에서 제110조 보강 가능성이 유지되고, `q054`의 제44조·제46조 후보가 새 규칙에서 어떻게 처리되는지 문항별 결과로 증명된다.
  - 승인된 `q027`·`q036`·`q048` 질문셋 표현 수정이 dataset hash와 함께 기록되고, 기존 dataset을 덮어쓰지 않는 비교 자료가 남는다.
  - 같은 최종 질문셋과 같은 DB 상태에서 보강 규칙 적용 전 archive 사본 3회와 적용 후 코드 3회를 `eval/run.py --repeats 3`으로 실행하고, 문항별 `repeat_summary`와 q026·q046을 포함한 분포를 평가 산출물에 기록한다.
  - `make check`와 Phase 11에 추가된 관련 테스트가 Claude의 실행 기록에서 통과한다.
  - 구현 노트에 수정 파일, 명령·결과, 원 계획과 다른 결정, 막힌 지점을 기록하고 Codex 리뷰가 가능한 상태로 넘긴다.

재리뷰 결과(2026-12-14): Must-fix 2건 해소, Phase 11 최종 합격·사용자 승인 대기. `cross_article_suppressed`는 audit 전용으로 수용하고, 리뷰 뒤 재측정은 보강 선택이 바뀌지 않았으므로 생략을 수용한다. 롤백 행/HNSW 문제는 fixture 완화 후 테스트 전용 DB·vacuum/reindex 후속 과제로 이관한다.
touches:
  - src/labor_ai/retrieve/pgvector.py
  - src/labor_ai/query/service.py
  - tests/retrieve/test_pgvector.py
  - eval/dataset.jsonl
  - eval/runs/*.json
  - docs/05_implementation/12_phase11.md
  - docs/evaluation/phase11_sanction_candidate_control_*.md
learning_notes:
  - docs/learning/cross_article_candidate_filtering_and_repeat_evaluation.md
---

# Phase 11 — 제재 근거 후보 제어와 반복 평가

## 사전 검토 반영 — 2026-12-14

사용자 승인에 따라 구현을 시작한다. 사전 검토의 결정은 다음과 같다.

- §2의 “상위에 무관한 제재 조문만 있고 정답 제재 조문은 검색되지 않는 처벌 질문” 문항은 추가하지 않는다. 이 유형의 dense 검색 결과를 현재 확인할 수 없고 Ollama를 호출하지 않는 범위이므로, 해당 한계를 구현·평가 문서에 기록한다.
- §3에 따라 q036은 필수 표현만 바꾸지 않고 특정 항목을 묻도록 질문을 변경한다. 법령명 `근로기준법 시행령`은 유지하고 제재 표현은 넣지 않는다.
- q027은 질문을 유지하고 기대 표현을 답변의 핵심인 `30일분 이상의 평균임금` 하나로 정리한다.
- q048은 질문과 법령명 없는 형식을 유지하고 기대 표현을 조문 본문에 있는 수치 `20일`로 정리한다.
- 세 문항의 `gold_citations`와 나머지 문항은 변경하지 않는다.

## 1. 범위

Phase 10의 핵심 효과는 유지하면서, 검색 결과에 질문과 무관한 제재 조문이 함께 들어가는 경로를 좁힌다. 대상은 GitHub 이슈 #3의 `_sanction_chunks()` 후보 선택과 이슈 #5의 생성 실행 간 변동 기록이다. 이슈 #4는 질문셋 소유권이 Codex에 있으므로, 이 계획 승인 후에만 dataset을 수정하고 같은 평가 묶음에서 재측정한다.

현재 증거는 다음 파일에 한정한다.

- `docs/evaluation/phase10_cross_article_evidence_2026-12-14.md` §6: 변경 후 q041에는 제110조가, q054에는 제44조·제46조가 보강 후보로 붙었다.
- `docs/05_implementation/11_phase10.md` §9~§10: q054 후보 과잉은 Should-fix이고 q041은 유지 대상이다.
- `docs/evaluation/phase9_unnamed_statute_baseline_2026-12-14.md` §3~§4: q026·q046 등 생성 결과가 실행마다 달라질 수 있다.
- `eval/run.py`: `--repeats`가 각 문항을 반복 호출하고 `repeat_summary`에 outcome, state, 필수 표현, 인용, 거절 정확도 분포를 별도 기록한다.

### 1.1 run 원자료에서 계산한 후보

DB·Ollama를 호출하지 않고 `eval/runs/20261214T091443Z.json`, `20261214T092039Z.json`, `20261214T092655Z.json`의 `retrieved` 배열을 Python으로 읽어 dense 조문과 `origin=cross_article` 조문을 문항별로 분리했다. 세 파일의 결과는 같았다.

| 문항 | dense 조문(상위 5개, 중복 chunk 포함) | 현재 켬 결과의 보강 조문 | 후보 억제 규칙(상위 seed에 제재 조문이 이미 있으면 해당 질의 보강 금지)을 적용할 때의 계획상 결과 |
|---|---|---|---|
| q022 | 33, 37, 43의2, 36, 107 | 없음 | 없음. 제107조가 seed 안에 있어 이미 제재 조문을 찾은 경우다. |
| q041 | 64, 시행규칙 11, 시행규칙 11, 시행령 36, 시행령 35 | 제110조 | 제110조 유지. 상위 seed에 제재 조문이 없으므로 보강한다. |
| q051 | 28, 31, 5, 시행령 3, 시행규칙 2 | 없음 | 없음. 제28조가 seed 안에 있다. |
| q052 | 31, 다른 법령 39, 11, 근로기준법 116, 퇴직급여법 48 | 없음 | 없음. 제31조가 seed 안에 있다. |
| q053 | 9, 17, 17, 4, 43 | 없음 | 없음. 제43조가 seed 안에 있다. |
| q054 | 33, 23의15, 32, 48, 45 | 제44조·제46조 | 없음. 제48조가 seed 안에 있어 현재의 두 후보를 억제한다. |

이 표는 run에 저장된 조문 목록과 Phase 10 평가 문서의 제재 조문 판정을 결합한 설계 계산이다. run JSON에는 provision 제목이 없으므로, 구현 시에는 조문 번호를 제재 조문으로 추정하지 말고 현재 코드의 `is_sanction_title()`로 같은 version의 제목을 확인해야 한다. 즉 위 표의 q022·q051~q054 억제 판정은 DB fixture와 테스트에서 다시 증명한다.

`context_seed_chunks`를 현재 값보다 더 좁혀 상위 1개만 출발점으로 삼는 대안도 검토했다. run만으로는 q041의 제110조 유지와 q054의 제44조(제33조 출발)는 추정할 수 있지만, q022·q051~q053의 조문 본문 참조 그래프와 제목을 run에 포함하지 않아 정확한 후보 전체를 계산할 수 없다. 따라서 이 대안은 확정 계약으로 채택하지 않고, 별도 DB 조회가 허용되는 후속 실험 후보로 남긴다.

## 2. 제외 항목과 근거

| 항목 | 이번 Phase | 제외 근거 |
|---|---|---|
| 공개 저장소 README 정비 | 뺌 | README 정합성 검토는 코드·환경 사실 확인과 별도 문서 작업이다. 이번 핵심 품질 이슈와 직접 연결되지 않고 0.5~2일 범위를 넓힌다. |
| LICENSE 추가·변경 | 뺌 | 저장소 권리·기여 정책에 대한 사용자 결정과 외부 사실 확인이 필요하다. 이번 계획에서는 라이선스를 단정하지 않는다. |
| GitHub Actions CI | 뺌 | GPU·Ollama·DB 없는 CI 범위와 의존성 캐시·서비스 구성을 별도 설계해야 한다. GitHub Actions 문법은 이번 계획에서 확인하지 않았으므로 구현하지 않는다. |
| 옛 커밋 hash 정리 | 뺌 | 문서 전체의 이력 정합성 정리 작업이며 #3~#5 측정의 exit criterion이 아니다. 대상 목록을 별도 조사한 뒤 독립 Phase로 승인받는다. |
| `이 법 제N조` 해석 변경 | 뺌 | Phase 10 최종 판정이 현재 처리를 수용했고, 새 법령 동일성 규칙을 뒷받침할 실측 근거가 없다. |
| q041 gold 또는 q041 보강 기본값 변경 | 뺌 | Phase 10 최종 판정에서 q041 gold는 제110조 하나, 기본값은 켬으로 유지하도록 확정했다. |

이번 계획은 GitHub Actions 문법이나 라이선스의 외부 사실을 사용하지 않는다. 따라서 공식 문서의 버전·문법·라이선스 조건을 기억으로 단정하지 않으며, 공개 저장소 정비를 다시 범위에 넣을 때 Claude가 해당 공식 문서를 먼저 확인한다.

## 3. 확정 계약

### 3.1 보강 후보 억제

기존 계약을 다음처럼 확장한다.

1. 질문이 제재 trigger이고 설정이 켜져 있으며 `cross_article_max_articles > 0`인 경우에만 보강을 시도한다.
2. dense 결과 중 `context_seed_chunks`개 이내의 결과를 출발 조문으로 삼는다. 동일 조문을 chunk 단위로 중복 출발시키지 않는다.
3. 출발 결과와 같은 `version_id`의 provision만 본다. 제목이 `is_sanction_title(title)`에 맞는 provision만 후보 원천으로 삼고 양벌규정은 기존처럼 제외한다.
4. **새 규칙:** 동일 질문의 dense seed 안에 제목이 제재 조문인 provision이 하나라도 있으면, 그 질문에 대해서는 cross-article 후보를 0개로 확정한다. 이때 dense 결과는 그대로 반환하고, `cross_article_added=0`, `cross_article_dropped=0`으로 기록한다. seed 밖의 제재 조문은 이 판정에 사용하지 않는다.
5. seed 안에 제재 조문이 없으면 기존 참조 추출·동일 version·중복 제거·조문 번호 정렬·최대 2개 상한을 적용한다. q041에서 제110조가 유지되는 것이 필수 관찰 대상이다.
6. 억제된 후보는 context에 넣지 않는다. API와 audit에는 보강 결과를 dense 결과와 구분해 기록하고, 보강 chunk의 similarity/distance는 `null`을 유지한다.

`cross_article_max_articles=0`, 설정 off, 비제재 질문, dense 결과 없음, threshold 탈락은 모두 기존의 보강 미실행 계약을 유지한다. 이 Phase에서 제재 표현 목록이나 threshold 정책은 변경하지 않는다.

### 3.2 질문셋 표현 수정

승인 후 Codex가 다음 세 문항의 `expected_phrases`만 질문 의도와 모델이 자연스럽게 답할 수 있는 짧은 표현으로 고친다. 조문·답변을 임의로 바꾸지 않으며, 변경 전·후 JSON과 SHA-256을 구현 노트/평가 문서에 남긴다.

- q027: 질문의 `1년마다`와 기대 표현의 법문형이 어긋난다. `계속근로기간 1년에 대하여` 대신 질문과 동등한 표현을 확인해 채택한다.
- q036: “기재사항 중 하나”를 묻는데 특정 항목 `임금지급일`만 필수로 요구한다. 질문을 바꾸지 않고, 조문에 실제 존재하는 답변 가능한 짧은 항목 표현을 확인해 채택한다.
- q048: 질문은 휴가 일수를 묻는데 `20일의 휴가`라는 어순만 요구한다. 조문·답변의 의미를 훼손하지 않는 짧은 표현 또는 수치 표현을 확인해 채택한다.

위 구체 문자열은 색인된 조문 본문과 실제 답변을 승인 후 확인한 뒤 확정한다. 현재 계획 단계에서는 기억으로 dataset 값을 확정하지 않는다.

## 4. 구현 순서

1. 승인 직후 현재 dataset을 보존하고, q027·q036·q048 수정안을 조문 원문과 대조해 사용자 승인 범위 안에서 `eval/dataset.jsonl`에 반영한다. 변경 hash와 세 문항 diff를 기록한다.
2. 수정된 최종 dataset으로 보강 규칙 변경 전 archive 사본을 만든다. 이 사본에서 전체 dataset을 `--repeats 3`으로 실행해 새 질문셋 기준선을 확보한다.
3. `pgvector.py`에 seed 제재 조문 존재 여부를 판정하는 작은 내부 함수 또는 동일 책임의 로직을 추가한다. 후보 생성 전에 판정하고, 억제 시 DB 후보 조회와 dropped 집계를 실행하지 않는다.
4. `tests/retrieve/test_pgvector.py`에 다음 fixture를 추가·수정한다: seed 내 제재 조문이면 0개, seed 내 제재 조문이 없으면 q041형 제재 조문 유지, q054형 후보 억제, seed 밖 제재 조문은 억제 판정에 사용하지 않음, off/max=0 경로의 added/dropped 0.
5. 같은 최종 dataset·DB·모델·k 조건에서 변경 후 코드를 `--repeats 3`으로 실행한다. 기존 run을 덮어쓰지 않고 archive 코드·현재 코드 run을 별도 파일로 저장한다.
6. `docs/evaluation/`의 새 문서에 q022·q041·q051~q054 후보와 q026·q046 등 반복 분포를 기록한다. 이후 `docs/05_implementation/12_phase11.md`에 실제 명령과 결과를 남긴다.

## 5. 측정 설계

### 5.1 변경 전·후 사본

변경 전은 현재 HEAD의 `src/`, `eval/run.py`, `pyproject.toml`, lock 파일과 승인 후 최종 dataset을 `git archive`로 묶어 별도 작업 사본에서 실행한다. 변경 후는 Phase 11 구현이 반영된 동일 파일 집합을 같은 방식으로 보관한다. 두 run 모두 같은 DB 색인, 기준일, provider, `k=10`, 모델 tag, prompt/config를 기록한다. 경로에 의존하는 임시 디렉터리나 작업자 로컬 절대 경로는 문서에 쓰지 않는다.

### 5.2 반복 횟수와 순서

- 조건 A: 보강 후보 억제 미적용 archive + 최종 질문셋, 전체 문항 `--repeats 3` 1회.
- 조건 B: 보강 후보 억제 적용 코드 + 같은 최종 질문셋, 전체 문항 `--repeats 3` 1회.
- 각 조건은 문항당 3회이며, 전체 조건은 6회가 아니라 실행 2회(각 문항 3반복)다. `repeat_summary`의 `n=3`을 확인한다.
- 질문셋을 먼저 확정하므로 #4 변경과 #3 변경을 따로 전체 반복하지 않는다. 조건 A/B 양쪽에 같은 최종 dataset hash를 사용한다.
- 전체 지표는 첫 시도 요약으로 보되, 결론은 q022·q041·q051~q054의 dense/cross 후보, q027·q036·q048의 phrase 분포, q026·q046의 outcome/state 분포를 문항별로 우선 보고한다. 반복 결과를 단일 성공률로 포장하지 않는다.

### 5.3 비교 판정

필수 관찰은 q041의 제110조가 조건 B에서 유지되는지, q054의 제44조·제46조가 조건 B에서 억제되는지다. q022·q051~q053은 이미 dense seed에 정답 제재 조문이 있는 fallback 사례로 후보 0을 확인한다. 후보가 달라지면 인용 결과와 `cross_article_count`를 함께 기록하되, 사전 성능 향상 수치를 목표로 선언하지 않는다.

## 6. 위험과 완화

| 위험 | 완화 |
|---|---|
| q041도 seed에 제재 조문이 있다고 잘못 판정해 보강을 잃음 | 제목·version을 실제 fixture로 판정하고 q041을 명시적인 exit criterion으로 둔다. |
| q054 후보 억제가 정답 제재 조문까지 제거함 | q054처럼 seed에 이미 정답 조문이 있는 경우를 “dense 결과는 보존”으로 테스트하고, 후보만 억제한다. |
| 생성 변동 때문에 규칙 효과를 오판함 | `--repeats 3`과 `repeat_summary`를 사용하고, q041/q054 후보 선택과 생성 outcome을 분리 보고한다. |
| dataset hash 변경으로 Phase 10과 직접 비교가 깨짐 | Phase 10 run을 덮어쓰지 않고, Phase 11의 두 조건에 동일한 새 hash를 사용한다. |
| dataset 문구를 기억으로 수정함 | 승인 후 원문·실제 답변 대조 전에는 문자열을 확정하지 않는다. |

## 7. 사용자 승인·결정 필요

1. Phase 11 범위를 `#3 후보 억제 + #4 세 문항 phrase 수정 + #5 반복 분포 측정`으로 승인할지 결정한다.
2. “상위 seed에 제재 조문이 하나라도 있으면 해당 질의의 cross-article 보강을 모두 끈다”는 규칙을 승인한다.
3. q027·q036·q048의 expected phrase를 조문 대조 후 Codex가 확정·수정하는 것을 승인한다. 이 계획 단계에서는 `eval/dataset.jsonl`을 수정하지 않았다.
4. 공개 저장소 정비(README, LICENSE, GitHub Actions CI, 옛 hash)를 다음 Phase로 분리하는 것을 승인한다.

