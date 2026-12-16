# ClipCraft-Web

**텍스트로 설명한 장면을 영상에서 찾아 클립으로 만들어 주는 AI 영상 편집 서비스의 웹 서비스 저장소입니다.**
프론트엔드(`clipcraft-web`), 일반 백엔드(`backend`), GPU 서버(`gpu-server`)가 함께 들어 있습니다.
영상을 이해하는 AI 모델은 [ClipCraft-AI](https://github.com/26AIML-ClipCraft/ClipCraft-AI)에 있고, 이 저장소의 GPU 서버가 그 모델을 불러 씁니다.

## 주요 기능

- **장면 검색**: "문을 닫는 장면"처럼 문장으로 설명하면 영상에서 해당 시간 구간을 찾아 줍니다.
- **하이라이트·시나리오 추천**: 영상의 중요한 구간을 뽑아 하이라이트를 만들고, 대표 장면으로 편집 시나리오를 추천합니다.
- **자동 자막**: 말소리를 인식해 자막을 만들고(Whisper), 다른 언어로 번역하거나 시나리오 문장으로 자막을 만듭니다. 폰트·크기·위치·색을 조절할 수 있습니다.
- **편집 화면**: 구간 자르기·순서 변경·배속·음소거, 파형 타임라인, 되돌리기/다시 실행을 지원합니다.
- **AI 어시스턴트**: 채팅·음성으로 편집을 요청합니다.
- **내보내기**: 선택한 구간과 자막을 이어 붙여 MP4로 내보내고, 자막은 SRT로도 받을 수 있습니다.
- **프로젝트 관리**: 로그인, 프로젝트 목록·검색·복제·삭제.

## 구성

```text
브라우저 → 프론트엔드(:5174) → 일반 백엔드(:8000) → GPU 서버(:8001) → ReVision 서비스(:8002, ClipCraft-AI)
```

```text
ClipCraft-Web/
├── clipcraft-web/      # 프론트엔드 (React 18 · TypeScript · Vite · Tailwind CSS), Docker로 실행
├── backend/            # 일반 백엔드 (FastAPI · SQLAlchemy · LangGraph), Docker로 실행
├── gpu-server/         # GPU 분석 서버 (FastAPI), Docker 없이 실행
│   └── revision/       #   ClipCraft-AI(ReVision) 호출 클라이언트와 구간 탐색 서비스
├── evaluation/         # Feature Cache / Multi-Query 성능 평가 스크립트
├── docs/               # API 명세, 진행 기록, 설계 문서
├── docker-compose.yml       # 개발용: 프론트엔드 + 백엔드
├── docker-compose.prod.yml  # 운영용
└── .env.example             # 통합 환경 변수 예제
```

| 구성 요소 | 역할 | 포트 |
| --- | --- | --- |
| 프론트엔드 | 업로드·편집·내보내기 화면 | 5174 (운영은 nginx 80) |
| 일반 백엔드 | 인증, 프로젝트·업로드 관리, 번역·자막 문구 생성(OpenAI), GPU 서버 중계 | 8000 |
| GPU 서버 | 자막(Whisper), 내보내기(ffmpeg), 장면 탐색 요청 처리 | 8001 |
| ReVision 서비스 | 영상 구간 탐색 모델 서빙 (ClipCraft-AI 코드 사용) | 8002 |

## 최초 설정

저장소 루트에서 통합 환경 변수 파일을 만듭니다.

```bash
cp .env.example .env
```

`.env`에서 GPU 서버 주소와 필요한 값을 설정합니다.

```dotenv
GPU_SERVER_URL=http://<GPU_SERVER_IP>:8001
OPENAI_API_KEY=
JWT_SECRET=<충분히 긴 무작위 문자열>   # 운영 배포에 필수

BACKEND_PORT=8000
FRONTEND_PORT=5174
VITE_BACKEND_URL=http://localhost:8000

NGROK_AUTHTOKEN=
```

GPU 서버와 Docker가 같은 컴퓨터에서 실행된다면 `GPU_SERVER_URL=http://host.docker.internal:8001`을 사용합니다.
`.env`에는 비밀 값이 들어가므로 커밋하지 않습니다(`.gitignore`에 포함).

## 1. GPU 서버 실행

GPU 서버에서는 Docker를 사용하지 않습니다. 최초 한 번 Python 환경과 패키지를 설치합니다.

```bash
cd gpu-server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

PyTorch 설치가 실패하거나 CUDA와 맞지 않으면 서버의 CUDA 버전에 맞는 `torch`와 `torchvision`을 먼저 설치합니다.

```bash
cd gpu-server
source .venv/bin/activate
uvicorn server:app --host 0.0.0.0 --port 8001 --env-file ../.env
```

터미널을 종료해도 계속 실행하려면 `tmux`·`screen` 또는 systemd 서비스로 실행합니다. 확인: `curl http://localhost:8001/docs`

장면 탐색(ReVision) 서비스는 GPU 서버와 패키지 버전이 달라 별도 가상환경에서 따로 띄웁니다. 모델 코드와 가중치는 [ClipCraft-AI](https://github.com/26AIML-ClipCraft/ClipCraft-AI)를 따릅니다.

```bash
REVISION_ROOT=<ClipCraft-AI 경로> <ReVision venv>/bin/python gpu-server/revision/revision_server.py
```

> GPU 드라이버가 올라와 있어야 합니다. 서버가 `Can't initialize NVML`을 출력하며 CPU로 모델을 올리면 메모리 부족으로 종료됩니다.
> 커널 업데이트 뒤에는 `nvidia-smi`가 동작하는지 먼저 확인하세요.

## 2. 프론트엔드와 일반 백엔드 실행

GPU 서버가 실행된 상태에서 저장소 루트에서 실행합니다.

```bash
docker compose up -d --build
```

- 프론트엔드: `http://localhost:5174`
- 일반 백엔드: `http://localhost:8000` (API 문서 `/docs`, 상태 확인 `/health`)

```bash
docker compose ps             # 실행 상태
docker compose logs -f        # 전체 로그
docker compose down           # 종료
```

운영 배포는 `JWT_SECRET`을 `.env`에 설정한 뒤 실행합니다.

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

외부 공개가 필요하면 `.env`에 `NGROK_AUTHTOKEN`을 넣고 터널 프로필로 실행합니다.

```bash
docker compose --profile tunnel up -d --build
```

## 개발

```bash
cd clipcraft-web
npm install
npm run dev          # 개발 서버
npm run build        # 타입 검사 + 빌드
npm run test:e2e     # Playwright E2E (clipcraft-web/e2e)
```

## 연결 문제 확인

분석 요청이 실패하면 다음 순서로 확인합니다.

1. GPU 서버의 `8001` 포트가 열려 있는지 확인합니다.
2. `.env`의 `GPU_SERVER_URL`이 실제 GPU 서버 주소인지 확인합니다.
3. 일반 백엔드 컨테이너에서 GPU 서버에 접근 가능한지 확인합니다.
4. `docker compose logs -f backend`로 백엔드 오류를 확인합니다.
5. GPU 서버와 ReVision 서비스(8002) 로그를 확인합니다. 화면에 "분석 서버(ReVision)가 아직 준비되지 않았습니다"가 나오면 ReVision이 모델을 로딩 중이거나(약 2분) 죽어 있는 상태입니다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/API_SPEC.md](docs/API_SPEC.md) | 프론트엔드 기준 API 명세 |
| [docs/PROGRESS.md](docs/PROGRESS.md) | 진행 기록과 실행 방법 |
| [docs/HIGHLIGHT_RECOMMEND_API.md](docs/HIGHLIGHT_RECOMMEND_API.md) | 하이라이트 추천 API |
| [docs/CHAT_VOICE_EDITING_PLAN.md](docs/CHAT_VOICE_EDITING_PLAN.md) | 채팅·음성 편집 계획 |
| [docs/LangGraph_Editing_Agent_설계.md](docs/LangGraph_Editing_Agent_설계.md) | 편집 에이전트(LangGraph) 설계 |
| [docs/CACHE_BENCHMARK.md](docs/CACHE_BENCHMARK.md) | Feature Cache 성능 평가 |
| [docs/REMAINING_BACKEND_WORK.md](docs/REMAINING_BACKEND_WORK.md) | 남은 백엔드 작업 |
| [evaluation/multiquery/README.md](evaluation/multiquery/README.md) | 평가 스크립트 실행 방법 |

## 관련 저장소

- [ClipCraft-AI](https://github.com/26AIML-ClipCraft/ClipCraft-AI): 장면 검색·하이라이트·시나리오 추천 AI 모델
