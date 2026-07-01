"""
外部API配置数据模型
"""
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, JSON, Index
from datetime import datetime

from .base import BaseModel


class ExternalApiConfig(BaseModel):
    """外部API配置表"""
    __tablename__ = "external_api_configs"
    
    # 基础信息
    name = Column(String(100), nullable=False, comment="配置名称")
    api_url = Column(String(500), nullable=False, comment="API请求URL")
    merchant_id = Column(String(50), nullable=False, comment="商家ID（用于签名）")
    secret_key = Column(String(200), nullable=False, comment="密钥（用于签名）")
    set_status_url = Column(String(500), nullable=True, comment="设置消息状态的API URL")
    
    # 定时配置
    schedule_type = Column(String(20), nullable=False, comment="定时类型: daily/weekly/specific_date")
    schedule_config = Column(JSON, nullable=False, comment="定时配置JSON")
    # schedule_config 结构:
    # {
    #   "weekdays": [1, 2, 3],  # 周几（1-7，1=周一），仅weekly类型需要
    #   "specific_date": "2025-12-31",  # 指定日期（YYYY-MM-DD），仅specific_date类型需要
    #   "time_range": "09:00-18:00",  # 时间段（HH:MM-HH:MM）
    #   "interval_minutes": 5  # 时间间隔（分钟）
    # }
    
    # 状态信息
    enabled = Column(Boolean, default=True, comment="是否启用")
    status = Column(String(20), default="active", comment="状态: active/inactive")
    
    # 执行时间
    next_run = Column(DateTime, comment="下次执行时间")
    last_run = Column(DateTime, comment="最后执行时间")
    
    # 统计信息
    run_count = Column(Integer, default=0, comment="执行次数")
    success_count = Column(Integer, default=0, comment="成功次数")
    failure_count = Column(Integer, default=0, comment="失败次数")
    
    # 错误信息
    last_error = Column(Text, comment="最后错误信息")
    
    # 索引
    __table_args__ = (
        Index('idx_external_api_enabled', 'enabled'),
        Index('idx_external_api_next_run', 'next_run'),
        Index('idx_external_api_status', 'status'),
        {"comment": "外部API配置表"},
    )

