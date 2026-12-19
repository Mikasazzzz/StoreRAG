import math
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from langchain_core.embeddings import Embeddings

from app.db.session import get_db
from app.security.dependencies import get_current_principal
from app.security.policies import Principal, Role
from app.services.document_service import DocumentService
from app.services.retrieval_acl_service import RetrievalScope


def make_scope(*document_ids: str) -> RetrievalScope:
    """构造仅供测试使用的服务端授权范围。"""

    return RetrievalScope(
        actor_id="test-user",
        organization_id="org-test",
        allowed_document_ids=frozenset(document_ids),
    )


def filter_authorized(documents, allowed_document_ids):
    """按测试假数据中的 document_id 过滤候选文档。"""

    return [
        document
        for document in documents
        if str(
            document.metadata.get("document_id") or ""
        ) in allowed_document_ids
    ]


def install_api_auth(
    app,
    *,
    user_id: str = "test-user",
    organization_id: str = "org-test",
    role: Role = Role.ADMIN,
    session_factory=None,
) -> Principal:
    """把测试 app 的身份与数据库依赖替换为可信测试实现。"""

    principal = Principal(
        user_id=user_id,
        organization_id=organization_id,
        role=role,
    )
    app.dependency_overrides[get_current_principal] = (
        lambda: principal
    )

    if session_factory is not None:
        def _get_db():
            with session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = _get_db

    return principal


class FakeEmbeddingService(Embeddings):
    """不加载真实模型的确定性 512 维 Embedding。"""

    def __init__(self):
        self.model = self
        self.document_calls = 0
        self.query_calls = 0

    @staticmethod
    def _embed(text: str) -> list[float]:
        vector = [0.0] * 512

        for index, character in enumerate(text):
            vector[(ord(character) + index) % 512] += 1.0

        norm = math.sqrt(sum(value * value for value in vector))
        if norm:
            vector = [value / norm for value in vector]

        return vector

    def embed_documents(self, documents) -> list[list[float]]:
        self.document_calls += len(documents)
        return [
            self._embed(document.page_content)
            for document in documents
        ]

    def embed_query(self, query: str) -> list[float]:
        self.query_calls += 1
        return self._embed(query)


class TemporaryUploadService:
    """把上传内容写入临时目录，供集成测试使用。"""

    calculate_file_hash = staticmethod(
        DocumentService.calculate_file_hash
    )

    def __init__(self, root: Path):
        self.root = root

    async def save_upload(self, file: UploadFile) -> dict:
        content = await file.read()
        original_name = file.filename or "document.txt"
        extension = Path(original_name).suffix.lower()
        document_id = uuid4().hex
        save_path = self.root / f"{document_id}{extension}"
        save_path.write_bytes(content)
        await file.close()

        return {
            "document_id": document_id,
            "filename": original_name,
            "size": len(content),
            "status": "uploaded",
            "path": str(save_path),
        }


class FailingPipeline:
    def process(self, file_path: Path, document_id: str):
        raise ValueError("模拟解析失败")
