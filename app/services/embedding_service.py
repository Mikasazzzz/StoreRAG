# 把chunks和query都转换成向量

from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings

from app.core.config import get_settings


class EmbeddingService:

    def __init__(
        self,
        model_name: str | None = None,
        device: str | None = None,
    ):
        settings = get_settings()

        self.model = HuggingFaceEmbeddings(
            model_name=model_name or settings.EMBEDDING_MODEL_PATH,
            model_kwargs={
                "device": device or settings.EMBEDDING_DEVICE,
            },
            encode_kwargs={
                "normalize_embeddings": True, #将向量归一化到单位长度
            },
        )

    def embed_documents(
        self,
        documents: list[Document],
    ) -> list[list[float]]:

        texts = [
            doc.page_content
            for doc in documents
        ]

        if not texts:
            return []

        vectors = self.model.embed_documents(texts)

        return vectors

    def embed_query(self, query: str) -> list[float]:

        instruction = "为这个句子生成表示以用于检索相关文章："

        vector = self.model.embed_query(
            instruction + query
        )

        return vector
