import json
import os
import threading

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app import models, project_chat, security, uploads
from app.database import get_db, init_db
from app.envelope import register_error_handlers
from app.routers import auth as auth_router
from app.routers import projects as projects_router
from app.routers import uploads as uploads_router
from app.routers.projects import ensure_project_gpu_video, ensure_project_owner
from app.project_purge import run_pending_purges
from app.projects_storage import save_project_video
from sqlalchemy.orm import Session
from edit_agent import make_graph, run_edit, thread_memory


app = FastAPI(title="ClipCraft Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 회원가입·로그인·프로젝트(/api/v1). 영상 분석 등 기존 경로는 그대로 둔다.
init_db()
register_error_handlers(app)
app.include_router(auth_router.router)
app.include_router(projects_router.router)
app.include_router(uploads_router.router)
# 지난번에 영상 서버에서 못 지운 것이 있으면 다시 지운다.
threading.Thread(target=run_pending_purges, daemon=True).start()

GPU_SERVER_URL = os.environ.get("GPU_SERVER_URL", "http://host.docker.internal:8001").rstrip("/")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
TRANSLATE_MODEL = os.environ.get("TRANSLATE_MODEL", "gpt-4o-mini")
TRANSLATE_BATCH_SIZE = 40
# 시연용 기능(캐시 없이 장면 찾기)을 쓸 계정의 이메일(쉼표로 구분). 비워 두면 아무에게도 보이지 않는다.
DEMO_USER_EMAILS = {email.strip().lower() for email in os.environ.get("DEMO_USER_EMAILS", "").split(",") if email.strip()}


def raise_upstream_error(response: httpx.Response) -> None:
    if response.is_success:
        return

    try:
        payload = response.json()
        detail = payload.get("detail") or payload.get("message") or payload.get("error")
    except ValueError:
        detail = response.text

    raise HTTPException(
        status_code=response.status_code,
        detail=detail or "GPU server request failed",
    )


@app.get("/health")
async def health():
    return {"status": "ok", "gpu_server_url": GPU_SERVER_URL}


@app.post("/analyze/jobs")
async def start_analyze_job(
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    project_name: str = Form(...),
    scenarios: str = Form(...),
    known_segments: str | None = Form(None),
    project_id: str | None = Form(None),
    current_user: models.User = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    upload_key, source = await incoming_video(video, upload_id, current_user)
    try:
        return await run_analyze_job(db, current_user, source, project_id, project_name, scenarios, known_segments)
    finally:
        uploads.discard_upload(upload_key)


async def run_analyze_job(db: Session, current_user: models.User, source: uploads.UploadedVideo, project_id: str | None, project_name: str, scenarios: str, known_segments: str | None) -> dict:
    store_project_video(db, current_user, project_id, source)
    data = {"project_name": project_name, "scenarios": scenarios}

    # GPU 서버의 ReVision은 영어 질문 기준이다. OpenAI 키는 이 백엔드에만 있으므로 여기서 번역해서 함께 보낸다.
    try:
        scenario_list = json.loads(scenarios)
    except ValueError:
        scenario_list = []
    # 추천으로 받은 장면은 이미 구간 시간(known_segments)을 알고 있어서 다시 찾지 않는다. 번역도 찾을 장면만 한다.
    known: list = []
    if known_segments:
        try:
            parsed = json.loads(known_segments)
            known = parsed if isinstance(parsed, list) else []
        except ValueError:
            known = []
        data["known_segments"] = json.dumps(known, ensure_ascii=False)

    if isinstance(scenario_list, list):
        to_find = [index for index in range(len(scenario_list)) if index >= len(known) or not known[index]]
        parsed = await scenarios_to_queries([scenario_list[index] for index in to_find]) if to_find else None
        if parsed and len(parsed[0]) == len(to_find):
            queries_en = list(scenario_list)
            relations: list[dict | None] = [None] * len(scenario_list)
            for index, query, relation in zip(to_find, *parsed):
                queries_en[index] = query
                relations[index] = relation
            data["queries_en"] = json.dumps(queries_en, ensure_ascii=False)
            if any(relations):
                data["relations"] = json.dumps(relations, ensure_ascii=False)

    response = await forward_video("/analyze/jobs", source, data)
    raise_upstream_error(response)
    return response.json()


@app.get("/analyze/jobs/{job_id}", dependencies=[Depends(security.get_current_user)])
async def get_analyze_job(job_id: str):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{GPU_SERVER_URL}/analyze/jobs/{job_id}")

    raise_upstream_error(response)
    return response.json()


async def project_title_en(project_name: str | None) -> str | None:
    """하이라이트 점수의 기준이 되는 영상 제목. 모델이 영어를 기대해서 프로젝트 이름을 영어로 바꿔 보낸다."""
    name = (project_name or "").strip()
    if not name:
        return None
    translated = await scenarios_to_english([name])
    return translated[0] if translated else None


async def incoming_video(video: UploadFile | None, upload_id: str | None, user: models.User) -> tuple[str, uploads.UploadedVideo]:
    """분석할 영상을 받는다. 조각 업로드(upload_id)를 쓰거나, 기존처럼 multipart로 바로 받는다."""
    if upload_id:
        return upload_id, uploads.get_upload(user.id, upload_id)
    if video is None:
        raise HTTPException(status_code=422, detail="영상 또는 upload_id가 필요해요.")
    temp_id = uploads.new_temp_upload(user.id, video.filename, video.content_type, await video.read())
    return temp_id, uploads.get_upload(user.id, temp_id)


def store_project_video(db: Session, user: models.User, project_id: str | None, source: uploads.UploadedVideo) -> None:
    """분석하려고 올린 영상을 프로젝트에 저장해 두어, 나중에 프로젝트를 열 때 다시 올리지 않게 한다."""
    if not project_id:
        return
    project = db.get(models.Project, project_id)
    if not project or project.user_id != user.id or project.deleted_at is not None:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없어요.")
    save_project_video(db, project, source.filename, source.content_type, source.path)


async def forward_video(path: str, source: uploads.UploadedVideo, data: dict) -> httpx.Response:
    with source.path.open("rb") as handle:
        files = {"video": (source.filename or "video.mp4", handle, source.content_type or "application/octet-stream")}
        async with httpx.AsyncClient(timeout=None) as client:
            return await client.post(f"{GPU_SERVER_URL}{path}", files=files, data=data)


@app.post("/recommend")
async def recommend_scenes(
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    project_name: str | None = Form(None),
    current_user: models.User = Depends(security.get_current_user),
):
    """영상을 보고 찾아볼 만한 장면을 추천한다. 검색은 하지 않는다."""
    data = {}
    if title_en := await project_title_en(project_name):
        data["title_en"] = title_en

    upload_key, source = await incoming_video(video, upload_id, current_user)
    try:
        response = await forward_video("/recommend", source, data)
    finally:
        uploads.discard_upload(upload_key)
    raise_upstream_error(response)
    return response.json()


@app.post("/highlights/jobs")
async def start_highlight_job(
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    project_name: str = Form(...),
    project_id: str | None = Form(None),
    current_user: models.User = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """시나리오 없이 영상 전체 길이에서 하이라이트 구간을 찾는 작업을 시작한다."""
    data = {"project_name": project_name}
    if title_en := await project_title_en(project_name):
        data["title_en"] = title_en

    upload_key, source = await incoming_video(video, upload_id, current_user)
    try:
        store_project_video(db, current_user, project_id, source)
        response = await forward_video("/highlights/jobs", source, data)
    finally:
        uploads.discard_upload(upload_key)
    raise_upstream_error(response)
    return response.json()


class FromProjectBody(BaseModel):
    project_id: str


async def start_job_from_project(kind: str, body: FromProjectBody, user: models.User, db: Session) -> dict:
    """저장된 프로젝트 영상으로 하이라이트 추출·시나리오 추천을 시작한다. 영상을 브라우저에서 다시 올리지 않는다."""
    project = db.get(models.Project, body.project_id)
    if not project or project.user_id != user.id or project.deleted_at is not None:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없어요.")

    video_path = await ensure_project_gpu_video(db, project.id)
    if not video_path:
        raise HTTPException(status_code=404, detail="이 프로젝트에 저장된 영상이 없어요. 영상을 다시 올려 주세요.")

    payload = {"video_path": video_path, "project_name": project.title}
    if title_en := await project_title_en(project.title):
        payload["title_en"] = title_en

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(f"{GPU_SERVER_URL}/{kind}/jobs/from-path", json=payload)

    raise_upstream_error(response)
    return {**response.json(), "video_path": video_path}


@app.post("/scenario/jobs")
async def start_scenario_job(
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    project_name: str = Form(...),
    project_id: str | None = Form(None),
    current_user: models.User = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """업로드 화면에서 올린 영상으로 시나리오 추천을 시작한다. 영상은 프로젝트에도 저장한다."""
    data = {"project_name": project_name}
    if title_en := await project_title_en(project_name):
        data["title_en"] = title_en

    upload_key, source = await incoming_video(video, upload_id, current_user)
    try:
        store_project_video(db, current_user, project_id, source)
        response = await forward_video("/scenario/jobs", source, data)
    finally:
        uploads.discard_upload(upload_key)
    raise_upstream_error(response)
    return response.json()


@app.post("/highlights/jobs/from-project")
async def start_highlight_job_from_project(body: FromProjectBody, current_user: models.User = Depends(security.get_current_user), db: Session = Depends(get_db)):
    return await start_job_from_project("highlights", body, current_user, db)


@app.post("/scenario/jobs/from-project")
async def start_scenario_job_from_project(body: FromProjectBody, current_user: models.User = Depends(security.get_current_user), db: Session = Depends(get_db)):
    return await start_job_from_project("scenario", body, current_user, db)


@app.get("/scenario/jobs/{job_id}", dependencies=[Depends(security.get_current_user)])
async def get_scenario_job(job_id: str):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{GPU_SERVER_URL}/scenario/jobs/{job_id}")

    raise_upstream_error(response)
    return response.json()


@app.get("/highlights/jobs/{job_id}", dependencies=[Depends(security.get_current_user)])
async def get_highlight_job(job_id: str):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{GPU_SERVER_URL}/highlights/jobs/{job_id}")

    raise_upstream_error(response)
    return response.json()


class ScenarioFindBody(BaseModel):
    video_path: str
    scenarios: list[str]
    no_cache: bool = False  # 시연 계정 전용: 캐시 없이 처음부터 인코딩해 찾는다


def is_demo_user(user: models.User) -> bool:
    return user.email.strip().lower() in DEMO_USER_EMAILS


@app.get("/analyze/scenarios/demo")
async def scenario_demo_access(current_user: models.User = Depends(security.get_current_user)):
    """편집 화면이 시연용 "캐시 없이 찾기" 버튼을 보일지 확인한다."""
    return {"enabled": is_demo_user(current_user)}


@app.post("/analyze/scenarios")
async def find_scenarios(body: ScenarioFindBody, current_user: models.User = Depends(security.get_current_user)):
    """편집 화면에서 시나리오를 더 추가할 때: 이미 올라간 영상에서 새 장면만 찾는다."""
    if body.no_cache and not is_demo_user(current_user):
        raise HTTPException(status_code=403, detail="시연 계정에서만 사용할 수 있는 기능입니다.")

    data: dict = {"video_path": body.video_path, "scenarios": body.scenarios, "no_cache": body.no_cache}
    if parsed := await scenarios_to_queries(body.scenarios):
        data["queries_en"] = parsed[0]
        if any(parsed[1]):
            data["relations"] = parsed[1]

    async with httpx.AsyncClient(timeout=None) as client:
        response = await client.post(f"{GPU_SERVER_URL}/analyze/scenarios", json=data)

    raise_upstream_error(response)
    return response.json()


@app.post("/analyze", dependencies=[Depends(security.get_current_user)])
async def analyze(request: Request):
    async with httpx.AsyncClient(timeout=None) as client:
        response = await client.post(
            f"{GPU_SERVER_URL}/analyze",
            content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )

    raise_upstream_error(response)
    return response.json()


@app.post("/transcribe/jobs", dependencies=[Depends(security.get_current_user)])
async def start_transcribe_job(request: Request):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{GPU_SERVER_URL}/transcribe/jobs",
            content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )

    raise_upstream_error(response)
    return response.json()


@app.get("/transcribe/jobs/{job_id}", dependencies=[Depends(security.get_current_user)])
async def get_transcribe_job(job_id: str):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{GPU_SERVER_URL}/transcribe/jobs/{job_id}")

    raise_upstream_error(response)
    return response.json()


class TranslateRequest(BaseModel):
    texts: list[str]
    target: str = "ko"


TRANSLATE_LANGUAGES = {
    "ko": "Korean",
    "en": "English",
    "ja": "Japanese",
    "zh": "Simplified Chinese",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "vi": "Vietnamese",
    "th": "Thai",
}


async def translate_batch(client: httpx.AsyncClient, texts: list[str], target: str) -> list[str]:
    """자막 여러 줄을 번역한다. 줄마다 번호 칸을 만들어 두어 줄이 합쳐지거나 빠지지 않게 하고,
    그래도 빈 칸이 생기면 반으로 나눠 다시 번역한다."""
    keys = [str(index) for index in range(1, len(texts) + 1)]
    numbered = "\n".join(f"{key}. {text}" for key, text in zip(keys, texts))
    response = await client.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
        json={
            "model": TRANSLATE_MODEL,
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "translations",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {key: {"type": "string"} for key in keys},
                        "required": keys,
                        "additionalProperties": False,
                    },
                },
            },
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"You translate video subtitles into natural, concise {TRANSLATE_LANGUAGES[target]}. "
                        "Keep the meaning and tone and keep proper nouns readable. "
                        "Use the everyday words a native speaker would actually say. Never use a rare, technical or "
                        "dictionary-style term when a common word works: replace it with the natural, simpler word even if "
                        'it is a little less precise (for example, translate the Korean "뚝배기" into English as "pot", '
                        'not "earthenware vessel"). Keep a culture-specific name only when it is widely known, like "kimchi". '
                        "Each numbered line is one subtitle on screen: put its translation under the same number. "
                        "A sentence may continue across lines; translate only the part on that line, and never leave a number empty."
                    ),
                },
                {"role": "user", "content": numbered},
            ],
        },
    )
    if not response.is_success:
        raise HTTPException(status_code=502, detail=f"번역 API 요청에 실패했습니다 ({response.status_code}).")

    try:
        data = json.loads(response.json()["choices"][0]["message"]["content"])
        translations = [str(data[key]) for key in keys]
    except (KeyError, IndexError, ValueError, TypeError):
        translations = []

    # 응답이 잘렸거나, 원문이 있는데 번역이 빈 줄이 있으면 반으로 나눠 다시 한다.
    if len(translations) != len(texts) or any(text.strip() and not done.strip() for text, done in zip(texts, translations)):
        if len(texts) == 1:
            raise HTTPException(status_code=502, detail="번역 응답을 해석하지 못했습니다.")
        middle = len(texts) // 2
        return await translate_batch(client, texts[:middle], target) + await translate_batch(client, texts[middle:], target)
    return translations


TEMPORAL_PROMPT = (
    "If a scene is described relative to another scene in time (Korean: ~후에, ~한 뒤에, ~다음에, ~직후, ~하고 나서 / "
    "~전에, ~하기 전, ~직전, ~이전), split it into the scene the user wants and the reference scene. "
    'Put the wanted scene in "query", the reference scene in "anchor" (same style as query), and set "relation" to '
    '"after" if the wanted scene happens after the reference scene, or "before" if it happens before it. '
    'Examples: "문을 연 후 들어가는 장면" -> {"query": "a person walks in", "relation": "after", '
    '"anchor": "a person opens a door"}; '
    '"들어가기 전에 문을 여는 장면" -> {"query": "a person opens a door", "relation": "before", '
    '"anchor": "a person walks in"}. '
    "If the user gives only the reference scene and does not say what happens before or after it "
    '(e.g. "문을 연 후의 장면", "문을 열기 전 장면"), never invent the wanted scene: set "query" to null, describe '
    'only the reference scene in "anchor", and still set "relation" ("after" for 후/뒤/직후/나서, "before" for 전/직전). '
    'Anything else (including 동안, 중에, or no time word) has "relation": null and "anchor": null. '
)


async def scenarios_to_queries(scenarios: list[str], with_relations: bool = True) -> tuple[list[str], list[dict | None]] | None:
    """시나리오 문장을 영상 탐색용 짧은 영어 문장으로 바꾼다. 실패하면 None(GPU 서버가 원문으로 대신 탐색).

    "~한 뒤에 / ~하기 전에" 같은 시간 관계가 있으면 찾을 장면(query)과 기준 장면(anchor)으로 나눈다.
    -> (영어 질문 목록, 같은 순서의 관계 목록). 관계가 없는 항목은 None, 있으면 {"type": "after"|"before", "anchor": "..."}."""
    if not OPENAI_API_KEY or not scenarios or not all(isinstance(item, str) for item in scenarios):
        return None

    numbered = "\n".join(f"{index + 1}. {text}" for index, text in enumerate(scenarios))
    system = (
        "You turn scene descriptions into short English queries for a video moment-retrieval model. "
        "Write one plain sentence per input that describes the visible action, in the style of "
        '"a person pours sauce into a bowl". Present tense, concrete, no quotes, no extra details, '
        "keep the original meaning. If an input is already English, keep it simple. "
    )
    if with_relations:
        system += (
            TEMPORAL_PROMPT
            + ' Reply with JSON only: {"queries": [{"query": "...", "relation": null, "anchor": null}, ...]} (query may be null only when relation is set) '
            "with exactly one object per input line, in order."
        )
    else:
        system += 'Reply with JSON only: {"queries": ["...", ...]} with exactly one entry per input line, in order.'

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
                json={
                    "model": TRANSLATE_MODEL,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": numbered}],
                },
            )
        response.raise_for_status()
        queries = json.loads(response.json()["choices"][0]["message"]["content"])["queries"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as error:
        print(f"[analyze] 시나리오 영어 변환 실패, 원문으로 탐색합니다: {error}")
        return None

    parsed = parse_query_items(queries, len(scenarios))
    if parsed is None:
        print("[analyze] 시나리오 영어 변환 결과의 줄 수가 맞지 않아 원문으로 탐색합니다.")
    return parsed


def parse_query_items(items, count: int) -> tuple[list[str], list[dict | None]] | None:
    """모델 응답의 queries를 (질문, 관계) 목록으로 바꾼다. 줄 수나 형식이 맞지 않으면 None."""
    if not isinstance(items, list) or len(items) != count:
        return None
    queries: list[str] = []
    relations: list[dict | None] = []
    for item in items:
        if isinstance(item, str):
            query, relation, anchor = item, None, None
        elif isinstance(item, dict):
            query, relation, anchor = item.get("query"), item.get("relation"), item.get("anchor")
        else:
            return None
        usable = relation in ("after", "before") and isinstance(anchor, str) and bool(anchor.strip())
        if isinstance(query, str) and query.strip():
            queries.append(query.strip())
            relations.append({"type": relation, "anchor": anchor.strip()} if usable else None)
        elif usable:
            # 찾을 장면을 말하지 않은 문장("~한 뒤의 장면"): 기준 장면의 바로 뒤/앞 구간을 쓴다.
            queries.append(anchor.strip())
            relations.append({"type": relation, "anchor": anchor.strip(), "adjacent": True})
        elif isinstance(anchor, str) and anchor.strip():
            # 방향을 알 수 없으면 기준 장면 자체를 찾는 일반 질문으로 본다(배치 전체를 버리지 않는다)
            queries.append(anchor.strip())
            relations.append(None)
        else:
            return None
    return queries, relations


async def scenarios_to_english(scenarios: list[str]) -> list[str] | None:
    """시나리오 문장(또는 프로젝트 이름)을 영어 문장으로만 바꾼다. 시간 관계는 나누지 않는다."""
    parsed = await scenarios_to_queries(scenarios, with_relations=False)
    return parsed[0] if parsed else None


@app.post("/translate", dependencies=[Depends(security.get_current_user)])
async def translate_to_korean(request: TranslateRequest):
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY가 설정되지 않아 번역할 수 없습니다.")
    if request.target not in TRANSLATE_LANGUAGES:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 번역 언어입니다: {request.target}")

    results: list[str] = []
    async with httpx.AsyncClient(timeout=60.0) as client:
        for start in range(0, len(request.texts), TRANSLATE_BATCH_SIZE):
            results.extend(await translate_batch(client, request.texts[start:start + TRANSLATE_BATCH_SIZE], request.target))
    return {"translations": results}


SUGGEST_BATCH_SIZE = 5
SUGGEST_MAX_ITEMS = 30
SUGGEST_MAX_FRAMES = 3
SUGGEST_MAX_FRAME_CHARS = 700_000
SUGGEST_BASES = {"scenario", "video"}


class SuggestItem(BaseModel):
    id: int
    scenario: str = ""
    title: str | None = None
    duration: float = 0
    frames: list[str] = []


class SuggestRequest(BaseModel):
    # scenario: 시나리오 문장만 근거로 / video: 영상 프레임만 근거로
    basis: str = "scenario"
    items: list[SuggestItem]


async def suggest_batch(client: httpx.AsyncClient, items: list[SuggestItem], basis: str) -> dict[int, str]:
    content: list[dict] = []
    for item in items:
        if basis == "video":
            label = f"클립 {item.id}"
            if item.duration:
                label += f" | 길이: {item.duration:.1f}초"
            content.append({"type": "text", "text": label})
            for frame in item.frames[:SUGGEST_MAX_FRAMES]:
                content.append({"type": "image_url", "image_url": {"url": frame, "detail": "low"}})
        else:
            label = f"클립 {item.id} | 시나리오: {item.scenario}"
            if item.title:
                label += f" | 제목: {item.title}"
            if item.duration:
                label += f" | 길이: {item.duration:.1f}초"
            content.append({"type": "text", "text": label})

    if basis == "video":
        grounding = (
            "각 클립의 프레임(시간 순서대로 여러 장)에서 실제로 보이는 인물, 행동, 장소, 분위기만 근거로 쓴다. "
            "프레임에 없는 인물 이름이나 사실은 지어내지 않는다. "
        )
    else:
        grounding = (
            "각 클립의 장면 설명을 자막으로 바꾼다. 장면 설명은 '~하는 장면' 꼴이므로 '장면'이라는 말을 빼고 현재형 평서문(~합니다, ~ㅂ니다)으로 쓴다. "
            "예: '키위를 자르는 장면' -> '키위를 자릅니다.', '여자가 잠에서 깨는 장면' -> '여자가 잠에서 깹니다.', '김치찌개가 끓는 장면' -> '김치찌개가 끓습니다.' "
            "설명에 없는 내용(감정, 분위기, 꾸미는 말, 상황)은 절대 덧붙이지 않고, 설명에 있는 동작·대상·장소는 빠뜨리지 않는다(예: '남자가 문을 열고 들어오는 장면' -> '남자가 문을 열고 들어옵니다.'). "
        )

    response = await client.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
        json={
            "model": TRANSLATE_MODEL,
            "temperature": 0 if basis != "video" else 0.7,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "너는 영상의 한국어 자막 문구를 쓰는 작가다. 클립마다 자막을 정확히 하나 쓴다. "
                        "자막은 한 줄이 기본이다. 공백 포함 14자를 넘을 때만 \\n으로 두 줄로 나누고(전체 28자 이내), 14자 이하면 줄바꿈 없이 쓴다. "
                        f"{grounding}"
                        'JSON으로만 답한다: {"captions": [{"id": 클립번호, "text": "자막"}, ...]}'
                    ),
                },
                {"role": "user", "content": content},
            ],
        },
    )
    if not response.is_success:
        raise HTTPException(status_code=502, detail=f"자막 추천 API 요청에 실패했습니다 ({response.status_code}).")

    try:
        captions = json.loads(response.json()["choices"][0]["message"]["content"])["captions"]
        return {int(entry["id"]): str(entry["text"]).strip() for entry in captions}
    except (KeyError, IndexError, ValueError, TypeError):
        raise HTTPException(status_code=502, detail="자막 추천 응답을 해석하지 못했습니다.")


@app.post("/suggest-subtitles", dependencies=[Depends(security.get_current_user)])
async def suggest_subtitles(request: SuggestRequest):
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY가 설정되지 않아 자막을 추천할 수 없습니다.")
    if request.basis not in SUGGEST_BASES:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 추천 기준입니다: {request.basis}")
    if not request.items or len(request.items) > SUGGEST_MAX_ITEMS:
        raise HTTPException(status_code=400, detail=f"구간은 1~{SUGGEST_MAX_ITEMS}개여야 합니다.")
    for item in request.items:
        for frame in item.frames:
            if not frame.startswith("data:image/jpeg;base64,") or len(frame) > SUGGEST_MAX_FRAME_CHARS:
                raise HTTPException(status_code=400, detail="프레임은 700KB 이하의 JPEG data URL이어야 합니다.")

    # 영상 기준은 프레임이 있는 클립만, 시나리오 기준은 시나리오 문장이 있는 클립만 보낸다.
    usable = [item for item in request.items if (item.frames if request.basis == "video" else item.scenario.strip())]
    if not usable:
        raise HTTPException(status_code=400, detail="추천에 쓸 수 있는 " + ("프레임이" if request.basis == "video" else "시나리오가") + " 없습니다.")

    suggestions: dict[int, str] = {}
    async with httpx.AsyncClient(timeout=90.0) as client:
        for start in range(0, len(usable), SUGGEST_BATCH_SIZE):
            suggestions.update(await suggest_batch(client, usable[start:start + SUGGEST_BATCH_SIZE], request.basis))

    return {"suggestions": [{"id": item.id, "text": suggestions[item.id]} for item in usable if suggestions.get(item.id)]}


@app.post("/export", dependencies=[Depends(security.get_current_user)])
async def export_video(request: Request):
    async with httpx.AsyncClient(timeout=None) as client:
        response = await client.post(
            f"{GPU_SERVER_URL}/export",
            content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )

    raise_upstream_error(response)
    headers = {}
    if content_disposition := response.headers.get("content-disposition"):
        headers["content-disposition"] = content_disposition
    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "video/mp4"),
        headers=headers,
    )


@app.post("/export/jobs", dependencies=[Depends(security.get_current_user)])
async def start_export_job(request: Request):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{GPU_SERVER_URL}/export/jobs",
            content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )

    raise_upstream_error(response)
    return response.json()


@app.get("/export/jobs/{job_id}", dependencies=[Depends(security.get_current_user)])
async def get_export_job(job_id: str):
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{GPU_SERVER_URL}/export/jobs/{job_id}")

    raise_upstream_error(response)
    return response.json()


@app.get("/export/jobs/{job_id}/download", dependencies=[Depends(security.get_current_user)])
async def download_export_job(job_id: str):
    # 결과 영상은 크기가 커서 한꺼번에 메모리에 올리지 않고 받는 대로 흘려 보낸다.
    client = httpx.AsyncClient(timeout=None)
    upstream = await client.send(client.build_request("GET", f"{GPU_SERVER_URL}/export/jobs/{job_id}/download"), stream=True)
    if not upstream.is_success:
        await upstream.aread()
        await client.aclose()
        raise_upstream_error(upstream)

    async def stream():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    headers = {}
    if content_disposition := upstream.headers.get("content-disposition"):
        headers["content-disposition"] = content_disposition
    if content_length := upstream.headers.get("content-length"):
        headers["content-length"] = content_length
    return StreamingResponse(stream(), media_type=upstream.headers.get("content-type", "video/mp4"), headers=headers)


class ChatClip(BaseModel):
    id: int
    scenario: str = ""
    title: str | None = None
    start: float
    end: float
    speed: float = 1
    muted: bool = False
    # 이 클립에 붙은 자막 문구(있으면). "자막 위로" 같은 말의 맥락으로 쓴다.
    subtitle: str | None = None


class ChatEditRequest(BaseModel):
    thread_id: str
    message: str
    clips: list[ChatClip]
    video_duration: float = 0
    # 확인 질문에 대한 버튼 응답. 글자로 "응"/"아니"를 보내도 같은 결과다.
    confirm: bool | None = None
    # 저장된 프로젝트면 이전 대화를 이어받고, 이번 대화도 프로젝트에 남긴다.
    project_id: str | None = None


_edit_graph = None


@app.post("/chat/edit")
async def chat_edit(
    request: ChatEditRequest,
    current_user: models.User = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    global _edit_graph
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY가 설정되지 않아 채팅 편집을 쓸 수 없습니다.")
    if not request.message.strip() and request.confirm is None:
        raise HTTPException(status_code=400, detail="message가 비어 있습니다.")
    if _edit_graph is None:
        _edit_graph = make_graph({"api_key": OPENAI_API_KEY, "model": os.environ.get("CHAT_EDIT_MODEL", TRANSLATE_MODEL)})
    memory = None
    if request.project_id:
        ensure_project_owner(db, current_user, request.project_id)
        memory = project_chat.load_memory(db, request.project_id)
    db.close()  # AI의 답을 기다리는 동안 DB 연결을 붙잡지 않는다
    result = await run_edit(
        _edit_graph,
        request.thread_id,
        request.message,
        [clip.model_dump() for clip in request.clips],
        request.video_duration,
        request.confirm,
        memory,
    )
    if request.project_id and db.get(models.Project, request.project_id):  # 답하는 사이에 삭제됐으면 남기지 않는다
        project_chat.save_memory(db, request.project_id, await thread_memory(_edit_graph, request.thread_id))
    return result


STT_MODEL = os.environ.get("STT_MODEL", "whisper-1")
STT_MAX_BYTES = 10 * 1024 * 1024


@app.post("/chat/transcribe", dependencies=[Depends(security.get_current_user)])
async def chat_transcribe(audio: UploadFile = File(...), language: str = Form("ko")):
    """채팅 편집용 음성 -> 글자. 브라우저 녹음(Chrome webm, Safari mp4)을 그대로 Whisper에 보낸다."""
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY가 설정되지 않아 음성 인식을 쓸 수 없습니다.")
    data = await audio.read()
    if not data:
        raise HTTPException(status_code=400, detail="녹음된 소리가 없습니다.")
    if len(data) > STT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="녹음이 너무 깁니다. 짧게 나눠서 말해 주세요.")

    content_type = (audio.content_type or "").split(";")[0] or "audio/webm"
    extension = "m4a" if "mp4" in content_type or "m4a" in content_type or "aac" in content_type else "ogg" if "ogg" in content_type else "wav" if "wav" in content_type else "webm"
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
            # 편집 용어를 미리 알려 주면 "클립 2"를 "클립 이에"로 듣는 식의 오인식이 줄어든다
            data={"model": STT_MODEL, "language": language, "temperature": "0", "prompt": "영상 편집 명령. 클립 1, 클립 2, 클립 3, 자막, 배속, 음소거, 삭제, 장면, 맨 뒤로"},
            files={"file": (f"voice.{extension}", data, content_type)},
        )
    if not response.is_success:
        print(f"[chat-transcribe] {response.status_code} {content_type} {len(data)}B: {response.text[:300]}")
        raise HTTPException(status_code=502, detail=f"음성 인식 요청에 실패했습니다 ({response.status_code}).")
    return {"text": str(response.json().get("text", "")).strip()}
