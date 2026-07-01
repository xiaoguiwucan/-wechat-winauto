"""
大模型相关数据模式
"""
from typing import Optional, List, Dict, Any, Union
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict


class LLMProvider(str, Enum):
    """大模型提供商"""
    OPENAI = "openai"
    DEEPSEEK = "deepseek"
    KIMI = "kimi"  # 月之暗面（Moonshot / Kimi），OpenAI兼容
    QWEN = "qwen"
    ZHIPU = "zhipu"
    BAICHUAN = "baichuan"
    BAILIAN = "bailian"  # 阿里云百炼
    COZE = "coze"  # 扣子
    GOOGLE = "google"  # Google Gemini
    CUSTOM = "custom"


class LLMModel(str, Enum):
    """支持的模型"""
    # OpenAI
    GPT_3_5_TURBO = "gpt-3.5-turbo"
    GPT_4 = "gpt-4"
    GPT_4_TURBO = "gpt-4-turbo"
    GPT_4O = "gpt-4o"
    GPT_4O_MINI = "gpt-4o-mini"
    
    # DeepSeek
    DEEPSEEK_CHAT = "deepseek-chat"
    DEEPSEEK_CODER = "deepseek-coder"
    DEEPSEEK_V4_PRO = "deepseek-v4-pro"
    DEEPSEEK_V4_FLASH = "deepseek-v4-flash"
    
    # 通义千问
    QWEN_TURBO = "qwen-turbo"
    QWEN_PLUS = "qwen-plus"
    QWEN_MAX = "qwen-max"
    QWEN_LONG = "qwen-long"
    
    # 智谱AI
    GLM_4 = "glm-4"
    GLM_4_FLASH = "glm-4-flash"
    GLM_3_TURBO = "glm-3-turbo"
    
    # 百川
    BAICHUAN2_TURBO = "baichuan2-turbo"
    BAICHUAN2_7B = "baichuan2-7b"


class LLMStatus(str, Enum):
    """模型状态"""
    ACTIVE = "active"
    INACTIVE = "inactive"
    ERROR = "error"
    RATE_LIMITED = "rate_limited"
    MAINTENANCE = "maintenance"


class MessageRole(str, Enum):
    """消息角色"""
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


# === 基础数据模式 ===

class ChatMessage(BaseModel):
    """聊天消息"""
    role: MessageRole
    content: str
    name: Optional[str] = None
    timestamp: Optional[datetime] = None


class LLMConfigBase(BaseModel):
    """LLM配置基础模式"""
    name: str = Field(..., min_length=1, max_length=100, description="配置名称")
    provider: LLMProvider = Field(..., description="服务商")
    model: str = Field(..., description="模型名称")
    api_key: str = Field(..., min_length=1, description="API密钥")
    api_base: Optional[str] = Field(None, description="API基础URL")
    
    # 模型参数
    temperature: float = Field(0.3, ge=0.0, le=2.0, description="创造性参数")
    max_tokens: int = Field(2048, ge=1, le=32768, description="最大输出长度")
    top_p: float = Field(1.0, ge=0.0, le=1.0, description="核采样参数")
    frequency_penalty: float = Field(0.0, ge=-2.0, le=2.0, description="频率惩罚")
    presence_penalty: float = Field(0.0, ge=-2.0, le=2.0, description="存在惩罚")
    
    # 请求配置
    timeout: int = Field(30, ge=1, le=300, description="请求超时时间(秒)")
    max_retries: int = Field(3, ge=0, le=10, description="最大重试次数")
    retry_delay: int = Field(1, ge=0, le=60, description="重试延迟(秒)")
    
    # 限流配置
    rate_limit_rpm: Optional[int] = Field(None, ge=1, description="每分钟请求数限制")
    rate_limit_tpm: Optional[int] = Field(None, ge=1, description="每分钟Token数限制")
    
    # 状态
    enabled: bool = Field(True, description="是否启用")
    priority: int = Field(1, ge=1, le=10, description="优先级(1-10)")
    
    # 标签和描述
    tags: List[str] = Field(default_factory=list, description="标签")
    description: Optional[str] = Field(None, max_length=500, description="描述")
    
    model_config = ConfigDict(str_strip_whitespace=True)


class LLMConfigCreate(LLMConfigBase):
    """创建LLM配置"""
    pass


class LLMConfigUpdate(BaseModel):
    """更新LLM配置"""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    provider: Optional[LLMProvider] = None
    model: Optional[str] = None
    api_key: Optional[str] = Field(None, min_length=1)
    api_base: Optional[str] = None
    
    # 模型参数
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(None, ge=1, le=32768)
    top_p: Optional[float] = Field(None, ge=0.0, le=1.0)
    frequency_penalty: Optional[float] = Field(None, ge=-2.0, le=2.0)
    presence_penalty: Optional[float] = Field(None, ge=-2.0, le=2.0)
    
    # 请求配置
    timeout: Optional[int] = Field(None, ge=1, le=300)
    max_retries: Optional[int] = Field(None, ge=0, le=10)
    retry_delay: Optional[int] = Field(None, ge=0, le=60)
    
    # 限流配置
    rate_limit_rpm: Optional[int] = Field(None, ge=1)
    rate_limit_tpm: Optional[int] = Field(None, ge=1)
    
    # 状态
    enabled: Optional[bool] = None
    priority: Optional[int] = Field(None, ge=1, le=10)
    
    # 标签和描述
    tags: Optional[List[str]] = None
    description: Optional[str] = Field(None, max_length=500)


class LLMConfigInDB(LLMConfigBase):
    """数据库中的LLM配置"""
    id: int
    status: LLMStatus = LLMStatus.INACTIVE
    last_used: Optional[datetime] = None
    error_count: int = 0
    last_error: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    
    # 统计信息
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    total_tokens: int = 0
    
    model_config = ConfigDict(from_attributes=True)


# === 聊天请求和响应 ===

class ChatRequest(BaseModel):
    """聊天请求"""
    messages: List[ChatMessage] = Field(..., min_length=1, description="消息列表")
    model_id: Optional[int] = Field(None, description="指定模型ID")
    provider: Optional[LLMProvider] = Field(None, description="指定服务商")
    
    # 覆盖模型参数
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(None, ge=1, le=32768)
    top_p: Optional[float] = Field(None, ge=0.0, le=1.0)
    frequency_penalty: Optional[float] = Field(None, ge=-2.0, le=2.0)
    presence_penalty: Optional[float] = Field(None, ge=-2.0, le=2.0)
    
    # 响应配置
    stream: bool = Field(False, description="是否流式输出")
    include_usage: bool = Field(True, description="是否包含使用统计")
    
    # 元数据
    user_id: Optional[str] = Field(None, description="用户ID")
    session_id: Optional[str] = Field(None, description="会话ID")
    context: Optional[Dict[str, Any]] = Field(None, description="上下文信息")
    
    model_config = ConfigDict(protected_namespaces=())


class ChatUsage(BaseModel):
    """Token使用统计"""
    prompt_tokens: int = Field(..., description="输入Token数")
    completion_tokens: int = Field(..., description="输出Token数")
    total_tokens: int = Field(..., description="总Token数")


class ChatResponse(BaseModel):
    """聊天响应"""
    content: str = Field(..., description="生成的内容")
    model_used: str = Field(..., description="使用的模型")
    provider_used: LLMProvider = Field(..., description="使用的服务商")
    
    # 统计信息
    usage: Optional[ChatUsage] = None
    response_time: float = Field(..., description="响应时间(秒)")
    
    # 元数据
    request_id: str = Field(..., description="请求ID")
    timestamp: datetime = Field(..., description="响应时间戳")
    
    # 质量评估
    confidence: Optional[float] = Field(None, ge=0.0, le=1.0, description="置信度")
    safety_score: Optional[float] = Field(None, ge=0.0, le=1.0, description="安全分数")
    
    model_config = ConfigDict(protected_namespaces=())


class ChatStreamChunk(BaseModel):
    """流式响应块"""
    content: str = Field(..., description="增量内容")
    finished: bool = Field(..., description="是否完成")
    model_used: str = Field(..., description="使用的模型")
    provider_used: LLMProvider = Field(..., description="使用的服务商")
    
    # 最后一块包含统计信息
    usage: Optional[ChatUsage] = None
    response_time: Optional[float] = None
    request_id: str = Field(..., description="请求ID")
    timestamp: datetime = Field(..., description="时间戳")
    
    model_config = ConfigDict(protected_namespaces=())


# === 批量处理 ===

class BatchChatRequest(BaseModel):
    """批量聊天请求"""
    requests: List[ChatRequest] = Field(..., min_length=1, max_length=100, description="批量请求")
    parallel_limit: int = Field(5, ge=1, le=20, description="并发限制")
    fail_fast: bool = Field(False, description="快速失败模式")


class BatchChatResult(BaseModel):
    """批量聊天结果"""
    index: int = Field(..., description="请求索引")
    success: bool = Field(..., description="是否成功")
    response: Optional[ChatResponse] = None
    error: Optional[str] = None
    error_code: Optional[str] = None


class BatchChatResponse(BaseModel):
    """批量聊天响应"""
    total: int = Field(..., description="总请求数")
    successful: int = Field(..., description="成功数量")
    failed: int = Field(..., description="失败数量")
    results: List[BatchChatResult] = Field(..., description="结果列表")
    total_time: float = Field(..., description="总处理时间")


# === 模型管理 ===

class ModelInfo(BaseModel):
    """模型信息"""
    name: str = Field(..., description="模型名称")
    provider: LLMProvider = Field(..., description="服务商")
    description: Optional[str] = Field(None, description="模型描述")
    max_tokens: int = Field(..., description="最大Token数")
    supports_streaming: bool = Field(True, description="是否支持流式输出")
    supports_function_call: bool = Field(False, description="是否支持函数调用")
    
    # 定价信息
    input_price_per_1k: Optional[float] = Field(None, description="输入每1K Token价格")
    output_price_per_1k: Optional[float] = Field(None, description="输出每1K Token价格")
    
    # 性能信息
    avg_response_time: Optional[float] = Field(None, description="平均响应时间")
    availability: Optional[float] = Field(None, description="可用性")
    
    tags: List[str] = Field(default_factory=list, description="标签")


class LLMHealthCheck(BaseModel):
    """LLM健康检查"""
    config_id: int = Field(..., description="配置ID")
    provider: LLMProvider = Field(..., description="服务商")
    model: str = Field(..., description="模型名称")
    status: LLMStatus = Field(..., description="状态")
    
    # 检查结果
    is_healthy: bool = Field(..., description="是否健康")
    response_time: Optional[float] = Field(None, description="响应时间")
    error_message: Optional[str] = Field(None, description="错误信息")
    
    # 统计信息
    success_rate: float = Field(..., description="成功率")
    avg_response_time: float = Field(..., description="平均响应时间")
    last_success: Optional[datetime] = Field(None, description="最后成功时间")
    last_error: Optional[datetime] = Field(None, description="最后错误时间")
    
    check_time: datetime = Field(..., description="检查时间")


class LLMStats(BaseModel):
    """LLM统计信息"""
    total_configs: int = Field(..., description="总配置数")
    active_configs: int = Field(..., description="活跃配置数")
    
    # 请求统计
    total_requests: int = Field(..., description="总请求数")
    successful_requests: int = Field(..., description="成功请求数")
    failed_requests: int = Field(..., description="失败请求数")
    
    # Token统计
    total_tokens: int = Field(..., description="总Token数")
    prompt_tokens: int = Field(..., description="输入Token数")
    completion_tokens: int = Field(..., description="输出Token数")
    
    # 性能统计
    avg_response_time: float = Field(..., description="平均响应时间")
    success_rate: float = Field(..., description="总体成功率")
    
    # 按服务商统计
    provider_stats: Dict[str, Dict[str, Any]] = Field(..., description="按服务商统计")
    
    # 时间范围
    start_time: datetime = Field(..., description="统计开始时间")
    end_time: datetime = Field(..., description="统计结束时间")


# === 错误处理 ===

class LLMError(BaseModel):
    """LLM错误信息"""
    error_code: str = Field(..., description="错误代码")
    error_message: str = Field(..., description="错误消息")
    provider: LLMProvider = Field(..., description="服务商")
    model: str = Field(..., description="模型名称")
    timestamp: datetime = Field(..., description="错误时间")
    
    # 错误分类
    error_type: str = Field(..., description="错误类型")
    is_retryable: bool = Field(..., description="是否可重试")
    retry_after: Optional[int] = Field(None, description="重试等待时间(秒)")
    
    # 上下文信息
    request_id: Optional[str] = Field(None, description="请求ID")
    user_id: Optional[str] = Field(None, description="用户ID")
    additional_info: Optional[Dict[str, Any]] = Field(None, description="额外信息")


# === 搜索和过滤 ===

class LLMConfigSearch(BaseModel):
    """LLM配置搜索"""
    query: Optional[str] = Field(None, description="搜索关键词")
    provider: Optional[LLMProvider] = Field(None, description="服务商过滤")
    status: Optional[LLMStatus] = Field(None, description="状态过滤")
    enabled: Optional[bool] = Field(None, description="启用状态过滤")
    tags: Optional[List[str]] = Field(None, description="标签过滤")
    
    # 排序
    sort_by: str = Field("priority", description="排序字段")
    sort_order: str = Field("desc", description="排序顺序")
    
    # 分页
    skip: int = Field(0, ge=0, description="跳过数量")
    limit: int = Field(20, ge=1, le=100, description="返回数量")


class LLMConfigSearchResponse(BaseModel):
    """LLM配置搜索响应"""
    configs: List[LLMConfigInDB] = Field(..., description="配置列表")
    total: int = Field(..., description="总数")
    page: int = Field(..., description="当前页")
    size: int = Field(..., description="页大小")
    pages: int = Field(..., description="总页数")


# === 模型测试 ===

class ModelTestRequest(BaseModel):
    """模型测试请求"""
    config_id: int = Field(..., description="配置ID")
    test_message: str = Field("你好，请介绍一下自己", description="测试消息")
    include_system_prompt: bool = Field(True, description="是否包含系统提示")
    test_timeout: int = Field(30, ge=1, le=120, description="测试超时时间")


class ModelTestResult(BaseModel):
    """模型测试结果"""
    config_id: int = Field(..., description="配置ID")
    success: bool = Field(..., description="是否成功")
    
    # 测试结果
    response_content: Optional[str] = Field(None, description="响应内容")
    response_time: Optional[float] = Field(None, description="响应时间")
    token_usage: Optional[ChatUsage] = Field(None, description="Token使用")
    
    # 错误信息
    error_message: Optional[str] = Field(None, description="错误消息")
    error_type: Optional[str] = Field(None, description="错误类型")
    
    # 测试详情
    test_message: str = Field(..., description="测试消息")
    test_time: datetime = Field(..., description="测试时间")
    model_used: Optional[str] = Field(None, description="使用的模型")
    
    model_config = ConfigDict(protected_namespaces=())


# === 预设模板 ===

class PromptTemplate(BaseModel):
    """提示词模板"""
    id: Optional[int] = None
    name: str = Field(..., min_length=1, max_length=100, description="模板名称")
    description: Optional[str] = Field(None, max_length=500, description="模板描述")
    
    # 模板内容
    system_prompt: Optional[str] = Field(None, description="系统提示词")
    user_prompt_template: str = Field("", description="用户提示词模板")
    
    # 模板变量
    variables: Dict[str, str] = Field(default_factory=dict, description="模板变量及其描述")
    
    # 分类和标签
    category: str = Field("general", description="模板分类")
    tags: List[str] = Field(default_factory=list, description="标签")
    
    # 使用配置
    recommended_models: List[str] = Field(default_factory=list, description="推荐模型")
    default_params: Dict[str, Any] = Field(default_factory=dict, description="默认参数")
    
    # 状态
    is_active: bool = Field(True, description="是否激活")
    is_public: bool = Field(True, description="是否公开")
    created_by: Optional[str] = Field(None, description="创建者")
    
    # 时间戳
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    model_config = ConfigDict(from_attributes=True)


class PromptTemplateUpdate(BaseModel):
    """更新提示词模板（部分字段）"""
    name: Optional[str] = Field(None, min_length=1, max_length=100, description="模板名称")
    description: Optional[str] = Field(None, max_length=500, description="模板描述")
    system_prompt: Optional[str] = Field(None, description="系统提示词")
    user_prompt_template: Optional[str] = Field(None, description="用户提示词模板")
    variables: Optional[Dict[str, str]] = Field(None, description="模板变量及其描述")
    category: Optional[str] = Field(None, description="模板分类")
    tags: Optional[List[str]] = Field(None, description="标签")
    recommended_models: Optional[List[str]] = Field(None, description="推荐模型")
    default_params: Optional[Dict[str, Any]] = Field(None, description="默认参数")
    is_active: Optional[bool] = Field(None, description="是否激活")
    is_public: Optional[bool] = Field(None, description="是否公开")


def prompt_template_content(
    system_prompt: Optional[str],
    user_prompt_template: Optional[str],
) -> str:
    """聊天场景正文：优先 system_prompt，否则 user_prompt_template。"""
    sp = (system_prompt or "").strip()
    up = (user_prompt_template or "").strip()
    return sp or up


class PromptTemplateApply(BaseModel):
    """应用提示词模板"""
    template_id: int = Field(..., description="模板ID")
    variables: Dict[str, str] = Field(..., description="模板变量值")
    additional_context: Optional[str] = Field(None, description="额外上下文")