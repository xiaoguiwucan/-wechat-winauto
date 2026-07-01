"""
消息处理数据模式
"""
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum




class MessageType(str, Enum):
    """消息类型"""
    TEXT = "text"
    IMAGE = "image"
    FILE = "file"
    VOICE = "voice"
    VIDEO = "video"
    LINK = "link"
    LOCATION = "location"
    SYSTEM = "system"


class MessageSource(str, Enum):
    """消息来源"""
    WECHAT_GROUP = "wechat_group"
    WECHAT_PRIVATE = "wechat_private"
    API = "api"
    SYSTEM = "system"
    TEST = "test"


class IntentType(str, Enum):
    """意图类型"""
    GREETING = "greeting"           # 问候
    FAQ_INQUIRY = "faq_inquiry"     # FAQ查询
    PRODUCT_INQUIRY = "product_inquiry"  # 商品查询
    PRODUCT_RECOMMEND = "product_recommend"  # 商品推荐
    COMPLAINT = "complaint"         # 投诉
    PRAISE = "praise"              # 表扬
    ORDER_INQUIRY = "order_inquiry"  # 订单查询
    REFUND_INQUIRY = "refund_inquiry"  # 退款查询
    SHIPPING_INQUIRY = "shipping_inquiry"  # 物流查询
    PRICE_INQUIRY = "price_inquiry"  # 价格查询
    GOODBYE = "goodbye"            # 告别
    CHITCHAT = "chitchat"          # 闲聊
    UNKNOWN = "unknown"            # 未知意图


class ProcessingStrategy(str, Enum):
    """处理策略"""
    KEYWORD_FIRST = "keyword_first"    # 关键词优先
    FAQ_FIRST = "faq_first"           # FAQ优先
    LLM_FIRST = "llm_first"           # LLM优先
    BALANCED = "balanced"             # 平衡策略
    SMART = "smart"                   # 智能策略


class SentimentType(str, Enum):
    """情感类型"""
    POSITIVE = "positive"    # 积极
    NEGATIVE = "negative"    # 消极
    NEUTRAL = "neutral"      # 中性
    ANGRY = "angry"         # 愤怒
    CONFUSED = "confused"   # 困惑
    SATISFIED = "satisfied" # 满意


class ProcessingPriority(str, Enum):
    """处理优先级"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


# 基础消息模式
class IncomingMessage(BaseModel):
    """接收的消息"""
    content: str = Field(..., description="消息内容")
    message_type: MessageType = Field(default=MessageType.TEXT, description="消息类型")
    source: MessageSource = Field(..., description="消息来源")
    sender_id: str = Field(..., description="发送者ID")
    sender_name: Optional[str] = Field(None, description="发送者昵称")
    group_id: Optional[str] = Field(None, description="聊天配置ID")
    group_name: Optional[str] = Field(None, description="群组/私聊名称")
    timestamp: datetime = Field(default_factory=datetime.now, description="消息时间")
    extra_data: Optional[Dict[str, Any]] = Field(None, description="额外数据")


class MessageContext(BaseModel):
    """消息上下文"""
    conversation_id: str = Field(..., description="对话ID")
    previous_messages: List[Dict[str, Any]] = Field(default_factory=list, description="历史消息")
    user_profile: Optional[Dict[str, Any]] = Field(None, description="用户画像")
    session_data: Optional[Dict[str, Any]] = Field(None, description="会话数据")
    group_config: Optional[Dict[str, Any]] = Field(None, description="群组配置")


class IntentRecognitionResult(BaseModel):
    """意图识别结果"""
    intent: IntentType = Field(..., description="识别的意图")
    confidence: float = Field(..., ge=0, le=1, description="置信度")
    entities: Dict[str, Any] = Field(default_factory=dict, description="提取的实体")
    keywords: List[str] = Field(default_factory=list, description="关键词")
    sentiment: SentimentType = Field(default=SentimentType.NEUTRAL, description="情感倾向")
    sentiment_score: float = Field(default=0.0, ge=-1, le=1, description="情感得分")


class ProcessingRule(BaseModel):
    """处理规则"""
    name: str = Field(..., description="规则名称")
    conditions: Dict[str, Any] = Field(..., description="触发条件")
    actions: List[Dict[str, Any]] = Field(..., description="执行动作")
    priority: int = Field(default=0, description="优先级")
    enabled: bool = Field(default=True, description="是否启用")


class ResponseCandidate(BaseModel):
    """回复候选"""
    content: str = Field(..., description="回复内容")
    source: str = Field(..., description="来源模块")
    confidence: float = Field(..., ge=0, le=1, description="置信度")
    response_type: str = Field(..., description="回复类型")
    record_metadata: Optional[Dict[str, Any]] = Field(None, description="元数据")


class ProcessingResult(BaseModel):
    """处理结果"""
    message_id: str = Field(..., description="消息ID")
    intent_result: IntentRecognitionResult = Field(..., description="意图识别结果")
    candidates: List[ResponseCandidate] = Field(..., description="回复候选列表")
    selected_response: Optional[ResponseCandidate] = Field(None, description="选中的回复")
    processing_time: float = Field(..., description="处理时间(秒)")
    used_modules: List[str] = Field(default_factory=list, description="使用的模块")
    should_reply: bool = Field(default=True, description="是否应该回复")
    needs_human: bool = Field(default=False, description="是否需要人工")
    priority: ProcessingPriority = Field(default=ProcessingPriority.NORMAL, description="处理优先级")


class MessageProcessRequest(BaseModel):
    """消息处理请求"""
    message: IncomingMessage = Field(..., description="输入消息")
    context: Optional[MessageContext] = Field(None, description="消息上下文")
    strategy: ProcessingStrategy = Field(default=ProcessingStrategy.SMART, description="处理策略")
    rules: Optional[List[ProcessingRule]] = Field(None, description="自定义规则")
    options: Optional[Dict[str, Any]] = Field(None, description="处理选项")


class BatchProcessRequest(BaseModel):
    """批量处理请求"""
    messages: List[MessageProcessRequest] = Field(..., description="消息列表")
    parallel_limit: int = Field(default=5, ge=1, le=20, description="并发限制")
    fail_fast: bool = Field(default=False, description="快速失败")


class BatchProcessResult(BaseModel):
    """批量处理结果"""
    total: int = Field(..., description="总数量")
    successful: int = Field(..., description="成功数量")
    failed: int = Field(..., description="失败数量")
    results: List[ProcessingResult] = Field(..., description="处理结果列表")
    errors: List[Dict[str, str]] = Field(default_factory=list, description="错误列表")
    processing_time: float = Field(..., description="总处理时间")


# 统计和分析相关
class ProcessingStats(BaseModel):
    """处理统计"""
    total_messages: int = Field(..., description="总消息数")
    processed_messages: int = Field(..., description="已处理消息数")
    avg_processing_time: float = Field(..., description="平均处理时间")
    intent_distribution: Dict[str, int] = Field(..., description="意图分布")
    module_usage: Dict[str, int] = Field(..., description="模块使用统计")
    response_sources: Dict[str, int] = Field(..., description="回复来源统计")
    sentiment_distribution: Dict[str, int] = Field(..., description="情感分布")
    human_intervention_rate: float = Field(..., description="人工干预率")


class ConversationAnalysis(BaseModel):
    """对话分析"""
    conversation_id: str = Field(..., description="对话ID")
    message_count: int = Field(..., description="消息数量")
    duration_minutes: float = Field(..., description="持续时间(分钟)")
    intents: List[IntentType] = Field(..., description="涉及意图")
    sentiment_trend: List[float] = Field(..., description="情感趋势")
    resolution_status: str = Field(..., description="解决状态")
    satisfaction_score: Optional[float] = Field(None, description="满意度评分")


# 配置相关
class ProcessingConfig(BaseModel):
    """处理配置"""
    default_strategy: ProcessingStrategy = Field(default=ProcessingStrategy.SMART, description="默认策略")
    intent_threshold: float = Field(default=0.7, ge=0, le=1, description="意图识别阈值")
    response_threshold: float = Field(default=0.6, ge=0, le=1, description="回复置信度阈值")
    max_candidates: int = Field(default=5, ge=1, le=20, description="最大候选数")
    enable_context: bool = Field(default=True, description="启用上下文")
    enable_learning: bool = Field(default=True, description="启用学习")
    timeout_seconds: int = Field(default=30, ge=1, le=300, description="处理超时时间")
    fallback_to_human: bool = Field(default=True, description="回退到人工")


class MessageProcessingUpdate(BaseModel):
    """消息处理更新"""
    default_strategy: Optional[ProcessingStrategy] = Field(None, description="默认策略")
    intent_threshold: Optional[float] = Field(None, ge=0, le=1, description="意图识别阈值")
    response_threshold: Optional[float] = Field(None, ge=0, le=1, description="回复置信度阈值")
    max_candidates: Optional[int] = Field(None, ge=1, le=20, description="最大候选数")
    enable_context: Optional[bool] = Field(None, description="启用上下文")
    enable_learning: Optional[bool] = Field(None, description="启用学习")
    timeout_seconds: Optional[int] = Field(None, ge=1, le=300, description="处理超时时间")
    fallback_to_human: Optional[bool] = Field(None, description="回退到人工")


# 测试和调试相关
class MessageTestRequest(BaseModel):
    """消息测试请求"""
    message_content: str = Field(..., description="测试消息内容")
    sender_id: str = Field(default="test_user", description="测试用户ID")
    group_id: Optional[str] = Field(None, description="测试聊天配置ID")
    strategy: ProcessingStrategy = Field(default=ProcessingStrategy.SMART, description="处理策略")
    include_debug: bool = Field(default=True, description="包含调试信息")


class MessageTestResult(BaseModel):
    """消息测试结果"""
    success: bool = Field(..., description="是否成功")
    result: Optional[ProcessingResult] = Field(None, description="处理结果")
    debug_info: Optional[Dict[str, Any]] = Field(None, description="调试信息")
    error_message: Optional[str] = Field(None, description="错误信息")
    processing_steps: List[Dict[str, str]] = Field(default_factory=list, description="处理步骤")


# 智能路由相关
class RoutingRule(BaseModel):
    """路由规则"""
    name: str = Field(..., description="规则名称")
    conditions: Dict[str, Any] = Field(..., description="条件")
    target_modules: List[str] = Field(..., description="目标模块")
    weights: Optional[Dict[str, float]] = Field(None, description="权重")
    enabled: bool = Field(default=True, description="是否启用")


class ModuleResponse(BaseModel):
    """模块响应"""
    module_name: str = Field(..., description="模块名称")
    response_content: Optional[str] = Field(None, description="响应内容")
    confidence: float = Field(..., ge=0, le=1, description="置信度")
    processing_time: float = Field(..., description="处理时间")
    record_metadata: Optional[Dict[str, Any]] = Field(None, description="元数据")
    success: bool = Field(..., description="是否成功")
    error_message: Optional[str] = Field(None, description="错误信息")


class RoutingResult(BaseModel):
    """路由结果"""
    triggered_modules: List[str] = Field(..., description="触发的模块")
    module_responses: List[ModuleResponse] = Field(..., description="模块响应")
    best_response: Optional[ModuleResponse] = Field(None, description="最佳响应")
    routing_time: float = Field(..., description="路由时间")
    total_time: float = Field(..., description="总时间")