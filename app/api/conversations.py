"""当前用户的聊天历史。"""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.conversation import ConversationResponse
from app.security.dependencies import get_current_principal
from app.security.policies import Principal
from app.services.chat_history_service import ChatHistoryService


router = APIRouter(
    prefix="/api/v1/conversations",
    tags=["Conversations"],
)


def _identity(principal: Principal) -> tuple[str, str]:
    if (
        not principal.is_active
        or not principal.user_id
        or not principal.organization_id
    ):
        raise HTTPException(status_code=403, detail="当前身份无效")
    return principal.user_id, principal.organization_id


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    user_id, organization_id = _identity(principal)
    return ChatHistoryService(db).list_sessions(
        user_id=user_id,
        organization_id=organization_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationResponse,
)
def get_conversation(
    conversation_id: str,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    user_id, organization_id = _identity(principal)
    session = ChatHistoryService(db).get_session(
        user_id=user_id,
        organization_id=organization_id,
        conversation_id=conversation_id,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    user_id, organization_id = _identity(principal)
    deleted = ChatHistoryService(db).delete_session(
        user_id=user_id,
        organization_id=organization_id,
        conversation_id=conversation_id,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="会话不存在")
    return Response(status_code=204)
