"""
消息处理数据模型
"""
from sqlalchemy import Column, Integer, String, Text, Boolean, Float, DateTime, JSON, ForeignKey, Index
from sqlalchemy.orm import relationship
from datetime import datetime

from .base import BaseModel


class Conversation(BaseModel):
    """对话会话模型"""
    __tablename__ = "conversations"
    
    # 基础信息
    conversation_id = Column(String(100), unique=True, nullable=False, comment="对话唯一ID")
    user_id = Column(String(100), nullable=False, comment="用户ID")
    user_name = Column(String(100), comment="用户昵称")
    group_id = Column(String(100), comment="聊天配置ID")
    group_name = Column(String(100), comment="群组/私聊名称")
    source = Column(String(50), nullable=False, comment="消息来源")
    
    # 状态信息
    status = Column(String(20), default="active", comment="对话状态: active, closed, transferred")
    priority = Column(String(20), default="normal", comment="优先级: low, normal, high, urgent")
    
    # 统计信息
    message_count = Column(Integer, default=0, comment="消息数量")
    start_time = Column(DateTime, default=datetime.now, comment="开始时间")
    last_activity = Column(DateTime, default=datetime.now, comment="最后活动时间")
    end_time = Column(DateTime, comment="结束时间")
    
    # 分析结果
    dominant_intent = Column(String(50), comment="主要意图")
    sentiment_trend = Column(JSON, comment="情感趋势")
    resolution_status = Column(String(20), comment="解决状态")
    satisfaction_score = Column(Float, comment="满意度评分")
    
    # 配置信息
    processing_config = Column(JSON, comment="处理配置")
    custom_rules = Column(JSON, comment="自定义规则")
    
    # 关联关系
    messages = relationship("ConversationMessage", back_populates="conversation", cascade="all, delete-orphan")
    
    # 索引
    __table_args__ = (
        Index('idx_conversation_user_id', 'user_id'),
        Index('idx_conversation_group_id', 'group_id'),
        Index('idx_conversation_status', 'status'),
        Index('idx_conversation_start_time', 'start_time'),
    )


class ConversationMessage(BaseModel):
    """对话消息模型"""
    __tablename__ = "conversation_messages"
    
    # 基础信息
    conversation_id = Column(String(100), ForeignKey('conversations.conversation_id'), nullable=False, comment="对话ID")
    message_id = Column(String(100), unique=True, nullable=False, comment="消息唯一ID")
    sequence_number = Column(Integer, nullable=False, comment="消息序号")
    
    # 消息内容
    content = Column(Text, nullable=False, comment="消息内容")
    message_type = Column(String(20), default="text", comment="消息类型")
    sender_type = Column(String(20), nullable=False, comment="发送者类型: user, bot, system")
    sender_id = Column(String(100), comment="发送者ID")
    sender_name = Column(String(100), comment="发送者昵称")
    
    # 时间信息
    timestamp = Column(DateTime, default=datetime.now, comment="消息时间")
    processed_at = Column(DateTime, comment="处理时间")
    
    # 处理结果
    intent_type = Column(String(50), comment="识别的意图")
    intent_confidence = Column(Float, comment="意图置信度")
    sentiment_type = Column(String(20), comment="情感类型")
    sentiment_score = Column(Float, comment="情感得分")
    
    # 回复信息
    response_content = Column(Text, comment="回复内容")
    response_source = Column(String(50), comment="回复来源模块")
    response_confidence = Column(Float, comment="回复置信度")
    processing_time = Column(Float, comment="处理时间(秒)")
    
    # 标记信息
    needs_human = Column(Boolean, default=False, comment="是否需要人工")
    is_handled = Column(Boolean, default=False, comment="是否已处理")
    human_reviewed = Column(Boolean, default=False, comment="是否人工审核过")
    
    # 扩展数据
    extra_data = Column(JSON, comment="额外数据")
    entities = Column(JSON, comment="提取的实体")
    keywords = Column(JSON, comment="关键词")
    
    # 关联关系
    conversation = relationship("Conversation", back_populates="messages")
    
    # 索引
    __table_args__ = (
        Index('idx_message_conversation_id', 'conversation_id'),
        Index('idx_message_timestamp', 'timestamp'),
        Index('idx_message_intent_type', 'intent_type'),
        Index('idx_message_needs_human', 'needs_human'),
    )


class IntentPattern(BaseModel):
    """意图模式模型"""
    __tablename__ = "intent_patterns"
    
    # 基础信息
    intent_type = Column(String(50), nullable=False, comment="意图类型")
    pattern = Column(String(500), nullable=False, comment="模式")
    pattern_type = Column(String(20), default="keyword", comment="模式类型: keyword, regex, ml")
    
    # 权重和优先级
    weight = Column(Float, default=1.0, comment="权重")
    priority = Column(Integer, default=0, comment="优先级")
    
    # 状态信息
    enabled = Column(Boolean, default=True, comment="是否启用")
    hit_count = Column(Integer, default=0, comment="命中次数")
    success_count = Column(Integer, default=0, comment="成功次数")
    
    # 配置信息
    confidence_boost = Column(Float, default=0.0, comment="置信度提升")
    required_entities = Column(JSON, comment="必需的实体")
    context_requirements = Column(JSON, comment="上下文要求")
    
    # 时间信息
    last_hit = Column(DateTime, comment="最后命中时间")
    
    # 索引
    __table_args__ = (
        Index('idx_intent_pattern_type', 'intent_type'),
        Index('idx_intent_pattern_enabled', 'enabled'),
    )


class ProcessingRule(BaseModel):
    """处理规则模型"""
    __tablename__ = "processing_rules"
    
    # 基础信息
    name = Column(String(100), nullable=False, comment="规则名称")
    description = Column(Text, comment="规则描述")
    rule_type = Column(String(50), nullable=False, comment="规则类型")
    
    # 规则配置
    conditions = Column(JSON, nullable=False, comment="触发条件")
    actions = Column(JSON, nullable=False, comment="执行动作")
    priority = Column(Integer, default=0, comment="优先级")
    
    # 状态信息
    enabled = Column(Boolean, default=True, comment="是否启用")
    hit_count = Column(Integer, default=0, comment="命中次数")
    success_count = Column(Integer, default=0, comment="成功次数")
    
    # 适用范围
    applicable_groups = Column(JSON, comment="适用的群组")
    applicable_users = Column(JSON, comment="适用的用户")
    applicable_intents = Column(JSON, comment="适用的意图")
    
    # 时间配置
    effective_start = Column(DateTime, comment="生效开始时间")
    effective_end = Column(DateTime, comment="生效结束时间")
    last_hit = Column(DateTime, comment="最后命中时间")
    
    # 索引
    __table_args__ = (
        Index('idx_processing_rule_type', 'rule_type'),
        Index('idx_processing_rule_enabled', 'enabled'),
        Index('idx_processing_rule_priority', 'priority'),
    )


class ResponseTemplate(BaseModel):
    """回复模板模型"""
    __tablename__ = "response_templates"
    
    # 基础信息
    name = Column(String(100), nullable=False, comment="模板名称")
    description = Column(Text, comment="模板描述")
    template_type = Column(String(50), nullable=False, comment="模板类型")
    
    # 模板内容
    content = Column(Text, nullable=False, comment="模板内容")
    variables = Column(JSON, comment="变量定义")
    
    # 适用条件
    applicable_intents = Column(JSON, comment="适用的意图")
    applicable_sentiments = Column(JSON, comment="适用的情感")
    applicable_contexts = Column(JSON, comment="适用的上下文")
    
    # 权重和优先级
    weight = Column(Float, default=1.0, comment="权重")
    priority = Column(Integer, default=0, comment="优先级")
    
    # 状态信息
    enabled = Column(Boolean, default=True, comment="是否启用")
    use_count = Column(Integer, default=0, comment="使用次数")
    success_rate = Column(Float, comment="成功率")
    
    # 时间信息
    last_used = Column(DateTime, comment="最后使用时间")
    
    # 索引
    __table_args__ = (
        Index('idx_response_template_type', 'template_type'),
        Index('idx_response_template_enabled', 'enabled'),
    )


class ProcessingLog(BaseModel):
    """处理日志模型"""
    __tablename__ = "processing_logs"
    
    # 基础信息
    message_id = Column(String(100), nullable=False, comment="消息ID")
    conversation_id = Column(String(100), comment="对话ID")
    user_id = Column(String(100), comment="用户ID")
    group_id = Column(String(100), comment="聊天配置ID")
    
    # 处理信息
    processing_strategy = Column(String(50), comment="处理策略")
    used_modules = Column(JSON, comment="使用的模块")
    processing_steps = Column(JSON, comment="处理步骤")
    
    # 结果信息
    intent_result = Column(JSON, comment="意图识别结果")
    response_candidates = Column(JSON, comment="回复候选")
    selected_response = Column(JSON, comment="选中的回复")
    
    # 性能信息
    processing_time = Column(Float, comment="处理时间")
    module_timings = Column(JSON, comment="模块耗时")
    
    # 状态信息
    success = Column(Boolean, default=True, comment="是否成功")
    error_message = Column(Text, comment="错误信息")
    needs_human = Column(Boolean, default=False, comment="是否需要人工")
    
    # 时间信息
    processed_at = Column(DateTime, default=datetime.now, comment="处理时间")
    
    # 索引
    __table_args__ = (
        Index('idx_processing_log_message_id', 'message_id'),
        Index('idx_processing_log_user_id', 'user_id'),
        Index('idx_processing_log_processed_at', 'processed_at'),
        Index('idx_processing_log_success', 'success'),
    )


class ContextSession(BaseModel):
    """上下文会话模型"""
    __tablename__ = "context_sessions"
    
    # 基础信息
    session_id = Column(String(100), unique=True, nullable=False, comment="会话ID")
    user_id = Column(String(100), nullable=False, comment="用户ID")
    group_id = Column(String(100), comment="聊天配置ID")
    
    # 会话状态
    status = Column(String(20), default="active", comment="会话状态")
    current_intent = Column(String(50), comment="当前意图")
    current_step = Column(String(100), comment="当前步骤")
    
    # 上下文数据
    context_data = Column(JSON, comment="上下文数据")
    variables = Column(JSON, comment="会话变量")
    history = Column(JSON, comment="历史记录")
    
    # 时间信息
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    last_activity = Column(DateTime, default=datetime.now, comment="最后活动")
    expires_at = Column(DateTime, comment="过期时间")
    
    # 索引
    __table_args__ = (
        Index('idx_context_session_user_id', 'user_id'),
        Index('idx_context_session_status', 'status'),
        Index('idx_context_session_expires_at', 'expires_at'),
    )


class MessageProcessingConfig(BaseModel):
    """消息处理配置模型"""
    __tablename__ = "message_processing_configs"
    
    # 基础信息
    config_name = Column(String(100), nullable=False, comment="配置名称")
    description = Column(Text, comment="配置描述")
    is_default = Column(Boolean, default=False, comment="是否为默认配置")
    
    # 处理策略
    default_strategy = Column(String(50), default="smart", comment="默认策略")
    intent_threshold = Column(Float, default=0.7, comment="意图识别阈值")
    response_threshold = Column(Float, default=0.6, comment="回复置信度阈值")
    max_candidates = Column(Integer, default=5, comment="最大候选数")
    
    # 功能开关
    enable_context = Column(Boolean, default=True, comment="启用上下文")
    enable_learning = Column(Boolean, default=True, comment="启用学习")
    enable_sentiment = Column(Boolean, default=True, comment="启用情感分析")
    
    # 超时和限制
    timeout_seconds = Column(Integer, default=30, comment="处理超时时间")
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    
    # 人工干预
    fallback_to_human = Column(Boolean, default=True, comment="回退到人工")
    human_threshold = Column(Float, default=0.3, comment="人工干预阈值")
    
    # 模块权重
    module_weights = Column(JSON, comment="模块权重配置")
    routing_rules = Column(JSON, comment="路由规则")
    
    # 状态信息
    enabled = Column(Boolean, default=True, comment="是否启用")
    use_count = Column(Integer, default=0, comment="使用次数")
    
    # 索引
    __table_args__ = (
        Index('idx_msg_proc_config_default', 'is_default'),
        Index('idx_msg_proc_config_enabled', 'enabled'),
    )