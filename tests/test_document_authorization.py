"""KnowFlow 文档级 ACL 测试。"""

import pytest

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.document import Document
from app.models.identity import (
    Organization,
    User,
    Membership,
)
from app.models.document_access import (
    DocumentAccessScope,
    DocumentReadGrant,
)
from app.security.policies import (
    Action,
    Principal,
    Role,
)
from app.services.document_authorization_service import (
    DocumentAuthorizationService,
    DocumentPermissionDenied,
)


@pytest.fixture
def acl_env():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)

    with Session(engine) as db:

        for org_id in ("org1", "org2"):
            db.add(
                Organization(
                    id=org_id,
                    slug=org_id,
                    name=org_id,
                )
            )

        db.flush()

        people = [
            ("admin", "org1", "admin"),
            ("editor", "org1", "editor"),
            ("reader", "org1", "viewer"),
            ("other", "org2", "admin"),
        ]

        for user_id, _, _ in people:
            db.add(
                User(
                    id=user_id,
                    email=f"{user_id}@example.com",
                    password_hash="not-used",
                )
            )

        db.flush()

        for user_id, org_id, role in people:
            db.add(
                Membership(
                    user_id=user_id,
                    organization_id=org_id,
                    role=role,
                )
            )

        db.flush()

        # 两份测试文档，其中 legacy 没有权限归属。
        db.add_all([
            Document(
                document_id="doc1",
                filename="technical.pdf",
                file_path="fake/path/technical.pdf",
                file_size=100,
            ),
            Document(
                document_id="legacy",
                filename="old.pdf",
                file_path="fake/path/old.pdf",
                file_size=100,
            ),
        ])

        db.flush()

        service = DocumentAuthorizationService(db)

        admin = Principal(
            user_id="admin",
            organization_id="org1",
            role=Role.ADMIN,
        )

        editor = Principal(
            user_id="editor",
            organization_id="org1",
            role=Role.EDITOR,
        )

        reader = Principal(
            user_id="reader",
            organization_id="org1",
            role=Role.VIEWER,
        )

        other = Principal(
            user_id="other",
            organization_id="org2",
            role=Role.ADMIN,
        )

        yield db, service, admin, editor, reader, other

        db.rollback()

    engine.dispose()


def test_owner_can_read_and_delete(acl_env):
    db, service, admin, editor, reader, other = acl_env

    service.register_document(editor, "doc1")

    assert service.allowed(
        editor, Action.READ_DOCUMENT, "doc1"
    )

    assert service.allowed(
        editor, Action.DELETE_DOCUMENT, "doc1"
    )

    assert not service.allowed(
        reader, Action.READ_DOCUMENT, "doc1"
    )


def test_share_and_revoke(acl_env):
    db, service, admin, editor, reader, other = acl_env

    service.register_document(editor, "doc1")

    service.grant_read(
        editor,
        "doc1",
        "reader",
    )

    assert service.allowed(
        reader, Action.READ_DOCUMENT, "doc1"
    )

    service.revoke_read(
        editor,
        "doc1",
        "reader",
    )

    assert not service.allowed(
        reader, Action.READ_DOCUMENT, "doc1"
    )


def test_cross_organization_admin_denied(acl_env):
    db, service, admin, editor, reader, other = acl_env

    service.register_document(editor, "doc1")

    assert service.allowed(
        admin, Action.READ_DOCUMENT, "doc1"
    )

    assert not service.allowed(
        other, Action.READ_DOCUMENT, "doc1"
    )

    with pytest.raises(DocumentPermissionDenied):
        service.grant_read(other, "doc1", "reader")


def test_legacy_document_denied_by_default(acl_env):
    db, service, admin, editor, reader, other = acl_env

    assert not service.allowed(
        admin, Action.READ_DOCUMENT, "legacy"
    )

    assert not service.allowed(
        reader, Action.READ_DOCUMENT, "legacy"
    )


def test_cannot_share_cross_organization(acl_env):
    db, service, admin, editor, reader, other = acl_env

    service.register_document(editor, "doc1")

    with pytest.raises(ValueError):
        service.grant_read(
            editor,
            "doc1",
            "other",
        )


def test_viewer_cannot_register_or_share(acl_env):
    db, service, admin, editor, reader, other = acl_env

    with pytest.raises(DocumentPermissionDenied):
        service.register_document(reader, "doc1")

    service.register_document(editor, "doc1")

    with pytest.raises(DocumentPermissionDenied):
        service.grant_read(reader, "doc1", "admin")


def test_document_list_is_permission_filtered(acl_env):
    db, service, admin, editor, reader, other = acl_env

    service.register_document(editor, "doc1")

    editor_docs = db.scalars(
        service.readable_documents_query(editor)
    ).all()

    reader_docs = db.scalars(
        service.readable_documents_query(reader)
    ).all()

    other_docs = db.scalars(
        service.readable_documents_query(other)
    ).all()

    assert [d.document_id for d in editor_docs] == [
        "doc1"
    ]

    assert reader_docs == []
    assert other_docs == []

    service.grant_read(editor, "doc1", "reader")

    reader_docs = db.scalars(
        service.readable_documents_query(reader)
    ).all()

    assert [d.document_id for d in reader_docs] == [
        "doc1"
    ]