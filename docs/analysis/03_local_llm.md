---
type: analysis
topic: Local LLM (Ollama + Qwen3 4B)
created: 2026-12-12
status: draft
sources:
  - https://ollama.com/library/qwen3
  - Qwen 공식 블로그 / Hugging Face 모델 카드
---

# 03. 로컬 LLM — Ollama + Qwen3 4B

> **핵심 질문** — GTX 1660 SUPER(6GB VRAM)에서 Qwen3 4B 를 Ollama 로 돌려 한국어 법령 RAG 응답을 재현 가능하게 생성할 수 있는가.

## 0. 사용자 환경 측정값 — 2026-12-12 (`docs/evaluation/env_baseline_2026-12-12.md`)

| 항목 | 값 |
|---|---|
| Ollama 버전 | **0.40.22** (`ollama serve`, 호스트 직접 실행) |
| Generation 모델 | **`qwen3:4b-instruct`** (base `qwen3:4b` 가 아닌 **instruct 변형** 으로 최종 확정) |
| Embedding 모델 | **`bge-m3`** (Ollama 태그, HTTP 호출) |
| num_ctx (측정) | 4096 |
| 생성 속도 | 67.36 tok/s |
| GPU 메모리 | 4130 / 6144 MiB (생성 단독) |

**설계 영향** — 아래 §1~§3 의 내용은 이 측정값을 기준으로 재조정된다.

## 1. Qwen3 4B 확인 (Ollama 레지스트리)

**ollama.com/library/qwen3 에서 확인된 태그 (2026-12-12):**

| 태그 | 파일 크기 | 컨텍스트 |
|---|---|---|
| `qwen3:latest` | 5.2 GB | 40K |
| `qwen3:0.6b` | 523 MB | 40K |
| `qwen3:1.7b` | 1.4 GB | 40K |
| **`qwen3:4b`** | **2.5 GB** | **256K** |
| `qwen3:8b` | 5.2 GB | 40K |
| `qwen3:14b` | 9.3 GB | 40K |
| `qwen3:30b` | 19 GB | 256K |
| `qwen3:32b` | 20 GB | 40K |
| `qwen3:235b` | 142 GB | 256K |

> Ollama 는 `qwen3:4b` 기본 변형 외에도 58 개의 서브 태그를 노출한다 (양자화·instruct 등). **구체적 서브 태그는 구현 단계에서 `ollama pull` 과 `/library/qwen3/tags` 로 재확인한다.**

### 1.1 설계상 의미

- `qwen3:4b` 는 **2.5 GB** 가중치로 6 GB VRAM 에서 KV 캐시 여유를 두고 적재 가능.
- 네이티브 256K 컨텍스트는 Ollama 가 광고하는 상한이며, **실제 서빙 시 `num_ctx` 를 명시해 조정**한다. MVP 는 8K–16K 로 시작.
- 한국어 지원은 Qwen 팀의 다국어 학습 범위에 포함되나, **법률 도메인 품질은 실측 전까지 주장하지 않는다.**

## 2. Ollama REST API

Ollama 는 로컬 데몬 `http://localhost:11434` 에서 동작한다.

### 2.1 핵심 엔드포인트

| 경로 | 용도 |
|---|---|
| `POST /api/generate` | 단일 completion |
| `POST /api/chat` | 메시지 배열 기반 대화형 completion (RAG 권장) |
| `POST /api/embeddings` | 임베딩 (BGE-M3 를 직접 돌릴 것이므로 MVP 미사용) |
| `GET /api/tags` | 로컬 적재 모델 목록 |

### 2.2 요청 예시 (`/api/chat`)
```json
{
  "model": "qwen3:4b",
  "messages": [
    { "role": "system", "content": "..." },
    { "role": "user",   "content": "..." }
  ],
  "stream": false,
  "options": {
    "temperature": 0.2,
    "num_ctx": 8192,
    "num_predict": 1024
  }
}
```

### 2.3 OpenAI 호환 엔드포인트
- Ollama 는 `/v1/chat/completions`, `/v1/embeddings`, `/v1/models` 를 제공한다.
- **MVP Provider 추상화의 기본 어댑터로 유리** — 같은 `httpx` 호출 코드로 Ollama·Claude(OpenAI SDK 호환 X, 자체 SDK)·기타 OpenAI 호환 게이트웨이를 동시에 지원할 수 있다.
- 단, Ollama 전용 옵션(`num_ctx` 등) 노출이 호환 모드에서 제한될 수 있으므로, **Modelfile 로 모델별 파라미터를 바인딩**하거나 `/api/chat` 네이티브 경로를 직접 호출하는 전략을 둘 다 열어둔다.

## 3. WSL2 + CUDA 환경

- Windows 호스트에 **WSL2 지원 NVIDIA 드라이버**만 설치하면 WSL2 내부에서 `nvidia-smi` 가 노출되고 CUDA 패스스루가 동작한다.
- WSL 내부에 **리눅스용 NVIDIA 드라이버를 별도로 설치하지 않는다.**
- Docker 로 Ollama 를 띄우는 경우 `--gpus=all` 필요. MVP 는 **WSL2 네이티브 Ollama 서비스를 Compose 밖에 두고**, Python 앱이 host.docker.internal 또는 호스트 IP 로 호출하는 구성을 기본값으로 삼는다. 이유:
    - GPU 패스스루 설정의 변수(Windows 버전·WSL 버전·드라이버 버전) 를 Compose 안에 가두지 않는다.
    - `make up` 으로 올라오는 DB·보조 서비스와 Ollama 의 수명주기를 분리 → GPU 없는 노트북에서도 수집·DB 작업이 돌 수 있다.
- GTX 1660 SUPER (Turing, compute capability 7.5) 는 **FP16 지원, BF16 미지원**. GGUF 양자화 기반 서빙이라 영향은 크지 않다.

## 4. 대안 (추천 아님 · 노트)

| 모델 | 한국어 적합성 | 비고 |
|---|---|---|
| EXAONE 3.5 (LG AI Research) | ★★★ (한국어 네이티브 학습) | 2.4B/7.8B. 7.8B Q4 는 6GB 경계선 |
| HyperCLOVA X SEED (네이버) | ★★★ (한국어 특화) | 0.5B/1.5B/3B 오픈웨이트 |
| Llama 3.1/3.2/3.3 | ★ (공식 한국어 미지원) | 품질 열위 |
| Gemma 2/3 | ★★ | 다국어 커버 넓음 |

MVP 에서는 Qwen3 4B 를 기본값으로 고정하되, **Provider 인터페이스를 유지**해 EXAONE·HyperCLOVA 로 전환 비용을 최소화한다.

## 5. 확인 못 한 것 (구현·운영 단계 실측)

- [ ] `ollama pull qwen3:4b` 실제 동작, 기본 양자화 타입, 디스크 공간
- [ ] 로컬 Ollama 데몬 버전 (`ollama --version`) 과 호환성 매트릭스
- [ ] Qwen3 "thinking" 모드(`/think` `/no_think`) Ollama 전달 방식 — 가능하면 MVP 는 **thinking off** 로 지연·토큰·파싱 복잡도 축소
- [ ] GTX 1660 SUPER + `qwen3:4b` + `num_ctx=8192` 실제 VRAM 점유 및 tok/s
- [ ] 법령 도메인 한국어 생성 품질 (골든셋 평가)
- [ ] `/v1/chat/completions` 호환 모드에서 `options` 전달 범위

## 6. 출처

- [ollama.com/library/qwen3](https://ollama.com/library/qwen3)
- [Qwen3 모델 카드 / 공식 발표](https://huggingface.co/Qwen)
- Ollama REST API 문서 (GitHub ollama/ollama docs 하위)
