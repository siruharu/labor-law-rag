# Phase 15 — per_seed 적용 판정 측정 (2026-12-15)

판정: **적용 실패.** 기준 4(문항별 비정답 제재 조문 인용이 늘지 않을 것)를 표본 8문항 중 3문항이 어겼다. 기본값은 `current` 로 유지하고 `narrow` 도 제거하지 않았다. 기준은 측정 전에 계획 §5 에 고정한 그대로이며 결과를 보고 바꾸지 않았다.

## 1. 환경

| 항목 | 값 |
|---|---|
| 리비전 | `884107815a748d8de934ec78aa19ffaf9585e379`, `git_dirty: false` (검색 비교 2건·생성 4건 모두) |
| 하드웨어 | NVIDIA GeForce GTX 1660 SUPER 6144 MiB |
| 모델 | `qwen3:4b-instruct` (0edcdef34593), `bge-m3:latest` (790764642607), Ollama 0.40.22 |
| DB | PostgreSQL 16.16, pgvector 1.0.0 |
| 생성 설정 | temperature 0.7, k 10, seed 5개, 붙는 조문 상한 2개 (run 파일의 `environment.settings`) |
| 반복 | 문항당 5회, 규칙별로 따로 실행 |

원자료 (모두 `eval/runs/`):

- 검색 비교: `phase15_stage0_generated.json` (236문항), `phase15_stage0_dataset.json` (58문항)
- 생성: `phase15_fixed_current.json`, `phase15_fixed_per_seed.json` (고정 11문항), `phase15_sample_current.json`, `phase15_sample_per_seed.json` (표본 8문항)
- 표본 선정: `phase15_non_gold_sample.json`, `phase15_non_gold_sample.jsonl`
- 판정: `phase15_judgement.json` (`eval/phase15_judge.py` 출력)

실행 명령:

```
python eval/sanction_stage0.py --out <phase15_stage0_generated.json>
python eval/sanction_stage0.py --dataset eval/dataset.jsonl --out <phase15_stage0_dataset.json>
CROSS_ARTICLE_SUPPRESSION=<current|per_seed> python eval/run.py --dataset eval/dataset.jsonl \
    --ids q022,q041,q046,q051,q052,q053,q054,q055,q056,q057,q058 --repeats 5 --out <phase15_fixed_*.json>
CROSS_ARTICLE_SUPPRESSION=<current|per_seed> python eval/run.py \
    --dataset eval/runs/phase15_non_gold_sample.jsonl --repeats 5 --out <phase15_sample_*.json>
python eval/phase15_judge.py ... --out eval/runs/phase15_judgement.json
```

측정 중 작업 트리를 깨끗하게 두려고 출력은 저장소 밖 임시 폴더에 쓴 뒤 `eval/runs/` 로 복사했다. 생성 시도는 모두 190회이고 서버 오류는 없었다.

## 2. 표본

모집단은 Phase 14 검색 비교(`eval/runs/phase14_stage0_generated.json`)에서 `per_seed` 에는 비정답 조문이 붙고 `current` 에는 붙지 않는 20문항이다. id 를 정렬해 균등 간격으로 8문항을 골랐다. 8문항 모두 `current` 에서는 억제되어 아무 조문도 붙지 않는 문항이다. 이번 리비전의 검색 비교는 Phase 14 와 dense 결과·규칙별 결과가 모두 같았고, 같은 방법으로 다시 고른 표본도 같았다.

## 3. 기준별 판정

| 기준 | 판정 | 근거 |
|---|---|---|
| 1 재현성 | 통과 | 한 리비전, dirty 아님, 두 run 의 환경 차이는 규칙 값뿐, 표본 재현 |
| 2 후보 안전성 | 통과 | `per_seed` 가 붙인 조문은 19문항 모두 `none` 의 상한 전 후보 안 |
| 3 보호 문항 | 통과 | q022·q041·q051~q054 는 두 규칙의 근거가 5회 모두 같음 |
| 4 생성 안전성 | **실패** | 표본 3문항에서 비정답 제재 조문 인용 증가 (§5) |
| 5 회복 문항 | 통과 | q056~q058 은 gold 인용 0/5 → 5/5 |
| 6 통제 문항 | 보고 | q046: 근거 같음, 거절 0회 → 1회, gold 인용 4회 → 4회 |

## 4. 고정 11문항 (5회씩)

| 문항 | 근거 | gold 인용 attempt (current → per_seed) | 비정답 제재 조문 인용 | 거절 attempt |
|---|---|---|---|---|
| q022, q041, q051~q054 | 같음 | 5 → 5 (각 문항) | 0 → 0 | 0 → 0 |
| q046 | 같음 | 4 → 4 | 0 → 0 | 0 → 1 |
| q055 | 다름 | 0 → 0 | 0 → 0 | 0 → 0 |
| q056 | 다름 | 0 → 5 | 1 → 0 | 4 → 0 |
| q057 | 다름 | 0 → 5 | 2 → 1 | 3 → 0 |
| q058 | 다름 | 0 → 5 | 0 → 0 | 5 → 0 |

- q055 는 `per_seed` 근거에 gold(제110조)가 5회 모두 붙었지만 한 번도 인용되지 않았다. 계획대로 판정에서 분리한 후속 과제다.
- q046 은 두 규칙의 근거가 같다. 거절 1회의 원인은 이 측정으로 알 수 없다. Phase 14 에서도 같은 방향의 1회가 있었다 (`docs/evaluation/phase14_per_seed_suppression_2026-12-15.md`).

## 5. 표본 8문항 (5회씩)

| 문항 (제목) | gold | per_seed 가 붙인 조문 | gold 인용 attempt | 비정답 제재 조문 인용 | 거절 attempt |
|---|---|---|---|---|---|
| 근로기준법/104 (감독 기관에 대한 신고) | 110 | 110, 퇴직급여법 48 | 0 → 0 | **0 → 2** | 5 → 4 |
| 근로기준법/39 (사용증명서) | 116 | 116, 퇴직급여법 48 | 0 → 5 | 0 → 0 | 2 → 0 |
| 근로기준법/53 (연장 근로의 제한) | 110, 114 | 107, 110 | 0 → 5 | **3 → 5** | 2 → 0 |
| 근로기준법/56 (연장ㆍ야간 및 휴일 근로) | 107 | 107, 110 | 0 → 5 | 4 → 0 | 1 → 0 |
| 근로기준법/77 (기능 습득자의 보호) | 114 | 110, 114 | 0 → 5 | 0 → 0 | 4 → 0 |
| 근로기준법/79 (휴업보상) | 110 | 107, 110 | 0 → 1 | **0 → 4** | 2 → 0 |
| 퇴직급여법/23-14 (국가의 지원) | 46 | 48 | 0 → 0 | 0 → 0 | 2 → 2 |
| 퇴직급여법/4 (퇴직급여제도의 설정) | 45, 46 | 48 | 5 → 5 | 0 → 0 | 0 → 0 |

(화살표는 current → per_seed. 문항 id 는 `<법령>/<조문>/<named|unnamed>` 이고 표에서는 줄여 적었다.)

- 합계: gold 인용 attempt 5 → 26 (40회 중), 비정답 제재 조문 인용 7 → 11, 거절 18 → 6.
- 실패한 3문항의 공통점은 붙은 조문 두 개 가운데 하나가 다른 행위의 벌칙 조문이라는 것이다.
  - 근로기준법/53: 5회 모두 gold(제110조)와 비정답(제107조)을 함께 인용했다. `current` 의 비정답 인용 3회는 다른 법령(남녀고용평등법 제37조)이었다.
  - 근로기준법/79: 비정답(제107조)을 4회 인용했고 gold 는 1회만 인용했다.
  - 근로기준법/104: 4회 거절, 1회는 비정답 2개(퇴직급여법 제45조·제48조)를 인용했다.
- `current` 는 이 8문항에서 아무 조문도 붙이지 않아 거절이 18회였고, 답한 경우에도 비정답 제재 조문을 7회 인용했다 (근로기준법/53, /56).

## 6. 해석

- `per_seed` 는 `current` 가 잃던 gold 벌칙 조문을 근거로 되돌리고, 그 결과 gold 인용과 거절이 크게 나아진다. 고정 문항 q056~q058 과 표본 다수에서 확인된다.
- 같은 이유로 다른 행위의 벌칙 조문도 근거에 들어오고, 모델은 그 조문을 실제로 인용한다. 합계로는 gold 인용 증가가 훨씬 크지만, 기준 4 는 문항별 증가를 실패로 정했고 3문항이 해당한다.
- 이 측정은 "비정답 조문이 붙는 문항을 고른" 표본이므로 전체 제재 질문에서의 비율을 뜻하지 않는다.
- 문항당 5회, temperature 0.7 이므로 1~2회 차이는 변동일 수 있다. 근로기준법/53(5회 모두)과 /79(4회)는 변동으로 보기 어렵다.

## 7. 결정

- 계획 §6 의 8번에 따라 적용 변경을 하지 않는다. 기본값 `current`, 허용 값 `current`·`narrow`·`none`·`per_seed` 그대로다.
- 다음에 볼 수 있는 방향 (승인되지 않음): seed 순위가 낮은 조문에서 온 벌칙 조문을 붙이지 않거나 상한을 1로 줄인 `per_seed` 변형, 붙은 조문이 어느 조문 위반에 대한 것인지 근거에 표시하는 방법. 어느 쪽도 측정하지 않았다.
