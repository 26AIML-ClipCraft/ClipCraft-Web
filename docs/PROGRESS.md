# ClipCraft 진행 기록

> 기준일: 2026-10-29
> 세부 구현보다 "무엇을 만들었고, 어떻게 돌리고, 무엇이 남았는지"를 정리한 문서입니다. API 계약은 [API_SPEC.md](API_SPEC.md)를 봅니다.

## 1. 이번에 만든 것

### 자동 자막
| 기능 | 내용 |
|---|---|
| 말소리 인식 | GPU 서버에서 `faster-whisper large-v3`(float16, GPU)로 음성을 자막 구간으로 변환. 언어는 자동 감지 / 한국어 / 영어 선택 |
| 한국어 번역 | 영어 등 한국어가 아닌 자막을 OpenAI(`gpt-4o-mini`)로 번역. 원문은 `original`에 보관 |
| 두 언어 표시 | 원문(위, 회색) + 번역(아래)을 두 줄로 표시 |
| 자막 추가·맞춤 | "+ 자막 추가" 버튼, 자막 줄 빈 곳 더블클릭으로 추가. 길이를 끌 때 클립 경계·다른 자막·재생 위치에 자석처럼 붙음(Alt로 해제), "클립 길이에 맞추기" |
| 장면과 자막 연결 | 내보내기에는 선택한 장면(클립) 안에 걸친 자막만 사용. 목록은 선택한 클립의 자막만 보여주고 "전체 자막 보기"로 전체 확인, 장면 밖 자막은 흐리게 표시·일괄 삭제 가능 |
| 다른 언어 자막 추가 | 자막 아래 줄에 다른 언어 자막을 추가(변환). 영어·일본어·중국어(간체)·스페인어·프랑스어·독일어·베트남어·태국어·한국어. OpenAI로 번역하고 줄마다 수정 가능, 영상에도 입혀 내보냄(언어별 폰트 사용) |
| 자막 종류 전환 | 음성 자막과 시나리오 자막을 따로 보관하고, 둘 다 있으면 버튼으로 전환(편집·내보내기는 선택한 쪽) |
| 시나리오대로 만들기 | 말소리가 없는 영상용. 분석에서 얻은 시나리오 문장으로 장면 설명을 현재형 평서문 자막으로 변환(예: 키위를 자르는 장면 → 키위를 자릅니다.). 톤 선택은 없다 |
| 자막 수정 | 문장 수정·삭제, 목록에서 파형(시간)·영상 화면(위치)으로 끌어다 놓기, 파형 아래 자막 줄에서 길이 조절·이동, 선택한 자막의 시간 클릭 수정, 영상 화면에서 끌어서 위치 이동·모서리 핸들로 크기 조절(격자·가운데에 맞추기, Alt로 해제) |
| 자막 스타일 | 폰트 11종, 크기(숫자), 위치(상단/중앙/하단), 색(흰색~검정 회색 단계 + 팔레트 직접 고르기), 배경 박스. 전체 기본값과 자막별 개별 스타일을 따로 줄 수 있고, 선택한 자막의 스타일을 모든 자막에 적용 가능 |
| 내보내기 | "MP4로 내보내기"에 자막 포함 옵션. 구간 순서·배속에 맞춰 시간을 다시 계산하고 영상에 입힘. SRT 파일만 따로 받기도 가능 |

### 동작 흐름
```text
업로드 → 분석(ReVisionLLM) → 편집 화면
  → 말소리로 자막 만들기:  프론트 → 백엔드 /transcribe → GPU 서버 /transcribe/jobs(Whisper)
                            → (필요 시) 백엔드 /translate (OpenAI)
  → 시나리오대로 만들기:    프론트 → 백엔드 /suggest-subtitles (OpenAI)
  → 내보내기:               프론트 → 백엔드 /export → GPU 서버 /export (ffmpeg로 구간 이어붙이기 + 자막 입히기)
```

### 추가·변경된 API
| 위치 | 경로 | 설명 |
|---|---|---|
| GPU 서버 | `POST /transcribe/jobs`, `GET /transcribe/jobs/{id}` | Whisper 작업 시작/조회 (job 방식) |
| GPU 서버 | `POST /export` | 요청에 `subtitle_cues`, `subtitle_style` 추가. ASS 자막 파일을 만들어 ffmpeg로 입힘 |
| 백엔드 | `/transcribe/jobs`, `/transcribe/jobs/{id}` | GPU 서버로 중계 |
| 백엔드 | `POST /translate` | 자막 한국어 번역 (OpenAI) |
| 백엔드 | `POST /suggest-subtitles` | 시나리오 기반 자막 문구 생성 (OpenAI) |

OpenAI 키는 로컬 백엔드(`OPENAI_API_KEY`)에서만 사용하고 GPU 서버로는 보내지 않습니다.

### 편집 화면 공통
- 되돌리기/다시 실행(⌘/Ctrl + Z, ⌘/Ctrl + Shift + Z): 하이라이트 구간 편집, 배속·음소거, 삭제, 자막, 자막 기본 스타일이 대상. 끌기처럼 이어진 변경은 한 번으로 묶고, 추가·삭제처럼 한 번에 끝나는 작업은 각각 기록
- 파형 확대/축소(⌘/Ctrl + 스크롤, 버튼), AI 어시스턴트는 헤더 버튼으로 여닫는 오른쪽 열

## 2. 실행 방법 (현재 환경)

- **프론트엔드·백엔드**: 로컬에서 직접 실행(맥에 Docker 없음). Docker가 있으면 README의 `docker compose up -d --build`를 사용.
  - 백엔드는 `OPENAI_API_KEY`를 환경 변수로 받아야 번역·시나리오 자막이 동작합니다. `docker-compose.yml`에 전달 설정을 추가했습니다.
- **GPU 서버**(컨테이너 안, Python 3.10 필요):
  ```bash
  cd ~/ClipCraft/gpu-server
  SUBTITLE_FONTS_DIR=<폰트 폴더> WHISPER_MODEL_PATH=<faster-whisper-large-v3 폴더> python3 -m uvicorn server:app --host 0.0.0.0 --port 8001
  ```
  기본 `python3`(conda 3.9)로 실행하면 `TypeAlias` 임포트 오류가 납니다. 컨테이너가 꺼져 있으면 먼저 시작해야 하고, 재시작하면 서버를 다시 띄워야 합니다.
- **ReVision 구간 탐색 서비스**(기존 CLIP 검색 + Video-LLaVA 대체, 별도 프로세스, 포트 8002, 컨테이너 안): GPU 서버와 패키지 버전이 달라서(`transformers 4.41.2` 등) ReVision 전용 venv에서 따로 띄웁니다. 가중치와 코드는 `ClipCraft-AI/`에 있습니다.
  ```bash
  REVISION_ROOT=<ClipCraft-AI 경로> <ReVision venv>/bin/python gpu-server/revision/revision_server.py
  ```
  - GPU 서버는 이 서비스를 부릅니다. 서비스에 연결할 수 없으면 분석을 시작하지 않고 안내 문구를 반환합니다.
  - ReVision은 영어 질문 기준이라 로컬 백엔드가 시나리오를 영어로 바꿔 `queries_en`으로 함께 보냅니다(OpenAI 키가 없으면 원문으로 탐색).
- **로컬 ↔ GPU 서버 연결**: GPU 컨테이너의 8001 포트는 외부에 열려 있지 않아서 SSH 포트 포워딩(`localhost:8001`)으로 연결합니다.
- **설치 위치(GPU 컨테이너)**
  - Whisper 모델: `WHISPER_MODEL_PATH`로 지정 (`Systran/faster-whisper-large-v3`)
  - 자막 폰트: `SUBTITLE_FONTS_DIR`로 지정 (추가 언어용 Noto Sans JP·SC·Thai·Latin 포함, 나눔고딕, 고딕 A1, IBM Plex Sans KR, 나눔명조, 블랙한산스, 도현, 주아, 고운돋움, 나눔손글씨 펜 — 모두 무료 오픈 라이선스)
- 자막 폰트 id ↔ 폰트 이름은 GPU 서버 `SUBTITLE_FONTS`와 프론트 `SUBTITLE_FONT_OPTIONS`가 같아야 합니다.

측정값(TTS 샘플 기준): 7분 45초 한국어 음성의 Whisper 인식 약 14초.

## 3. ClipCraft-AI(ReVisionLLM + 오디오) 연동 검토

`ClipCraft-AI`를 기존 CLIP 검색 + VideoLLaVA 검증(현재는 제거됨) 대체로 쓸 수 있는지 검토했습니다(코드는 `.gitignore`로 제외, 별도 클론).

- 영상 + 문장 → 시작/끝 구간을 직접 예측하는 모델이라 출력 형태는 기존 분석 결과와 맞습니다. 다중 쿼리·feature 캐시 구조도 우리 흐름에 적합합니다.
- 막힌 점: 저장소에 **가중치가 없음**(R2 체크포인트, 공개 ReVisionLLM, Vicuna-7B, CLIP, CLAP), 패키지 버전이 GPU 서버 환경과 충돌(`torch 2.4.1`, `transformers 4.41.2` 등), 의미 캐시에 PostgreSQL + pgvector 필요.
- 품질 위험: 학습·평가가 Charades-STA(약 30초 실내 영상) 위주라 **긴 영상·요리 영상 성능이 검증되지 않음**, 영어 쿼리 전제, 비상업 연구용 라이선스.
- 다음 단계: 팀원에게 R2 체크포인트와 실행 환경을 받아 같은 샘플로 기존 방식과 비교한 뒤 결정.

## 4. 분석(구간 선택)

구간 탐색은 ReVisionLLM 하나로 처리합니다. 백엔드가 시나리오를 영어 질문으로 바꿔 GPU 서버로 보내고(`queries_en`), GPU 서버는 ReVision 서비스(`/ground`)에 질문마다 구간 하나를 요청합니다. 영어 질문이 없으면 한국어 원문으로 탐색하며 정확도가 크게 떨어집니다. 예전 CLIP 검색 + VideoLLaVA 검증 파이프라인은 코드에서 제거했습니다.

### 구간 탐색 엣지 케이스 (비슷한 장면 · 앞/뒤 관계)

- **비슷한 장면이 여러 개일 때**: ReVision은 창(`REVISION_WINDOW`, 기본 60초, 절반씩 겹침)마다 구간을 하나씩 예측한다. `/ground`는 창별 후보와 CLIP 점수를 `candidates`로 돌려주고, GPU 서버의 `scene_select.py`가 겹치는 후보를 합친 뒤(IoU 0.3 이상 또는 짧은 쪽 50% 이상 겹침), 1등과 점수 차이가 5% 이내인 후보만 `alternatives`로 남긴다(`SIMILAR_SCORE_RATIO`로 조절). 결과의 구간은 모델이 고른 그대로이고, 편집 화면은 `alternatives`가 있는 구간에만 "비슷한 장면 N개"를 보여 준다.
- **"~한 뒤에 / ~하기 전에"**: 백엔드가 시나리오를 찾을 장면(`queries_en`)과 기준 장면(`relations[].anchor`)으로 나눠 보낸다. GPU 서버는 기준 장면도 함께 찾아서, 조건(뒤/앞)을 만족하는 후보 중 최고점에 가깝고 시간상 가장 가까운 것을 고른다. 기준 장면을 못 찾으면 관계를 무시하고 질문만으로 찾고, 조건을 만족하는 후보가 없으면 못 찾은 것으로 본다.
- **캐시**: 후보는 질문 캐시(`query_cache.candidates`, JSONB)에도 저장돼서 같은 질문이나 비슷한 질문이 캐시에서 나와도 대안이 함께 나온다. 이 컬럼은 `ClipCraft-AI`(`revisionllm/multiquery/db.py`, `service.py`)에서 추가했고 서버가 뜰 때 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`로 만든다. 후보를 저장하기 전에 쌓인 캐시 행은 후보가 없어서 지웠다.
- **한계**: 후보는 창마다 하나뿐이라 60초 이하 영상에서는 대안이 나오지 않는다. 점수 기준(3%)은 실제 영상으로 아직 맞춰 보지 않았다.

## 5. 남은 일·알려진 한계

- 말소리가 없는 영상의 "소리 없음" 안내는 있으나, 영상 내용을 보고 만드는 자막(프레임 기반)은 UI에서 뺐음(백엔드 API는 남아 있음).
- 겹치는 자막은 자동 정리하지 않음. 편집 화면 미리보기에서는 선택한 자막을 우선 표시.
- 번역은 한국어 쪽만 지원.
- 인증·프로젝트 저장 등 [API_SPEC.md](API_SPEC.md)의 미구현 API는 그대로 남아 있음.

## 로그인·프로젝트 백엔드와 DB

- `backend/app/`에 회원가입·로그인(JWT, refresh 토큰 회전)과 프로젝트 CRUD(`/api/v1`)가 있다. 기존 분석·자막·채팅 API(`server.py`)는 그대로 두고 같은 앱에 라우터로 붙였다.
- DB는 `DATABASE_URL` 환경변수로 고른다. 비워 두면 `backend/data/clipcraft.db`(SQLite), 값이 있으면 그 DB를 쓴다. PostgreSQL 예: `DATABASE_URL=postgresql://사용자:비밀번호@호스트:5432/clipcraft` (드라이버 `psycopg`). 테이블은 첫 실행 때 자동 생성된다(마이그레이션 도구는 아직 없음).
- 운영에서는 `JWT_SECRET`을 반드시 바꾼다(기본값은 개발용).
- 아직 없는 것: 편집 상태 저장, 작업 기록, 분석 취소·재시도, 비밀번호 재설정 메일, 분석·번역·채팅 API의 로그인 검사.

## 내보내기(비동기)

- 내보내기는 작업 방식이다. `POST /export/jobs`로 시작하면 바로 `job_id`를 받고, `GET /export/jobs/{job_id}`로 진행률(0~100)과 상태(`queued`/`running`/`success`/`error`)를 물어보다가, 끝나면 `GET /export/jobs/{job_id}/download`로 영상을 받는다. 화면은 버튼에 진행률(%)을 보여 준다.
- GPU 서버(`gpu-server/server.py`)가 ffmpeg 작업을 백그라운드 스레드로 돌리고, 백엔드(`backend/server.py`)는 이 세 경로를 그대로 전달한다(다운로드는 받는 대로 흘려 보낸다).
- 작업 정보는 GPU 서버 메모리에 있어서 서버를 다시 시작하면 사라진다(화면에는 "서버가 다시 시작돼서 중단됐어요"로 안내). 끝난 결과 파일은 1시간 뒤 정리된다. 중간 임시 파일은 작업이 끝나면 바로 지운다.
- 예전 방식(`POST /export`, 끝날 때까지 기다렸다가 파일을 바로 받음)도 호환을 위해 남겨 뒀다.

