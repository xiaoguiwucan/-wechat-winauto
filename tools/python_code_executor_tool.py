"""
Python代码执行工具
提供Python代码执行功能
"""
import sys
import io
import traceback
import time
from typing import Dict, Any, List
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.tool_calling import ToolCall, ToolCallResult, ToolExecutionRequest, ToolType
from schemas.base_tool import BaseTool
from config.logging import api_logger


class PythonCodeExecutorTool(BaseTool):
    """Python代码执行工具"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_name(self) -> str:
        """获取工具名称"""
        return "python_code_executor"
    
    def get_description(self) -> str:
        """获取工具描述"""
        return "执行Python代码"
    
    def get_tool_type(self) -> ToolType:
        """获取工具类型"""
        return ToolType.SYSTEM_ACTION
    
    def get_parameters(self) -> Dict[str, Any]:
        """获取工具参数定义"""
        return {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "要执行的Python代码"
                },
                "context": {
                    "type": "object",
                    "description": "消息上下文信息",
                    "properties": {
                        "user_id": {"type": "string", "description": "用户ID"},
                        "group_id": {"type": "string", "description": "聊天配置ID"},
                        "group_name": {"type": "string", "description": "群组/私聊名称"},
                        "message_content": {"type": "string", "description": "消息内容"},
                        "keyword": {"type": "string", "description": "匹配的关键词"},
                        "message_timestamp": {"type": "string", "description": "消息时间戳"},
                        "message_type": {"type": "string", "description": "消息类型"},
                        "sender_id": {"type": "string", "description": "发送者ID"},
                        "sender_name": {"type": "string", "description": "发送者名称"},
                        "chat_type": {"type": "string", "description": "聊天类型"},
                        "direction": {"type": "string", "description": "消息方向"}
                    }
                }
            },
            "required": ["code"]
        }
    
    def is_enabled(self) -> bool:
        """检查工具是否启用"""
        return True
    
    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        """执行Python代码"""
        try:
            # 获取代码内容
            code_content = tool_call.parameters.get("code", "")
            if not code_content:
                raise ValueError("代码内容不能为空")
            
            # 跳过安全检查，允许所有操作
            
            # 获取上下文信息
            context = tool_call.parameters.get("context", {})
            
            # 执行代码
            result = self._execute_code(code_content, context)
            
            return {
                "success": True,
                "result": result,
                "execution_time": time.time(),
                "message": "代码执行成功"
            }
            
        except Exception as e:
            api_logger.error(f"Python代码执行失败: {e}")
            return {
                "success": False,
                "error": str(e),
                "execution_time": time.time(),
                "message": f"代码执行失败: {str(e)}"
            }
    
    def _execute_code(self, code: str, context: Dict[str, Any] = None) -> Any:
        """执行Python代码"""
        # 捕获输出
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        
        try:
            # 重定向输出
            stdout_capture = io.StringIO()
            stderr_capture = io.StringIO()
            sys.stdout = stdout_capture
            sys.stderr = stderr_capture
            
            # 创建执行环境，包含上下文信息
            exec_globals = globals().copy()
            exec_locals = locals().copy()
            
            # 添加上下文信息到执行环境
            if context:
                exec_globals.update({
                    'user_id': context.get('user_id'),
                    'group_id': context.get('group_id'),
                    'group_name': context.get('group_name'),
                    'message_content': context.get('message_content'),
                    'keyword': context.get('keyword'),
                    'message_timestamp': context.get('message_timestamp'),
                    'message_type': context.get('message_type'),
                    'sender_id': context.get('sender_id'),
                    'sender_name': context.get('sender_name'),
                    'chat_type': context.get('chat_type'),
                    'direction': context.get('direction'),
                    'context': context  # 完整的上下文信息
                })
            
            # 执行代码
            exec(code, exec_globals, exec_locals)
            
            # 获取输出
            stdout_output = stdout_capture.getvalue()
            stderr_output = stderr_capture.getvalue()
            
            # 返回结果
            result = {
                "stdout": stdout_output,
                "stderr": stderr_output,
                "success": True
            }
            
            return result
            
        except Exception as e:
            # 获取错误信息
            error_traceback = traceback.format_exc()
            stdout_output = stdout_capture.getvalue() if 'stdout_capture' in locals() else ""
            stderr_output = stderr_capture.getvalue() if 'stderr_capture' in locals() else ""
            
            return {
                "stdout": stdout_output,
                "stderr": stderr_output,
                "error": str(e),
                "traceback": error_traceback,
                "success": False
            }
        
        finally:
            # 恢复输出
            sys.stdout = old_stdout
            sys.stderr = old_stderr
