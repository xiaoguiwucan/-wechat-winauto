"""
智能体助手专用工具（仅注册到 assistant_tool_registry，不进入智能回复）
"""
from sqlalchemy.orm import Session

from core.assistant_tools import assistant_tool_registry


def register_assistant_tools(db: Session) -> int:
    """注册所有助手工具到 assistant_tool_registry。返回注册数量。"""
    from tools.assistant.query_keywords import AssistantQueryKeywordsTool
    from tools.assistant.create_keyword import AssistantCreateKeywordTool
    from tools.assistant.update_keyword import AssistantUpdateKeywordTool
    from tools.assistant.query_groups import AssistantQueryGroupsTool
    from tools.assistant.create_group import AssistantCreateGroupTool
    from tools.assistant.update_group_auto_reply import AssistantUpdateGroupAutoReplyTool
    from tools.assistant.update_group_llm_prompt import AssistantUpdateGroupLlmPromptTool
    from tools.assistant.query_messages import AssistantQueryMessagesTool
    from tools.assistant.query_orders import AssistantQueryOrdersTool
    from tools.assistant.get_order_detail import AssistantGetOrderDetailTool
    from tools.assistant.get_system_config import AssistantGetSystemConfigTool
    from tools.assistant.update_system_config import AssistantUpdateSystemConfigTool
    from tools.assistant.execute_python import AssistantExecutePythonTool
    from tools.assistant.create_keyword_action import AssistantCreateKeywordActionTool
    from tools.assistant.query_faqs import AssistantQueryFaqsTool
    from tools.assistant.create_faq import AssistantCreateFaqTool
    from tools.assistant.update_faq import AssistantUpdateFaqTool
    from tools.assistant.delete_faq import AssistantDeleteFaqTool
    from tools.assistant.extract_faq_from_chat import AssistantExtractFaqFromChatTool
    from tools.assistant.extract_faq_from_text import AssistantExtractFaqFromTextTool
    from tools.assistant.get_runtime_diagnostics import AssistantGetRuntimeDiagnosticsTool

    tools = [
        AssistantQueryKeywordsTool(db),
        AssistantCreateKeywordTool(db),
        AssistantUpdateKeywordTool(db),
        AssistantQueryGroupsTool(),
        AssistantCreateGroupTool(),
        AssistantUpdateGroupAutoReplyTool(),
        AssistantUpdateGroupLlmPromptTool(),
        AssistantQueryMessagesTool(),
        AssistantQueryOrdersTool(db),
        AssistantGetOrderDetailTool(db),
        AssistantGetSystemConfigTool(db),
        AssistantUpdateSystemConfigTool(db),
        AssistantExecutePythonTool(db),
        AssistantCreateKeywordActionTool(db),
        AssistantQueryFaqsTool(db),
        AssistantCreateFaqTool(db),
        AssistantUpdateFaqTool(db),
        AssistantDeleteFaqTool(db),
        AssistantExtractFaqFromChatTool(db),
        AssistantExtractFaqFromTextTool(db),
        AssistantGetRuntimeDiagnosticsTool(db),
    ]
    for t in tools:
        assistant_tool_registry.register_tool(t)
    return len(tools)
