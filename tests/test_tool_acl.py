"""Tool Gateway 删除权限与撤销测试。"""

import pytest

from app.services.tool_gateway_service import (
    ToolActor,
    ToolGatewayService,
    ToolPermissionError,
)

def make_gateway():
    allowed = {
        ("org_a", "editor_a", "doc_001")
    }

    deleted = []

    def authorize(actor, document_id):
        key = (
            actor.organization_id,
            actor.actor_id,
            document_id,
        )

        if key not in allowed:
            raise ToolPermissionError(
                "文档不存在或无权删除"
            )

    def inspect(document_id):
        return {
            "document_id": document_id,
            "filename": "test.pdf",
            "status": "indexed",
            "total_chunks": 3,
        }

    def delete(document_id):
        deleted.append(document_id)

        return {
            "document_id": document_id,
            "status": "deleted",
        }

    service = ToolGatewayService(
        inspect_document=inspect,
        delete_document=delete,
        authorize_document_delete=authorize,
        cache_service=None,
        allowed_roles=("admin", "editor"),
        write_enabled=True,
    )

    return service, allowed, deleted

def test_cross_organization_cannot_request_delete():
    service, allowed, deleted = make_gateway()

    actor = ToolActor(
        actor_id="editor_a",
        role="editor",
        organization_id="org_b",
    )

    with pytest.raises(ToolPermissionError):
        service.request_delete(
            actor,
            document_id="doc_001",
            reason="测试删除",
            idempotency_key="request_001",
        )

    assert deleted == []

def test_revoked_permission_cannot_confirm_delete():
    service, allowed, deleted = make_gateway()

    actor = ToolActor(
        actor_id="editor_a",
        role="editor",
        organization_id="org_a",
    )

    operation = service.request_delete(
        actor,
        document_id="doc_001",
        reason="测试删除",
        idempotency_key="request_002",
    )

    # 申请删除之后，管理员撤销了用户权限。
    allowed.clear()

    with pytest.raises(ToolPermissionError):
        service.confirm_delete(
            actor,
            operation_id=operation["operation_id"],
            confirmation_token=operation[
                "confirmation_token"
            ],
        )

    # 权限撤销后，真实删除函数不能执行。
    assert deleted == []

def test_authorized_delete_succeeds():
    service, allowed, deleted = make_gateway()

    actor = ToolActor(
        actor_id="editor_a",
        role="editor",
        organization_id="org_a",
    )

    operation = service.request_delete(
        actor,
        document_id="doc_001",
        reason="正常删除",
        idempotency_key="request_003",
    )

    result = service.confirm_delete(
        actor,
        operation_id=operation["operation_id"],
        confirmation_token=operation[
            "confirmation_token"
        ],
    )

    assert result["status"] == "executed"
    assert deleted == ["doc_001"]