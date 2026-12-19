"""受控写工具 API 数据模型。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


OperationStatus = Literal[
    "pending_confirmation",
    "executing",
    "executed",
    "failed",
    "expired",
]


class DeleteDocumentToolRequest(BaseModel):
    """申请删除文档，不在本请求中直接执行。"""

    document_id: str = Field(
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    reason: str = Field(
        min_length=3,
        max_length=500,
    )
    idempotency_key: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )


class ConfirmToolRequest(BaseModel):
    """确认令牌只允许使用一次。"""

    confirmation_token: str = Field(
        min_length=20,
        max_length=256,
    )


class ToolOperationResponse(BaseModel):
    operation_id: str
    tool_name: Literal["delete_document"]
    status: OperationStatus
    actor_id: str
    document_id: str
    reason: str
    created_at: datetime
    expires_at: datetime
    preview: dict
    result: dict | None = None
    error_type: str | None = None
    trace_id: str | None = None
    confirmation_token: str | None = None


class ToolAuditEvent(BaseModel):
    event_id: str
    occurred_at: datetime
    event: Literal[
        "requested",
        "confirmed",
        "executed",
        "failed",
        "expired",
        "permission_denied",
    ]
    operation_id: str | None
    tool_name: str
    actor_hash: str
    outcome: str
    trace_id: str | None = None
    document_id: str | None = None
    error_type: str | None = None


class ToolDefinitionResponse(BaseModel):
    name: Literal["delete_document"]
    description: str
    mode: Literal["controlled_write"]
    requires_confirmation: bool
    required_roles: list[str]
    idempotency_header_or_field: str
    parameters: dict
