"""KnowFlow 文档 API：JWT + 文档级 ACL + 组织隔离。

本文件与之前的 DocumentAuthorizationService / prepare_upload(file, actor=...)
配合使用。普通文档的读取、Chunk、列表和共享都必须在 PostgreSQL ACL
检查之后执行。管理员直接删除仍受工具写开关约束。
"""

import logging

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.dependencies import (
    get_admin_tool_actor,
    get_document_ingestion_service,
    get_faiss_service,
    get_tool_gateway_service,
)
from app.models.document import Document
from app.models.document_access import DocumentReadGrant
from app.schemas.document import DocumentResponse
from app.security.dependencies import get_current_principal
from app.security.policies import Action, Principal, Role, is_allowed
from app.services.document_authorization_service import (
    DocumentAuthorizationService,
)
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.faiss_service import FAISSService
from app.services.tool_gateway_service import (
    ToolActor,
    ToolGatewayService,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/documents",
    tags=["Documents"],
)


def _require_document_access(
    db: Session,
    actor: Principal,
    document_id: str,
    action: Action,
) -> Document:
    """不泄露其他组织或未授权文档是否存在，统一返回 404。"""

    if not actor.is_active or not actor.user_id or not actor.organization_id:
        raise HTTPException(status_code=403, detail="当前身份无效")

    document = db.get(Document, document_id)
    if (
        document is None
        or not document.organization_id
        or document.organization_id != actor.organization_id
    ):
        raise HTTPException(status_code=404, detail="文档不存在")

    authorization = DocumentAuthorizationService(db)
    if not authorization.allowed(actor, action, document_id):
        raise HTTPException(status_code=404, detail="文档不存在")

    return document


def _serialize_document(
    actor: Principal,
    document: Document,
    authorization: DocumentAuthorizationService,
) -> DocumentResponse:
    """附带当前用户对文档的 ACL 能力标记。"""

    resource = authorization.resource(document.document_id)
    if resource is None:
        access = None
    elif actor.role == Role.ADMIN:
        access = "admin"
    elif resource.owner_id == actor.user_id:
        access = "owner"
    else:
        access = "shared"

    return DocumentResponse(
        document_id=document.document_id,
        filename=document.filename,
        file_size=document.file_size,
        status=document.status,
        total_chunks=document.total_chunks,
        created_at=document.created_at,
        updated_at=document.updated_at,
        owner_id=resource.owner_id if resource else None,
        access=access,
        can_share=bool(
            resource
            and is_allowed(actor, Action.SHARE_DOCUMENT, resource)
        ),
        can_delete=bool(
            resource
            and is_allowed(actor, Action.DELETE_DOCUMENT, resource)
        ),
    )


@router.get("/", response_model=list[DocumentResponse])
def list_documents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
):
    """只返回当前组织、当前用户有读取权限的文档。"""

    if not actor.is_active or not actor.user_id or not actor.organization_id:
        raise HTTPException(status_code=403, detail="当前身份无效")

    authorization = DocumentAuthorizationService(db)

    # readable_documents_query 内部按管理员/所有者/分享权限筛选。
    # 这里额外限定组织，避免未来查询实现变化造成跨租户结果。
    stmt = (
        authorization.readable_documents_query(actor)
        .where(
            Document.organization_id == actor.organization_id,
            Document.status != "deleted",
        )
        .distinct()
        .order_by(
            Document.created_at.desc(),
            Document.document_id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return [
        _serialize_document(actor, document, authorization)
        for document in db.scalars(stmt).all()
    ]


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: str,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
):
    """查看文档元数据之前必须验证读取权限。"""

    document = _require_document_access(
        db, actor, document_id, Action.READ_DOCUMENT
    )
    if document.status == "deleted":
        raise HTTPException(status_code=404, detail="文档不存在")
    return _serialize_document(
        actor,
        document,
        DocumentAuthorizationService(db),
    )


@router.post("/upload", status_code=202)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    ingestion_service: DocumentIngestionService = Depends(
        get_document_ingestion_service
    ),
    actor: Principal = Depends(get_current_principal),
):
    """只允许 Admin/Editor 上传；文档与 ACL 同事务登记。"""

    if not is_allowed(actor, Action.UPLOAD_DOCUMENT):
        raise HTTPException(status_code=403, detail="当前用户无权上传文档")

    try:
        result = await ingestion_service.prepare_upload(
            file,
            actor=actor,
        )

        # 同组织内已授权的重复文档可被安全复用。
        if result["status"] == "duplicate":
            return JSONResponse(status_code=200, content=result)

        background_tasks.add_task(
            ingestion_service.process_document,
            result["document_id"],
        )
        return result

    except HTTPException:
        raise
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("文档上传失败")
        raise HTTPException(status_code=500, detail="文档上传失败") from exc


@router.get("/{document_id}/chunks")
async def list_document_chunks(
    document_id: str,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
    faiss_service: FAISSService = Depends(get_faiss_service),
):
    """先检查 PostgreSQL ACL，才能读取 FAISS 里的原始 Chunk。"""

    document = _require_document_access(
        db, actor, document_id, Action.READ_DOCUMENT
    )
    if document.status != "indexed":
        return {
            "document_id": document_id,
            "total_chunks": 0,
            "chunks": [],
        }

    chunks = await run_in_threadpool(
        faiss_service.get_document_chunks, document_id
    )

    # 防止长时间磁盘 I/O 期间授权被撤销后继续返回旧内容。
    db.expire_all()
    document = _require_document_access(
        db, actor, document_id, Action.READ_DOCUMENT
    )
    if document.status != "indexed":
        raise HTTPException(status_code=409, detail="文档状态已变化，请重试")

    return {
        "document_id": document_id,
        "total_chunks": len(chunks),
        "chunks": chunks,
    }


@router.get("/{document_id}/readers")
def list_document_readers(
    document_id: str,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
):
    """仅文档的分享管理者可以查看读取授权名单。"""

    _require_document_access(
        db, actor, document_id, Action.SHARE_DOCUMENT
    )
    reader_ids = list(db.scalars(
        select(DocumentReadGrant.reader_id)
        .where(
            DocumentReadGrant.document_id == document_id,
            DocumentReadGrant.organization_id == actor.organization_id,
        )
        .order_by(DocumentReadGrant.reader_id)
    ).all())
    return {
        "document_id": document_id,
        "reader_ids": reader_ids,
    }


@router.post("/{document_id}/readers/{reader_id}", status_code=204)
def grant_document_read(
    document_id: str,
    reader_id: str,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
):
    """验证分享权限、被授权用户的组织成员关系后再写入授权。"""

    _require_document_access(
        db, actor, document_id, Action.SHARE_DOCUMENT
    )
    try:
        DocumentAuthorizationService(db).grant_read(
            actor, document_id, reader_id
        )
        db.commit()
    except (PermissionError, ValueError) as exc:
        db.rollback()
        # 避免通过报错探测其他组织的用户或文档。
        raise HTTPException(
            status_code=404, detail="文档或用户不存在"
        ) from exc
    except Exception:
        db.rollback()
        raise


@router.delete("/{document_id}/readers/{reader_id}", status_code=204)
def revoke_document_read(
    document_id: str,
    reader_id: str,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
):
    """撤销读取授权，拒绝跨组织操作。"""

    _require_document_access(
        db, actor, document_id, Action.SHARE_DOCUMENT
    )
    try:
        DocumentAuthorizationService(db).revoke_read(
            actor, document_id, reader_id
        )
        db.commit()
    except (PermissionError, ValueError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=404, detail="文档或用户不存在"
        ) from exc
    except Exception:
        db.rollback()
        raise


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_principal),
    admin_actor: ToolActor = Depends(get_admin_tool_actor),
    tool_gateway: ToolGatewayService = Depends(get_tool_gateway_service),
):
    """保留原来的管理员直删入口，增加文档 ACL；工具写开关仍生效。"""

    # get_admin_tool_actor 来自相同的 JWT Principal；防止依赖装配错位。
    if (
        admin_actor.actor_id != actor.user_id
        or admin_actor.organization_id != actor.organization_id
        or admin_actor.role != actor.role.value
    ):
        raise HTTPException(status_code=403, detail="删除身份校验失败")

    _require_document_access(
        db, actor, document_id, Action.DELETE_DOCUMENT
    )

    # 复用 main.py 已绑定给 ToolGateway 的真实删除服务。
    # 禁止在路由里临时构造一个只清理 FAISS、不清理 Neo4j 的服务。
    delete_callback = tool_gateway.delete_document
    if not callable(delete_callback):
        raise HTTPException(status_code=503, detail="删除服务未配置")

    try:
        result = await run_in_threadpool(delete_callback, document_id)
    except ValueError as exc:
        # 不泄露其他组织文档存在性，只有当前组织可进入删除回调。
        if str(exc) == "文档不存在":
            raise HTTPException(status_code=404, detail="文档不存在") from exc
        raise HTTPException(
            status_code=409, detail="文档当前状态不允许删除"
        ) from exc

    tool_gateway.record_direct_delete(
        admin_actor, document_id, result
    )
    return result
