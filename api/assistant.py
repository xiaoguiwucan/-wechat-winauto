"""
智能体助手 API
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database.base import get_db
from core.dependencies import get_current_user
from models.user import User
from schemas.assistant import AssistantChatRequest, AssistantChatResponse
from services.assistant_service import AssistantService
from config.logging import api_logger

router = APIRouter()


@router.post("/chat", response_model=AssistantChatResponse)
async def assistant_chat(
    request: AssistantChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """智能体助手对话。支持多轮消息；若启用工具则执行后会将结果回传 LLM 再回复。"""
    try:
        service = AssistantService(db)
        context = {"user_id": current_user.id}
        result = await service.chat(
            messages=request.messages,
            session_id=request.session_id,
            stream=request.stream,
            context=context,
        )
        return AssistantChatResponse(
            content=result["content"],
            tool_summary=result.get("tool_summary"),
            usage=result.get("usage"),
            model_used=result.get("model_used"),
        )
    except Exception as e:
        api_logger.error(f"助手对话失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="助手对话请求失败",
        )
