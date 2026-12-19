"""Document API standalone contract checks (isolated fake JWT / ACL / FAISS).

Run at project root or inside the extracted package:
    python tests/standalone_documents_acl_check.py

These checks run the modified real FastAPI router, but substitute external
services and a small SQLite data model. They are not production integration tests.
"""

from __future__ import annotations

import importlib
import sys
import types
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import DateTime, Integer, String, delete, select, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


ROOT = Path(__file__).resolve().parents[1]

def package(name, rel):
    obj = types.ModuleType(name)
    obj.__path__ = [str(ROOT / rel)]
    sys.modules[name] = obj
    return obj

def stub(name, **attributes):
    obj = types.ModuleType(name)
    for attr, value in attributes.items():
        setattr(obj, attr, value)
    sys.modules[name] = obj
    return obj


package("app", "app")
package("app.api", "app/api")
package("app.schemas", "app/schemas")
package("app.db", "app/db")
package("app.models", "app/models")
package("app.security", "app/security")
package("app.services", "app/services")


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"
    document_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(32))
    organization_id: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(String(512))
    file_size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    total_chunks: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentReadGrant(Base):
    __tablename__ = "document_read_grants"
    document_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    reader_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(32))


class Role(str, Enum):
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class Action(str, Enum):
    UPLOAD_DOCUMENT = "upload_document"
    READ_DOCUMENT = "read_document"
    DELETE_DOCUMENT = "delete_document"
    SHARE_DOCUMENT = "share_document"


@dataclass(frozen=True)
class Principal:
    user_id: str
    organization_id: str
    role: Role
    is_active: bool = True


def is_allowed(actor, action):
    return (
        actor.is_active and
        actor.organization_id != "" and
        action == Action.UPLOAD_DOCUMENT and
        actor.role in (Role.ADMIN, Role.EDITOR)
    )


TOKENS = {
    "A-owner": Principal("alice", "org_a", Role.EDITOR),
    "A-viewer": Principal("viewer", "org_a", Role.VIEWER),
    "A-admin": Principal("admin_a", "org_a", Role.ADMIN),
    "B-admin": Principal("admin_b", "org_b", Role.ADMIN),
}


def get_current_principal(request: Request):
    auth = request.headers.get("authorization", "")
    principal = TOKENS.get(auth.removeprefix("Bearer ").strip())
    if not principal:
        raise HTTPException(status_code=401, detail="No JWT")
    return principal


engine = create_engine(
    "sqlite+pysqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(engine)
Factory = sessionmaker(bind=engine, expire_on_commit=False)

with Factory.begin() as db:
    for doc_id, owner, org in (
        ("private_a", "alice", "org_a"),
        ("shared_a", "alice", "org_a"),
        ("private_b", "admin_b", "org_b"),
    ):
        now = datetime.now(timezone.utc)
        db.add(Document(
            document_id=doc_id, owner_id=owner,
            organization_id=org,
            filename=f"{doc_id}.txt",
            file_path=f"/internal/{doc_id}.txt",
            file_size=42, status="indexed",
            total_chunks=1, created_at=now,
            updated_at=now,
        ))
    db.add(DocumentReadGrant(
        document_id="shared_a",
        reader_id="viewer",
        organization_id="org_a",
    ))


def get_db():
    with Factory() as db:
        yield db


class DocumentAuthorizationService:
    def __init__(self, db):
        self.db = db

    def allowed(self, principal, action, document_id):
        doc = self.db.get(Document, document_id)
        if doc is None or doc.organization_id != principal.organization_id:
            return False
        owner_or_admin = (
            doc.owner_id == principal.user_id or principal.role == Role.ADMIN
        )
        if action in (Action.DELETE_DOCUMENT, Action.SHARE_DOCUMENT):
            return owner_or_admin
        if action == Action.READ_DOCUMENT:
            return owner_or_admin or self.db.get(
                DocumentReadGrant, (document_id, principal.user_id)
            ) is not None
        return False

    def readable_documents_query(self, principal):
        visible_ids = [
            document.document_id
            for document in self.db.scalars(select(Document)).all()
            if self.allowed(
                principal, Action.READ_DOCUMENT, document.document_id
            )
        ]
        return select(Document).where(Document.document_id.in_(visible_ids))

    def grant_read(self, principal, document_id, reader_id):
        if reader_id != "viewer":
            raise ValueError("unknown reader")
        if not self.allowed(principal, Action.SHARE_DOCUMENT, document_id):
            raise PermissionError()
        if self.db.get(DocumentReadGrant, (document_id, reader_id)) is None:
            self.db.add(DocumentReadGrant(
                document_id=document_id, reader_id=reader_id,
                organization_id=principal.organization_id,
            ))

    def revoke_read(self, principal, document_id, reader_id):
        if not self.allowed(principal, Action.SHARE_DOCUMENT, document_id):
            raise PermissionError()
        self.db.execute(
            delete(DocumentReadGrant).where(
                DocumentReadGrant.document_id == document_id,
                DocumentReadGrant.reader_id == reader_id,
                DocumentReadGrant.organization_id == principal.organization_id,
            )
        )


class FakeIngestion:
    called = []
    async def prepare_upload(self, file, *, actor):
        self.called.append((file.filename, actor.user_id, actor.organization_id))
        return {
            "document_id": "existing_a", "status": "duplicate",
            "filename": file.filename, "total_chunks": 1
        }
    def process_document(self, document_id):
        raise AssertionError("duplicate must not enqueue background task")


class FakeFaiss:
    calls = []
    def get_document_chunks(self, document_id):
        self.calls.append(document_id)
        return [{"chunk_id": "chunk1", "content": document_id,
                 "metadata": {"document_id": document_id}}]


@dataclass
class ToolActor:
    actor_id: str
    role: str
    organization_id: str


class FakeToolGateway:
    audits = []
    deletes = []
    def delete_document(self, document_id):
        self.deletes.append(document_id)
        return {"document_id": document_id, "status": "deleted"}
    def record_direct_delete(self, actor, document_id, result):
        self.audits.append((actor.actor_id, actor.organization_id, document_id))


fake_ingestion = FakeIngestion()
fake_faiss = FakeFaiss()
fake_gateway = FakeToolGateway()


def get_document_ingestion_service():
    return fake_ingestion

def get_faiss_service():
    return fake_faiss

def get_tool_gateway_service():
    return fake_gateway

def get_admin_tool_actor(
    principal=Depends(get_current_principal),
):
    if principal.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="admin required")
    return ToolActor(
        actor_id=principal.user_id, role=principal.role.value,
        organization_id=principal.organization_id,
    )


stub("app.db.session", get_db=get_db)
stub("app.dependencies",
     get_admin_tool_actor=get_admin_tool_actor,
     get_document_ingestion_service=get_document_ingestion_service,
     get_faiss_service=get_faiss_service,
     get_tool_gateway_service=get_tool_gateway_service)
stub("app.models.document", Document=Document)
stub("app.models.document_access", DocumentReadGrant=DocumentReadGrant)
stub("app.security.dependencies", get_current_principal=get_current_principal)
stub("app.security.policies", Action=Action, Principal=Principal,
     is_allowed=is_allowed)
stub("app.services.document_authorization_service",
     DocumentAuthorizationService=DocumentAuthorizationService)
stub("app.services.document_ingestion_service",
     DocumentIngestionService=FakeIngestion)
stub("app.services.faiss_service", FAISSService=FakeFaiss)
stub("app.services.tool_gateway_service",
     ToolActor=ToolActor, ToolGatewayService=FakeToolGateway)

doc_api = importlib.import_module("app.api.documents")
app = FastAPI()
app.include_router(doc_api.router)


def call(method, path, *, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return getattr(client, method)(path, headers=headers, **kwargs)


with TestClient(app) as client:
    root = "/api/v1/documents"
    results = []

    # Unauthenticated access cannot reach even the document list.
    assert call("get", root + "/").status_code == 401
    assert call("get", root + "/private_a").status_code == 401
    assert call("get", root + "/private_a/chunks").status_code == 401
    results.append("JWT required for list/detail/chunks")

    # Owner sees own docs but never another organization.
    visible_owner = call("get", root + "/", token="A-owner")
    assert visible_owner.status_code == 200, visible_owner.text
    owner_ids = {row["document_id"] for row in visible_owner.json()}
    assert owner_ids == {"private_a", "shared_a"}
    assert "file_path" not in visible_owner.json()[0]
    assert "error_message" not in visible_owner.json()[0]
    results.append("ACL list + no internal file paths")

    # Viewer only sees shared docs, including via chunks.
    list_viewer = call("get", root + "/", token="A-viewer")
    assert {d["document_id"] for d in list_viewer.json()} == {"shared_a"}
    assert call("get", root + "/private_a", token="A-viewer").status_code == 404
    before = len(fake_faiss.calls)
    assert call("get", root + "/private_a/chunks", token="A-viewer").status_code == 404
    assert len(fake_faiss.calls) == before
    assert call("get", root + "/shared_a/chunks", token="A-viewer").status_code == 200
    results.append("Viewer private doc denied before FAISS access")

    # Cross-org admin must not receive A's doc or chunks.
    assert call("get", root + "/private_a", token="B-admin").status_code == 404
    assert call("get", root + "/private_a/chunks", token="B-admin").status_code == 404
    results.append("Cross-org admin read/chunks denied")

    # Upload requires admin/editor and passes the authenticated principal.
    upload = {"file": ("upload.txt", b"test data", "text/plain")}
    assert call("post", root + "/upload", token="A-viewer", files=upload).status_code == 403
    assert call("post", root + "/upload", token="A-owner", files=upload).status_code == 200
    assert fake_ingestion.called == [("upload.txt", "alice", "org_a")]
    results.append("Upload role + actor propagated")

    # Share/revoke changes document detail visibility.
    assert call("post", root + "/private_a/readers/viewer", token="A-owner").status_code == 204
    assert call("get", root + "/private_a", token="A-viewer").status_code == 200
    assert call("delete", root + "/private_a/readers/viewer", token="A-owner").status_code == 204
    assert call("get", root + "/private_a", token="A-viewer").status_code == 404
    results.append("Share and revoke restrict visibility")

    # Keep prior admin-only delete behavior; document ACL is an extra gate.
    assert call("delete", root + "/private_a", token="A-owner").status_code == 403
    assert call("delete", root + "/private_a", token="B-admin").status_code == 404
    assert fake_gateway.deletes == []
    assert call("delete", root + "/private_a", token="A-admin").status_code == 200
    assert fake_gateway.deletes == ["private_a"]
    assert fake_gateway.audits[0] == ("admin_a", "org_a", "private_a")
    results.append("Admin direct deletion respects document ACL")

print(f"{len(results)} Document API contract checks passed:")
for item in results:
    print("  [PASS]", item)
