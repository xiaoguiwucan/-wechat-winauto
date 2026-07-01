"""
系统配置数据模式

定义系统配置、日志管理、系统监控相关的数据结构和验证规则。
"""

from datetime import datetime
from typing import List, Dict, Any, Optional, Union
from pydantic import BaseModel, Field, validator
from enum import Enum


class ConfigType(str, Enum):
    """配置类型"""
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    JSON = "json"
    LIST = "list"
    PASSWORD = "password"
    EMAIL = "email"
    URL = "url"
    FILE_PATH = "file_path"


class ConfigCategory(str, Enum):
    """配置分类"""
    SYSTEM = "system"           # 系统配置
    DATABASE = "database"       # 数据库配置
    SECURITY = "security"       # 安全配置
    EMAIL = "email"            # 邮件配置
    WECHAT = "wechat"          # 微信配置
    LLM = "llm"               # 大模型配置
    LOGGING = "logging"        # 日志配置
    CACHE = "cache"           # 缓存配置
    STORAGE = "storage"        # 存储配置
    NOTIFICATION = "notification"  # 通知配置
    SCHEDULER = "scheduler"    # 调度器配置
    MONITORING = "monitoring"  # 监控配置


class LogLevel(str, Enum):
    """日志级别"""
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class SystemStatus(str, Enum):
    """系统状态"""
    NORMAL = "normal"         # 正常运行
    MAINTENANCE = "maintenance"  # 维护模式
    DEGRADED = "degraded"     # 降级运行
    ERROR = "error"           # 错误状态


class ConfigBase(BaseModel):
    """配置基础模型"""
    key: str = Field(..., description="配置键")
    value: Any = Field(..., description="配置值")
    type: ConfigType = Field(..., description="配置类型")
    category: ConfigCategory = Field(..., description="配置分类")
    title: str = Field(..., description="配置标题")
    description: Optional[str] = Field(None, description="配置描述")
    default_value: Optional[Any] = Field(None, description="默认值")
    is_required: bool = Field(False, description="是否必需")
    is_sensitive: bool = Field(False, description="是否敏感信息")
    validation_rules: Optional[Dict[str, Any]] = Field(None, description="验证规则")


class ConfigCreate(ConfigBase):
    """创建配置"""
    pass


class ConfigUpdate(BaseModel):
    """更新配置"""
    value: Optional[Any] = Field(None, description="配置值")
    title: Optional[str] = Field(None, description="配置标题")
    description: Optional[str] = Field(None, description="配置描述")
    is_required: Optional[bool] = Field(None, description="是否必需")
    is_sensitive: Optional[bool] = Field(None, description="是否敏感信息")
    validation_rules: Optional[Dict[str, Any]] = Field(None, description="验证规则")


class ConfigInDB(ConfigBase):
    """数据库中的配置"""
    id: int
    version: int = Field(1, description="版本号")
    is_active: bool
    is_system: bool = Field(False, description="是否系统配置")
    created_by: int
    created_at: datetime
    updated_at: datetime


class ConfigValidation(BaseModel):
    """配置验证结果"""
    is_valid: bool = Field(description="是否有效")
    errors: List[str] = Field(default=[], description="错误信息")
    warnings: List[str] = Field(default=[], description="警告信息")


class ConfigImportData(BaseModel):
    """配置导入数据"""
    configs: List[ConfigBase] = Field(description="配置列表")
    override_existing: bool = Field(False, description="是否覆盖已存在的配置")
    validate_only: bool = Field(False, description="是否仅验证不导入")


class ConfigExportData(BaseModel):
    """配置导出数据"""
    category: Optional[ConfigCategory] = Field(None, description="导出分类")
    include_sensitive: bool = Field(False, description="是否包含敏感信息")
    format: str = Field("json", description="导出格式")


class LogConfigBase(BaseModel):
    """日志配置基础模型"""
    logger_name: str = Field(..., description="日志器名称")
    level: LogLevel = Field(..., description="日志级别")
    file_path: Optional[str] = Field(None, description="日志文件路径")
    max_file_size: int = Field(10485760, description="最大文件大小(字节)")  # 10MB
    backup_count: int = Field(5, description="备份文件数量")
    format_string: str = Field(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        description="日志格式"
    )
    is_enabled: bool = Field(True, description="是否启用")


class LogConfigCreate(LogConfigBase):
    """创建日志配置"""
    pass


class LogConfigUpdate(BaseModel):
    """更新日志配置"""
    level: Optional[LogLevel] = Field(None, description="日志级别")
    file_path: Optional[str] = Field(None, description="日志文件路径")
    max_file_size: Optional[int] = Field(None, description="最大文件大小")
    backup_count: Optional[int] = Field(None, description="备份文件数量")
    format_string: Optional[str] = Field(None, description="日志格式")
    is_enabled: Optional[bool] = Field(None, description="是否启用")


class LogConfigInDB(LogConfigBase):
    """数据库中的日志配置"""
    id: int
    created_at: datetime
    updated_at: datetime


class LogFile(BaseModel):
    """日志文件信息"""
    name: str = Field(description="文件名")
    path: str = Field(description="文件路径")
    size: int = Field(description="文件大小(字节)")
    created_at: datetime = Field(description="创建时间")
    modified_at: datetime = Field(description="修改时间")
    lines_count: Optional[int] = Field(None, description="行数")


class LogQuery(BaseModel):
    """日志查询参数"""
    logger_name: Optional[str] = Field(None, description="日志器名称")
    level: Optional[LogLevel] = Field(None, description="日志级别")
    start_time: Optional[datetime] = Field(None, description="开始时间")
    end_time: Optional[datetime] = Field(None, description="结束时间")
    keyword: Optional[str] = Field(None, description="关键词")
    limit: int = Field(100, description="返回记录数")
    offset: int = Field(0, description="偏移量")


class LogEntry(BaseModel):
    """日志条目"""
    timestamp: datetime = Field(description="时间戳")
    logger_name: str = Field(description="日志器名称")
    level: str = Field(description="日志级别")
    message: str = Field(description="日志消息")
    thread_id: Optional[str] = Field(None, description="线程ID")
    process_id: Optional[str] = Field(None, description="进程ID")
    file_path: Optional[str] = Field(None, description="文件路径")
    line_number: Optional[int] = Field(None, description="行号")


class SystemMonitorBase(BaseModel):
    """系统监控基础模型"""
    metric_name: str = Field(..., description="指标名称")
    metric_type: str = Field(..., description="指标类型")  # counter, gauge, histogram
    value: float = Field(..., description="指标值")
    unit: str = Field(..., description="单位")
    tags: Optional[Dict[str, str]] = Field(None, description="标签")
    description: Optional[str] = Field(None, description="描述")


class SystemMetrics(BaseModel):
    """系统指标"""
    timestamp: datetime = Field(description="时间戳")
    cpu_usage: float = Field(description="CPU使用率(%)")
    memory_usage: float = Field(description="内存使用率(%)")
    memory_total: int = Field(description="总内存(MB)")
    memory_used: int = Field(description="已用内存(MB)")
    disk_usage: float = Field(description="磁盘使用率(%)")
    disk_total: int = Field(description="总磁盘空间(GB)")
    disk_used: int = Field(description="已用磁盘空间(GB)")
    network_io: Dict[str, int] = Field(description="网络IO统计")
    disk_io: Dict[str, int] = Field(description="磁盘IO统计")
    load_average: List[float] = Field(description="系统负载")
    process_count: int = Field(description="进程数量")
    thread_count: int = Field(description="线程数量")


class ServiceHealth(BaseModel):
    """服务健康状态"""
    service_name: str = Field(description="服务名称")
    status: str = Field(description="状态")  # healthy, unhealthy, unknown
    response_time: float = Field(description="响应时间(ms)")
    last_check: datetime = Field(description="最后检查时间")
    error_message: Optional[str] = Field(None, description="错误信息")
    record_metadata: Optional[Dict[str, Any]] = Field(None, description="元数据")


class SystemHealth(BaseModel):
    """系统健康状态"""
    overall_status: str = Field(description="总体状态")
    services: List[ServiceHealth] = Field(description="服务状态列表")
    system_metrics: SystemMetrics = Field(description="系统指标")
    last_updated: datetime = Field(description="最后更新时间")
    uptime: str = Field(description="运行时间")


class MaintenanceMode(BaseModel):
    """维护模式"""
    is_enabled: bool = Field(description="是否启用")
    message: str = Field(description="维护消息")
    start_time: Optional[datetime] = Field(None, description="开始时间")
    end_time: Optional[datetime] = Field(None, description="结束时间")
    allowed_ips: Optional[List[str]] = Field(None, description="允许访问的IP")
    created_by: int = Field(description="创建者ID")


class SystemInfo(BaseModel):
    """系统信息"""
    system_name: str = Field(description="系统名称")
    version: str = Field(description="版本")
    python_version: str = Field(description="Python版本")
    platform: str = Field(description="平台")
    hostname: str = Field(description="主机名")
    architecture: str = Field(description="架构")
    boot_time: datetime = Field(description="启动时间")
    timezone: str = Field(description="时区")
    locale: str = Field(description="区域设置")
    environment: str = Field(description="环境")  # development, production, test


class CacheStatus(BaseModel):
    """缓存状态"""
    cache_type: str = Field(description="缓存类型")
    total_keys: int = Field(description="总键数")
    memory_usage: int = Field(description="内存使用(MB)")
    hit_rate: float = Field(description="命中率(%)")
    evictions: int = Field(description="驱逐次数")
    connections: int = Field(description="连接数")
    last_updated: datetime = Field(description="最后更新时间")


class DatabaseStatus(BaseModel):
    """数据库状态"""
    database_type: str = Field(description="数据库类型")
    database_size: int = Field(description="数据库大小(MB)")
    table_count: int = Field(description="表数量")
    connection_count: int = Field(description="连接数")
    query_count_per_second: float = Field(description="每秒查询数")
    slow_query_count: int = Field(description="慢查询数量")
    last_backup: Optional[datetime] = Field(None, description="最后备份时间")
    index_efficiency: float = Field(description="索引效率(%)")


class SystemTask(BaseModel):
    """系统任务"""
    task_type: str = Field(description="任务类型")
    task_name: str = Field(description="任务名称")
    status: str = Field(description="状态")  # pending, running, completed, failed
    progress: float = Field(description="进度(%)")
    start_time: Optional[datetime] = Field(None, description="开始时间")
    end_time: Optional[datetime] = Field(None, description="结束时间")
    result: Optional[str] = Field(None, description="结果")
    error_message: Optional[str] = Field(None, description="错误信息")
    created_by: int = Field(description="创建者ID")


class SystemTaskCreate(BaseModel):
    """创建系统任务"""
    task_type: str = Field(..., description="任务类型")
    task_name: str = Field(..., description="任务名称")
    parameters: Optional[Dict[str, Any]] = Field(None, description="任务参数")


class BackupRequest(BaseModel):
    """备份请求"""
    backup_type: str = Field(..., description="备份类型")  # database, config, logs, full
    include_files: List[str] = Field(default=[], description="包含的文件")
    exclude_files: List[str] = Field(default=[], description="排除的文件")
    compression: bool = Field(True, description="是否压缩")
    encrypt: bool = Field(False, description="是否加密")
    password: Optional[str] = Field(None, description="加密密码")


class BackupInfo(BaseModel):
    """备份信息"""
    id: int = Field(description="备份ID")
    backup_type: str = Field(description="备份类型")
    file_path: str = Field(description="文件路径")
    file_size: int = Field(description="文件大小(字节)")
    created_at: datetime = Field(description="创建时间")
    created_by: int = Field(description="创建者ID")
    is_encrypted: bool = Field(description="是否加密")
    checksum: str = Field(description="校验和")


class RestoreRequest(BaseModel):
    """恢复请求"""
    backup_id: int = Field(..., description="备份ID")
    password: Optional[str] = Field(None, description="解密密码")
    restore_type: str = Field("full", description="恢复类型")  # full, partial
    selected_items: Optional[List[str]] = Field(None, description="选择的项目")


class ConfigTemplate(BaseModel):
    """配置模板"""
    name: str = Field(description="模板名称")
    description: str = Field(description="模板描述")
    category: ConfigCategory = Field(description="配置分类")
    configs: List[ConfigBase] = Field(description="配置列表")
    is_system: bool = Field(False, description="是否系统模板")


class SystemAlert(BaseModel):
    """系统预警"""
    alert_type: str = Field(description="预警类型")
    level: str = Field(description="预警级别")  # info, warning, error, critical
    title: str = Field(description="预警标题")
    message: str = Field(description="预警消息")
    details: Optional[Dict[str, Any]] = Field(None, description="详细信息")
    created_at: datetime = Field(description="创建时间")
    is_acknowledged: bool = Field(False, description="是否已确认")
    acknowledged_by: Optional[int] = Field(None, description="确认者ID")
    acknowledged_at: Optional[datetime] = Field(None, description="确认时间")


class SystemStatistics(BaseModel):
    """系统统计"""
    total_configs: int = Field(description="总配置数")
    active_configs: int = Field(description="激活配置数")
    total_log_files: int = Field(description="总日志文件数")
    total_log_size: int = Field(description="总日志大小(MB)")
    system_uptime: str = Field(description="系统运行时间")
    last_backup: Optional[datetime] = Field(None, description="最后备份时间")
    database_connections: int = Field(description="数据库连接数")
    cache_hit_rate: float = Field(description="缓存命中率")
    error_count_24h: int = Field(description="24小时错误数")
    warning_count_24h: int = Field(description="24小时警告数")


# 验证器
class ConfigValueValidator:
    """配置值验证器"""
    
    @staticmethod
    def validate_by_type(value: Any, config_type: ConfigType) -> bool:
        """根据类型验证配置值"""
        try:
            if config_type == ConfigType.STRING:
                return isinstance(value, str)
            elif config_type == ConfigType.INTEGER:
                return isinstance(value, int)
            elif config_type == ConfigType.FLOAT:
                return isinstance(value, (int, float))
            elif config_type == ConfigType.BOOLEAN:
                return isinstance(value, bool)
            elif config_type == ConfigType.JSON:
                import json
                if isinstance(value, str):
                    json.loads(value)
                return True
            elif config_type == ConfigType.LIST:
                return isinstance(value, list)
            elif config_type == ConfigType.EMAIL:
                import re
                pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
                return bool(re.match(pattern, str(value)))
            elif config_type == ConfigType.URL:
                import re
                pattern = r'^https?://.+'
                return bool(re.match(pattern, str(value)))
            else:
                return True
        except:
            return False
    
    @staticmethod
    def validate_by_rules(value: Any, rules: Dict[str, Any]) -> List[str]:
        """根据规则验证配置值"""
        errors = []
        
        if not rules:
            return errors
        
        # 长度验证
        if 'min_length' in rules and len(str(value)) < rules['min_length']:
            errors.append(f"值长度不能小于{rules['min_length']}")
        
        if 'max_length' in rules and len(str(value)) > rules['max_length']:
            errors.append(f"值长度不能大于{rules['max_length']}")
        
        # 数值范围验证
        if 'min_value' in rules and isinstance(value, (int, float)) and value < rules['min_value']:
            errors.append(f"值不能小于{rules['min_value']}")
        
        if 'max_value' in rules and isinstance(value, (int, float)) and value > rules['max_value']:
            errors.append(f"值不能大于{rules['max_value']}")
        
        # 正则表达式验证
        if 'pattern' in rules:
            import re
            if not re.match(rules['pattern'], str(value)):
                errors.append(f"值不符合格式要求")
        
        # 枚举值验证
        if 'enum' in rules and value not in rules['enum']:
            errors.append(f"值必须是{rules['enum']}中的一个")
        
        return errors