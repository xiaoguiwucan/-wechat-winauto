"""
大模型配置相关数据模型
"""
from sqlalchemy import Column, Integer, String, Boolean, Float, DateTime, Text, JSON
from datetime import datetime

from .base import BaseModel


class LLMConfig(BaseModel):
    """大模型配置表"""
    __tablename__ = "llm_configs"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="配置名称")
    provider = Column(String(20), nullable=False, comment="服务商")
    model = Column(String(100), nullable=False, comment="模型名称")
    api_key = Column(Text, nullable=False, comment="API密钥")
    api_base = Column(String(500), comment="API基础URL")
    
    # 模型参数
    temperature = Column(Float, default=0.3, comment="创造性参数")
    max_tokens = Column(Integer, default=2048, comment="最大输出长度")
    top_p = Column(Float, default=1.0, comment="核采样参数")
    frequency_penalty = Column(Float, default=0.0, comment="频率惩罚")
    presence_penalty = Column(Float, default=0.0, comment="存在惩罚")
    
    # 请求配置
    timeout = Column(Integer, default=30, comment="请求超时时间(秒)")
    max_retries = Column(Integer, default=3, comment="最大重试次数")
    retry_delay = Column(Integer, default=1, comment="重试延迟(秒)")
    
    # 限流配置
    rate_limit_rpm = Column(Integer, comment="每分钟请求数限制")
    rate_limit_tpm = Column(Integer, comment="每分钟Token数限制")
    
    # 状态
    enabled = Column(Boolean, default=True, comment="是否启用")
    status = Column(String(20), default="inactive", comment="状态")
    priority = Column(Integer, default=1, comment="优先级(1-10)")
    
    # 使用统计
    total_requests = Column(Integer, default=0, comment="总请求数")
    successful_requests = Column(Integer, default=0, comment="成功请求数")
    failed_requests = Column(Integer, default=0, comment="失败请求数")
    total_tokens = Column(Integer, default=0, comment="总Token数")
    
    # 错误信息
    error_count = Column(Integer, default=0, comment="错误次数")
    last_error = Column(Text, comment="最后错误信息")
    last_used = Column(DateTime, comment="最后使用时间")
    
    # 标签和描述
    tags = Column(JSON, default=list, comment="标签")
    description = Column(Text, comment="描述")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 索引
    __table_args__ = (
        {"comment": "大模型配置表"},
    )


class LLMLog(BaseModel):
    """大模型调用日志表"""
    __tablename__ = "llm_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # 请求信息
    request_id = Column(String(100), unique=True, index=True, nullable=False, comment="请求ID")
    config_id = Column(Integer, nullable=False, comment="配置ID")
    provider = Column(String(20), nullable=False, comment="服务商")
    model = Column(String(100), nullable=False, comment="模型名称")
    
    # 请求内容
    messages = Column(JSON, nullable=False, comment="消息内容")
    system_prompt = Column(Text, comment="系统提示词")
    
    # 请求参数
    temperature = Column(Float, comment="温度参数")
    max_tokens = Column(Integer, comment="最大Token数")
    top_p = Column(Float, comment="核采样参数")
    frequency_penalty = Column(Float, comment="频率惩罚")
    presence_penalty = Column(Float, comment="存在惩罚")
    
    # 响应信息
    response_content = Column(Text, comment="响应内容")
    response_time = Column(Float, comment="响应时间(秒)")
    
    # Token使用
    prompt_tokens = Column(Integer, default=0, comment="输入Token数")
    completion_tokens = Column(Integer, default=0, comment="输出Token数")
    total_tokens = Column(Integer, default=0, comment="总Token数")
    
    # 状态和错误
    success = Column(Boolean, default=False, comment="是否成功")
    error_code = Column(String(50), comment="错误代码")
    error_message = Column(Text, comment="错误消息")
    
    # 质量评估
    confidence = Column(Float, comment="置信度")
    safety_score = Column(Float, comment="安全分数")
    
    # 用户信息
    user_id = Column(String(100), comment="用户ID")
    session_id = Column(String(100), comment="会话ID")
    chat_id = Column(String(100), comment="聊天ID")
    
    # 上下文信息
    context = Column(JSON, comment="上下文信息")
    
    # 时间戳
    timestamp = Column(DateTime, default=datetime.utcnow, index=True, comment="时间戳")
    
    # 索引
    __table_args__ = (
        {"comment": "大模型调用日志表"},
    )


class PromptTemplate(BaseModel):
    """提示词模板表"""
    __tablename__ = "prompt_templates"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="模板名称")
    description = Column(Text, comment="模板描述")
    
    # 模板内容
    system_prompt = Column(Text, comment="系统提示词")
    user_prompt_template = Column(Text, nullable=False, comment="用户提示词模板")
    
    # 模板变量
    variables = Column(JSON, default=dict, comment="模板变量及其描述")
    
    # 分类和标签
    category = Column(String(50), default="general", comment="模板分类")
    tags = Column(JSON, default=list, comment="标签")
    
    # 使用配置
    recommended_models = Column(JSON, default=list, comment="推荐模型")
    default_params = Column(JSON, default=dict, comment="默认参数")
    
    # 状态
    is_active = Column(Boolean, default=True, comment="是否激活")
    is_public = Column(Boolean, default=True, comment="是否公开")
    
    # 使用统计
    use_count = Column(Integer, default=0, comment="使用次数")
    last_used = Column(DateTime, comment="最后使用时间")
    
    # 创建者
    created_by = Column(String(100), comment="创建者")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 索引
    __table_args__ = (
        {"comment": "提示词模板表"},
    )


class LLMUsageStats(BaseModel):
    """大模型使用统计表"""
    __tablename__ = "llm_usage_stats"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # 统计维度
    stat_date = Column(String(10), nullable=False, index=True, comment="统计日期(YYYY-MM-DD)")
    config_id = Column(Integer, comment="配置ID")
    provider = Column(String(20), comment="服务商")
    model = Column(String(100), comment="模型名称")
    user_id = Column(String(100), comment="用户ID")
    
    # 请求统计
    total_requests = Column(Integer, default=0, comment="总请求数")
    successful_requests = Column(Integer, default=0, comment="成功请求数")
    failed_requests = Column(Integer, default=0, comment="失败请求数")
    
    # Token统计
    total_tokens = Column(Integer, default=0, comment="总Token数")
    prompt_tokens = Column(Integer, default=0, comment="输入Token数")
    completion_tokens = Column(Integer, default=0, comment="输出Token数")
    
    # 性能统计
    total_response_time = Column(Float, default=0.0, comment="总响应时间")
    avg_response_time = Column(Float, default=0.0, comment="平均响应时间")
    min_response_time = Column(Float, comment="最小响应时间")
    max_response_time = Column(Float, comment="最大响应时间")
    
    # 成本统计
    estimated_cost = Column(Float, default=0.0, comment="预估成本")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 复合索引
    __table_args__ = (
        {"comment": "大模型使用统计表"},
    )


class LLMRateLimit(BaseModel):
    """大模型限流记录表"""
    __tablename__ = "llm_rate_limits"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # 限流维度
    config_id = Column(Integer, nullable=False, comment="配置ID")
    limit_type = Column(String(10), nullable=False, comment="限流类型(rpm/tpm)")
    window_start = Column(DateTime, nullable=False, index=True, comment="窗口开始时间")
    
    # 使用情况
    current_count = Column(Integer, default=0, comment="当前使用量")
    limit_value = Column(Integer, nullable=False, comment="限制值")
    
    # 状态
    is_exceeded = Column(Boolean, default=False, comment="是否超限")
    reset_time = Column(DateTime, comment="重置时间")
    
    # 时间戳
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间")
    
    # 复合索引
    __table_args__ = (
        {"comment": "大模型限流记录表"},
    )