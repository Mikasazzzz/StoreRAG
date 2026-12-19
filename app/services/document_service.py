# 保存用户上传的文档并返回文档id等基本信息，并计算哈希值

import hashlib
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from app.core.config import get_settings


class DocumentService:
    ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
    CHUNK_SIZE = 1024 * 1024  # 每次读取 1 MB

    async def save_upload(self, file: UploadFile) -> dict:
        settings = get_settings()

        original_name = file.filename or ""
        extension = Path(original_name).suffix.lower()

        # 1. 检查文件类型
        if extension not in self.ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="仅支持 PDF、TXT、Markdown 文件",
            )

        # 2. 准备保存目录
        upload_dir = Path(settings.UPLOAD_DIR)
        await run_in_threadpool(
            upload_dir.mkdir,
            parents=True,
            exist_ok=True,
        )

        # 3. 生成唯一文件 ID
        document_id = uuid4().hex
        save_path = upload_dir / f"{document_id}{extension}"

        max_size = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        total_size = 0

        # 4. 在同一个线程池任务中分块读取和写入文件
        try:
            total_size = await run_in_threadpool(
                self._write_upload,
                file.file,
                save_path,
                max_size,
            )

        except Exception:
            # 出错时清理不完整文件
            await run_in_threadpool(
                save_path.unlink,
                missing_ok=True,
            )
            raise

        finally:
            await file.close()

        # 返回文档id 名称 大小
        return {
            "document_id": document_id,
            "filename": original_name,
            "size": total_size,
            "status": "uploaded",
            "path": str(save_path),
        }

    @classmethod
    def _write_upload(
        cls,
        source: BinaryIO,
        save_path: Path,
        max_size: int,
    ) -> int:
        """在工作线程中分块保存上传文件，并返回文件字节数。

        UploadFile.file 是 SpooledTemporaryFile。本方法只在单个线程池任务中
        访问它，读取、检查和写盘都不会阻塞事件循环。
        """

        total_size = 0

        with save_path.open("xb") as output:
            while chunk := source.read(cls.CHUNK_SIZE):
                total_size += len(chunk)

                if total_size > max_size:
                    raise HTTPException(
                        status_code=413,
                        detail="上传文件超过大小限制",
                    )

                output.write(chunk)

        if total_size == 0:
            raise HTTPException(
                status_code=400,
                detail="不能上传空文件",
            )

        return total_size

    # 静态方法 计算文档的哈希值
    # 每读取 1 MB，就把这部分内容加入同一次 SHA-256 哈希计算，最后整个文件只生成一个哈希值
    @staticmethod
    def calculate_file_hash(file_path: Path) -> str:
        sha256 = hashlib.sha256()

        with file_path.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                sha256.update(chunk)

        return sha256.hexdigest()
