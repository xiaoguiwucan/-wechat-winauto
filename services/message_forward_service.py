"""
消息转发服务
处理微信群组消息的转发逻辑
"""
import json
import logging
import os
import re
from typing import List, Optional, Dict, Any

from models.wechat_group import WeChatGroup
from database.base import SessionLocal
from schemas.wechat import MessageCreate, MessageSend, MessageType
from schemas.keyword import KeywordSearchRequest
from services.keyword_service import KeywordService
from utils.wxauto_wrapper import wechat_wrapper

logger = logging.getLogger(__name__)


class ForwardTarget:
    """转发目标数据结构"""
    def __init__(self, group_name: str, keywords: str = ""):
        self.group_name = group_name
        self.keywords = keywords
        self.keyword_list = self._parse_keywords(keywords)
    
    def _parse_keywords(self, keywords: str) -> List[str]:
        """解析关键词字符串，支持中英文逗号分隔"""
        if not keywords or not keywords.strip():
            return []
        
        # 支持中英文逗号分隔
        keyword_list = re.split(r'[,，]', keywords)
        return [kw.strip() for kw in keyword_list if kw.strip()]
    
    def matches_keywords(self, message_content: str) -> bool:
        """检查消息内容是否匹配关键词"""
        if not self.keyword_list:
            return True  # 没有关键词限制，匹配所有消息
        
        message_lower = message_content.lower()
        for keyword in self.keyword_list:
            if keyword.lower() in message_lower:
                return True
        return False


class MessageForwardService:
    """消息转发服务"""

    def __init__(self):
        logger.info("初始化 MessageForwardService")
        logger.info("MessageForwardService 初始化完成")

    def should_forward_message(self, group: WeChatGroup, message_content: str, sender_name: str) -> bool:
        """判断是否应该转发消息"""
        logger.debug(f"检查是否应该转发消息 - 群组: {group.group_name}, 发送者: {sender_name}, 消息长度: {len(message_content)}")
        logger.debug(f"群组配置 - message_forward_enabled: {group.message_forward_enabled}, message_forward_scope: {group.message_forward_scope}")

        if not group.message_forward_enabled:
            logger.debug(f"群组 {group.group_name} 消息转发功能已禁用")
            return False

        # 检查转发范围（每次使用新 session，避免 next(get_db()) 泄漏连接）
        if group.message_forward_scope == "keyword_only":
            logger.debug(f"群组 {group.group_name} 使用关键词匹配模式，开始搜索关键词")
            search_request = KeywordSearchRequest(
                text=message_content,
                limit=1,
                enabled_only=True
            )
            logger.debug(f"关键词搜索请求: {search_request}")
            db = SessionLocal()
            try:
                keyword_service = KeywordService(db)
                matches = keyword_service.search_text(search_request)
            finally:
                db.close()
            logger.debug(f"关键词匹配结果: {matches}")
            if not matches or len(matches) == 0:
                logger.debug(f"群组 {group.group_name} 消息未匹配任何关键词，不转发")
                return False
            else:
                logger.debug(f"群组 {group.group_name} 消息匹配关键词，将转发")

        # 检查发送人过滤
        if group.message_forward_sender and group.message_forward_sender.strip():
            allowed_senders = [sender.strip() for sender in group.message_forward_sender.split('\n') if sender.strip()]
            logger.debug(f"群组 {group.group_name} 限制发送人: {allowed_senders}")
            if sender_name not in allowed_senders:
                logger.debug(f"群组 {group.group_name} 发送人 {sender_name} 不在允许列表中，不转发")
                return False
            else:
                logger.debug(f"群组 {group.group_name} 发送人 {sender_name} 在允许列表中，将转发")

        # 检查发送人黑名单过滤
        blacklist = self._get_blacklist_senders(group)
        if sender_name in blacklist:
            logger.debug(f"群组 {group.group_name} 发送人 {sender_name} 在黑名单中，不转发")
            return False

        logger.debug(f"群组 {group.group_name} 消息符合转发条件")
        return True

    def _get_blacklist_senders(self, group: WeChatGroup) -> List[str]:
        """获取黑名单发送人列表"""
        if not group.message_forward_sender_blacklist or not group.message_forward_sender_blacklist.strip():
            # 默认黑名单为 ""，即转发任何消息
            return []

        blacklist = [sender.strip() for sender in group.message_forward_sender_blacklist.split('\n') if sender.strip()]
        logger.debug(f"群组 {group.group_name} 黑名单发送人: {blacklist}")
        return blacklist
    
    def get_forward_targets(self, group: WeChatGroup) -> List[ForwardTarget]:
        """获取转发目标列表"""
        logger.debug(f"获取群组 {group.group_name} 的转发目标")
        
        if not group.message_forward_target or not group.message_forward_target.strip():
            logger.debug(f"群组 {group.group_name} 没有配置转发目标")
            return []
        
        targets = []
        target_config = group.message_forward_target.strip()
        
        # 尝试解析 JSON 格式
        try:
            target_list = json.loads(target_config)
            if isinstance(target_list, list):
                logger.debug(f"群组 {group.group_name} 使用 JSON 格式配置转发目标")
                for target_item in target_list:
                    if isinstance(target_item, dict) and 'groupName' in target_item:
                        group_name = target_item.get('groupName', '').strip()
                        keywords = target_item.get('keywords', '').strip()
                        if group_name:
                            targets.append(ForwardTarget(group_name, keywords))
                            logger.debug(f"添加转发目标: {group_name}, 关键词: {keywords}")
                    else:
                        logger.warning(f"无效的转发目标配置项: {target_item}")
            else:
                logger.warning(f"JSON 格式的转发目标配置不是数组: {target_list}")
        except (json.JSONDecodeError, ValueError) as e:
            logger.debug(f"群组 {group.group_name} 转发目标不是 JSON 格式，使用传统格式解析: {e}")
            # 使用传统格式解析（每行一个群组名）
            target_lines = [target.strip() for target in target_config.split('\n') if target.strip()]
            for target_name in target_lines:
                targets.append(ForwardTarget(target_name))
                logger.debug(f"添加转发目标: {target_name}")
        
        logger.debug(f"群组 {group.group_name} 转发目标数量: {len(targets)}")
        return targets

    def _normalize_media_path_candidate(self, raw: str) -> Optional[str]:
        """将候选字符串解析为存在的本地文件路径（与 wxauto_wrapper 相对路径规则一致）。"""
        if not raw:
            return None
        path = raw.strip().strip('"')
        if os.path.isfile(path):
            return path
        if not os.path.isabs(path):
            alt = os.path.join("uploads", path)
            if os.path.isfile(alt):
                return alt
        return None

    def _resolve_local_media_path(self, message_data: MessageCreate) -> Optional[str]:
        """从 extra_data 或 content（含「路径 + 空格 + JSON」OCR 合并格式）解析可发送的本地文件路径。"""
        extra = message_data.extra_data or {}
        p = extra.get("downloaded_file_path")
        if p:
            hit = self._normalize_media_path_candidate(str(p))
            if hit:
                return hit
        c = (message_data.content or "").strip()
        if not c:
            return None
        hit = self._normalize_media_path_candidate(c)
        if hit:
            return hit
        if " " in c:
            first = c.split(" ", 1)[0]
            return self._normalize_media_path_candidate(first)
        return None

    def _forward_media_message(self, group: WeChatGroup, message_data: MessageCreate) -> bool:
        """转发图片或视频：依赖 MessageCreate 中已有本地路径；仅关键词范围下不转发媒体。"""
        logger.info(
            f"转发媒体 - 源群组: {group.group_name}, 类型: {message_data.message_type}, "
            f"发送者: {message_data.sender_name}"
        )
        if group.message_forward_scope == "keyword_only":
            logger.debug(
                f"群组 {group.group_name} 转发范围为仅关键词，图片/视频无可靠文本参与关键词匹配，不转发"
            )
            return False

        media_path = self._resolve_local_media_path(message_data)
        if not media_path:
            logger.info(f"群组 {group.group_name} 媒体消息无有效本地文件路径，跳过转发")
            return False

        matched_keyword = None
        should_forward = self.should_forward_message(
            group, message_data.content or "", message_data.sender_name or ""
        )
        if not should_forward:
            logger.info(f"群组 {group.group_name} 媒体消息不符合转发条件，跳过转发")
            return False

        targets = self.get_forward_targets(group)
        if not targets:
            logger.warning(f"群组 {group.group_name} 没有配置转发目标")
            return False

        # 媒体仅发往「未配置目标级关键词」的条目（避免用语义无关的路径去匹配关键词）
        filtered_targets = [t for t in targets if not t.keyword_list]
        if not filtered_targets:
            logger.info(
                f"群组 {group.group_name} 媒体消息无可用转发目标（媒体仅发往未配置目标级关键词的目标）"
            )
            return False

        logger.info(
            f"群组 {group.group_name} 媒体符合转发条件，开始转发到 {len(filtered_targets)} 个目标"
        )

        has_format = bool(group.message_forward_format and group.message_forward_format.strip())
        template_label = os.path.basename(media_path)
        success_count = 0

        for target in filtered_targets:
            try:
                logger.debug(f"向目标 {target.group_name} 转发媒体")
                if has_format:
                    forward_text = self._build_forward_content(
                        group,
                        message_data,
                        matched_keyword,
                        content_override_for_template=template_label,
                    )
                    logger.debug(f"转发媒体附带的说明文本: {forward_text[:200]}...")
                    text_msg = MessageSend(
                        chat_id=target.group_name,
                        content=forward_text,
                        message_type=MessageType.TEXT,
                    )
                    tr = wechat_wrapper.send_message(text_msg)
                    if not tr or not tr.success:
                        logger.error(
                            f"转发媒体说明文本到 {target.group_name} 失败: "
                            f"{(tr.error if tr else None) or 'Unknown error'}"
                        )

                media_msg = MessageSend(
                    chat_id=target.group_name,
                    content=media_path,
                    message_type=message_data.message_type,
                )
                result = wechat_wrapper.send_message(media_msg)
                if result and result.success:
                    success_count += 1
                    logger.info(f"成功转发媒体到目标 {target.group_name}")
                else:
                    logger.error(
                        f"转发媒体到目标 {target.group_name} 失败: "
                        f"{(result.error if result else None) or 'Unknown error'}"
                    )
            except Exception as e:
                logger.error(f"转发媒体到目标 {target.group_name} 时发生异常: {e}", exc_info=True)

        logger.info(f"媒体转发完成 - 成功: {success_count}/{len(filtered_targets)}")
        return success_count > 0
    
    def forward_message(self, group: WeChatGroup, message_data: MessageCreate) -> bool:
        """转发消息"""
        logger.info(f"开始转发消息 - 源群组: {group.group_name}, 发送者: {message_data.sender_name}, 消息类型: {message_data.message_type}")
        
        try:
            mt = message_data.message_type
            if mt not in (MessageType.TEXT, MessageType.IMAGE, MessageType.VIDEO):
                logger.debug(f"消息类型为 {mt}，不在转发类型范围内，跳过转发")
                return False

            if mt in (MessageType.IMAGE, MessageType.VIDEO):
                return self._forward_media_message(group, message_data)

            # 文本消息
            matched_keyword = self._get_matched_keyword(group, message_data.content)
            should_forward = self.should_forward_message(group, message_data.content, message_data.sender_name or '')
            
            if not should_forward:
                logger.info(f"群组 {group.group_name} 消息不符合转发条件，跳过转发")
                return False
            
            targets = self.get_forward_targets(group)
            if not targets:
                logger.warning(f"群组 {group.group_name} 没有配置转发目标")
                return False
            
            filtered_targets = []
            for target in targets:
                if target.matches_keywords(message_data.content):
                    filtered_targets.append(target)
                    logger.debug(f"目标 {target.group_name} 匹配关键词条件")
                else:
                    logger.debug(f"目标 {target.group_name} 不匹配关键词条件，跳过转发")
            
            if not filtered_targets:
                logger.info(f"群组 {group.group_name} 消息不匹配任何目标的关键词条件，跳过转发")
                return False
            
            logger.info(f"群组 {group.group_name} 消息符合转发条件，开始转发到 {len(filtered_targets)} 个目标")
            
            forward_content = self._build_forward_content(group, message_data, matched_keyword)
            logger.debug(f"转发消息内容: {forward_content}")
            
            success_count = 0
            for target in filtered_targets:
                try:
                    logger.debug(f"向目标 {target.group_name} 转发消息")
                    
                    forward_message = MessageSend(
                        chat_id=target.group_name,
                        content=forward_content,
                        message_type=MessageType.TEXT
                    )
                    
                    result = wechat_wrapper.send_message(forward_message)
                    if result and result.success:
                        success_count += 1
                        logger.info(f"成功转发消息到目标 {target.group_name}")
                    else:
                        logger.error(f"转发消息到目标 {target.group_name} 失败: {(result.error if result else None) or 'Unknown error'}")
                        
                except Exception as e:
                    logger.error(f"转发消息到目标 {target.group_name} 时发生异常: {e}", exc_info=True)
            
            logger.info(f"消息转发完成 - 成功: {success_count}/{len(filtered_targets)}")
            return success_count > 0
            
        except Exception as e:
            logger.error(f"转发消息失败 - 群组: {group.group_name}, 错误: {e}", exc_info=True)
            return False
    
    def _get_matched_keyword(self, group: WeChatGroup, message_content: str) -> Optional[str]:
        """获取匹配的关键词"""
        if group.message_forward_scope == "keyword_only":
            search_request = KeywordSearchRequest(
                text=message_content,
                limit=1,
                enabled_only=True
            )
            db = SessionLocal()
            try:
                keyword_service = KeywordService(db)
                matches = keyword_service.search_text(search_request)
            finally:
                db.close()
            if matches and len(matches) > 0:
                return matches[0].keyword
        return None
    
    def _evaluate_expression(self, expression: str, context: Dict[str, Any]) -> str:
        """安全地执行表达式
        
        Args:
            expression: 要执行的表达式，如 "_content_.replace('手机号', '')"
            context: 上下文变量字典，包含可用的变量
            
        Returns:
            表达式执行结果
        """
        try:
            # 创建安全的执行环境，只包含必要的函数
            safe_builtins = {
                're': re,
                'str': str,
                'len': len,
                'bool': bool,
                'int': int,
                'float': float,
            }
            
            # 合并上下文变量和安全的内置函数
            safe_globals = {**safe_builtins, **context}
            
            # 执行表达式
            result = eval(expression, {"__builtins__": {}}, safe_globals)
            
            # 确保返回字符串
            return str(result) if result is not None else ''
            
        except Exception as e:
            logger.warning(f"表达式执行失败: {expression}, 错误: {e}")
            return f"{{表达式错误: {expression}}}"
    
    def _build_forward_content(
        self,
        group: WeChatGroup,
        message_data: MessageCreate,
        matched_keyword: Optional[str] = None,
        *,
        content_override_for_template: Optional[str] = None,
    ) -> str:
        """构造转发消息内容
        
        支持的占位符：
        - {_from_group_}: 源群组/私聊名称
        - {_sender_}: 发送者名称
        - {_content_}: 原始消息内容（媒体转发时可传入文件名等覆盖，见 content_override_for_template）
        - {_keyword_}: 匹配的关键词
        
        支持表达式语法（在花括号内）：
        - {_content_.replace('old', 'new')}: 字符串替换
        - {re.sub(r'pattern', 'replacement', _content_)}: 正则表达式替换
        - {_content_.replace('手机号', '').strip()}: 链式调用
        
        示例：
        - {re.sub(r'1[3-9]\\d{9}', '', _content_)}: 去掉手机号
        - {_content_.replace('手机号', '')}: 替换文本
        
        Args:
            group: 源群组
            message_data: 消息数据
            matched_keyword: 匹配的关键词
            
        Returns:
            格式化后的转发消息内容
        """
        logger.debug(f"构造转发消息内容 - 源群组: {group.group_name}")
        
        # 如果没有设置转发格式，直接返回原文
        if not group.message_forward_format or not group.message_forward_format.strip():
            logger.debug("未设置转发格式，直接转发原文")
            if content_override_for_template is not None:
                return content_override_for_template
            return message_data.content
        
        # 使用自定义格式
        forward_content = group.message_forward_format
        
        base_content = (
            content_override_for_template
            if content_override_for_template is not None
            else message_data.content
        )
        # 准备上下文变量
        context = {
            '_content_': base_content,
            '_from_group_': group.group_name,
            '_sender_': message_data.sender_name or '未知',
            '_keyword_': matched_keyword or '',
        }
        
        # 匹配所有 {表达式} 格式的占位符
        # 使用更智能的解析，能够处理字符串字面量中的花括号
        def parse_and_replace(text: str) -> str:
            """解析并替换占位符，支持字符串字面量中的花括号"""
            result = []
            i = 0
            while i < len(text):
                if text[i] == '{':
                    # 找到匹配的右花括号
                    depth = 1
                    j = i + 1
                    in_string = False
                    string_char = None
                    escape_next = False
                    
                    while j < len(text) and depth > 0:
                        char = text[j]
                        
                        if escape_next:
                            escape_next = False
                            j += 1
                            continue
                        
                        if char == '\\':
                            escape_next = True
                            j += 1
                            continue
                        
                        if not in_string:
                            if char in ("'", '"'):
                                in_string = True
                                string_char = char
                            elif char == '{':
                                depth += 1
                            elif char == '}':
                                depth -= 1
                        else:
                            if char == string_char:
                                in_string = False
                                string_char = None
                        
                        j += 1
                    
                    if depth == 0:
                        # 提取表达式
                        expr = text[i+1:j-1]
                        # 如果是简单变量（不包含方法调用），直接替换
                        if expr in context:
                            result.append(str(context[expr]))
                        else:
                            # 否则作为表达式执行
                            result.append(self._evaluate_expression(expr, context))
                        i = j
                    else:
                        # 没有找到匹配的右花括号，保留原字符
                        result.append(text[i])
                        i += 1
                else:
                    result.append(text[i])
                    i += 1
            
            return ''.join(result)
        
        # 替换所有占位符
        forward_content = parse_and_replace(forward_content)
        
        logger.debug(f"转发消息内容构造完成，长度: {len(forward_content)}")
        return forward_content


# 全局实例
logger.info("创建 MessageForwardService 全局实例")
message_forward_service = MessageForwardService()
logger.info("MessageForwardService 全局实例创建完成")
