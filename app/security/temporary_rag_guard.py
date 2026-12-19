"""过渡期安全门：尚未完成文档 ACL 的 RAG 路由必须先关闭。

下一阶段将所有 Chat/Basic/GraphRAG 节点完成 ACL 贯通后，才能移除此依赖。
"""
from fastapi import HTTPException


def block_unprotected_rag() -> None:
    """避免用户通过旧 Chat/GraphRAG 入口绕过文档级权限。"""
    raise HTTPException(
        status_code=503,
        detail="该 RAG 入口的文档权限隔离尚未完成，暂时不可用",
    )
