"""
应用配置设置
"""
import os
from typing import List, Optional
from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """应用设置类"""
    
    # 应用基础配置
    app_name: str = Field(default="智能微信客服机器人系统", description="应用名称")
    app_version: str = Field(default="1.0.0", description="应用版本")
    debug: bool = Field(default=False, description="调试模式")
    secret_key: str = Field(default="your-secret-key-change-this-in-production", description="应用密钥")
    
    # 服务器配置
    host: str = Field(default="0.0.0.0", description="服务器地址")
    port: int = Field(default=8000, description="服务器端口")
    
    # 数据库配置
    database_url: str = Field(default="sqlite:///./wxservice.db", description="数据库连接URL")
    database_echo: bool = Field(default=False, description="数据库SQL日志")
    
    # JWT配置
    jwt_secret_key: str = Field(default="your-jwt-secret-key-change-this-in-production", description="JWT密钥")
    jwt_algorithm: str = Field(default="HS256", description="JWT算法")
    jwt_access_token_expire_minutes: int = Field(default=1440, description="JWT过期时间(分钟)")
    
    # 文件上传配置
    upload_dir: str = Field(default="./uploads", description="上传文件目录")
    max_file_size: int = Field(default=10485760, description="最大文件大小(字节)")
    
    # 微信配置
    wechat_debug: bool = Field(default=False, description="微信调试模式")
    wechat_timeout: int = Field(default=30, description="微信操作超时时间")
    
    # LLM配置
    # OpenAI
    openai_api_key: Optional[str] = Field(default=None, description="OpenAI API Key")
    openai_base_url: str = Field(default="https://api.openai.com/v1", description="OpenAI Base URL")
    openai_model: str = Field(default="gpt-3.5-turbo", description="OpenAI模型")
    
    # Deepseek
    deepseek_api_key: Optional[str] = Field(default=None, description="Deepseek API Key")
    deepseek_base_url: str = Field(default="https://api.deepseek.com/v1", description="Deepseek Base URL")
    deepseek_model: str = Field(default="deepseek-v4-flash", description="Deepseek模型")
    
    # 通义千问
    qwen_api_key: Optional[str] = Field(default=None, description="Qwen API Key")
    qwen_base_url: str = Field(default="https://dashscope.aliyuncs.com/api/v1", description="Qwen Base URL")
    qwen_model: str = Field(default="qwen-plus", description="Qwen模型")
    
    # 日志配置
    log_level: str = Field(default="INFO", description="日志级别")
    log_file: str = Field(default="./logs/wxservice.log", description="日志文件路径")
    log_max_size: int = Field(default=10485760, description="日志文件最大大小")
    log_backup_count: int = Field(default=5, description="日志备份数量")
    
    # Redis配置
    redis_url: str = Field(default="redis://localhost:6379/0", description="Redis连接URL")
    redis_enabled: bool = Field(default=False, description="是否启用Redis")
    
    # Kafka配置
    kafka_bootstrap_servers: Optional[str] = Field(default=None, description="Kafka服务器地址，格式: host:port")
    kafka_topic: Optional[str] = Field(default=None, description="Kafka主题")
    kafka_bot_id: Optional[str] = Field(default=None, description="Bot ID标识")
    kafka_key: Optional[str] = Field(default=None, description="Kafka消息Key")
    kafka_sign_secret: Optional[str] = Field(default=None, description="Kafka消息签名密钥，用于HMAC-SHA256签名")
    
    # 监控配置
    enable_metrics: bool = Field(default=True, description="启用监控")
    metrics_path: str = Field(default="/metrics", description="监控指标路径")
    
    # CORS配置
    cors_origins: List[str] = Field(
        default=["http://localhost:3000", "http://127.0.0.1:3000"],
        description="CORS允许的源"
    )
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False
        
    @property
    def is_development(self) -> bool:
        """是否为开发环境"""
        return self.debug
        
    @property
    def log_dir(self) -> str:
        """日志目录"""
        return os.path.dirname(self.log_file)
        
    def create_upload_dir(self) -> None:
        """创建上传目录"""
        os.makedirs(self.upload_dir, exist_ok=True)
        
    def create_log_dir(self) -> None:
        """创建日志目录"""
        os.makedirs(self.log_dir, exist_ok=True)


# 全局设置实例
settings = Settings()