"""组织级文档唯一索引与 ACL 外键约束的单元测试。

运行：python -m pytest tests/test_document_org_constraints.py -v

要求先完成相应的身份/ACL 模型文件；不需要启动 PostgreSQL、
FAISS 或 Neo4j。本测试使用开启外键检查的内存 SQLite。
"""

import pytest

from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.document import Document
from app.models.document_access import (
    DocumentAccessScope,
    DocumentReadGrant,
)
from app.models.identity import Membership, Organization, User


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, connection_record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)

    with Session(engine) as session:
        session.add_all(
            [
                Organization(
                    id="org_A",
                    slug="org-a",
                    name="Org A",
                ),
                Organization(
                    id="org_B",
                    slug="org-b",
                    name="Org B",
                ),
                User(
                    id="alice",
                    email="alice@example.com",
                    password_hash="test-only",
                ),
                User(
                    id="bob",
                    email="bob@example.com",
                    password_hash="test-only",
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                Membership(
                    user_id="alice",
                    organization_id="org_A",
                    role="editor",
                ),
                Membership(
                    user_id="bob",
                    organization_id="org_B",
                    role="viewer",
                ),
            ]
        )
        session.commit()
        yield session

    engine.dispose()


def add_document(db, document_id, organization_id, file_hash="same_hash"):
    doc = Document(
        document_id=document_id,
        organization_id=organization_id,
        filename="test.txt",
        file_path=f"/test/{document_id}.txt",
        file_size=10,
        file_hash=file_hash,
        status="pending",
    )
    db.add(doc)
    db.flush()
    return doc


def test_same_hash_allowed_in_different_organizations(db):
    add_document(db, "doc_A", "org_A")
    add_document(db, "doc_B", "org_B")
    db.commit()
    assert db.get(Document, "doc_A") is not None
    assert db.get(Document, "doc_B") is not None


def test_duplicate_hash_rejected_within_organization(db):
    add_document(db, "doc_A", "org_A")
    db.commit()

    with pytest.raises(IntegrityError):
        add_document(db, "doc_A2", "org_A")

    db.rollback()


def test_acl_scope_must_match_document_organization(db):
    add_document(db, "doc_A", "org_A")
    db.commit()

    # bob 虽然是 org_B 的合法成员，但 doc_A 属于 org_A。
    db.add(
        DocumentAccessScope(
            document_id="doc_A",
            organization_id="org_B",
            owner_id="bob",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_cross_organization_read_grant_rejected(db):
    add_document(db, "doc_A", "org_A")
    db.add(
        DocumentAccessScope(
            document_id="doc_A",
            organization_id="org_A",
            owner_id="alice",
        )
    )
    db.commit()

    # bob 仅属于 org_B，不能被授予 org_A 文档的读取权限。
    db.add(
        DocumentReadGrant(
            document_id="doc_A",
            organization_id="org_A",
            reader_id="bob",
            granted_by="alice",
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_legacy_document_without_org_cannot_get_acl_scope(db):
    add_document(
        db,
        "legacy",
        None,
        file_hash="legacy_hash",
    )
    db.commit()

    db.add(
        DocumentAccessScope(
            document_id="legacy",
            organization_id="org_A",
            owner_id="alice",
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
