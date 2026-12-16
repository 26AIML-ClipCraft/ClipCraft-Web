"""프로젝트별 AI 어시스턴트 대화 저장."""
import json

from sqlalchemy.orm import Session

from . import models

MAX_MESSAGES = 200  # 화면에 남기는 대화 수(오래된 것부터 버린다)
MAX_MEMORY_MESSAGES = 40
MAX_MEMORY_EDITS = 500  # "처음에 바꾼 거"를 찾을 수 있게 편집 기록은 넉넉히 둔다


def _row(db: Session, project_id: str) -> models.ProjectChat:
    row = db.get(models.ProjectChat, project_id)
    if row is None:
        row = models.ProjectChat(project_id=project_id)
        db.add(row)
    return row


def _load(text: str | None, empty):
    try:
        return json.loads(text) if text else empty
    except ValueError:
        return empty


def load_messages(db: Session, project_id: str) -> list[dict]:
    row = db.get(models.ProjectChat, project_id)
    return _load(row.messages, []) if row else []


def append_messages(db: Session, project_id: str, messages: list[dict]) -> None:
    row = _row(db, project_id)
    row.messages = json.dumps((_load(row.messages, []) + messages)[-MAX_MESSAGES:], ensure_ascii=False)
    db.commit()


def load_memory(db: Session, project_id: str) -> dict:
    row = db.get(models.ProjectChat, project_id)
    return _load(row.memory, {}) if row else {}


def save_memory(db: Session, project_id: str, memory: dict) -> None:
    row = _row(db, project_id)
    trimmed = {
        **memory,
        "message_log": memory.get("message_log", [])[-MAX_MEMORY_MESSAGES:],
        "edit_log": memory.get("edit_log", [])[-MAX_MEMORY_EDITS:],
    }
    row.memory = json.dumps(trimmed, ensure_ascii=False)
    db.commit()


def clear_chat(db: Session, project_id: str) -> None:
    row = db.get(models.ProjectChat, project_id)
    if row is not None:
        db.delete(row)
        db.commit()
