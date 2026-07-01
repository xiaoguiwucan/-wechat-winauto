"""
顺序滴灌式定时群发 —— 数据模型

DripBroadcastConfig：可复用的群发配置 + 当前运行态。
DripBroadcastContact：每一轮逐联系人的耐久发送记录，支持断点续传与审计。
"""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from models.base import BaseModel


class DripBroadcastConfig(BaseModel):
    """顺序滴灌式群发配置表（含当前运行态）"""

    __tablename__ = "drip_broadcast_configs"

    name = Column(String(100), nullable=False, comment="配置名称")
    description = Column(Text, comment="配置描述")

    # 账号 / 通道
    wechat_config_id = Column(
        Integer, ForeignKey("wechat_configs.id"), nullable=True, comment="微信配置ID"
    )
    channel = Column(
        String(20), nullable=False, default="personal", comment="通道: personal, wecom"
    )

    # 随机间隔（存秒，UI 用分钟）
    interval_min_seconds = Column(Integer, nullable=False, default=60, comment="最小间隔(秒)")
    interval_max_seconds = Column(Integer, nullable=False, default=300, comment="最大间隔(秒)")

    # 时段
    time_windows = Column(JSON, comment="允许发送时段 [{start: HH:mm, end: HH:mm}]")

    # 发送日
    day_mode = Column(
        String(20), nullable=False, default="daily", comment="发送日模式: daily, weekdays, month_days, dates"
    )
    weekdays = Column(JSON, comment="每周发送的星期 [0-6], 0=周一")
    month_days = Column(JSON, comment="每月发送的日期 [1-31]")
    dates = Column(JSON, comment="指定发送日期 [YYYY-MM-DD]")

    # 消息
    message_groups = Column(
        JSON,
        nullable=False,
        comment="多组消息，每组最多3条: [[{type, content}, ...], ...]",
    )
    tag_on_success = Column(String(100), comment="发送成功后设置的标签名(可空)")

    # 联系人来源（配置时录入：手工 + 从微信导入合并）
    contacts_source = Column(JSON, comment="联系人原始列表 [{identifier, display_name}]")

    # 运行态
    status = Column(
        String(20), default="idle", comment="状态: idle, running, waiting, completed, stopped"
    )
    stop_requested = Column(Boolean, default=False, comment="是否请求停止")
    current_round = Column(Integer, default=0, comment="当前轮次")
    started_at = Column(DateTime(timezone=True), comment="本轮开始时间")
    completed_at = Column(DateTime(timezone=True), comment="本轮完成时间")

    # 统计
    total_contacts = Column(Integer, default=0, comment="本轮联系人总数")
    sent_count = Column(Integer, default=0, comment="本轮已发送成功数")
    failed_count = Column(Integer, default=0, comment="本轮失败数")

    contacts = relationship(
        "DripBroadcastContact",
        back_populates="config",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("idx_drip_config_status", "status"),
        Index("idx_drip_config_wechat_config_id", "wechat_config_id"),
        {"comment": "顺序滴灌式群发配置表"},
    )


class DripBroadcastContact(BaseModel):
    """顺序滴灌式群发 - 逐联系人发送记录"""

    __tablename__ = "drip_broadcast_contacts"

    config_id = Column(
        Integer, ForeignKey("drip_broadcast_configs.id"), nullable=False, comment="所属配置ID"
    )
    round_number = Column(Integer, nullable=False, comment="轮次")
    sequence = Column(Integer, nullable=False, default=0, comment="本轮内稳定排序")

    identifier = Column(String(200), nullable=False, comment="发送目标(个人微信昵称/备注; 企微 userId)")
    display_name = Column(String(200), comment="展示名")

    status = Column(
        String(20), default="pending", comment="状态: pending, sent, failed, skipped"
    )
    message_group_index = Column(Integer, comment="预分配的随机消息组下标")
    messages_sent = Column(Integer, default=0, comment="组内已发送条数")

    tag_set = Column(Boolean, default=False, comment="是否已成功打标签")
    tag_error = Column(Text, comment="打标签失败原因")

    sent_at = Column(DateTime(timezone=True), comment="发送成功时间")
    error = Column(Text, comment="发送失败原因")
    attempt_count = Column(Integer, default=0, comment="尝试次数")

    config = relationship("DripBroadcastConfig", back_populates="contacts")

    __table_args__ = (
        Index(
            "idx_drip_contact_config_round_status",
            "config_id",
            "round_number",
            "status",
        ),
        Index(
            "idx_drip_contact_config_round_seq",
            "config_id",
            "round_number",
            "sequence",
        ),
        {"comment": "顺序滴灌式群发逐联系人记录表"},
    )
