"""
企业微信第三方API相关数据模型
"""
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, JSON, Index
from datetime import datetime

from .base import BaseModel


class WeComThirdPartyInstance(BaseModel):
    """企业微信第三方API运行实例表"""
    __tablename__ = "wecom_third_party_instances"
    
    # 基本信息
    guid = Column(String(100), nullable=False, unique=True, index=True, comment="实例设备ID（UUID）")
    device_name = Column(String(200), nullable=False, comment="设备名称")
    device_type = Column(Integer, default=1, comment="设备类型：1-ipad, 2-windows, 3-macOS, 4-android, 5-iOS")
    
    # 授权码信息
    license_code = Column(String(500), nullable=False, comment="运行实例授权码（格式：guid_encrypted_password）")
    expire_time = Column(DateTime, nullable=False, comment="过期时间")
    
    # 状态信息
    status = Column(Integer, default=0, comment="状态：-1=登录状态失效, 0=未登陆, 1=已扫码待确认, 2=登陆成功, 3=登陆失败, 4=用户取消登陆, 10=已扫码确认待检测6位验证码")
    
    # 企业微信账号信息
    wecom_user_id = Column(String(100), comment="当前登录企业微信用户ID")
    wecom_user_info = Column(JSON, comment="企业微信用户详细信息（JSON）")
    
    # 实例数据
    instance_data = Column(JSON, comment="实例数据（JSON，存储服务器地址、回调地址等配置）")
    
    # 索引
    __table_args__ = (
        Index('idx_wecom_instance_status', 'status'),
        Index('idx_wecom_instance_expire', 'expire_time'),
        {"comment": "企业微信第三方API运行实例表"},
    )
    
    def __repr__(self) -> str:
        return f"<WeComThirdPartyInstance(guid={self.guid}, status={self.status})>"

