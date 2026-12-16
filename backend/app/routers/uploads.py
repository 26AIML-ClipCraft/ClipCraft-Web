from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import dedup, models, security, uploads
from ..database import get_db
from ..envelope import ApiError, envelope

router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])


class UploadCreateRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int
    content_type: str | None = None
    fingerprint: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


class UploadProofRequest(BaseModel):
    proof: str = Field(pattern="^[0-9a-f]{64}$")


@router.post("", status_code=201)
def create_upload(body: UploadCreateRequest, current_user: models.User = Depends(security.get_current_user)):
    uploads.cleanup_stale()
    upload_id = uploads.create_upload(current_user.id, body.filename, body.size, body.content_type)
    created = {"upload_id": upload_id, "chunk_size": uploads.CHUNK_SIZE}
    if body.fingerprint:
        challenge = dedup.new_challenge(body.size)
        uploads.set_challenge(current_user.id, upload_id, body.fingerprint, challenge)
        created["challenge"] = challenge
    return envelope(created)


@router.post("/{upload_id}/proof")
def prove_upload(upload_id: str, body: UploadProofRequest, current_user: models.User = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """파일을 가지고 있음을 확인한다. 서버에 같은 영상이 있으면 received가 파일 크기이고, 없으면 0이다."""
    return envelope({"received": dedup.reuse_stored_video(db, current_user.id, upload_id, body.proof)})


@router.put("/{upload_id}")
async def put_chunk(upload_id: str, offset: int, request: Request, current_user: models.User = Depends(security.get_current_user)):
    if offset < 0:
        raise ApiError(422, "VALIDATION_ERROR", "offset이 올바르지 않아요.")
    data = await request.body()
    if len(data) > uploads.CHUNK_SIZE * 2:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", "조각이 너무 커요.")
    received = uploads.append_chunk(current_user.id, upload_id, offset, data)
    return envelope({"received": received})


@router.delete("/{upload_id}", status_code=204)
def delete_upload(upload_id: str, current_user: models.User = Depends(security.get_current_user)):
    uploads.get_upload_meta(current_user.id, upload_id)
    uploads.discard_upload(upload_id)
