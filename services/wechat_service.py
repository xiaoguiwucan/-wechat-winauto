"""
微信业务服务
"""
import asyncio
import copy
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any, Tuple, Callable, Set
from sqlalchemy.orm import Session
import requests
from sqlalchemy import and_, or_, func, desc, asc
from datetime import datetime, timedelta, timezone
import json

from models.wechat_group import (
    WeChatGroup, WeChatGroupMember, WeChatMessage, 
    WeChatConfig, WeChatListener, WeChatAutoReply, BroadcastConfig,
    BroadcastMessageQueue,
)
from models.llm_config import LLMConfig
# WeChatSystemConfig model is no longer used - migrated to unified config system
from schemas.wechat import (
    GroupCreate, GroupUpdate, GroupInDB, GroupMember, GroupStats, WeChatActivityStats,
    MessageCreate, MessageInDB, MessageSend, MessageSendResult, MessageBatch,
    WeChatStatus, MessageSearch, GroupSearch,
    MessageType, ChatType, MessageDirection, WeChatConnectionStatus,
    WeChatConfigCreate, WeChatConfigUpdate, WeChatConfigInDB, WeChatConfigList,
    ChatSessionCatalog, ChatSessionCatalogSyncRequest, ChatSessionCatalogSyncResponse,
    ChatSessionCatalogPatchRequest, ChatSessionEntry, ChatSessionSyncMeta,
    WeChatSystemConfigBase,
    WeChatSystemConfigCreate, WeChatSystemConfigUpdate, WeChatSystemConfigInDB,
    BroadcastConfigCreate, BroadcastConfigUpdate, BroadcastConfigInDB, BroadcastConfigList,
    BroadcastMessageSend, BroadcastMessageResult,
    GroupMemberRemove, GroupMemberRemoveResult
)
from database.repository import BaseRepository
from utils.datetime_utc import (
    ensure_utc_aware,
    local_date_key,
    local_day_range,
    local_day_start,
    parse_iso_string_to_utc,
    utc_now,
    resolve_stats_date_range,
)
from utils.broadcast_group_filter import broadcast_config_matches_group_name
from utils.wxauto_wrapper import wechat_wrapper
from utils.chat_session_catalog import (
    CHAT_SESSION_CATALOG_KEY,
    parse_catalog_from_stats,
    catalog_sessions_as_dicts,
    catalog_old_sig_set,
    merge_incremental,
    merge_partial_prepend,
    merge_full_replace,
    merge_contacts_append,
    build_catalog_dict,
    utc_iso_now,
    sort_sessions_time_last,
    upsert_friend_tags_in_catalog,
    remove_sessions_by_ids,
)
from services.keyword_service import KeywordService
from services.faq_service import FAQService
from services.message_save_service import message_save_service
from utils.excel_handler import ExcelHandler
from utils.config_manager import get_config_manager, ConfigCategory

from config.logging import api_logger
from utils.datetime_utc import format_local_datetime, utc_now
from services.context_compressor import format_bot_identity_lines, format_chat_history_line
from services.tool_execution_service import (
    cancel_no_reply_followup_after_blocking_tools_if_requested,
    tool_response_sent_wechat_notification_to_chat,
)

# 常量定义
DEFAULT_MONITOR_GROUP_ID = "SYS00000000"


class _NoReplyTimerContextMessage:
    """供无回复续聊定时任务拉取群组配置时使用的最小消息上下文（与 MessageCreate 字段对齐）。"""

    __slots__ = ("chat_id", "chat_name", "config_id", "chat_type")

    def __init__(
        self,
        chat_id: str,
        chat_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any] = None,
    ):
        self.chat_id = chat_id
        self.chat_name = chat_name
        self.config_id = config_id
        self.chat_type = chat_type

# 微信系统配置默认值 - 统一管理
WECHAT_SYSTEM_CONFIG_DEFAULTS = {
    'timeout': 30,
    'retry_times': 3,
    'retry_delay': 1.0,
    'auto_send_delay_min': 3.0,
    'auto_send_delay_max': 10.0,
    'auto_accept_friend': False,
    'auto_accept_friend_set_remark': False,
    'auto_accept_friend_remark_template': '{用户名}-{日期}-{时间}',
    'auto_accept_friend_set_tags': False,
    'auto_accept_friend_tags': '',
    'auto_accept_friend_send_messages': False,
    'auto_accept_friend_messages': [],
    'auto_join_group': False,
    'save_images': False,
    'save_files': False,
    'extract_text_from_images': False,
    'image_save_path': "./uploads/images",
    'file_save_path': "./uploads/files",
    'monitor_all_groups': True,
    'monitor_excluded_groups': [],
    'monitor_muted_groups': False,
    'monitor_only_groups': [],
    'new_messages_polling_interval': 15,
    'enable_tools_calling': False,
    'selected_tools_calling': None,
    'manual_takeover_command': '',
    'manual_takeover_close_message': '人工已接管，机器人自动回复关闭！',
    'manual_takeover_open_message': '机器人自动回复继续为您服务！',
    'message_callback_url': '',
}


class WeChatGroupRepository(BaseRepository[WeChatGroup]):
    """微信群组数据访问层"""
    
    def get_by_group_id(self, group_id: str) -> Optional[WeChatGroup]:
        """根据聊天配置ID获取群组"""
        return self.db.query(WeChatGroup).filter(WeChatGroup.group_id == group_id).first()
    
    def get_enabled_groups(self, config_id: Optional[int] = None) -> List[WeChatGroup]:
        """获取启用的群组，可按配置ID过滤"""
        query = self.db.query(WeChatGroup).filter(
            and_(WeChatGroup.status == "active")
        )
        if config_id is not None:
            query = query.filter(WeChatGroup.config_id == config_id)
        return query.all()
    
    def search_groups(
        self,
        keyword: Optional[str] = None,
        enabled: Optional[bool] = None,
        auto_reply_enabled: Optional[bool] = None,
        keyword_detection_enabled: Optional[bool] = None,
        faq_enabled: Optional[bool] = None,
        llm_enabled: Optional[bool] = None,
        min_members: Optional[int] = None,
        max_members: Optional[int] = None,
        config_id: Optional[int] = None,
        limit: int = 20
    ) -> List[WeChatGroup]:
        """搜索群组"""
        query = self.db.query(WeChatGroup)
        
        # 优先按 config_id 过滤
        if config_id is not None:
            query = query.filter(WeChatGroup.config_id == config_id)
        
        if keyword:
            query = query.filter(
                or_(
                    WeChatGroup.group_name.ilike(f"%{keyword}%"),
                    WeChatGroup.group_owner.ilike(f"%{keyword}%"),
                    WeChatGroup.notice.ilike(f"%{keyword}%")
                )
            )
        
        if enabled is not None:
            query = query.filter(WeChatGroup.status == ("active" if enabled else "inactive"))
        
        if auto_reply_enabled is not None:
            query = query.filter(WeChatGroup.auto_reply_enabled == auto_reply_enabled)
        
        if keyword_detection_enabled is not None:
            query = query.filter(WeChatGroup.keyword_detection_enabled == keyword_detection_enabled)
        
        if faq_enabled is not None:
            query = query.filter(WeChatGroup.faq_enabled == faq_enabled)
        
        if llm_enabled is not None:
            query = query.filter(WeChatGroup.llm_enabled == llm_enabled)
        
        if min_members is not None:
            query = query.filter(WeChatGroup.member_count >= min_members)
        
        if max_members is not None:
            query = query.filter(WeChatGroup.member_count <= max_members)
        
        return query.limit(limit).all()

    def get_by_group_name(self, group_name: str, config_id: Optional[int] = None) -> Optional[WeChatGroup]:
        """根据群组/私聊名称获取群组
        
        Args:
            group_name: 群组/私聊名称
            config_id: 微信配置ID，用于区分不同微信账号的同名群组。如果为None，则只按群名查找（向后兼容）
        """
        query = self.db.query(WeChatGroup).filter(WeChatGroup.group_name == group_name)
        if config_id is not None:
            query = query.filter(WeChatGroup.config_id == config_id)
        return query.first()


class WeChatMessageRepository(BaseRepository[WeChatMessage]):
    """微信消息数据访问层"""
    
    def get_recent_messages(
        self,
        chat_id: Optional[str] = None,
        limit: int = 100
    ) -> List[WeChatMessage]:
        """获取最近消息"""
        query = self.db.query(WeChatMessage)
        
        if chat_id:
            query = query.filter(WeChatMessage.receiver_id == chat_id)
        
        return query.order_by(desc(WeChatMessage.timestamp)).limit(limit).all()
    
    def search_messages(
        self,
        keyword: Optional[str] = None,
        chat_id: Optional[str] = None,
        chat_type: Optional[str] = None,
        message_type: Optional[str] = None,
        direction: Optional[str] = None,
        sender_id: Optional[str] = None,
        group_name: Optional[str] = None,
        group_ids: Optional[List[str]] = None,
        config_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        skip: int = 0,
        limit: int = 100
    ) -> List[WeChatMessage]:
        """搜索消息"""
        query = self.db.query(WeChatMessage)
        
        # 优先按 config_id 过滤
        if config_id is not None:
            query = query.filter(WeChatMessage.config_id == config_id)
        
        if keyword:
            query = query.filter(WeChatMessage.content.ilike(f"%{keyword}%"))
        
        if chat_id:
            query = query.filter(WeChatMessage.receiver_id == chat_id)
        
        if group_ids:
            query = query.filter(WeChatMessage.group_id.in_(group_ids))
        elif group_name:
            # 使用chat_id匹配群组/私聊名称
            query = query.filter(WeChatMessage.group_id.ilike(f"%{group_name}%"))
        
        if chat_type:
            # WeChatMessage doesn't have chat_type field, we need to determine it from group_id
            if chat_type == "group":
                query = query.filter(WeChatMessage.group_id.isnot(None))
            elif chat_type == "friend":
                query = query.filter(WeChatMessage.group_id.is_(None))
        
        if message_type:
            query = query.filter(WeChatMessage.message_type == message_type)

        if direction:
            query = query.filter(WeChatMessage.direction == direction)
        
        if sender_id:
            query = query.filter(WeChatMessage.sender_id == sender_id)
        
        if start_time:
            query = query.filter(WeChatMessage.timestamp >= start_time)
        
        if end_time:
            query = query.filter(WeChatMessage.timestamp <= end_time)
        
        return query.order_by(desc(WeChatMessage.timestamp)).offset(skip).limit(limit).all()
    
    def count_search_messages(
        self,
        keyword: Optional[str] = None,
        chat_id: Optional[str] = None,
        chat_type: Optional[str] = None,
        message_type: Optional[str] = None,
        direction: Optional[str] = None,
        sender_id: Optional[str] = None,
        group_name: Optional[str] = None,
        group_ids: Optional[List[str]] = None,
        config_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> int:
        """统计搜索消息总数"""
        query = self.db.query(WeChatMessage)
        
        # 优先按 config_id 过滤
        if config_id is not None:
            query = query.filter(WeChatMessage.config_id == config_id)
        
        if keyword:
            query = query.filter(WeChatMessage.content.ilike(f"%{keyword}%"))
        
        if chat_id:
            query = query.filter(WeChatMessage.receiver_id == chat_id)
        
        if group_ids:
            query = query.filter(WeChatMessage.group_id.in_(group_ids))
        elif group_name:
            # 使用chat_id匹配群组/私聊名称
            query = query.filter(WeChatMessage.group_id.ilike(f"%{group_name}%"))
        
        if chat_type:
            # WeChatMessage doesn't have chat_type field, we need to determine it from group_id
            if chat_type == "group":
                query = query.filter(WeChatMessage.group_id.isnot(None))
            elif chat_type == "friend":
                query = query.filter(WeChatMessage.group_id.is_(None))
        
        if message_type:
            query = query.filter(WeChatMessage.message_type == message_type)

        if direction:
            query = query.filter(WeChatMessage.direction == direction)
        
        if sender_id:
            query = query.filter(WeChatMessage.sender_id == sender_id)
        
        if start_time:
            query = query.filter(WeChatMessage.timestamp >= start_time)
        
        if end_time:
            query = query.filter(WeChatMessage.timestamp <= end_time)
        
        return query.count()
    
    def get_unprocessed_messages(self) -> List[WeChatMessage]:
        """获取未处理的消息"""
        return self.db.query(WeChatMessage).filter(
            WeChatMessage.processed == False
        ).order_by(WeChatMessage.timestamp).all()
    
    def mark_as_processed(self, message_id: int) -> bool:
        """标记消息为已处理"""
        try:
            message = self.get(message_id)
            if message:
                message.processed = True
                self.db.commit()
                return True
            return False
        except Exception as e:
            api_logger.error(f"标记消息处理状态失败: {e}")
            self.db.rollback()
            return False


class WeChatService:
    """微信业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.group_repo = WeChatGroupRepository(WeChatGroup, db)
        self.message_repo = WeChatMessageRepository(WeChatMessage, db)
        self.config_repo = BaseRepository(WeChatConfig, db)
        self.listener_repo = BaseRepository(WeChatListener, db)
        self.auto_reply_repo = BaseRepository(WeChatAutoReply, db)
        
        # 群组/私聊名称缓存
        self._group_names_cache = None
        self._cache_timestamp = None
        self._cache_ttl = 1200  # 缓存5分钟（300秒）
        
        # 其他服务
        # self.keyword_service = KeywordService(db)
        # self.faq_service = FAQService(db)
        try:
            from services.intelligent_reply_service import IntelligentReplyService
            # 创建智能回复服务实例，它内部会使用全局LLMService
            self.intelligent_reply_service = IntelligentReplyService(db)
        except Exception as e:
            api_logger.warning(f"智能回复服务初始化失败: {e}")
            self.intelligent_reply_service = None
        
        # 消息处理器
        self._message_processors = []
        self._auto_reply_enabled = True
        
        # 创建线程池用于异步处理大模型回复
        self._llm_executor = ThreadPoolExecutor(max_workers=5, thread_name_prefix="LLM-Reply")
        
        # 人工接管状态管理：存储每个群组/私聊的自动回复是否被临时关闭
        # key: chat_id (聊天配置ID或私聊ID), value: bool (True表示被人工接管，自动回复已关闭)
        self._manual_takeover_status: Dict[str, bool] = {}
        
        # 群组消息处理锁：确保同一群组的消息按顺序处理（避免并发处理导致聊天记录不完整）
        # key: chat_id (聊天配置ID或私聊ID), value: threading.Lock
        self._group_locks: Dict[str, threading.Lock] = {}
        self._group_locks_lock = threading.Lock()  # 保护_group_locks字典的锁
        
        # 消息回调：队列与 worker（仅当 wechat.message_callback_url 非空时启动）
        self._callback_queue: deque = deque()
        self._callback_lock = threading.Lock()
        self._callback_condition = threading.Condition(self._callback_lock)
        self._callback_worker_thread: Optional[threading.Thread] = None
        self._callback_worker_stop = False

        # 客户无回复后自动续聊：每聊天一个 threading.Timer（进程内、非持久化）
        self._no_reply_followup_timers: Dict[str, threading.Timer] = {}
        self._no_reply_followup_timers_lock = threading.Lock()
        self._no_reply_followup_sent_count: Dict[str, int] = {}
        
        # 初始化消息处理器
        self._setup_message_processors()
    
    def _check_manual_takeover_command(self, message: MessageCreate) -> bool:
        """检查是否为人工接管命令，如果是则切换状态并返回True"""
        try:
            # 获取系统配置
            system_config = self.get_system_config()
            if not system_config or not system_config.manual_takeover_command:
                return False
            
            takeover_command = system_config.manual_takeover_command.strip()
            if not takeover_command:
                return False
            
            # 检查消息内容是否匹配命令（精确匹配，去除首尾空格）
            message_content = message.content.strip() if message.content else ""
            if message_content != takeover_command:
                return False
            
            # 切换该群组/私聊的自动回复状态
            chat_id = message.chat_id
            current_status = self._manual_takeover_status.get(chat_id, False)
            new_status = not current_status
            
            self._manual_takeover_status[chat_id] = new_status
            
            status_text = "已关闭" if new_status else "已开启"
            api_logger.info(f"人工接管命令触发 - 群组/私聊: {message.chat_name}({chat_id}), 自动回复状态: {status_text}")
            
            # 发送状态切换提示消息（如果配置了提示信息）
            try:
                # 根据新状态选择对应的提示信息
                if new_status:
                    # 关闭状态，使用关闭提示信息
                    tip_message_content = system_config.manual_takeover_close_message
                else:
                    # 开启状态，使用开启提示信息
                    tip_message_content = system_config.manual_takeover_open_message
                
                # 只有当提示信息非空时才发送
                if tip_message_content and tip_message_content.strip():
                    tip_message = MessageSend(
                        chat_id=chat_id,
                        content=tip_message_content.strip(),
                        message_type=MessageType.TEXT
                    )
                    send_result = self.send_message(tip_message)
                    if send_result.success:
                        api_logger.info(f"人工接管状态提示消息发送成功 - 群组/私聊: {message.chat_name}({chat_id}), 状态: {status_text}")
                    else:
                        api_logger.warning(f"人工接管状态提示消息发送失败: {send_result.error}")
                else:
                    api_logger.debug(f"提示信息为空，跳过发送 - 群组/私聊: {message.chat_name}({chat_id}), 状态: {status_text}")
            except Exception as e:
                api_logger.error(f"发送人工接管状态提示消息失败: {e}")
            
            return True
        except Exception as e:
            api_logger.error(f"检查人工接管命令失败: {e}")
            return False
    
    def is_manual_takeover(self, chat_id: str) -> bool:
        """检查指定群组/私聊是否处于人工接管状态"""
        return self._manual_takeover_status.get(chat_id, False)

    def set_manual_takeover(self, chat_id: str, enabled: bool) -> bool:
        """显式设置会话人工接管状态（仅修改内存状态，不发送提示消息）"""
        normalized_chat_id = (chat_id or "").strip()
        if not normalized_chat_id:
            raise ValueError("chat_id 不能为空")
        self._manual_takeover_status[normalized_chat_id] = bool(enabled)
        api_logger.info(
            "显式设置人工接管状态: chat_id=%s, manual_takeover=%s",
            normalized_chat_id,
            bool(enabled),
        )
        return True
    
    def _check_group_should_save(self, chat_id: str, config_id: Optional[int] = None) -> bool:
        """检查指定群组是否应该保存消息（用于图片/文件下载判断）
        
        Args:
            chat_id: 聊天配置ID或名称
            config_id: 微信配置ID，用于区分不同微信账号的同名群组
            
        Returns:
            True 表示应该保存，False 表示不应该保存
        """
        try:
            # 获取群组配置
            group = self.group_repo.get_by_group_name(chat_id, config_id=config_id)
            
            # 如果没有找到群组配置，检查是否处于monitor_all_groups模式
            if not group:
                system_config = self.get_system_config()
                if system_config and system_config.monitor_all_groups:
                    # 使用默认群组配置
                    default_group = self.group_repo.get_by_group_id(DEFAULT_MONITOR_GROUP_ID)
                    if default_group:
                        group = default_group
                    else:
                        # 如果没有默认群组配置，默认返回 True（保持原有行为）
                        api_logger.debug(f"未找到群组 {chat_id} 的配置，且无默认群组配置，默认允许保存")
                        return True
                else:
                    # 不在monitor_all_groups模式，且没有群组配置，默认返回 True（保持原有行为）
                    api_logger.debug(f"未找到群组 {chat_id} 的配置，默认允许保存")
                    return True
            
            # 检查群组消息保存配置
            if not group.message_save_enabled:
                api_logger.debug(f"群组 {group.group_name}({chat_id}) 消息保存功能已禁用")
                return False
            
            if group.message_save_type == "none":
                api_logger.debug(f"群组 {group.group_name}({chat_id}) 消息保存类型为 none")
                return False
            
            # 如果配置了保存，返回 True
            api_logger.debug(f"群组 {group.group_name}({chat_id}) 允许保存消息")
            return True
            
        except Exception as e:
            api_logger.error(f"检查群组 {chat_id} 保存配置时出错: {e}")
            # 出错时默认返回 True，避免影响正常流程
            return True
    
    def _check_group_should_auto_accept_transfer(self, chat_id: str, config_id: Optional[int] = None) -> bool:
        """检查指定群组是否应自动接收转账（从 context_config.auto_accept_transfer 读取）。
        若未找到该群且 monitor_all_groups 为 True，则使用默认群组配置的 auto_accept_transfer。"""
        try:
            group = self.group_repo.get_by_group_name(chat_id, config_id=config_id)
            if not group:
                system_config = self.get_system_config()
                if system_config and system_config.monitor_all_groups:
                    default_group = self.group_repo.get_by_group_id(DEFAULT_MONITOR_GROUP_ID)
                    if default_group:
                        ctx = default_group.context_config or {}
                        return bool(ctx.get('auto_accept_transfer', False))
                return False
            ctx = group.context_config or {}
            return bool(ctx.get('auto_accept_transfer', False))
        except Exception as e:
            api_logger.error(f"检查群组 {chat_id} 自动接收转账配置时出错: {e}")
            return False

    def _check_group_should_auto_grab_red_packet(self, chat_id: str, config_id: Optional[int] = None) -> bool:
        """检查指定群组是否应自动抢红包（从 context_config.auto_grab_red_packet 读取）。
        若未找到该群且 monitor_all_groups 为 True，则使用默认群组配置的 auto_grab_red_packet。"""
        try:
            group = self.group_repo.get_by_group_name(chat_id, config_id=config_id)
            if not group:
                system_config = self.get_system_config()
                if system_config and system_config.monitor_all_groups:
                    default_group = self.group_repo.get_by_group_id(DEFAULT_MONITOR_GROUP_ID)
                    if default_group:
                        ctx = default_group.context_config or {}
                        return bool(ctx.get('auto_grab_red_packet', False))
                return False
            ctx = group.context_config or {}
            return bool(ctx.get('auto_grab_red_packet', False))
        except Exception as e:
            api_logger.error(f"检查群组 {chat_id} 自动抢红包配置时出错: {e}")
            return False
    
    def _setup_message_processors(self):
        """设置消息处理器"""
        # 添加自动回复处理器
        wechat_wrapper.add_message_handler(self._handle_message)
        
        # 设置群组保存检查回调函数
        wechat_wrapper.set_group_save_check_callback(self._check_group_should_save)
        # 设置群组自动接收转账检查回调（从 context_config.auto_accept_transfer 读取）
        wechat_wrapper.set_group_auto_accept_transfer_callback(self._check_group_should_auto_accept_transfer)
        # 设置群组自动抢红包检查回调（从 context_config.auto_grab_red_packet 读取）
        wechat_wrapper.set_group_auto_grab_red_packet_callback(self._check_group_should_auto_grab_red_packet)
        
        api_logger.info("微信消息处理器设置完成")
    
    # 连接管理
    
    def initialize_wechat(self, config: Optional[Dict[str, Any]] = None) -> bool:
        """初始化微信连接"""
        try:
            # 获取配置
            if not config:
                # config = self._get_wechat_config()
                system_config = self.get_system_config()
                if system_config:
                    # 将WeChatSystemConfigModel对象转换为字典
                    config = {
                        'timeout': system_config.timeout,
                        'retry_times': system_config.retry_times,
                        'retry_delay': system_config.retry_delay,
                        'auto_send_delay_min': system_config.auto_send_delay_min,
                        'auto_send_delay_max': system_config.auto_send_delay_max,
                        'auto_accept_friend': system_config.auto_accept_friend,
                        'auto_accept_friend_set_remark': system_config.auto_accept_friend_set_remark,
                        'auto_accept_friend_remark_template': system_config.auto_accept_friend_remark_template,
                        'auto_accept_friend_set_tags': system_config.auto_accept_friend_set_tags,
                        'auto_accept_friend_tags': system_config.auto_accept_friend_tags,
                        'auto_accept_friend_send_messages': system_config.auto_accept_friend_send_messages,
                        'auto_accept_friend_messages': system_config.auto_accept_friend_messages,
                        'auto_join_group': system_config.auto_join_group,
                        'save_images': system_config.save_images,
                        'save_files': system_config.save_files,
                        'extract_text_from_images': system_config.extract_text_from_images,
                        'image_save_path': system_config.image_save_path,
                        'file_save_path': system_config.file_save_path,
                        'monitor_all_groups': system_config.monitor_all_groups,
                        'monitor_excluded_groups': system_config.monitor_excluded_groups,
                        'monitor_muted_groups': system_config.monitor_muted_groups,
                        'monitor_only_groups': system_config.monitor_only_groups,
                        'new_messages_polling_interval': system_config.new_messages_polling_interval,
                        'manual_takeover_command': system_config.manual_takeover_command,
                        'manual_takeover_close_message': system_config.manual_takeover_close_message,
                        'manual_takeover_open_message': system_config.manual_takeover_open_message,
                    }
                else:
                    # 如果没有系统配置，使用默认配置
                    config = WECHAT_SYSTEM_CONFIG_DEFAULTS.copy()
            
            # 更新配置
            wechat_wrapper.update_config(config)
            
            # 初始化连接
            success = wechat_wrapper.initialize()
            
            if success:
                # 调用 get_configs获取当前配置，然后找到昵称和当前登录的微信用户名一样的那个配置，更新它的连接状态，保存数据库
                # 如果没有找到，就把第一个配置的昵称改为当前登录的微信用户名，然后更新它的连接状态，保存数据库
                config_list = self.get_configs()
                active_config_id: Optional[int] = None
                for config in config_list.configs:
                    if config.nickname == wechat_wrapper.current_user:
                        # 需要从数据库获取实际的配置对象来更新
                        db_config = self.config_repo.get(config.id)
                        if db_config:
                            db_config.connection_status = "connected"
                            self.db.commit()
                            active_config_id = db_config.id
                        break
                else:
                    # 如果没有找到匹配的配置，更新第一个配置
                    if config_list.configs:
                        first_config = config_list.configs[0]
                        db_config = self.config_repo.get(first_config.id)
                        if db_config:
                            db_config.nickname = wechat_wrapper.current_user
                            db_config.connection_status = "connected"
                            self.db.commit()
                            active_config_id = db_config.id

                # 设置 wechat_wrapper 的 config_id
                if active_config_id is not None:
                    wechat_wrapper.config_id = active_config_id
                    api_logger.info(f"已设置微信配置ID: {active_config_id}")

                # 同步群组信息
                # self._sync_groups()
                
                # 获取需要监听的群组配置
                enabled_groups = self.group_repo.get_enabled_groups(config_id=active_config_id) if active_config_id is not None else []
                enabled_groups = [group for group in enabled_groups if group.group_id != DEFAULT_MONITOR_GROUP_ID]
                api_logger.info(f"找到 {len(enabled_groups)} 个需要监听的群组")
                
                # 根据monitor_all_groups配置选择监听模式
                # 重新获取系统配置，因为config变量在循环中被重新赋值了
                system_config = self.get_system_config()
                monitor_all_groups = system_config.monitor_all_groups if system_config else False
                monitor_excluded_groups = system_config.monitor_excluded_groups if system_config else []
                monitor_muted_groups = system_config.monitor_muted_groups if system_config else False
                monitor_only_groups = system_config.monitor_only_groups if system_config else None
                
                if monitor_all_groups:
                    # 监听所有群组时使用polling模式
                    api_logger.info("启用监听所有群组模式，使用polling监听方式")
                    api_logger.info(f"monitor_muted_groups: {monitor_muted_groups}")
                    api_logger.info(f"monitor_only_groups: {monitor_only_groups}")
                    wechat_wrapper.start_listening(
                        enabled_groups, 
                        listenMode="chat_and_polling", 
                        excluded_groups=monitor_excluded_groups,
                        monitor_muted_groups=monitor_muted_groups,
                        monitor_only_groups=monitor_only_groups
                    )
                else:
                    # 监听指定群组时使用chat模式
                    api_logger.info("启用指定群组监听模式，使用chat监听方式")
                    if enabled_groups:
                        wechat_wrapper.start_listening(
                            enabled_groups, 
                            listenMode="chat", 
                            excluded_groups=monitor_excluded_groups,
                            monitor_muted_groups=monitor_muted_groups,
                            monitor_only_groups=monitor_only_groups
                        )
                    else:
                        api_logger.warning("没有找到需要监听的群组")
                
                api_logger.info("微信初始化成功")
                # 若配置了消息回调 URL 则启动回调 worker
                self._start_callback_worker()
                try:
                    from services.auto_add_friends_runner import get_auto_add_friends_runner
                    get_auto_add_friends_runner().resume_if_needed()
                except Exception as resume_err:
                    api_logger.warning(f"自动添加好友续跑检查失败: {resume_err}")
                try:
                    from services.drip_broadcast_runner import get_drip_broadcast_runner
                    get_drip_broadcast_runner().resume_if_needed()
                except Exception as resume_err:
                    api_logger.warning(f"滴灌群发续跑检查失败: {resume_err}")
            else:
                api_logger.error("微信初始化失败")
            
            return success
            
        except Exception as e:
            api_logger.error(f"初始化微信失败: {e}")
            return False
    
    def get_wechat_status(self) -> WeChatStatus:
        """获取微信状态"""
        return wechat_wrapper.get_status()
    
    def reconnect_wechat(self) -> bool:
        """重新连接微信"""
        return wechat_wrapper.reconnect()
    
    def disconnect_wechat(self):
        """断开微信连接"""
        # 清理资源
        self.cleanup()
        # 断开微信连接
        wechat_wrapper.disconnect()
    
    def _callback_worker_loop(self):
        """消息回调 worker：等待唤醒后取出一批消息并 POST 到配置的 URL"""
        from database.base import SessionLocal
        batch_max = 100
        api_logger.info("[消息回调] worker 循环已启动")
        while not self._callback_worker_stop:
            try:
                with self._callback_condition:
                    self._callback_condition.wait(timeout=1.0)
                if self._callback_worker_stop:
                    break
                batch = []
                with self._callback_condition:
                    while self._callback_queue and len(batch) < batch_max:
                        batch.append(self._callback_queue.popleft())
                if not batch:
                    continue
                api_logger.info(f"[消息回调] 本批取出 {len(batch)} 条消息，准备发送")
                db = SessionLocal()
                try:
                    url = (get_config_manager(db).get_config("wechat.message_callback_url", "") or "").strip()
                    if not url:
                        api_logger.warning("[消息回调] 配置 URL 为空，本批消息已丢弃")
                        continue
                    payload = []
                    for msg in batch:
                        payload.append({
                            "sender": msg.sender_name or "",
                            "send_time": msg.timestamp.isoformat() if hasattr(msg.timestamp, "isoformat") else str(msg.timestamp),
                            "group_name": msg.chat_name or "",
                            "content": msg.content or "",
                            "message_type": msg.message_type.value if hasattr(msg.message_type, "value") else str(msg.message_type),
                            "is_system": msg.message_type == MessageType.SYSTEM,
                            "chat_type": msg.chat_type.value if hasattr(msg.chat_type, "value") else str(msg.chat_type),
                        })
                    api_logger.info(f"[消息回调] 正在 POST 到 {url[:50]}... 共 {len(payload)} 条")
                    resp = requests.post(url, json={"messages": payload}, timeout=10)
                    api_logger.info(f"[消息回调] 发送完成 status={resp.status_code}")
                except Exception as e:
                    api_logger.warning(f"[消息回调] 发送失败: {e}", exc_info=True)
                finally:
                    db.close()
            except Exception as e:
                api_logger.warning(f"[消息回调] worker 异常: {e}", exc_info=True)
    
    def _start_callback_worker(self):
        """在 message_callback_url 非空时启动回调 worker（若未在运行）"""
        callback_url = (get_config_manager(self.db).get_config("wechat.message_callback_url", "") or "").strip()
        if not callback_url:
            api_logger.info("[消息回调] URL 未配置，不启动 worker")
            return
        with self._callback_condition:
            if self._callback_worker_thread is not None and self._callback_worker_thread.is_alive():
                api_logger.info("[消息回调] worker 已在运行，跳过启动")
                return
            self._callback_worker_stop = False
            self._callback_worker_thread = threading.Thread(
                target=self._callback_worker_loop,
                name="WeChat-Callback-Worker",
                daemon=True,
            )
            self._callback_worker_thread.start()
            api_logger.info(f"[消息回调] worker 已启动，回调地址: {callback_url[:50]}...")
    
    def _stop_callback_worker(self):
        """停止消息回调 worker"""
        self._callback_worker_stop = True
        with self._callback_condition:
            self._callback_condition.notify_all()
        if self._callback_worker_thread and self._callback_worker_thread.is_alive():
            self._callback_worker_thread.join(timeout=5.0)
            self._callback_worker_thread = None
        api_logger.info("消息回调 worker 已停止")
    
    def cleanup(self):
        """清理资源"""
        try:
            self._stop_callback_worker()
        except Exception as e:
            api_logger.debug(f"停止消息回调 worker 时异常: {e}")
        try:
            # 关闭线程池
            if hasattr(self, '_llm_executor') and self._llm_executor:
                api_logger.info("正在关闭LLM处理线程池...")
                self._llm_executor.shutdown(wait=True)
                api_logger.info("LLM处理线程池已关闭")
        except Exception as e:
            api_logger.error(f"清理资源失败: {e}")
    
    def _get_wechat_config(self) -> Dict[str, Any]:
        """获取微信配置"""
        config_records = self.config_repo.get_multi()
        if config_records:
            config_record = config_records[0]
            return {
                'timeout': config_record.timeout,
                'retry_times': config_record.retry_times,
                'retry_delay': config_record.retry_delay,
                'auto_accept_friend': config_record.auto_accept_friend,
                'auto_join_group': config_record.auto_join_group,
                'save_images': config_record.save_images,
                'save_files': config_record.save_files,
                'image_save_path': config_record.image_save_path,
                'file_save_path': config_record.file_save_path,
                'monitor_all_groups': config_record.monitor_all_groups,
                'monitor_excluded_groups': config_record.monitor_excluded_groups,
            }
        else:
            # 返回默认配置
            return WECHAT_SYSTEM_CONFIG_DEFAULTS.copy()
    
    # 聊天配置管理

    def _should_manage_wechat_listener(self, group: WeChatGroup) -> bool:
        """仅个人微信（personal）的群组需要 wxauto 监听；闲鱼、企业微信等只写库不监听。"""
        config = self.config_repo.get(group.config_id)
        if not config:
            return False
        return getattr(config, "account_type", None) == "personal"

    def create_group(self, group_data: GroupCreate) -> WeChatGroup:
        """创建群组"""
        # 检查群组是否已存在
        existing = self.group_repo.get_by_group_id(group_data.group_id)
        if existing:
            raise ValueError(f"群组已存在: {group_data.group_id}")
        
        group_dict = group_data.dict()
        group = self.group_repo.create(group_dict)
        
        # 仅个人微信的群组需要添加监听器；闲鱼、企业微信等只写库不监听
        if group.status == "active" and group.group_id != DEFAULT_MONITOR_GROUP_ID and self._should_manage_wechat_listener(group):
            try:
                success = wechat_wrapper.add_group_listener(group)
                if success:
                    api_logger.info(f"为新建群组 {group.group_name} 添加监听器成功")
                else:
                    api_logger.warning(f"为新建群组 {group.group_name} 添加监听器失败")
            except Exception as e:
                api_logger.error(f"为新建群组 {group.group_name} 添加监听器时发生错误: {e}")
        
        api_logger.info(f"创建群组: {group.group_name}")
        return group
    
    def get_group(self, group_id: int) -> Optional[WeChatGroup]:
        """获取群组详情"""
        return self.group_repo.get(group_id)
    
    def get_group_by_wechat_id(self, group_id: str) -> Optional[WeChatGroup]:
        """根据微信聊天配置ID获取群组"""
        return self.group_repo.get_by_group_id(group_id)
    
    def update_group(self, group_id: int, group_data: GroupUpdate) -> Optional[WeChatGroup]:
        """更新群组"""
        group = self.group_repo.get(group_id)
        if not group:
            return None

        # 记录更新前的状态，用于判断是否需要调整监听器
        old_status = group.status

        update_data = group_data.dict(exclude_unset=True)

        # 校验 config_id 是否存在
        if "config_id" in update_data and update_data["config_id"] is not None:
            new_config = self.config_repo.get(update_data["config_id"])
            if not new_config:
                raise ValueError("目标配置不存在")

        # 校验 context_config.llm_config_id 存在（若提供）；不校验 enabled/status
        if "context_config" in update_data and update_data["context_config"] is not None:
            llm_config_id = update_data["context_config"].get("llm_config_id")
            if llm_config_id is not None and llm_config_id != 0:
                llm_config = self.db.query(LLMConfig).filter(LLMConfig.id == llm_config_id).first()
                if not llm_config:
                    raise ValueError("所选大模型配置不存在")

        # 处理 group_id 变更的约束
        if "group_id" in update_data and update_data["group_id"] is not None:
            new_group_id = update_data["group_id"].strip()
            if new_group_id != group.group_id:
                # 确保新 group_id 未被占用
                existed = self.group_repo.get_by_group_id(new_group_id)
                if existed and existed.id != group.id:
                    raise ValueError("目标聊天配置ID已存在")

                # 当存在成员或消息时，不允许直接修改以避免外键约束冲突
                members_count = self.db.query(WeChatGroupMember).filter(WeChatGroupMember.group_id == group.group_id).count()
                messages_count = self.db.query(WeChatMessage).filter(WeChatMessage.group_id == group.group_id).count()
                if members_count > 0 or messages_count > 0:
                    raise ValueError("该群已有成员或消息，暂不支持修改聊天配置ID")

        updated_group = self.group_repo.update(group, update_data)

        # 检查状态是否发生变化，并相应调整监听器（仅个人微信群组）
        new_status = updated_group.status
        if old_status != new_status and self._should_manage_wechat_listener(updated_group):
            try:
                if new_status == "active" and old_status != "active":
                    # 状态变为active，添加监听器
                    success = wechat_wrapper.add_group_listener(updated_group)
                    if success:
                        api_logger.info(f"群组 {updated_group.group_name} 状态变为active，添加监听器成功")
                    else:
                        api_logger.warning(f"群组 {updated_group.group_name} 状态变为active，添加监听器失败")
                elif old_status == "active" and new_status != "active":
                    # 状态从active变为其他，移除监听器
                    success = wechat_wrapper.remove_group_listener(updated_group)
                    if success:
                        api_logger.info(f"群组 {updated_group.group_name} 状态变为{new_status}，移除监听器成功")
                    else:
                        api_logger.warning(f"群组 {updated_group.group_name} 状态变为{new_status}，移除监听器失败")
            except Exception as e:
                api_logger.error(f"更新群组 {updated_group.group_name} 监听器时发生错误: {e}")

        api_logger.info(f"更新群组: {updated_group.group_name}")
        return updated_group
    
    def delete_group(self, group_id: int) -> bool:
        """删除群组"""
        group = self.group_repo.get(group_id)
        if not group:
            return False
        
        # 记录群组信息用于日志
        group_name = group.group_name
        
        # 仅个人微信的群组需要先移除监听器
        if group.status == "active" and self._should_manage_wechat_listener(group):
            try:
                success = wechat_wrapper.remove_group_listener(group)
                if success:
                    api_logger.info(f"删除群组前，移除监听器成功: {group_name}")
                else:
                    api_logger.warning(f"删除群组前，移除监听器失败: {group_name}")
            except Exception as e:
                api_logger.error(f"删除群组前，移除监听器时发生错误: {group_name}, {e}")
        
        # 使用Repository的delete方法真正删除群组
        # 由于模型关系中设置了cascade="all, delete-orphan"
        # 删除群组时会自动删除相关的成员和消息记录
        deleted_group = self.group_repo.delete(group_id)
        
        if deleted_group:
            api_logger.info(f"删除群组: {group_name} (ID: {group_id})")
            return True
        else:
            api_logger.error(f"删除群组失败: {group_name} (ID: {group_id})")
            return False
    
    def get_groups(
        self,
        skip: int = 0,
        limit: int = 100,
        enabled: Optional[bool] = None,
        config_id: Optional[int] = None,
        group_name: Optional[str] = None,
    ) -> Tuple[List[WeChatGroup], int]:
        """获取群组列表"""
        # 如果需要按名称模糊查询，或需要更灵活的组合过滤，则使用自定义查询
        if group_name is not None and group_name.strip():
            query = self.db.query(WeChatGroup)
            if enabled is not None:
                query = query.filter(WeChatGroup.status == ("active" if enabled else "inactive"))
            if config_id is not None:
                query = query.filter(WeChatGroup.config_id == config_id)
            # 名称模糊匹配
            like_term = f"%{group_name.strip()}%"
            query = query.filter(WeChatGroup.group_name.ilike(like_term))
            total = query.count()
            groups = query.offset(skip).limit(limit).all()
            return groups, total

        # 否则走常规精确过滤路径
        filters: Dict[str, Any] = {}
        if enabled is not None:
            # WeChatGroup 模型中没有 enabled 字段，使用 status 字段进行过滤
            filters["status"] = "active" if enabled else "inactive"
        if config_id is not None:
            filters["config_id"] = config_id

        groups = self.group_repo.get_multi(
            skip=skip,
            limit=limit,
            filters=filters
        )
        total = self.group_repo.count(filters=filters)

        return groups, total
    
    def get_all_group_names_from_wechat(self) -> List[str]:
        """从微信获取所有群组/私聊名称（带缓存）"""
        # 检查缓存是否有效
        if (self._group_names_cache is not None and 
            self._cache_timestamp is not None and 
            time.time() - self._cache_timestamp < self._cache_ttl):
            api_logger.info(f"从缓存返回群组/私聊名称，共 {len(self._group_names_cache)} 个")
            return self._group_names_cache
        
        try:
            api_logger.info("开始从微信获取群组/私聊名称...")
            # 调用wechat_wrapper的get_group_names方法获取所有群组/私聊名称
            group_names = wechat_wrapper.get_group_names()
            
            # 更新缓存
            self._group_names_cache = group_names
            self._cache_timestamp = time.time()
            
            api_logger.info(f"成功获取群组/私聊名称并缓存，共 {len(group_names)} 个")
            return group_names
        except Exception as e:
            api_logger.error(f"从微信获取群组/私聊名称失败: {e}")
            return []
    
    def clear_group_names_cache(self):
        """清除群组/私聊名称缓存"""
        self._group_names_cache = None
        self._cache_timestamp = None
        api_logger.info("群组/私聊名称缓存已清除")

    def _assert_wechat_ui_matches_config(self, config_id: int) -> None:
        """会话列表 UI 仅单实例：须与当前已连接的配置一致。"""
        if not wechat_wrapper._check_ready():
            raise ValueError("微信未连接，请先连接微信")
        wid = getattr(wechat_wrapper, "config_id", None)
        if wid is not None and wid != config_id:
            raise ValueError("当前已连接微信与所选配置不一致，请先连接对应微信配置")

    def _get_personal_config_or_raise(self, config_id: int):
        cfg = self.config_repo.get(config_id)
        if not cfg:
            raise ValueError("微信配置不存在")
        if getattr(cfg, "account_type", None) != "personal":
            raise ValueError("会话目录同步仅支持个人微信配置")
        return cfg

    def _catalog_dict_to_model(self, cat: Dict[str, Any]) -> ChatSessionCatalog:
        sessions: List[ChatSessionEntry] = []
        for s in cat.get("sessions") or []:
            if isinstance(s, dict):
                sessions.append(ChatSessionEntry(**s))
        sm = cat.get("sync_meta") or {}
        if not isinstance(sm, dict):
            sm = {}
        tr_raw = cat.get("tag_registry")
        if isinstance(tr_raw, list):
            tag_registry = [str(t).strip() for t in tr_raw if str(t).strip()]
        else:
            tag_registry = []
        return ChatSessionCatalog(
            version=int(cat.get("version") or 1),
            updated_at=cat.get("updated_at"),
            sessions=sessions,
            sync_meta=ChatSessionSyncMeta(**sm),
            tag_registry=tag_registry,
        )

    def get_chat_session_catalog(self, config_id: int) -> ChatSessionCatalog:
        cfg = self.config_repo.get(config_id)
        if not cfg:
            raise ValueError("微信配置不存在")
        cat = parse_catalog_from_stats(cfg.stats)
        return self._catalog_dict_to_model(cat)

    def sync_chat_session_catalog(
        self, config_id: int, body: ChatSessionCatalogSyncRequest
    ) -> ChatSessionCatalogSyncResponse:
        cfg = self._get_personal_config_or_raise(config_id)
        self._assert_wechat_ui_matches_config(config_id)

        cat_dict = parse_catalog_from_stats(cfg.stats)
        old_sessions = catalog_sessions_as_dicts(cat_dict)
        sync_meta = dict(cat_dict.get("sync_meta") or {})

        max_items = body.max_items
        max_rounds = body.max_scroll_rounds
        source_tag = "wxauto4" if wechat_wrapper._is_wxauto4() else "wxauto3"

        if body.source == "contacts":
            names, partial = wechat_wrapper.collect_contact_display_names(
                max_items, max_rounds
            )
            merged, appended = merge_contacts_append(
                old_sessions, names, source=source_tag
            )
            sync_meta["last_contacts_sync_at"] = utc_iso_now()
            msg = None
            if partial:
                msg = "已达到采集上限或滚动结束，通讯录可能未完全采集"
            elif appended == 0 and not names:
                msg = "未从通讯录采集到联系人，请确认微信已打开通讯录页且好友列表可见"
            elif appended == 0:
                msg = "通讯录中的联系人均已在目录中，未追加新条目"
            else:
                msg = f"已从通讯录追加 {appended} 个联系人到目录末尾"
        elif body.mode == "full":
            new_list, partial = wechat_wrapper.collect_chat_sessions_full(max_items, max_rounds)
            merged = merge_full_replace(new_list, old_sessions)
            sync_meta["last_full_sync_at"] = utc_iso_now()
            msg = "已达到采集上限，目录可能不完整" if partial else None
        else:
            known_sigs = catalog_old_sig_set(old_sessions)
            head, matched, partial_wr = wechat_wrapper.collect_chat_sessions_incremental(
                known_sigs if known_sigs else None,
                max_items,
                max_rounds,
            )
            if matched is not None:
                merged = merge_incremental(head, matched, old_sessions)
                partial = False
            else:
                merged = merge_partial_prepend(head, old_sessions)
                partial = bool(partial_wr or bool(known_sigs))
            sync_meta["last_incremental_at"] = utc_iso_now()
            msg = (
                "未遇到整屏均为缓存会话（或已滚至列表底部），已将本次采集与旧目录合并；"
                "若列表不完整请使用全量同步。"
                if partial
                else None
            )

        if body.source != "contacts":
            sync_meta["anchor_sig"] = merged[0]["sig"] if merged else None
        out_dict = build_catalog_dict(merged, sync_meta=sync_meta, version=int(cat_dict.get("version") or 1))
        tr_prev = cat_dict.get("tag_registry")
        out_dict["tag_registry"] = list(tr_prev) if isinstance(tr_prev, list) else []

        stats = copy.deepcopy(cfg.stats) if cfg.stats else {}
        if not isinstance(stats, dict):
            stats = {}
        stats[CHAT_SESSION_CATALOG_KEY] = out_dict
        cfg.stats = stats
        self.db.commit()

        catalog = self._catalog_dict_to_model(out_dict)
        return ChatSessionCatalogSyncResponse(
            catalog=catalog,
            partial=partial,
            message=msg,
        )

    def patch_chat_session_catalog_tags(
        self, config_id: int, body: ChatSessionCatalogPatchRequest
    ) -> ChatSessionCatalog:
        cfg = self.config_repo.get(config_id)
        if not cfg:
            raise ValueError("微信配置不存在")
        cat_dict = parse_catalog_from_stats(cfg.stats)
        sessions = catalog_sessions_as_dicts(cat_dict)

        if body.delete_ids:
            delete_set = {str(i) for i in body.delete_ids if i}
            sessions, _deleted = remove_sessions_by_ids(sessions, delete_set)

        id_to_tags = {item.id: list(item.tags or []) for item in body.sessions}
        for s in sessions:
            sid = s.get("id")
            if sid is not None and str(sid) in id_to_tags:
                s["tags"] = list(id_to_tags[str(sid)])
        cat_dict["sessions"] = sort_sessions_time_last(sessions)
        if body.tag_registry is not None:
            cat_dict["tag_registry"] = [str(t).strip() for t in body.tag_registry if str(t).strip()]
        cat_dict["updated_at"] = utc_iso_now()

        stats = copy.deepcopy(cfg.stats) if cfg.stats else {}
        if not isinstance(stats, dict):
            stats = {}
        stats[CHAT_SESSION_CATALOG_KEY] = cat_dict
        cfg.stats = stats
        self.db.commit()
        return self._catalog_dict_to_model(cat_dict)

    def sync_friend_tags_to_catalog(
        self,
        config_id: int,
        display_name: str,
        add_tag: Optional[str],
        remove_tags: Optional[List[str]],
    ) -> Dict[str, Any]:
        """个人微信设置标签成功后，同步 chat_session_catalog 中对应好友的 tags。"""
        try:
            cfg = self._get_personal_config_or_raise(config_id)
            cat_dict = parse_catalog_from_stats(cfg.stats)
            updated, meta = upsert_friend_tags_in_catalog(
                cat_dict,
                display_name,
                add_tag,
                remove_tags,
            )
            stats = copy.deepcopy(cfg.stats) if cfg.stats else {}
            if not isinstance(stats, dict):
                stats = {}
            stats[CHAT_SESSION_CATALOG_KEY] = updated
            cfg.stats = stats
            self.db.commit()
            return {"success": True, **meta}
        except Exception as e:
            api_logger.warning(
                f"sync_friend_tags_to_catalog failed config_id={config_id} "
                f"display_name={display_name!r}: {e}"
            )
            self.db.rollback()
            return {"success": False, "message": str(e)}

    def validate_chat_session_catalog_sync_request(self, config_id: int) -> None:
        """同步前校验：个人微信配置存在、且与当前已连接微信一致（供 HTTP 层在排队后台任务前调用）。"""
        self._get_personal_config_or_raise(config_id)
        self._assert_wechat_ui_matches_config(config_id)
    
    def _sync_groups(self):
        """同步群组信息"""
        try:
            # 从微信获取群组列表
            wx_groups = wechat_wrapper.get_groups()
            
            for wx_group in wx_groups:
                # 检查群组是否已存在
                existing = self.group_repo.get_by_group_id(wx_group.group_id)
                
                if existing:
                    # 更新群组信息
                    existing.group_name = wx_group.group_name
                    existing.member_count = wx_group.member_count
                    existing.last_message_time = utc_now()
                else:
                    # 创建新群组
                    group_data = GroupCreate(
                        group_id=wx_group.group_id,
                        group_name=wx_group.group_name,
                        member_count=wx_group.member_count,
                    )
                    self.create_group(group_data)
            
            self.db.commit()
            api_logger.info(f"同步群组信息完成，共 {len(wx_groups)} 个群组")
            
        except Exception as e:
            api_logger.error(f"同步群组信息失败: {e}")
            self.db.rollback()
    
    def sync_group_members(self, group_id: str) -> bool:
        """同步群成员"""
        try:
            group = self.group_repo.get_by_group_id(group_id)
            if not group:
                api_logger.error(f"群组不存在: {group_id}")
                return False
            
            # 从微信获取群成员
            wx_members = wechat_wrapper.get_group_members(group_id)
            
            # 清除现有成员
            self.db.query(WeChatGroupMember).filter(
                WeChatGroupMember.group_id == group.id
            ).delete()
            
            # 添加新成员
            for wx_member in wx_members:
                member = WeChatGroupMember(
                    group_id=group.id,
                    member_id=wx_member.member_id,
                    member_name=wx_member.member_name,
                    nickname=wx_member.nickname,
                    avatar_url=wx_member.avatar_url,
                    role=wx_member.role.value,
                    join_time=wx_member.join_time,
                    is_active=wx_member.is_active
                )
                self.db.add(member)
            
            # 更新群组成员数量
            group.member_count = len(wx_members)
            
            self.db.commit()
            api_logger.info(f"同步群成员完成，群组: {group.group_name}，成员: {len(wx_members)}")
            return True
            
        except Exception as e:
            api_logger.error(f"同步群成员失败: {e}")
            self.db.rollback()
            return False
    
    # 消息管理
    
    def send_message(self, message: MessageSend) -> MessageSendResult:
        """发送消息"""
        return wechat_wrapper.send_message(message)

    def send_favorite_content(
        self, item_name: str, recipient: Optional[str] = None
    ) -> Dict[str, Any]:
        """从微信收藏发送指定条目到联系人（仅个人微信 3.9）。"""
        return wechat_wrapper.send_favorite_content(item_name, recipient)

    def set_friend_remark_and_tags(
        self,
        recipient: str,
        remark: Optional[str] = None,
        tags: Optional[str] = None,
        remove_tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """为好友设置备注和/或标签（仅个人微信 3.9）。"""
        return wechat_wrapper.set_friend_remark_and_tags(
            recipient, remark, tags, remove_tags=remove_tags
        )
    
    def remove_group_members(self, remove_request: GroupMemberRemove) -> GroupMemberRemoveResult:
        """移除群成员"""
        return wechat_wrapper.remove_group_members(remove_request)
    
    def send_batch_messages(self, batch: MessageBatch) -> List[MessageSendResult]:
        """批量发送消息"""
        return wechat_wrapper.send_batch_messages(batch.messages, batch.delay)
    
    def save_message(self, message: MessageCreate) -> WeChatMessage:
        """保存消息到数据库"""
        try:
            # 获取群组信息
            group = None
            if message.chat_type == ChatType.GROUP:
                # 使用 config_id 和 group_name 查找群组
                group = self.group_repo.get_by_group_name(message.chat_id, config_id=message.config_id)
            
            # 优先使用 message.config_id，如果没有则从 group 获取
            config_id = message.config_id if message.config_id is not None else (group.config_id if group else None)
            
            message_data = {
                'content': message.content,
                'message_type': message.message_type.value,
                'receiver_id': message.chat_id,  # 使用chat_id作为receiver_id
                'sender_id': message.sender_id,
                'sender_name': message.sender_name,
                'direction': message.direction.value,
                'group_id': message.chat_id, # group.id if group else None,
                'timestamp': message.timestamp,
                'config_id': config_id,  # 使用 message.config_id 或从 group 获取
                'message_id': f"{message.chat_id}_{int(message.timestamp.timestamp())}",  # 生成消息ID
                'status': 'received',
                'processed': False,
                'auto_reply': False
            }
            
            saved_message = self.message_repo.create(message_data)
            
            # 更新群组消息统计
            if group:
                group.message_count += 1
                group.last_message_time = utc_now()
                self.db.commit()
            
            return saved_message
            
        except Exception as e:
            api_logger.error(f"保存消息失败: {e}")
            self.db.rollback()
            raise
    
    def get_messages(
        self,
        chat_id: Optional[str] = None,
        config_id: Optional[int] = None,
        message_type: Optional[str] = None,
        direction: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        skip: int = 0,
        limit: int = 100
    ) -> Tuple[List[WeChatMessage], int]:
        """获取消息列表"""
        messages = self.message_repo.search_messages(
            chat_id=chat_id,
            config_id=config_id,
            message_type=message_type,
            direction=direction,
            start_time=start_time,
            end_time=end_time,
            skip=skip,
            limit=limit
        )
        total = self.message_repo.count_search_messages(
            chat_id=chat_id,
            config_id=config_id,
            message_type=message_type,
            direction=direction,
            start_time=start_time,
            end_time=end_time
        )
        
        return messages, total
    
    def search_messages(self, search_request: MessageSearch) -> Tuple[List[WeChatMessage], int]:
        """搜索消息"""
        messages = self.message_repo.search_messages(
            keyword=search_request.keyword,
            chat_id=search_request.chat_id,
            chat_type=search_request.chat_type.value if search_request.chat_type else None,
            message_type=search_request.message_type.value if search_request.message_type else None,
            direction=search_request.direction.value if search_request.direction else None,
            sender_id=search_request.sender_id,
            group_name=search_request.group_name,
            config_id=search_request.config_id,
            start_time=search_request.start_time,
            end_time=search_request.end_time,
            skip=search_request.skip,
            limit=search_request.limit
        )
        
        total = self.message_repo.count_search_messages(
            keyword=search_request.keyword,
            chat_id=search_request.chat_id,
            chat_type=search_request.chat_type.value if search_request.chat_type else None,
            message_type=search_request.message_type.value if search_request.message_type else None,
            direction=search_request.direction.value if search_request.direction else None,
            sender_id=search_request.sender_id,
            group_name=search_request.group_name,
            config_id=search_request.config_id,
            start_time=search_request.start_time,
            end_time=search_request.end_time
        )
        
        return messages, total

    def export_messages_to_excel(self, search_request: MessageSearch, export_max_rows: int = 10000) -> bytes:
        """按筛选条件导出消息到Excel"""
        try:
            request_params = search_request.copy(deep=True)
            request_params.skip = 0
            request_params.limit = export_max_rows + 1

            messages, _ = self.search_messages(request_params)
            if len(messages) > export_max_rows:
                raise ValueError(f"导出记录超过{export_max_rows}条，请缩小筛选范围")

            export_data: List[Dict[str, Any]] = []
            for msg in messages:
                direction_value = msg.direction.value if hasattr(msg.direction, "value") else msg.direction
                chat_type = "group" if msg.group_id else "friend"
                chat_name = ""
                if msg.group_id and getattr(msg, "group", None):
                    chat_name = self._safe_str(msg.group.group_name)
                elif not msg.group_id:
                    # 私聊场景下，优先展示对端名称
                    if direction_value == "incoming":
                        chat_name = self._safe_str(msg.sender_name)
                    else:
                        chat_name = self._safe_str(msg.receiver_id)

                export_data.append({
                    "消息ID": msg.id,
                    "时间": format_local_datetime(msg.timestamp),
                    "聊天类型": chat_type,
                    "聊天配置ID": self._safe_str(msg.group_id or msg.receiver_id),
                    "聊天名称": chat_name,
                    "配置ID": msg.config_id if msg.config_id is not None else "",
                    "发送者ID": self._safe_str(msg.sender_id),
                    "发送者名称": self._safe_str(msg.sender_name),
                    "接收者ID": self._safe_str(msg.receiver_id),
                    "接收者名称": self._safe_str(msg.group.group_name) if msg.group_id and getattr(msg, "group", None) else self._safe_str(msg.receiver_id),
                    "消息类型": self._safe_str(msg.message_type),
                    "方向": self._safe_str(direction_value),
                    "状态": self._safe_str(msg.status),
                    "已处理": "是" if msg.processed else "否",
                    "消息内容": self._safe_str(msg.content),
                    "创建时间": msg.created_at.strftime("%Y-%m-%d %H:%M:%S") if msg.created_at else "",
                    "更新时间": msg.updated_at.strftime("%Y-%m-%d %H:%M:%S") if msg.updated_at else "",
                })

            excel_handler = ExcelHandler()
            return excel_handler.create_excel_file(export_data, "聊天消息导出.xlsx")
        except Exception as e:
            api_logger.error(f"导出聊天消息失败: {e}")
            raise
    
    def delete_message(self, message_id: int) -> bool:
        """删除消息"""
        try:
            # 检查消息是否存在
            message = self.message_repo.get(message_id)
            if not message:
                api_logger.warning(f"消息不存在: {message_id}")
                return False
            
            # 记录消息信息用于日志
            message_info = f"ID:{message.id}, 内容:{message.content[:50]}..., 发送者:{message.sender_name}"
            
            # 删除消息
            deleted_message = self.message_repo.delete(message_id)
            
            if deleted_message:
                api_logger.info(f"删除消息成功: {message_info}")
                return True
            else:
                api_logger.error(f"删除消息失败: {message_info}")
                return False
                
        except Exception as e:
            api_logger.error(f"删除消息时发生错误: {e}")
            return False
    
    def delete_messages(self, message_ids: List[int]) -> Dict[str, Any]:
        """批量删除消息"""
        try:
            if not message_ids:
                return {
                    "success": False,
                    "message": "消息ID列表为空",
                    "deleted_count": 0,
                    "failed_count": 0,
                    "failed_ids": []
                }
            
            deleted_count = 0
            failed_count = 0
            failed_ids = []
            
            # 批量查询消息
            messages = self.message_repo.db.query(WeChatMessage).filter(
                WeChatMessage.id.in_(message_ids)
            ).all()
            
            existing_ids = {msg.id for msg in messages}
            not_found_ids = [msg_id for msg_id in message_ids if msg_id not in existing_ids]
            
            if not_found_ids:
                api_logger.warning(f"部分消息不存在: {not_found_ids}")
                failed_count += len(not_found_ids)
                failed_ids.extend(not_found_ids)
            
            # 批量删除存在的消息
            if messages:
                try:
                    for message in messages:
                        self.message_repo.db.delete(message)
                    
                    self.message_repo.db.commit()
                    deleted_count = len(messages)
                    api_logger.info(f"批量删除消息成功: 成功删除 {deleted_count} 条消息")
                except Exception as e:
                    self.message_repo.db.rollback()
                    api_logger.error(f"批量删除消息时发生错误: {e}")
                    # 如果批量删除失败，尝试逐个删除
                    for message in messages:
                        try:
                            self.message_repo.db.delete(message)
                            self.message_repo.db.commit()
                            deleted_count += 1
                        except Exception as e2:
                            self.message_repo.db.rollback()
                            failed_count += 1
                            failed_ids.append(message.id)
                            api_logger.error(f"删除消息失败 (ID: {message.id}): {e2}")
            
            return {
                "success": deleted_count > 0,
                "message": f"批量删除完成: 成功删除 {deleted_count} 条，失败 {failed_count} 条",
                "deleted_count": deleted_count,
                "failed_count": failed_count,
                "failed_ids": failed_ids
            }
                
        except Exception as e:
            api_logger.error(f"批量删除消息时发生错误: {e}")
            self.message_repo.db.rollback()
            return {
                "success": False,
                "message": f"批量删除消息失败: {str(e)}",
                "deleted_count": 0,
                "failed_count": len(message_ids),
                "failed_ids": message_ids
            }
    
    async def _handle_message(self, message: MessageCreate):
        """处理接收到的消息"""
        try:
            # 消息回调：若配置了 URL 则入队并唤醒 worker（不阻塞，使用独立 session 保证多线程安全）
            try:
                from database.base import SessionLocal
                _db = SessionLocal()
                try:
                    callback_url = (get_config_manager(_db).get_config("wechat.message_callback_url", "") or "").strip()
                    if callback_url:
                        with self._callback_condition:
                            self._callback_queue.append(message)
                            self._callback_condition.notify()
                            api_logger.info(
                                f"[消息回调] 已入队 chat={message.chat_name} sender={message.sender_name or ''} type={message.message_type.value if hasattr(message.message_type, 'value') else message.message_type} 队列长度={len(self._callback_queue)}"
                            )
                finally:
                    _db.close()
            except Exception as e:
                api_logger.warning(f"[消息回调] 入队失败: {e}", exc_info=True)
            
            # 检查服务器授权状态（如果是服务器授权模式）
            from core.license_guard import require_inbound_capability
            if not require_inbound_capability(
                f"wechat._handle_message:{message.chat_name}({message.chat_id})"
            ):
                return
            
            # 调试日志：显示当前注册的处理器数量
            handler_count = len(wechat_wrapper._message_handlers)
            api_logger.info(f"处理消息，当前注册的处理器数量: {handler_count}")
            
            # 保存消息到数据库 暂时关闭，这里只有大模型需要用
            # saved_message = self.save_message(message)
            # 保存消息到数据库
            try:
                # 获取群组信息，使用 config_id 和 group_name 查找
                group = self.group_repo.get_by_group_name(message.chat_id, config_id=message.config_id)
                api_logger.info(f"处理消息， 获取群组信息: {group} {message.content}")
                
                # 如果没有找到群组配置且处于monitor_all_groups模式，使用默认群组
                if not group:
                    system_config = self.get_system_config()
                    if system_config and system_config.monitor_all_groups:
                        default_group = self.group_repo.get_by_group_id(DEFAULT_MONITOR_GROUP_ID)
                        if default_group:
                            # 创建新的群组对象，复制默认群组配置，并设置当前群组的 id 和 name
                            group = WeChatGroup()
                            # 复制所有列属性（除了主键 id）
                            for column in WeChatGroup.__table__.columns:
                                if column.name != 'id':  # 跳过主键
                                    value = getattr(default_group, column.name)
                                    # 对于 JSON 类型和复杂对象，使用深拷贝
                                    if isinstance(value, (dict, list)):
                                        setattr(group, column.name, copy.deepcopy(value))
                                    else:
                                        setattr(group, column.name, value)
                            # 设置当前群组的 id 和 name
                            group.config_id = message.config_id
                            group.group_id = message.chat_id
                            group.group_name = message.chat_name
                            api_logger.info(f"使用默认群组配置 {DEFAULT_MONITOR_GROUP_ID} 的副本，并设置为群组 {message.chat_id}({message.chat_name}) 处理消息")
                        else:
                            api_logger.warning(f"未找到默认群组配置，无法保存消息: {message.chat_id}")
                    else:
                        api_logger.warning(f"未找到群组信息，无法保存消息: {message.chat_id}")
                
                if group:
                    message_save_service.save_message(group, message)
                    
                    # 转发消息（如果启用）
                    try:
                        from services.message_forward_service import message_forward_service
                        message_forward_service.forward_message(group, message)
                    except Exception as forward_e:
                        api_logger.error(f"转发消息失败: {forward_e}")
            except Exception as save_e:
                api_logger.error(f"保存消息失败: {save_e}")
            
            # 检查是否为系统消息
            if (message.direction == MessageDirection.INCOMING and 
                message.sender_id == "system"):
                await self._process_system_message(message)
            
            # 检查是否为人工接管命令（优先处理）
            elif (message.direction == MessageDirection.INCOMING and 
                  message.message_type == MessageType.TEXT and
                  message.sender_id == "self"):
                if self._check_manual_takeover_command(message):
                    # 如果是人工接管命令，不进行自动回复
                    return
            
            # 检查是否需要自动回复
            elif (message.direction == MessageDirection.INCOMING and 
                (message.message_type == MessageType.TEXT or message.message_type == MessageType.UNKNOWN or message.message_type == MessageType.IMAGE or message.message_type == MessageType.VOICE or message.message_type == MessageType.TRANSFER) and
                self._auto_reply_enabled and
                message.sender_id not in ("base", "system") and
                not (
                    message.sender_id == "self"
                    and message.message_type != MessageType.TRANSFER
                )):
                # 客户有新消息：取消该聊天的「无回复续聊」计时
                self._cancel_no_reply_followup_timer(message.chat_id)
                # 检查是否处于人工接管状态
                if self.is_manual_takeover(message.chat_id):
                    api_logger.info(f"群组/私聊 {message.chat_name}({message.chat_id}) 处于人工接管状态，跳过自动回复")
                    return
                await self._process_auto_reply(message)
            
            # 标记为已处理 暂时关闭，这里只有大模型需要用
            # self.message_repo.mark_as_processed(saved_message.id)
            
        except Exception as e:
            api_logger.error(f"处理消息失败: {e}")
    
    def _get_group_config(
        self, group_id: str, config_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """获取群组配置。

        当传入 ``config_id`` 时，仅在该微信账号下解析 ``group_id``（可与聊天配置 ID 或群名称一致），
        避免多账号同名群串配置。
        """
        api_logger.debug(
            f"[_get_group_config] 开始获取群组配置 - 聊天配置ID: {group_id}, config_id: {config_id}"
        )

        try:
            api_logger.debug(f"[_get_group_config] 开始查询数据库...")
            group = None
            if config_id is not None:
                group = (
                    self.db.query(WeChatGroup)
                    .filter(
                        WeChatGroup.config_id == config_id,
                        WeChatGroup.group_id == group_id,
                        WeChatGroup.status == "active",
                    )
                    .first()
                )
                if not group:
                    group = (
                        self.db.query(WeChatGroup)
                        .filter(
                            WeChatGroup.config_id == config_id,
                            WeChatGroup.group_name == group_id,
                            WeChatGroup.status == "active",
                        )
                        .first()
                    )
                # 全局默认群 SYS：兼容历史上仅有一条 DEFAULT_MONITOR_GROUP_ID 且无按账号区分的数据
                if not group and group_id == DEFAULT_MONITOR_GROUP_ID:
                    group = (
                        self.db.query(WeChatGroup)
                        .filter(
                            WeChatGroup.group_id == DEFAULT_MONITOR_GROUP_ID,
                            WeChatGroup.status == "active",
                        )
                        .first()
                    )
            else:
                group = (
                    self.db.query(WeChatGroup)
                    .filter(
                        or_(
                            WeChatGroup.group_id == group_id,
                            WeChatGroup.group_name == group_id,
                        ),
                        WeChatGroup.status == "active",
                    )
                    .first()
                )

            if not group:
                api_logger.warning(
                    f"[_get_group_config] 群组不存在或状态非活跃 - 聊天配置ID: {group_id}, config_id: {config_id}"
                )
                return None

            api_logger.info(
                f"[_get_group_config] 找到群组 - 名称: {group.group_name}, 状态: {group.status}"
            )
            api_logger.debug(
                f"[_get_group_config] 群组详细信息: ID={group.group_id}, 自动回复={group.auto_reply_enabled}, 关键词检测={group.keyword_detection_enabled}, FAQ={group.faq_enabled}, LLM={group.llm_enabled}"
            )

            config = {
                "group_id": group.group_id,
                "group_name": group.group_name,
                "config_id": group.config_id,  # 添加 config_id 用于工具调用
                "llm_platform": "wechat",
                "auto_reply_enabled": group.auto_reply_enabled,
                "keyword_detection_enabled": group.keyword_detection_enabled,
                "faq_enabled": group.faq_enabled,
                "llm_enabled": group.llm_enabled,
                "llm_prompt": group.llm_prompt,
                "knowledge_base": group.knowledge_base,
                "trigger_word": group.trigger_word,
                "context_config": group.context_config or {},
            }
            # 具体群也带上全局默认群名，使「具体群」与「回复所有人消息配置」两种规则都能命中
            if group.group_id != DEFAULT_MONITOR_GROUP_ID:
                cid = getattr(group, "config_id", None)
                default_group_config = self._get_group_config(
                    DEFAULT_MONITOR_GROUP_ID, config_id=cid
                )
                if default_group_config:
                    config["keyword_match_group_name"] = default_group_config.get(
                        "group_name"
                    )

            api_logger.debug(
                f"[_get_group_config] 群组配置构建完成 - 触发词: {config.get('trigger_word')}, 知识库长度: {len(str(config.get('knowledge_base', '')))} 字符"
            )
            api_logger.info(f"[_get_group_config] 群组配置获取成功 - 聊天配置ID: {group_id}")

            return config

        except Exception as e:
            api_logger.error(f"[_get_group_config] 获取群组配置失败: {e}", exc_info=True)
            return None
    
    def _get_default_group_config_for_config(self, config_id: int) -> Optional[Dict[str, Any]]:
        """按 config_id 获取该账号的默认群组配置（仅查库）。企业微信用 group_id==config.wxid，闲鱼用 xianyu_default_{config_id}，个人微信无则返回 None。"""
        try:
            config = self.config_repo.get(config_id)
            if not config:
                return None
            account_type = getattr(config, "account_type", None) or ""
            default_group_id = None
            if account_type == "official" and getattr(config, "wxid", None):
                default_group_id = config.wxid
            elif account_type == "xianyu":
                default_group_id = f"xianyu_default_{config_id}"
            if not default_group_id:
                return None
            group = self.db.query(WeChatGroup).filter(
                WeChatGroup.config_id == config_id,
                WeChatGroup.group_id == default_group_id,
                WeChatGroup.status == "active"
            ).first()
            if not group:
                return None
            return self._get_group_config(group.group_id, config_id=config_id)
        except Exception as e:
            api_logger.debug(f"[_get_default_group_config_for_config] config_id={config_id} 无默认群组或异常: {e}")
            return None
    
    def _get_group_config_with_fallback(
        self, 
        group_id: str, 
        context: str = "",
        copy_default: bool = True,
        message: Optional[MessageCreate] = None
    ) -> Optional[Dict[str, Any]]:
        """
        获取群组配置，如果不存在则回退到默认群组配置
        
        Args:
            group_id: 聊天配置ID
            context: 上下文信息，用于日志记录（如方法名）
            copy_default: 如果使用默认配置，是否复制并设置新的群组信息
            message: 消息对象，当copy_default=True时用于设置新的群组信息
            
        Returns:
            群组配置字典，如果都不存在则返回None
        """
        scoped_cid = getattr(message, "config_id", None) if message else None
        # 尝试获取指定群组的配置（按账号限定，避免同名群串配置）
        group_config = self._get_group_config(group_id, config_id=scoped_cid)
        
        if group_config:
            if context:
                api_logger.debug(f"[{context}] 群组配置获取成功 - 聊天配置ID: {group_id}, 群组/私聊名称: {group_config.get('group_name')}")
            return group_config
        
        # 若未找到且带 config_id，先尝试该账号的默认群组（企业微信/闲鱼）
        if message and getattr(message, "config_id", None) is not None:
            account_default = self._get_default_group_config_for_config(message.config_id)
            if account_default:
                if context:
                    api_logger.warning(f"[{context}] 群组配置不存在 - 聊天配置ID: {group_id}, 使用该账号默认群组配置")
                if copy_default and message:
                    group_config = copy.deepcopy(account_default)
                    group_config["group_id"] = message.chat_id
                    group_config["group_name"] = message.chat_name
                    group_config["config_id"] = message.config_id
                    group_config["keyword_match_group_name"] = account_default.get("group_name")
                    if context:
                        api_logger.info(f"[{context}] 使用账号默认群组配置的副本，并设置为群组 {message.chat_id}({message.chat_name})")
                    return group_config
                group_config = copy.deepcopy(account_default)
                group_config["keyword_match_group_name"] = account_default.get("group_name")
                return group_config
        
        # 回退到全局默认群组配置
        if context:
            api_logger.warning(f"[{context}] 群组配置不存在 - 聊天配置ID: {group_id}, 尝试使用全局默认群组配置")
        
        default_group_config = self._get_group_config(
            DEFAULT_MONITOR_GROUP_ID, config_id=scoped_cid
        )
        
        if not default_group_config:
            if context:
                api_logger.error(f"[{context}] 默认群组配置也不存在 - 默认聊天配置ID: {DEFAULT_MONITOR_GROUP_ID}")
            return None
        
        # 如果需要复制默认配置并设置新的群组信息
        if copy_default and message:
            group_config = copy.deepcopy(default_group_config)
            group_config["group_id"] = message.chat_id
            group_config["group_name"] = message.chat_name
            group_config["config_id"] = message.config_id
            group_config["keyword_match_group_name"] = default_group_config.get("group_name")
            if context:
                api_logger.info(f"[{context}] 使用默认群组配置 {DEFAULT_MONITOR_GROUP_ID} 的副本，并设置为群组 {message.chat_id}({message.chat_name})")
            return group_config
        
        # 直接返回默认配置
        if context:
            api_logger.info(f"[{context}] 使用默认群组配置 - 群组/私聊名称: {default_group_config.get('group_name')}")
        return default_group_config
    
    async def _process_batch_messages(self, messages: List[MessageCreate]):
        """批量处理同一发送者的多条消息
        
        Args:
            messages: 同一聊天中同一发送者的多条消息列表
        """
        if not messages:
            return
        
        # 获取第一条消息的信息（所有消息应该来自同一个发送者和聊天）
        first_message = messages[0]
        chat_id = first_message.chat_id
        sender_id = first_message.sender_id
        sender_name = first_message.sender_name
        
        api_logger.info(f"[_process_batch_messages] 开始批量处理 {len(messages)} 条消息 - 聊天: {chat_id}, 发送者: {sender_name}({sender_id})")
        
        # 先保存所有消息到数据库
        for msg in messages:
            try:
                # 获取群组信息，使用 config_id 和 group_name 查找
                group = self.group_repo.get_by_group_name(msg.chat_id, config_id=msg.config_id)
                api_logger.debug(f"[_process_batch_messages] 处理消息保存，获取群组信息: {group} {msg.content}")
                
                # 如果没有找到群组配置且处于monitor_all_groups模式，使用默认群组
                if not group:
                    system_config = self.get_system_config()
                    if system_config and system_config.monitor_all_groups:
                        default_group = self.group_repo.get_by_group_id(DEFAULT_MONITOR_GROUP_ID)
                        if default_group:
                            # 创建新的群组对象，复制默认群组配置，并设置当前群组的 id 和 name
                            group = WeChatGroup()
                            # 复制所有列属性（除了主键 id）
                            for column in WeChatGroup.__table__.columns:
                                if column.name != 'id':  # 跳过主键
                                    value = getattr(default_group, column.name)
                                    # 对于 JSON 类型和复杂对象，使用深拷贝
                                    if isinstance(value, (dict, list)):
                                        setattr(group, column.name, copy.deepcopy(value))
                                    else:
                                        setattr(group, column.name, value)
                            # 设置当前群组的 id 和 name
                            group.config_id = msg.config_id
                            group.group_id = msg.chat_id
                            group.group_name = msg.chat_name
                            api_logger.info(f"[_process_batch_messages] 使用默认群组配置 {DEFAULT_MONITOR_GROUP_ID} 的副本，并设置为群组 {msg.chat_id}({msg.chat_name}) 处理消息")
                        else:
                            api_logger.warning(f"[_process_batch_messages] 未找到默认群组配置，无法保存消息: {msg.chat_id}")
                    else:
                        api_logger.warning(f"[_process_batch_messages] 未找到群组信息，无法保存消息: {msg.chat_id}")
                
                if group:
                    message_save_service.save_message(group, msg)
                    
                    # 转发消息（如果启用）
                    try:
                        from services.message_forward_service import message_forward_service
                        message_forward_service.forward_message(group, msg)
                    except Exception as forward_e:
                        api_logger.error(f"[_process_batch_messages] 转发消息失败: {forward_e}")
            except Exception as save_e:
                api_logger.error(f"[_process_batch_messages] 保存消息失败: {save_e}")
        
        # 处理本批中的「人工接管命令」：遍历自己发的文本消息，切换接管状态
        for msg in messages:
            if (
                msg.message_type == MessageType.TEXT
                and msg.sender_id == "self"
            ):
                self._check_manual_takeover_command(msg)
        
        # 批量自动回复前检查人工接管状态
        if self.is_manual_takeover(chat_id):
            api_logger.info(
                f"[_process_batch_messages] 群组/私聊 {first_message.chat_name}({chat_id}) 处于人工接管状态，跳过批量自动回复"
            )
            return
        
        # 检查智能回复服务是否可用
        if self.intelligent_reply_service is None:
            api_logger.warning("智能回复服务未初始化，跳过批量自动回复处理")
            # 回退到逐条处理
            for msg in messages:
                await self._process_auto_reply(msg)
            return
        
        # 获取群组配置
        group_config = self._get_group_config_with_fallback(
            group_id=chat_id,
            context="_process_batch_messages",
            copy_default=True,
            message=first_message
        )
        if not group_config:
            api_logger.error(f"[_process_batch_messages] 无法获取群组配置，跳过批量自动回复处理")
            # 回退到逐条处理
            for msg in messages:
                await self._process_auto_reply(msg)
            return
        
        # 添加聊天类型到群组配置
        if hasattr(first_message, 'chat_type'):
            group_config["chat_type"] = first_message.chat_type
        
        # 仅对「他人消息」自动回复；本人消息仅允许本人发出的转账（关键词/发卡密等）
        messages_to_reply = [
            m
            for m in messages
            if m.sender_id not in ("base", "system")
            and not (m.sender_id == "self" and m.message_type != MessageType.TRANSFER)
        ]
        if not messages_to_reply:
            return
        
        # 收集需要大模型回复的消息
        llm_messages = []
        
        # 对每条消息先检查关键词和FAQ
        for msg in messages_to_reply:
            # 处理图片消息的content格式
            processed_message = msg.content
            if msg.message_type == MessageType.IMAGE:
                processed_message = f"[图片消息]{msg.content}"
            
            # 快速检查关键词和FAQ
            reply_result = await self.intelligent_reply_service.process_message_async(
                group_config=group_config,
                user_message=processed_message,
                user_id=msg.sender_id,
                user_name=msg.sender_name
            )
            
            # 检查回复结果
            reply_content = reply_result.get("content")
            
            # 如果关键词或FAQ匹配，立即回复
            if reply_result["success"] and reply_content:
                # 处理关键词匹配但内容为空的情况
                if reply_result.get("match_type") == "keyword" and (reply_content is None or (isinstance(reply_content, str) and not reply_content.strip())):
                    try:
                        if not wechat_wrapper.chat_with(msg.chat_id, exact=True):
                            api_logger.warning("激活聊天窗口未成功")
                    except Exception as active_e:
                        api_logger.error(f"激活聊天窗口失败: {active_e}")
                    continue
                
                # 立即回复（关键词或FAQ匹配）
                await self._send_reply_message(msg, reply_result)
            elif reply_result.get("async_llm_pending"):
                # 需要大模型回复，收集起来
                llm_messages.append(msg)
            else:
                api_logger.debug(f"消息未找到匹配内容: {reply_result.get('error', '未知原因')}")
        
        # 如果有需要大模型回复的消息，合并后一起处理
        if llm_messages:
            api_logger.info(f"[_process_batch_messages] 收集到 {len(llm_messages)} 条需要大模型回复的消息，合并处理")
            await self._process_llm_batch_reply(llm_messages, group_config)
    
    async def _send_reply_message(self, message: MessageCreate, reply_result: Dict[str, Any]):
        """发送回复消息
        
        Args:
            message: 原始消息
            reply_result: 回复结果
        """
        reply_content = reply_result.get("content")
        reply_type = reply_result.get("reply_type", "text")
        
        if reply_type == "combined":
            # 处理组合消息
            try:
                combined_messages = json.loads(reply_content)
                combined_any_nonempty_sent = False
                if isinstance(combined_messages, list):
                    for i, msg_data in enumerate(combined_messages):
                        if isinstance(msg_data, dict) and msg_data.get("content", "").strip():
                            # 发送单个消息
                            reply_message = MessageSend(
                                chat_id=message.chat_id,
                                content=msg_data["content"],
                                message_type=MessageType(msg_data.get("type", "text"))
                            )
                            result = self.send_message(reply_message)
                            
                            if result.success:
                                api_logger.info(f"组合消息 {i+1} 发送成功: {message.chat_name}")
                                combined_any_nonempty_sent = True
                            else:
                                api_logger.error(f"组合消息 {i+1} 发送失败: {result.error}")
                            
                            # 组合消息之间添加短暂延迟
                            if i < len(combined_messages) - 1:
                                time.sleep(0.5)
                    if combined_any_nonempty_sent:
                        self._schedule_no_reply_followup_after_bot_reply(
                            message.chat_id,
                            message.chat_name,
                            message.sender_id,
                            message.sender_name,
                            message.config_id,
                            message.chat_type,
                        )
                else:
                    api_logger.error(f"组合消息格式错误: {reply_content}")
            except json.JSONDecodeError as e:
                api_logger.error(f"解析组合消息JSON失败: {e}, 内容: {reply_content}")
            except Exception as e:
                api_logger.error(f"发送组合消息失败: {e}")
        elif reply_type == "action":
            # 处理Python代码执行
            try:
                from core.tool_execution_manager import get_tool_execution_service
                from schemas.tool_calling import ToolCall, ToolExecutionRequest, ToolType
                
                extra = getattr(message, "extra_data", None) or {}
                # 创建上下文信息
                context_info = {
                    "user_id": message.sender_id,
                    "group_id": message.chat_id,
                    "group_name": message.chat_name,
                    "message_content": message.content,
                    "keyword": reply_result.get("metadata", {}).get("keyword", ""),
                    "message_timestamp": message.timestamp.isoformat() if message.timestamp else "",
                    "message_type": message.message_type.value if message.message_type else "",
                    "sender_id": message.sender_id,
                    "sender_name": message.sender_name,
                    "chat_type": message.chat_type.value if message.chat_type else "",
                    "direction": message.direction.value if message.direction else "",
                    "wxauto_attr": extra.get("wxauto_attr") or "",
                }
                
                # 创建工具调用请求
                tool_call = ToolCall(
                    tool_name="python_code_executor",
                    tool_type=ToolType.SYSTEM_ACTION,
                    parameters={
                        "code": reply_content,
                        "context": context_info
                    }
                )
                
                tool_request = ToolExecutionRequest(
                    tool_calls=[tool_call],
                    parallel_execution=False
                )
                
                # 执行Python代码
                tool_service = get_tool_execution_service()
                execution_result = await tool_service.execute_tools(tool_request)
                
                if execution_result.success and execution_result.results:
                    result_data = execution_result.results[0].result_data
                    
                    if result_data.get("success", False):
                        # 代码执行成功，发送执行结果
                        # 从嵌套的result中获取stdout
                        nested_result = result_data.get("result", {})
                        output = nested_result.get("stdout", "")
                        if output.strip():
                            reply_message = MessageSend(
                                chat_id=message.chat_id,
                                content=f"{output}",
                                message_type=MessageType.TEXT
                            )
                            result = self.send_message(reply_message)
                            
                            if result.success:
                                api_logger.info(f"Python代码执行结果发送成功: {message.chat_name}")
                                self._schedule_no_reply_followup_after_bot_reply(
                                    message.chat_id,
                                    message.chat_name,
                                    message.sender_id,
                                    message.sender_name,
                                    message.config_id,
                                    message.chat_type,
                                )
                            else:
                                api_logger.error(f"Python代码执行结果发送失败: {result.error}")
                        else:
                            api_logger.info(f"Python代码执行成功但无输出: {message.chat_name}")
                    else:
                        # 代码执行失败
                        if result.success:
                            api_logger.info(f"Python代码执行错误信息发送成功: {message.chat_name}")
                        else:
                            api_logger.error(f"Python代码执行错误信息发送失败: {result.error}")
                else:
                    api_logger.error(f"Python代码执行服务调用失败: {execution_result.errors}")
                    
            except Exception as e:
                api_logger.error(f"执行Python代码失败: {e}")
                # 发送错误消息
                try:
                    error_reply = MessageSend(
                        chat_id=message.chat_id,
                        content=f"代码执行失败: {str(e)}",
                        message_type=MessageType.TEXT
                    )
                    self.send_message(error_reply)
                except Exception as send_error:
                    api_logger.error(f"发送错误消息失败: {send_error}")
        else:
            # 处理普通消息
            reply_message = MessageSend(
                chat_id=message.chat_id,
                content=reply_content,
                message_type=MessageType(reply_type)
            )
            result = self.send_message(reply_message)
            
            if result.success:
                api_logger.info(f"智能回复发送成功: {message.chat_name}, 策略: {reply_result.get('metadata', {}).get('strategy', 'unknown')}")
                if reply_content and str(reply_content).strip():
                    self._schedule_no_reply_followup_after_bot_reply(
                        message.chat_id,
                        message.chat_name,
                        message.sender_id,
                        message.sender_name,
                        message.config_id,
                        message.chat_type,
                    )
            else:
                api_logger.error(f"智能回复发送失败: {result.error}")
    
    async def _process_llm_batch_reply(self, messages: List[MessageCreate], group_config: Dict[str, Any]):
        """批量处理大模型回复
        
        Args:
            messages: 需要大模型回复的消息列表
            group_config: 群组配置
        """
        if not messages:
            return
        
        first_message = messages[0]
        chat_id = first_message.chat_id
        sender_id = first_message.sender_id
        sender_name = first_message.sender_name
        
        api_logger.info(f"[_process_llm_batch_reply] 开始批量处理 {len(messages)} 条消息的大模型回复 - 聊天: {chat_id}, 发送者: {sender_name}({sender_id})")
        
        # 获取群组配置用于后台处理
        if group_config:
            # 提交到线程池进行后台处理
            self._llm_executor.submit(
                self._send_llm_reply_async_batch, 
                messages, 
                group_config
            )
            api_logger.info(f"后台大模型批量处理任务已提交到线程池 - 聊天配置ID: {chat_id}, 消息数量: {len(messages)}")
        else:
            api_logger.error(f"无法获取群组配置（包括默认群组），跳过后台大模型批量处理 - 聊天配置ID: {chat_id}")
    
    async def _process_auto_reply(self, message: MessageCreate):
        """处理自动回复 - 支持异步大模型调用"""
        try:
            # 调试日志：显示自动回复处理的开始
            api_logger.info(f"开始处理自动回复，消息ID: {message.chat_id}, 内容: {message.content[:50]}...")
            
            # 检查智能回复服务是否可用
            if self.intelligent_reply_service is None:
                api_logger.warning("智能回复服务未初始化，跳过自动回复处理")
                return
            
            # 获取群组配置
            api_logger.debug(f"[_process_auto_reply] 开始获取群组配置...")
            group_config = self._get_group_config_with_fallback(
                group_id=message.chat_id,
                context="_process_auto_reply",
                copy_default=True,
                message=message
            )
            if not group_config:
                api_logger.error(f"[_process_auto_reply] 无法获取群组配置，跳过自动回复处理")
                return
            
            api_logger.info(f"[_process_auto_reply] 群组配置获取成功 - 群组/私聊名称: {group_config.get('group_name')}")
            api_logger.debug(f"[_process_auto_reply] 群组配置详情: {group_config}")
            
            # 添加聊天类型到群组配置
            if hasattr(message, 'chat_type'):
                group_config["chat_type"] = message.chat_type
            
            # 处理图片消息的content格式
            processed_message = message.content
            if message.message_type == MessageType.IMAGE:
                processed_message = f"[图片消息]{message.content}"
            
            # 使用智能回复服务处理消息（快速检查）
            reply_result = await self.intelligent_reply_service.process_message_async(
                group_config=group_config,
                user_message=processed_message,
                user_id=message.sender_id,
                user_name=message.sender_name
            )
            
            # 检查回复结果
            reply_content = reply_result.get("content")

            # 如果回复内容为空或仅空白，则只激活对应聊天窗口
            if reply_result["success"] and reply_result.get("match_type") == "keyword" and (reply_content is None or (isinstance(reply_content, str) and not reply_content.strip())):
                try:
                    if not wechat_wrapper.chat_with(message.chat_id, exact=True):
                        api_logger.warning("激活聊天窗口未成功")
                except Exception as active_e:
                    api_logger.error(f"激活聊天窗口失败: {active_e}")
                return

            if reply_result["success"] and reply_content:
                # 立即回复（关键词或FAQ匹配）
                await self._send_reply_message(message, reply_result)
            elif reply_result.get("async_llm_pending"):
                # 大模型回复正在后台处理，启动后台线程
                api_logger.info(f"大模型回复已启动后台处理，消息ID: {message.chat_id}")
                
                # 获取群组配置用于后台处理
                group_config = self._get_group_config_with_fallback(
                    group_id=message.chat_id,
                    context="后台LLM处理",
                    copy_default=True,
                    message=message
                )
                    
                if group_config:
                    # 提交到线程池进行后台处理
                    self._llm_executor.submit(
                        self._send_llm_reply_async, 
                        message, 
                        group_config
                    )
                    api_logger.info(f"后台大模型处理任务已提交到线程池 - 聊天配置ID: {message.chat_id}")
                else:
                    api_logger.error(f"无法获取群组配置（包括默认群组），跳过后台大模型处理 - 聊天配置ID: {message.chat_id}")
            else:
                api_logger.debug(f"智能回复未找到匹配内容: {reply_result.get('error', '未知原因')}")
            
        except Exception as e:
            api_logger.error(f"智能回复处理失败: {e}")

    async def _process_system_message(self, message: MessageCreate):
        """处理系统消息"""
        try:
            # 调试日志：显示系统消息处理的开始
            api_logger.info(f"开始处理系统消息，群组: {message.chat_name}, 内容: {message.content}")
            
            # 检测有人加入群聊的情况（包括"加入"和"添加了"两种格式）
            if "加入" in message.content or "添加了" in message.content:
                api_logger.info(f"检测到群成员加入事件 - 群组: {message.chat_name}, 消息: {message.content}")
                
                # 获取群组配置，检查是否配置了欢迎消息，使用 config_id 和 group_name 查找
                group = self.group_repo.get_by_group_name(message.chat_id, config_id=message.config_id)
                if not group:
                    api_logger.warning(f"未找到群组配置: {message.chat_id}")
                    return
                
                # 解析消息格式：
                # 1. "某某人"邀请"文瑛"加入了群聊
                # 2. 你邀请"文瑛"加入了群聊  
                # 3. "文瑛"通过扫描你分享的二维码加入群聊
                # 4. 你已添加了文瑛，现在可以开始聊天了。
                import re
                
                # 优先匹配格式4："你已添加了文瑛，现在可以开始聊天了。"
                pattern4 = r'你已添加了([^，]+)，现在可以开始聊天了'
                match4 = re.search(pattern4, message.content)
                
                if match4:
                    member_name = match4.group(1).strip()
                    api_logger.info(f"检测到添加消息: 已添加 {member_name} 到群聊")
                else:
                    # 优先匹配格式1："某某人"邀请"文瑛"加入了群聊
                    pattern1 = r'"([^"]+)"邀请"([^"]+)"加入了群聊'
                    match1 = re.search(pattern1, message.content)
                    
                    if match1:
                        inviter_name = match1.group(1)
                        member_name = match1.group(2)
                        api_logger.info(f"检测到邀请消息: {inviter_name} 邀请 {member_name} 加入群聊")
                    else:
                        # 匹配格式2和3，提取被邀请人姓名
                        pattern2 = r'邀请"([^"]+)"加入了群聊|"([^"]+)"通过扫描.*?加入群聊'
                        match2 = re.search(pattern2, message.content)
                        
                        if match2:
                            member_name = match2.group(1) or match2.group(2)
                        else:
                            # 备用方案：提取第一个引号中的内容
                            member_name_match = re.search(r'"([^"]+)"', message.content)
                            member_name = member_name_match.group(1) if member_name_match else "新成员"

                # 检查新成员是否在群组黑名单中，如果是则移除
                if group.blacklist and group.blacklist.strip():
                    # 解析黑名单，以回车符分隔
                    blacklist_members = [name.strip() for name in group.blacklist.split('\n') if name.strip()]
                    
                    # 检查新成员是否在黑名单中（完全匹配）
                    if member_name in blacklist_members:
                        api_logger.info(f"检测到黑名单用户 '{member_name}' 加入群聊 '{message.chat_name}'，将在10秒后执行自动移除")
                        
                        # 在单独线程中延迟执行移除操作
                        threading.Thread(
                            target=self._delayed_remove_member,
                            args=(message.chat_id, member_name, message.chat_name, 10),
                            daemon=True
                        ).start()
                        
                        return
                
                # 处理多个欢迎消息
                welcome_messages = []
                
                # 第一个欢迎消息
                if group.welcome_message and group.welcome_message.strip():
                    welcome_messages.append({
                        'content': group.welcome_message,
                        'type': getattr(group, 'welcome_message_type', 'text') or 'text'
                    })
                
                # 第二个欢迎消息
                if hasattr(group, 'welcome_message2') and group.welcome_message2 and group.welcome_message2.strip():
                    welcome_messages.append({
                        'content': group.welcome_message2,
                        'type': getattr(group, 'welcome_message2_type', 'text') or 'text'
                    })
                
                # 第三个欢迎消息
                if hasattr(group, 'welcome_message3') and group.welcome_message3 and group.welcome_message3.strip():
                    welcome_messages.append({
                        'content': group.welcome_message3,
                        'type': getattr(group, 'welcome_message3_type', 'text') or 'text'
                    })
                
                # 逐一发送欢迎消息
                for i, welcome_msg in enumerate(welcome_messages, 1):
                    try:
                        # 替换{_member_}为新成员名字
                        welcome_content = welcome_msg['content'].replace('{_member_}', member_name)
                        message_type = welcome_msg['type']
                        
                        # 根据消息类型创建不同的消息对象
                        if message_type == 'text':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,
                                message_type=MessageType.TEXT
                            )
                        elif message_type == 'image':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 图片路径或URL
                                message_type=MessageType.IMAGE
                            )
                        elif message_type == 'voice':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 语音文件路径或URL
                                message_type=MessageType.VOICE
                            )
                        elif message_type == 'video':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 视频文件路径或URL
                                message_type=MessageType.VIDEO
                            )
                        elif message_type == 'location':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 位置信息
                                message_type=MessageType.LOCATION
                            )
                        elif message_type == 'link':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 链接URL
                                message_type=MessageType.LINK
                            )
                        elif message_type == 'card':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 名片信息
                                message_type=MessageType.CARD
                            )
                        elif message_type == 'miniprogram':
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,  # 小程序信息
                                message_type=MessageType.UNKNOWN  # 暂时使用UNKNOWN，后续可以扩展
                            )
                        else:
                            # 默认使用文本类型
                            welcome_message = MessageSend(
                                chat_id=message.chat_id,
                                content=welcome_content,
                                message_type=MessageType.TEXT
                            )
                        
                        # 发送消息
                        result = self.send_message(welcome_message)
                        
                        if result.success:
                            api_logger.info(f"欢迎消息{i}发送成功 - 群组: {message.chat_name}, 新成员: {member_name}, 类型: {message_type}")
                        else:
                            api_logger.error(f"欢迎消息{i}发送失败 - 群组: {message.chat_name}, 错误: {result.error}")
                            
                    except Exception as welcome_e:
                        api_logger.error(f"发送欢迎消息{i}失败: {welcome_e}")
                
                if not welcome_messages:
                    api_logger.debug(f"群组 {message.chat_name} 未配置欢迎消息，跳过欢迎消息发送")
                
                # 可以在这里添加更多的处理逻辑，比如：
                # - 更新群成员统计
                # - 触发聊天配置管理规则
                # - 记录成员变动日志等
                
        except Exception as e:
            api_logger.error(f"系统消息处理失败: {e}")

    def _delayed_remove_member(self, chat_id: str, member_name: str, chat_name: str, delay_seconds: int = 30):
        """延迟移除群成员的方法，在单独线程中执行"""
        try:
            api_logger.info(f"开始延迟移除任务 - 用户: '{member_name}', 群组: {chat_name}, 延迟: {delay_seconds}秒")
            
            # 等待指定时间
            time.sleep(delay_seconds)
            
            api_logger.info(f"延迟时间结束，开始执行移除用户 '{member_name}' - 群组: {chat_name}")
            
            # 创建移除请求
            remove_request = GroupMemberRemove(
                chat_id=chat_id,
                member_names=[member_name],
                exact=True
            )
            
            # 执行移除操作
            remove_result = self.remove_group_members(remove_request)
            
            if remove_result.success and remove_result.success_count > 0:
                api_logger.info(f"成功移除用户 '{member_name}' - 群组: {chat_name}")
            else:
                api_logger.warning(f"移除用户 '{member_name}' 失败 - 群组: {chat_name}, 错误: {remove_result.error}")
                
        except Exception as remove_e:
            api_logger.error(f"延迟移除用户 '{member_name}' 时发生错误: {remove_e}")

    def _get_group_lock(self, chat_id: str) -> threading.Lock:
        """获取或创建群组锁，确保同一群组的消息按顺序处理"""
        with self._group_locks_lock:
            if chat_id not in self._group_locks:
                self._group_locks[chat_id] = threading.Lock()
            return self._group_locks[chat_id]

    def _cancel_no_reply_followup_timer(self, chat_id: str) -> None:
        """取消该聊天的无回复续聊计时并清除本链已发送计数。"""
        with self._no_reply_followup_timers_lock:
            t = self._no_reply_followup_timers.pop(chat_id, None)
            self._no_reply_followup_sent_count.pop(chat_id, None)
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _read_no_reply_timeout_minutes(self, chat_id: str, chat_name: str, config_id: Optional[int], chat_type: Optional[Any]) -> int:
        """从新 DB 会话读取当前聊天的无回复超时分钟数（0 表示关闭）。"""
        from database.base import SessionLocal

        db = SessionLocal()
        try:
            ws = WeChatService(db)
            ctx = _NoReplyTimerContextMessage(chat_id, chat_name, config_id, chat_type)
            gc = ws._get_group_config_with_fallback(
                chat_id, context="no_reply_timeout_read", copy_default=True, message=ctx
            )
            if not gc:
                return 0
            raw = (gc.get("context_config") or {}).get("no_reply_timeout_minutes", 0)
            try:
                m = int(raw)
            except (TypeError, ValueError):
                return 0
            return max(0, m)
        except Exception as e:
            api_logger.warning(f"[_read_no_reply_timeout_minutes] 读取失败 chat_id={chat_id}: {e}")
            return 0
        finally:
            db.close()

    @staticmethod
    def _parse_no_reply_followup_max_count(cc: Optional[Dict[str, Any]]) -> int:
        raw = (cc or {}).get("no_reply_followup_max_count", 1)
        try:
            n = int(raw)
        except (TypeError, ValueError):
            return 1
        return max(1, min(n, 100))

    def _arm_no_reply_followup_timer(
        self,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
        delay_sec: float,
    ) -> None:
        def _fire() -> None:
            try:
                self._execute_no_reply_followup_task(
                    chat_id=chat_id,
                    chat_name=chat_name,
                    user_id=user_id,
                    user_name=user_name,
                    config_id=config_id,
                    chat_type=chat_type,
                )
            except Exception as e:
                api_logger.error(f"[no_reply_followup] 定时任务异常 chat_id={chat_id}: {e}", exc_info=True)

        timer = threading.Timer(delay_sec, _fire)
        timer.daemon = True
        with self._no_reply_followup_timers_lock:
            self._no_reply_followup_timers[chat_id] = timer
        timer.start()
        api_logger.info(
            f"[no_reply_followup] 已启动无回复续聊计时 chat_id={chat_id} delay_sec={delay_sec}"
        )

    def _schedule_no_reply_followup_after_bot_reply(
        self,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
    ) -> None:
        """机器人成功发出非空文本回复后，按配置启动/重置无回复续聊计时器。"""
        minutes = self._read_no_reply_timeout_minutes(chat_id, chat_name, config_id, chat_type)
        if minutes <= 0:
            self._cancel_no_reply_followup_timer(chat_id)
            return

        self._cancel_no_reply_followup_timer(chat_id)
        delay_sec = float(minutes) * 60.0
        self._arm_no_reply_followup_timer(
            chat_id,
            chat_name,
            user_id,
            user_name,
            config_id,
            chat_type,
            delay_sec,
        )
        api_logger.info(
            f"[no_reply_followup] 无回复续聊链路已就绪 chat_id={chat_id} minutes={minutes}"
        )

    def _maybe_schedule_no_reply_followup_from_tool_response(
        self,
        tool_response: Any,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
        group_id: str = "",
    ) -> bool:
        """send_notification 成功发往当前会话时启动无回复续聊（reply_content 为空时的补偿）。"""
        if not tool_response_sent_wechat_notification_to_chat(
            tool_response, chat_id, chat_name, group_id
        ):
            return False
        self._schedule_no_reply_followup_after_bot_reply(
            chat_id,
            chat_name,
            user_id,
            user_name,
            config_id,
            chat_type,
        )
        cancel_no_reply_followup_after_blocking_tools_if_requested(tool_response, chat_id)
        return True

    def _execute_no_reply_followup_task(
        self,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
    ) -> None:
        """计时到期：生成续聊话术并发送。

        空内容或非成功则不发送且不递增本条链路上的续聊次数。发送成功后记数；
        未达配置的「无回复续聊最大次数」时按相同等待分钟数继续定时。
        """
        with self._no_reply_followup_timers_lock:
            self._no_reply_followup_timers.pop(chat_id, None)

        if self.is_manual_takeover(chat_id):
            api_logger.info(f"[no_reply_followup] 人工接管中，跳过续聊 chat_id={chat_id}")
            return

        from database.base import SessionLocal

        db = SessionLocal()
        try:
            ws = WeChatService(db)
            ctx = _NoReplyTimerContextMessage(chat_id, chat_name, config_id, chat_type)
            group_config = ws._get_group_config_with_fallback(
                chat_id, context="no_reply_followup", copy_default=True, message=ctx
            )
            if not group_config:
                api_logger.warning(f"[no_reply_followup] 无群组配置，跳过 chat_id={chat_id}")
                return

            raw_m = (group_config.get("context_config") or {}).get("no_reply_timeout_minutes", 0)
            try:
                minutes = int(raw_m)
            except (TypeError, ValueError):
                minutes = 0
            minutes = max(0, minutes)
            if minutes <= 0:
                api_logger.debug(f"[no_reply_followup] 配置已关闭，跳过 chat_id={chat_id}")
                return

            followup_cap = WeChatService._parse_no_reply_followup_max_count(
                group_config.get("context_config")
            )

            if not group_config.get("llm_enabled", True):
                api_logger.debug(f"[no_reply_followup] llm_enabled=False，跳过 chat_id={chat_id}")
                return

            if group_config.get("chat_type") is None and chat_type is not None:
                group_config["chat_type"] = chat_type

            irs = ws.intelligent_reply_service
            if irs is None:
                api_logger.warning(f"[no_reply_followup] 智能回复服务不可用 chat_id={chat_id}")
                return

            result = WeChatService._run_coroutine_in_new_loop(
                irs.llm_no_reply_followup(
                    group_config=group_config,
                    user_id=user_id,
                    user_name=user_name,
                )
            )
            if not result.get("success"):
                api_logger.warning(
                    f"[no_reply_followup] LLM 失败 chat_id={chat_id}: {result.get('error', 'unknown')}"
                )
                return

            text = (result.get("content") or "").strip()
            if not text:
                api_logger.info(f"[no_reply_followup] 模型返回空，不发送 chat_id={chat_id}")
                return

            send_result = self._send_text_reply(
                chat_id=chat_id,
                content=text,
                log_prefix="no_reply_followup",
                chat_name=chat_name,
            )
            if send_result.success:
                api_logger.info(f"[no_reply_followup] 续聊消息已发送 chat_id={chat_id}")
                with self._no_reply_followup_timers_lock:
                    n = self._no_reply_followup_sent_count.get(chat_id, 0) + 1
                    self._no_reply_followup_sent_count[chat_id] = n
                if n < followup_cap:
                    self._arm_no_reply_followup_timer(
                        chat_id,
                        chat_name,
                        user_id,
                        user_name,
                        config_id,
                        chat_type,
                        float(minutes) * 60.0,
                    )
            else:
                api_logger.error(f"[no_reply_followup] 发送失败 chat_id={chat_id}: {send_result.error}")
        finally:
            db.close()

    @staticmethod
    def _run_coroutine_in_new_loop(coro):
        """在独立事件循环中同步执行协程。"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(coro)
        finally:
            try:
                loop.stop()
            except Exception:
                pass
            if not loop.is_closed():
                loop.close()

    def _execute_tool_request(
        self,
        intelligent_reply_service: Any,
        tool_execution_request: Dict[str, Any],
        log_prefix: str,
    ):
        """执行工具调用请求，返回 ToolExecutionResponse 或 None。"""
        from schemas.tool_calling import ToolExecutionRequest, ToolCall, ToolCallStatus

        if not tool_execution_request:
            return None

        if intelligent_reply_service.tool_execution_service is None:
            api_logger.error(f"[{log_prefix}] 工具执行服务未初始化，跳过工具调用")
            return None

        tool_calls = [ToolCall(**tc) for tc in tool_execution_request.get("tool_calls", [])]
        if not tool_calls:
            api_logger.info(f"[{log_prefix}] 工具调用列表为空，跳过执行")
            return None

        tool_request = ToolExecutionRequest(
            tool_calls=tool_calls,
            user_id=tool_execution_request.get("user_id"),
            group_id=tool_execution_request.get("group_id"),
            group_name=tool_execution_request.get("group_name"),
            config_id=tool_execution_request.get("config_id"),
            llm_config_id=tool_execution_request.get("llm_config_id"),
            context=tool_execution_request.get("context", {}),
        )
        tool_response = self._run_coroutine_in_new_loop(
            intelligent_reply_service.tool_execution_service.execute_tools(tool_request)
        )
        from services.tool_execution_service import strip_recent_chat_history_if_cleared

        strip_recent_chat_history_if_cleared(tool_execution_request, tool_response)
        api_logger.info(
            f"[{log_prefix}] 工具执行完成 - 成功: {tool_response.success_count}, 失败: {tool_response.failed_count}"
        )
        for tool_result in tool_response.results:
            if tool_result.status == ToolCallStatus.SUCCESS:
                api_logger.info(f"[{log_prefix}] 工具 {tool_result.tool_name} 执行成功")
            else:
                api_logger.warning(f"[{log_prefix}] 工具 {tool_result.tool_name} 执行失败: {tool_result.error_message}")
        return tool_response

    @staticmethod
    def _build_tool_result_summary(tool_response: Any) -> str:
        """构建工具执行结果摘要，供二次 LLM 生成最终回复。"""
        if not tool_response:
            return "未执行任何工具。"

        lines: List[str] = []
        lines.append(f"工具执行汇总：成功 {tool_response.success_count}，失败 {tool_response.failed_count}。")
        for idx, item in enumerate(tool_response.results, start=1):
            if item.status.value == "success":
                result_json = json.dumps(item.result_data or {}, ensure_ascii=False)
                lines.append(f"{idx}. {item.tool_name}：成功，结果={result_json}")
            else:
                lines.append(f"{idx}. {item.tool_name}：失败，错误={item.error_message or '未知错误'}")
        return "\n".join(lines)

    @staticmethod
    def _build_followup_context_summary(tool_execution_request: Dict[str, Any]) -> str:
        """构建二次回复所需上下文摘要（群组信息、用户信息、最近聊天记录）。"""
        context = tool_execution_request.get("context") or {}
        group_info = context.get("group_info") or {}
        user_info = context.get("user_info") or {}
        chat_history = context.get("recent_chat_history") or []

        lines: List[str] = []
        lines.append("【对话上下文】")
        lines.append(
            f"聊天配置ID: {group_info.get('id', '')} | 群组/私聊名称: {group_info.get('name', '')} | 聊天类型: {group_info.get('chat_type', '')}"
        )
        lines.append(f"用户ID: {user_info.get('id', '')} | 用户名称: {user_info.get('name', '')}")
        bot_uid = (group_info.get("bot_user_id") or "").strip() or None
        lines.extend(format_bot_identity_lines(group_info))
        if chat_history:
            lines.append("最近聊天记录（按时间顺序，最多最近若干条）：")
            for item in chat_history[-8:]:
                lines.append(format_chat_history_line(item, bot_uid, bullet_prefix="- "))
        else:
            lines.append("最近聊天记录: 无")
        return "\n".join(lines)

    def _generate_followup_reply_with_tool_result(
        self,
        intelligent_reply_service: Any,
        tool_execution_request: Dict[str, Any],
        tool_summary: str,
        log_prefix: str,
    ) -> Optional[str]:
        """基于工具结果做二次 LLM 生成。"""
        llm_service = getattr(intelligent_reply_service, "llm_service", None)
        if llm_service is None:
            api_logger.warning(f"[{log_prefix}] LLM 服务不可用，无法进行二次回复")
            return None

        original_user_message = tool_execution_request.get("original_user_message", "")
        followup_style_prompt = (tool_execution_request.get("followup_style_prompt") or "").strip()
        api_logger.info(
            f"[{log_prefix}] 二次LLM是否注入首轮风格提示: {bool(followup_style_prompt)}, "
            f"提示词长度: {len(followup_style_prompt)}"
        )
        system_parts: List[str] = []
        system_parts.append("你是客服回复助手。请基于工具执行结果给出最终可发送给用户的答复。")
        if followup_style_prompt:
            system_parts.append("【首轮风格与角色约束】")
            system_parts.append(followup_style_prompt)
        system_parts.append(
            "【输出要求】不要输出 JSON，不要描述内部执行过程。若与风格设定冲突，以本条输出要求和工具结果事实为准。"
        )
        system_message = "\n\n".join(system_parts)
        user_message = (
            f"用户原始问题：{original_user_message}\n\n"
            f"{self._build_followup_context_summary(tool_execution_request)}\n\n"
            f"【工具执行结果】\n{tool_summary}\n\n"
            "请直接输出最终回复内容。"
        )
        # 二次回复优先使用首轮 LLM 的配置ID，避免误用微信配置ID导致模型切换。
        llm_config_id = tool_execution_request.get("llm_config_id")
        llm_response = self._run_coroutine_in_new_loop(
            llm_service.generate_response_with_messages(
                system_message=system_message,
                user_message=user_message,
                config_id=llm_config_id,
            )
        )
        if not llm_response.get("success"):
            api_logger.warning(f"[{log_prefix}] 二次 LLM 生成失败: {llm_response.get('error', '未知错误')}")
            return None
        return (llm_response.get("content") or "").strip() or None

    def _send_text_reply(self, chat_id: str, content: Optional[str], log_prefix: str, chat_name: str) -> MessageSendResult:
        """统一发送文本回复，空内容视为跳过发送。"""
        if content and content.strip():
            reply_message = MessageSend(chat_id=chat_id, content=content, message_type=MessageType.TEXT)
            return self.send_message(reply_message)
        if content and not content.strip():
            api_logger.warning(f"[{log_prefix}] 大模型回复内容全是空格，跳过发送 - 群组: {chat_name}")
        return MessageSendResult(success=True, error=None, timestamp=utc_now())

    def _send_llm_reply_content(
        self,
        chat_id: str,
        content: Optional[str],
        reply_type: Any,
        log_prefix: str,
        chat_name: str,
    ) -> Tuple[MessageSendResult, bool]:
        """发送 LLM 回复；combined 时按段逐条发送。返回 (最后一次发送结果, 是否至少发出一条非空消息)。"""
        from utils.reply_content_normalize import iter_combined_messages

        rt = reply_type
        if hasattr(rt, "value"):
            rt = rt.value
        rt = (str(rt) if rt else "text").strip().lower()

        if rt == "combined" and content:
            combined_messages = iter_combined_messages(content)
            if not combined_messages:
                api_logger.warning(f"[{log_prefix}] 组合消息解析为空，跳过发送 - 群组: {chat_name}")
                return MessageSendResult(success=True, error=None, timestamp=utc_now()), False

            last_result = MessageSendResult(success=True, error=None, timestamp=utc_now())
            any_sent = False
            for i, msg_data in enumerate(combined_messages):
                segment = (msg_data.get("content") or "").strip()
                if not segment:
                    continue
                msg_type_raw = msg_data.get("type", "text")
                try:
                    msg_type = MessageType(msg_type_raw)
                except ValueError:
                    msg_type = MessageType.TEXT
                reply_message = MessageSend(
                    chat_id=chat_id,
                    content=segment,
                    message_type=msg_type,
                )
                last_result = self.send_message(reply_message)
                if last_result.success:
                    any_sent = True
                    api_logger.info(f"[{log_prefix}] 组合消息 {i + 1} 发送成功: {chat_name}")
                else:
                    api_logger.error(f"[{log_prefix}] 组合消息 {i + 1} 发送失败: {last_result.error}")
                if i < len(combined_messages) - 1:
                    time.sleep(0.5)
            return last_result, any_sent

        result = self._send_text_reply(chat_id, content, log_prefix, chat_name)
        sent = bool(content and str(content).strip() and result.success)
        return result, sent
    
    def _send_llm_reply_async_batch(self, messages: List[MessageCreate], group_config: Dict[str, Any]):
        """在后台线程中批量处理大模型回复并发送消息
        
        注意：此方法会获取群组锁，确保同一群组的消息按顺序处理，
        避免并发处理导致聊天记录不完整的问题。
        
        Args:
            messages: 需要大模型回复的消息列表
            group_config: 群组配置
        """
        if not messages:
            return
        
        first_message = messages[0]
        chat_id = first_message.chat_id
        sender_id = first_message.sender_id
        sender_name = first_message.sender_name
        
        # 获取群组锁，确保同一群组的消息按顺序处理
        group_lock = self._get_group_lock(chat_id)
        
        api_logger.info(f"[_send_llm_reply_async_batch] 等待群组锁 - 聊天配置ID: {chat_id}, 消息数量: {len(messages)}")
        
        # 获取锁（阻塞直到获取到锁）
        group_lock.acquire()
        try:
            api_logger.info(f"[_send_llm_reply_async_batch] 已获取群组锁，开始批量处理 - 聊天配置ID: {chat_id}, 消息数量: {len(messages)}")
            
            intelligent_reply_service = self.intelligent_reply_service
            
            # 检查智能回复服务是否可用
            if intelligent_reply_service is None:
                api_logger.warning("智能回复服务未初始化，无法处理大模型回复")
                return  # 这里return会在finally块中释放锁
            
            # 处理多条消息，合并内容
            processed_messages = []
            for msg in messages:
                processed_message = msg.content
                if msg.message_type == MessageType.IMAGE:
                    processed_message = f"[图片消息]{msg.content}"
                processed_messages.append(processed_message)

            # 调用大模型回复，传入多条消息
            llm_result = self._run_coroutine_in_new_loop(
                intelligent_reply_service._llm_reply(
                    message=processed_messages,
                    group_config=group_config,
                    user_id=sender_id,
                    user_name=sender_name,
                )
            )
            
            api_logger.info(f"[_send_llm_reply_async_batch] 大模型批量处理完成，准备释放锁 - 聊天配置ID: {chat_id}")
            
            if llm_result["success"]:
                reply_content = llm_result["content"]
                
                tool_execution_request = llm_result.get("metadata", {}).get("tool_execution_request")
                requires_tool_result = bool(
                    llm_result.get("metadata", {}).get("requires_tool_result")
                    or (tool_execution_request or {}).get("requires_tool_result")
                )
                blocking_tool_response = None
                second_reply = None
                if requires_tool_result and tool_execution_request:
                    api_logger.info("[_send_llm_reply_async_batch] 触发双阶段流程，先执行工具后生成最终回复")
                    try:
                        blocking_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async_batch",
                        )
                        tool_summary = self._build_tool_result_summary(blocking_tool_response)
                        second_reply = self._generate_followup_reply_with_tool_result(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            tool_summary=tool_summary,
                            log_prefix="_send_llm_reply_async_batch",
                        )
                        if second_reply:
                            reply_content = second_reply
                    except Exception as e:
                        api_logger.error(f"[_send_llm_reply_async_batch] 双阶段流程执行异常，回退首轮回复: {e}", exc_info=True)

                llm_reply_type = "text" if second_reply else llm_result.get("reply_type", "text")
                result, any_reply_sent = self._send_llm_reply_content(
                    chat_id=chat_id,
                    content=reply_content,
                    reply_type=llm_reply_type,
                    log_prefix="_send_llm_reply_async_batch",
                    chat_name=first_message.chat_name,
                )

                if result.success:
                    api_logger.info(f"后台大模型批量回复发送成功: {first_message.chat_name}, 策略: {llm_result.get('metadata', {}).get('strategy', 'unknown')}")
                    followup_scheduled = False
                    if any_reply_sent:
                        self._schedule_no_reply_followup_after_bot_reply(
                            chat_id,
                            first_message.chat_name,
                            first_message.sender_id,
                            first_message.sender_name,
                            first_message.config_id,
                            first_message.chat_type,
                        )
                        cancel_no_reply_followup_after_blocking_tools_if_requested(
                            blocking_tool_response, chat_id
                        )
                        followup_scheduled = True
                    elif self._maybe_schedule_no_reply_followup_from_tool_response(
                        blocking_tool_response,
                        chat_id,
                        first_message.chat_name,
                        first_message.sender_id,
                        first_message.sender_name,
                        first_message.config_id,
                        first_message.chat_type,
                        group_id=(tool_execution_request or {}).get("group_id", ""),
                    ):
                        followup_scheduled = True
                else:
                    api_logger.error(f"后台大模型回复发送失败: {result.error}")
                    followup_scheduled = False

                if tool_execution_request and not requires_tool_result:
                    n_nb = len(tool_execution_request.get("tool_calls", []))
                    if result.success:
                        api_logger.info(
                            f"[_send_llm_reply_async_batch] 开始执行 {n_nb} 个非阻塞工具..."
                        )
                    else:
                        api_logger.info(
                            f"[_send_llm_reply_async_batch] 回复未成功发送，仍执行 {n_nb} 个非阻塞工具"
                        )
                    try:
                        nb_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async_batch",
                        )
                        if not followup_scheduled:
                            self._maybe_schedule_no_reply_followup_from_tool_response(
                                nb_tool_response,
                                chat_id,
                                first_message.chat_name,
                                first_message.sender_id,
                                first_message.sender_name,
                                first_message.config_id,
                                first_message.chat_type,
                                group_id=tool_execution_request.get("group_id", ""),
                            )
                    except Exception as e:
                        api_logger.error(f"[_send_llm_reply_async_batch] 工具执行异常: {e}", exc_info=True)
            else:
                api_logger.warning(f"后台大模型回复失败: {llm_result.get('error', '未知错误')}")
                
        except Exception as e:
            api_logger.error(f"[_send_llm_reply_async_batch] 后台大模型处理失败: {e}", exc_info=True)
        finally:
            # 释放群组锁，允许下一个消息处理
            group_lock.release()
            api_logger.info(f"[_send_llm_reply_async_batch] 已释放群组锁 - 聊天配置ID: {chat_id}")
    
    def _send_llm_reply_async(self, message: MessageCreate, group_config: Dict[str, Any]):
        """在后台线程中处理大模型回复并发送消息（单条消息）
        
        注意：此方法会获取群组锁，确保同一群组的消息按顺序处理，
        避免并发处理导致聊天记录不完整的问题。
        """
        # 获取群组锁，确保同一群组的消息按顺序处理
        group_lock = self._get_group_lock(message.chat_id)
        
        api_logger.info(f"[_send_llm_reply_async] 等待群组锁 - 聊天配置ID: {message.chat_id}")
        
        # 获取锁（阻塞直到获取到锁）
        group_lock.acquire()
        try:
            api_logger.info(f"[_send_llm_reply_async] 已获取群组锁，开始处理 - 聊天配置ID: {message.chat_id}")
            
            intelligent_reply_service = self.intelligent_reply_service
            
            # 检查智能回复服务是否可用
            if intelligent_reply_service is None:
                api_logger.warning("智能回复服务未初始化，无法处理大模型回复")
                return  # 这里return会在finally块中释放锁
            
            # 处理图片消息的content格式
            processed_message = message.content
            if message.message_type == MessageType.IMAGE:
                processed_message = f"[图片消息]{message.content}"

            llm_result = self._run_coroutine_in_new_loop(
                intelligent_reply_service._llm_reply(
                    message=processed_message,
                    group_config=group_config,
                    user_id=message.sender_id,
                    user_name=message.sender_name,
                )
            )
            
            api_logger.info(f"[_send_llm_reply_async] 大模型处理完成，准备释放锁 - 聊天配置ID: {message.chat_id}")
            
            if llm_result["success"]:
                reply_content = llm_result["content"]
                
                tool_execution_request = llm_result.get("metadata", {}).get("tool_execution_request")
                requires_tool_result = bool(
                    llm_result.get("metadata", {}).get("requires_tool_result")
                    or (tool_execution_request or {}).get("requires_tool_result")
                )
                blocking_tool_response = None
                second_reply = None
                if requires_tool_result and tool_execution_request:
                    api_logger.info("[_send_llm_reply_async] 触发双阶段流程，先执行工具后生成最终回复")
                    try:
                        blocking_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async",
                        )
                        tool_summary = self._build_tool_result_summary(blocking_tool_response)
                        second_reply = self._generate_followup_reply_with_tool_result(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            tool_summary=tool_summary,
                            log_prefix="_send_llm_reply_async",
                        )
                        if second_reply:
                            reply_content = second_reply
                    except Exception as e:
                        api_logger.error(f"[_send_llm_reply_async] 双阶段流程执行异常，回退首轮回复: {e}", exc_info=True)

                llm_reply_type = "text" if second_reply else llm_result.get("reply_type", "text")
                result, any_reply_sent = self._send_llm_reply_content(
                    chat_id=message.chat_id,
                    content=reply_content,
                    reply_type=llm_reply_type,
                    log_prefix="_send_llm_reply_async",
                    chat_name=message.chat_name,
                )

                if result.success:
                    api_logger.info(f"后台大模型回复发送成功: {message.chat_name}, 策略: {llm_result.get('metadata', {}).get('strategy', 'unknown')}")
                    followup_scheduled = False
                    if any_reply_sent:
                        self._schedule_no_reply_followup_after_bot_reply(
                            message.chat_id,
                            message.chat_name,
                            message.sender_id,
                            message.sender_name,
                            message.config_id,
                            message.chat_type,
                        )
                        cancel_no_reply_followup_after_blocking_tools_if_requested(
                            blocking_tool_response, message.chat_id
                        )
                        followup_scheduled = True
                    elif self._maybe_schedule_no_reply_followup_from_tool_response(
                        blocking_tool_response,
                        message.chat_id,
                        message.chat_name,
                        message.sender_id,
                        message.sender_name,
                        message.config_id,
                        message.chat_type,
                        group_id=(tool_execution_request or {}).get("group_id", ""),
                    ):
                        followup_scheduled = True
                else:
                    api_logger.error(f"后台大模型回复发送失败: {result.error}")
                    followup_scheduled = False

                if tool_execution_request and not requires_tool_result:
                    n_nb = len(tool_execution_request.get("tool_calls", []))
                    if result.success:
                        api_logger.info(
                            f"[_send_llm_reply_async] 开始执行 {n_nb} 个非阻塞工具..."
                        )
                    else:
                        api_logger.info(
                            f"[_send_llm_reply_async] 回复未成功发送，仍执行 {n_nb} 个非阻塞工具"
                        )
                    try:
                        nb_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async",
                        )
                        if not followup_scheduled:
                            self._maybe_schedule_no_reply_followup_from_tool_response(
                                nb_tool_response,
                                message.chat_id,
                                message.chat_name,
                                message.sender_id,
                                message.sender_name,
                                message.config_id,
                                message.chat_type,
                                group_id=tool_execution_request.get("group_id", ""),
                            )
                    except Exception as e:
                        api_logger.error(f"[_send_llm_reply_async] 工具执行异常: {e}", exc_info=True)
            else:
                api_logger.warning(f"后台大模型回复失败: {llm_result.get('error', '未知错误')}")
                
        except Exception as e:
            api_logger.error(f"[_send_llm_reply_async] 后台大模型处理失败: {e}", exc_info=True)
        finally:
            # 释放群组锁，允许下一个消息处理
            group_lock.release()
            api_logger.info(f"[_send_llm_reply_async] 已释放群组锁 - 聊天配置ID: {message.chat_id}")
    
    def _should_use_keyword_reply(self, message: MessageCreate) -> bool:
        """检查是否应该使用关键词回复"""
        if message.chat_type == ChatType.GROUP:
            group = self.group_repo.get_by_group_id(message.chat_id)
            return True # group and group.keywords_enabled
        return True  # 好友聊天默认启用关键词回复
    
    def _should_use_faq_reply(self, message: MessageCreate) -> bool:
        """检查是否应该使用FAQ回复"""
        if message.chat_type == ChatType.GROUP:
            group = self.group_repo.get_by_group_id(message.chat_id)
            return True # group and group.faq_enabled
        return True  # 好友聊天默认启用FAQ回复
    
    def _get_keyword_reply(self, message: MessageCreate) -> Optional[str]:
        """获取关键词回复"""
        try:
            from schemas.keyword import KeywordSearchRequest
            
            search_request = KeywordSearchRequest(
                text=message.content,
                limit=1,
                enabled_only=True
            )
            
            matches = self.keyword_service.search_text(search_request)
            if matches:
                return matches[0].reply_content
            
        except Exception as e:
            api_logger.error(f"关键词匹配失败: {e}")
        
        return None
    
    def _get_faq_reply(self, message: MessageCreate) -> Optional[str]:
        """获取FAQ回复"""
        try:
            from schemas.faq import FAQSearchRequest
            
            # 处理图片消息的content格式
            processed_message = message.content
            if message.message_type == MessageType.IMAGE:
                processed_message = f"[图片消息]"
            
            api_logger.info(f"开始FAQ匹配 - 消息内容: '{processed_message}'")
            api_logger.info(f"消息来源: {message.chat_id} (类型: {message.chat_type})")
            
            search_request = FAQSearchRequest(
                query=processed_message,
                limit=1
            )
            
            api_logger.debug(f"FAQ搜索请求参数: {search_request}")
            
            search_response = self.faq_service.search_faq(search_request)
            
            if search_response:
                best_match = search_response[0]
                api_logger.info(f"FAQ匹配成功 - ID: {best_match.faq_id}, 相似度: {best_match.similarity:.3f}, 置信度: {best_match.confidence:.3f}")
                api_logger.info(f"匹配问题: '{best_match.question}'")
                api_logger.info(f"匹配答案: '{best_match.answer[:100]}{'...' if len(best_match.answer) > 100 else ''}'")
                return best_match.answer
            else:
                api_logger.info(f"FAQ匹配失败 - 未找到匹配的FAQ")
            
        except Exception as e:
            api_logger.error(f"FAQ匹配异常: {e}", exc_info=True)
        
        return None
    
    # 统计分析

    _EXCLUDED_CUSTOMER_SENDERS = frozenset({"self", "system", "base", ""})

    @staticmethod
    def _normalize_customer_key(
        config_id: int,
        sender_id: Optional[str],
        sender_name: Optional[str],
    ) -> Optional[str]:
        sid = (sender_id or "").strip()
        sname = (sender_name or "").strip()
        if sid in WeChatService._EXCLUDED_CUSTOMER_SENDERS:
            sid = ""
        if sname in WeChatService._EXCLUDED_CUSTOMER_SENDERS:
            sname = ""
        key = sid or sname
        if not key:
            return None
        return f"{config_id}:{key.lower()}"

    @staticmethod
    def _private_chat_customer_key(config_id: int, target_name: str) -> str:
        name = (target_name or "").strip().lower()
        return f"{config_id}:private:{name}"

    @staticmethod
    def _is_private_chat_group(group: Optional[WeChatGroup]) -> bool:
        if group is None:
            return False
        mc = group.member_count
        return mc is None or mc <= 2

    @staticmethod
    def _utc_date_key(value: datetime) -> str:
        return local_date_key(value)

    @staticmethod
    def _resolve_stats_account_type(
        db: Session,
        config_id: Optional[int],
        account_type: Optional[str],
    ) -> Optional[str]:
        if config_id is not None:
            config = db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
            return config.account_type if config else None
        return account_type

    @staticmethod
    def _uses_direction_for_bot_stats(account_type: Optional[str]) -> bool:
        return account_type in ("official", "xianyu")

    @staticmethod
    def _system_message_excluded():
        return WeChatMessage.message_type != MessageType.SYSTEM.value

    def _group_query(
        self,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ):
        query = self.db.query(WeChatGroup)
        if config_id is not None:
            query = query.filter(WeChatGroup.config_id == config_id)
        elif account_type:
            query = query.join(
                WeChatConfig, WeChatGroup.config_id == WeChatConfig.id
            ).filter(WeChatConfig.account_type == account_type)
        return query

    def _message_query(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ):
        query = self.db.query(WeChatMessage).filter(
            WeChatMessage.timestamp >= start,
            WeChatMessage.timestamp < end,
        )
        if config_id is not None:
            query = query.filter(WeChatMessage.config_id == config_id)
        elif account_type:
            query = query.join(
                WeChatConfig, WeChatMessage.config_id == WeChatConfig.id
            ).filter(WeChatConfig.account_type == account_type)
        return query

    def _bot_message_filter(self, account_type: Optional[str]):
        if self._uses_direction_for_bot_stats(account_type):
            return WeChatMessage.direction == MessageDirection.OUTGOING.value
        return WeChatMessage.sender_id == "self"

    def _customer_message_filter(self, account_type: Optional[str]):
        if self._uses_direction_for_bot_stats(account_type):
            return WeChatMessage.direction == MessageDirection.INCOMING.value
        return and_(
            WeChatMessage.sender_id != "self",
            WeChatMessage.sender_id.notin_(("system", "base")),
        )

    def _count_bot_messages(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ) -> int:
        resolved = self._resolve_stats_account_type(self.db, config_id, account_type)
        query = self._message_query(start, end, config_id, account_type).filter(
            self._system_message_excluded(),
            self._bot_message_filter(resolved),
        )
        return query.count()

    def _count_customer_messages(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ) -> int:
        resolved = self._resolve_stats_account_type(self.db, config_id, account_type)
        query = self._message_query(start, end, config_id, account_type).filter(
            self._system_message_excluded(),
            self._customer_message_filter(resolved),
        )
        return query.count()

    def _build_top_groups_from_messages(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """按统计时间范围内 wechat_messages 聚合成会话排行。"""
        msg_count = func.count(WeChatMessage.id).label("message_count")
        rows = (
            self._message_query(start, end, config_id, account_type)
            .filter(
                WeChatMessage.group_id.isnot(None),
                WeChatMessage.group_id != "",
            )
            .with_entities(WeChatMessage.group_id, msg_count)
            .group_by(WeChatMessage.group_id)
            .order_by(desc(msg_count))
            .limit(limit)
            .all()
        )
        if not rows:
            return []

        group_ids = [row[0] for row in rows]
        groups = {
            g.group_id: g
            for g in self.db.query(WeChatGroup)
            .filter(WeChatGroup.group_id.in_(group_ids))
            .all()
        }

        return [
            {
                "group_id": group_id,
                "group_name": groups[group_id].group_name
                if group_id in groups
                else group_id,
                "message_count": int(count),
            }
            for group_id, count in rows
        ]

    def _broadcast_queue_query(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ):
        query = (
            self.db.query(BroadcastMessageQueue)
            .join(
                BroadcastConfig,
                BroadcastMessageQueue.broadcast_config_id == BroadcastConfig.id,
            )
            .filter(
                BroadcastMessageQueue.status == "completed",
                BroadcastMessageQueue.completed_at >= start,
                BroadcastMessageQueue.completed_at < end,
            )
        )
        if config_id is not None:
            query = query.filter(BroadcastConfig.config_id == config_id)
        elif account_type:
            query = query.join(
                WeChatConfig, BroadcastConfig.config_id == WeChatConfig.id
            ).filter(WeChatConfig.account_type == account_type)
        return query

    def _load_group_name_map(
        self,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ) -> Dict[str, WeChatGroup]:
        groups = self._group_query(config_id, account_type).all()
        name_map: Dict[str, WeChatGroup] = {}
        for group in groups:
            name_map[group.group_name] = group
            name_map[group.group_id] = group
        return name_map

    def _count_broadcast_recipients(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ) -> int:
        query = self._broadcast_queue_query(start, end, config_id, account_type)

        total = 0
        for item in query.all():
            result = item.result if isinstance(item.result, dict) else {}
            success_count = result.get("success_count")
            if isinstance(success_count, int):
                total += max(success_count, 0)
            elif item.target_groups:
                total += len(item.target_groups)
        return total

    def _collect_private_broadcast_interactions(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int],
        group_name_map: Dict[str, WeChatGroup],
        account_type: Optional[str] = None,
    ) -> Dict[str, Set[str]]:
        daily: Dict[str, Set[str]] = {}
        queue_query = self._broadcast_queue_query(start, end, config_id, account_type)
        query = queue_query.add_entity(BroadcastConfig)

        for item, bc in query.all():
            if item.completed_at is None:
                continue
            day_key = self._utc_date_key(item.completed_at)
            if not day_key:
                continue
            daily.setdefault(day_key, set())

            result = item.result if isinstance(item.result, dict) else {}
            result_items = result.get("results")
            if isinstance(result_items, list) and result_items:
                for row in result_items:
                    if not isinstance(row, dict) or not row.get("success"):
                        continue
                    target_name = row.get("group_name") or row.get("target_name") or ""
                    group = group_name_map.get(target_name)
                    if self._is_private_chat_group(group):
                        daily[day_key].add(
                            self._private_chat_customer_key(bc.config_id, target_name)
                        )
                continue

            for target_name in item.target_groups or []:
                group = group_name_map.get(target_name)
                if self._is_private_chat_group(group):
                    daily[day_key].add(
                        self._private_chat_customer_key(bc.config_id, target_name)
                    )
        return daily

    def get_activity_stats(
        self,
        start: datetime,
        end: datetime,
        config_id: Optional[int] = None,
        account_type: Optional[str] = None,
    ) -> WeChatActivityStats:
        from utils.auto_add_friends_config_manager import get_auto_add_friends_config_manager
        from utils.auto_accept_friend_history_manager import get_auto_accept_friend_history_manager

        resolved_type = self._resolve_stats_account_type(self.db, config_id, account_type)
        group_name_map = self._load_group_name_map(config_id, account_type)

        reply_users: Set[str] = set()
        daily_interactions: Dict[str, Set[str]] = {}

        customer_query = self._message_query(start, end, config_id, account_type).filter(
            self._system_message_excluded(),
            self._customer_message_filter(resolved_type),
        )
        for msg in customer_query.all():
            customer_key = self._normalize_customer_key(
                msg.config_id, msg.sender_id, msg.sender_name
            )
            if not customer_key:
                continue
            reply_users.add(customer_key)
            day_key = self._utc_date_key(msg.timestamp)
            if day_key:
                daily_interactions.setdefault(day_key, set()).add(customer_key)

        broadcast_daily = self._collect_private_broadcast_interactions(
            start, end, config_id, group_name_map, account_type
        )
        for day_key, keys in broadcast_daily.items():
            daily_interactions.setdefault(day_key, set()).update(keys)

        all_interaction_users: Set[str] = set(reply_users)
        for keys in broadcast_daily.values():
            all_interaction_users.update(keys)

        include_wechat_ops = resolved_type in (None, "personal")
        auto_add = (
            get_auto_add_friends_config_manager().count_history(
                start, end, success_only=True
            )
            if include_wechat_ops
            else 0
        )
        auto_accept = (
            get_auto_accept_friend_history_manager().count_history(
                start, end, success_only=True, config_id=config_id
            )
            if include_wechat_ops
            else 0
        )

        return WeChatActivityStats(
            broadcast_recipients=self._count_broadcast_recipients(
                start, end, config_id, account_type
            ),
            customer_reply_users=len(reply_users),
            auto_add_friends=auto_add,
            auto_accept_friends=auto_accept,
            chat_interaction_users=len(all_interaction_users),
            daily_chat_interactions={
                day: len(keys) for day, keys in sorted(daily_interactions.items())
            },
            auto_reply_message_count=self._count_bot_messages(
                start, end, config_id, account_type
            ),
            customer_message_count=self._count_customer_messages(
                start, end, config_id, account_type
            ),
        )

    def get_group_stats(
        self,
        config_id: Optional[int] = None,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        account_type: Optional[str] = None,
    ) -> GroupStats:
        """获取群组统计"""
        try:
            if start is None or end is None:
                start, end = local_day_range()
            else:
                start = ensure_utc_aware(start) or local_day_range()[0]
                end = ensure_utc_aware(end) or local_day_range()[1]

            group_query = self._group_query(config_id, account_type)
            total_groups = group_query.count()
            active_groups = group_query.filter(WeChatGroup.status == "active").count()

            total_members = (
                group_query.with_entities(func.sum(WeChatGroup.member_count)).scalar() or 0
            )

            msg_base = self._message_query(start, end, config_id, account_type)
            total_messages = msg_base.count()
            today_messages = total_messages

            top_groups = self._build_top_groups_from_messages(
                start, end, config_id, account_type, limit=50
            )

            message_trends: Dict[str, int] = {}
            day_cursor = local_day_start(start)
            while day_cursor < end:
                next_day = day_cursor + timedelta(days=1)
                bucket_end = next_day if next_day < end else end
                count = self._message_query(
                    day_cursor, bucket_end, config_id, account_type
                ).count()
                message_trends[local_date_key(day_cursor)] = count
                day_cursor = next_day

            activity_stats = self.get_activity_stats(
                start, end, config_id, account_type
            )

            return GroupStats(
                total_groups=total_groups,
                active_groups=active_groups,
                total_members=total_members,
                total_messages=total_messages,
                today_messages=today_messages,
                top_groups=top_groups,
                message_trends=message_trends,
                activity_stats=activity_stats,
            )

        except Exception as e:
            api_logger.error(f"获取群组统计失败: {e}")
            raise
    
    # 配置管理
    
    def get_configs(self, page: int = 1, size: int = 10, status: Optional[str] = None, account_type: Optional[str] = None) -> WeChatConfigList:
        """获取微信配置列表"""
        try:
            skip = (page - 1) * size
            filters = {}
            if status:
                filters["status"] = status
            if account_type:
                filters["account_type"] = account_type
            
            configs = self.config_repo.get_multi(skip=skip, limit=size, filters=filters)
            total = self.config_repo.count(filters=filters)
            
            config_list = []
            for config in configs:
                config_list.append(WeChatConfigInDB(
                    id=config.id,
                    name=config.name,
                    description=config.description,
                    account_type=config.account_type,
                    wxid=config.wxid,
                    nickname=config.nickname,
                    avatar=config.avatar,
                    auto_reply_enabled=config.auto_reply_enabled,
                    keyword_detection_enabled=config.keyword_detection_enabled,
                    faq_enabled=config.faq_enabled,
                    llm_enabled=config.llm_enabled,
                    status=config.status,
                    connection_status=config.connection_status,
                    last_heartbeat=config.last_heartbeat,
                    work_time_start=config.work_time_start,
                    work_time_end=config.work_time_end,
                    stats=config.stats,
                    created_at=config.created_at,
                    updated_at=config.updated_at
                ))
            
            return WeChatConfigList(
                configs=config_list,
                total=total,
                page=page,
                size=size,
                has_next=skip + size < total
            )
        except Exception as e:
            api_logger.error(f"获取微信配置列表失败: {e}")
            raise
    
    def get_system_config(self) -> Optional[WeChatSystemConfigInDB]:
        """获取微信系统配置"""
        try:
            config_manager = get_config_manager(self.db)
            
            # 定义微信配置的默认值
            default_config = WECHAT_SYSTEM_CONFIG_DEFAULTS.copy()
            
            # 从统一配置系统获取配置值
            config_data = {}
            for key, default_value in default_config.items():
                config_key = f"wechat.{key}"
                value = config_manager.get_config(config_key, default_value)
                config_data[key] = value
            
            # 创建配置对象
            config = WeChatSystemConfigInDB(
                id=1,  # 使用固定ID，因为微信系统配置通常只有一条记录
                created_at=utc_now(),
                updated_at=utc_now(),
                **config_data
            )
            
            return config
        except Exception as e:
            api_logger.error(f"获取微信系统配置失败: {e}")
            return None
    
    def update_system_config(self, config_data: WeChatSystemConfigUpdate) -> Optional[WeChatSystemConfigInDB]:
        """更新微信系统配置"""
        try:
            config_manager = get_config_manager(self.db)
            
            # 获取更新数据
            update_data = config_data.dict(exclude_unset=True)
            
            # 检查是否需要创建默认监听群组
            if update_data.get('monitor_all_groups') is True:
                self._ensure_default_monitor_group()
            
            # 更新每个配置项
            for field, value in update_data.items():
                config_key = f"wechat.{field}"
                success = config_manager.set_config(
                    key=config_key,
                    value=value,
                    user_id=1,  # 使用系统用户ID
                    reason=f"更新微信系统配置: {field}"
                )
                if not success:
                    api_logger.error(f"更新配置失败: {config_key}")
                    return None
            
            # 若本次保存将 message_callback_url 设为非空，按需启动回调 worker
            if update_data.get("message_callback_url") and str(update_data.get("message_callback_url", "")).strip():
                self._start_callback_worker()
            
            # 返回更新后的配置
            return self.get_system_config()
            
        except Exception as e:
            api_logger.error(f"更新微信系统配置失败: {e}")
            raise
    
    def _ensure_default_monitor_group(self):
        """确保默认监听群组存在"""
        try:
            default_group_id = DEFAULT_MONITOR_GROUP_ID
            default_group_name = "__回复所有人消息配置__"
            
            # 检查是否已存在默认监听群组
            existing_group = self.group_repo.get_by_group_id(default_group_id)
            
            if existing_group:
                api_logger.info(f"默认监听群组已存在: {existing_group.group_name}")
                return
            
            # 创建默认监听群组
            from schemas.wechat import GroupCreate
            
            group_data = GroupCreate(
                group_id=default_group_id,
                group_name=default_group_name,
                group_owner=default_group_id,
                config_id=1,  # 使用默认配置ID
                max_member_count=500,
                status="active",
                enabled=True,
                auto_reply_enabled=True,
                keyword_detection_enabled=True,
                faq_enabled=True,
                llm_enabled=False,
                description="系统自动创建的默认监听群组，用于全局监听配置"
            )
            
            created_group = self.create_group(group_data)
            api_logger.info(f"已创建默认监听群组: {created_group.group_name} (ID: {created_group.group_id})")
            
        except Exception as e:
            api_logger.error(f"确保默认监听群组存在时发生错误: {e}")
            # 不抛出异常，避免影响主流程
    
    def reset_system_config(self) -> WeChatSystemConfigInDB:
        """重置微信系统配置为默认值"""
        try:
            config_manager = get_config_manager(self.db)
            
            # 定义默认配置值
            default_config = WECHAT_SYSTEM_CONFIG_DEFAULTS.copy()
            
            # 重置每个配置项为默认值
            for field, default_value in default_config.items():
                config_key = f"wechat.{field}"
                success = config_manager.set_config(
                    key=config_key,
                    value=default_value,
                    user_id=1,  # 使用系统用户ID
                    reason=f"重置微信系统配置为默认值: {field}"
                )
                if not success:
                    api_logger.error(f"重置配置失败: {config_key}")
                    return None
            
            # 清除配置缓存以确保获取最新值
            config_manager.clear_cache()
            
            # 返回重置后的配置
            return self.get_system_config()
            
        except Exception as e:
            api_logger.error(f"重置微信系统配置失败: {e}")
            raise
    
    def create_config(self, config: WeChatConfigCreate) -> WeChatConfigInDB:
        """创建微信配置"""
        try:
            config_data = config.dict()
            created_config = self.config_repo.create(config_data)
            
            # 闲鱼账号创建时，自动创建默认宝贝聊天配置
            if created_config.account_type == 'xianyu':
                self._create_default_xianyu_group(created_config)
            
            return WeChatConfigInDB(
                id=created_config.id,
                name=created_config.name,
                description=created_config.description,
                account_type=created_config.account_type,
                wxid=created_config.wxid,
                nickname=created_config.nickname,
                avatar=created_config.avatar,
                auto_reply_enabled=created_config.auto_reply_enabled,
                keyword_detection_enabled=created_config.keyword_detection_enabled,
                faq_enabled=created_config.faq_enabled,
                llm_enabled=created_config.llm_enabled,
                status=created_config.status,
                connection_status=created_config.connection_status,
                last_heartbeat=created_config.last_heartbeat,
                work_time_start=created_config.work_time_start,
                work_time_end=created_config.work_time_end,
                stats=created_config.stats,
                created_at=created_config.created_at,
                updated_at=created_config.updated_at
            )
        except Exception as e:
            api_logger.error(f"创建微信配置失败: {e}")
            self.db.rollback()
            raise
    
    def _create_default_xianyu_group(self, config: WeChatConfig):
        """为闲鱼账号创建默认宝贝聊天配置"""
        try:
            from models.wechat_group import WeChatGroup
            default_group = WeChatGroup(
                config_id=config.id,
                group_id=f"xianyu_default_{config.id}",
                group_name=f"{config.name} - 默认配置",
                auto_reply_enabled=config.auto_reply_enabled,
                keyword_detection_enabled=True,
                faq_enabled=True,
                llm_enabled=True,
                status="active",
                message_save_enabled=True,
                message_save_type="database",
                message_save_scope="all",
                context_config={
                    "max_history_messages": 15,
                    "llm_message_merge_delay_seconds": 3,
                    "no_reply_timeout_minutes": 0,
                    "no_reply_followup_max_count": 1,
                },
            )
            self.db.add(default_group)
            self.db.commit()
            api_logger.info(f"已为闲鱼配置 {config.id} 创建默认宝贝聊天配置")
        except Exception as e:
            api_logger.error(f"创建闲鱼默认宝贝聊天配置失败: {e}")
            self.db.rollback()
    
    def get_config_by_id(self, config_id: int) -> Optional[WeChatConfigInDB]:
        """根据ID获取微信配置"""
        try:
            config = self.config_repo.get(config_id)
            if not config:
                return None
            
            return WeChatConfigInDB(
                id=config.id,
                name=config.name,
                description=config.description,
                account_type=config.account_type,
                wxid=config.wxid,
                nickname=config.nickname,
                avatar=config.avatar,
                auto_reply_enabled=config.auto_reply_enabled,
                keyword_detection_enabled=config.keyword_detection_enabled,
                faq_enabled=config.faq_enabled,
                llm_enabled=config.llm_enabled,
                status=config.status,
                connection_status=config.connection_status,
                last_heartbeat=config.last_heartbeat,
                work_time_start=config.work_time_start,
                work_time_end=config.work_time_end,
                stats=config.stats,
                created_at=config.created_at,
                updated_at=config.updated_at
            )
        except Exception as e:
            api_logger.error(f"获取微信配置失败: {e}")
            raise
    
    def update_config_by_id(self, config_id: int, config: WeChatConfigUpdate) -> Optional[WeChatConfigInDB]:
        """更新微信配置"""
        try:
            existing_config = self.config_repo.get(config_id)
            if not existing_config:
                return None
            
            update_data = config.dict(exclude_unset=True)
            
            # 处理配置字段，将它们存储在stats中
            friend_auto_reply_config = update_data.pop('friend_auto_reply_config', None)
            auto_group_config = update_data.pop('auto_group_config', None)
            auto_join_group_config = update_data.pop('auto_join_group_config', None)
            xianyu_item_filter = update_data.pop('xianyu_item_filter', None)

            # 更新stats字段
            if friend_auto_reply_config is not None or auto_group_config is not None or auto_join_group_config is not None or xianyu_item_filter is not None:
                # 确保stats是一个字典
                if existing_config.stats is None:
                    existing_config.stats = {}
                elif not isinstance(existing_config.stats, dict):
                    existing_config.stats = {}
                else:
                    # 创建一个新的字典副本，避免直接修改可能影响其他引用
                    existing_config.stats = dict(existing_config.stats)
                
                if friend_auto_reply_config is not None:
                    # 处理friend_auto_reply_config
                    if isinstance(friend_auto_reply_config, dict):
                        # 如果已经是字典，直接使用
                        existing_config.stats['friend_auto_reply_config'] = friend_auto_reply_config
                    elif hasattr(friend_auto_reply_config, 'dict'):
                        # 如果是Pydantic模型，转换为字典
                        existing_config.stats['friend_auto_reply_config'] = friend_auto_reply_config.dict()
                    else:
                        # 其他情况，尝试直接使用
                        existing_config.stats['friend_auto_reply_config'] = friend_auto_reply_config
                    api_logger.debug(f"更新friend_auto_reply_config: {existing_config.stats['friend_auto_reply_config']}")
                
                if auto_group_config is not None:
                    # 处理auto_group_config
                    if isinstance(auto_group_config, dict):
                        # 如果已经是字典，直接使用
                        existing_config.stats['auto_group_config'] = auto_group_config
                    elif hasattr(auto_group_config, 'dict'):
                        # 如果是Pydantic模型，转换为字典
                        existing_config.stats['auto_group_config'] = auto_group_config.dict()
                    else:
                        # 其他情况，尝试直接使用
                        existing_config.stats['auto_group_config'] = auto_group_config
                    api_logger.debug(f"更新auto_group_config: {existing_config.stats['auto_group_config']}")

                if auto_join_group_config is not None:
                    # 处理auto_join_group_config
                    if isinstance(auto_join_group_config, dict):
                        # 如果已经是字典，直接使用
                        existing_config.stats['auto_join_group_config'] = auto_join_group_config
                    elif hasattr(auto_join_group_config, 'dict'):
                        # 如果是Pydantic模型，转换为字典
                        existing_config.stats['auto_join_group_config'] = auto_join_group_config.dict()
                    else:
                        # 其他情况，尝试直接使用
                        existing_config.stats['auto_join_group_config'] = auto_join_group_config
                    api_logger.debug(f"更新auto_join_group_config: {existing_config.stats['auto_join_group_config']}")

                if xianyu_item_filter is not None:
                    if isinstance(xianyu_item_filter, dict):
                        merged_xianyu_item_filter = dict(xianyu_item_filter)
                    elif hasattr(xianyu_item_filter, 'dict'):
                        merged_xianyu_item_filter = xianyu_item_filter.dict()
                    else:
                        merged_xianyu_item_filter = xianyu_item_filter
                    if not isinstance(merged_xianyu_item_filter, dict):
                        merged_xianyu_item_filter = {}
                    merged_xianyu_item_filter.setdefault('filter_mode', 'none')
                    merged_xianyu_item_filter.setdefault('item_ids', [])
                    merged_xianyu_item_filter.setdefault('auto_restart_enabled', True)
                    merged_xianyu_item_filter.setdefault('auto_restart_interval_hours', 48)
                    existing_config.stats['xianyu_item_filter'] = merged_xianyu_item_filter
                    api_logger.debug(f"更新xianyu_item_filter: {existing_config.stats['xianyu_item_filter']}")
                
                # 将stats加入update_data
                update_data['stats'] = existing_config.stats
                api_logger.debug(f"更新后的stats: {update_data['stats']}")
            
            updated_config = self.config_repo.update(existing_config, update_data)
            
            return WeChatConfigInDB(
                id=updated_config.id,
                name=updated_config.name,
                description=updated_config.description,
                account_type=updated_config.account_type,
                wxid=updated_config.wxid,
                nickname=updated_config.nickname,
                avatar=updated_config.avatar,
                auto_reply_enabled=updated_config.auto_reply_enabled,
                keyword_detection_enabled=updated_config.keyword_detection_enabled,
                faq_enabled=updated_config.faq_enabled,
                llm_enabled=updated_config.llm_enabled,
                status=updated_config.status,
                connection_status=updated_config.connection_status,
                last_heartbeat=updated_config.last_heartbeat,
                work_time_start=updated_config.work_time_start,
                work_time_end=updated_config.work_time_end,
                stats=updated_config.stats,
                created_at=updated_config.created_at,
                updated_at=updated_config.updated_at
            )
        except Exception as e:
            api_logger.error(f"更新微信配置失败: {e}")
            self.db.rollback()
            raise
    
    def delete_config_by_id(self, config_id: int) -> bool:
        """删除微信配置"""
        try:
            existing_config = self.config_repo.get(config_id)
            if not existing_config:
                return False
            
            self.config_repo.delete(config_id)
            api_logger.info(f"删除微信配置成功: {config_id}")
            return True
        except Exception as e:
            api_logger.error(f"删除微信配置失败: {e}")
            self.db.rollback()
            return False
    
  
    def toggle_auto_reply(self, enabled: bool):
        """切换自动回复状态"""
        self._auto_reply_enabled = enabled
        api_logger.info(f"自动回复已{'启用' if enabled else '禁用'}")
    
    # 监听控制方法
    
    def start_listening(self, listenMode: str = None) -> bool:
        """启动消息监听"""
        try:
            # 获取系统配置
            system_config = self.get_system_config()
            monitor_excluded_groups = system_config.monitor_excluded_groups if system_config else []
            monitor_muted_groups = system_config.monitor_muted_groups if system_config else False
            monitor_only_groups = system_config.monitor_only_groups if system_config else None
            
            # 如果没有指定监听模式，根据系统配置自动选择
            if listenMode is None:
                if system_config and system_config.monitor_all_groups:
                    listenMode = "polling"
                    api_logger.info("根据系统配置，自动选择polling监听模式")
                else:
                    listenMode = "chat"
                    api_logger.info("根据系统配置，自动选择chat监听模式")
            
            # 获取需要监听的群组
            enabled_groups = self.group_repo.get_enabled_groups()
            # 过滤掉DEFAULT_MONITOR_GROUP_ID特殊群组
            enabled_groups = [group for group in enabled_groups if group.group_id != DEFAULT_MONITOR_GROUP_ID]
            api_logger.info(f"启动监听，找到 {len(enabled_groups)} 个需要监听的群组（已排除{DEFAULT_MONITOR_GROUP_ID}）")
            api_logger.info(f"monitor_muted_groups: {monitor_muted_groups}")
            api_logger.info(f"monitor_only_groups: {monitor_only_groups}")
            
            success = wechat_wrapper.start_listening(
                enabled_groups, 
                listenMode, 
                excluded_groups=monitor_excluded_groups,
                monitor_muted_groups=monitor_muted_groups,
                monitor_only_groups=monitor_only_groups
            )
            if success:
                api_logger.info(f"微信消息监听已启动，模式: {listenMode}")
            else:
                api_logger.error("启动微信消息监听失败")
            return success
        except Exception as e:
            api_logger.error(f"启动消息监听失败: {e}", exc_info=True)
            return False
    
    def stop_listening(self) -> bool:
        """停止消息监听"""
        try:
            wechat_wrapper.stop_listening()
            api_logger.info("微信消息监听已停止")
            return True
        except Exception as e:
            api_logger.error(f"停止消息监听失败: {e}")
            return False
    
    def is_listening(self) -> bool:
        """检查是否正在监听"""
        try:
            return wechat_wrapper.is_listening()
        except Exception as e:
            api_logger.error(f"检查监听状态失败: {e}")
            return False
    
    # 健康检查方法
    
    def health_check(self) -> Dict[str, Any]:
        """健康检查"""
        try:
            status = self.get_wechat_status()
            is_listening = self.is_listening()
            
            return {
                "wechat_connected": status.status.value == "connected",
                "listening_active": is_listening,
                "groups_count": status.groups_count,
                "friends_count": status.friends_count,
                "auto_reply_enabled": self._auto_reply_enabled,
                "timestamp": utc_now().isoformat()
            }
            
        except Exception as e:
            api_logger.error(f"健康检查失败: {e}")
            return {
                "error": str(e),
                "timestamp": utc_now().isoformat()
            }

    # 群发配置管理方法

    def get_broadcast_configs(
        self,
        skip: int = 0,
        limit: int = 20,
        config_id: Optional[int] = None,
        name: Optional[str] = None,
        status: Optional[str] = None,
        group_name: Optional[str] = None
    ) -> Tuple[List[BroadcastConfig], int]:
        """获取群发配置列表"""
        try:
            query = self.db.query(BroadcastConfig)
            
            if config_id is not None:
                query = query.filter(BroadcastConfig.config_id == config_id)
            
            if name:
                query = query.filter(BroadcastConfig.name.ilike(f"%{name}%"))
            
            if status:
                query = query.filter(BroadcastConfig.status == status)
            
            group_needle = (group_name or "").strip() or None
            if group_needle is not None:
                ordered = query.order_by(desc(BroadcastConfig.id)).all()
                ordered = [
                    c
                    for c in ordered
                    if broadcast_config_matches_group_name(group_needle, c.group_names)
                ]
                total = len(ordered)
                configs = ordered[skip : skip + limit]
            else:
                total = query.count()
                configs = query.offset(skip).limit(limit).all()
            
            # 处理现有记录中可能缺失的datetime字段并更新数据库
            current_time = utc_now()
            updated_configs = []
            
            for config in configs:
                needs_update = False
                if config.created_at is None:
                    config.created_at = current_time
                    needs_update = True
                if config.updated_at is None:
                    config.updated_at = current_time
                    needs_update = True
                
                # 如果字段被更新，保存到数据库
                if needs_update:
                    self.db.add(config)
                    updated_configs.append(config)
            
            # 提交所有更新
            if updated_configs:
                self.db.commit()
                # 刷新所有更新的对象
                for config in updated_configs:
                    self.db.refresh(config)
            
            return configs, total
        except Exception as e:
            api_logger.error(f"获取群发配置列表失败: {e}")
            self.db.rollback()
            return [], 0

    def create_broadcast_config(self, config_data: BroadcastConfigCreate) -> BroadcastConfig:
        """创建群发配置"""
        try:
            current_time = utc_now()
            config = BroadcastConfig(
                name=config_data.name,
                description=config_data.description,
                group_names=config_data.group_names,
                config_id=config_data.config_id,
                status=config_data.status,
                scheduled_sending=config_data.scheduled_sending,
                created_at=current_time,
                updated_at=current_time
            )
            
            self.db.add(config)
            self.db.commit()
            self.db.refresh(config)
            
            api_logger.info(f"创建群发配置成功: {config.name}")
            return config
        except Exception as e:
            api_logger.error(f"创建群发配置失败: {e}")
            self.db.rollback()
            raise

    def get_broadcast_config(self, config_id: int) -> Optional[BroadcastConfig]:
        """获取群发配置详情"""
        try:
            return self.db.query(BroadcastConfig).filter(BroadcastConfig.id == config_id).first()
        except Exception as e:
            api_logger.error(f"获取群发配置详情失败: {e}")
            return None

    def update_broadcast_config(self, config_id: int, config_data: BroadcastConfigUpdate) -> Optional[BroadcastConfig]:
        """更新群发配置"""
        try:
            config = self.get_broadcast_config(config_id)
            if not config:
                return None
            
            # 更新字段
            if config_data.name is not None:
                config.name = config_data.name
            if config_data.description is not None:
                config.description = config_data.description
            if config_data.group_names is not None:
                config.group_names = config_data.group_names
            if config_data.config_id is not None:
                config.config_id = config_data.config_id
            if config_data.status is not None:
                config.status = config_data.status
            if config_data.scheduled_sending is not None:
                config.scheduled_sending = config_data.scheduled_sending
            
            config.updated_at = utc_now()
            
            self.db.commit()
            self.db.refresh(config)
            
            api_logger.info(f"更新群发配置成功: {config.name}")
            return config
        except Exception as e:
            api_logger.error(f"更新群发配置失败: {e}")
            self.db.rollback()
            return None

    def delete_broadcast_config(self, config_id: int) -> bool:
        """删除群发配置"""
        try:
            config = self.get_broadcast_config(config_id)
            if not config:
                return False
            
            self.db.delete(config)
            self.db.commit()
            
            api_logger.info(f"删除群发配置成功: {config.name}")
            return True
        except Exception as e:
            api_logger.error(f"删除群发配置失败: {e}")
            self.db.rollback()
            return False

    def send_broadcast_message(self, message_data: BroadcastMessageSend) -> BroadcastMessageResult:
        """发送群发消息"""
        try:
            # 获取群发配置
            config = self.get_broadcast_config(message_data.config_id)
            if not config:
                raise ValueError("群发配置不存在")
            
            # 获取微信配置
            wechat_config = self.get_config_by_id(config.config_id)
            if not wechat_config:
                raise ValueError("微信配置不存在")
            
            # 构建消息发送对象
            message_send = MessageSend(
                chat_id="",  # 这里需要根据群组/私聊名称查找实际的聊天配置ID
                content=message_data.content,
                message_type=MessageType(message_data.message_type),
                at_users=message_data.options.get("at_users", []) if message_data.options else []
            )
            
            # 发送消息到每个群组
            total_groups = len(config.group_names)
            success_count = 0
            failed_count = 0
            results = []
            
            for group_name in config.group_names:
                try:
                    
                    
                    # 发送消息
                    message_send.chat_id = group_name
                    result = self.send_message(message_send)
                    
                    if result.success:
                        results.append({
                            "group_name": group_name,
                            "success": True,
                            "message_id": result.message_id
                        })
                        success_count += 1
                    else:
                        results.append({
                            "group_name": group_name,
                            "success": False,
                            "error": result.error
                        })
                        failed_count += 1
                        
                except Exception as e:
                    results.append({
                        "group_name": group_name,
                        "success": False,
                        "error": str(e)
                    })
                    failed_count += 1
            
            return BroadcastMessageResult(
                success=failed_count == 0,
                total_groups=total_groups,
                success_count=success_count,
                failed_count=failed_count,
                results=results,
                timestamp=utc_now()
            )
            
        except Exception as e:
            api_logger.error(f"发送群发消息失败: {e}")
            raise

    # 群组导入导出功能
    
    def _safe_str(self, value) -> str:
        """安全地转换值为字符串，处理编码问题"""
        if value is None:
            return ''
        try:
            return str(value)
        except UnicodeEncodeError:
            return str(value).encode('utf-8', errors='ignore').decode('utf-8')
        except Exception:
            return ''

    def export_groups_to_excel(self, config_id: Optional[int] = None) -> bytes:
        """导出聊天配置数据到Excel文件"""
        try:
            # 获取群组数据
            if config_id:
                groups, _ = self.get_groups(config_id=config_id, limit=10000)
            else:
                groups, _ = self.get_groups(limit=10000)
            
            # 准备导出数据
            export_data = []
            for group in groups:
                # 处理标签字段
                tags_str = ','.join(group.tags) if group.tags else ''
                
                # 处理context_config字段
                context_config_str = ''
                if group.context_config:
                    context_config_str = self._safe_str(group.context_config)
                
                export_data.append({
                    '聊天配置ID': self._safe_str(group.group_id),
                    '群组/私聊名称': self._safe_str(group.group_name),
                    '群主': self._safe_str(group.group_owner),
                    '最大成员数': group.max_member_count or 0,
                    '当前成员数': group.member_count,
                    '群公告': self._safe_str(group.notice),
                    '状态': self._safe_str(group.status),
                    '标签': self._safe_str(tags_str),
                    '黑名单': self._safe_str(group.blacklist),
                    '自动回复': '是' if group.auto_reply_enabled else '否',
                    '关键词检测': '是' if group.keyword_detection_enabled else '否',
                    'FAQ回复': '是' if group.faq_enabled else '否',
                    'LLM回复': '是' if group.llm_enabled else '否',
                    'LLM提示词': self._safe_str(group.llm_prompt),
                    '群知识库': self._safe_str(group.knowledge_base),
                    '触发词': self._safe_str(group.trigger_word),
                    '欢迎消息1': self._safe_str(group.welcome_message),
                    '欢迎消息1类型': self._safe_str(group.welcome_message_type) or 'text',
                    '欢迎消息2': self._safe_str(group.welcome_message2),
                    '欢迎消息2类型': self._safe_str(group.welcome_message2_type) or 'text',
                    '欢迎消息3': self._safe_str(group.welcome_message3),
                    '欢迎消息3类型': self._safe_str(group.welcome_message3_type) or 'text',
                    '消息保存启用': '是' if group.message_save_enabled else '否',
                    '消息保存类型': self._safe_str(group.message_save_type) or 'database',
                    '消息保存范围': self._safe_str(group.message_save_scope) or 'all',
                    '消息保存文件名': self._safe_str(group.message_save_filename),
                    '消息保存缓存大小': group.message_save_cache_size or 10,
                    '消息保存缓存超时': group.message_save_cache_timeout or 3600,
                    '消息转发启用': '是' if group.message_forward_enabled else '否',
                    '消息转发范围': self._safe_str(group.message_forward_scope) or 'all',
                    '消息转发发送人': self._safe_str(group.message_forward_sender),
                    '消息转发目标': self._safe_str(group.message_forward_target),
                    '上下文配置': context_config_str,
                    '消息总数': group.message_count,
                    '最后消息时间': group.last_message_time.strftime('%Y-%m-%d %H:%M:%S') if group.last_message_time else '',
                    '创建时间': group.created_at.strftime('%Y-%m-%d %H:%M:%S') if hasattr(group, 'created_at') and group.created_at else '',
                    '更新时间': group.updated_at.strftime('%Y-%m-%d %H:%M:%S') if hasattr(group, 'updated_at') and group.updated_at else ''
                })
            
            # 创建Excel文件
            excel_handler = ExcelHandler()
            excel_data = excel_handler.create_excel_file(export_data, "微信群组导出.xlsx")
            
            api_logger.info(f"成功导出 {len(export_data)} 个群组数据")
            return excel_data
            
        except Exception as e:
            api_logger.error(f"导出聊天配置数据失败: {e}")
            raise
    
    def import_groups_from_excel(self, excel_data: bytes, overwrite: bool = False, skip_errors: bool = True) -> Dict[str, Any]:
        """从Excel文件导入聊天配置数据"""
        try:
            import io
            import pandas as pd
            
            # 读取Excel文件
            df = pd.read_excel(io.BytesIO(excel_data), engine='openpyxl')
            
            # 清理列名
            df.columns = df.columns.str.strip()
            # 兼容旧版导出表头（新列名存在时不覆盖，避免同表新旧两列并存时歧义）
            legacy_rename = {}
            if '群组ID' in df.columns and '聊天配置ID' not in df.columns:
                legacy_rename['群组ID'] = '聊天配置ID'
            if '群组名称' in df.columns and '群组/私聊名称' not in df.columns:
                legacy_rename['群组名称'] = '群组/私聊名称'
            if legacy_rename:
                df = df.rename(columns=legacy_rename)
            
            # 转换为字典列表
            data = df.to_dict('records')
            
            # 清理数据，处理NaN值
            cleaned_data = []
            for row in data:
                cleaned_row = {}
                for key, value in row.items():
                    if pd.isna(value):
                        cleaned_row[key] = None
                    else:
                        cleaned_row[key] = value
                cleaned_data.append(cleaned_row)
            
            # 列名映射
            column_mapping = {
                '聊天配置ID': 'group_id',
                '群组/私聊名称': 'group_name',
                '群主': 'group_owner',
                '最大成员数': 'max_member_count',
                '当前成员数': 'member_count',
                '群公告': 'notice',
                '状态': 'status',
                '标签': 'tags',
                '黑名单': 'blacklist',
                '自动回复': 'auto_reply_enabled',
                '关键词检测': 'keyword_detection_enabled',
                'FAQ回复': 'faq_enabled',
                'LLM回复': 'llm_enabled',
                'LLM提示词': 'llm_prompt',
                '群知识库': 'knowledge_base',
                '触发词': 'trigger_word',
                '欢迎消息1': 'welcome_message',
                '欢迎消息1类型': 'welcome_message_type',
                '欢迎消息2': 'welcome_message2',
                '欢迎消息2类型': 'welcome_message2_type',
                '欢迎消息3': 'welcome_message3',
                '欢迎消息3类型': 'welcome_message3_type',
                '消息保存启用': 'message_save_enabled',
                '消息保存类型': 'message_save_type',
                '消息保存范围': 'message_save_scope',
                '消息保存文件名': 'message_save_filename',
                '消息保存缓存大小': 'message_save_cache_size',
                '消息保存缓存超时': 'message_save_cache_timeout',
                '消息转发启用': 'message_forward_enabled',
                '消息转发范围': 'message_forward_scope',
                '消息转发发送人': 'message_forward_sender',
                '消息转发目标': 'message_forward_target',
                '上下文配置': 'context_config'
            }
            
            # 映射列名
            mapped_data = []
            for row in cleaned_data:
                mapped_row = {}
                for excel_col, standard_field in column_mapping.items():
                    if excel_col in row and row[excel_col] is not None:
                        mapped_row[standard_field] = row[excel_col]
                mapped_data.append(mapped_row)
            
            # 处理导入数据
            success_count = 0
            failed_count = 0
            skipped_count = 0
            errors = []
            created_ids = []
            updated_ids = []
            
            for i, row_data in enumerate(mapped_data, 1):
                try:
                    # 验证必填字段
                    group_id = row_data.get('group_id')
                    group_name = row_data.get('group_name')
                    
                    # 处理group_id为数字的情况，包括0
                    if group_id is not None and isinstance(group_id, (int, float)):
                        group_id = str(group_id)
                        row_data['group_id'] = group_id
                    
                    if not group_id or not group_name:
                        errors.append(f"第{i}行: 聊天配置ID和群组/私聊名称不能为空")
                        if skip_errors:
                            skipped_count += 1
                            continue
                        else:
                            failed_count += 1
                            continue
                    
                    # 处理布尔值字段
                    bool_fields = ['auto_reply_enabled', 'keyword_detection_enabled', 'faq_enabled', 'llm_enabled', 'message_save_enabled', 'message_forward_enabled']
                    for field in bool_fields:
                        if field in row_data and row_data[field] is not None:
                            if isinstance(row_data[field], str):
                                row_data[field] = row_data[field].lower() in ['是', 'true', '1', 'yes', 'y']
                            else:
                                row_data[field] = bool(row_data[field])
                    
                    # 处理数值字段
                    int_fields = ['max_member_count', 'member_count', 'message_save_cache_size', 'message_save_cache_timeout']
                    for field in int_fields:
                        if field in row_data and row_data[field] is not None:
                            try:
                                row_data[field] = int(row_data[field])
                            except (ValueError, TypeError):
                                row_data[field] = 0
                    
                    # 处理字符串字段（确保group_owner是字符串）
                    string_fields = ['group_owner', 'notice', 'blacklist', 'llm_prompt', 'knowledge_base', 'trigger_word', 
                                   'welcome_message', 'welcome_message2', 'welcome_message3', 'message_save_filename',
                                   'message_forward_sender', 'message_forward_target']
                    for field in string_fields:
                        if field in row_data and row_data[field] is not None:
                            row_data[field] = str(row_data[field])
                    
                    # 处理标签字段
                    if 'tags' in row_data and row_data['tags']:
                        if isinstance(row_data['tags'], str):
                            row_data['tags'] = [tag.strip() for tag in row_data['tags'].split(',') if tag.strip()]
                        else:
                            row_data['tags'] = []
                    else:
                        row_data['tags'] = []
                    
                    # 处理上下文配置字段
                    if 'context_config' in row_data and row_data['context_config']:
                        try:
                            if isinstance(row_data['context_config'], str):
                                import json
                                row_data['context_config'] = json.loads(row_data['context_config'])
                        except:
                            row_data['context_config'] = {}
                    else:
                        row_data['context_config'] = {}
                    
                    # 设置默认值
                    row_data.setdefault('config_id', 1)  # 默认配置ID
                    row_data.setdefault('status', 'active')
                    row_data.setdefault('welcome_message_type', 'text')
                    row_data.setdefault('welcome_message2_type', 'text')
                    row_data.setdefault('welcome_message3_type', 'text')
                    row_data.setdefault('message_save_type', 'database')
                    row_data.setdefault('message_save_scope', 'all')
                    row_data.setdefault('message_forward_scope', 'all')
                    
                    # 检查群组是否已存在
                    existing_group = self.group_repo.get_by_group_id(row_data['group_id'])
                    
                    if existing_group:
                        if overwrite:
                            # 更新现有群组
                            update_data = GroupUpdate(**{k: v for k, v in row_data.items() if k != 'group_id' and v is not None})
                            updated_group = self.update_group(existing_group.id, update_data)
                            if updated_group:
                                updated_ids.append(updated_group.id)
                                success_count += 1
                            else:
                                errors.append(f"第{i}行: 更新群组失败")
                                failed_count += 1
                        else:
                            # 跳过已存在的群组
                            errors.append(f"第{i}行: 聊天配置ID '{group_id}' 已存在，跳过导入（如需覆盖请设置overwrite=True）")
                            skipped_count += 1
                    else:
                        # 创建新群组
                        group_data = GroupCreate(**row_data)
                        new_group = self.create_group(group_data)
                        if new_group:
                            created_ids.append(new_group.id)
                            success_count += 1
                        else:
                            errors.append(f"第{i}行: 创建群组失败")
                            failed_count += 1
                            
                except Exception as e:
                    error_msg = f"第{i}行: {str(e)}"
                    errors.append(error_msg)
                    if skip_errors:
                        skipped_count += 1
                    else:
                        failed_count += 1
            
            result = {
                "total": len(mapped_data),
                "success": success_count,
                "failed": failed_count,
                "skipped": skipped_count,
                "errors": errors,
                "created_ids": created_ids,
                "updated_ids": updated_ids
            }
            
            api_logger.info(f"群组导入完成: 总计{result['total']}个, 成功{result['success']}个, 失败{result['failed']}个, 跳过{result['skipped']}个")
            return result
            
        except Exception as e:
            api_logger.error(f"导入聊天配置数据失败: {e}")
            raise


def run_chat_session_catalog_sync_job(config_id: int, body_dict: Dict[str, Any]) -> None:
    """FastAPI BackgroundTasks 用：独立数据库会话执行耗时会话列表同步。"""
    from database.base import SessionLocal
    from schemas.wechat import ChatSessionCatalogSyncRequest

    db = SessionLocal()
    try:
        svc = WeChatService(db)
        body = ChatSessionCatalogSyncRequest(**body_dict)
        result = svc.sync_chat_session_catalog(config_id, body)
        api_logger.info(
            "chat_session_catalog 后台同步完成 config_id=%s mode=%s source=%s partial=%s",
            config_id,
            body_dict.get("mode"),
            body_dict.get("source", "chat"),
            result.partial,
        )
    except Exception as e:
        api_logger.error(
            "chat_session_catalog 后台同步失败 config_id=%s: %s",
            config_id,
            e,
            exc_info=True,
        )
    finally:
        db.close()