"""
智能体助手专用工具注册表与执行器
与全局 tool_registry 完全隔离，仅用于助手对话中的工具调用。
"""
import asyncio
from datetime import datetime
from typing import List, Dict, Any, Optional

from schemas.tool_calling import (
    ToolRegistry,
    ToolCall,
    ToolCallResult,
    ToolCallStatus,
    ToolExecutionRequest,
)
from config.logging import api_logger


# 助手专用工具注册表（不注册到全局 tool_registry）
assistant_tool_registry = ToolRegistry()


async def execute_assistant_tools(
    tool_calls: List[ToolCall],
    context: Optional[Dict[str, Any]] = None,
) -> tuple[List[ToolCallResult], str]:
    """
    使用 assistant_tool_registry 执行工具，返回结果列表和一段用于拼回 LLM 的文本摘要。
    """
    request = ToolExecutionRequest(
        tool_calls=tool_calls,
        context=context or {},
        parallel_execution=False,
    )
    results: List[ToolCallResult] = []
    summary_parts: List[str] = []
    for tc in tool_calls:
        start = datetime.now()
        tool = assistant_tool_registry.get_tool(tc.tool_name)
        if not tool:
            res = ToolCallResult(
                tool_name=tc.tool_name,
                status=ToolCallStatus.FAILED,
                error_message=f"未注册的工具: {tc.tool_name}",
                execution_time=(datetime.now() - start).total_seconds(),
                started_at=start,
                completed_at=datetime.now(),
            )
            results.append(res)
            summary_parts.append(f"工具 {tc.tool_name}: 失败（未注册）")
            continue
        if not tool.is_enabled():
            res = ToolCallResult(
                tool_name=tc.tool_name,
                status=ToolCallStatus.FAILED,
                error_message="工具已禁用",
                execution_time=(datetime.now() - start).total_seconds(),
                started_at=start,
                completed_at=datetime.now(),
            )
            results.append(res)
            summary_parts.append(f"工具 {tc.tool_name}: 失败（已禁用）")
            continue
        try:
            result_data = await tool.execute(tc, request)
            elapsed = (datetime.now() - start).total_seconds()
            results.append(
                ToolCallResult(
                    tool_name=tc.tool_name,
                    status=ToolCallStatus.SUCCESS,
                    result_data=result_data,
                    execution_time=elapsed,
                    started_at=start,
                    completed_at=datetime.now(),
                )
            )
            summary_parts.append(
                f"工具 {tc.tool_name}: 成功。结果: {_format_result(result_data, max_len=_get_tool_result_max_len(tc.tool_name))}"
            )
        except Exception as e:
            api_logger.exception(f"[execute_assistant_tools] {tc.tool_name} 执行异常")
            elapsed = (datetime.now() - start).total_seconds()
            results.append(
                ToolCallResult(
                    tool_name=tc.tool_name,
                    status=ToolCallStatus.FAILED,
                    error_message=str(e),
                    execution_time=elapsed,
                    started_at=start,
                    completed_at=datetime.now(),
                )
            )
            summary_parts.append(f"工具 {tc.tool_name}: 失败 - {str(e)}")
    summary_text = "\n".join(summary_parts)
    return results, summary_text


def _get_tool_result_max_len(tool_name: str) -> int:
    """针对不同工具结果设置回传摘要长度上限。"""
    if tool_name == "assistant_get_runtime_diagnostics":
        # 诊断工具包含最近日志与配置快照，payload 需要更长以供模型分析
        return 120000
    return 500


def _format_result(data: Dict[str, Any], max_len: int = 500) -> str:
    """将结果字典格式化为简短字符串，避免过长。"""
    import json
    try:
        s = json.dumps(data, ensure_ascii=False)
        return s[:max_len] + ("..." if len(s) > max_len else "")
    except Exception:
        return str(data)[:max_len]


def get_assistant_tools_description() -> str:
    """获取助手工具列表描述，用于拼入系统提示词。"""
    tools_info = assistant_tool_registry.get_all_tools_info()
    if not tools_info:
        return "当前没有可用工具。"
    lines = []
    for info in tools_info:
        name = info.get("tool_name", "")
        desc = info.get("description", "")
        params = info.get("parameters", {})
        import json
        params_str = json.dumps(params, ensure_ascii=False, indent=2)
        lines.append(f"### {desc}\n- 工具名称: {name}\n- 参数: {params_str}")
    return "\n".join(lines)
