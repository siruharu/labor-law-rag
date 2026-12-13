# Labor AI

국가법령정보센터 데이터를 근거로 한국 고용·노동법 질문에 답하는 로컬 RAG 시스템이다. 답변에는 근거 조문이 인용으로 붙고, 근거를 확인하지 못하면 답하지 않는다.

**이 시스템의 답변은 법률 자문이 아니다.** 개별 사안의 적법 여부 판단은 제공하지 않는다.

- 요구사항: `docs/REQUIREMENTS.md` · 아키텍처: `docs/ARCHITECTURE.md` · 단계별 계획: `docs/plan/`
- 측정 결과: `docs/evaluation/` (성능 수치는 이 디렉터리의 문서만 근거로 삼는다)

## 구성

| 구성 요소 | 실행 위치 |
|---|---|
| FastAPI 앱 | 호스트 (`make dev`) 또는 컨테이너 (아래 "앱을 컨테이너로 실행") |
| PostgreSQL 16 + pgvector | Docker Compose (`compose.yml`, `127.0.0.1:5432`) |
| Ollama (`bge-m3`, `qwen3:4b-instruct`) | 호스트 서비스 — Compose 에 넣지 않는다 |
| Claude API | 선택 사항, 외부 서비스 (아래 "외부 LLM") |

## 빠른 시작

```bash
cp .env.example .env          # OC (법령 API 키) 를 채운다
make install                  # uv sync
make up                       # DB 컨테이너
uv run alembic -c migrations/alembic.ini upgrade head
ollama pull bge-m3 && ollama pull qwen3:4b-instruct
make dev                      # http://127.0.0.1:8000
```

수집 → 색인 → 질의 순서다.

```bash
curl -X POST localhost:8000/ingest -H 'content-type: application/json' -d '{"law_name": "근로기준법"}'
curl -X POST localhost:8000/index/build -H 'content-type: application/json' -d '{"version_id": 1}'
curl -X POST localhost:8000/query -H 'content-type: application/json' \
  -d '{"q": "해고하려면 며칠 전에 예고해야 하나요?"}'
```

`/query` 요청: `q` (필수), `as_of` (기준일, 기본 오늘 KST), `k` (1–50, 기본 10), `provider` (`ollama` | `claude`, 기본 `LLM_PROVIDER`).

`/query` 응답의 `state`:

| state | HTTP | 뜻 |
|---|---|---|
| `ok` | 200 | 인용 검증을 통과한 답변 |
| `no_match` | 200 | 자료에서 답을 찾지 못함, 또는 법률 자문 요청이라 답하지 않음 |
| `out_of_coverage` | 200 | 기준일에 색인된 법령 버전이 없음 |
| `law_not_indexed` | 200 | 질문이 명시한 법령이 색인돼 있지 않음 |
| `grounding_failed` | 200 | 생성은 됐으나 인용 검증에 실패해 답변을 내보내지 않음 |
| `provider_not_allowed` | 403 | 외부 LLM 이 허용되지 않음 |
| `llm_unavailable` / `index_model_mismatch` | 503 | 생성 모델 호출 실패 / 색인과 질의 임베딩 모델 불일치 |
| `context_overflow` | 500 | 프롬프트가 컨텍스트 한도를 넘음 |

검사: `make check` (ruff, mypy, pytest). 평가: `uv run python eval/run.py --dataset eval/dataset.jsonl`.

## 외부 LLM (Claude API) — 기본 꺼짐

기본 생성 모델은 로컬 Ollama 다. `provider=claude` 를 쓰면 **질문과 검색된 법령 원문이 Anthropic 의 API 로 전송된다.** 그래서 두 가지가 모두 있어야 동작한다.

1. `.env` 에 `ALLOW_EXTERNAL_LLM=true` — 운영자의 명시적 동의. 없으면 `/query` 는 403 `provider_not_allowed` 를 반환하고 외부 호출을 하지 않는다.
2. 자격 증명 — `.env` 의 `ANTHROPIC_API_KEY`, 또는 Anthropic SDK 가 스스로 찾는 자격 증명 (환경 변수, `ant auth login` 프로필).

```bash
curl -X POST localhost:8000/query -H 'content-type: application/json' \
  -d '{"q": "해고하려면 며칠 전에 예고해야 하나요?", "provider": "claude"}'
```

- 응답 형식은 provider 와 무관하게 같다. 인용 검증·거절 규칙도 같다.
- 모델은 `CLAUDE_MODEL` (기본 `claude-opus-5-5`), 추론 깊이는 `CLAUDE_EFFORT` (기본 `medium`), 출력 상한은 `CLAUDE_MAX_TOKENS` 로 정한다. `temperature` 는 보내지 않는다 (현재 Claude 모델이 받지 않는다).
- 안전 분류기가 요청을 거절하면 API 가 대체 모델로 한 번 더 시도한다 (`fallbacks: "default"`). 그래도 거절되면 `no_match` 로 응답한다.
- `answer_audit.external_llm_used` 는 **프롬프트가 실제로 외부로 나갔을 때만** `true` 다. 생성 전에 거절된 요청 (법률 자문, 미색인 법령, 검색 결과 없음) 은 `provider=claude` 여도 `false` 다.
- 질의 임베딩은 provider 와 무관하게 항상 로컬 Ollama 에서 만든다.

### 법령 원문의 외부 전송과 이용 조건 (2026-12-13 확인)

`provider=claude` 는 국가법령정보센터에서 받은 법령 원문을 외부로 보낸다. 공식 페이지에서 확인한 것과 확인하지 못한 것은 다음과 같다.

| 내용 | 출처 |
|---|---|
| "제공된 법령정보는 영리 목적의 이용을 포함하여 자유로운 활용이 보장됩니다." | 국가법령정보센터 "법적효력 및 저작권" <https://www.law.go.kr/LSW/legalCopyright.do?menuId=803&subMenuId=79> |
| 「저작권법」제7조에 해당하는 정보와 법제처가 저작재산권 전부를 보유한 저작물은 "별도의 이용허락 없이 자유이용이 가능합니다." | 같은 페이지 |
| 제3자의 권리가 포함된 정보는 제공 대상에서 제외되며, 이용자는 타인의 권리를 침해하지 않도록 이용조건을 지켜야 한다 | 같은 페이지 |
| 제공되는 법령정보는 법적 효력이 없는 참고자료다 | 같은 페이지 |
| 「저작권법」 제7조 제1호: "헌법ㆍ법률ㆍ조약ㆍ명령ㆍ조례 및 규칙" 은 "이 법에 의한 보호를 받지 못한다" | 국가법령정보 Open API 로 조회한 저작권법 (시행 2026-10-29) |
| "국가법령정보센터에서 제공하는 법령정보는 누구에게나 개방되어 있으며, 제공된 법령정보는 영리 목적의 이용을 포함하여 자유로운 활용이 보장됩니다." | 국가법령정보 공동활용 "이용안내" <https://open.law.go.kr/LSO/information/guide.do> |
| 금지 행위: "자료의 출처를 표기하지 않거나 법제처 이외의 기관으로 명기하여 제공하는 행위", "법령정보를 위조·변조하여 제공하거나 근거자료로 제출하는 행위" | 같은 페이지 |
| 이용 제한 사유: "상업적 이용이 불가능한 API에 대해 상업적 활용한 경우" (어느 API 인지는 그 페이지에 없다), 제3자의 권리를 현저하게 침해하는 경우 | 같은 페이지 |
| 공공데이터포털의 "법제처 국가법령정보 공유서비스" 이용허락범위: 공공누리 제1유형 (출처표시), "제3자 권리 포함 : 저작권 표시" | <https://www.data.go.kr/data/15000115/openapi.do> |

- **확인하지 못한 것:** 법령 데이터를 제3자 서비스나 AI 서비스로 전송하는 것을 명시적으로 다룬 조항은 위 페이지들에서 찾지 못했다 (허용한다는 문구도, 금지한다는 문구도 없다). Open API 활용신청 화면의 API 별 개별 조건은 열어 보지 못했다. 이 문서는 법적 판단이 아니다.
- **운영 기준:** 응답의 `citations[].source_url` 로 출처를 표시한다. 수집 대상은 법령 본문 (조문) 뿐이고 별표·서식 등 제3자 권리가 섞일 수 있는 자료는 수집하지 않는다. 외부 전송은 운영자가 위 조건을 검토하고 `ALLOW_EXTERNAL_LLM=true` 를 직접 설정한 경우에만 일어난다.

### 실제 API 검증

가짜 클라이언트 테스트는 `make check` 에 포함된다. 실제 Claude API 를 부르는 테스트는 `ALLOW_EXTERNAL_LLM=true` 이고 자격 증명 (`ANTHROPIC_API_KEY` 또는 `ant auth login` 로그인) 이 있을 때만 실행되고, 없으면 건너뛴다. 실행하면 근로기준법 제26조 본문과 질문 두 개가 Anthropic 으로 전송되고 과금된다.

```bash
uv run pytest -q -rs tests/generate/test_claude_integration.py
```

## 답변 audit 보존 정책

`/query` 요청마다 `answer_audit` 에 질문·답변·검색 근거가 저장된다. 보존 기간이 지난 행은 CLI 로 정리한다. 자동으로 실행되지는 않으므로 cron 이나 systemd timer 에 등록한다.

```bash
uv run python -m labor_ai.audit.retention --dry-run      # 대상 행 수만 센다
uv run python -m labor_ai.audit.retention                # AUDIT_RETENTION_DAYS / AUDIT_RETENTION_MODE 적용
uv run python -m labor_ai.audit.retention --days 30 --mode mask
```

- `AUDIT_RETENTION_DAYS` (기본 90): 이 일수보다 오래된 행이 대상이다.
- `AUDIT_RETENTION_MODE`: `delete` (기본, 행 삭제) 또는 `mask` (행은 남기고 `question`·`answer` 를 `[masked]` 로 바꾸고 `failed_generations` 를 비운다. 상태·모델 버전·검색 근거 id 같은 진단 필드는 남는다).

## 앱을 컨테이너로 실행

개발은 호스트에서 `make dev` 로 한다. 앱을 컨테이너에 넣을 때의 예시다 (저장소에 `Dockerfile` 은 두지 않았다).

```dockerfile
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app
RUN pip install --no-cache-dir uv

# Dependencies first, so source edits do not invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY migrations ./migrations
RUN uv sync --frozen --no-dev

RUN useradd --create-home app && chown -R app /app
USER app
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "labor_ai.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`.env` 는 이미지에 복사하지 않는다. 설정은 실행할 때 환경 변수로 준다. 빌드 컨텍스트에서 `.env` 와 `.venv` 를 빼려면 `.dockerignore` 를 추가한다.

### 컨테이너에서 호스트의 Ollama·DB 에 연결

컨테이너 안의 `127.0.0.1` 은 컨테이너 자신이다. 호스트를 가리키려면 `host.docker.internal` 을 쓴다.

```bash
docker build -t labor-ai .
docker run --rm \
  --add-host host.docker.internal=host-gateway \
  -e OLLAMA_URL=http://host.docker.internal:11434 \
  -e DATABASE_URL=postgresql+psycopg://labor_ai:<password>@host.docker.internal:5432/labor_ai \
  -e OC=<법령 API 키> \
  -p 127.0.0.1:8000:8000 labor-ai
```

- `--add-host host.docker.internal=host-gateway`: `host-gateway` 는 호스트의 내부 IP 로 해석되는 특수 값이고, 그 이름으로 `host.docker.internal` 을 쓰는 것이 관례다. Docker Desktop 은 이 이름을 자동으로 해석한다. 출처: <https://docs.docker.com/reference/cli/docker/container/run/> (`--add-host`).
- Ollama 는 기본으로 `127.0.0.1:11434` 에만 바인딩한다. 컨테이너에서 닿지 않으면 `OLLAMA_HOST` 로 바인딩 주소를 바꾼다 (systemd 서비스라면 `systemctl edit ollama.service` 에서 `Environment="OLLAMA_HOST=0.0.0.0:11434"`). 출처: <https://docs.ollama.com/faq>. `0.0.0.0` 으로 열면 같은 네트워크의 다른 기기에서도 접근할 수 있으니 방화벽으로 막는다.
- Compose 의 DB 도 `127.0.0.1:5432` 로만 공개돼 있다 (`compose.yml`).

**확인한 범위 (2026-12-13):** Windows + WSL2, Docker 29.10.1 에서 위 Dockerfile 을 빌드했고, 위 `docker run` 옵션으로 띄운 컨테이너의 `/health` 가 `db: ok`, `ollama: ok` 를 반환했다. 이때 Ollama 와 DB 는 `127.0.0.1` 바인딩 그대로였다. 네이티브 Linux 의 Docker Engine 에서 `127.0.0.1` 바인딩 그대로 닿는지는 확인하지 못했다. 컨테이너 안에서 `/query` (토크나이저 다운로드 포함) 는 실행해 보지 않았다.

## GPU 메모리

`bge-m3` 와 `qwen3:4b-instruct` 를 6 GB GPU 에서 함께 쓴다. 다른 프로그램이 VRAM 을 많이 쓰는 환경에서 생성이 수 분간 멈춘 관측이 있다 (`docs/evaluation/mvp_baseline_2026-12-12.md` §4-6, §6). 그런 환경에서는 `.env` 에 `QUERY_EMBEDDING_KEEP_ALIVE=0` 을 넣어 질의 임베딩 직후 `bge-m3` 를 내릴 수 있다. 질의마다 재적재 비용이 붙고, 멈춤을 막는 효과는 확인되지 않았다 (같은 문서 §4-5, §4-7).

## 비밀값

`OC`, `ANTHROPIC_API_KEY`, `POSTGRES_PASSWORD` 는 `.env` 로만 주입한다. `.env` 는 `.gitignore` 에 있다. 로그·오류 메시지·audit 에 키 값을 남기지 않는다.
