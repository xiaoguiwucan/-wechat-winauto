"""助手工具：从聊天记录抽取FAQ"""
from typing import Dict, Any, List, Optional
from datetime import datetime
from sqlalchemy.orm import Session

from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from schemas.faq import FAQCreate, FAQUpdate
from services.assistant_faq_service import AssistantFAQService
from models.assistant_faq import AssistantFAQ


def _parse_iso_datetime(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _normalize_groups(value: Any) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        value = [value]
    return [str(v).strip() for v in value if str(v).strip()]


class AssistantExtractFaqFromChatTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_extract_faq_from_chat"

    def get_description(self) -> str:
        return "从聊天记录抽取FAQ。支持仅预览或直接入库(save_to_db)"

    def get_tool_type(self) -> ToolType:
        return ToolType.SYSTEM_ACTION

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "config_id": {"type": "integer", "required": True, "description": "微信配置ID"},
            "start_time": {"type": "string", "required": True, "description": "开始时间，ISO格式"},
            "end_time": {"type": "string", "required": True, "description": "结束时间，ISO格式"},
            "group_ids": {"type": "array", "items": {"type": "string"}, "required": False, "description": "聊天配置ID列表"},
            "llm_config_id": {"type": "integer", "required": False, "description": "大模型配置ID"},
            "save_to_db": {"type": "boolean", "required": False, "description": "是否直接写入FAQ库，默认false"},
            "overwrite_existing": {"type": "boolean", "required": False, "description": "写库时是否按同问题覆盖"},
            "default_category": {"type": "string", "required": False, "description": "默认分类"},
            "default_groups": {"type": "array", "items": {"type": "string"}, "required": False, "description": "默认生效群组"},
            "source": {"type": "string", "required": False, "description": "来源标识，默认 assistant_extract_chat"},
            "source_doc": {"type": "string", "required": False, "description": "来源文档路径"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters
        config_id = p.get("config_id")
        if config_id is None:
            raise ValueError("config_id 必填")
        start_time_raw = p.get("start_time")
        end_time_raw = p.get("end_time")
        if not start_time_raw or not end_time_raw:
            raise ValueError("start_time 与 end_time 必填")

        faq_service = AssistantFAQService(self.db)
        result = await faq_service.extract_faq_from_chat(
            config_id=int(config_id),
            start_time=_parse_iso_datetime(start_time_raw),
            end_time=_parse_iso_datetime(end_time_raw),
            group_ids=[str(g) for g in (p.get("group_ids") or [])] or None,
            llm_config_id=int(p["llm_config_id"]) if p.get("llm_config_id") is not None else None,
        )

        items = result.get("items") or []
        save_to_db = bool(p.get("save_to_db") if p.get("save_to_db") is not None else False)
        overwrite_existing = bool(p.get("overwrite_existing") if p.get("overwrite_existing") is not None else False)
        default_category = (p.get("default_category") or "").strip() or None
        default_groups = _normalize_groups(p.get("default_groups"))
        source = (p.get("source") or "assistant_extract_chat").strip() or "assistant_extract_chat"
        source_doc = (p.get("source_doc") or "").strip() or None

        saved_count = 0
        updated_count = 0
        failed_count = 0
        errors: List[str] = []

        if save_to_db:
            for item in items:
                question = (item.get("question") or "").strip()
                answer = (item.get("answer") or "").strip()
                if not question or not answer:
                    failed_count += 1
                    errors.append("存在空 question/answer 的候选，已跳过")
                    continue

                category = (item.get("category") or "").strip() or default_category
                groups = _normalize_groups(item.get("groups")) or default_groups
                try:
                    existing: Optional[AssistantFAQ] = (
                        self.db.query(AssistantFAQ)
                        .filter(AssistantFAQ.source == source, AssistantFAQ.question == question)
                        .first()
                    )
                    if existing and overwrite_existing:
                        update_data = FAQUpdate(answer=answer, category=category, groups=groups)
                        faq_service.update_faq(existing.id, update_data)
                        updated_count += 1
                    elif existing and not overwrite_existing:
                        failed_count += 1
                        errors.append(f"问题已存在且未开启覆盖: {question[:50]}")
                    else:
                        create_data = FAQCreate(
                            question=question,
                            answer=answer,
                            category=category,
                            keywords=[],
                            priority=False,
                            groups=groups,
                        )
                        faq_service.create_faq(create_data, source=source, source_doc=source_doc)
                        saved_count += 1
                except Exception as e:
                    failed_count += 1
                    errors.append(f"保存失败: {question[:50]} - {str(e)}")

        return {
            "items": items,
            "total": len(items),
            "batches_processed": result.get("batches_processed", 0),
            "save_to_db": save_to_db,
            "saved_count": saved_count,
            "updated_count": updated_count,
            "failed_count": failed_count,
            "errors": errors[:20],
        }
