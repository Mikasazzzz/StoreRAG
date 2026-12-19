"""对外公开的文档元数据；禁止把服务器文件路径和内部异常返回给客户端。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: str
    filename: str
    file_size: int
    status: str
    total_chunks: int
    created_at: datetime
    updated_at: datetime

    # ACL 标记：前端只根据这些标记展示操作入口，最终仍由后端校验。
    owner_id: str | None = None
    access: Literal["owner", "admin", "shared"] | None = None
    can_share: bool = False
    can_delete: bool = False
