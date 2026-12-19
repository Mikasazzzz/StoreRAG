from pathlib import Path

from langchain_core.documents import Document
from langchain_community.document_loaders import PyPDFLoader


class DocumentParser:
    """将不同格式的文档统一转换为 LangChain Document。"""

    SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}

    def parse(
        self,
        file_path: Path,
        document_id: str,
    ) -> list[Document]:
        extension = file_path.suffix.lower()

        if extension not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(f"不支持的文件格式: {extension}")

        if not file_path.is_file():
            raise FileNotFoundError("文件不存在")

        if extension == ".pdf":
            # mode=page: 按照 PDF 的页面来加载，每一页生成一个独立的 LangChain Document 对象
            loader = PyPDFLoader(str(file_path), mode="page")
            documents = loader.load()
        else:
            # TXT / Markdown：当前统一按 UTF-8 读取
            content = file_path.read_text(encoding="utf-8")

            documents = [
                Document(
                    page_content=content,
                    metadata={},
                )
            ]

        # 统一处理元数据，供后续引用与检索使用
        for doc in documents:
            page = doc.metadata.get("page")

            doc.metadata.update({
                "document_id": document_id,
                "source": file_path.name,
                "file_type": extension,
                "page_number": page + 1 if page is not None else None,
            })

        return documents