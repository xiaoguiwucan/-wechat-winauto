"""
聊天配置管理模块的数据库模型
"""
from datetime import datetime
from typing import Dict, Any
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, JSON, ForeignKey, Index, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from .base import BaseModel


class GroupRule(BaseModel):
    """群组规则表"""
    __tablename__ = "group_rules"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    name = Column(String(100), nullable=False, comment="规则名称")
    rule_type = Column(
        SQLEnum("auto_reply", "welcome", "keyword_filter", "content_moderation", 
               "time_restriction", "member_limit", "custom", name="rule_type"),
        nullable=False, comment="规则类型"
    )
    description = Column(Text, nullable=True, comment="规则描述")
    
    # 触发器配置
    trigger_type = Column(
        SQLEnum("message", "join", "leave", "time", "keyword", "pattern", name="trigger_type"),
        nullable=False, comment="触发器类型"
    )
    trigger_config = Column(JSON, nullable=True, comment="触发器配置")
    
    # 动作配置
    action = Column(
        SQLEnum("reply", "mute", "kick", "warning", "approve", "reject", "custom", name="rule_action"),
        nullable=False, comment="执行动作"
    )
    action_config = Column(JSON, nullable=True, comment="动作配置")
    
    # 规则属性
    priority = Column(Integer, default=1, nullable=False, comment="优先级")
    is_enabled = Column(Boolean, default=True, nullable=False, comment="是否启用")
    
    # 执行统计
    execution_count = Column(Integer, default=0, comment="执行次数")
    last_execution_time = Column(DateTime, nullable=True, comment="最后执行时间")
    
    # 创建信息
    created_by = Column(String(100), nullable=True, comment="创建者")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupRule(id={self.id}, name={self.name}, type={self.rule_type})>"
    
    __table_args__ = (
        Index('idx_group_rules_group_type', 'group_id', 'rule_type'),
        Index('idx_group_rules_priority', 'group_id', 'priority'),
    )


class GroupMember(BaseModel):
    """群组成员表"""
    __tablename__ = "group_members"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    member_id = Column(String(100), nullable=False, comment="成员ID")
    member_name = Column(String(100), nullable=True, comment="成员名称")
    nickname = Column(String(100), nullable=True, comment="成员昵称")
    
    # 角色和权限
    role = Column(
        SQLEnum("owner", "admin", "member", "guest", name="group_role"),
        default="member", nullable=False, comment="成员角色"
    )
    
    # 状态信息
    is_active = Column(Boolean, default=True, comment="是否活跃")
    is_muted = Column(Boolean, default=False, comment="是否被禁言")
    mute_until = Column(DateTime, nullable=True, comment="禁言截止时间")
    
    # 时间信息
    join_time = Column(DateTime, default=datetime.utcnow, nullable=False, comment="加入时间")
    last_active_time = Column(DateTime, nullable=True, comment="最后活跃时间")
    
    # 统计信息
    message_count = Column(Integer, default=0, comment="消息数量")
    stats = Column(JSON, nullable=True, comment="统计数据")
    
    # 加入信息
    join_source = Column(String(50), nullable=True, comment="加入来源")
    invitation_code = Column(String(100), nullable=True, comment="邀请码")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupMember(id={self.id}, member_id={self.member_id}, role={self.role})>"
    
    __table_args__ = (
        Index('idx_group_members_unique', 'group_id', 'member_id', unique=True),
        Index('idx_group_members_role', 'group_id', 'role'),
        Index('idx_group_members_active', 'group_id', 'is_active'),
    )


class GroupStrategy(BaseModel):
    """群组运营策略表"""
    __tablename__ = "group_strategies"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    name = Column(String(100), nullable=False, comment="策略名称")
    strategy_type = Column(
        SQLEnum("engagement", "content_promotion", "member_growth", 
               "quality_control", "automated_moderation", name="operation_strategy"),
        nullable=False, comment="策略类型"
    )
    description = Column(Text, nullable=True, comment="策略描述")
    
    # 策略配置
    config = Column(JSON, nullable=True, comment="策略配置")
    schedule_config = Column(JSON, nullable=True, comment="调度配置")
    
    # 状态
    is_enabled = Column(Boolean, default=True, nullable=False, comment="是否启用")
    
    # 执行信息
    execution_count = Column(Integer, default=0, comment="执行次数")
    last_execution_time = Column(DateTime, nullable=True, comment="最后执行时间")
    next_execution_time = Column(DateTime, nullable=True, comment="下次执行时间")
    
    # 创建信息
    created_by = Column(String(100), nullable=True, comment="创建者")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupStrategy(id={self.id}, name={self.name}, type={self.strategy_type})>"
    
    __table_args__ = (
        Index('idx_group_strategies_type', 'group_id', 'strategy_type'),
        Index('idx_group_strategies_enabled', 'group_id', 'is_enabled'),
    )


class GroupStatistics(BaseModel):
    """群组统计表"""
    __tablename__ = "group_statistics"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    date = Column(DateTime, nullable=False, comment="统计日期")
    
    # 成员统计
    member_count = Column(Integer, default=0, comment="总成员数")
    active_members_today = Column(Integer, default=0, comment="今日活跃成员")
    new_members_today = Column(Integer, default=0, comment="今日新增成员")
    left_members_today = Column(Integer, default=0, comment="今日退出成员")
    
    # 消息统计
    message_count_today = Column(Integer, default=0, comment="今日消息数")
    total_message_count = Column(Integer, default=0, comment="累计消息数")
    avg_message_length = Column(Integer, default=0, comment="平均消息长度")
    
    # 互动统计
    interaction_count = Column(Integer, default=0, comment="互动次数")
    response_rate = Column(Integer, default=0, comment="响应率百分比")
    engagement_rate = Column(Integer, default=0, comment="参与率百分比")
    
    # 规则执行统计
    rule_executions = Column(Integer, default=0, comment="规则执行次数")
    strategy_executions = Column(Integer, default=0, comment="策略执行次数")
    
    # 详细统计数据
    hourly_stats = Column(JSON, nullable=True, comment="小时统计")
    member_activity = Column(JSON, nullable=True, comment="成员活跃度")
    content_analysis = Column(JSON, nullable=True, comment="内容分析")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupStatistics(id={self.id}, group_id={self.group_id}, date={self.date})>"
    
    __table_args__ = (
        Index('idx_group_stats_date', 'group_id', 'date', unique=True),
        Index('idx_group_stats_date_range', 'date'),
    )


class GroupInvitation(BaseModel):
    """群组邀请表"""
    __tablename__ = "group_invitations"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    inviter_id = Column(String(100), nullable=False, comment="邀请者ID")
    invitee_id = Column(String(100), nullable=True, comment="被邀请者ID")
    
    # 邀请信息
    invitation_code = Column(String(100), unique=True, nullable=False, comment="邀请码")
    message = Column(Text, nullable=True, comment="邀请消息")
    
    # 使用限制
    max_uses = Column(Integer, default=1, comment="最大使用次数")
    used_count = Column(Integer, default=0, comment="已使用次数")
    expires_at = Column(DateTime, nullable=False, comment="过期时间")
    
    # 状态
    is_active = Column(Boolean, default=True, comment="是否活跃")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupInvitation(id={self.id}, code={self.invitation_code})>"
    
    __table_args__ = (
        Index('idx_group_invitations_code', 'invitation_code'),
        Index('idx_group_invitations_inviter', 'inviter_id'),
    )


class GroupPermission(BaseModel):
    """群组权限表"""
    __tablename__ = "group_permissions"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    user_id = Column(String(100), nullable=False, comment="用户ID")
    permissions = Column(JSON, nullable=False, comment="权限列表")
    
    # 授权信息
    granted_by = Column(String(100), nullable=False, comment="授权者")
    granted_at = Column(DateTime, default=datetime.utcnow, comment="授权时间")
    expires_at = Column(DateTime, nullable=True, comment="过期时间")
    
    # 状态
    is_active = Column(Boolean, default=True, comment="是否活跃")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupPermission(id={self.id}, user_id={self.user_id})>"
    
    __table_args__ = (
        Index('idx_group_permissions_user', 'group_id', 'user_id'),
        Index('idx_group_permissions_granted', 'granted_by'),
    )


class GroupAuditLog(BaseModel):
    """群组操作审计日志表"""
    __tablename__ = "group_audit_logs"
    
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True, comment="聊天配置ID")
    user_id = Column(String(100), nullable=False, comment="操作者ID")
    action = Column(String(100), nullable=False, comment="操作类型")
    target_type = Column(String(50), nullable=True, comment="目标类型")
    target_id = Column(String(100), nullable=True, comment="目标ID")
    
    # 操作详情
    details = Column(JSON, nullable=True, comment="操作详情")
    result = Column(String(20), nullable=False, comment="操作结果")
    error_message = Column(Text, nullable=True, comment="错误信息")
    
    # 环境信息
    ip_address = Column(String(45), nullable=True, comment="IP地址")
    user_agent = Column(Text, nullable=True, comment="用户代理")
    
    # 关系
    group = relationship("Group")
    
    def __repr__(self) -> str:
        return f"<GroupAuditLog(id={self.id}, action={self.action}, result={self.result})>"
    
    __table_args__ = (
        Index('idx_group_audit_user', 'group_id', 'user_id'),
        Index('idx_group_audit_action', 'action'),
        Index('idx_group_audit_time', 'created_at'),
    )


def add_group_relationships():
    """添加群组相关的关系"""
    from .group import Group
    
    # 为Group模型添加关系
    Group.rules = relationship("GroupRule", cascade="all, delete-orphan")
    Group.members = relationship("GroupMember", cascade="all, delete-orphan")
    Group.strategies = relationship("GroupStrategy", cascade="all, delete-orphan")
    Group.statistics = relationship("GroupStatistics", cascade="all, delete-orphan")
    Group.invitations = relationship("GroupInvitation", cascade="all, delete-orphan")
    Group.permissions = relationship("GroupPermission", cascade="all, delete-orphan")
    Group.audit_logs = relationship("GroupAuditLog", cascade="all, delete-orphan")