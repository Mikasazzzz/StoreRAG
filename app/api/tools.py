"""KnowFlow 受控写工具 API。

所有工具接口均要求 JWT 认证。
具体操作权限继续由 ToolGatewayService 检查。
"""

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
)

from app.dependencies import (
    get_tool_actor,
    get_tool_gateway_service,
)

from app.schemas.tool import (
    ConfirmToolRequest,
    DeleteDocumentToolRequest,
    ToolAuditEvent,
    ToolDefinitionResponse,
    ToolOperationResponse,
)

from app.services.tool_gateway_service import (
    ToolActor,
    ToolConflictError,
    ToolDisabledError,
    ToolExecutionError,
    ToolExpiredError,
    ToolGatewayService,
    ToolNotFoundError,
    ToolPermissionError,
)


# ============================================================
# 1. 创建路由
# ============================================================

router = APIRouter(
    prefix="/api/v1/tools",
    tags=["Controlled Tools"],

    # 新增：保护整个工具 API。
    # 包括以后新增的路由。
    dependencies=[
        Depends(get_tool_actor)
    ],
)


# ============================================================
# 2. 工具异常统一转换为 HTTP 错误
# ============================================================

def _raise_tool_http_error(exc: Exception) -> None:

    if isinstance(exc, ToolNotFoundError):
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ToolPermissionError):
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ToolExpiredError):
        raise HTTPException(
            status_code=410,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ToolConflictError):
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ToolDisabledError):
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ToolExecutionError):
        raise HTTPException(
            status_code=500,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ValueError):
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    raise exc


# ============================================================
# 3. 查询工具定义
# ============================================================

@router.get(
    "/definitions",
    response_model=ToolDefinitionResponse,
)
def tool_definitions(
    service: ToolGatewayService = Depends(
        get_tool_gateway_service
    ),
):
    """查看可用工具定义，需要登录。"""

    return service.definitions()


# ============================================================
# 4. 创建文档删除申请
# ============================================================

@router.post(
    "/documents/delete/request",
    response_model=ToolOperationResponse,
    status_code=202,
)
def request_document_delete(
    data: DeleteDocumentToolRequest,

    actor: ToolActor = Depends(
        get_tool_actor
    ),

    service: ToolGatewayService = Depends(
        get_tool_gateway_service
    ),
):
    """创建待确认的删除操作，不立即执行删除。"""

    try:
        return service.request_delete(
            actor,
            document_id=data.document_id,
            reason=data.reason,
            idempotency_key=data.idempotency_key,
        )

    except Exception as exc:
        _raise_tool_http_error(exc)
        raise


# ============================================================
# 5. 确认并执行文档删除
# ============================================================

@router.post(
    "/operations/{operation_id}/confirm",
    response_model=ToolOperationResponse,
)
def confirm_tool_operation(
    operation_id: str,
    data: ConfirmToolRequest,

    actor: ToolActor = Depends(
        get_tool_actor
    ),

    service: ToolGatewayService = Depends(
        get_tool_gateway_service
    ),
):
    """操作者确认后，执行受控删除。"""

    try:
        return service.confirm_delete(
            actor,
            operation_id=operation_id,
            confirmation_token=data.confirmation_token,
        )

    except Exception as exc:
        _raise_tool_http_error(exc)
        raise


# ============================================================
# 6. 查询工具操作状态
# ============================================================

@router.get(
    "/operations/{operation_id}",
    response_model=ToolOperationResponse,
)
def get_tool_operation(
    operation_id: str,

    actor: ToolActor = Depends(
        get_tool_actor
    ),

    service: ToolGatewayService = Depends(
        get_tool_gateway_service
    ),
):
    """查询当前操作者可查看的操作状态。"""

    try:
        return service.get_operation(
            actor,
            operation_id,
        )

    except Exception as exc:
        _raise_tool_http_error(exc)
        raise


# ============================================================
# 7. 查看操作审计日志
# ============================================================

@router.get(
    "/audit",
    response_model=list[ToolAuditEvent],
)
def list_tool_audit(
    limit: int = Query(
        default=50,
        ge=1,
        le=500,
    ),

    actor: ToolActor = Depends(
        get_tool_actor
    ),

    service: ToolGatewayService = Depends(
        get_tool_gateway_service
    ),
):
    """查看工具审计记录；角色权限由服务层判断。"""

    try:
        return service.list_audit(
            actor,
            limit=limit,
        )

    except Exception as exc:
        _raise_tool_http_error(exc)
        raise