"""受控写工具权限、确认、幂等和审计测试。"""

from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.api.tools import router as tools_router
from app.dependencies import get_admin_tool_actor
from app.security.dependencies import get_current_principal
from app.security.policies import Principal, Role
from app.services.tool_gateway_service import (
    ToolActor,
    ToolConflictError,
    ToolExpiredError,
    ToolExecutionError,
    ToolGatewayService,
    ToolPermissionError,
)


class FakeDocumentStore:
    def __init__(self):
        self.documents = {
            "doc-00000001": {
                "document_id": "doc-00000001",
                "filename": "knowledge.txt",
                "status": "indexed",
                "total_chunks": 4,
            }
        }
        self.deleted = []

    def inspect(self, document_id):
        return self.documents.get(document_id)

    def delete(self, document_id):
        self.deleted.append(document_id)
        return {
            "document_id": document_id,
            "status": "deleted",
            "deleted_chunks": 4,
        }


def authorize_delete(actor, document_id):
    """测试用的文档级删除授权回调。"""

    if actor.organization_id != "org-test":
        raise ToolPermissionError("跨组织删除被拒绝")


def build_tool_service(**kwargs):
    store = FakeDocumentStore()
    service = ToolGatewayService(
        inspect_document=store.inspect,
        delete_document=store.delete,
        authorize_document_delete=authorize_delete,
        **kwargs,
    )
    return service, store


EDITOR = ToolActor(
    actor_id="user-editor",
    role="editor",
    organization_id="org-test",
)
ADMIN = ToolActor(
    actor_id="user-admin",
    role="admin",
    organization_id="org-test",
)


def fake_principal(request: Request) -> Principal:
    """测试用：把旧 header 身份转成可信 Principal。"""

    user_id = request.headers.get("X-KnowFlow-User")
    role = request.headers.get("X-KnowFlow-Role")
    if not user_id or not role:
        raise HTTPException(status_code=401, detail="未登录")
    return Principal(
        user_id=user_id,
        organization_id="org-test",
        role=Role(role),
    )


def test_request_requires_role_and_does_not_delete():
    service, store = build_tool_service()

    with pytest.raises(ToolPermissionError):
        service.request_delete(
            ToolActor(
                actor_id="viewer",
                role="viewer",
                organization_id="org-test",
            ),
            document_id="doc-00000001",
            reason="过期文档",
            idempotency_key="request-0001",
        )

    operation = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="request-0002",
    )

    assert operation["status"] == "pending_confirmation"
    assert operation["confirmation_token"]
    assert operation["preview"]["filename"] == "knowledge.txt"
    assert store.deleted == []


def test_confirmation_is_one_time_and_idempotent():
    service, store = build_tool_service()
    operation = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="request-0001",
    )

    first = service.confirm_delete(
        EDITOR,
        operation_id=operation["operation_id"],
        confirmation_token=operation["confirmation_token"],
    )
    second = service.confirm_delete(
        EDITOR,
        operation_id=operation["operation_id"],
        confirmation_token=operation["confirmation_token"],
    )

    assert first["status"] == "executed"
    assert second["status"] == "executed"
    assert store.deleted == ["doc-00000001"]


def test_wrong_token_cannot_execute_delete():
    service, store = build_tool_service()
    operation = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="request-0001",
    )

    with pytest.raises(ToolPermissionError):
        service.confirm_delete(
            EDITOR,
            operation_id=operation["operation_id"],
            confirmation_token="x" * 43,
        )

    assert store.deleted == []


def test_idempotency_key_reuses_operation_and_rejects_other_payload():
    service, store = build_tool_service()
    first = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="same-request-key",
    )
    repeated = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="same-request-key",
    )

    assert repeated["operation_id"] == first["operation_id"]
    assert repeated["confirmation_token"] is None

    with pytest.raises(ToolConflictError):
        service.request_delete(
            EDITOR,
            document_id="doc-00000001",
            reason="另一个理由",
            idempotency_key="same-request-key",
        )

    assert store.deleted == []


def test_concurrent_requests_with_same_key_create_one_operation():
    service, store = build_tool_service()

    def request_once():
        return service.request_delete(
            EDITOR,
            document_id="doc-00000001",
            reason="过期文档",
            idempotency_key="parallel-request-key",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(lambda _index: request_once(), range(2))
        )

    assert results[0]["operation_id"] == results[1]["operation_id"]
    assert store.deleted == []


def test_expired_confirmation_cannot_execute():
    service, store = build_tool_service(
        confirmation_ttl_seconds=10,
        operation_ttl_seconds=20,
    )
    operation = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="request-0001",
    )
    stored = service._load_operation(operation["operation_id"])
    stored["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(seconds=1)
    ).isoformat()
    service._store_operation(stored)

    with pytest.raises(ToolExpiredError):
        service.confirm_delete(
            EDITOR,
            operation_id=operation["operation_id"],
            confirmation_token=operation["confirmation_token"],
        )

    assert store.deleted == []


def test_execution_failure_is_recorded_without_secret():
    store = FakeDocumentStore()

    def fail(_document_id):
        raise RuntimeError("secret internal detail")

    service = ToolGatewayService(
        inspect_document=store.inspect,
        delete_document=fail,
        authorize_document_delete=authorize_delete,
    )
    operation = service.request_delete(
        EDITOR,
        document_id="doc-00000001",
        reason="过期文档",
        idempotency_key="request-0001",
    )

    with pytest.raises(ToolExecutionError):
        service.confirm_delete(
            EDITOR,
            operation_id=operation["operation_id"],
            confirmation_token=operation["confirmation_token"],
        )

    events = service.list_audit(ADMIN)
    serialized = str(events)
    assert events[0]["event"] == "failed"
    assert operation["confirmation_token"] not in serialized
    assert "secret internal detail" not in serialized


def test_tool_api_requires_identity_and_enforces_roles():
    service, store = build_tool_service()
    app = FastAPI()
    app.state.tool_gateway_service = service
    app.include_router(tools_router)
    app.dependency_overrides[get_current_principal] = fake_principal

    payload = {
        "document_id": "doc-00000001",
        "reason": "过期文档",
        "idempotency_key": "request-0001",
    }
    with TestClient(app) as client:
        missing = client.post(
            "/api/v1/tools/documents/delete/request",
            json=payload,
        )
        forbidden = client.post(
            "/api/v1/tools/documents/delete/request",
            json=payload,
            headers={
                "X-KnowFlow-User": "viewer",
                "X-KnowFlow-Role": "viewer",
            },
        )
        accepted = client.post(
            "/api/v1/tools/documents/delete/request",
            json=payload,
            headers={
                "X-KnowFlow-User": "user-editor",
                "X-KnowFlow-Role": "editor",
            },
        )
        operation = accepted.json()
        confirmed = client.post(
            (
                "/api/v1/tools/operations/"
                f"{operation['operation_id']}/confirm"
            ),
            json={
                "confirmation_token": operation[
                    "confirmation_token"
                ],
            },
            headers={
                "X-KnowFlow-User": "user-editor",
                "X-KnowFlow-Role": "editor",
            },
        )
        repeated = client.post(
            (
                "/api/v1/tools/operations/"
                f"{operation['operation_id']}/confirm"
            ),
            json={
                "confirmation_token": operation[
                    "confirmation_token"
                ],
            },
            headers={
                "X-KnowFlow-User": "user-editor",
                "X-KnowFlow-Role": "editor",
            },
        )

    assert missing.status_code == 401
    assert forbidden.status_code == 403
    assert accepted.status_code == 202
    assert operation["status"] == "pending_confirmation"
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "executed"
    assert repeated.status_code == 200
    assert store.deleted == ["doc-00000001"]


def test_direct_admin_dependency_rejects_editor():
    service, _store = build_tool_service()
    app = FastAPI()
    app.state.tool_gateway_service = service
    app.dependency_overrides[get_current_principal] = fake_principal

    @app.get("/admin-only")
    def admin_only(
        actor: ToolActor = Depends(get_admin_tool_actor),
    ):
        return {"role": actor.role}

    with TestClient(app) as client:
        editor = client.get(
            "/admin-only",
            headers={
                "X-KnowFlow-User": "user-editor",
                "X-KnowFlow-Role": "editor",
            },
        )
        admin = client.get(
            "/admin-only",
            headers={
                "X-KnowFlow-User": "user-admin",
                "X-KnowFlow-Role": "admin",
            },
        )

    assert editor.status_code == 403
    assert admin.status_code == 200
    assert admin.json()["role"] == "admin"
