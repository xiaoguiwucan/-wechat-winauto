"""
用户管理模块的数据库模型定义
"""

from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, JSON, ForeignKey, Index, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from datetime import datetime

from .base import BaseModel


class UserActivity(BaseModel):
    """用户活动记录表"""
    __tablename__ = "user_activities"
    
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True, comment="用户ID")
    operation_type = Column(
        SQLEnum(
            "create", "update", "delete", "login", "logout", 
            "password_change", "password_reset", "permission_change", 
            "status_change", "role_change", name="operation_type"
        ), 
        nullable=False, 
        comment="操作类型"
    )
    operation_detail = Column(Text, nullable=True, comment="操作详情")
    target_type = Column(String(50), nullable=True, comment="目标类型")
    target_id = Column(Integer, nullable=True, comment="目标ID")
    ip_address = Column(String(45), nullable=True, index=True, comment="IP地址")
    user_agent = Column(Text, nullable=True, comment="用户代理")
    result = Column(
        SQLEnum("success", "failed", "blocked", name="operation_result"), 
        default="success", 
        nullable=False, 
        comment="操作结果"
    )
    error_message = Column(Text, nullable=True, comment="错误信息")
    additional_data = Column(JSON, nullable=True, comment="附加数据")
    
    # 关系
    user = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_user_activities_user_time', 'user_id', 'created_at'),
        Index('idx_user_activities_operation_time', 'operation_type', 'created_at'),
        Index('idx_user_activities_ip_time', 'ip_address', 'created_at'),
    )
    
    def __repr__(self) -> str:
        return f"<UserActivity(id={self.id}, user_id={self.user_id}, operation={self.operation_type})>"


class UserLoginHistory(BaseModel):
    """用户登录历史表"""
    __tablename__ = "user_login_history"
    
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True, comment="用户ID")
    session_id = Column(String(128), nullable=True, index=True, comment="会话ID")
    status = Column(
        SQLEnum("success", "failed", "blocked", name="login_status"), 
        nullable=False, 
        comment="登录状态"
    )
    ip_address = Column(String(45), nullable=True, index=True, comment="IP地址")
    user_agent = Column(Text, nullable=True, comment="用户代理")
    device_info = Column(JSON, nullable=True, comment="设备信息")
    location_info = Column(JSON, nullable=True, comment="位置信息")
    login_time = Column(DateTime, default=func.now(), nullable=False, comment="登录时间")
    logout_time = Column(DateTime, nullable=True, comment="登出时间")
    session_duration = Column(Integer, nullable=True, comment="会话时长(秒)")
    failure_reason = Column(String(255), nullable=True, comment="失败原因")
    is_suspicious = Column(Boolean, default=False, comment="是否可疑")
    
    # 关系
    user = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_user_login_user_time', 'user_id', 'login_time'),
        Index('idx_user_login_status_time', 'status', 'login_time'),
        Index('idx_user_login_ip_time', 'ip_address', 'login_time'),
        Index('idx_user_login_suspicious', 'is_suspicious', 'login_time'),
    )
    
    def __repr__(self) -> str:
        return f"<UserLoginHistory(id={self.id}, user_id={self.user_id}, status={self.status})>"


class UserProfile(BaseModel):
    """用户详细资料表"""
    __tablename__ = "user_profiles"
    
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False, comment="用户ID")
    
    # 联系信息
    phone = Column(String(20), nullable=True, comment="电话号码")
    mobile = Column(String(20), nullable=True, index=True, comment="手机号码")
    address = Column(Text, nullable=True, comment="地址")
    emergency_contact = Column(String(100), nullable=True, comment="紧急联系人")
    emergency_phone = Column(String(20), nullable=True, comment="紧急联系电话")
    
    # 工作信息
    department = Column(
        SQLEnum(
            "admin", "operations", "customer_service", "marketing", 
            "technical", "hr", "finance", name="department"
        ), 
        nullable=True, 
        comment="部门"
    )
    position = Column(String(100), nullable=True, comment="职位")
    employee_id = Column(String(50), unique=True, nullable=True, index=True, comment="员工ID")
    hire_date = Column(DateTime, nullable=True, comment="入职日期")
    supervisor_id = Column(Integer, ForeignKey("users.id"), nullable=True, comment="主管ID")
    cost_center = Column(String(50), nullable=True, comment="成本中心")
    
    # 个人信息
    birth_date = Column(DateTime, nullable=True, comment="出生日期")
    gender = Column(SQLEnum("male", "female", "other", name="gender"), nullable=True, comment="性别")
    id_card = Column(String(50), nullable=True, comment="身份证号")
    education = Column(String(50), nullable=True, comment="学历")
    
    # 设置信息
    language = Column(String(10), default="zh-CN", comment="语言设置")
    timezone = Column(String(50), default="Asia/Shanghai", comment="时区")
    notification_preferences = Column(JSON, nullable=True, comment="通知偏好设置")
    theme = Column(String(20), default="light", comment="主题设置")
    auto_logout_minutes = Column(Integer, default=60, comment="自动登出时间(分钟)")
    
    # 安全信息
    last_password_change = Column(DateTime, nullable=True, comment="上次密码修改时间")
    password_expires_at = Column(DateTime, nullable=True, comment="密码过期时间")
    two_factor_enabled = Column(Boolean, default=False, comment="是否启用双因子认证")
    backup_email = Column(String(255), nullable=True, comment="备用邮箱")
    
    # 统计信息
    login_count = Column(Integer, default=0, comment="登录次数")
    failed_login_count = Column(Integer, default=0, comment="失败登录次数")
    last_login_at = Column(DateTime, nullable=True, comment="最后登录时间")
    last_login_ip = Column(String(45), nullable=True, comment="最后登录IP")
    last_activity_at = Column(DateTime, nullable=True, comment="最后活动时间")
    account_locked_until = Column(DateTime, nullable=True, comment="账户锁定到期时间")
    
    # 关系
    user = relationship("User", foreign_keys=[user_id])
    supervisor = relationship("User", foreign_keys=[supervisor_id])
    
    # 索引
    __table_args__ = (
        Index('idx_user_profile_department', 'department'),
        Index('idx_user_profile_employee_id', 'employee_id'),
        Index('idx_user_profile_supervisor', 'supervisor_id'),
    )
    
    def __repr__(self) -> str:
        return f"<UserProfile(id={self.id}, user_id={self.user_id}, department={self.department})>"


class UserTemplate(BaseModel):
    """用户模板表"""
    __tablename__ = "user_templates"
    
    name = Column(String(100), nullable=False, comment="模板名称")
    description = Column(Text, nullable=True, comment="模板描述")
    role = Column(
        SQLEnum("admin", "operator", "viewer", "manager", "supervisor", name="template_role"), 
        nullable=False, 
        comment="默认角色"
    )
    permissions = Column(JSON, nullable=True, comment="默认权限列表")
    
    # 默认工作信息
    default_department = Column(
        SQLEnum(
            "admin", "operations", "customer_service", "marketing", 
            "technical", "hr", "finance", name="template_department"
        ), 
        nullable=True, 
        comment="默认部门"
    )
    default_position = Column(String(100), nullable=True, comment="默认职位")
    default_cost_center = Column(String(50), nullable=True, comment="默认成本中心")
    
    # 默认设置
    default_settings = Column(JSON, nullable=True, comment="默认用户设置")
    
    # 模板状态
    is_active = Column(Boolean, default=True, comment="是否激活")
    usage_count = Column(Integer, default=0, comment="使用次数")
    
    # 创建者信息
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True, comment="创建者ID")
    
    # 关系
    creator = relationship("User", foreign_keys=[created_by])
    
    def __repr__(self) -> str:
        return f"<UserTemplate(id={self.id}, name={self.name}, role={self.role})>"


class UserSession(BaseModel):
    """用户会话表"""
    __tablename__ = "user_sessions"
    
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True, comment="用户ID")
    session_id = Column(String(128), unique=True, nullable=False, index=True, comment="会话ID")
    token_hash = Column(String(255), nullable=False, comment="令牌哈希")
    ip_address = Column(String(45), nullable=True, comment="IP地址")
    user_agent = Column(Text, nullable=True, comment="用户代理")
    device_info = Column(JSON, nullable=True, comment="设备信息")
    
    # 会话状态
    is_active = Column(Boolean, default=True, comment="是否活跃")
    expires_at = Column(DateTime, nullable=False, comment="过期时间")
    last_activity_at = Column(DateTime, default=func.now(), comment="最后活动时间")
    
    # 安全标记
    is_suspicious = Column(Boolean, default=False, comment="是否可疑")
    login_method = Column(String(50), nullable=True, comment="登录方式")
    
    # 关系
    user = relationship("User")
    
    # 索引
    __table_args__ = (
        Index('idx_user_session_user_active', 'user_id', 'is_active'),
        Index('idx_user_session_expires', 'expires_at'),
        Index('idx_user_session_activity', 'last_activity_at'),
    )
    
    def __repr__(self) -> str:
        return f"<UserSession(id={self.id}, user_id={self.user_id}, session_id={self.session_id[:8]}...)>"


class UserNotification(BaseModel):
    """用户通知表"""
    __tablename__ = "user_notifications"
    
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True, comment="用户ID")
    type = Column(
        SQLEnum(
            "email", "sms", "in_app", "wechat", "system", name="notification_type"
        ), 
        nullable=False, 
        comment="通知类型"
    )
    title = Column(String(255), nullable=False, comment="通知标题")
    content = Column(Text, nullable=False, comment="通知内容")
    
    # 通知状态
    is_read = Column(Boolean, default=False, comment="是否已读")
    read_at = Column(DateTime, nullable=True, comment="读取时间")
    is_sent = Column(Boolean, default=False, comment="是否已发送")
    sent_at = Column(DateTime, nullable=True, comment="发送时间")
    
    # 通知优先级和分类
    priority = Column(
        SQLEnum("low", "normal", "high", "urgent", name="notification_priority"), 
        default="normal", 
        comment="优先级"
    )
    category = Column(String(50), nullable=True, comment="分类")
    
    # 发送相关
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=True, comment="发送者ID")
    send_method = Column(String(50), nullable=True, comment="发送方式")
    external_id = Column(String(255), nullable=True, comment="外部ID")
    
    # 额外数据
    record_metadata = Column(JSON, nullable=True, comment="元数据")
    
    # 关系
    user = relationship("User", foreign_keys=[user_id])
    sender = relationship("User", foreign_keys=[sender_id])
    
    # 索引
    __table_args__ = (
        Index('idx_user_notification_user_read', 'user_id', 'is_read'),
        Index('idx_user_notification_type_time', 'type', 'created_at'),
        Index('idx_user_notification_priority', 'priority', 'created_at'),
    )
    
    def __repr__(self) -> str:
        return f"<UserNotification(id={self.id}, user_id={self.user_id}, type={self.type})>"


class UserSecurityLog(BaseModel):
    """用户安全日志表"""
    __tablename__ = "user_security_logs"
    
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True, comment="用户ID")
    event_type = Column(
        SQLEnum(
            "suspicious_login", "password_attempt", "permission_escalation", 
            "unusual_activity", "security_violation", "account_lockout",
            name="security_event_type"
        ), 
        nullable=False, 
        comment="事件类型"
    )
    severity = Column(
        SQLEnum("info", "warning", "error", "critical", name="security_severity"), 
        nullable=False, 
        comment="严重程度"
    )
    description = Column(Text, nullable=False, comment="事件描述")
    
    # 事件详情
    ip_address = Column(String(45), nullable=True, comment="IP地址")
    user_agent = Column(Text, nullable=True, comment="用户代理")
    location_info = Column(JSON, nullable=True, comment="位置信息")
    risk_score = Column(Integer, default=0, comment="风险评分")
    
    # 处理状态
    is_resolved = Column(Boolean, default=False, comment="是否已处理")
    resolved_at = Column(DateTime, nullable=True, comment="处理时间")
    resolved_by = Column(Integer, ForeignKey("users.id"), nullable=True, comment="处理人ID")
    resolution_notes = Column(Text, nullable=True, comment="处理备注")
    
    # 自动处理
    auto_action_taken = Column(String(100), nullable=True, comment="自动处理动作")
    
    # 额外数据
    event_data = Column(JSON, nullable=True, comment="事件数据")
    
    # 关系
    user = relationship("User", foreign_keys=[user_id])
    resolver = relationship("User", foreign_keys=[resolved_by])
    
    # 索引
    __table_args__ = (
        Index('idx_user_security_user_time', 'user_id', 'created_at'),
        Index('idx_user_security_severity_time', 'severity', 'created_at'),
        Index('idx_user_security_resolved', 'is_resolved', 'created_at'),
        Index('idx_user_security_risk_score', 'risk_score', 'created_at'),
    )
    
    def __repr__(self) -> str:
        return f"<UserSecurityLog(id={self.id}, user_id={self.user_id}, event_type={self.event_type})>"


def add_user_management_relationships():
    """添加用户管理模块的关系"""
    from .user import User
    
    # User模型需要添加的关系
    User.activities = relationship("UserActivity", cascade="all, delete-orphan")
    User.login_history = relationship("UserLoginHistory", cascade="all, delete-orphan")
    User.profile = relationship("UserProfile", foreign_keys=[UserProfile.user_id], uselist=False, cascade="all, delete-orphan")
    User.sessions = relationship("UserSession", cascade="all, delete-orphan")
    User.notifications = relationship("UserNotification", foreign_keys=[UserNotification.user_id], cascade="all, delete-orphan")
    User.security_logs = relationship("UserSecurityLog", foreign_keys=[UserSecurityLog.user_id], cascade="all, delete-orphan")