"""서버에 이미 있는 영상은 다시 전송받지 않는다. 모든 사용자의 저장된 프로젝트 영상과 비교한다.

해시만 알고 파일은 없는 사람이 남의 영상을 받아 가지 못하도록, 서버가 고른 임의의 위치를 읽어 답해야(보유 확인)
복사해 준다. 같은 영상이 있는지와 상관없이 항상 확인 문제를 내므로, 확인을 통과하지 못하면 존재 여부도 알 수 없다.
"""
import hashlib
import hmac
import json
import os
import secrets
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from . import models, uploads
from .database import DATA_DIR
from .envelope import ApiError

FINGERPRINT_BLOCK = 32 * 1024 * 1024  # 브라우저(clipcraft-web/src/api/fingerprint.ts)와 같아야 한다
PROOF_RANGE_BYTES = 64 * 1024
PROOF_RANGE_COUNT = 20
CACHE_DIR = DATA_DIR / "fingerprints"


def file_fingerprint(path: Path) -> str:
    """32MB 블록마다 SHA-256을 구하고, 그 결과를 이어 붙여 다시 SHA-256을 구한다."""
    digests = bytearray()
    with path.open("rb") as handle:
        while block := handle.read(FINGERPRINT_BLOCK):
            digests += hashlib.sha256(block).digest()
    return hashlib.sha256(digests).hexdigest()


def cached_fingerprint(path: Path) -> str:
    """서버가 직접 계산한 값을 파일 크기·수정 시각과 함께 저장해 둔다. 파일이 바뀌면 다시 계산한다."""
    stat = path.stat()
    cache = CACHE_DIR / f"{path.name}.json"
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved["size"] == stat.st_size and saved["mtime_ns"] == stat.st_mtime_ns:
            return saved["fingerprint"]
    except (OSError, ValueError, KeyError, TypeError):
        pass

    fingerprint = file_fingerprint(path)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    partial = cache.with_name(f"{cache.name}.{secrets.token_hex(4)}.tmp")
    partial.write_text(json.dumps({"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "fingerprint": fingerprint}), encoding="utf-8")
    os.replace(partial, cache)
    return fingerprint


def new_challenge(size: int) -> dict:
    if size <= PROOF_RANGE_BYTES * PROOF_RANGE_COUNT:
        ranges = [[0, size]]  # 작은 파일은 전체를 읽는다
    else:
        ranges = [[secrets.randbelow(size - PROOF_RANGE_BYTES + 1), PROOF_RANGE_BYTES] for _ in range(PROOF_RANGE_COUNT)]
    return {"nonce": secrets.token_hex(32), "ranges": ranges}


def proof_of(path: Path, challenge: dict) -> str:
    digest = hashlib.sha256(bytes.fromhex(challenge["nonce"]))
    with path.open("rb") as handle:
        for offset, length in challenge["ranges"]:
            handle.seek(offset)
            digest.update(handle.read(length))
    return digest.hexdigest()


def _stored_videos(db: Session, size: int):
    """지우지 않은 프로젝트의 영상 가운데 크기가 같은 것."""
    rows = (
        db.query(models.ProjectData.video_storage_path)
        .join(models.Project, models.Project.id == models.ProjectData.project_id)
        .filter(models.Project.deleted_at.is_(None), models.ProjectData.video_storage_path.isnot(None))
        .all()
    )
    for (relative,) in rows:
        path = DATA_DIR / relative
        try:
            if path.stat().st_size == size:
                yield path
        except OSError:
            continue


def reuse_stored_video(db: Session, user_id: str, upload_id: str, proof: str) -> int:
    """보유 확인에 통과하면 저장해 둔 같은 영상을 이 업로드로 복사한다. 받은 것으로 칠 크기(0이면 직접 올려야 함)를 돌려준다."""
    claim = uploads.take_challenge(user_id, upload_id)  # 업로드마다 한 번만 답할 수 있다
    if claim is None:
        raise ApiError(409, "UPLOAD_PROOF_UNAVAILABLE", "이 업로드는 확인할 수 없어요. 영상을 직접 올려 주세요.")
    fingerprint, challenge, size = claim

    target = uploads.part_path(upload_id)
    copy = target.with_suffix(".copy")
    for source in _stored_videos(db, size):
        try:
            if cached_fingerprint(source) != fingerprint:
                continue
            if not hmac.compare_digest(proof_of(source, challenge), proof):
                return 0
            # 복사본을 주므로 원래 프로젝트가 영상을 바꾸거나 지워도 영향이 없다.
            shutil.copyfile(source, copy)
            # 복사하는 사이에 원본이 바뀌었으면 쓰지 않는다.
            if copy.stat().st_size == size and cached_fingerprint(source) == fingerprint and proof_of(copy, challenge) == proof:
                os.replace(copy, target)
                return size
        except OSError:
            pass  # 그사이 지워진 영상 등은 건너뛴다. 못 찾으면 직접 올리면 된다.
        finally:
            copy.unlink(missing_ok=True)
    return 0
