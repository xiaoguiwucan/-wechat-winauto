"""
FAQ业务服务
"""
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func, asc
import pandas as pd
import io
from fastapi import HTTPException, status
from fastapi.responses import StreamingResponse

from models.faq import FAQ, FAQCategory
from models.wechat_group import WeChatMessage
from schemas.faq import (
    FAQCreate, FAQUpdate, FAQSearchRequest, FAQMatch,
    FAQCategoryCreate, FAQCategoryUpdate,
    FAQExtractFromChatRequest, FAQExtractFromChatItem, FAQExtractFromChatResponse,
)
from database.repository import BaseRepository
from utils.text_similarity import faq_matcher
from config.logging import api_logger
from utils.datetime_utc import format_local_datetime

# 从聊天记录抽取FAQ的提示词
FAQ_EXTRACT_SYSTEM_PROMPT = """你是FAQ抽取助手。我会给你若干段微信群聊天记录，每段格式为「会话N: [群组/时间] 发言人: 内容」的多行文本。
请从中识别出「问题-答案」对：用户提出的常见问题，以及随后出现的针对性回答（可能来自客服或其他人）。
只保留问题明确、答案清晰、有参考价值的条目。不要编造，只输出从聊天中能直接推断出的问答对。
若某段没有可抽取的问答对，输出 []。
请严格只输出一个JSON数组，不要其他文字。格式：[{"question":"问题内容","answer":"答案内容"}] 或 [{"question":"...","answer":"...","category":"分类"}]。"""

# 从普通文本抽取FAQ：system 仅作角色说明，完整任务与文本放在 user 中，避免部分 API 对 system 弱化导致不抽取
FAQ_EXTRACT_FROM_TEXT_SYSTEM_PROMPT = """你是FAQ抽取助手。请严格按用户要求从给定文本中抽取问题与答案，仅输出一个 JSON 数组，不要其他内容。"""

FAQ_EXTRACT_FROM_TEXT_USER_TEMPLATE = """请从以下文本中识别出「问题-答案」对：能够归纳出的常见问题，以及文中对应的答案或说明。
只保留问题明确、答案清晰、有参考价值的条目。不要编造，只输出从文本中能直接推断出的问答对。
若这段文本没有可抽取的问答对，输出 []。
请严格只输出一个JSON数组，不要其他文字。格式：[{{"question":"问题内容","answer":"答案内容"}}] 或 [{{"question":"...","answer":"...","category":"分类"}}]。

以下是要处理的文本：
---
{text}
---"""

# 单批最大字符数（约对应 token 上限的一部分，避免超上下文）
FAQ_EXTRACT_BATCH_MAX_CHARS = 28000
# 同一群内相邻消息间隔超过此分钟数则新开一段会话
FAQ_EXTRACT_SESSION_GAP_MINUTES = 30
# 单次最多拉取消息条数
FAQ_EXTRACT_MAX_MESSAGES = 50000


def _format_session(messages: List[WeChatMessage], group_label: str) -> str:
    """将一段消息格式化为「时间 发言人: 内容」的多行文本。"""
    lines = []
    for m in messages:
        ts = format_local_datetime(m.timestamp, "%Y-%m-%d %H:%M")
        sender = getattr(m, "sender_name", None) or getattr(m, "sender_id", "") or ""
        content = (getattr(m, "content", None) or "").strip()
        if content:
            lines.append(f"[{group_label}] {ts} {sender}: {content}")
    return "\n".join(lines)


def _parse_faq_json(content: str) -> List[Dict[str, Any]]:
    """从 LLM 返回文本中解析 JSON 数组 [{question, answer, category?}]。"""
    content = content.strip()
    try:
        # 尝试直接解析
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    # 尝试截取 [ ... ] 再解析
    start = content.find("[")
    end = content.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError:
            pass
    return []


class FAQRepository(BaseRepository[FAQ]):
    """FAQ数据访问层"""
    
    def get_by_category(
        self, 
        category: str, 
        skip: int = 0, 
        limit: int = 100
    ) -> List[FAQ]:
        """根据分类获取FAQ"""
        return self.db.query(FAQ).filter(
            FAQ.category == category,
            FAQ.status == "active"
        ).offset(skip).limit(limit).all()
    
    def search_by_keywords(
        self,
        keywords: List[str],
        skip: int = 0,
        limit: int = 100
    ) -> List[FAQ]:
        """根据关键词搜索FAQ"""
        query = self.db.query(FAQ).filter(FAQ.status == "active")
        
        # 构建关键词搜索条件
        keyword_conditions = []
        for keyword in keywords:
            keyword_conditions.append(FAQ.question.ilike(f"%{keyword}%"))
            keyword_conditions.append(FAQ.answer.ilike(f"%{keyword}%"))
        
        if keyword_conditions:
            query = query.filter(or_(*keyword_conditions))
        
        return query.offset(skip).limit(limit).all()
    
    def get_active_faqs(self, skip: int = 0, limit: int = 1000) -> List[FAQ]:
        """获取所有活跃的FAQ"""
        return self.db.query(FAQ).filter(
            FAQ.status == "active"
        ).order_by(FAQ.priority.desc(), FAQ.hit_count.desc()).offset(skip).limit(limit).all()
    
    def increment_hit_count(self, faq_id: int) -> bool:
        """增加命中次数"""
        try:
            api_logger.debug(f"开始增加FAQ ID {faq_id} 的命中次数")
            
            # 获取当前命中次数
            current_faq = self.db.query(FAQ).filter(FAQ.id == faq_id).first()
            if not current_faq:
                api_logger.warning(f"FAQ ID {faq_id} 不存在，无法增加命中次数")
                return False
            
            old_count = current_faq.hit_count
            api_logger.debug(f"FAQ ID {faq_id} 当前命中次数: {old_count}")
            
            # 更新命中次数
            self.db.query(FAQ).filter(FAQ.id == faq_id).update({
                FAQ.hit_count: FAQ.hit_count + 1
            })
            self.db.commit()
            
            api_logger.debug(f"FAQ ID {faq_id} 命中次数已从 {old_count} 增加到 {old_count + 1}")
            return True
            
        except Exception as e:
            api_logger.error(f"增加FAQ命中次数失败 - FAQ ID: {faq_id}, 错误: {e}", exc_info=True)
            self.db.rollback()
            return False
    
    def get_top_faqs(self, limit: int = 10) -> List[FAQ]:
        """获取热门FAQ"""
        return self.db.query(FAQ).filter(
            FAQ.status == "active"
        ).order_by(FAQ.hit_count.desc()).limit(limit).all()
    
    def get_category_stats(self) -> List[Dict[str, Any]]:
        """获取分类统计"""
        result = self.db.query(
            FAQ.category,
            func.count(FAQ.id).label('count'),
            func.sum(FAQ.hit_count).label('total_hits'),
            func.avg(FAQ.hit_count).label('avg_hits')
        ).filter(
            FAQ.status == "active"
        ).group_by(FAQ.category).all()
        
        stats = []
        for row in result:
            stats.append({
                "category": row.category or "未分类",
                "count": row.count,
                "total_hits": row.total_hits or 0,
                "avg_hits": float(row.avg_hits or 0)
            })
        
        return stats


class FAQCategoryRepository(BaseRepository[FAQCategory]):
    """FAQ分类数据访问层"""
    
    def get_by_name(self, name: str) -> Optional[FAQCategory]:
        """根据名称获取分类"""
        return self.db.query(FAQCategory).filter(FAQCategory.name == name).first()
    
    def get_active_categories(self) -> List[FAQCategory]:
        """获取活跃分类"""
        return self.db.query(FAQCategory).filter(
            FAQCategory.status == "active"
        ).order_by(FAQCategory.sort_order, FAQCategory.name).all()
    
    def is_name_taken(self, name: str, exclude_id: Optional[int] = None) -> bool:
        """检查分类名称是否被占用"""
        query = self.db.query(FAQCategory).filter(FAQCategory.name == name)
        if exclude_id:
            query = query.filter(FAQCategory.id != exclude_id)
        return query.first() is not None


class FAQService:
    """FAQ业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.faq_repo = FAQRepository(FAQ, db)
        self.category_repo = FAQCategoryRepository(FAQCategory, db)
    
    def create_faq(self, faq_data: FAQCreate) -> FAQ:
        """创建FAQ"""
        faq_dict = faq_data.dict()
        faq = self.faq_repo.create(faq_dict)
        
        api_logger.info(f"创建FAQ: {faq.question[:50]}...")
        return faq
    
    def get_faq(self, faq_id: int) -> Optional[FAQ]:
        """获取FAQ详情"""
        return self.faq_repo.get(faq_id)
    
    def update_faq(self, faq_id: int, faq_data: FAQUpdate) -> Optional[FAQ]:
        """更新FAQ"""
        faq = self.faq_repo.get(faq_id)
        if not faq:
            return None
        
        update_data = faq_data.dict(exclude_unset=True)
        updated_faq = self.faq_repo.update(faq, update_data)
        
        api_logger.info(f"更新FAQ: {updated_faq.id}")
        return updated_faq
    
    def delete_faq(self, faq_id: int) -> bool:
        """删除FAQ(硬删除)"""
        api_logger.info(f"开始硬删除FAQ - ID: {faq_id}")
        
        # 获取FAQ记录
        faq = self.faq_repo.get(faq_id)
        if not faq:
            api_logger.warning(f"FAQ不存在 - ID: {faq_id}")
            return False
        
        api_logger.info(f"找到FAQ记录 - ID: {faq_id}, 问题: {faq.question[:50]}...")
        
        try:
            # 硬删除 - 直接从数据库中删除记录
            self.db.delete(faq)
            self.db.commit()
            api_logger.info(f"FAQ硬删除成功 - ID: {faq_id}")

            return True
        except Exception as e:
            api_logger.error(f"删除FAQ时数据库操作失败 - ID: {faq_id}, 错误: {e}", exc_info=True)
            self.db.rollback()
            return False
    
    def get_faqs(
        self,
        skip: int = 0,
        limit: int = 100,
        category: Optional[str] = None,
        status: Optional[str] = None,
        keyword: Optional[str] = None,
        priority: Optional[bool] = None
    ) -> Tuple[List[FAQ], int]:
        """获取FAQ列表"""
        api_logger.info(f"开始获取FAQ列表 - skip: {skip}, limit: {limit}, category: {category}, status: {status}, keyword: {keyword}, priority: {priority}")
        
        filters = {}
        if category:
            filters["category"] = category
        if status:
            filters["status"] = status
        if priority is not None:
            filters["priority"] = priority
        
        api_logger.info(f"应用过滤条件: {filters}")
        
        if keyword:
            # 使用搜索功能
            api_logger.info(f"使用关键词搜索: {keyword}")
            faqs = self.faq_repo.search(
                search_fields=["question", "answer"],
                search_term=keyword,
                skip=skip,
                limit=limit
            )
            total = len(faqs)  # 搜索结果的近似总数
            api_logger.info(f"关键词搜索结果 - 找到 {len(faqs)} 个FAQ")
        else:
            api_logger.info("使用常规查询获取FAQ列表")
            faqs = self.faq_repo.get_multi(
                skip=skip,
                limit=limit,
                filters=filters,
                order_by="-created_at"  # 最新创建的在最前
            )
            total = self.faq_repo.count(filters=filters)
            api_logger.info(f"常规查询结果 - 找到 {len(faqs)} 个FAQ, 总数: {total}")
        
        # 记录返回的FAQ状态分布
        status_counts = {}
        for faq in faqs:
            status_counts[faq.status] = status_counts.get(faq.status, 0) + 1
        
        api_logger.info(f"返回FAQ状态分布: {status_counts}")
        
        return faqs, total
    
    def search_faq(self, search_request: FAQSearchRequest) -> List[FAQMatch]:
        """搜索匹配的FAQ"""
        api_logger.info(f"开始FAQ搜索 - 查询: '{search_request.query}', 阈值: {search_request.threshold}, 限制: {search_request.limit}")
        
        # 获取候选FAQ
        faqs = self.faq_repo.get_active_faqs()
        api_logger.info(f"获取到 {len(faqs)} 个活跃FAQ")
        
        # 按生效群组过滤：未设置或空则对所有群组生效；否则 group_names 任一名在 faq.groups 即保留，无 group_names 时退化为单 group_name
        effective_group_names = search_request.group_names
        if effective_group_names is None and search_request.group_name:
            effective_group_names = [search_request.group_name]
        if effective_group_names:
            original_count = len(faqs)
            def faq_applies_to_group(faq):
                g = faq.groups
                if g is None:
                    return True
                if not isinstance(g, list):
                    return True
                if len(g) == 0:
                    return True
                return any(n in g for n in effective_group_names)
            faqs = [faq for faq in faqs if faq_applies_to_group(faq)]
            api_logger.info(f"按群组 {effective_group_names} 过滤后剩余 {len(faqs)} 个FAQ (过滤掉 {original_count - len(faqs)} 个)")
        
        # 过滤分类
        if search_request.category:
            original_count = len(faqs)
            faqs = [faq for faq in faqs if faq.category == search_request.category]
            api_logger.info(f"按分类 '{search_request.category}' 过滤后剩余 {len(faqs)} 个FAQ (过滤掉 {original_count - len(faqs)} 个)")
        
        if not faqs:
            api_logger.warning("没有可用的FAQ进行匹配")
            return []
        
        # 准备匹配数据
        faq_data = []
        for faq in faqs:
            faq_data.append({
                "id": faq.id,
                "question": faq.question,
                "answer": faq.answer,
                "keywords": faq.keywords or [],
                "priority": faq.priority,
                "category": faq.category
            })
        
        api_logger.debug(f"准备匹配数据 - 共 {len(faq_data)} 个FAQ")
        
        # 执行匹配
        api_logger.info("开始执行FAQ匹配算法...")
        matches = faq_matcher.match_faq(
            query=search_request.query,
            faqs=faq_data,
            threshold=search_request.threshold,
            top_k=search_request.limit
        )
        
        api_logger.info(f"匹配完成 - 找到 {len(matches)} 个匹配结果")
        
        # 转换为响应格式
        results = []
        for i, match in enumerate(matches):
            faq_match = FAQMatch(
                faq_id=match["faq_id"],
                question=match["question"],
                answer=match["answer"],
                similarity=match["similarity"],
                match_type=match["match_type"],
                confidence=match["confidence"]
            )
            results.append(faq_match)
            
            api_logger.info(f"匹配结果 {i+1}: ID={match['faq_id']}, 相似度={match['similarity']:.3f}, 类型={match['match_type']}, 置信度={match['confidence']:.3f}")
            api_logger.debug(f"问题: '{match['question']}'")
            api_logger.debug(f"答案: '{match['answer'][:100]}{'...' if len(match['answer']) > 100 else ''}'")
        
        return results
    
    def get_best_match(self, query: str, threshold: float = 0.6) -> Optional[FAQMatch]:
        """获取最佳匹配"""
        api_logger.info(f"获取最佳FAQ匹配 - 查询: '{query}', 阈值: {threshold}")
        
        search_request = FAQSearchRequest(
            query=query,
            limit=1,
            threshold=threshold
        )
        
        matches = self.search_faq(search_request)
        if matches:
            # 记录命中次数
            best_match = matches[0]
            api_logger.info(f"找到最佳匹配 - FAQ ID: {best_match.faq_id}, 相似度: {best_match.similarity:.3f}")
            
            # 增加命中次数
            success = self.faq_repo.increment_hit_count(best_match.faq_id)
            if success:
                api_logger.debug(f"FAQ ID {best_match.faq_id} 命中次数已更新")
            else:
                api_logger.warning(f"FAQ ID {best_match.faq_id} 命中次数更新失败")
            
            return best_match
        else:
            api_logger.info("未找到匹配的FAQ")
        
        return None
    
    def batch_import_faqs(
        self, 
        faqs: List[FAQCreate], 
        overwrite: bool = False
    ) -> Dict[str, Any]:
        """批量导入FAQ"""
        total = len(faqs)
        success = 0
        failed = 0
        errors = []
        
        for faq_data in faqs:
            try:
                # 检查是否存在相同问题
                existing = self.db.query(FAQ).filter(
                    FAQ.question == faq_data.question
                ).first()
                
                if existing and not overwrite:
                    errors.append(f"问题已存在: {faq_data.question[:50]}...")
                    failed += 1
                    continue
                
                if existing and overwrite:
                    # 更新现有FAQ
                    update_data = faq_data.dict()
                    self.faq_repo.update(existing, update_data)
                else:
                    # 创建新FAQ
                    self.create_faq(faq_data)
                
                success += 1
                
            except Exception as e:
                errors.append(f"创建失败: {str(e)}")
                failed += 1
        
        api_logger.info(f"批量导入FAQ完成: {success}/{total}")
        
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "errors": errors
        }

    async def extract_faq_from_chat(
        self,
        config_id: int,
        start_time: datetime,
        end_time: datetime,
        group_ids: Optional[List[str]] = None,
        llm_config_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """从聊天记录抽取FAQ：查消息 → 会话分组 → 分批调LLM → 解析合并去重。"""
        from core.llm_manager import get_llm_service

        query = (
            self.db.query(WeChatMessage)
            .filter(
                WeChatMessage.config_id == config_id,
                WeChatMessage.timestamp >= start_time,
                WeChatMessage.timestamp <= end_time,
                WeChatMessage.message_type == "text",
            )
        )
        if group_ids:
            query = query.filter(WeChatMessage.group_id.in_(group_ids))
        messages = (
            query.order_by(asc(WeChatMessage.timestamp))
            .limit(FAQ_EXTRACT_MAX_MESSAGES)
            .all()
        )
        if not messages:
            return {
                "items": [],
                "total": 0,
                "batches_processed": 0,
            }

        # 按 (config_id, group_id) 分组，组内按时间切分会话（间隔 > FAQ_EXTRACT_SESSION_GAP_MINUTES 则新会话）
        groups: Dict[Tuple[int, Optional[str]], List[WeChatMessage]] = defaultdict(list)
        for m in messages:
            key = (m.config_id, m.group_id)
            groups[key].append(m)

        session_texts: List[str] = []
        gap = timedelta(minutes=FAQ_EXTRACT_SESSION_GAP_MINUTES)
        for (cid, gid), msgs in groups.items():
            msgs = sorted(msgs, key=lambda x: x.timestamp)
            current: List[WeChatMessage] = []
            last_ts: Optional[datetime] = None
            for m in msgs:
                if last_ts is not None and (m.timestamp - last_ts) > gap:
                    if current:
                        session_texts.append(
                            _format_session(current, gid or "私聊")
                        )
                    current = []
                current.append(m)
                last_ts = m.timestamp
            if current:
                session_texts.append(_format_session(current, gid or "私聊"))

        # 按字符数分批，每批不超过 FAQ_EXTRACT_BATCH_MAX_CHARS
        batches: List[str] = []
        current_batch: List[str] = []
        current_len = 0
        for i, st in enumerate(session_texts):
            st_with_label = f"会话{i+1}: {st}"
            st_len = len(st_with_label)
            if current_len + st_len > FAQ_EXTRACT_BATCH_MAX_CHARS and current_batch:
                batches.append("\n\n".join(current_batch))
                current_batch = []
                current_len = 0
            current_batch.append(st_with_label)
            current_len += st_len
        if current_batch:
            batches.append("\n\n".join(current_batch))

        all_items: List[Dict[str, str]] = []
        llm_service = get_llm_service()
        for idx, batch_text in enumerate(batches):
            try:
                result = await llm_service.generate_response_with_messages(
                    FAQ_EXTRACT_SYSTEM_PROMPT,
                    batch_text,
                    config_id=llm_config_id,
                )
                if not result.get("success") or not result.get("content"):
                    api_logger.warning(
                        f"FAQ抽取第{idx+1}批LLM返回失败或空: {result.get('error', '')}"
                    )
                    continue
                content = (result.get("content") or "").strip()
                parsed = _parse_faq_json(content)
                for item in parsed:
                    q = (item.get("question") or "").strip()
                    a = (item.get("answer") or "").strip()
                    if q and a:
                        all_items.append({
                            "question": q,
                            "answer": a,
                            "category": item.get("category"),
                        })
            except Exception as e:
                api_logger.error(f"FAQ抽取第{idx+1}批异常: {e}", exc_info=True)

        # 去重：按问题归一化（去空格、转小写）保留首次出现
        seen: Dict[str, bool] = {}
        unique: List[FAQExtractFromChatItem] = []
        for it in all_items:
            key = re.sub(r"\s+", " ", it["question"].lower()).strip()
            if key and key not in seen:
                seen[key] = True
                unique.append(
                    FAQExtractFromChatItem(
                        question=it["question"],
                        answer=it["answer"],
                        category=it.get("category"),
                    )
                )

        return {
            "items": [it.model_dump() for it in unique],
            "total": len(unique),
            "batches_processed": len(batches),
        }

    async def extract_faq_from_text(
        self,
        text: str,
        llm_config_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """从文本抽取FAQ：按字符分批调LLM → 解析合并去重。"""
        from core.llm_manager import get_llm_service

        text = (text or "").strip()
        if not text:
            return {
                "items": [],
                "total": 0,
                "batches_processed": 0,
            }

        # 按字符数分批，每批不超过 FAQ_EXTRACT_BATCH_MAX_CHARS
        batches: List[str] = []
        start = 0
        while start < len(text):
            end = min(start + FAQ_EXTRACT_BATCH_MAX_CHARS, len(text))
            chunk = text[start:end]
            batches.append(chunk)
            start = end

        all_items: List[Dict[str, Any]] = []
        llm_service = get_llm_service()
        for idx, batch_text in enumerate(batches):
            try:
                user_message = FAQ_EXTRACT_FROM_TEXT_USER_TEMPLATE.format(text=batch_text)
                result = await llm_service.generate_response_with_messages(
                    FAQ_EXTRACT_FROM_TEXT_SYSTEM_PROMPT,
                    user_message,
                    config_id=llm_config_id,
                )
                if not result.get("success") or not result.get("content"):
                    api_logger.warning(
                        f"从文本抽取FAQ第{idx+1}批LLM返回失败或空: {result.get('error', '')}"
                    )
                    continue
                content = (result.get("content") or "").strip()
                parsed = _parse_faq_json(content)
                for item in parsed:
                    q = (item.get("question") or "").strip()
                    a = (item.get("answer") or "").strip()
                    if q and a:
                        all_items.append({
                            "question": q,
                            "answer": a,
                            "category": item.get("category"),
                        })
            except Exception as e:
                api_logger.error(f"从文本抽取FAQ第{idx+1}批异常: {e}", exc_info=True)

        # 去重：按问题归一化（去空格、转小写）保留首次出现
        seen: Dict[str, bool] = {}
        unique: List[FAQExtractFromChatItem] = []
        for it in all_items:
            key = re.sub(r"\s+", " ", it["question"].lower()).strip()
            if key and key not in seen:
                seen[key] = True
                unique.append(
                    FAQExtractFromChatItem(
                        question=it["question"],
                        answer=it["answer"],
                        category=it.get("category"),
                    )
                )

        return {
            "items": [it.model_dump() for it in unique],
            "total": len(unique),
            "batches_processed": len(batches),
        }

    def get_faq_analytics(self) -> Dict[str, Any]:
        """获取FAQ分析数据"""
        total_faqs = self.faq_repo.count(filters={"status": "active"})
        total_categories = self.category_repo.count(filters={"status": "active"})
        
        # 热门FAQ
        top_faqs = self.faq_repo.get_top_faqs(limit=10)
        
        # 分类统计
        category_stats = self.faq_repo.get_category_stats()
        
        # 计算平均命中率
        all_faqs = self.faq_repo.get_active_faqs()
        total_hits = sum(faq.hit_count for faq in all_faqs)
        avg_hit_rate = total_hits / total_faqs if total_faqs > 0 else 0
        
        return {
            "total_faqs": total_faqs,
            "total_categories": total_categories,
            "avg_hit_rate": avg_hit_rate,
            "top_faqs": top_faqs,
            "category_stats": category_stats
        }
    
    def test_faq_matching(
        self, 
        questions: List[str], 
        threshold: float = 0.6
    ) -> List[Dict[str, Any]]:
        """测试FAQ匹配"""
        results = []
        
        for question in questions:
            search_request = FAQSearchRequest(
                query=question,
                limit=5,
                threshold=threshold
            )
            
            matches = self.search_faq(search_request)
            best_match = matches[0] if matches else None
            
            result = {
                "question": question,
                "best_match": best_match,
                "all_matches": matches,
                "is_matched": best_match is not None
            }
            results.append(result)
        
        return results
    
    # FAQ分类管理
    
    def create_category(self, category_data: FAQCategoryCreate) -> FAQCategory:
        """创建FAQ分类"""
        # 检查名称是否重复
        if self.category_repo.is_name_taken(category_data.name):
            raise ValueError(f"分类名称已存在: {category_data.name}")
        
        category_dict = category_data.dict()
        category = self.category_repo.create(category_dict)
        
        api_logger.info(f"创建FAQ分类: {category.name}")
        return category
    
    def get_category(self, category_id: int) -> Optional[FAQCategory]:
        """获取分类详情"""
        return self.category_repo.get(category_id)
    
    def update_category(
        self, 
        category_id: int, 
        category_data: FAQCategoryUpdate
    ) -> Optional[FAQCategory]:
        """更新分类"""
        category = self.category_repo.get(category_id)
        if not category:
            return None
        
        # 检查名称是否重复
        if (category_data.name and 
            self.category_repo.is_name_taken(category_data.name, exclude_id=category_id)):
            raise ValueError(f"分类名称已存在: {category_data.name}")
        
        update_data = category_data.dict(exclude_unset=True)
        updated_category = self.category_repo.update(category, update_data)
        
        api_logger.info(f"更新FAQ分类: {updated_category.id}")
        return updated_category
    
    def delete_category(self, category_id: int) -> bool:
        """删除分类"""
        category = self.category_repo.get(category_id)
        if not category:
            return False
        
        # 检查是否有FAQ使用此分类
        faq_count = self.faq_repo.count(filters={"category": category.name})
        if faq_count > 0:
            raise ValueError(f"分类下还有 {faq_count} 个FAQ，无法删除")
        
        # 软删除
        category.status = "inactive"
        self.db.commit()
        
        api_logger.info(f"删除FAQ分类: {category_id}")
        return True
    
    def get_categories(
        self,
        skip: int = 0,
        limit: int = 100,
        status: Optional[str] = None
    ) -> Tuple[List[FAQCategory], int]:
        """获取分类列表"""
        filters = {}
        if status:
            filters["status"] = status
        
        categories = self.category_repo.get_multi(
            skip=skip,
            limit=limit,
            filters=filters,
            order_by="sort_order"
        )
        total = self.category_repo.count(filters=filters)
        
        # 添加FAQ数量统计
        for category in categories:
            faq_count = self.faq_repo.count(filters={
                "category": category.name,
                "status": "active"
            })
            category.faq_count = faq_count
        
        return categories, total
    
    def get_active_categories(self) -> List[FAQCategory]:
        """获取所有活跃分类"""
        return self.category_repo.get_active_categories()
    
    def export_to_excel(self, faqs: List[FAQ]) -> StreamingResponse:
        """导出FAQ到Excel文件"""
        try:
            # 准备数据
            data = []
            for faq in faqs:
                data.append({
                    "问题": faq.question,
                    "答案": faq.answer,
                    "分类": faq.category,
                    "关键词": ", ".join(faq.keywords) if faq.keywords else "",
                    "优先级": "是" if faq.priority else "否",
                    "状态": "启用" if faq.status == "active" else "禁用",
                    "命中次数": faq.hit_count,
                    "创建时间": faq.created_at.strftime("%Y-%m-%d %H:%M:%S") if faq.created_at else "",
                    "更新时间": faq.updated_at.strftime("%Y-%m-%d %H:%M:%S") if faq.updated_at else ""
                })
            
            # 创建DataFrame
            df = pd.DataFrame(data)
            
            # 创建Excel文件
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                df.to_excel(writer, sheet_name='FAQ列表', index=False)
            
            output.seek(0)
            
            # 返回文件流
            return StreamingResponse(
                io.BytesIO(output.read()),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": "attachment; filename=faq_export.xlsx"}
            )
            
        except Exception as e:
            api_logger.error(f"导出Excel失败: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"导出Excel失败: {str(e)}"
            )
    
    def import_from_excel(self, content: bytes, overwrite: bool = False) -> Dict[str, Any]:
        """从Excel文件导入FAQ"""
        try:
            # 读取Excel文件
            df = pd.read_excel(io.BytesIO(content))
            
            # 检查必需的列
            required_columns = ["问题", "答案"]
            missing_columns = [col for col in required_columns if col not in df.columns]
            if missing_columns:
                raise ValueError(f"Excel文件缺少必需的列: {', '.join(missing_columns)}")
            
            # 处理数据
            faqs_to_import = []
            errors = []
            
            for index, row in df.iterrows():
                try:
                    # 处理关键词
                    keywords = []
                    if "关键词" in df.columns and pd.notna(row["关键词"]):
                        keywords_str = str(row["关键词"]).strip()
                        if keywords_str:
                            keywords = [k.strip() for k in keywords_str.split(",") if k.strip()]
                    
                    # 处理优先级
                    priority = False
                    if "优先级" in df.columns and pd.notna(row["优先级"]):
                        priority_str = str(row["优先级"]).strip()
                        priority = priority_str in ["是", "True", "true", "1", "Y", "y"]
                    
                    # 处理状态
                    status_value = "active"
                    if "状态" in df.columns and pd.notna(row["状态"]):
                        status_str = str(row["状态"]).strip()
                        status_value = "active" if status_str in ["启用", "Active", "active", "1", "Y", "y"] else "inactive"
                    
                    # 创建FAQ数据
                    faq_data = FAQCreate(
                        question=str(row["问题"]).strip(),
                        answer=str(row["答案"]).strip(),
                        category=str(row["分类"]).strip() if "分类" in df.columns and pd.notna(row["分类"]) else "其他",
                        keywords=keywords,
                        priority=priority,
                        status=status_value
                    )
                    
                    faqs_to_import.append(faq_data)
                    
                except Exception as e:
                    errors.append(f"第{index + 2}行数据错误: {str(e)}")
                    continue
            
            if not faqs_to_import:
                raise ValueError("没有有效的数据可以导入")
            
            # 批量导入
            result = self.batch_import_faqs(faqs_to_import, overwrite)
            
            # 添加Excel解析错误
            if errors:
                result["excel_errors"] = errors
                result["excel_error_count"] = len(errors)
            
            api_logger.info(f"Excel导入完成: 成功{result['success']}条, 失败{result['failed']}条")
            return result
            
        except Exception as e:
            api_logger.error(f"Excel导入失败: {e}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Excel导入失败: {str(e)}"
            )