"""聊天历史接口模型。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ConversationMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    createdAt: str
    status: str = "done"
    sources: list[dict] | None = None
    metadata: dict | None = None
    error: str | None = None
    retryQuestion: str | None = None


class ConversationResponse(BaseModel):
    conversation_id: str
    title: str
    messages: list[ConversationMessage]
    created_at: datetime
    updated_at: datetime
