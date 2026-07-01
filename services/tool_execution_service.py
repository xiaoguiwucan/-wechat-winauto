"""
工具执行服务
"""
import asyncio
from typing import Any, Dict, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.tool_calling import (
    ToolCall,
    ToolCallResult,
    ToolCallStatus,
    ToolExecutionRequest,
    ToolExecutionResponse,
    tool_registry,
)
from config.logging import api_logger

CLEAR_SESSION_CHAT_HISTORY_TOOL_NAME = "clear_session_chat_history"
CANCEL_NO_REPLY_FOLLOWUP_TOOL_NAME = "cancel_no_reply_followup_wait"
SEND_NOTIFICATION_TOOL_NAME = "send_notification"


def cancel_no_reply_followup_timers(chat_id: str) -> None:
    """取消个人微信与企微第三方通路上的无回复续聊计时（按 chat_id，另一端无计时器则为空操作）。"""
    cid = (chat_id or "").strip()
    if not cid:
        return
    # 延迟导入，避免 services 之间的循环依赖
    from services.wecom_third_party_callback_service import WeComThirdPartyCallbackService

    WeComThirdPartyCallbackService._cancel_no_reply_followup_timer(cid)
    try:
        from core.wechat_manager import get_wechat_service, is_wechat_service_initialized

        if is_wechat_service_initialized():
            get_wechat_service()._cancel_no_reply_followup_timer(cid)
    except RuntimeError:
        pass


def tool_response_sent_wechat_notification_to_chat(
    tool_response: Optional[ToolExecutionResponse],
    chat_id: str,
    chat_name: str = "",
    group_id: str = "",
) -> bool:
    """工具阶段是否有 send_notification 成功发往当前会话（recipient 缺省时视为当前群）。"""
    if not tool_response:
        return False
    cid = (chat_id or "").strip()
    cname = (chat_name or "").strip()
    gid = (group_id or "").strip()
    chat_targets = {t for t in (cid, cname, gid) if t}
    for r in tool_response.results:
        if r.tool_name != SEND_NOTIFICATION_TOOL_NAME:
            continue
        if r.status != ToolCallStatus.SUCCESS:
            continue
        data = r.result_data or {}
        if data.get("status") != "success":
            continue
        if data.get("recipient_type") != "wechat":
            continue
        rid = (data.get("recipient_id") or "").strip()
        if not rid or rid in chat_targets:
            return True
    return False


def cancel_no_reply_followup_after_blocking_tools_if_requested(
    tool_response: Optional[ToolExecutionResponse],
    chat_id: Optional[str],
) -> None:
    """双阶段工具流程：阻塞阶段若成功调用取消续聊工具，在 schedule 之后再次取消计时器。"""
    if not tool_response:
        return
    cid = (chat_id or "").strip()
    if not cid:
        return
    for r in tool_response.results:
        if r.tool_name != CANCEL_NO_REPLY_FOLLOWUP_TOOL_NAME:
            continue
        if r.status != ToolCallStatus.SUCCESS:
            continue
        data = r.result_data or {}
        if data.get("status") != "success":
            continue
        cancel_no_reply_followup_timers(cid)
        break


def strip_recent_chat_history_if_cleared(
    original_request_dict: Optional[Dict[str, Any]],
    tool_response: ToolExecutionResponse,
) -> None:
    """若清空会话历史工具执行成功，清除首轮注入的 recent_chat_history，避免二次 LLM 仍带旧快照。"""
    if not original_request_dict or not tool_response:
        return
    for r in tool_response.results:
        if r.tool_name != CLEAR_SESSION_CHAT_HISTORY_TOOL_NAME:
            continue
        if r.status != ToolCallStatus.SUCCESS:
            continue
        data = r.result_data or {}
        if data.get("status") != "success":
            continue
        ctx = original_request_dict.get("context")
        if isinstance(ctx, dict):
            ctx["recent_chat_history"] = []
        break


class ToolExecutionService:
    """工具执行服务 - 从ToolRegistry获取工具并执行"""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def execute_tools(self, request: ToolExecutionRequest) -> ToolExecutionResponse:
        """执行工具调用"""
        start_time = datetime.now()
        api_logger.info(f"[execute_tools] 开始执行 {len(request.tool_calls)} 个工具调用")
        api_logger.info(f"[execute_tools] 请求: {request}")
        
        results = []
        errors = []
        
        if request.parallel_execution:
            # 并行执行
            tasks = [self._execute_single_tool(tool_call, request) for tool_call in request.tool_calls]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # 处理异常结果
            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    error_msg = f"工具 {request.tool_calls[i].tool_name} 执行异常: {str(result)}"
                    errors.append(error_msg)
                    results[i] = ToolCallResult(
                        tool_name=request.tool_calls[i].tool_name,
                        status=ToolCallStatus.FAILED,
                        error_message=error_msg,
                        execution_time=0.0,
                        started_at=datetime.now(),
                        completed_at=datetime.now()
                    )
        else:
            # 串行执行
            for tool_call in request.tool_calls:
                try:
                    result = await self._execute_single_tool(tool_call, request)
                    results.append(result)
                except Exception as e:
                    error_msg = f"工具 {tool_call.tool_name} 执行异常: {str(e)}"
                    errors.append(error_msg)
                    results.append(ToolCallResult(
                        tool_name=tool_call.tool_name,
                        status=ToolCallStatus.FAILED,
                        error_message=error_msg,
                        execution_time=0.0,
                        started_at=datetime.now(),
                        completed_at=datetime.now()
                    ))
        
        total_time = (datetime.now() - start_time).total_seconds()
        success_count = sum(1 for r in results if r.status == ToolCallStatus.SUCCESS)
        failed_count = len(results) - success_count
        
        api_logger.info(f"[execute_tools] 工具执行完成 - 成功: {success_count}, 失败: {failed_count}, 耗时: {total_time:.2f}s")
        
        return ToolExecutionResponse(
            success=failed_count == 0,
            results=results,
            total_time=total_time,
            success_count=success_count,
            failed_count=failed_count,
            errors=errors
        )
    
    async def _execute_single_tool(self, tool_call: ToolCall, request: ToolExecutionRequest) -> ToolCallResult:
        """执行单个工具 - 从ToolRegistry获取工具实例并执行"""
        start_time = datetime.now()
        api_logger.info(f"[_execute_single_tool] 开始执行工具: {tool_call.tool_name}")
        
        try:
            # 从注册表获取工具实例
            tool = tool_registry.get_tool(tool_call.tool_name)
            if tool is None:
                raise ValueError(f"未注册的工具: {tool_call.tool_name}")
            
            # 验证工具是否可用
            if not tool.is_enabled():
                raise ValueError(f"工具不可用: {tool_call.tool_name}")
            
            # 执行工具
            result_data = await tool.execute(tool_call, request)
            
            execution_time = (datetime.now() - start_time).total_seconds()
            
            api_logger.info(f"[_execute_single_tool] 工具执行成功: {tool_call.tool_name}, 耗时: {execution_time:.2f}s")
            
            return ToolCallResult(
                tool_name=tool_call.tool_name,
                status=ToolCallStatus.SUCCESS,
                result_data=result_data,
                execution_time=execution_time,
                started_at=start_time,
                completed_at=datetime.now()
            )
            
        except Exception as e:
            execution_time = (datetime.now() - start_time).total_seconds()
            error_msg = str(e)
            
            api_logger.error(f"[_execute_single_tool] 工具执行失败: {tool_call.tool_name}, 错误: {error_msg}")
            
            return ToolCallResult(
                tool_name=tool_call.tool_name,
                status=ToolCallStatus.FAILED,
                error_message=error_msg,
                execution_time=execution_time,
                started_at=start_time,
                completed_at=datetime.now()
            )
