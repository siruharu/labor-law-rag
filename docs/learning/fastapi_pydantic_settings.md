# FastAPI와 Pydantic Settings

## 핵심 개념

Pydantic Settings는 환경변수와 `.env` 파일을 Python 타입으로 변환한다. 애플리케이션 시작 시 설정을 하나의 객체로 만들면 DB URL, 외부 provider 허용 여부, 모델 상태를 여러 모듈이 제각각 해석하지 않는다.

## Labor AI에서 사용하는 이유

로컬 Ollama와 선택적 외부 Claude provider는 보안·운영 조건이 다르다. Settings 생성 시 `claude`와 `ALLOW_EXTERNAL_LLM`의 조합을 검사하면 잘못된 구성으로 서버가 시작되는 것을 막을 수 있다.

## 면접 설명

“환경변수를 각 함수에서 직접 읽지 않고 typed settings 객체로 중앙화했습니다. 객체 생성 단계에서 토큰 예산과 provider 불변식을 검사해 런타임 중간에 실패하는 대신 시작 시 빠르게 오류를 발견합니다.”
