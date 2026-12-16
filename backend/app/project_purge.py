"""프로젝트 영구 삭제: DB 기록과 이 서버의 파일, 영상 서버의 임시 사본·분석 캐시까지 지운다.

지난 방식(삭제 표시만 함)으로 남아 있는 프로젝트를 모두 지우려면:  python -m app.project_purge
"""
import hashlib
import json
import os
import shutil
import threading
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from . import models
from .database import DATA_DIR, SessionLocal
from .dedup import CACHE_DIR as FINGERPRINT_DIR
from .projects_storage import FRAME_DIR, video_file

GPU_SERVER_URL = os.environ.get("GPU_SERVER_URL", "http://host.docker.internal:8001").rstrip("/")
# 영상 서버가 같은 영상을 분석하는 중이면 끝난 뒤에 지우므로 오래 기다린다.
PURGE_TIMEOUT_SECONDS = 1900
_running = threading.Lock()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _content_in_use(db: Session, sha256: str, size: int, excluding: str | None = None) -> bool:
    """삭제하지 않은 다른 프로젝트가 같은 내용의 영상을 쓰는지. 사본과 분석 캐시는 영상 내용별로 하나라 함께 쓴다."""
    query = (
        db.query(models.ProjectData)
        .join(models.Project, models.Project.id == models.ProjectData.project_id)
        .filter(models.Project.deleted_at.is_(None))
    )
    if excluding:
        query = query.filter(models.ProjectData.project_id != excluding)
    for row in query.all():
        path = video_file(row)
        if path is not None and path.stat().st_size == size and _sha256(path) == sha256:
            return True
    return False


def delete_project_permanently(db: Session, project: models.Project) -> None:
    """되돌릴 수 없다. 영상 서버에서 지울 것은 기록해 두며, run_pending_purges()가 지운다."""
    project_id = project.id
    row = db.get(models.ProjectData, project_id)
    stored = video_file(row)
    storage_path = row.video_storage_path if row else None

    purge: dict = {"sha256": None, "size": None, "video_paths": []}
    if stored is not None:
        sha256, size = _sha256(stored), stored.stat().st_size
        if not _content_in_use(db, sha256, size, excluding=project_id):
            purge.update(sha256=sha256, size=size)
    if row and row.gpu_video_path:
        shared = db.query(models.ProjectData).filter(
            models.ProjectData.gpu_video_path == row.gpu_video_path, models.ProjectData.project_id != project_id).first()
        if shared is None:
            purge["video_paths"] = [row.gpu_video_path]
    if purge["sha256"] or purge["video_paths"]:
        db.add(models.PendingPurge(payload=json.dumps(purge)))

    for model in (models.ProjectChat, models.ProjectData):
        db.query(model).filter(model.project_id == project_id).delete()
    db.delete(project)
    db.commit()

    # DB에서 지운 뒤에 파일을 지운다(중간에 실패해도 사라진 파일을 가리키는 프로젝트가 남지 않게).
    if storage_path:
        video = DATA_DIR / storage_path
        video.unlink(missing_ok=True)
        (FINGERPRINT_DIR / f"{video.name}.json").unlink(missing_ok=True)
    shutil.rmtree(FRAME_DIR / project_id, ignore_errors=True)


def run_pending_purges() -> None:
    """기록해 둔 사본·분석 캐시를 영상 서버에서 지운다. 실패한 것은 남겨 두고 다음에 다시 시도한다."""
    if not _running.acquire(blocking=False):
        return  # 이미 도는 쪽이 새로 생긴 것까지 처리한다
    try:
        tried: set[str] = set()
        while True:
            with SessionLocal() as db:
                jobs = db.query(models.PendingPurge).order_by(models.PendingPurge.created_at).all()
                job = next((job for job in jobs if job.id not in tried), None)
                if job is None:
                    return
                job_id, purge = job.id, json.loads(job.payload)
                # 그사이 같은 영상을 다시 올렸으면 분석 캐시는 남긴다.
                if purge["sha256"] and _content_in_use(db, purge["sha256"], purge["size"]):
                    purge.update(sha256=None, size=None)
            tried.add(job_id)
            try:
                httpx.post(f"{GPU_SERVER_URL}/videos/purge", json=purge, timeout=PURGE_TIMEOUT_SECONDS).raise_for_status()
            except httpx.HTTPError as error:
                print(f"[purge] 영상 서버에서 지우지 못해 다음에 다시 시도해요: {error}")
                continue
            with SessionLocal() as db:
                db.query(models.PendingPurge).filter(models.PendingPurge.id == job_id).delete()
                db.commit()
    finally:
        _running.release()


def purge_soft_deleted() -> int:
    """삭제 표시만 해 둔 프로젝트를 모두 영구 삭제한다. 지운 수를 돌려준다."""
    with SessionLocal() as db:
        projects = db.query(models.Project).filter(models.Project.deleted_at.isnot(None)).all()
        for project in projects:
            delete_project_permanently(db, project)
        count = len(projects)
    run_pending_purges()
    return count


if __name__ == "__main__":
    print(f"영구 삭제한 프로젝트: {purge_soft_deleted()}개")
