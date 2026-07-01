"""
LLM 工具调用响应解析（供智能回复与助手共用）
"""
import json
import re
from typing import Any, Optional

from schemas.tool_calling import (
    LLMResponseWithTools,
    ToolCall,
    ToolType,
    tool_registry,
)
from config.logging import api_logger
from utils.reply_content_normalize import normalize_tool_reply_content


def _iter_tool_registries():
    """依次尝试全局工具注册表与助手专用注册表。"""
    yield tool_registry
    try:
        from core.assistant_tools import assistant_tool_registry
        yield assistant_tool_registry
    except ImportError:
        pass


def _get_registered_tool(tool_name: str):
    for registry in _iter_tool_registries():
        tool = registry.get_tool(tool_name)
        if tool and tool.is_enabled():
            return tool
    return None


def _normalize_tool_type_str(tool_type_value: str) -> str:
    if tool_type_value.startswith("ToolType."):
        return tool_type_value.replace("ToolType.", "").lower()
    return tool_type_value.lower()


def _resolve_tool_type(tool_name: str, tool_type_value: Any) -> Optional[ToolType]:
    """
    根据 tool_name 从注册表解析 tool_type。
    LLM 返回的 tool_type 仅作参考；缺失或无效时使用注册表中的类型。
    """
    registered = _get_registered_tool(tool_name)
    if not registered or not registered.is_enabled():
        return None

    registered_type = registered.get_tool_type()
    if tool_type_value is None or (isinstance(tool_type_value, str) and not tool_type_value.strip()):
        return registered_type

    try:
        if isinstance(tool_type_value, ToolType):
            parsed = tool_type_value
        elif isinstance(tool_type_value, str):
            parsed = ToolType(_normalize_tool_type_str(tool_type_value))
        else:
            raise ValueError(f"unsupported tool_type: {type(tool_type_value)}")
        if parsed != registered_type:
            api_logger.warning(
                f"[parse_llm_response_with_tools] 工具 {tool_name} 的 tool_type={parsed.value!r} "
                f"与注册类型 {registered_type.value!r} 不一致，已使用注册类型"
            )
        return registered_type
    except ValueError:
        api_logger.warning(
            f"[parse_llm_response_with_tools] 工具 {tool_name} 的 tool_type 无效: {tool_type_value!r}，"
            f"已使用注册类型 {registered_type.value}"
        )
        return registered_type


def _append_reply_segments(segments: list, raw: Any) -> None:
    """将 reply_content 值展开追加到 segments，跳过空白段。"""
    if raw is None:
        return
    if isinstance(raw, list):
        for item in raw:
            _append_reply_segments(segments, item)
        return
    if isinstance(raw, dict):
        content = raw.get("content")
        if content is not None and str(content).strip():
            segments.append(str(content).strip())
        return
    text = str(raw).strip()
    if text:
        segments.append(text)


def _coerce_to_unified_dict(data: Any) -> Optional[dict]:
    """
    将单对象或顶层数组归一化为统一响应 dict。
    数组元素可为独立回复对象、内联 tool_name 工具对象，或二者混排。
    """
    if isinstance(data, dict):
        return data

    if not isinstance(data, list):
        return None

    if not data:
        api_logger.warning("[parse_llm_response_with_tools] 顶层数组为空")
        return None

    reply_segments: list = []
    tool_calls_raw: list = []
    requires_tool_result = False
    confidence = 0.8
    explicit_reply_type: Optional[str] = None
    reasoning: Optional[str] = None

    for item in data:
        if not isinstance(item, dict):
            api_logger.warning(
                f"[parse_llm_response_with_tools] 跳过非对象数组元素: {item!r}"
            )
            continue

        if "reply_content" in item:
            _append_reply_segments(reply_segments, item["reply_content"])
            item_reply_type = item.get("reply_type")
            if item_reply_type and not explicit_reply_type:
                explicit_reply_type = str(item_reply_type).strip().lower()

        if item.get("tool_calls"):
            for tool_data in item["tool_calls"]:
                if isinstance(tool_data, dict):
                    tool_calls_raw.append(tool_data)
                else:
                    api_logger.warning(
                        f"[parse_llm_response_with_tools] 跳过无效工具调用: {tool_data}"
                    )
        elif (item.get("tool_name") or "").strip():
            tool_calls_raw.append(item)

        if item.get("requires_tool_result"):
            requires_tool_result = True
        if item.get("confidence") is not None:
            try:
                confidence = max(confidence, float(item["confidence"]))
            except (TypeError, ValueError):
                pass
        if item.get("reasoning") and not reasoning:
            reasoning = item.get("reasoning")

    if not reply_segments and not tool_calls_raw:
        api_logger.warning("[parse_llm_response_with_tools] 数组中无可识别的回复或工具调用")
        return None

    if len(reply_segments) > 1:
        reply_content: Any = reply_segments
        reply_type = "combined"
    elif len(reply_segments) == 1:
        reply_content = reply_segments[0]
        reply_type = explicit_reply_type
    else:
        reply_content = ""
        reply_type = explicit_reply_type

    unified: dict = {
        "reply_content": reply_content,
        "tool_calls": tool_calls_raw,
        "requires_tool_result": requires_tool_result,
        "confidence": confidence,
    }
    if reply_type:
        unified["reply_type"] = reply_type
    if reasoning:
        unified["reasoning"] = reasoning
    return unified


def _extract_json_str(content: str) -> str:
    """从纯 JSON 或 markdown ```json 代码块中提取 JSON 字符串。"""
    json_match = re.search(
        r"```json\s*([\{\[][\s\S]*?[\}\]])\s*```",
        content,
        re.DOTALL,
    )
    if json_match:
        return json_match.group(1)
    return content.strip()


def _build_tool_call(tool_data: dict) -> Optional[ToolCall]:
    tool_name = (tool_data.get("tool_name") or "").strip()
    if not tool_name:
        api_logger.warning(f"[parse_llm_response_with_tools] 跳过无效工具调用（缺少 tool_name）: {tool_data}")
        return None

    tool_type = _resolve_tool_type(tool_name, tool_data.get("tool_type"))
    if tool_type is None:
        api_logger.warning(
            f"[parse_llm_response_with_tools] 跳过未注册或已禁用的工具: {tool_name}"
        )
        return None

    return ToolCall(
        tool_name=tool_name,
        tool_type=tool_type,
        parameters=tool_data.get("parameters") or {},
        description=tool_data.get("description"),
    )


def parse_llm_response_with_tools(content: str) -> Optional[LLMResponseWithTools]:
    """解析包含工具调用的 LLM 响应。支持 ```json ... ``` 或纯 JSON（对象或顶层数组）。"""
    try:
        json_str = _extract_json_str(content)
        data = json.loads(json_str)
        unified = _coerce_to_unified_dict(data)
        if not unified:
            return None
        if "reply_content" not in unified and not unified.get("tool_calls"):
            api_logger.warning("[parse_llm_response_with_tools] JSON 中缺少 reply_content 与 tool_calls")
            return None

        tool_calls = []
        if unified.get("tool_calls"):
            for tool_data in unified["tool_calls"]:
                if not isinstance(tool_data, dict):
                    api_logger.warning(f"[parse_llm_response_with_tools] 跳过无效工具调用: {tool_data}")
                    continue
                tool_call = _build_tool_call(tool_data)
                if tool_call:
                    tool_calls.append(tool_call)

        reply_content = unified.get("reply_content", "")
        normalized_content, normalized_type = normalize_tool_reply_content(
            reply_content,
            unified.get("reply_type"),
        )
        return LLMResponseWithTools(
            reply_content=normalized_content,
            reply_type=normalized_type,
            tool_calls=tool_calls,
            requires_tool_result=bool(unified.get("requires_tool_result", False)),
            confidence=unified.get("confidence", 0.8),
            reasoning=unified.get("reasoning"),
        )
    except Exception as e:
        api_logger.warning(f"[parse_llm_response_with_tools] 解析失败: {e}")
        return None
