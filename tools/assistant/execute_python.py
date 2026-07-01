"""助手工具：在对话中执行一段 Python 代码（如 HTTP 查询、格式化），结果返回给 LLM。仅用于助手，与关键词 action 执行隔离。"""
import sys
import io
import traceback
from typing import Dict, Any
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from config.logging import api_logger


class AssistantExecutePythonTool(BaseTool):
    """仅助手用：执行 Python 代码片段并返回结果（供 LLM 再组织回复）"""

    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_execute_python"

    def get_description(self) -> str:
        return "在助手对话中执行一段 Python 代码（如 HTTP 请求、数据整理），将 stdout 或 result 变量返回。仅用于一次性计算/查询，不要执行危险操作。"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "code": {"type": "string", "required": True, "description": "要执行的 Python 代码。可设置 result = ... 供返回；否则返回 stdout"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        code = (tool_call.parameters.get("code") or "").strip()
        if not code:
            raise ValueError("code 不能为空")
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        stdout_capture = io.StringIO()
        stderr_capture = io.StringIO()
        try:
            sys.stdout = stdout_capture
            sys.stderr = stderr_capture
            exec_globals = {"__builtins__": __builtins__}
            exec_locals = {}
            exec(code, exec_globals, exec_locals)
            stdout_out = stdout_capture.getvalue()
            stderr_out = stderr_capture.getvalue()
            result = exec_locals.get("result")
            return {
                "success": True,
                "stdout": stdout_out,
                "stderr": stderr_out,
                "result": result,
            }
        except Exception as e:
            api_logger.exception("assistant_execute_python 执行异常")
            return {
                "success": False,
                "error": str(e),
                "traceback": traceback.format_exc(),
                "stdout": stdout_capture.getvalue(),
                "stderr": stderr_capture.getvalue(),
            }
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
