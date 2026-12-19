"""受控写工具网关。

模型或客户端只能先申请写操作；服务随后校验角色、保存预览和一次性确认令牌，
只有显式确认后才调用真实删除服务。幂等键防止客户端重试造成重复执行，审计
事件不保存确认令牌和完整问题内容。
"""

from __future__ import annotations

import hmac
import json
import logging
import secrets
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Lock
from typing import Callable
from uuid import uuid4
from zlib import crc32

from redis.exceptions import RedisError

from app.services.observability_service import (
    current_trace_id,
    trace_span,
)


logger = logging.getLogger(__name__)


class ToolDisabledError(RuntimeError):
    """写工具被配置关闭。"""


class ToolPermissionError(PermissionError):
    """当前角色无权调用写工具。"""


class ToolNotFoundError(LookupError):
    """操作或目标文档不存在。"""


class ToolConflictError(RuntimeError):
    """当前状态或幂等键不允许继续执行。"""


class ToolExpiredError(RuntimeError):
    """确认窗口已经过期。"""


class ToolExecutionError(RuntimeError):
    """确认后的真实业务操作失败。"""


@dataclass(frozen=True)
class ToolActor:
    """必须由服务端认证过的用户身份构建，禁止信任客户端自报角色。"""

    actor_id: str
    role: str
    # 默认值仅兼容旧的构造调用；正式操作会拒绝空组织身份。
    organization_id: str = ""


class ToolGatewayService:
    """实现删除文档工具的权限、确认、幂等和审计。"""

    # v2 与没有组织身份的旧操作记录隔离，旧确认令牌不再可用。
    OPERATION_PREFIX = "rag:tool:operation:v2:"
    IDEMPOTENCY_PREFIX = "rag:tool:idempotency:v2:"
    AUDIT_KEY = "rag:tool:audit:v2"

    def __init__(
        self,
        *,
        inspect_document: Callable[[str], dict | None],
        delete_document: Callable[[str], dict],
        authorize_document_delete: Callable[[ToolActor, str], None] | None = None,
        cache_service=None,
        allowed_roles: tuple[str, ...] = (
            "admin",
            "editor",
        ),
        write_enabled: bool = True,
        confirmation_ttl_seconds: int = 300,
        operation_ttl_seconds: int = 3600,
        audit_max_events: int = 1000,
        max_local_operations: int = 1000,
    ):
        if confirmation_ttl_seconds < 1:
            raise ValueError(
                "TOOL_CONFIRMATION_TTL_SECONDS 必须大于 0"
            )
        if operation_ttl_seconds <= confirmation_ttl_seconds:
            raise ValueError(
                "TOOL_OPERATION_TTL_SECONDS 必须大于确认窗口"
            )
        if audit_max_events < 1:
            raise ValueError(
                "TOOL_AUDIT_MAX_EVENTS 必须大于 0"
            )
        if max_local_operations < 1:
            raise ValueError(
                "TOOL_MAX_OPERATIONS 必须大于 0"
            )

        self.inspect_document = inspect_document
        self.delete_document = delete_document
        # 回调必须从 PostgreSQL 校验最新用户、组织和文档 ACL。
        # 未配置时一律拒绝申请/确认删除。
        self.authorize_document_delete = authorize_document_delete
        self.cache_service = cache_service
        self.allowed_roles = frozenset(allowed_roles)
        self.write_enabled = write_enabled
        self.confirmation_ttl_seconds = (
            confirmation_ttl_seconds
        )
        self.operation_ttl_seconds = operation_ttl_seconds
        self.audit_max_events = audit_max_events
        self.max_local_operations = max_local_operations

        self._operations: OrderedDict[str, dict] = OrderedDict()
        self._idempotency: OrderedDict[str, str] = (
            OrderedDict()
        )
        self._audit_events = deque(maxlen=audit_max_events)
        self._lock = Lock()
        self._operation_locks = [
            Lock() for _ in range(64)
        ]

    def _require_actor(
        self,
        actor: ToolActor,
        *,
        admin_only: bool = False,
    ) -> None:
        if not admin_only and not self.write_enabled:
            raise ToolDisabledError("写工具当前已关闭")
        if not actor.actor_id or not actor.organization_id:
            raise ToolPermissionError("缺少可信的用户或组织身份")
        required = {"admin"} if admin_only else self.allowed_roles
        if actor.role not in required:
            self._audit(
                event="permission_denied",
                actor=actor,
                operation_id=None,
                outcome=f"role={actor.role}",
            )
            raise ToolPermissionError(
                "当前角色无权执行该工具操作"
            )

    def _check_delete_acl(
        self,
        actor: ToolActor,
        document_id: str,
    ) -> None:
        """每次从可信存储重新确认目标文档删除授权；未配置则拒绝。"""
        if not actor.actor_id or not actor.organization_id:
            raise ToolPermissionError("缺少可信的用户或组织身份")
        if self.authorize_document_delete is None:
            raise ToolPermissionError("文档级删除权限检查尚未配置")
        try:
            self.authorize_document_delete(actor, document_id)
        except ToolPermissionError:
            # 记录本组织的拒绝事件，不在事件中暴露目标文档元数据。
            self._audit(
                event="permission_denied",
                actor=actor,
                operation_id=None,
                outcome="document_acl_denied",
            )
            raise

    @staticmethod
    def _actor_hash(actor: ToolActor) -> str:
        return sha256(
            f"{actor.organization_id}:{actor.actor_id}:{actor.role}".encode("utf-8")
        ).hexdigest()[:16]

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _iso(value: datetime) -> str:
        return value.isoformat()

    def _idempotency_key(
        self,
        actor: ToolActor,
        key: str,
    ) -> str:
        digest = sha256(
            f"{actor.organization_id}:{actor.actor_id}:{key}".encode("utf-8")
        ).hexdigest()
        return f"{self.IDEMPOTENCY_PREFIX}{digest}"

    @staticmethod
    def _fingerprint(
        document_id: str,
        reason: str,
    ) -> str:
        return sha256(
            json.dumps(
                {
                    "document_id": document_id,
                    "reason": reason,
                },
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

    def _operation_key(self, operation_id: str) -> str:
        return f"{self.OPERATION_PREFIX}{operation_id}"

    def _redis(self):
        if self.cache_service is None:
            return None
        return self.cache_service.client

    def _audit_key(self, organization_id: str) -> str:
        return f"{self.AUDIT_KEY}:{organization_id}"

    def _read_json(self, key: str):
        client = self._redis()
        if client is None:
            return None
        try:
            value = client.get(key)
            return json.loads(value) if value else None
        except (RedisError, TypeError, ValueError):
            logger.warning(
                "读取工具操作状态失败: %s",
                key,
                exc_info=True,
            )
            return None

    def _write_json(
        self,
        key: str,
        value,
        ttl_seconds: int,
    ) -> None:
        client = self._redis()
        if client is None:
            return
        try:
            client.set(
                key,
                json.dumps(value, ensure_ascii=False),
                ex=ttl_seconds,
            )
        except (RedisError, TypeError, ValueError):
            logger.warning(
                "保存工具操作状态失败: %s",
                key,
                exc_info=True,
            )

    def _store_operation(self, operation: dict) -> None:
        operation_id = operation["operation_id"]
        with self._lock:
            self._operations[operation_id] = operation
            self._operations.move_to_end(operation_id)
            while (
                len(self._operations)
                > self.max_local_operations
            ):
                self._operations.popitem(last=False)
        self._write_json(
            self._operation_key(operation_id),
            operation,
            self.operation_ttl_seconds,
        )

    def _load_operation(
        self,
        operation_id: str,
    ) -> dict | None:
        redis_value = self._read_json(
            self._operation_key(operation_id)
        )
        if redis_value is not None:
            with self._lock:
                self._operations[operation_id] = redis_value
                self._operations.move_to_end(operation_id)
            return redis_value

        with self._lock:
            value = self._operations.get(operation_id)
            if value is not None:
                self._operations.move_to_end(operation_id)
            return value

    def _store_idempotency(
        self,
        key: str,
        operation_id: str,
    ) -> None:
        with self._lock:
            self._idempotency[key] = operation_id
            self._idempotency.move_to_end(key)
            while (
                len(self._idempotency)
                > self.max_local_operations
            ):
                self._idempotency.popitem(last=False)
        self._write_json(
            key,
            {"operation_id": operation_id},
            self.operation_ttl_seconds,
        )

    def _load_idempotency(
        self,
        key: str,
    ) -> str | None:
        redis_value = self._read_json(key)
        if isinstance(redis_value, dict):
            operation_id = redis_value.get("operation_id")
            if operation_id:
                return str(operation_id)
        with self._lock:
            return self._idempotency.get(key)

    def _audit(
        self,
        *,
        event: str,
        actor: ToolActor,
        operation_id: str | None,
        outcome: str,
        document_id: str | None = None,
        error_type: str | None = None,
    ) -> None:
        audit_event = {
            "event_id": uuid4().hex,
            "occurred_at": self._iso(self._now()),
            "event": event,
            "operation_id": operation_id,
            "tool_name": "delete_document",
            "organization_id": actor.organization_id,
            "actor_hash": self._actor_hash(actor),
            "outcome": outcome,
            "trace_id": current_trace_id(),
            "document_id": document_id,
            "error_type": error_type,
        }
        with self._lock:
            self._audit_events.append(audit_event)

        client = self._redis()
        if client is None:
            return
        try:
            pipeline = client.pipeline(transaction=False)
            pipeline.lpush(
                self._audit_key(actor.organization_id),
                json.dumps(
                    audit_event,
                    ensure_ascii=False,
                ),
            )
            pipeline.ltrim(
                self._audit_key(actor.organization_id),
                0,
                self.audit_max_events - 1,
            )
            pipeline.execute()
        except RedisError:
            logger.warning(
                "写入工具审计事件失败，保留进程内记录",
                exc_info=True,
            )

    def _public_operation(
        self,
        operation: dict,
        *,
        confirmation_token: str | None = None,
    ) -> dict:
        result = {
            key: value
            for key, value in operation.items()
            if key
            not in {
                "confirmation_token_hash",
                "payload_fingerprint",
                "idempotency_key_hash",
            }
        }
        result["confirmation_token"] = confirmation_token
        return result

    def request_delete(
        self,
        actor: ToolActor,
        *,
        document_id: str,
        reason: str,
        idempotency_key: str,
    ) -> dict:
        """创建待确认操作，不删除任何数据。"""

        with trace_span(
            "tool.delete_document.request",
            {"document_id": document_id},
        ):
            self._require_actor(actor)
            # ACL 必须在查看重复操作和文档预览之前执行。
            self._check_delete_acl(actor, document_id)
            idempotency_hash = self._idempotency_key(
                actor,
                idempotency_key,
            )
            fingerprint = self._fingerprint(
                document_id,
                reason,
            )
            with self._operation_lock(idempotency_hash):
                existing_id = self._load_idempotency(
                    idempotency_hash
                )
                if existing_id:
                    existing = self._load_operation(
                        existing_id
                    )
                    if existing is not None:
                        if (
                            existing.get("actor_id") != actor.actor_id
                            or existing.get("organization_id")
                            != actor.organization_id
                        ):
                            raise ToolPermissionError(
                                "不能复用其他用户或组织的删除操作"
                            )
                        if (
                            existing["payload_fingerprint"]
                            != fingerprint
                        ):
                            raise ToolConflictError(
                                "幂等键已用于不同的删除请求"
                            )
                        return self._public_operation(existing)

                document = self.inspect_document(document_id)
                if document is None:
                    raise ToolNotFoundError("文档不存在")
                if document.get("status") not in {
                    "indexed",
                    "deleting",
                }:
                    raise ToolConflictError(
                        "当前文档状态不允许申请删除"
                    )

                created_at = self._now()
                expires_at = created_at + timedelta(
                    seconds=self.confirmation_ttl_seconds
                )
                operation_id = uuid4().hex
                confirmation_token = secrets.token_urlsafe(32)
                operation = {
                    "operation_id": operation_id,
                    "tool_name": "delete_document",
                    "status": "pending_confirmation",
                    "actor_id": actor.actor_id,
                    "organization_id": actor.organization_id,
                    "document_id": document_id,
                    "reason": reason,
                    "created_at": self._iso(created_at),
                    "expires_at": self._iso(expires_at),
                    "preview": {
                        "filename": document.get("filename"),
                        "status": document.get("status"),
                        "total_chunks": document.get(
                            "total_chunks",
                            0,
                        ),
                        "effect": (
                            "删除 FAISS Chunk、原始文件并软删除"
                            "数据库记录"
                        ),
                    },
                    "result": None,
                    "error_type": None,
                    "trace_id": current_trace_id(),
                    "confirmation_token_hash": sha256(
                        confirmation_token.encode("utf-8")
                    ).hexdigest(),
                    "payload_fingerprint": fingerprint,
                    "idempotency_key_hash": (
                        idempotency_hash
                    ),
                }
                self._store_operation(operation)
                self._store_idempotency(
                    idempotency_hash,
                    operation_id,
                )
                self._audit(
                    event="requested",
                    actor=actor,
                    operation_id=operation_id,
                    outcome="pending_confirmation",
                    document_id=document_id,
                )
                return self._public_operation(
                    operation,
                    confirmation_token=(
                        confirmation_token
                    ),
                )

    @contextmanager
    def _operation_lock(self, operation_id: str):
        slot = crc32(operation_id.encode("utf-8")) % len(
            self._operation_locks
        )
        with self._operation_locks[slot]:
            yield

    def confirm_delete(
        self,
        actor: ToolActor,
        *,
        operation_id: str,
        confirmation_token: str,
    ) -> dict:
        """验证令牌并执行一次删除；重复确认返回同一结果。"""

        with trace_span(
            "tool.delete_document.confirm",
            {
                "operation_id": operation_id,
            },
        ):
            self._require_actor(actor)
            with self._operation_lock(operation_id):
                operation = self._load_operation(operation_id)
                if operation is None:
                    raise ToolNotFoundError("操作不存在")
                if (
                    operation.get("actor_id") != actor.actor_id
                    or operation.get("organization_id")
                    != actor.organization_id
                ):
                    self._audit(
                        event="permission_denied",
                        actor=actor,
                        operation_id=None,
                        outcome="actor_or_organization_mismatch",
                    )
                    raise ToolPermissionError(
                        "不能确认其他用户或组织的操作"
                    )
                if operation["status"] == "executed":
                    # 即使是重试读取执行结果，也应确保当前仍有权限。
                    self._check_delete_acl(
                        actor, operation["document_id"]
                    )
                    return self._public_operation(operation)
                if operation["status"] == "failed":
                    raise ToolConflictError("该操作已经失败")
                if operation["status"] == "expired":
                    raise ToolExpiredError("确认窗口已经过期")
                if operation["status"] != "pending_confirmation":
                    raise ToolConflictError(
                        "操作正在执行或状态不允许确认"
                    )

                expires_at = datetime.fromisoformat(
                    operation["expires_at"]
                )
                if self._now() >= expires_at:
                    operation["status"] = "expired"
                    self._store_operation(operation)
                    self._audit(
                        event="expired",
                        actor=actor,
                        operation_id=operation_id,
                        outcome="expired",
                        document_id=operation["document_id"],
                    )
                    raise ToolExpiredError("确认窗口已经过期")

                expected_hash = operation[
                    "confirmation_token_hash"
                ]
                actual_hash = sha256(
                    confirmation_token.encode("utf-8")
                ).hexdigest()
                if not hmac.compare_digest(
                    expected_hash,
                    actual_hash,
                ):
                    self._audit(
                        event="permission_denied",
                        actor=actor,
                        operation_id=operation_id,
                        outcome="invalid_confirmation_token",
                        document_id=operation["document_id"],
                    )
                    raise ToolPermissionError(
                        "确认令牌无效"
                    )

                # 权限可能在创建申请后发生变化，执行前必须重新检查。
                self._check_delete_acl(actor, operation["document_id"])

                operation["status"] = "executing"
                self._store_operation(operation)
                self._audit(
                    event="confirmed",
                    actor=actor,
                    operation_id=operation_id,
                    outcome="executing",
                    document_id=operation["document_id"],
                )

                try:
                    result = self.delete_document(
                        operation["document_id"]
                    )
                except Exception as exc:
                    operation["status"] = "failed"
                    operation["error_type"] = type(exc).__name__
                    self._store_operation(operation)
                    self._audit(
                        event="failed",
                        actor=actor,
                        operation_id=operation_id,
                        outcome="failed",
                        document_id=operation["document_id"],
                        error_type=type(exc).__name__,
                    )
                    raise ToolExecutionError(
                        "确认后的删除操作执行失败"
                    ) from exc

                operation["status"] = "executed"
                operation["result"] = result
                self._store_operation(operation)
                self._audit(
                    event="executed",
                    actor=actor,
                    operation_id=operation_id,
                    outcome="executed",
                    document_id=operation["document_id"],
                )
                return self._public_operation(operation)

    def get_operation(
        self,
        actor: ToolActor,
        operation_id: str,
    ) -> dict:
        if not actor.actor_id or not actor.organization_id:
            raise ToolPermissionError("缺少可信的用户或组织身份")
        operation = self._load_operation(operation_id)
        if operation is None:
            raise ToolNotFoundError("操作不存在")
        if (
            operation.get("actor_id") != actor.actor_id
            or operation.get("organization_id")
            != actor.organization_id
        ):
            raise ToolPermissionError(
                "不能查看其他用户或组织的操作"
            )
        # 操作记录包含文档名和执行结果，撤权后也不能继续读取。
        self._check_delete_acl(actor, operation["document_id"])
        return self._public_operation(operation)

    def authorize_admin(self, actor: ToolActor) -> None:
        """供兼容管理接口复用管理员和关闭状态校验。"""

        if not self.write_enabled:
            raise ToolDisabledError("写工具当前已关闭")
        self._require_actor(actor, admin_only=True)

    def record_direct_delete(
        self,
        actor: ToolActor,
        document_id: str,
        result: dict,
    ) -> None:
        """仅记录已通过外层 ACL 检查的直接删除；本方法不负责授权。"""

        if not actor.organization_id:
            raise ToolPermissionError("缺少可信组织身份")
        self._audit(
            event="executed",
            actor=actor,
            operation_id=None,
            outcome=(
                "admin_direct:"
                f"{result.get('status', 'unknown')}"
            ),
            document_id=document_id,
        )

    def list_audit(
        self,
        actor: ToolActor,
        *,
        limit: int = 50,
    ) -> list[dict]:
        self._require_actor(actor, admin_only=True)
        if limit < 1:
            raise ValueError("limit 必须大于 0")
        client = self._redis()
        if client is not None:
            try:
                values = client.lrange(
                    self._audit_key(actor.organization_id),
                    0,
                    limit - 1,
                )
                if values:
                    events = []
                    for value in values:
                        item = json.loads(value)
                        if (
                            isinstance(item, dict)
                            and item.get("organization_id")
                            == actor.organization_id
                        ):
                            events.append(item)
                    return events
            except (RedisError, TypeError, ValueError):
                logger.warning(
                    "读取 Redis 工具审计失败",
                    exc_info=True,
                )
        with self._lock:
            return [
                item
                for item in reversed(self._audit_events)
                if item.get("organization_id") == actor.organization_id
            ][:limit]

    def definitions(self) -> dict:
        """返回可交给 LLM 工具调用层的受控工具声明。"""

        return {
            "name": "delete_document",
            "description": (
                "申请删除知识库文档。必须由用户确认后才执行。"
            ),
            "mode": "controlled_write",
            "requires_confirmation": True,
            "required_roles": sorted(self.allowed_roles),
            "idempotency_header_or_field": "idempotency_key",
            "parameters": {
                "document_id": "string",
                "reason": "string",
                "idempotency_key": "string",
            },
        }
