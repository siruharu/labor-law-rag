# Labor AI — 단계별 구현 계획 (MVP)

> 상태: **v1 (2026-12-12, Codex MF 반영)** · Phase 0 완료, **Phase 1 사용자 승인 (2026-12-12)**. MF-02 PoC 통과, Phase 1 리뷰 통과, Phase 2·3·4 통과, **Phase 5 사용자 승인 (2026-12-12)**. **Phase 10 최종 합격 (2026-12-14, 사용자 승인 대기)**. **Phase 11 최종 합격·사용자 승인 (2026-12-14, 63a74f8, PR #8)**. **Phase 12 최종 합격·사용자 결정 완료 (2026-12-15): 다음 Phase에서 좁은 규칙 측정 후 적용, 다음 Phase 착수는 사용자 승인 대기**. **Phase 13 최종 판정·사용자 결정 완료 (2026-12-15): current 유지·narrow 적용 실패로 미적용, seed별 규칙은 다음 Phase의 네 번째 변형으로 측정, 후속 과제 이월**. **Phase 14 구현 리뷰 조건부 합격·사용자 결정 완료 (2026-12-15): clean revision에서 per_seed 적용 판정을 재측정하고, 통과 시 같은 Phase에서 기본값 적용·narrow 제거, 실패 시 current 유지**. **Phase 15 최종 판정·적용 실패 (2026-12-15): 기준 4 문항별 비정답 제재 조문 인용 증가로 current 유지, per_seed 기본값 적용·narrow 제거 없음**.
> 전체 Phase 계획은 아래 개별 파일에 YAML frontmatter + 내용을 가진다 (AGENTS.md §4.1). Phase 7은 2026-12-14 종료 재리뷰에서 합격 처리했고, Phase 8은 2026-12-14 종료 판정에서 합격 처리했다.
> `status: ready_for_implementation` 은 **사용자 승인 후** 전환. Phase 11은 재리뷰에서 최종 합격했으며 사용자 승인 대기다. Phase 12는 **최종 합격·사용자 결정 완료 (2026-12-15)**이며, 다음 Phase에서 좁은 규칙을 측정 후 적용하고 다음 Phase 착수는 사용자 승인 대기다. **Phase 13은 최종 판정·사용자 결정 완료 (2026-12-15)이며, current 유지·narrow 적용 실패로 미적용한다. seed별 규칙은 다음 Phase의 네 번째 변형으로 측정하고 후속 과제는 이월한다.** **Phase 14는 구현 리뷰 조건부 합격·사용자 결정 완료 (2026-12-15)이며, clean revision 재측정과 적용 판정을 Phase 15에서 진행한다.**

## Phase 인덱스

| Phase | 파일 | 요약 | 승인 블로커 |
|---|---|---|---|
| 0 | [`01_phase0_env_contract.md`](01_phase0_env_contract.md) | 환경·계약 고정 (FastAPI 스켈레톤, DB compose, CI) | — |
| 1 | [`02_phase1_db_schema.md`](02_phase1_db_schema.md) | DB 스키마 + Alembic (버전형, `chunk_embedding` 포함) | Phase 0 통과 |
| 2 | [`03_phase2_raw_ingest.md`](03_phase2_raw_ingest.md) | 공식 API 수집 (raw_ingest) — 원문·조문 저장 | ~~MF-02 PoC~~ ✅ 통과 (2026-12-12) · Phase 1 통과 + 사용자 승인 |
| 3 | [`04_phase3_index_build.md`](04_phase3_index_build.md) | Chunking + 임베딩 + 활성화 (index_build) | Phase 2 통과 |
| 4 | [`05_phase4_retrieve.md`](05_phase4_retrieve.md) | 기준일 필터 + top-k 검색 + distance/similarity 계약 | Phase 3 통과 |
| 5 | [`06_phase5_generate.md`](06_phase5_generate.md) | 생성 + 3계층 citation 검증 + 거절·오류 상태 | Phase 4 통과 |
| 6 | [`07_phase6_eval.md`](07_phase6_eval.md) | 골든셋 평가 (retrieval@k, citation p·r, refusal) | Phase 5 통과 |
| 7 | [`08_phase7_provider_ops.md`](08_phase7_provider_ops.md) | Provider 추상화 완성 + 운영 정리 | **합격 (2026-12-14)** |
| 8 | [`09_phase8_index_validation_eval.md`](09_phase8_index_validation_eval.md) | 수집 문서 11건 원문·조문 대조, 색인, 평가셋 개정·재측정 | **합격 (2026-12-14, 사용자 승인 대기)** |
| 9 | [`10_phase9_law_diversity_retrieval.md`](10_phase9_law_diversity_retrieval.md) | 법령명 없는 질의 기준선·법령 단위 다양성 판정 | **구현 없이 종료 판정 (2026-12-14, 사용자 승인 대기)** |
| 10 | [`11_phase10_cross_article_evidence.md`](11_phase10_cross_article_evidence.md) | 조문 간 참조를 이용한 벌칙 근거 확장 실험 | **최종 합격 (2026-12-14, 사용자 승인 대기)** |
| 11 | [`12_phase11_sanction_candidate_control_and_repeat_eval.md`](12_phase11_sanction_candidate_control_and_repeat_eval.md) | 제재 후보 억제 + 질문셋 표현 정비 + 반복 평가 | **최종 합격·사용자 승인 (2026-12-14, 63a74f8, PR #8)** |
| 12 | [`13_phase12_test_isolation_and_missed_sanction_eval.md`](13_phase12_test_isolation_and_missed_sanction_eval.md) | 테스트 DB 격리, 평가 DB 분리 제외, HNSW 통제 실험, 과억제 dense-only 0단계, q046 조사 | **최종 합격·사용자 결정 완료 (2026-12-15): 다음 Phase에서 좁은 규칙 측정 후 적용, 착수는 사용자 승인 대기** |
| 13 | [`14_phase13_narrow_sanction_suppression_measurement.md`](14_phase13_narrow_sanction_suppression_measurement.md) | 현재·좁은·억제 없음 제재 보강 규칙의 측정 후 적용 | **최종 판정·사용자 결정 완료 (2026-12-15): current 유지·narrow 적용 실패로 미적용, 네 번째 변형·후속 과제 다음 Phase 이월** |
| 14 | [`15_phase14_per_seed_sanction_suppression_measurement.md`](15_phase14_per_seed_sanction_suppression_measurement.md) | seed별 제재 보강 억제 규칙을 네 번째 변형으로 측정 | **구현 리뷰 조건부 합격·사용자 결정 완료 (2026-12-15): clean revision 재측정과 적용 판정을 Phase 15로 이월** |
| 15 | [`16_phase15_per_seed_apply_decision.md`](16_phase15_per_seed_apply_decision.md) | clean revision 재측정, 비정답 제재 조문 증가분 표본 생성, per_seed 적용 판정 | **최종 판정·적용 실패 (2026-12-15): 기준 4 실패, current 유지·per_seed 미적용·narrow 미제거** |

## 전체 흐름

```
Phase 0 ─▶ Phase 1 ─▶ Phase 2 ─▶ Phase 3 ─▶ Phase 4 ─▶ Phase 5 ─▶ Phase 6 ─▶ Phase 7 ─▶ Phase 8 ─▶ Phase 9
   │           │           ▲                                                    │
   │           │           │                                                    │
   │           │       MF-02 PoC                                        MVP Done 판정 → 후속 Phase 승인 대기
```

각 Phase 는 **Claude 리뷰 → Codex Must-fix 처리 → 사용자 승인 → 다음 Phase 시작** 흐름.

## 승인 요청 (사용자에게)

본 계획 v1 과 선행 문서(REQUIREMENTS v1, ARCHITECTURE v1, analysis/, AGENTS.md, CLAUDE.md, review/2026-12-12_codex_mf_response.md)를 검토 후 다음 중 하나로 응답:

1. **승인** — Codex 가 Phase 0 부터 구현 시작 (단, Phase 2 는 MF-02 PoC 통과 후에만).
2. **수정 요청** — 바꿀 항목 지정.
3. **재리서치** — 추가 확인 대상 지정.

승인 전까지 Codex 는 어떤 코드도 작성하지 않는다 (CLAUDE.md §3-7, AGENTS.md §5).

---

**참고 문서**
- [Codex 리뷰 (MF-01 ~ MF-09)](../analysis/CODEX_REVIEW.md)
- [Must-fix 대응 추적표](../review/2026-12-12_codex_mf_response.md)
