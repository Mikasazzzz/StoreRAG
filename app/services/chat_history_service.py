"""聊天记录读写服务。"""

from datetime import datetime, timezone
import json
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.chat_session import ChatSessionRecord


def _json_safe(value):
    return json.loads(
        json.dumps(value, ensure_ascii=False, default=str)
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChatHistoryService:
    def __init__(self, db: Session):
        self.db = db

    def save_turn(
        self,
        *,
        user_id: str,
        organization_id: str,
        conversation_id: str,
        question: str,
        answer: str,
        sources: list,
        metadata: dict,
    ) -> None:
        if not user_id or not organization_id or not conversation_id:
            return

        record = self.db.get(
            ChatSessionRecord,
            (user_id, conversation_id),
        )
        if record is None:
            record = ChatSessionRecord(
                user_id=user_id,
                conversation_id=conversation_id,
                organization_id=organization_id,
                title=question.strip()[:34] or "新的会话",
                messages=[],
            )
            self.db.add(record)
        elif record.organization_id != organization_id:
            return

        messages = list(record.messages or [])
        messages.append(
            {
                "id": f"server-user-{uuid4().hex}",
                "role": "user",
                "content": question,
                "createdAt": _now_iso(),
                "status": "done",
            }
        )
        messages.append(
            {
                "id": f"server-assistant-{uuid4().hex}",
                "role": "assistant",
                "content": answer,
                "createdAt": _now_iso(),
                "status": "done",
                "sources": sources,
                "metadata": metadata,
                "retryQuestion": question,
            }
        )
        record.messages = _json_safe(messages)
        record.updated_at = datetime.now(timezone.utc)
        self.db.commit()

    def list_sessions(
        self,
        *,
        user_id: str,
        organization_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        rows = self.db.scalars(
            select(ChatSessionRecord)
            .where(
                ChatSessionRecord.user_id == user_id,
                ChatSessionRecord.organization_id == organization_id,
            )
            .order_by(ChatSessionRecord.updated_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [self._serialize(row) for row in rows]

    def get_session(
        self,
        *,
        user_id: str,
        organization_id: str,
        conversation_id: str,
    ) -> dict | None:
        row = self.db.get(
            ChatSessionRecord,
            (user_id, conversation_id),
        )
        if row is None or row.organization_id != organization_id:
            return None
        return self._serialize(row)

    def delete_session(
        self,
        *,
        user_id: str,
        organization_id: str,
        conversation_id: str,
    ) -> bool:
        row = self.db.get(
            ChatSessionRecord,
            (user_id, conversation_id),
        )
        if row is None or row.organization_id != organization_id:
            return False
        self.db.delete(row)
        self.db.commit()
        return True

    @staticmethod
    def _serialize(row: ChatSessionRecord) -> dict:
        return {
            "conversation_id": row.conversation_id,
            "title": row.title,
            "messages": row.messages or [],
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }
