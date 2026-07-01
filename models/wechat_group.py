"""
微信群组相关数据模型
"""
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, JSON, ForeignKey, Index
from sqlalchemy.orm import relationship
from datetime import datetime

from utils.datetime_utc import UtcDateTime, utc_now

from .base import BaseModel


class WeChatFriend(BaseModel):
    """微信好友表"""
    __tablename__ = "wechat_friends"
    
    id = Column(Integer, primary_key=True, index=True)
    config_id = Column(Integer, ForeignKey("wechat_configs.id"), nullable=False, comment="配置ID")
    wxid = Column(String(100), nullable=False, comment="微信ID")
    nickname = Column(String(100), nullable=False, comment="昵称")
    remark = Column(String(100), comment="备注")
    avatar = Column(String(500), comment="头像URL")
    
    # 状态
    status = Column(String(20), default="active", comment="状态")
    last_message_time = Column(DateTime, comment="最后消息时间")
    message_count = Column(Integer, default=0, comment="消息数量")
    tags = Column(JSON, comment="标签")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    config = relationship("WeChatConfig", back_populates="friends")
    
    # 索引
    __table_args__ = (
        {"comment": "微信好友表"},
    )


class WeChatGroup(BaseModel):
    """微信群组表"""
    __tablename__ = "wechat_groups"
    
    id = Column(Integer, primary_key=True, index=True)
    config_id = Column(Integer, ForeignKey("wechat_configs.id"), nullable=False, comment="配置ID")
    group_id = Column(String(100), nullable=False, unique=True, comment="聊天配置ID")
    group_name = Column(String(200), nullable=False, comment="群组/私聊名称")
    group_owner = Column(String(100), comment="群主")
    
    # 群组信息
    member_count = Column(Integer, default=0, comment="成员数量")
    max_member_count = Column(Integer, comment="最大成员数")
    notice = Column(Text, comment="群公告")
    
    # 自动回复配置
    auto_reply_enabled = Column(Boolean, default=True, comment="是否启用自动回复")
    keyword_detection_enabled = Column(Boolean, default=True, comment="是否启用关键词检测")
    faq_enabled = Column(Boolean, default=True, comment="是否启用FAQ")
    llm_enabled = Column(Boolean, default=True, comment="是否启用LLM")
    llm_prompt = Column(Text, comment="大模型提示词")
    knowledge_base = Column(Text, comment="群组知识库")
    trigger_word = Column(String(200), default="", comment="触发词，多个时每行一个")
    welcome_message = Column(Text, comment="欢迎消息模板，使用{_member_}指代新成员名字")
    welcome_message2 = Column(Text, comment="第二个欢迎消息模板")
    welcome_message3 = Column(Text, comment="第三个欢迎消息模板")
    welcome_message_type = Column(String(20), default="text", comment="第一个欢迎消息类型: text/image/file")
    welcome_message2_type = Column(String(20), default="text", comment="第二个欢迎消息类型: text/image/file")
    welcome_message3_type = Column(String(20), default="text", comment="第三个欢迎消息类型: text/image/file")
    
    # 消息保存配置
    message_save_enabled = Column(Boolean, default=True, comment="是否启用消息保存")
    message_save_type = Column(String(20), default="database", comment="消息保存类型: database/file/kafka/none")
    message_save_scope = Column(String(20), default="all", comment="消息保存范围: all/keyword_only")
    message_save_filename = Column(String(200), comment="消息保存文件名(当保存到文件时)")
    message_save_cache_size = Column(Integer, default=10, comment="文件保存缓存大小")
    message_save_cache_timeout = Column(Integer, default=60, comment="文件保存缓存超时时间(秒)")
    
    # 消息转发配置
    message_forward_enabled = Column(Boolean, default=False, comment="是否启用消息转发")
    message_forward_scope = Column(String(20), default="all", comment="转发消息范围: all/keyword_only")
    message_forward_sender = Column(Text, comment="转发消息发送人，空为所有人，否则指定发送人名称，多个用回车分隔")
    message_forward_sender_blacklist = Column(Text, comment="转发黑名单，多个微信名用回车分隔，缺省为self(自己发的消息不转发)")
    message_forward_target = Column(Text, comment="转发目标群组或聊天名称，多个用回车分隔")
    message_forward_format = Column(Text, comment="消息转发格式模板，支持占位符: {_from_group_}(源群组), {_sender_}(发送者), {_content_}(原始内容), {_keyword_}(匹配关键词)。支持表达式语法，如: {re.sub(r'1[3-9]\\\\d{9}', '', _content_)}去掉手机号, {_content_.replace('old', 'new')}文本替换")
    
    # 上下文配置
    context_config = Column(JSON, default={
        "include_group_info": True,
        "include_user_info": True,
        "include_message_history": True,
        "include_faq_info": True,
        "include_product_info": True,
        "max_history_messages": 15,
        "max_faq_items": 3,
        "max_product_items": 2,
        "max_context_tokens": 2000,
        "max_response_tokens": 1000,
        "context_compression": True
    }, comment="上下文配置")
    
    # 状态
    status = Column(String(20), default="active", comment="状态")
    last_message_time = Column(DateTime, comment="最后消息时间")
    message_count = Column(Integer, default=0, comment="消息数量")
    tags = Column(JSON, comment="标签")
    blacklist = Column(Text, comment="黑名单，多个微信名用回车分隔")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    config = relationship("WeChatConfig", back_populates="groups")
    members = relationship("WeChatGroupMember", back_populates="group", cascade="all, delete-orphan")
    messages = relationship("WeChatMessage", back_populates="group", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        Index('idx_wechat_groups_config_id', 'config_id'),
        Index('idx_wechat_groups_config_name', 'config_id', 'group_name'),
        {"comment": "微信群组表"},
    )


class BroadcastConfig(BaseModel):
    """群发配置表 - 统一配置模型"""
    __tablename__ = "broadcast_configs"
    
    id = Column(Integer, primary_key=True, index=True, comment="配置ID")
    name = Column(String(100), nullable=False, comment="配置名称")
    description = Column(Text, comment="配置描述")
    
    # 目标群组配置
    group_names = Column(JSON, nullable=False, comment="目标群组/私聊名称列表")
    config_id = Column(Integer, ForeignKey("wechat_configs.id"), nullable=False, comment="微信配置ID")
    batch_plan_id = Column(String(36), nullable=True, comment="同批次多日程展开时的批次UUID")
    
    # 消息内容配置
    message_type = Column(String(20), nullable=False, comment="消息类型: text, image, file")
    message_content = Column(Text, nullable=False, comment="消息内容")
    
    # 定时配置
    schedule_type = Column(String(20), nullable=False, comment="定时类型: once, daily, weekly, monthly")
    schedule_time = Column(
        String(128),
        nullable=False,
        comment="发送时间：点模式 HH:mm；时段模式 HH:mm|HH:mm|间隔秒",
    )
    weekdays = Column(JSON, comment="每周发送的日期 [0-6], 0=周一")
    month_days = Column(JSON, comment="每月发送的日期 [1-31]")
    start_date = Column(DateTime, comment="开始日期")
    end_date = Column(DateTime, comment="结束日期")
    
    # 发送状态
    status = Column(String(20), default="active", comment="状态: active, inactive, paused")
    enabled = Column(Boolean, default=True, comment="是否启用")
    next_run = Column(DateTime, comment="下次执行时间")
    
    # 执行统计
    run_count = Column(Integer, default=0, comment="执行次数")
    success_count = Column(Integer, default=0, comment="成功次数")
    failure_count = Column(Integer, default=0, comment="失败次数")
    last_run = Column(DateTime, comment="最后执行时间")
    
    # 高级配置
    retry_count = Column(Integer, default=3, comment="重试次数")
    retry_interval = Column(Integer, default=300, comment="重试间隔(秒)")
    priority = Column(Integer, default=0, comment="优先级，数字越小优先级越高")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    config = relationship("WeChatConfig", back_populates="broadcast_configs")
    queue_items = relationship("BroadcastMessageQueue", back_populates="broadcast_config", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        Index('idx_broadcast_config_status', 'status'),
        Index('idx_broadcast_config_enabled', 'enabled'),
        Index('idx_broadcast_config_next_run', 'next_run'),
        Index('idx_broadcast_config_priority', 'priority'),
        Index('idx_broadcast_config_batch_plan_id', 'batch_plan_id'),
        {"comment": "群发配置表 - 统一配置模型"},
    )


class WeChatGroupMember(BaseModel):
    """群组成员表"""
    __tablename__ = "wechat_group_members"
    
    id = Column(Integer, primary_key=True, index=True)
    group_id = Column(String(100), ForeignKey("wechat_groups.group_id"), nullable=False, comment="聊天配置ID")
    wxid = Column(String(100), nullable=False, comment="微信ID")
    nickname = Column(String(100), nullable=False, comment="昵称")
    display_name = Column(String(100), comment="显示名称")
    
    # 成员信息
    role = Column(String(20), default="member", comment="角色: owner/admin/member")
    join_time = Column(DateTime, comment="加群时间")
    last_speak_time = Column(DateTime, comment="最后发言时间")
    message_count = Column(Integer, default=0, comment="发言次数")
    is_muted = Column(Boolean, default=False, comment="是否禁言")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    group = relationship("WeChatGroup", back_populates="members")
    
    # 索引
    __table_args__ = (
        {"comment": "群组成员表"},
    )


class WeChatMessage(BaseModel):
    """微信消息表"""
    __tablename__ = "wechat_messages"
    
    id = Column(Integer, primary_key=True, index=True)
    config_id = Column(Integer, ForeignKey("wechat_configs.id"), nullable=False, comment="配置ID")
    message_id = Column(String(100), comment="消息ID")
    
    # 发送者和接收者信息
    sender_id = Column(String(100), nullable=False, comment="发送者ID")
    sender_name = Column(String(100), nullable=False, comment="发送者名称")
    receiver_id = Column(String(100), nullable=False, comment="接收者ID")
    
    # 消息内容
    message_type = Column(String(20), nullable=False, comment="消息类型")
    content = Column(Text, nullable=False, comment="消息内容")
    
    # 消息方向
    direction = Column(String(20), nullable=False, comment="消息方向: incoming/outgoing")
    
    # 关联信息
    group_id = Column(String(100), ForeignKey("wechat_groups.group_id"), comment="聊天配置ID")
    reply_message_id = Column(Integer, ForeignKey("wechat_messages.id"), comment="回复的消息ID")
    
    # 处理状态
    processed = Column(Boolean, default=False, comment="是否已处理")
    auto_reply = Column(Boolean, default=False, comment="是否自动回复")
    
    # 状态
    status = Column(String(20), default="sent", comment="状态")
    
    # 时间戳（UTC，与全站一致）
    timestamp = Column(UtcDateTime, nullable=False, comment="消息时间戳(UTC)")
    created_at = Column(UtcDateTime, default=utc_now, comment="创建时间(UTC)")
    updated_at = Column(UtcDateTime, default=utc_now, onupdate=utc_now, comment="更新时间(UTC)")
    
    # 关系
    config = relationship("WeChatConfig", back_populates="messages")
    group = relationship("WeChatGroup", back_populates="messages")
    reply_to = relationship("WeChatMessage", remote_side=[id])
    
    # 索引
    __table_args__ = (
        Index('idx_wechat_messages_config_id', 'config_id'),
        Index('idx_wechat_messages_config_group', 'config_id', 'group_id'),
        Index('idx_wechat_messages_config_timestamp', 'config_id', 'timestamp'),
        {"comment": "微信消息表"},
    )


class WeChatConfig(BaseModel):
    """微信配置表"""
    __tablename__ = "wechat_configs"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="配置名称")
    description = Column(Text, comment="配置描述")
    account_type = Column(String(20), nullable=False, comment="账号类型: personal|official")
    wxid = Column(String(100), nullable=False, unique=True, comment="微信ID")
    nickname = Column(String(100), comment="微信昵称")
    avatar = Column(String(500), comment="头像URL")
    
    # 功能配置
    auto_reply_enabled = Column(Boolean, default=True, comment="是否启用自动回复")
    keyword_detection_enabled = Column(Boolean, default=True, comment="是否启用关键词检测")
    faq_enabled = Column(Boolean, default=True, comment="是否启用FAQ")
    llm_enabled = Column(Boolean, default=True, comment="是否启用LLM")
    
    # 工作时间配置
    work_time_start = Column(String(10), comment="工作时间开始")
    work_time_end = Column(String(10), comment="工作时间结束")
    
    # 状态
    status = Column(String(20), default="active", comment="状态: active|inactive")
    connection_status = Column(String(20), default="disconnected", comment="连接状态")
    last_heartbeat = Column(DateTime, comment="最后心跳时间")
    
    # 动态配置信息
    stats = Column(JSON, comment="动态配置信息")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 关系
    messages = relationship("WeChatMessage", back_populates="config", cascade="all, delete-orphan")
    friends = relationship("WeChatFriend", back_populates="config", cascade="all, delete-orphan")
    groups = relationship("WeChatGroup", back_populates="config", cascade="all, delete-orphan")
    broadcast_configs = relationship("BroadcastConfig", back_populates="config", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        {"comment": "微信配置表"},
    )


class WeChatListener(BaseModel):
    """微信监听器表"""
    __tablename__ = "wechat_listeners"
    
    id = Column(Integer, primary_key=True, index=True)
    listener_id = Column(String(100), unique=True, index=True, nullable=False, comment="监听器ID")
    name = Column(String(200), nullable=False, comment="监听器名称")
    description = Column(Text, comment="描述")
    
    # 监听配置
    chat_id = Column(String(100), comment="指定聊天ID，为空则监听所有")
    chat_type = Column(String(20), comment="聊天类型过滤: friend/group")
    message_types = Column(JSON, comment="消息类型过滤")
    keywords = Column(JSON, comment="关键词过滤")
    
    # 处理配置
    handler_type = Column(String(50), nullable=False, comment="处理器类型")
    handler_config = Column(JSON, comment="处理器配置")
    
    # 状态
    enabled = Column(Boolean, default=True, comment="是否启用")
    priority = Column(Integer, default=0, comment="优先级")
    
    # 统计
    processed_count = Column(Integer, default=0, comment="已处理消息数")
    last_processed_time = Column(DateTime, comment="最后处理时间")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 索引
    __table_args__ = (
        {"comment": "微信监听器表"},
    )


class WeChatAutoReply(BaseModel):
    """微信自动回复规则表"""
    __tablename__ = "wechat_auto_replies"
    
    id = Column(Integer, primary_key=True, index=True)
    rule_id = Column(String(100), unique=True, index=True, nullable=False, comment="规则ID")
    name = Column(String(200), nullable=False, comment="规则名称")
    description = Column(Text, comment="描述")
    
    # 适用范围
    chat_ids = Column(JSON, comment="适用的聊天ID列表，为空则适用所有")
    chat_types = Column(JSON, comment="适用的聊天类型")
    
    # 触发条件
    triggers = Column(JSON, nullable=False, comment="触发条件")
    trigger_type = Column(String(20), default="keyword", comment="触发类型: keyword/regex/exact")
    
    # 回复内容
    reply_content = Column(Text, nullable=False, comment="回复内容")
    reply_type = Column(String(20), default="text", comment="回复类型")
    
    # 规则配置
    enabled = Column(Boolean, default=True, comment="是否启用")
    priority = Column(Integer, default=0, comment="优先级")
    cooldown = Column(Integer, default=0, comment="冷却时间(秒)")
    
    # 使用限制
    max_uses_per_day = Column(Integer, comment="每日最大使用次数")
    max_uses_per_user = Column(Integer, comment="每用户最大使用次数")
    
    # 统计
    used_count = Column(Integer, default=0, comment="使用次数")
    last_used_time = Column(DateTime, comment="最后使用时间")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 索引
    __table_args__ = (
        {"comment": "微信自动回复规则表"},
    )

class BroadcastMessageQueue(BaseModel):
    """待发送消息队列模型"""
    __tablename__ = "broadcast_message_queue"
    
    # 基础信息
    schedule_id = Column(Integer, nullable=False, comment="定时配置ID") 
    broadcast_config_id = Column(Integer, ForeignKey('broadcast_configs.id'), nullable=True, comment="群发配置ID（外部API消息可为NULL）")
    
    # 消息信息
    message_type = Column(String(20), nullable=False, comment="消息类型: text, image, file")
    message_content = Column(Text, nullable=False, comment="消息内容")
    
    # 目标群组
    target_groups = Column(JSON, nullable=False, comment="目标群组/私聊名称列表")
    
    # 队列状态
    status = Column(String(20), default="pending", comment="状态: pending, processing, completed, failed")
    priority = Column(Integer, default=0, comment="优先级，数字越小优先级越高")
    
    # 执行信息
    scheduled_time = Column(DateTime, nullable=False, comment="计划发送时间")
    started_at = Column(DateTime, comment="开始处理时间")
    completed_at = Column(DateTime, comment="完成时间")
    
    # 执行结果
    result = Column(JSON, comment="执行结果")
    error_message = Column(Text, comment="错误信息")
    
    # 重试信息
    retry_count = Column(Integer, default=0, comment="重试次数")
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    
    # 额外数据
    extra_data = Column(JSON, comment="额外数据（如外部API消息ID等）")
    
    # 关联关系
    broadcast_config = relationship("BroadcastConfig", back_populates="queue_items")
    
    # 索引
    __table_args__ = (
        Index('idx_queue_config', 'broadcast_config_id'),
        Index('idx_queue_status', 'status'),
        Index('idx_queue_priority', 'priority'),
        Index('idx_queue_scheduled_time', 'scheduled_time'),
        {"comment": "待发送消息队列模型"},
    )
