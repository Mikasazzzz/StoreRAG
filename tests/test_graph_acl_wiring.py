"""PostgreSQL 组织归属解析器测试：不连接真实数据库。"""

from types import SimpleNamespace
import pytest

from app.models.document import Document
from app.models.document_access import DocumentAccessScope
from app.services.graph_acl_wiring import resolve_document_organization


class FakeSession:
    def __init__(self, document, scope):
        self.document = document
        self.scope = scope

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, model, document_id):
        if model is Document:
            return self.document
        if model is DocumentAccessScope:
            return self.scope
        raise AssertionError("查询了不支持的模型")


def fake_factory(*, document=None, scope=None):
    return lambda: FakeSession(document, scope)


def doc(org="org_a", status="processing"):
    return SimpleNamespace(
        organization_id=org, status=status,
    )


def owner(org="org_a", user="alice"):
    return SimpleNamespace(
        organization_id=org, owner_id=user,
    )


def test_resolve_graph_org_from_matching_document_and_acl():
    org = resolve_document_organization(
        fake_factory(
            document=doc(), scope=owner(),
        ),
        "doc_1",
    )
    assert org == "org_a"


def test_reject_graph_index_when_acl_org_mismatch():
    with pytest.raises(PermissionError):
        resolve_document_organization(
            fake_factory(
                document=doc("org_a"),
                scope=owner("org_b"),
            ),
            "doc_1",
        )


def test_reject_graph_index_when_scope_missing():
    with pytest.raises(PermissionError):
        resolve_document_organization(
            fake_factory(document=doc(), scope=None),
            "doc_1",
        )


def test_reject_graph_index_when_document_deleted():
    with pytest.raises(PermissionError):
        resolve_document_organization(
            fake_factory(
                document=doc(status="deleted"),
                scope=owner(),
            ),
            "doc_1",
        )
