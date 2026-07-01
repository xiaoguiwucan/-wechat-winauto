"""
上下文压缩服务
"""
from typing import List, Dict, Any, Optional, Tuple
import re
import jieba
from collections import Counter
from dataclasses import dataclass

from config.logging import api_logger


def format_chat_history_display_sender(
    msg: Dict[str, Any], bot_user_id: Optional[str]
) -> str:
    """聊天记录中展示的发送者名称：与机器人账号 wxid 一致时统一为 self。"""
    sid = (msg.get("sender_id") or "").strip()
    buid = (bot_user_id or "").strip()
    if buid and sid and sid == buid:
        return "self"
    name = (msg.get("sender_name") or "").strip()
    return name if name else "未知用户"


def format_bot_identity_lines(group_info: Optional[Dict[str, Any]]) -> List[str]:
    """大模型上下文中说明「本机器人」身份；无 bot_user_id 时返回空列表。"""
    if not group_info:
        return []
    buid = (group_info.get("bot_user_id") or "").strip()
    if not buid:
        return []
    lines = [
        f"本机器人账号ID为「{buid}」；下列「最近聊天记录」中发送者标记为「self」的即该账号所发。",
    ]
    nick = (group_info.get("bot_display_name") or "").strip()
    if nick:
        lines.append(
            f"配置中的昵称为「{nick}」，群内显示名可能与昵称或实名不一致。"
        )
    return lines


def format_chat_history_line(
    msg: Dict[str, Any],
    bot_user_id: Optional[str],
    bullet_prefix: str = "",
) -> str:
    """单条聊天记录的展示行（与 ContextCompressor 逻辑一致）。bullet_prefix 如 '- ' 用于工具二次回复摘要。"""
    timestamp = msg.get("timestamp", "")
    sender = format_chat_history_display_sender(msg, bot_user_id)
    content = msg.get("content", "")
    msg_type = msg.get("message_type", "text")
    if msg_type == "text":
        core = f"[{timestamp}] {sender}: {content}"
    elif msg_type == "image":
        core = f"[{timestamp}] {sender}: [图片消息]{content}"
    elif msg_type == "voice":
        text = (content or "").strip()
        if text and text not in ("[语音]",):
            core = f"[{timestamp}] {sender}: [语音消息]{text}"
        else:
            core = f"[{timestamp}] {sender}: [语音消息]"
    elif msg_type == "location":
        from utils.wecom_location_message import format_wecom_location_for_llm
        loc_text = format_wecom_location_for_llm(content or "")
        core = f"[{timestamp}] {sender}: [位置消息]{loc_text}"
    else:
        core = f"[{timestamp}] {sender}: [{msg_type}消息]"
    return f"{bullet_prefix}{core}" if bullet_prefix else core


@dataclass
class CompressedContext:
    """压缩后的上下文"""
    content: str
    token_count: int
    compression_ratio: float
    preserved_info: List[str]


class ContextCompressor:
    """上下文压缩器"""
    
    def __init__(self):
        self.max_tokens = 2000  # 默认最大token数
        self.priority_keywords = {
            "价格", "多少钱", "功能", "参数", "规格", "推荐", "问题", "怎么", "如何"
        }
    
    def compress_context(
        self, 
        context: Dict[str, Any], 
        max_tokens: int = 2000,
        user_query: str = ""
    ) -> CompressedContext:
        """压缩上下文"""
        try:
            # 1. 分析用户查询的关键词
            query_keywords = self._extract_keywords(user_query)
            
            # 2. 构建完整上下文
            full_context = self._build_full_context(context)
            
            # 3. 估算token数量
            estimated_tokens = self._estimate_tokens(full_context)
            
            # 4. 如果未超限，直接返回
            if estimated_tokens <= max_tokens:
                return CompressedContext(
                    content=full_context,
                    token_count=estimated_tokens,
                    compression_ratio=1.0,
                    preserved_info=["完整信息"]
                )
            
            # 5. 执行压缩
            compressed_content = self._compress_content(
                full_context, max_tokens, query_keywords
            )
            
            # 6. 计算压缩比
            compressed_tokens = self._estimate_tokens(compressed_content)
            compression_ratio = compressed_tokens / estimated_tokens
            
            return CompressedContext(
                content=compressed_content,
                token_count=compressed_tokens,
                compression_ratio=compression_ratio,
                preserved_info=self._get_preserved_info(context, query_keywords)
            )
            
        except Exception as e:
            api_logger.error(f"上下文压缩失败: {e}")
            return CompressedContext(
                content="上下文压缩失败，使用基础信息",
                token_count=100,
                compression_ratio=0.1,
                preserved_info=["基础信息"]
            )
    
    def _build_full_context(self, context: Dict[str, Any]) -> str:
        """构建完整上下文"""
        parts = []
        
        # 群组信息（简化）
        if context.get("group_info"):
            group = context["group_info"]
            parts.append(f"群组：{group['name']}")
            parts.extend(format_bot_identity_lines(group))
        
        # FAQ信息
        if context.get("relevant_faqs"):
            parts.append("相关FAQ：")
            for i, faq in enumerate(context["relevant_faqs"], 1):
                parts.append(f"{i}. Q: {faq['question']}")
                parts.append(f"   A: {faq['answer']}")
        
        # 产品信息
        if context.get("relevant_products"):
            parts.append("相关产品：")
            for i, product in enumerate(context["relevant_products"], 1):
                # 构建产品信息行，安全地处理可能缺失的字段
                product_info = f"{i}. {product.get('name', '未知产品')}"
                
                # 添加价格信息（如果存在）
                if product.get('price') is not None:
                    product_info += f" - {product['price']}元"
                elif product.get('original_price') is not None:
                    product_info += f" - {product['original_price']}元"
                
                # 添加品牌信息（如果存在）
                if product.get('brand'):
                    product_info += f" ({product['brand']})"
                
                parts.append(product_info)
                
                # 添加描述信息（如果存在）
                if product.get("description"):
                    parts.append(f"   描述：{product['description']}")
                
                # 添加分类信息（如果存在）
                if product.get("category"):
                    parts.append(f"   分类：{product['category']}")
        
        # 最近聊天记录
        if context.get("recent_chat_history"):
            parts.append("最近聊天记录：")
            bot_uid = None
            if context.get("group_info"):
                bot_uid = (context["group_info"].get("bot_user_id") or "").strip() or None
            for msg in context["recent_chat_history"]:
                parts.append(format_chat_history_line(msg, bot_uid))
        
        return "\n".join(parts)
    
    def _extract_keywords(self, text: str) -> List[str]:
        """提取关键词"""
        if not text:
            return []
        
        # 使用jieba分词
        words = jieba.lcut(text)
        
        # 过滤停用词和短词
        keywords = []
        for word in words:
            if (len(word) > 1 and 
                word not in self.priority_keywords and
                not re.match(r'^[^\u4e00-\u9fa5a-zA-Z0-9]+$', word)):
                keywords.append(word)
        
        return keywords[:10]  # 最多取10个关键词
    
    def _estimate_tokens(self, text: str) -> int:
        """估算token数量"""
        if not text:
            return 0
        
        # 简单估算：中文字符数 + 英文单词数
        chinese_chars = len(re.findall(r'[\u4e00-\u9fa5]', text))
        english_words = len(re.findall(r'[a-zA-Z]+', text))
        other_chars = len(text) - chinese_chars - english_words
        
        # 估算token数
        estimated_tokens = chinese_chars * 1.5 + english_words * 1.3 + other_chars * 0.5
        
        return int(estimated_tokens)
    
    def _compress_content(
        self, 
        content: str, 
        max_tokens: int, 
        query_keywords: List[str]
    ) -> str:
        """压缩内容"""
        lines = content.split('\n')
        compressed_lines = []
        current_tokens = 0
        
        # 优先级排序
        priority_lines = []
        normal_lines = []
        
        for line in lines:
            if not line.strip():
                continue
            
            # 计算当前行的token数
            line_tokens = self._estimate_tokens(line)
            
            # 检查是否包含关键词
            has_keyword = any(keyword in line for keyword in query_keywords)
            has_priority = any(keyword in line for keyword in self.priority_keywords)
            
            if has_keyword or has_priority:
                priority_lines.append((line, line_tokens))
            else:
                normal_lines.append((line, line_tokens))
        
        # 先添加优先级高的行
        for line, tokens in priority_lines:
            if current_tokens + tokens <= max_tokens:
                compressed_lines.append(line)
                current_tokens += tokens
            else:
                break
        
        # 再添加普通行
        for line, tokens in normal_lines:
            if current_tokens + tokens <= max_tokens:
                compressed_lines.append(line)
                current_tokens += tokens
            else:
                break
        
        return '\n'.join(compressed_lines)
    
    def _get_preserved_info(self, context: Dict[str, Any], query_keywords: List[str]) -> List[str]:
        """获取保留的信息类型"""
        preserved = []
        
        if context.get("relevant_faqs"):
            preserved.append("FAQ信息")
        
        if context.get("relevant_products"):
            preserved.append("产品信息")
        
        if context.get("group_info"):
            preserved.append("群组信息")
        
        if context.get("recent_chat_history"):
            preserved.append(f"聊天记录({len(context['recent_chat_history'])}条)")
        
        if query_keywords:
            preserved.append(f"关键词匹配({len(query_keywords)}个)")
        
        return preserved


class AdaptiveContextManager:
    """自适应上下文管理器"""
    
    def __init__(self):
        self.compressor = ContextCompressor()
        self.model_limits = {
            "deepseek-chat": 24000,
            "deepseek-coder": 96000,
            "deepseek-v4-pro": 120000,
            "deepseek-v4-flash": 120000,
            "qwen-turbo": 6000,
            "qwen-plus": 24000,
            "qwen-max": 96000,
            "gpt-3.5-turbo": 3000,
            "gpt-4": 6000,
            "gpt-4-turbo": 96000
        }
    
    def get_optimal_context(
        self, 
        context: Dict[str, Any], 
        model_name: str,
        user_query: str = ""
    ) -> CompressedContext:
        """获取最优上下文"""
        # 获取模型限制
        max_tokens = self.model_limits.get(model_name, 6000)
        
        # 预留输出空间
        available_tokens = int(max_tokens * 0.7)  # 预留30%给输出
        
        # 压缩上下文
        return self.compressor.compress_context(
            context, available_tokens, user_query
        )
    
    def should_use_streaming(self, context: CompressedContext, model_name: str) -> bool:
        """判断是否应该使用流式输出"""
        # 如果上下文很大，建议使用流式输出
        return context.token_count > 5000


# 全局实例
context_manager = AdaptiveContextManager()