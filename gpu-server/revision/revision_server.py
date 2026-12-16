"""ReVisionLLM 구간 탐색 서비스 (별도 프로세스).

GPU 서버(server.py)와 파이썬 패키지 버전이 달라서(transformers 4.41.2 등) 같은 프로세스에 넣지 않고,
ReVision 환경(별도 venv)에서 따로 띄운 뒤 HTTP로 부른다.

    REVISION_ROOT=<ClipCraft-AI 경로> <ReVision venv>/bin/python revision_server.py

POST /ground  {"video_path": "...", "queries": ["영어 질문", ...], "window": 60(선택, 초), "no_cache": false(선택, 시연용)}
           -> {"duration": 12.3, "results": [{"query": "...", "start": 1.0, "end": 4.5,
                                              "candidates": [{"start","end","score"}, ...](창마다 하나. 없을 수 있음)} | null, ...],
               "timing": {"features_sec": 0.1, "ground_sec": 3.2, "features_source": "memory" | "db_cache" | "encoded",
                          "query_cache_hits": 0}}
POST /highlights {"video_path": "...", "title": "영어 제목(선택)"}
           -> {"duration": 298.0, "highlights": [{"id": 1, "start": 8.0, "end": 20.0, "label": "..."}]}
POST /recommend  {"video_path": "...", "title": "영어 제목(선택)"}
           -> {"scenes": ["재료 손질", ...]}
GET  /progress?id=<request_id> -> {"stage": "clip", "sub": 0.4, "fraction": 0.22, "detail": "3/9", "done": false}
GET  /health  -> {"status": "ok"}

한 번에 한 요청만 처리한다(모델 generate가 스레드 안전하지 않음). 127.0.0.1에서만 연다.
"""
import json
import gc
import os
import shutil
import re
import sys
import threading
import time
from collections import OrderedDict
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

if not os.environ.get("REVISION_ROOT"):
    raise SystemExit("REVISION_ROOT 환경 변수에 ClipCraft-AI 경로를 지정하세요.")
ROOT = os.path.abspath(os.environ["REVISION_ROOT"])
HOST = os.environ.get("REVISION_HOST", "127.0.0.1")
PORT = int(os.environ.get("REVISION_PORT", "8002"))
FEATURE_CACHE_SIZE = int(os.environ.get("REVISION_FEATURE_CACHE", "2"))
# 모델이 한 번에 보는 창 길이(초). 영상이 이보다 짧으면 영상 전체를 창 1개로 보고, 길면 절반씩 겹치는 창으로 나눈다.
DEFAULT_WINDOW = int(os.environ.get("REVISION_WINDOW", "60"))

os.chdir(ROOT)  # ReVision 코드가 상대 경로를 쓴다
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import torch  # noqa: E402
import ffmpeg  # noqa: E402

import revisionllm.multiquery.grounder as grounder_module  # noqa: E402
from revisionllm.multiquery.config import CacheConfig  # noqa: E402
from revisionllm.multiquery.grounder import Grounder, model_args, norm_sentence  # noqa: E402
from revisionllm.data.audio_pipeline.extract_clip import ClipFrameExtractor  # noqa: E402
from revisionllm.data.audio_pipeline.extract_clap import ClapAudioExtractor  # noqa: E402
from revisionllm.data.feature_extraction.clip_extractor import ClipFeatureExtractor  # noqa: E402
from revisionllm.editing.db import EditDB  # noqa: E402
from revisionllm.multiquery.feature_cache import FeatureCache, VideoFeatures, probe_duration  # noqa: E402
from revisionllm.multiquery.service import MultiQueryGrounder, model_version_of  # noqa: E402

from progress import tracker  # noqa: E402

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # gpu-server/의 공용 모듈
from gpu_lock import gpu_lock  # noqa: E402

CLIP_PT = os.path.join(ROOT, "checkpoints/clip/ViT-L-14.pt")
VICUNA = os.path.join(ROOT, "checkpoints/vicuna-7b-v1.5")
STAGE2 = os.path.join(ROOT, "checkpoints/audio_charades_long/stageB_R2_seed0")
STAGE1_PROJ = os.path.join(ROOT, "checkpoints/vtimellm-vicuna-v1-5-7b-stage1/mm_projector.bin")
CLIP_ADAPTER = os.path.join(ROOT, "checkpoints/public/chapters_stage1_sparse/non_lora_trainables.bin")

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
cfg = CacheConfig()
lock = threading.Lock()


class ReportingClipFrameExtractor(ClipFrameExtractor):
    """ClipFrameExtractor와 같은 계산에 진행 보고만 더했다: 디코딩 → 배치별 CLIP 인코딩."""

    @torch.no_grad()
    def __call__(self, video_path: str) -> np.ndarray:
        tracker.report("decode", 0.0, "영상을 프레임으로 푸는 중")
        frames = self.loader.read_uint8(video_path)  # (T, 224, 224, 3) uint8
        if frames is None or frames.ndim != 4 or frames.shape[0] == 0:
            raise RuntimeError(f"could not decode {video_path}")
        tracker.report("decode", 1.0)
        batches = int(math.ceil(frames.shape[0] / self.batch_size))
        out = []
        for b in range(batches):
            x = torch.from_numpy(frames[b * self.batch_size:(b + 1) * self.batch_size]).to(self.device)
            x = x.permute(0, 3, 1, 2).float()
            x = (x / 255.0 - self.mean) / (self.std + 1e-8)
            out.append(self.model.encode_image(x.to(self.dtype)).float().cpu())
            tracker.report("clip", (b + 1) / batches, f"{b + 1}/{batches}")
        return torch.cat(out, dim=0).numpy().astype(np.float16)


class CandidateGrounder(Grounder):
    """Grounder와 같은 선택을 하되, 창마다 나온 후보 구간과 점수도 질문별로 남겨 둔다.

    창(window)마다 모델이 구간을 하나씩 예측하므로, 영상이 창보다 길면 질문당 후보가 여러 개 나온다.
    기존 _best는 그중 최고점 하나만 돌려주고 나머지를 버렸다."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.candidates = {}   # 마지막 ground_many의 {문장: [{"start","end","score"}, ...]}
        self._collected = []

    def _best(self, pv, answers, qc):
        frames, _, _ = grounder_module.iou(answers, (0.0, 1.0), grounder_module.NUM_FRAMES, pv.num_frames_video, [], False)
        scored = []
        for k, (f, t) in frames.items():
            p = pv.features[k][f:t + 1]
            p = p / p.norm(dim=0, keepdim=True)
            if self.topk_pool:
                p = grounder_module._topk_pooling(qc[None], p[None], min(p.shape[0], 3))[0]
                sc = torch.einsum('bd,d->b', p, qc)
            else:
                sc = torch.einsum('bd,d->b', p, qc).mean()
            scored.append((k, f, t, sc.item()))
        if not scored:
            self._collected.append([])
            return None
        frames_per_window = grounder_module.NUM_FRAMES // 2
        to_sec = lambda g: float(min(max(g / pv.num_frames_video * pv.duration, 0.0), pv.duration))
        self._collected.append([
            {"start": to_sec(k * frames_per_window + f), "end": to_sec(k * frames_per_window + t), "score": sc}
            for k, f, t, sc in scored
        ])
        m = max(item[3] for item in scored)       # 원래 _best와 같은 선택: 최대값으로 나눈 점수가 가장 큰 창
        k, f, t, _ = max(scored, key=lambda item: item[3] / m)
        return to_sec(k * frames_per_window + f), to_sec(k * frames_per_window + t)

    def ground_many(self, pv, queries, batch=grounder_module.BATCH):
        self._collected = []
        segments = super().ground_many(pv, queries, batch)
        # _best는 질문 순서대로 한 번씩 불린다
        self.candidates = {sentence: found for (sentence, _, _), found in zip(queries, self._collected)}
        return segments


# ground_many의 행(질문 x 창) 묶음마다 모델을 한 번 돌린다. 한 묶음이 끝날 때마다 처리한 행 수를 보고한다.
_rows = {"done": 0, "total": 1}
_original_inference = grounder_module.inference


def _reporting_inference(model, feat, qt, prompts, *args, **kwargs):
    result = _original_inference(model, feat, qt, prompts, *args, **kwargs)
    _rows["done"] += len(prompts)
    tracker.report("ground", _rows["done"] / max(1, _rows["total"]), f"{min(_rows['done'], _rows['total'])}/{_rows['total']}")
    return result


grounder_module.inference = _reporting_inference


class ReportingClap:
    """ClapAudioExtractor와 같은 계산에 진행 보고만 더했다."""

    def __init__(self, extractor):
        self.extractor = extractor

    def __call__(self, path):
        tracker.report("audio", 0.0, "오디오 특징을 뽑는 중")
        audio = self.extractor(path)
        tracker.report("audio", 1.0)
        return audio


class FeatureStore:
    """영상 특징(CLIP 프레임 + CLAP 오디오)을 DB와 디스크에 저장해 두고 돌려 준다.

    영상 파일의 SHA-256으로 영상을 알아보므로, 같은 영상을 다시 올리면(임시 파일 경로가 달라도) 다시 추출하지 않는다.
    특징 파일은 CacheConfig.cache_dir(vision.npy / audio.npy), 영상·결과 기록은 PostgreSQL(video, query_cache, edit_result)에 있다.
    이미 올라와 있는 추출기를 그대로 쓰므로 모델을 한 번 더 올리지 않는다.
    """

    def __init__(self, db, clip_frames, clap):
        self.cache = FeatureCache(cfg, db, CLIP_PT)
        self.cache._clip, self.cache._clap = clip_frames, ReportingClap(clap)
        self._recent = OrderedDict()  # (path, size, mtime_ns) -> VideoFeatures: 같은 파일의 해시를 다시 계산하지 않으려는 작은 기억
        self.last_source = None  # 마지막 get()이 특징을 어디서 가져왔는지(소요 시간 표시용)

    def get(self, path):
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        feats = self._recent.get(key)
        self.last_source = "memory"
        if feats is None:
            feats = self.cache.get(path)  # 해시 → DB 조회 → 없으면 추출해서 저장
            self.last_source = "db_cache" if feats.cache_hit else "encoded"
            print(f"[revision] features for {os.path.basename(path)}: {'DB cache hit' if feats.cache_hit else 'extracted and stored'}", flush=True)
            self._recent[key] = feats
            while len(self._recent) > FEATURE_CACHE_SIZE:
                self._recent.popitem(last=False)
        else:
            self._recent.move_to_end(key)
        for stage in ("decode", "clip", "audio"):  # 캐시에서 가져왔다면 이 단계들은 건너뛴 것이다
            tracker.report(stage, 1.0)
        return feats

    def forget(self, video_hash):
        """영상 기록(질문·편집 결과는 함께 지워진다)과 특징 파일을 지운다."""
        self.cache.db.conn.execute("DELETE FROM video WHERE video_hash=%s", (video_hash,))
        folder = self.cache._paths(video_hash)[0]
        if os.path.isdir(folder):
            shutil.rmtree(folder)
        self._recent.clear()

    def encode_fresh(self, path):
        """캐시를 읽지도 쓰지도 않고 영상을 처음부터 인코딩한다(캐시 효과 비교 시연용)."""
        vision, audio = self.cache._extract(path)
        return VideoFeatures(None, None, vision, audio, probe_duration(path), False)


class Engine:
    def __init__(self):
        t0 = time.time()
        self.clip_frames = ReportingClipFrameExtractor(CLIP_PT, fps=cfg.feature_fps, device=DEVICE)
        self.clap = ClapAudioExtractor(cfg.clap_name, hop_sec=cfg.audio_hop_sec, device=DEVICE)
        self.text = ClipFeatureExtractor(framerate=30, size=224, centercrop=True,
                                         model_name_or_path=CLIP_PT, device=DEVICE)
        self.grounder = CandidateGrounder(model_args(CLIP_PT, VICUNA, STAGE2, STAGE1_PROJ, CLIP_ADAPTER, cfg), cfg)

        # 질문 x 창 행을 모델에 넣는 묶음(ground_many)이 시작될 때 이번에 처리할 행 수를 알려 둔다(진행률용).
        original_ground_many = self.grounder.ground_many

        def ground_many(prepared, items, *args, **kwargs):
            _rows["done"], _rows["total"] = 0, max(1, len(items) * int(prepared.features.shape[0]))
            return original_ground_many(prepared, items, *args, **kwargs)

        self.grounder.ground_many = ground_many

        # DB 특징 저장 + 시맨틱 캐시 + 여러 질문 배치 처리 (ClipCraft-AI의 multiquery 모듈)
        self.db = EditDB(cfg.dsn, cfg.embedding_dim)
        self.store = FeatureStore(self.db, self.clip_frames, self.clap)
        self.multiquery = MultiQueryGrounder(cfg, CLIP_PT, self.grounder, model_version_of(STAGE2), db=self.db,
                                             text=self._encode_text, query_batch=grounder_module.BATCH)
        self.multiquery.features = self.store
        self._editing = None
        print(f"[revision] models loaded in {time.time() - t0:.1f}s on {DEVICE}; DB cache on", flush=True)

    def _encode_text(self, sentence):
        tokens, eot = self.text.encode_text([sentence])
        return tokens[0].float().cpu().numpy(), eot[0].float().cpu().numpy()

    @property
    def editing(self):
        """하이라이트·추천 엔진. UniVTG를 올려야 해서 처음 요청이 올 때 만든다."""
        if self._editing is None:
            from editing_api import EditingEngine
            self._editing = EditingEngine(self, cfg, CLIP_PT, tracker.report)
        return self._editing

    def ground(self, path, queries):
        """영상 특징은 DB 캐시를, 질문은 시맨틱 캐시(비슷한 질문의 이전 결과)를 먼저 본다. 나머지 질문은 한 묶음으로 모델에 넣는다.

        결과마다 창별 후보 구간도 함께 돌려준다. 후보는 질문 캐시(query_cache.candidates)에도 저장돼 있어서
        캐시에서 나온 결과에도 있다(후보 저장 이전에 쌓인 캐시 행만 후보가 없다)."""
        started = time.time()
        duration = self.store.get(path).duration
        source, features_done = self.store.last_source, time.time()
        results = self.multiquery.run(path, queries)
        timing = self._timing(started, features_done, source, sum(r.source == "semantic_cache" for r in results))
        tracker.report("ground", 1.0)
        for r in results:
            print(f"[revision] {r.query!r}: {r.source}" + (f" (sim {r.similarity:.3f}, ~ {r.matched_query!r})" if r.source == "semantic_cache" and r.similarity else ""), flush=True)
        return duration, [None if r.start_time is None else self._found(r) for r in results], timing

    def _found(self, r):
        found = {"query": r.query, "start": r.start_time, "end": r.end_time, "source": r.source}
        if r.candidates:
            found["candidates"] = _rounded(r.candidates)
        return found

    def ground_without_cache(self, path, queries):
        """시연용: 특징 캐시와 질문 캐시를 모두 건너뛰고, 결과도 저장하지 않는다(이후의 일반 요청에 영향이 없다)."""
        started = time.time()
        feats = self.store.encode_fresh(path)
        features_done = time.time()
        prepared = self.grounder.prepare(feats)
        items = [(sentence, *self._encode_text(sentence)) for sentence in map(norm_sentence, queries)]
        segments = self.grounder.ground_many(prepared, items, grounder_module.BATCH)
        timing = self._timing(started, features_done, "encoded", 0)
        tracker.report("ground", 1.0)
        for query, segment in zip(queries, segments):
            print(f"[revision] {query!r}: no_cache -> {segment}", flush=True)
        found = []
        for q, sentence, seg in zip(queries, map(norm_sentence, queries), segments):
            if seg is None:
                found.append(None)
                continue
            item = {"query": q, "start": seg[0], "end": seg[1], "source": "grounding"}
            if self.grounder.candidates.get(sentence):
                item["candidates"] = _rounded(self.grounder.candidates[sentence])
            found.append(item)
        return feats.duration, found, timing

    @staticmethod
    def _timing(started, features_done, features_source, query_cache_hits):
        return {"features_sec": round(features_done - started, 2), "ground_sec": round(time.time() - features_done, 2),
                "features_source": features_source, "query_cache_hits": query_cache_hits}


def _rounded(candidates):
    return [{"start": round(c["start"], 2), "end": round(c["end"], 2), "score": round(c["score"], 4)} for c in candidates]


engine = None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send(200, {"status": "ok", "device": DEVICE})
        elif parsed.path == "/progress":
            request_id = (parse_qs(parsed.query).get("id") or [""])[0]
            state = tracker.get(request_id)
            self._send(200 if state else 404, state or {"error": "unknown request id"})
        else:
            self._send(404, {"error": "not found"})

    def _editing_request(self):
        """/highlights, /recommend: 같은 GPU와 영상 특징을 쓰므로 /ground와 같은 잠금 안에서 한 번에 하나씩 처리한다."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            path = body.get("video_path")
            title = body.get("title")
            request_id = body.get("request_id") if isinstance(body.get("request_id"), str) else None
            if not isinstance(path, str) or not os.path.isfile(path):
                self._send(400, {"error": f"video_path not found: {path}"})
                return
            if title is not None and not isinstance(title, str):
                self._send(400, {"error": "title must be a string"})
                return
            with lock, gpu_lock():  # gpu_lock: Whisper(GPU 서버)와 겹치지 않게
                started = time.time()
                tracker.begin(request_id, "highlights" if self.path == "/highlights" else "recommend")
                try:
                    if self.path == "/highlights":
                        result = engine.editing.highlights(path, title)
                    elif self.path == "/scenario":
                        result = engine.editing.scenario(path, title)
                    else:
                        result = {"scenes": engine.editing.recommend(path, title)}
                finally:
                    tracker.finish()
                    gc.collect()
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
            print(f"[revision] {self.path} on {os.path.basename(path)} in {time.time() - started:.1f}s", flush=True)
            self._send(200, result)
        except Exception as error:
            import traceback
            traceback.print_exc()
            self._send(500, {"error": str(error)})

    def _forget_request(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            video_hash = json.loads(self.rfile.read(length) or b"{}").get("video_hash")
            if not isinstance(video_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", video_hash):
                self._send(400, {"error": "video_hash must be a SHA-256 hex string"})
                return
            with lock:  # 같은 DB 연결과 특징 파일을 쓰는 분석이 끝난 뒤에 지운다
                engine.store.forget(video_hash)
                if engine._editing is not None:
                    engine._editing.service._rep.clear()
            print(f"[revision] forgot video {video_hash[:12]}", flush=True)
            self._send(200, {"forgotten": True})
        except Exception as error:
            import traceback
            traceback.print_exc()
            self._send(500, {"error": str(error)})

    def do_POST(self):
        if self.path == "/forget":
            self._forget_request()
            return
        if self.path in ("/highlights", "/recommend", "/scenario"):
            self._editing_request()
            return
        if self.path != "/ground":
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            path = body.get("video_path")
            queries = body.get("queries")
            if not isinstance(path, str) or not os.path.isfile(path):
                self._send(400, {"error": f"video_path not found: {path}"})
                return
            if not isinstance(queries, list) or not queries or not all(isinstance(q, str) and q.strip() for q in queries):
                self._send(400, {"error": "queries must be a non-empty list of strings"})
                return
            request_id = body.get("request_id") if isinstance(body.get("request_id"), str) else None
            window = body.get("window", DEFAULT_WINDOW)
            if isinstance(window, bool) or not isinstance(window, int) or not 10 <= window <= 2000:
                self._send(400, {"error": "window must be an integer between 10 and 2000 (seconds)"})
                return
            no_cache = body.get("no_cache", False)
            if not isinstance(no_cache, bool):
                self._send(400, {"error": "no_cache must be true or false"})
                return
            with lock, gpu_lock():  # gpu_lock: Whisper(GPU 서버)와 겹치지 않게
                started = time.time()
                grounder_module.DEBUG_WINDOW = window
                tracker.begin(request_id, "ground")
                try:
                    duration, results, timing = (engine.ground_without_cache if no_cache else engine.ground)(path, queries)
                finally:
                    tracker.finish()
                    # 같은 GPU를 쓰는 Whisper(자동 자막)가 올라갈 수 있게 요청이 끝나면 임시 메모리를 반환한다.
                    gc.collect()
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
            print(f"[revision] {len(queries)} queries on {os.path.basename(path)} "
                  f"({duration:.1f}s video, window {window}s) in {time.time() - started:.1f}s "
                  f"(features {timing['features_sec']}s {timing['features_source']}, ground {timing['ground_sec']}s)", flush=True)
            self._send(200, {"duration": duration, "results": results, "timing": timing})
        except Exception as error:
            import traceback
            traceback.print_exc()
            self._send(500, {"error": str(error)})

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    with gpu_lock():
        engine = Engine()
    print(f"[revision] listening on http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()  # /health, /progress는 처리 중에도 응답한다
