# 테스트 DB 격리와 트랜잭션 롤백, HNSW 인덱스의 죽은 항목, planner가 정확 검색과 인덱스 검색 중 고르는 것

## 해당 기술의 기본 개념

테스트 DB 격리는 개발 데이터와 테스트 데이터를 데이터베이스 경계로 분리하는 방식이다. 트랜잭션 롤백은 한 테스트가 만든 행의 가시성을 되돌리지만, 벡터 인덱스의 유지·정리 시점까지 같은 의미로 되돌린다고 단정할 수는 없다. HNSW는 벡터를 그래프로 연결하는 approximate index이고, PostgreSQL planner는 조건·통계·비용을 보고 exact sequential scan과 approximate index scan 중 계획을 선택한다.

## 기술을 사용하는 이유

개발 DB를 테스트가 직접 사용하면 테스트 데이터와 롤백으로 생긴 상태가 다음 실행에 영향을 줄 수 있다. 전용 DB는 이 경계를 낮추고, 테스트 fixture의 세션 정리는 이전 세션에서 남은 인덱스 유지 부담을 줄이기 위한 보조 절차가 된다. 검색 결과의 원인 조사를 위해서는 planner가 실제로 어떤 계획을 선택했는지도 함께 기록해야 한다.

## 내부 동작 원리

`tests/conftest.py`는 개발 URL을 먼저 읽고 테스트 URL을 계산한 다음 `DATABASE_URL`을 바꾸고 앱을 import한다. 테스트 시작 전에 TCP 연결 가능성만 확인하며, 연결 불가일 때만 DB 테스트를 skip한다. 이후 admin 인증·권한·DB 생성·migration·정리 오류는 테스트 오류로 드러난다. `PYTEST_XDIST_WORKER`가 있으면 공유 테스트 DB와 HNSW 인덱스의 충돌을 막기 위해 즉시 실행을 거부한다. session fixture는 대상 DB가 없으면 관리 연결에서 생성하고 migration을 적용한 뒤 인덱스 재생성과 vacuum을 실행한다. 각 `db_session`은 하나의 connection과 transaction을 열고 종료 시 rollback한다.

`src/labor_ai/retrieve/pgvector.py`의 `Retriever._nearest()`는 active embedding과 기준일·버전 조건을 걸고 cosine distance로 정렬한다. 코드 자체는 planner에게 exact 또는 HNSW를 직접 선택하라고 지시하지 않는다. 따라서 실제 선택은 PostgreSQL의 비용 판단과 현재 인덱스·통계·테이블 규모에 달린다. 실험에서 rollback 행이 있는 강제 HNSW 계획과 planner 선택 계획의 결과가 달랐다는 해석은 평가 문서 §2를 참조한다.

pgvector [공식 README](https://github.com/pgvector/pgvector#vacuuming-and-monitoring)가 안내하는 HNSW vacuum/reindex 절차와 exact/approximate 비교는 확인했다. PostgreSQL [CREATE DATABASE 문서](https://www.postgresql.org/docs/16/sql-createdatabase.html)의 transaction block 제약도 확인했다. 이 저장소의 관찰을 특정 pgvector 내부 결함이나 Phase 11 실패의 확정 원인으로 연결하는 주장은 확인 못 함이다.

## 기존 백엔드 기술과의 차이

일반적인 관계형 인덱스 테스트에서는 transaction rollback과 행 가시성만으로 격리가 충분하다고 생각하기 쉽다. 벡터 approximate index는 검색 그래프와 dead entry 정리, iterative scan, planner 선택이 결과에 관여하므로 같은 직관을 그대로 적용할 수 없다. 반대로 exact sequential scan은 모든 가시 행을 정렬하는 비용을 감수하고 결과를 계산하므로 작은 테이블에서는 planner가 이를 선택할 수 있다.

## 실제 코드 흐름

테스트 import와 fixture 흐름은 이 문서의 `tests/conftest.py` 설명을 따른다. 검색 흐름은 `Retriever.search()`가 active model version과 유효 문서 버전을 확인하고 `_nearest()`로 dense 결과를 만든 다음, 설정이 켜져 있으면 `_sanction_chunks()`로 같은 버전의 제재 조문을 cross-article 결과로 덧붙이는 순서다. seed에 이미 제재 조문이 있으면 보강을 억제하는 현재 규칙도 이 함수 안에서 처리된다. HNSW 정리와 planner 관찰의 실제 수치는 평가 문서 §2, 억제 규칙의 결과는 평가 문서 §3.1~§3.3을 참조한다.

## 예상 면접 질문 및 답변

**Q. transaction rollback이면 왜 HNSW 영향까지 자동으로 없어지지 않는다고 보는가?**  
A. rollback은 트랜잭션의 행 가시성을 되돌리지만, approximate index의 dead entry 정리와 graph 유지 시점은 별도 관찰 대상이다. 이 저장소에서의 구체적인 내부 원인은 확인 못 함이며, 평가 문서 §2는 통제 조건에서의 현상만 기록한다.

**Q. planner가 HNSW 대신 exact 검색을 고를 수 있는 이유는 무엇인가?**  
A. planner는 통계와 비용 추정에 따라 계획을 선택한다. 작은 working set에서는 table scan이 더 나을 수 있다는 pgvector README의 설명과, 이 저장소의 planner 관찰을 평가 문서 §2에서 함께 확인한다.

**Q. REINDEX와 VACUUM을 fixture 시작 때 실행하면 무엇이 보장되는가?**  
A. 이전 세션에서 누적된 정리 대상 상태를 줄이는 보조 절차일 뿐이다. 현재 세션에서 rollback으로 생기는 HNSW dead entry는 제거하지 않으며 다음 세션 시작 전까지 남을 수 있다. 병렬 worker 충돌은 worker를 거부하는 정책으로 방지하고, 운영 환경의 planner 선택까지 보장하지 않는다.

**Q. 제재 조문 seed가 하나라도 있으면 보강을 끄는 규칙의 위험은 무엇인가?**  
A. 무관한 제재 조문이 seed에 들어온 경우 정답 제재 조문을 보강할 기회를 잃을 수 있다. stage0과 반복 평가는 평가 문서 §3.1~§3.3에 있고, 좁은 규칙의 구현 효과는 아직 확인 못 함이다.

