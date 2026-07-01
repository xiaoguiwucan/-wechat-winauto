"""
微信相关数据模式
"""
from typing import Optional, List, Dict, Any, Union, Literal
from pydantic import BaseModel, Field, field_validator, validator, ConfigDict, model_validator
from datetime import datetime
from enum import Enum

from schemas.wecom_third_party import FriendAutoReplyConfig, AutoGroupConfig, AutoJoinGroupConfig
from utils.datetime_utc import parse_query_datetime
from utils.broadcast_schedule_time import parse_broadcast_schedule_time


class MessageType(str, Enum):
    """消息类型"""
    TEXT = "text"           # 文本消息
    IMAGE = "image"         # 图片消息
    VOICE = "voice"         # 语音消息
    VIDEO = "video"         # 视频消息
    FILE = "file"           # 文件消息
    LINK = "link"           # 链接消息
    CARD = "card"           # 名片消息
    LOCATION = "location"   # 位置消息
    SYSTEM = "system"       # 系统消息
    REVOKE = "revoke"       # 撤回消息
    TRANSFER = "transfer"   # 转账消息
    RED_PACKET = "red_packet"  # 红包消息（占位）
    UNKNOWN = "unknown"     # 未知类型


class MessageDirection(str, Enum):
    """消息方向"""
    INCOMING = "incoming"   # 接收的消息
    OUTGOING = "outgoing"   # 发送的消息


class ChatType(str, Enum):
    """聊天类型"""
    FRIEND = "friend"       # 好友聊天
    GROUP = "group"         # 群聊
    OFFICIAL = "official"   # 企业微信账号


class GroupRole(str, Enum):
    """群成员角色"""
    OWNER = "owner"         # 群主
    ADMIN = "admin"         # 管理员
    MEMBER = "member"       # 普通成员


class WeChatConnectionStatus(str, Enum):
    """微信连接状态"""
    DISCONNECTED = "disconnected"  # 未连接
    CONNECTING = "connecting"      # 连接中
    CONNECTED = "connected"        # 已连接
    ERROR = "error"               # 连接错误


# 消息相关Schema

class MessageBase(BaseModel):
    """消息基础信息"""
    content: str = Field(..., description="消息内容")
    message_type: MessageType = Field(..., description="消息类型")
    chat_id: str = Field(..., description="聊天ID（对于个人微信群组消息，这是群名group_name，对于企业微信，这是企业微信的group id，是唯一的）")
    chat_name: str = Field(..., description="聊天名称")
    chat_type: ChatType = Field(..., description="聊天类型")
    sender_id: Optional[str] = Field(None, description="发送者ID")
    sender_name: Optional[str] = Field(None, description="发送者名称")
    timestamp: datetime = Field(..., description="消息时间戳")
    direction: MessageDirection = Field(..., description="消息方向")
    config_id: Optional[int] = Field(None, description="微信配置ID，用于个人微信中区分不同微信账号的同名微信群组，企业微信中不用传这个参数")


class MessageCreate(MessageBase):
    """创建消息"""
    extra_data: Optional[Dict[str, Any]] = Field(default={}, description="额外数据")


class MessageInDB(MessageBase):
    """数据库中的消息信息"""
    id: int
    processed: bool = Field(default=False, description="是否已处理")
    reply_message_id: Optional[int] = Field(None, description="回复的消息ID")
    extra_data: Optional[Dict[str, Any]] = Field(default={}, description="额外数据")
    created_at: str = Field(..., description="创建时间")
    updated_at: str = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class MessageSend(BaseModel):
    """发送消息"""
    chat_id: str = Field(..., description="聊天ID")
    content: str = Field(..., max_length=5000, description="消息内容")
    message_type: MessageType = Field(default=MessageType.TEXT, description="消息类型")
    at_users: Optional[List[str]] = Field(default=[], description="@用户列表")
    reply_to: Optional[str] = Field(None, description="回复的消息ID")


class MessageSendResult(BaseModel):
    """发送消息结果"""
    success: bool = Field(..., description="是否发送成功")
    message_id: Optional[str] = Field(None, description="消息ID")
    error: Optional[str] = Field(None, description="错误信息")
    timestamp: datetime = Field(..., description="发送时间")

class GroupMessageSend(BaseModel):
    """群组消息发送请求"""
    msgtype: str = Field(..., description="消息类型")
    text: Optional[Dict[str, Any]] = Field(None, description="文本消息内容")
    image: Optional[Dict[str, Any]] = Field(None, description="图片消息内容")
    voice: Optional[Dict[str, Any]] = Field(None, description="语音消息内容")
    video: Optional[Dict[str, Any]] = Field(None, description="视频消息内容")
    file: Optional[Dict[str, Any]] = Field(None, description="文件消息内容")
    link: Optional[Dict[str, Any]] = Field(None, description="链接消息内容")


class GroupMessageSendResult(BaseModel):
    """群组消息发送结果"""
    success: bool = Field(..., description="是否发送成功")
    message_id: Optional[str] = Field(None, description="消息ID")
    error: Optional[str] = Field(None, description="错误信息")
    timestamp: datetime = Field(..., description="发送时间")


class MessageBatch(BaseModel):
    """批量消息"""
    messages: List[MessageSend] = Field(..., description="消息列表")
    delay: float = Field(default=1.0, ge=0.1, le=10.0, description="发送间隔(秒)")


class MessageBatchResult(BaseModel):
    """批量发送结果"""
    total: int = Field(..., description="总数")
    success: int = Field(..., description="成功数")
    failed: int = Field(..., description="失败数")
    results: List[MessageSendResult] = Field(..., description="详细结果")


# 群组相关Schema

class GroupBase(BaseModel):
    """群组基础信息"""
    group_id: str = Field(..., description="聊天配置ID")
    group_name: str = Field(..., description="群组/私聊名称")
    member_count: int = Field(default=0, description="成员数量")


class GroupCreate(GroupBase):
    """创建群组"""
    config_id: int = Field(..., description="配置ID")
    group_owner: Optional[str] = Field(None, description="群主")
    max_member_count: Optional[int] = Field(None, description="最大成员数")
    notice: Optional[str] = Field(None, description="群公告")
    
    # 自动回复配置
    auto_reply_enabled: bool = Field(default=True, description="是否启用自动回复")
    keyword_detection_enabled: bool = Field(default=True, description="是否启用关键词检测")
    faq_enabled: bool = Field(default=True, description="是否启用FAQ")
    llm_enabled: bool = Field(default=True, description="是否启用LLM")
    llm_prompt: Optional[str] = Field(None, description="大模型提示词")
    knowledge_base: Optional[str] = Field(None, description="群组知识库")
    trigger_word: str = Field(default="", description="触发词，多个时每行一个")
    welcome_message: Optional[str] = Field(None, description="欢迎消息模板，使用{_member_}指代新成员名字")
    welcome_message2: Optional[str] = Field(None, description="第二个欢迎消息模板")
    welcome_message3: Optional[str] = Field(None, description="第三个欢迎消息模板")
    welcome_message_type: str = Field(default="text", description="第一个欢迎消息类型: text/image/file")
    welcome_message2_type: str = Field(default="text", description="第二个欢迎消息类型: text/image/file")
    welcome_message3_type: str = Field(default="text", description="第三个欢迎消息类型: text/image/file")
    
    # 消息保存配置
    message_save_enabled: bool = Field(default=True, description="是否启用消息保存")
    message_save_type: str = Field(default="database", description="消息保存类型: database/file/kafka/none")
    message_save_scope: str = Field(default="all", description="消息保存范围: all/keyword_only")
    message_save_filename: Optional[str] = Field(None, description="消息保存文件名(当保存到文件时)")
    message_save_cache_size: int = Field(default=10, description="文件保存缓存大小")
    message_save_cache_timeout: int = Field(default=60, description="文件保存缓存超时时间(秒)")
    
    # 消息转发配置
    message_forward_enabled: bool = Field(default=False, description="是否启用消息转发")
    message_forward_scope: str = Field(default="all", description="转发消息范围: all/keyword_only")
    message_forward_sender: Optional[str] = Field(None, description="转发消息发送人，空为所有人，否则指定发送人名称，多个用回车分隔")
    message_forward_sender_blacklist: Optional[str] = Field(None, description="转发黑名单，多个微信名用回车分隔，缺省为self(自己发的消息不转发)")
    message_forward_target: Optional[str] = Field(None, description="转发目标群组或聊天名称，多个用回车分隔")
    message_forward_format: Optional[str] = Field(None, description="消息转发格式模板，支持占位符: {_from_group_}(源群组), {_sender_}(发送者), {_content_}(原始内容), {_keyword_}(匹配关键词)。支持表达式语法，如: {re.sub(r'1[3-9]\\\\d{9}', '', _content_)}去掉手机号, {_content_.replace('old', 'new')}文本替换")
    
    context_config: Dict[str, Any] = Field(default={
        "include_group_info": True,
        "include_user_info": True,
        "include_message_history": True,
        "include_faq_info": True,
        "include_product_info": True,
        "max_history_messages": 15,
        "max_faq_items": 3,
        "max_product_items": 2,
        "max_context_tokens": 2000,
        "context_compression": True,
        "human_service_wait_seconds": 0,
        "no_reply_timeout_minutes": 0,
        "no_reply_followup_max_count": 1,
        "auto_grab_red_packet": True,
        "auto_accept_transfer": True,
    }, description="上下文配置")
    
    status: str = Field(default="active", description="状态")
    tags: Optional[List[str]] = Field(default=[], description="标签")
    blacklist: Optional[str] = Field(None, description="黑名单，多个微信名用回车分隔")


class GroupUpdate(BaseModel):
    """更新群组"""
    config_id: Optional[int] = Field(None, description="配置ID")
    group_id: Optional[str] = Field(None, description="聊天配置ID")
    group_name: Optional[str] = Field(None, description="群组/私聊名称")
    group_owner: Optional[str] = Field(None, description="群主")
    max_member_count: Optional[int] = Field(None, description="最大成员数")
    notice: Optional[str] = Field(None, description="群公告")
    
    # 自动回复配置
    auto_reply_enabled: Optional[bool] = Field(None, description="是否启用自动回复")
    keyword_detection_enabled: Optional[bool] = Field(None, description="是否启用关键词检测")
    faq_enabled: Optional[bool] = Field(None, description="是否启用FAQ")
    llm_enabled: Optional[bool] = Field(None, description="是否启用LLM")
    llm_prompt: Optional[str] = Field(None, description="大模型提示词")
    knowledge_base: Optional[str] = Field(None, description="群组知识库")
    trigger_word: Optional[str] = Field(None, description="触发词，多个时每行一个")
    welcome_message: Optional[str] = Field(None, description="欢迎消息模板，使用{_member_}指代新成员名字")
    welcome_message2: Optional[str] = Field(None, description="第二个欢迎消息模板")
    welcome_message3: Optional[str] = Field(None, description="第三个欢迎消息模板")
    welcome_message_type: Optional[str] = Field(None, description="第一个欢迎消息类型: text/image/file")
    welcome_message2_type: Optional[str] = Field(None, description="第二个欢迎消息类型: text/image/file")
    welcome_message3_type: Optional[str] = Field(None, description="第三个欢迎消息类型: text/image/file")
    
    # 消息保存配置
    message_save_enabled: Optional[bool] = Field(None, description="是否启用消息保存")
    message_save_type: Optional[str] = Field(None, description="消息保存类型: database/file/kafka/none")
    message_save_scope: Optional[str] = Field(None, description="消息保存范围: all/keyword_only")
    message_save_filename: Optional[str] = Field(None, description="消息保存文件名(当保存到文件时)")
    message_save_cache_size: Optional[int] = Field(None, description="文件保存缓存大小")
    message_save_cache_timeout: Optional[int] = Field(None, description="文件保存缓存超时时间(秒)")
    
    # 消息转发配置
    message_forward_enabled: Optional[bool] = Field(None, description="是否启用消息转发")
    message_forward_scope: Optional[str] = Field(None, description="转发消息范围: all/keyword_only")
    message_forward_sender: Optional[str] = Field(None, description="转发消息发送人，空为所有人，否则指定发送人名称，多个用回车分隔")
    message_forward_sender_blacklist: Optional[str] = Field(None, description="转发黑名单，多个微信名用回车分隔，缺省为self(自己发的消息不转发)")
    message_forward_target: Optional[str] = Field(None, description="转发目标群组或聊天名称，多个用回车分隔")
    message_forward_format: Optional[str] = Field(None, description="消息转发格式模板，支持占位符: {_from_group_}(源群组), {_sender_}(发送者), {_content_}(原始内容), {_keyword_}(匹配关键词)。支持表达式语法，如: {re.sub(r'1[3-9]\\\\d{9}', '', _content_)}去掉手机号, {_content_.replace('old', 'new')}文本替换")
    
    context_config: Optional[Dict[str, Any]] = Field(None, description="上下文配置")
    
    status: Optional[str] = Field(None, description="状态")
    tags: Optional[List[str]] = Field(None, description="标签")
    blacklist: Optional[str] = Field(None, description="黑名单，多个微信名用回车分隔")


class GroupInDB(GroupBase):
    """数据库中的群组信息"""
    id: int
    config_id: int = Field(..., description="配置ID")
    group_owner: Optional[str] = Field(None, description="群主")
    max_member_count: Optional[int] = Field(None, description="最大成员数")
    notice: Optional[str] = Field(None, description="群公告")
    
    # 自动回复配置
    auto_reply_enabled: bool = Field(default=True, description="是否启用自动回复")
    keyword_detection_enabled: bool = Field(default=True, description="是否启用关键词检测")
    faq_enabled: bool = Field(default=True, description="是否启用FAQ")
    llm_enabled: bool = Field(default=True, description="是否启用LLM")
    llm_prompt: Optional[str] = Field(None, description="大模型提示词")
    knowledge_base: Optional[str] = Field(None, description="群组知识库")
    trigger_word: str = Field(default="", description="触发词，多个时每行一个")
    welcome_message: Optional[str] = Field(None, description="欢迎消息模板，使用{_member_}指代新成员名字")
    welcome_message2: Optional[str] = Field(None, description="第二个欢迎消息模板")
    welcome_message3: Optional[str] = Field(None, description="第三个欢迎消息模板")
    welcome_message_type: str = Field(default="text", description="第一个欢迎消息类型: text/image/file")
    welcome_message2_type: str = Field(default="text", description="第二个欢迎消息类型: text/image/file")
    welcome_message3_type: str = Field(default="text", description="第三个欢迎消息类型: text/image/file")
    
    # 消息保存配置
    message_save_enabled: bool = Field(default=True, description="是否启用消息保存")
    message_save_type: str = Field(default="database", description="消息保存类型: database/file/kafka/none")
    message_save_scope: str = Field(default="all", description="消息保存范围: all/keyword_only")
    message_save_filename: Optional[str] = Field(None, description="消息保存文件名(当保存到文件时)")
    message_save_cache_size: int = Field(default=10, description="文件保存缓存大小")
    message_save_cache_timeout: int = Field(default=60, description="文件保存缓存超时时间(秒)")
    
    # 消息转发配置
    message_forward_enabled: bool = Field(default=False, description="是否启用消息转发")
    message_forward_scope: str = Field(default="all", description="转发消息范围: all/keyword_only")
    message_forward_sender: Optional[str] = Field(None, description="转发消息发送人，空为所有人，否则指定发送人名称，多个用回车分隔")
    message_forward_sender_blacklist: Optional[str] = Field(None, description="转发黑名单，多个微信名用回车分隔，缺省为self(自己发的消息不转发)")
    message_forward_target: Optional[str] = Field(None, description="转发目标群组或聊天名称，多个用回车分隔")
    message_forward_format: Optional[str] = Field(None, description="消息转发格式模板，支持占位符: {_from_group_}(源群组), {_sender_}(发送者), {_content_}(原始内容), {_keyword_}(匹配关键词)。支持表达式语法，如: {re.sub(r'1[3-9]\\\\d{9}', '', _content_)}去掉手机号, {_content_.replace('old', 'new')}文本替换")
    
    context_config: Dict[str, Any] = Field(default={
        "include_group_info": True,
        "include_user_info": True,
        "include_message_history": True,
        "include_faq_info": True,
        "include_product_info": True,
        "max_history_messages": 15,
        "max_faq_items": 3,
        "max_product_items": 2,
        "max_context_tokens": 2000,
        "context_compression": True,
        "human_service_wait_seconds": 0,
        "no_reply_timeout_minutes": 0,
        "no_reply_followup_max_count": 1,
        "auto_grab_red_packet": True,
        "auto_accept_transfer": True,
    }, description="上下文配置")
    
    status: str = Field(..., description="状态")
    last_message_time: Optional[datetime] = Field(None, description="最后消息时间")
    message_count: int = Field(default=0, description="消息总数")
    tags: Optional[List[str]] = Field(default=[], description="标签")
    blacklist: Optional[str] = Field(None, description="黑名单，多个微信名用回车分隔")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class GroupMember(BaseModel):
    """群成员信息"""
    member_id: str = Field(..., description="成员ID")
    member_name: str = Field(..., description="成员名称")
    nickname: Optional[str] = Field(None, description="群昵称")
    avatar_url: Optional[str] = Field(None, description="头像URL")
    role: GroupRole = Field(default=GroupRole.MEMBER, description="群角色")
    join_time: Optional[datetime] = Field(None, description="加群时间")
    last_speak_time: Optional[datetime] = Field(None, description="最后发言时间")
    message_count: int = Field(default=0, description="发言次数")
    is_active: bool = Field(default=True, description="是否活跃")


class GroupMemberUpdate(BaseModel):
    """更新群成员"""
    nickname: Optional[str] = Field(None, description="群昵称")
    role: Optional[GroupRole] = Field(None, description="群角色")
    is_active: Optional[bool] = Field(None, description="是否活跃")


class WeChatActivityStats(BaseModel):
    """微信运营统计"""
    broadcast_recipients: int = Field(0, description="群发送达人数")
    customer_reply_users: int = Field(0, description="回复消息的客户数")
    auto_add_friends: int = Field(0, description="自动添加好友成功数")
    auto_accept_friends: int = Field(0, description="自动验证通过好友数")
    chat_interaction_users: int = Field(0, description="聊天交互客户总数")
    daily_chat_interactions: Dict[str, int] = Field(default_factory=dict, description="每日聊天交互客户数")
    auto_reply_message_count: int = Field(0, description="自动回复的消息总数")
    customer_message_count: int = Field(0, description="客户发出的消息总数")


class GroupStats(BaseModel):
    """群组统计"""
    total_groups: int = Field(..., description="总群数")
    active_groups: int = Field(..., description="活跃群数")
    total_members: int = Field(..., description="总成员数")
    total_messages: int = Field(..., description="总消息数")
    today_messages: int = Field(..., description="今日消息数")
    top_groups: List[Dict[str, Any]] = Field(
        ...,
        description="统计区间内按消息数排序的会话列表（最多50条，message_count 为区间内消息条数）",
    )
    message_trends: Dict[str, int] = Field(..., description="消息趋势")
    activity_stats: Optional[WeChatActivityStats] = Field(None, description="运营统计")


# 微信连接相关Schema

# 微信配置相关Schema

class WeChatConfigBase(BaseModel):
    """微信配置基础模型"""
    name: str = Field(..., min_length=1, max_length=100, description="配置名称")
    description: Optional[str] = Field(None, description="配置描述")
    account_type: str = Field(..., description="账号类型: personal|official")
    wxid: str = Field(..., description="微信ID")
    nickname: Optional[str] = Field(None, description="微信昵称")
    avatar: Optional[str] = Field(None, description="头像URL")
    auto_reply_enabled: bool = Field(default=True, description="是否启用自动回复")
    keyword_detection_enabled: bool = Field(default=True, description="是否启用关键词检测")
    faq_enabled: bool = Field(default=True, description="是否启用FAQ")
    llm_enabled: bool = Field(default=True, description="是否启用LLM")


class WeChatConfigCreate(WeChatConfigBase):
    """微信配置创建模型"""
    work_time_start: Optional[str] = Field(None, description="工作时间开始")
    work_time_end: Optional[str] = Field(None, description="工作时间结束")


class XianyuItemFilterConfig(BaseModel):
    """闲鱼宝贝消息过滤与自动重启配置"""
    filter_mode: str = Field(default="none", description="过滤模式: none|whitelist|blacklist")
    item_ids: List[str] = Field(default_factory=list, description="宝贝ID列表")
    auto_restart_enabled: bool = Field(default=True, description="是否启用自动重启账号")
    auto_restart_interval_hours: int = Field(default=48, ge=1, description="自动重启间隔（小时）")


class WeChatConfigUpdate(BaseModel):
    """微信配置更新模型"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="配置名称")
    description: Optional[str] = Field(None, description="配置描述")
    nickname: Optional[str] = Field(None, description="微信昵称")
    avatar: Optional[str] = Field(None, description="头像URL")
    auto_reply_enabled: Optional[bool] = Field(None, description="是否启用自动回复")
    keyword_detection_enabled: Optional[bool] = Field(None, description="是否启用关键词检测")
    faq_enabled: Optional[bool] = Field(None, description="是否启用FAQ")
    llm_enabled: Optional[bool] = Field(None, description="是否启用LLM")
    work_time_start: Optional[str] = Field(None, description="工作时间开始")
    work_time_end: Optional[str] = Field(None, description="工作时间结束")
    status: Optional[str] = Field(None, description="状态: active|inactive")
    friend_auto_reply_config: Optional[FriendAutoReplyConfig] = Field(None, description="好友自动回复配置")
    auto_group_config: Optional[AutoGroupConfig] = Field(None, description="自动拉群配置")
    auto_join_group_config: Optional[AutoJoinGroupConfig] = Field(None, description="自动加群配置")
    xianyu_item_filter: Optional[XianyuItemFilterConfig] = Field(
        None, description="闲鱼宝贝消息过滤与自动重启配置"
    )


class WeChatConfigInDB(WeChatConfigBase):
    """微信配置数据库模型"""
    id: int
    status: str = Field(..., description="状态")
    connection_status: str = Field(..., description="连接状态")
    last_heartbeat: Optional[datetime] = Field(None, description="最后心跳时间")
    work_time_start: Optional[str] = Field(None, description="工作时间开始")
    work_time_end: Optional[str] = Field(None, description="工作时间结束")
    stats: Optional[Dict[str, Any]] = Field(default={}, description="动态配置信息，包含friend_auto_reply_config和auto_group_config等")
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class WeChatConfigList(BaseModel):
    """微信配置列表"""
    configs: List[WeChatConfigInDB]
    total: int
    page: int
    size: int
    has_next: bool


# 微信会话目录（stats.chat_session_catalog）——用于从微信同步会话、标签筛选与导入群名

class ChatSessionSource(str, Enum):
    """会话数据来源（wxauto UI 版本）"""
    WXAUTO3 = "wxauto3"
    WXAUTO4 = "wxauto4"


class ChatSessionEntry(BaseModel):
    """单条会话（群或私聊在会话列表中的一行）"""
    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., description="稳定键，用于标签与 PATCH")
    display_name: str = Field(..., description="展示名（群名或好友名）")
    time: Optional[str] = Field(None, description="会话列表中的时间文本")
    preview: Optional[str] = Field(None, description="最后一条消息预览")
    ismute: bool = Field(default=False, description="是否免打扰")
    isnew: bool = Field(default=False, description="是否有未读角标")
    new_count: int = Field(default=0, description="未读条数（若有）")
    sig: str = Field(..., description="锚点签名：规范化后的 display_name+time+preview 等哈希")
    tags: List[str] = Field(default_factory=list, description="用户自定义标签")
    raw: Dict[str, Any] = Field(default_factory=dict, description="原始字段（如 wxauto4 整段 Name）")
    source: ChatSessionSource = Field(default=ChatSessionSource.WXAUTO3, description="数据来自 wxauto3 或 wxauto4")


class ChatSessionSyncMeta(BaseModel):
    """会话目录同步元数据"""
    model_config = ConfigDict(extra="ignore")

    last_full_sync_at: Optional[str] = Field(None, description="上次全量同步时间 ISO8601")
    last_incremental_at: Optional[str] = Field(None, description="上次增量同步时间 ISO8601")
    last_contacts_sync_at: Optional[str] = Field(None, description="上次通讯录联系人同步时间 ISO8601")
    anchor_sig: Optional[str] = Field(
        None,
        description="上次同步完成后列表首条的 sig；增量同步时命中该 sig 即停止滚动",
    )


class ChatSessionCatalog(BaseModel):
    """存于 WeChatConfig.stats['chat_session_catalog'] 的完整结构"""
    model_config = ConfigDict(extra="ignore")

    version: int = Field(default=1, description="结构版本")
    updated_at: Optional[str] = Field(None, description="目录更新时间 ISO8601")
    sessions: List[ChatSessionEntry] = Field(default_factory=list, description="会话列表，顺序为微信侧从上到下（最新在上）")
    sync_meta: ChatSessionSyncMeta = Field(default_factory=ChatSessionSyncMeta)
    tag_registry: List[str] = Field(
        default_factory=list,
        description="预设标签，与会话上已有标签并集用于筛选；尚未挂到任一会话上也可先登记在此",
    )


class ChatSessionCatalogSyncRequest(BaseModel):
    """触发与微信 UI 同步"""
    mode: Literal["incremental", "full"] = Field(default="incremental", description="incremental 或 full；通讯录同步时忽略")
    source: Literal["chat", "contacts"] = Field(
        default="chat",
        description="chat=滚动会话列表；contacts=滚动通讯录好友并追加到目录末尾",
    )
    max_items: int = Field(default=30000, ge=10, le=30000, description="最多采集会话条数上限")
    max_scroll_rounds: int = Field(default=5000, ge=1, le=5000, description="列表最大滚动轮数")


class ChatSessionCatalogSyncResponse(BaseModel):
    """同步结果（后台任务完成后写库；HTTP 异步接口不直接返回本结构）"""
    catalog: ChatSessionCatalog
    partial: bool = Field(
        default=False,
        description="增量未命中锚点或达到上限时为 true，建议用户全量同步",
    )
    message: Optional[str] = None


class ChatSessionCatalogSyncStartedResponse(BaseModel):
    """已接受后台同步任务，客户端应稍后自行刷新目录"""
    status: Literal["accepted"] = Field(default="accepted", description="已入队后台执行")
    message: str = Field(..., description="提示用户稍后点击刷新加载最新数据")
    mode: Literal["incremental", "full"] = Field(..., description="本次触发的同步模式")
    source: Literal["chat", "contacts"] = Field(default="chat", description="同步数据来源")


class ChatSessionTagUpdateItem(BaseModel):
    """批量更新标签时的一条"""
    id: str = Field(..., description="会话 id（与 catalog 中一致）")
    tags: List[str] = Field(default_factory=list, description="标签列表，覆盖写入")


class ChatSessionCatalogPatchRequest(BaseModel):
    """更新会话目录标签或删除会话条目，不访问微信。sessions / tag_registry / delete_ids 可单独或组合提交；若提交 tag_registry（含空列表）则整表替换预设标签。"""

    sessions: List[ChatSessionTagUpdateItem] = Field(
        default_factory=list, description="要更新的会话及标签（覆盖该 id 的 tags）"
    )
    tag_registry: Optional[List[str]] = Field(
        default=None, description="若提供则整表替换 tag_registry；不提供则保持原样"
    )
    delete_ids: Optional[List[str]] = Field(
        default=None, description="要从目录中移除的会话 id 列表；不访问微信"
    )


# 微信消息相关Schema

class WeChatMessage(BaseModel):
    """微信消息模型"""
    id: int
    config_id: int
    message_id: str
    sender_id: str
    sender_name: str
    receiver_id: str
    message_type: str
    content: str
    direction: str
    timestamp: datetime
    status: str
    processed: bool
    auto_reply: bool
    
    class Config:
        from_attributes = True


class WeChatFriend(BaseModel):
    """微信好友模型"""
    id: int
    config_id: int
    wxid: str
    nickname: str
    remark: Optional[str] = Field(None, description="备注")
    avatar: Optional[str] = Field(None, description="头像URL")
    status: str
    last_message_time: Optional[datetime] = Field(None, description="最后消息时间")
    message_count: int
    tags: List[str] = Field(default=[], description="标签")
    
    class Config:
        from_attributes = True


class WeChatGroup(BaseModel):
    """微信群组模型"""
    id: int
    config_id: int
    group_id: str
    group_name: str
    group_owner: Optional[str] = Field(None, description="群主")
    member_count: int = Field(default=0, description="成员数量")
    max_member_count: Optional[int] = Field(None, description="最大成员数")
    notice: Optional[str] = Field(None, description="群公告")
    
    # 自动回复配置
    auto_reply_enabled: bool = Field(default=True, description="是否启用自动回复")
    keyword_detection_enabled: bool = Field(default=True, description="是否启用关键词检测")
    faq_enabled: bool = Field(default=True, description="是否启用FAQ")
    llm_enabled: bool = Field(default=True, description="是否启用LLM")
    llm_prompt: Optional[str] = Field(None, description="大模型提示词")
    knowledge_base: Optional[str] = Field(None, description="群组知识库")
    trigger_word: str = Field(default="", description="触发词，多个时每行一个")
    welcome_message: Optional[str] = Field(None, description="欢迎消息模板，使用{_member_}指代新成员名字")
    welcome_message2: Optional[str] = Field(None, description="第二个欢迎消息模板")
    welcome_message3: Optional[str] = Field(None, description="第三个欢迎消息模板")
    welcome_message_type: str = Field(default="text", description="第一个欢迎消息类型: text/image/file")
    welcome_message2_type: str = Field(default="text", description="第二个欢迎消息类型: text/image/file")
    welcome_message3_type: str = Field(default="text", description="第三个欢迎消息类型: text/image/file")
    context_config: Dict[str, Any] = Field(default={
        "include_group_info": True,
        "include_user_info": True,
        "include_message_history": True,
        "include_faq_info": True,
        "include_product_info": True,
        "max_history_messages": 15,
        "max_faq_items": 3,
        "max_product_items": 2,
        "max_context_tokens": 2000,
        "context_compression": True,
        "human_service_wait_seconds": 0,
        "no_reply_timeout_minutes": 0,
        "no_reply_followup_max_count": 1,
        "auto_grab_red_packet": True,
        "auto_accept_transfer": True,
    }, description="上下文配置")
    
    status: str = Field(default="active", description="状态")
    last_message_time: Optional[datetime] = Field(None, description="最后消息时间")
    message_count: int = Field(default=0, description="消息数量")
    tags: List[str] = Field(default=[], description="标签")
    blacklist: Optional[str] = Field(None, description="黑名单，多个微信名用回车分隔")
    
    # 时间戳
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class WeChatGroupMember(BaseModel):
    """群组成员模型"""
    id: int
    group_id: str
    wxid: str
    nickname: str
    display_name: str
    role: str
    join_time: datetime
    last_speak_time: Optional[datetime] = Field(None, description="最后发言时间")
    message_count: int
    is_muted: bool
    
    class Config:
        from_attributes = True


class WeChatStatistics(BaseModel):
    """微信统计模型"""
    overview: Dict[str, Any]
    daily_stats: List[Dict[str, Any]]
    message_type_stats: List[Dict[str, Any]]
    top_friends: List[Dict[str, Any]]


class WeChatStatus(BaseModel):
    """微信状态模型"""
    overall_status: str
    configs: List[Dict[str, Any]]
    system_status: Dict[str, Any]


# 发送消息相关Schema

class WeChatMessageSend(BaseModel):
    """发送微信消息"""
    config_id: int
    target_type: str = Field(..., description="目标类型: friend|group")
    target_id: str = Field(..., description="目标ID")
    message_type: str = Field(default="text", description="消息类型")
    content: str = Field(..., description="消息内容")
    options: Optional[Dict[str, Any]] = Field(default={}, description="选项")


class WeChatGroupMessageSend(BaseModel):
    """发送群组消息"""
    config_id: int
    message_type: str = Field(default="text", description="消息类型")
    content: str = Field(..., description="消息内容")
    options: Optional[Dict[str, Any]] = Field(default={}, description="选项")


class WeChatImport(BaseModel):
    """微信数据导入"""
    config_id: int
    import_type: str = Field(..., description="导入类型: friends|groups|messages")
    data: List[Dict[str, Any]] = Field(..., description="导入数据")


class WeChatExport(BaseModel):
    """微信数据导出"""
    config_id: int
    export_type: str = Field(..., description="导出类型: friends|groups|messages")
    start_date: Optional[datetime] = Field(None, description="开始时间")
    end_date: Optional[datetime] = Field(None, description="结束时间")
    format: str = Field(default="json", description="导出格式")


# 微信系统配置相关schemas
class WeChatSystemConfigBase(BaseModel):
    """微信系统配置基础模型"""
    timeout: int = Field(default=30, ge=5, le=120, description="操作超时时间(秒)")
    retry_times: int = Field(default=3, ge=1, le=10, description="重试次数")
    retry_delay: float = Field(default=1.0, ge=0.1, le=10.0, description="重试间隔(秒)")
    auto_send_delay_min: float = Field(default=3.0, ge=0.0, description="自动发送消息时延时最低秒数")
    auto_send_delay_max: float = Field(default=10.0, ge=0.0, description="自动发送消息时延时最高秒数")
    auto_accept_friend: bool = Field(default=False, description="自动接受好友请求")
    auto_accept_friend_set_remark: bool = Field(default=False, description="自动接受好友时设置备注名")
    auto_accept_friend_remark_template: str = Field(
        default="{用户名}-{日期}-{时间}",
        description="好友备注名模板，支持占位符：{用户名}、{日期}(MM-DD)、{时间}(HH:mm:ss)",
    )
    auto_accept_friend_set_tags: bool = Field(default=False, description="自动接受好友时设置标签")
    auto_accept_friend_tags: str = Field(default="", description="好友标签，多个用英文逗号分隔")
    auto_accept_friend_send_messages: bool = Field(default=False, description="自动通过好友后是否发送欢迎消息")
    auto_accept_friend_messages: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="通过好友后按顺序发送的欢迎消息列表，每项形如 {type: text|image, content: 文字或图片相对路径}，支持占位符 {用户名}",
    )
    auto_join_group: bool = Field(default=False, description="自动同意群邀请")
    save_images: bool = Field(default=False, description="是否保存图片")
    save_files: bool = Field(default=False, description="是否保存文件")
    extract_text_from_images: bool = Field(default=False, description="是否提取图片文字")
    image_save_path: str = Field(default="./uploads/images", description="图片保存路径")
    file_save_path: str = Field(default="./uploads/files", description="文件保存路径")
    monitor_all_groups: bool = Field(default=True, description="监听所有的微信群和私聊")
    monitor_excluded_groups: List[str] = Field(default_factory=list, description="在monitor_all_groups为true的情况下，不监听这些聊天群")
    monitor_muted_groups: bool = Field(default=False, description="监听所有免打扰群组和聊天")
    monitor_only_groups: List[str] = Field(default_factory=list, description="只监听指定的群组或聊天，为空表示监听所有")
    new_messages_polling_interval: int = Field(default=15, ge=1, le=300, description="获取新消息的轮询间隔(秒)")
    enable_tools_calling: bool = Field(default=False, description="启用工具调用功能")
    selected_tools_calling: Optional[List[str]] = Field(
        default=None,
        description="选择启用的工具名称列表；null/None 表示全选"
    )
    manual_takeover_command: str = Field(default="", description="人工接管命令，发送此命令可切换自动回复状态")
    manual_takeover_close_message: str = Field(default="人工已接管，机器人自动回复关闭！", description="自动回复关闭的提示信息")
    manual_takeover_open_message: str = Field(default="机器人自动回复继续为您服务！", description="自动回复开启的提示信息")
    message_callback_url: str = Field(default="", description="消息回调地址，收到消息时批量转发")


class WeChatSystemConfigCreate(WeChatSystemConfigBase):
    """创建微信系统配置"""
    pass


class WeChatSystemConfigUpdate(BaseModel):
    """更新微信系统配置"""
    timeout: Optional[int] = Field(None, ge=5, le=120, description="操作超时时间(秒)")
    retry_times: Optional[int] = Field(None, ge=1, le=10, description="重试次数")
    retry_delay: Optional[float] = Field(None, ge=0.1, le=10.0, description="重试间隔(秒)")
    auto_send_delay_min: Optional[float] = Field(None, ge=0.0, description="自动发送消息时延时最低秒数")
    auto_send_delay_max: Optional[float] = Field(None, ge=0.0, description="自动发送消息时延时最高秒数")
    auto_accept_friend: Optional[bool] = Field(None, description="自动接受好友请求")
    auto_accept_friend_set_remark: Optional[bool] = Field(None, description="自动接受好友时设置备注名")
    auto_accept_friend_remark_template: Optional[str] = Field(None, description="好友备注名模板")
    auto_accept_friend_set_tags: Optional[bool] = Field(None, description="自动接受好友时设置标签")
    auto_accept_friend_tags: Optional[str] = Field(None, description="好友标签，多个用英文逗号分隔")
    auto_accept_friend_send_messages: Optional[bool] = Field(None, description="自动通过好友后是否发送欢迎消息")
    auto_accept_friend_messages: Optional[List[Dict[str, Any]]] = Field(
        None,
        description="通过好友后按顺序发送的欢迎消息列表，每项形如 {type: text|image, content: 文字或图片相对路径}，支持占位符 {用户名}",
    )
    auto_join_group: Optional[bool] = Field(None, description="自动同意群邀请")
    save_images: Optional[bool] = Field(None, description="是否保存图片")
    save_files: Optional[bool] = Field(None, description="是否保存文件")
    extract_text_from_images: Optional[bool] = Field(None, description="是否提取图片文字")
    image_save_path: Optional[str] = Field(None, description="图片保存路径")
    file_save_path: Optional[str] = Field(None, description="文件保存路径")
    monitor_all_groups: Optional[bool] = Field(None, description="监听所有的微信群和私聊")
    monitor_excluded_groups: Optional[List[str]] = Field(None, description="在monitor_all_groups为true的情况下，不监听这些聊天群")
    monitor_muted_groups: Optional[bool] = Field(None, description="监听所有免打扰群组和聊天")
    monitor_only_groups: Optional[List[str]] = Field(None, description="只监听指定的群组或聊天，为空表示监听所有")
    new_messages_polling_interval: Optional[int] = Field(None, ge=1, le=300, description="获取新消息的轮询间隔(秒)")
    enable_tools_calling: Optional[bool] = Field(None, description="启用工具调用功能")
    selected_tools_calling: Optional[List[str]] = Field(
        default=None,
        description="选择启用的工具名称列表；null 表示全选"
    )
    manual_takeover_command: Optional[str] = Field(None, description="人工接管命令，发送此命令可切换自动回复状态")
    manual_takeover_close_message: Optional[str] = Field(None, description="自动回复关闭的提示信息")
    manual_takeover_open_message: Optional[str] = Field(None, description="自动回复开启的提示信息")
    message_callback_url: Optional[str] = Field(None, description="消息回调地址，收到消息时批量转发")


class WeChatSystemConfigInDB(WeChatSystemConfigBase):
    """数据库中的微信系统配置"""
    id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class WeChatStatus(BaseModel):
    """微信状态"""
    status: WeChatConnectionStatus = Field(..., description="连接状态")
    current_user: Optional[str] = Field(None, description="当前登录用户")
    login_time: Optional[datetime] = Field(None, description="登录时间")
    last_heartbeat: Optional[datetime] = Field(None, description="最后心跳时间")
    version: Optional[str] = Field(None, description="微信版本")
    groups_count: int = Field(default=0, description="群聊数量")
    friends_count: int = Field(default=0, description="好友数量")
    error_message: Optional[str] = Field(None, description="错误信息")


class WeChatOperation(BaseModel):
    """微信操作"""
    operation: str = Field(..., description="操作类型")
    target: Optional[str] = Field(None, description="操作目标")
    params: Optional[Dict[str, Any]] = Field(default={}, description="操作参数")


class WeChatOperationResult(BaseModel):
    """微信操作结果"""
    success: bool = Field(..., description="是否成功")
    result: Optional[Any] = Field(None, description="操作结果")
    error: Optional[str] = Field(None, description="错误信息")
    timestamp: datetime = Field(..., description="操作时间")


# 监听和处理相关Schema

class MessageListener(BaseModel):
    """消息监听器"""
    listener_id: str = Field(..., description="监听器ID")
    name: str = Field(..., description="监听器名称")
    description: Optional[str] = Field(None, description="描述")
    chat_id: Optional[str] = Field(None, description="指定聊天ID，为空则监听所有")
    chat_type: Optional[ChatType] = Field(None, description="聊天类型过滤")
    message_types: List[MessageType] = Field(default=[], description="消息类型过滤")
    keywords: List[str] = Field(default=[], description="关键词过滤")
    enabled: bool = Field(default=True, description="是否启用")
    priority: int = Field(default=0, description="优先级")


class MessageProcessor(BaseModel):
    """消息处理器"""
    processor_id: str = Field(..., description="处理器ID")
    name: str = Field(..., description="处理器名称")
    description: Optional[str] = Field(None, description="描述")
    handler_type: str = Field(..., description="处理器类型")
    config: Dict[str, Any] = Field(default={}, description="处理器配置")
    enabled: bool = Field(default=True, description="是否启用")
    priority: int = Field(default=0, description="优先级")


class AutoReplyRule(BaseModel):
    """自动回复规则"""
    rule_id: str = Field(..., description="规则ID")
    name: str = Field(..., description="规则名称")
    description: Optional[str] = Field(None, description="描述")
    chat_ids: List[str] = Field(default=[], description="适用的聊天ID列表，为空则适用所有")
    triggers: List[str] = Field(..., description="触发条件")
    trigger_type: str = Field(default="keyword", description="触发类型: keyword/regex/exact")
    reply_content: str = Field(..., description="回复内容")
    reply_type: MessageType = Field(default=MessageType.TEXT, description="回复类型")
    enabled: bool = Field(default=True, description="是否启用")
    priority: int = Field(default=0, description="优先级")
    cooldown: int = Field(default=0, description="冷却时间(秒)")


class GroupSync(BaseModel):
    """群组同步"""
    sync_members: bool = Field(default=True, description="是否同步成员")
    sync_messages: bool = Field(default=False, description="是否同步历史消息")
    message_limit: int = Field(default=100, ge=1, le=1000, description="消息同步数量限制")


class GroupSyncResult(BaseModel):
    """群组同步结果"""
    groups_synced: int = Field(..., description="同步的群数")
    members_synced: int = Field(..., description="同步的成员数")
    messages_synced: int = Field(..., description="同步的消息数")
    errors: List[str] = Field(default=[], description="错误信息")
    timestamp: datetime = Field(..., description="同步时间")


# 搜索和过滤Schema

class MessageSearch(BaseModel):
    """消息搜索"""
    keyword: Optional[str] = Field(None, description="关键词")
    chat_id: Optional[str] = Field(None, description="聊天ID")
    chat_type: Optional[ChatType] = Field(None, description="聊天类型")
    message_type: Optional[MessageType] = Field(None, description="消息类型")
    direction: Optional[MessageDirection] = Field(None, description="消息方向")
    sender_id: Optional[str] = Field(None, description="发送者ID")
    group_name: Optional[str] = Field(None, description="群组/私聊名称")
    config_id: Optional[int] = Field(None, description="微信配置ID，用于区分不同微信账号")
    start_time: Optional[datetime] = Field(None, description="开始时间")
    end_time: Optional[datetime] = Field(None, description="结束时间")
    skip: int = Field(default=0, ge=0, description="跳过数量")
    limit: int = Field(default=20, ge=1, le=10000, description="数量限制")

    @field_validator("start_time", "end_time", mode="after")
    @classmethod
    def _query_times_as_utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        return parse_query_datetime(v)


class MessageSearchResponse(BaseModel):
    """消息搜索结果"""
    messages: List[MessageInDB] = Field(..., description="消息列表")
    total: int = Field(..., description="总数量")


class GroupSearch(BaseModel):
    """群组搜索"""
    keyword: Optional[str] = Field(None, description="关键词")
    enabled: Optional[bool] = Field(None, description="是否启用")
    auto_reply_enabled: Optional[bool] = Field(None, description="自动回复是否启用")
    keyword_detection_enabled: Optional[bool] = Field(None, description="关键词检测是否启用")
    faq_enabled: Optional[bool] = Field(None, description="FAQ是否启用")
    llm_enabled: Optional[bool] = Field(None, description="LLM是否启用")
    min_members: Optional[int] = Field(None, description="最小成员数")
    max_members: Optional[int] = Field(None, description="最大成员数")
    has_avatar: Optional[bool] = Field(None, description="是否有头像")
    limit: int = Field(default=20, ge=1, le=100, description="数量限制")


# WebSocket消息Schema

class WSMessage(BaseModel):
    """WebSocket消息"""
    type: str = Field(..., description="消息类型")
    data: Dict[str, Any] = Field(..., description="消息数据")
    timestamp: datetime = Field(default_factory=datetime.now, description="时间戳")


class WSNotification(BaseModel):
    """WebSocket通知"""
    event: str = Field(..., description="事件类型")
    title: str = Field(..., description="通知标题")
    message: str = Field(..., description="通知内容")
    level: str = Field(default="info", description="通知级别: info/warning/error")
    data: Optional[Dict[str, Any]] = Field(default={}, description="附加数据")


# 文件处理Schema

class FileDownload(BaseModel):
    """文件下载"""
    file_url: str = Field(..., description="文件URL")
    file_name: str = Field(..., description="文件名")
    save_path: Optional[str] = Field(None, description="保存路径")
    overwrite: bool = Field(default=False, description="是否覆盖存在的文件")


class FileDownloadResult(BaseModel):
    """文件下载结果"""
    success: bool = Field(..., description="是否成功")
    file_path: Optional[str] = Field(None, description="文件路径")
    file_size: Optional[int] = Field(None, description="文件大小")
    error: Optional[str] = Field(None, description="错误信息")
    timestamp: datetime = Field(..., description="下载时间")
    
    class Config:
        from_attributes = True


# 群发配置相关Schema

class BroadcastConfigBase(BaseModel):
    """群发配置基础信息"""
    name: str = Field(..., max_length=100, description="配置名称")
    description: Optional[str] = Field(None, max_length=500, description="配置描述")
    group_names: List[str] = Field(..., description="目标群组/私聊名称列表")
    config_id: int = Field(..., description="微信配置ID")
    batch_plan_id: Optional[str] = Field(None, max_length=36, description="批次UUID，多条日程展开时相同；单条配置为空")
    
    # 消息内容配置
    message_type: str = Field(..., description="消息类型: text, image, file, video, COMBINED")
    message_content: str = Field(..., max_length=5000, description="消息内容")
    
    # 定时配置
    schedule_type: str = Field(..., description="定时类型: once, daily, weekly, monthly")
    schedule_time: str = Field(
        ...,
        description="点模式 HH:mm；时段模式 HH:mm|HH:mm|间隔秒，如 09:00|18:00|1800",
    )
    weekdays: Optional[List[int]] = Field(None, description="每周发送的日期 [0-6], 0=周一")
    month_days: Optional[List[int]] = Field(None, description="每月发送的日期 [1-31]")
    start_date: Optional[datetime] = Field(None, description="开始日期")
    end_date: Optional[datetime] = Field(None, description="结束日期")
    
    # 发送状态
    status: str = Field(default="active", description="状态: active, inactive, paused")
    enabled: bool = Field(default=True, description="是否启用")
    
    # 高级配置
    retry_count: int = Field(default=3, ge=1, le=10, description="重试次数")
    retry_interval: int = Field(default=300, ge=60, le=3600, description="重试间隔(秒)")
    priority: int = Field(default=0, ge=0, le=100, description="优先级")

    @validator("schedule_time")
    def validate_schedule_time_format(cls, v):
        if not v or not str(v).strip():
            raise ValueError("schedule_time 不能为空")
        parse_broadcast_schedule_time(v)
        return str(v).strip()

    @validator("start_date", always=True)
    def once_requires_start_date(cls, v, values):
        """指定日期(once)类型必须提供 start_date"""
        if values.get("schedule_type") == "once" and v is None:
            raise ValueError("指定日期类型必须选择发送日期")
        return v

    @validator("month_days", always=True)
    def monthly_requires_month_days(cls, v, values):
        """每月(monthly)类型必须提供至少一个 month_days"""
        if values.get("schedule_type") == "monthly" and (not v or len(v) == 0):
            raise ValueError("每月类型必须选择至少一个发送日期(1-31)")
        return v


class BroadcastConfigCreate(BroadcastConfigBase):
    """创建群发配置"""
    pass


class BroadcastConfigUpdate(BaseModel):
    """更新群发配置"""
    name: Optional[str] = Field(None, max_length=100, description="配置名称")
    description: Optional[str] = Field(None, max_length=500, description="配置描述")
    group_names: Optional[List[str]] = Field(None, description="目标群组/私聊名称列表")
    config_id: Optional[int] = Field(None, description="微信配置ID")
    batch_plan_id: Optional[str] = Field(None, max_length=36, description="批次UUID")
    
    # 消息内容配置
    message_type: Optional[str] = Field(None, description="消息类型: text, image, file, video, COMBINED")
    message_content: Optional[str] = Field(None, max_length=5000, description="消息内容")
    
    # 定时配置
    schedule_type: Optional[str] = Field(None, description="定时类型: once, daily, weekly, monthly")
    schedule_time: Optional[str] = Field(
        None,
        description="点模式 HH:mm；时段模式 HH:mm|HH:mm|间隔秒",
    )
    weekdays: Optional[List[int]] = Field(None, description="每周发送的日期 [0-6], 0=周一")
    month_days: Optional[List[int]] = Field(None, description="每月发送的日期 [1-31]")
    start_date: Optional[datetime] = Field(None, description="开始日期")
    end_date: Optional[datetime] = Field(None, description="结束日期")
    
    # 发送状态
    status: Optional[str] = Field(None, description="状态: active, inactive, paused")
    enabled: Optional[bool] = Field(None, description="是否启用")
    
    # 高级配置
    retry_count: Optional[int] = Field(None, ge=1, le=10, description="重试次数")
    retry_interval: Optional[int] = Field(None, ge=60, le=3600, description="重试间隔(秒)")
    priority: Optional[int] = Field(None, ge=0, le=100, description="优先级")

    @validator("schedule_time")
    def validate_schedule_time_format_optional(cls, v):
        if v is None:
            return v
        parse_broadcast_schedule_time(v)
        return str(v).strip()


class BroadcastConfigInDB(BroadcastConfigBase):
    """数据库中的群发配置信息"""
    id: int
    next_run: Optional[datetime] = Field(None, description="下次执行时间")
    run_count: int = Field(default=0, description="执行次数")
    success_count: int = Field(default=0, description="成功次数")
    failure_count: int = Field(default=0, description="失败次数")
    last_run: Optional[datetime] = Field(None, description="最后执行时间")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class BroadcastConfigList(BaseModel):
    """群发配置列表"""
    configs: List[BroadcastConfigInDB] = Field(..., description="配置列表")
    total: int = Field(..., description="总数")
    page: int = Field(..., description="页码")
    size: int = Field(..., description="每页数量")


class BroadcastMessageSend(BaseModel):
    """发送群发消息"""
    config_id: int = Field(..., description="群发配置ID")
    message_type: str = Field(default="text", description="消息类型")
    content: str = Field(..., max_length=5000, description="消息内容")
    options: Optional[Dict[str, Any]] = Field(default={}, description="选项")


class BroadcastMessageResult(BaseModel):
    """群发消息结果"""
    success: bool = Field(..., description="是否发送成功")
    total_groups: int = Field(..., description="目标群组总数")
    success_count: int = Field(..., description="发送成功数量")
    failed_count: int = Field(..., description="发送失败数量")
    results: List[Dict[str, Any]] = Field(..., description="详细结果")
    timestamp: datetime = Field(..., description="发送时间")


class GroupMemberRemove(BaseModel):
    """群成员移除请求"""
    chat_id: str = Field(..., description="群聊ID/名称")
    member_names: Union[str, List[str]] = Field(..., description="要移除的成员名称")
    exact: bool = Field(default=False, description="是否精确匹配群聊名称")


class GroupMemberRemoveResult(BaseModel):
    """群成员移除结果"""
    success: bool = Field(..., description="是否操作成功")
    total_members: int = Field(..., description="尝试移除的成员总数")
    success_count: int = Field(..., description="成功移除的成员数量")
    failed_count: int = Field(..., description="移除失败的成员数量")
    failed_members: List[str] = Field(default=[], description="移除失败的成员名称")
    message: Optional[str] = Field(None, description="操作结果消息")
    error: Optional[str] = Field(None, description="错误信息")
    timestamp: datetime = Field(..., description="操作时间")


class AutoAddFriendContactItem(BaseModel):
    """自动添加好友联系人条目（Excel 或 API 批量）"""
    identifier: str = Field(..., description="手机号/微信号/QQ")
    remark: Optional[str] = Field(default="", description="备注")
    tags: Optional[str] = Field(default="", description="标签，逗号分隔")
    greeting_message: Optional[str] = Field(default="", description="行级申请文字")


class AutoAddFriendsTimeWindow(BaseModel):
    """自动添加好友允许时间段"""
    start: str = Field(..., description="开始时间 HH:mm")
    end: str = Field(..., description="结束时间 HH:mm")


class AutoAddFriendsRequest(BaseModel):
    """自动添加好友请求"""
    add_mode: Literal["phone", "group"] = Field(default="phone", description="添加模式：phone=手机号/微信号，group=群成员")
    groups: List[str] = Field(default=[], description="群组/私聊名称列表")
    identifiers: List[str] = Field(default=[], description="手机号/微信号列表")
    contacts: List[AutoAddFriendContactItem] = Field(default=[], description="联系人明细列表（含备注/标签/申请文字）")
    greeting_message: str = Field(..., description="打招呼内容")
    excluded_contacts: List[str] = Field(default=[], description="排除的联系人列表")
    interval_seconds: int = Field(..., ge=1, le=3600, description="添加好友之间的时间间隔（秒）")
    time_windows: List[AutoAddFriendsTimeWindow] = Field(default=[], description="允许添加好友的时间段，空表示不限制")

    @field_validator("add_mode", mode="before")
    @classmethod
    def normalize_add_mode(cls, v):
        if v is None or v == "":
            return "phone"
        return v

    @field_validator("groups", "identifiers", mode="before")
    @classmethod
    def normalize_lists(cls, v):
        if v is None:
            return []
        return v

    @field_validator("contacts", mode="before")
    @classmethod
    def normalize_contacts(cls, v):
        if v is None:
            return []
        return v

    @model_validator(mode="after")
    def validate_mode_fields(self):
        if self.add_mode == "group" and not self.groups:
            raise ValueError("group 模式需要提供 groups")
        if self.add_mode == "phone" and not self.contacts and not self.identifiers:
            raise ValueError("phone 模式需要提供 contacts 或 identifiers")
        return self


class AutoAddFriendsExcelImportResult(BaseModel):
    """自动添加好友 Excel 导入结果"""
    total_rows: int = Field(..., description="总行数")
    valid_rows: int = Field(..., description="有效行数")
    contacts: List[AutoAddFriendContactItem] = Field(default=[], description="解析后的联系人")
    errors: List[str] = Field(default=[], description="错误信息")
    warnings: List[str] = Field(default=[], description="警告信息")


class AutoAddFriendsDetail(BaseModel):
    """自动添加好友详细结果"""
    group_name: str = Field(..., description="群组/私聊名称")
    members_count: int = Field(..., description="成员数量")
    success_count: int = Field(..., description="成功添加数")
    failed_count: int = Field(..., description="失败数")
    error: Optional[str] = Field(None, description="错误信息")


class AutoAddFriendsResponse(BaseModel):
    """自动添加好友响应"""
    total_groups: int = Field(..., description="处理的群组总数")
    total_members: int = Field(..., description="处理的成员总数")
    success_count: int = Field(..., description="成功添加数")
    failed_count: int = Field(..., description="失败数")
    details: List[AutoAddFriendsDetail] = Field(default=[], description="详细结果")


class AutoAddFriendsConfigData(BaseModel):
    """自动添加好友配置数据"""
    add_mode: Literal["phone", "group"] = Field(default="phone", description="添加模式")
    groups: List[str] = Field(default=[], description="群组/私聊名称列表")
    identifiers: List[str] = Field(default=[], description="手机号/微信号列表")
    greeting_message: str = Field(default="", description="打招呼内容")
    excluded_contacts: List[str] = Field(default=[], description="排除的联系人列表")
    interval_minutes: int = Field(default=5, ge=1, le=60, description="添加好友之间的时间间隔（分钟）")
    remark: str = Field(default="", description="默认备注（非 Excel 手动添加时使用）")
    tag: str = Field(default="", description="默认标签，仅一个（非 Excel 手动添加时使用）")
    time_windows: List[AutoAddFriendsTimeWindow] = Field(default=[], description="允许添加好友的时间段")


class AutoAddFriendsTaskProgress(BaseModel):
    """自动添加好友任务进度"""
    total: int = Field(default=0, description="总数量")
    processed: int = Field(default=0, description="已处理数量")
    success: int = Field(default=0, description="成功数量")
    failed: int = Field(default=0, description="失败数量")
    current_item: Optional[str] = Field(None, description="当前处理项")


class AutoAddFriendsTaskStatus(BaseModel):
    """自动添加好友任务状态"""
    status: Literal["idle", "running", "waiting", "stopped", "completed"] = Field(
        default="idle", description="任务状态"
    )
    stop_requested: bool = Field(default=False, description="是否请求停止")
    started_at: Optional[str] = Field(None, description="任务开始时间")
    updated_at: Optional[str] = Field(None, description="最后更新时间")
    progress: AutoAddFriendsTaskProgress = Field(default_factory=AutoAddFriendsTaskProgress)
    time_windows: List[AutoAddFriendsTimeWindow] = Field(default=[], description="当前任务时间段配置")
    in_time_window: bool = Field(default=True, description="当前是否在允许时段内")
    next_window_hint: Optional[str] = Field(None, description="下一允许时段提示")


class AutoAddFriendsHistoryEntry(BaseModel):
    """自动添加好友历史记录条目"""
    friend_name: str = Field(..., description="好友名称")
    success: bool = Field(..., description="是否成功")
    timestamp: str = Field(..., description="时间戳")


class AutoAddFriendsConfigResponse(BaseModel):
    """自动添加好友配置响应"""
    config: AutoAddFriendsConfigData = Field(..., description="配置数据")
    history: Dict[str, List[AutoAddFriendsHistoryEntry]] = Field(default={}, description="历史记录，按群组分组")


class AutoAddFriendsConfigSaveRequest(BaseModel):
    """保存自动添加好友配置请求"""
    config: AutoAddFriendsConfigData = Field(..., description="配置数据")


class GroupAllMembersResponse(BaseModel):
    """获取群组所有成员响应"""
    group_name: str = Field(..., description="群组/私聊名称")
    members: List[str] = Field(..., description="成员名称列表")
    total: int = Field(..., description="成员总数")