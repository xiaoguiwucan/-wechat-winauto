"""
智能体助手服务
支持多轮对话与工具调用循环：工具执行结果回传 LLM 再生成最终回复。
"""
import json
import re
from typing import Dict, Any, List, Optional

from sqlalchemy.orm import Session

from config.logging import api_logger
from core.llm_manager import get_llm_service
from core.assistant_tools import (
    get_assistant_tools_description,
    execute_assistant_tools,
)
from schemas.tool_calling import ToolCall, ToolType
from utils.llm_tool_parse import parse_llm_response_with_tools
from schemas.llm import ChatRequest, ChatMessage, MessageRole


# 系统提示词模板（占位符 {tools_description} 会替换为助手工具列表）
ASSISTANT_SYSTEM_PROMPT_TEMPLATE = """你是本机器人软件的配置与使用助手。你的能力包括：
1. 回答用户关于该软件的使用问题（如：如何配置关键词回复、如何管理群组、如何查看聊天记录等）。
2. 帮助用户通过对话完成系统配置（例如：为某群组添加关键词回复、创建群组、修改群组自动回复开关、修改大模型提示词等）。在需要执行配置时，你将通过调用工具完成，并把执行结果整理成自然语言回复给用户。
3. 帮助用户查询数据（如：某时间段某群的聊天记录、订单列表与订单详情、当前关键词与群组配置等）。查询通过调用工具完成，然后根据结果用简洁清晰的语言回复。

## 可用工具
{tools_description}

## 回复格式
当需要调用工具时，请使用以下 JSON 格式（不要省略）：
- `tool_calls` 中只需填写 `tool_name` 与 `parameters`（`tool_type` 可省略，系统会按工具名称自动识别）。
```json
{{
  "reply_content": "简短说明你将要做什么",
  "reply_type": "text",
  "tool_calls": [
    {{
      "tool_name": "工具名称",
      "parameters": {{"参数名": "参数值"}},
      "description": "可选描述"
    }}
  ],
  "confidence": 0.9
}}
```
如果不需要调用工具，直接返回自然语言回复即可。

请遵守以下约定：
- 若用户意图涉及修改配置，先确认必要信息（如：关键词匹配方式、回复内容、生效群组等），再执行；执行后根据工具返回结果向用户说明是否成功，以及是否需要重启程序。
- 若用户描述“报错、异常、不回复、消息未发送/未回执、行为不符合预期”等疑似故障现象，可调用 `assistant_get_runtime_diagnostics` 获取非敏感配置快照与 `wxservice.log` / `wxservice_error.log` 最近日志，再结合用户上下文分析原因并给出排查建议。
- 部分系统级配置修改后需要重启程序才能生效（如通过 assistant_update_system_config 修改的某些项），此时明确告知用户「该配置需重启程序后生效」。
- 批量操作前可简要确认范围，避免误操作。
- 回答要简洁、准确、友好。"""


class AssistantService:
    """智能体助手服务"""

    MAX_TOOL_ROUNDS = 5

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _get_latest_user_message(messages: List[ChatMessage]) -> str:
        """Extract latest user question for forced FAQ retrieval."""
        for msg in reversed(messages):
            if msg.role == MessageRole.USER and (msg.content or "").strip():
                return msg.content.strip()
        return ""

    @staticmethod
    def _normalize_for_faq_query(text: str) -> str:
        """Normalize colloquial question for FAQ retrieval."""
        if not text:
            return ""
        normalized = text.lower().strip()
        normalized = re.sub(r"[？?！!。，“”,,.；;：:（）()【】\\[\\]{}<>《》\"'`~]", " ", normalized)
        for filler in ["请问", "一下", "这个", "那个", "我想", "帮我", "呢", "啊", "呀", "吧", "吗"]:
            normalized = normalized.replace(filler, " ")
        return re.sub(r"\s+", " ", normalized).strip()

    async def chat(
        self,
        messages: List[ChatMessage],
        session_id: Optional[str] = None,
        stream: bool = False,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        处理助手对话。支持工具调用循环：执行工具后将结果回传 LLM 再生成回复。
        """
        if stream:
            api_logger.warning("[AssistantService.chat] 流式输出暂未实现，使用非流式")
        api_logger.info(f"[AssistantService.chat] 消息数: {len(messages)}, session_id: {session_id}")

        try:
            llm_service = get_llm_service()
        except RuntimeError as e:
            api_logger.error(f"[AssistantService.chat] LLM 服务未初始化: {e}")
            return {
                "content": "当前没有可用的对话模型，请在「大模型设置」中配置并启用默认模型。",
                "tool_summary": None,
                "usage": None,
                "model_used": None,
            }

        tools_desc = get_assistant_tools_description()
        system_prompt = ASSISTANT_SYSTEM_PROMPT_TEMPLATE.format(tools_description=tools_desc)
        request_messages: List[ChatMessage] = [
            ChatMessage(role=MessageRole.SYSTEM, content=system_prompt),
        ]
        for msg in messages:
            request_messages.append(msg)

        tool_summary: List[Dict[str, Any]] = []
        last_usage = None
        last_model = None
        round_count = 0

        # Force one FAQ query before every assistant reply.
        # This ensures doc-seeded assistant_faqs participates in all answers.
        latest_user_text = self._normalize_for_faq_query(self._get_latest_user_message(messages))
        forced_faq_call = ToolCall(
            tool_name="assistant_query_faqs",
            tool_type=ToolType.DATA_QUERY,
            parameters={
                "keyword": latest_user_text,
                "status": "active",
                "limit": 8,
            },
            description="对当前问题先检索助手FAQ",
        )
        try:
            forced_results, forced_summary = await execute_assistant_tools(
                [forced_faq_call],
                context=context,
            )
            for r in forced_results:
                tool_summary.append(
                    {
                        "tool_name": r.tool_name,
                        "status": r.status.value,
                        "error_message": getattr(r, "error_message", None),
                    }
                )

            # NOTE:
            # execute_assistant_tools 会对结果摘要做 max_len=500 的截断。
            # 为了避免 FAQ 内容不完整影响回答，这里直接使用 forced_results[*].result_data
            # 拼接 system 内容（只做整体长度上限，不对 answer 做小额截断）。
            forced_context_lines: List[str] = []
            forced_context_lines.append(
                "以下是系统在回答前强制检索到的 FAQ 结果，请优先依据这些内容回答，避免编造；若结果不足，可再调用工具补充。"
            )
            total_chars = 0
            max_total_chars = 12000
            for r in forced_results:
                if not r.result_data:
                    continue
                faqs = r.result_data.get("faqs") or []
                for idx, faq in enumerate(faqs):
                    q = faq.get("question") or ""
                    a = faq.get("answer") or ""
                    source_doc = faq.get("source_doc") or ""
                    source = faq.get("source") or ""
                    forced_context_lines.append(
                        f"[FAQ {idx + 1}] 问：{q}\n答：{a}\n来源：{source_doc or source}"
                    )
                    total_chars += len(q) + len(a)
                    if total_chars >= max_total_chars:
                        break
                if total_chars >= max_total_chars:
                    break

            request_messages.append(
                ChatMessage(role=MessageRole.SYSTEM, content="\n".join(forced_context_lines))
            )
        except Exception as e:
            api_logger.warning(f"[AssistantService.chat] 强制FAQ检索失败: {e}")

        while round_count < self.MAX_TOOL_ROUNDS:
            round_count += 1
            chat_request = ChatRequest(
                messages=request_messages,
                model_id=None,
            )
            try:
                response = await llm_service.chat(chat_request)
            except Exception as e:
                api_logger.error(f"[AssistantService.chat] 调用 LLM 失败: {e}", exc_info=True)
                return {
                    "content": f"对话请求失败，请稍后重试。错误信息：{str(e)}",
                    "tool_summary": tool_summary if tool_summary else None,
                    "usage": last_usage,
                    "model_used": last_model,
                }
            last_usage = response.usage.model_dump() if response.usage else None
            last_model = response.model_used

            parsed = parse_llm_response_with_tools(response.content)
            if parsed and getattr(parsed, "tool_calls", None):
                tool_calls = list(parsed.tool_calls)
                if not tool_calls:
                    return {
                        "content": parsed.reply_content or response.content,
                        "tool_summary": tool_summary if tool_summary else None,
                        "usage": last_usage,
                        "model_used": last_model,
                    }
                api_logger.info(f"[AssistantService.chat] 执行 {len(tool_calls)} 个工具")
                results, summary_text = await execute_assistant_tools(
                    tool_calls,
                    context=context,
                )
                for r in results:
                    tool_summary.append({
                        "tool_name": r.tool_name,
                        "status": r.status.value,
                        "error_message": getattr(r, "error_message", None),
                    })
                request_messages.append(
                    ChatMessage(role=MessageRole.ASSISTANT, content=response.content)
                )
                request_messages.append(
                    ChatMessage(
                        role=MessageRole.USER,
                        content=f"【工具执行结果】\n{summary_text}\n\n请根据以上结果，用自然语言总结并回复用户。若无需再调用工具，直接给出最终回复。",
                    )
                )
                continue
            final_content = response.content
            if parsed and getattr(parsed, "reply_content", None):
                final_content = parsed.reply_content
            return {
                "content": final_content,
                "tool_summary": tool_summary if tool_summary else None,
                "usage": last_usage,
                "model_used": last_model,
            }

        return {
            "content": "本轮对话工具调用次数已达上限，请简化需求后重试。",
            "tool_summary": tool_summary if tool_summary else None,
            "usage": last_usage,
            "model_used": last_model,
        }
