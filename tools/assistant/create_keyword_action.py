"""助手工具：创建「执行 Python 代码」类型的关键词回复（reply_type=action）"""
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.keyword import KeywordCreate, MatchType, ReplyType
from services.keyword_service import KeywordService
from config.logging import api_logger


class AssistantCreateKeywordActionTool(BaseTool):
    """创建关键词，回复类型为执行 Python 代码（action）。用户可说：帮我加一个关键词「退货」，用 HTTP 查完再回复。"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_create_keyword_action"

    def get_description(self) -> str:
        return "创建一条「执行 Python 代码」的关键词回复。参数：keyword(必填), match_type(默认contains), groups(群名称列表), python_code(必填，命中关键词时执行的 Python 代码)。代码中可使用 context 等变量，执行结果会作为回复发给用户。"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "keyword": {"type": "string", "required": True, "description": "关键词"},
            "match_type": {"type": "string", "required": False, "description": "匹配类型，默认 contains"},
            "groups": {"type": "array", "items": {"type": "string"}, "required": False, "description": "适用群组/私聊名称列表，空则全部群"},
            "python_code": {"type": "string", "required": True, "description": "命中后执行的 Python 代码"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        keyword = (p.get("keyword") or "").strip()
        if not keyword:
            raise ValueError("keyword 不能为空")
        python_code = p.get("python_code")
        if python_code is None:
            raise ValueError("python_code 不能为空")
        python_code = str(python_code).strip()
        match_type = MatchType.CONTAINS
        if p.get("match_type"):
            try:
                match_type = MatchType(str(p["match_type"]).strip().lower())
            except ValueError:
                pass
        groups = p.get("groups")
        if not isinstance(groups, list):
            groups = [str(groups)] if groups else []
        groups = [str(g).strip() for g in groups if g]
        data = KeywordCreate(
            keyword=keyword,
            match_type=match_type,
            reply_type=ReplyType.ACTION,
            reply_content=python_code,
            priority=0,
            is_case_sensitive=False,
            enabled=True,
            groups=groups,
        )
        svc = KeywordService(self.db)
        kw = svc.create_keyword(data)
        return {"success": True, "message": "已创建「执行 Python」关键词", "id": kw.id, "keyword": kw.keyword}
