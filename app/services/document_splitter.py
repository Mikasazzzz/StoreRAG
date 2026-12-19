# 文档切分代码

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


class DocumentSplitter:
    def __init__(self):
        self.text_splitter = RecursiveCharacterTextSplitter(
            # 递归切分
            chunk_size=500,
            chunk_overlap=100,
            length_function=len,
            add_start_index=True,#在 metadata 中记录片段在原始 Document 中的起始位置
            separators=["\n\n", "\n", "。", "！", "？", " ", ""],
        )

    def split(self, documents: list[Document]) -> list[Document]:
        # 1. 去掉空白文档
        valid_documents = [
            doc for doc in documents
            if doc.page_content.strip()
        ]

        # 2. 执行文本切分
        # 切分后的每一个chunk依旧是Document的一个对象
        chunks = self.text_splitter.split_documents(valid_documents)

        # 3. 为每一个 Chunk 添加唯一标识
        for index, chunk in enumerate(chunks):
            document_id = chunk.metadata.get("document_id", "unknown")

            chunk.metadata["chunk_id"] = f"{document_id}_{index}"
            chunk.metadata["chunk_index"] = index

        return chunks