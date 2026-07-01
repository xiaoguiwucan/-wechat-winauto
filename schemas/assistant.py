"""
智能体助手相关数据模式
"""
from typing import Optional, List, Any, Dict
from pydantic import BaseModel, Field

from schemas.llm import ChatMessage


class AssistantChatRequest(BaseModel):
    """助手聊天请求"""
    messages: List[ChatMessage] = Field(..., min_length=1, description="消息列表")
    session_id: Optional[str] = Field(None, description="会话ID，用于后续持久化或限流")
    stream: bool = Field(False, description="是否流式输出，首版仅支持 False")


class AssistantChatResponse(BaseModel):
    """助手聊天响应"""
    content: str = Field(..., description="助手回复内容")
    tool_summary: Optional[List[Dict[str, Any]]] = Field(None, description="本轮执行的工具调用摘要")
    usage: Optional[Dict[str, Any]] = Field(None, description="Token 使用统计")
    model_used: Optional[str] = Field(None, description="使用的模型名称")
