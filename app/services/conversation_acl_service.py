"""KnowFlow 多轮对话的用户、组织与 ACL 范围隔离。

一个会话的“对外 ID”可以由客户端保留，但实际 Redis/本地存储 ID
必须由服务端计算，并绑定组织、用户和当前文档授权集合。
ACL 收缩或扩大之后，自动映射到不同的存储会话，避免读取旧授权范围的摘要。
"""

from dataclasses import dataclass
import hashlib
import hmac

from app.core.config import get_settings
from app.services.conversation_memory_service import (
    ConversationMemoryService,
)
from app.services.retrieval_acl_service import (
    RetrievalScope,
    require_retrieval_scope,
)


@dataclass(frozen=True)
class ScopedConversation:
    public_id: str
    storage_id: str


def bind_conversation(
    public_conversation_id: str | None,
    scope: RetrievalScope,
    *,
    secret: str | None = None,
) -> ScopedConversation:
    """安全地把用户公开会话 ID 转换为按 ACL 隔离的内部会话 ID。"""

    allowed_ids = require_retrieval_scope(scope)
    public_id = ConversationMemoryService.normalize_conversation_id(
        public_conversation_id
    )

    key = secret if secret is not None else get_settings().JWT_SECRET_KEY
    if not isinstance(key, str) or len(key.encode("utf-8")) < 32:
        raise RuntimeError("会话隔离要求配置长度不少于 32 字节的服务端密钥")

    # 长度前缀防止字段连接产生歧义；不记录原始私密文档 ID 到 Redis Key。
    parts = (
        "knowflow:conversation-acl:v2",
        scope.organization_id,
        scope.actor_id,
        public_id,
        *sorted(allowed_ids),
    )
    payload = b"".join(
        len(item.encode("utf-8")).to_bytes(4, "big") + item.encode("utf-8")
        for item in parts
    )
    storage_id = hmac.new(
        key.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    return ScopedConversation(
        public_id=public_id,
        storage_id=storage_id,
    )
