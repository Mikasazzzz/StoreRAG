#DocumentPipeline 不负责自己解析 PDF，也不负责自己切分文本。它只负责安排这两个步骤的执行顺序

from pathlib import Path

from langchain_core.documents import Document

from app.services.document_parser import DocumentParser
from app.services.document_splitter import DocumentSplitter


class DocumentPipeline:

    def __init__(self):
        self.parser = DocumentParser()
        self.splitter = DocumentSplitter()

    def process(
        self,
        file_path: Path,
        document_id: str,
    ) -> list[Document]:

        # 第一步：解析原始文档
        documents = self.parser.parse(
            file_path,
            document_id,
        )

        # 第二步：对解析后的文档进行切分
        chunks = self.splitter.split(documents)

        # 第三步：返回切分结果
        return chunks