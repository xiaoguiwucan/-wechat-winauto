"""
用户管理模块的Pydantic模型定义
"""

from datetime import datetime
from typing import List, Optional, Dict, Any, Union
from enum import Enum
from pydantic import BaseModel, Field, EmailStr, validator


# =============================================================================
# 枚举定义
# =============================================================================

class UserStatus(str, Enum):
    """用户状态"""
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"
    PENDING = "pending"
    LOCKED = "locked"


class UserRole(str, Enum):
    """用户角色"""
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"
    MANAGER = "manager"
    SUPERVISOR = "supervisor"


class Department(str, Enum):
    """部门"""
    ADMIN = "admin"
    OPERATIONS = "operations"
    CUSTOMER_SERVICE = "customer_service"
    MARKETING = "marketing"
    TECHNICAL = "technical"
    HR = "hr"
    FINANCE = "finance"


class OperationType(str, Enum):
    """操作类型"""
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    LOGIN = "login"
    LOGOUT = "logout"
    PASSWORD_CHANGE = "password_change"
    PASSWORD_RESET = "password_reset"
    PERMISSION_CHANGE = "permission_change"
    STATUS_CHANGE = "status_change"
    ROLE_CHANGE = "role_change"


class LoginStatus(str, Enum):
    """登录状态"""
    SUCCESS = "success"
    FAILED = "failed"
    BLOCKED = "blocked"


class NotificationType(str, Enum):
    """通知类型"""
    EMAIL = "email"
    SMS = "sms"
    IN_APP = "in_app"
    WECHAT = "wechat"


# =============================================================================
# 基础模型
# =============================================================================

class UserContactInfo(BaseModel):
    """用户联系信息"""
    phone: Optional[str] = Field(None, description="电话号码")
    mobile: Optional[str] = Field(None, description="手机号码")
    address: Optional[str] = Field(None, description="地址")
    emergency_contact: Optional[str] = Field(None, description="紧急联系人")
    emergency_phone: Optional[str] = Field(None, description="紧急联系电话")


class UserJobInfo(BaseModel):
    """用户工作信息"""
    department: Optional[Department] = Field(None, description="部门")
    position: Optional[str] = Field(None, description="职位")
    employee_id: Optional[str] = Field(None, description="员工ID")
    hire_date: Optional[datetime] = Field(None, description="入职日期")
    supervisor_id: Optional[int] = Field(None, description="主管ID")
    cost_center: Optional[str] = Field(None, description="成本中心")


class UserSettings(BaseModel):
    """用户设置"""
    language: str = Field("zh-CN", description="语言设置")
    timezone: str = Field("Asia/Shanghai", description="时区")
    notification_preferences: Dict[NotificationType, bool] = Field(
        default_factory=lambda: {
            NotificationType.EMAIL: True,
            NotificationType.SMS: False,
            NotificationType.IN_APP: True,
            NotificationType.WECHAT: False
        },
        description="通知偏好设置"
    )
    theme: str = Field("light", description="主题设置")
    auto_logout_minutes: int = Field(60, description="自动登出时间(分钟)")


# =============================================================================
# 扩展用户模型
# =============================================================================

class UserManagementBase(BaseModel):
    """用户管理基础模型"""
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    nickname: str = Field(..., min_length=1, max_length=100, description="昵称")
    email: Optional[EmailStr] = Field(None, description="邮箱")
    avatar: Optional[str] = Field(None, description="头像URL")
    role: UserRole = Field(UserRole.VIEWER, description="用户角色")
    status: UserStatus = Field(UserStatus.PENDING, description="用户状态")
    
    @validator('username')
    def validate_username(cls, v):
        if not v.isalnum() and '_' not in v and '-' not in v:
            raise ValueError('用户名只能包含字母、数字、下划线和连字符')
        return v


class UserManagementCreate(UserManagementBase):
    """创建用户模型"""
    password: str = Field(..., min_length=8, max_length=128, description="密码")
    confirm_password: str = Field(..., description="确认密码")
    contact_info: Optional[UserContactInfo] = Field(None, description="联系信息")
    job_info: Optional[UserJobInfo] = Field(None, description="工作信息")
    permissions: Optional[List[str]] = Field(default_factory=list, description="权限列表")
    settings: Optional[UserSettings] = Field(default_factory=UserSettings, description="用户设置")
    send_welcome_email: bool = Field(True, description="是否发送欢迎邮件")
    
    @validator('confirm_password')
    def passwords_match(cls, v, values):
        if 'password' in values and v != values['password']:
            raise ValueError('两次输入的密码不一致')
        return v


class UserManagementUpdate(BaseModel):
    """更新用户模型"""
    nickname: Optional[str] = Field(None, min_length=1, max_length=100, description="昵称")
    email: Optional[EmailStr] = Field(None, description="邮箱")
    avatar: Optional[str] = Field(None, description="头像URL")
    role: Optional[UserRole] = Field(None, description="用户角色")
    status: Optional[UserStatus] = Field(None, description="用户状态")
    contact_info: Optional[UserContactInfo] = Field(None, description="联系信息")
    job_info: Optional[UserJobInfo] = Field(None, description="工作信息")
    permissions: Optional[List[str]] = Field(None, description="权限列表")
    settings: Optional[UserSettings] = Field(None, description="用户设置")


class UserManagementInDB(UserManagementBase):
    """数据库中的用户模型"""
    id: int = Field(..., description="用户ID")
    contact_info: Optional[UserContactInfo] = Field(None, description="联系信息")
    job_info: Optional[UserJobInfo] = Field(None, description="工作信息")
    permissions: List[str] = Field(default_factory=list, description="权限列表")
    settings: UserSettings = Field(default_factory=UserSettings, description="用户设置")
    last_login: Optional[datetime] = Field(None, description="最后登录时间")
    last_login_ip: Optional[str] = Field(None, description="最后登录IP")
    login_count: int = Field(0, description="登录次数")
    failed_login_count: int = Field(0, description="失败登录次数")
    last_failed_login: Optional[datetime] = Field(None, description="最后失败登录时间")
    password_last_changed: Optional[datetime] = Field(None, description="密码最后修改时间")
    account_locked_until: Optional[datetime] = Field(None, description="账户锁定到期时间")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")
    created_by: Optional[str] = Field(None, description="创建者")
    updated_by: Optional[str] = Field(None, description="更新者")

    class Config:
        from_attributes = True


# =============================================================================
# 用户操作相关模型
# =============================================================================

class UserPasswordReset(BaseModel):
    """密码重置模型"""
    new_password: str = Field(..., min_length=8, max_length=128, description="新密码")
    confirm_password: str = Field(..., description="确认密码")
    send_notification: bool = Field(True, description="是否发送通知")
    
    @validator('confirm_password')
    def passwords_match(cls, v, values):
        if 'password' in values and v != values['password']:
            raise ValueError('两次输入的密码不一致')
        return v


class UserStatusChange(BaseModel):
    """用户状态变更模型"""
    status: UserStatus = Field(..., description="新状态")
    reason: Optional[str] = Field(None, description="变更原因")
    send_notification: bool = Field(True, description="是否发送通知")


class UserRoleChange(BaseModel):
    """用户角色变更模型"""
    role: UserRole = Field(..., description="新角色")
    permissions: Optional[List[str]] = Field(None, description="权限列表")
    reason: Optional[str] = Field(None, description="变更原因")
    send_notification: bool = Field(True, description="是否发送通知")


class UserPermissionChange(BaseModel):
    """用户权限变更模型"""
    permissions: List[str] = Field(..., description="权限列表")
    reason: Optional[str] = Field(None, description="变更原因")
    send_notification: bool = Field(True, description="是否发送通知")


# =============================================================================
# 批量操作模型
# =============================================================================

class UserBatchOperation(BaseModel):
    """批量用户操作模型"""
    user_ids: List[int] = Field(..., description="用户ID列表")
    operation: str = Field(..., description="操作类型")
    data: Optional[Dict[str, Any]] = Field(None, description="操作数据")
    reason: Optional[str] = Field(None, description="操作原因")
    send_notification: bool = Field(True, description="是否发送通知")


class UserBatchStatusChange(BaseModel):
    """批量状态变更模型"""
    user_ids: List[int] = Field(..., description="用户ID列表")
    status: UserStatus = Field(..., description="新状态")
    reason: Optional[str] = Field(None, description="变更原因")
    send_notification: bool = Field(True, description="是否发送通知")


class UserBatchRoleChange(BaseModel):
    """批量角色变更模型"""
    user_ids: List[int] = Field(..., description="用户ID列表")
    role: UserRole = Field(..., description="新角色")
    permissions: Optional[List[str]] = Field(None, description="权限列表")
    reason: Optional[str] = Field(None, description="变更原因")
    send_notification: bool = Field(True, description="是否发送通知")


class UserBatchPermissionChange(BaseModel):
    """批量权限变更模型"""
    user_ids: List[int] = Field(..., description="用户ID列表")
    permissions: List[str] = Field(..., description="权限列表")
    operation: str = Field(..., description="操作类型: add, remove, replace")
    reason: Optional[str] = Field(None, description="变更原因")
    send_notification: bool = Field(True, description="是否发送通知")
    
    @validator('operation')
    def validate_operation(cls, v):
        if v not in ['add', 'remove', 'replace']:
            raise ValueError('operation必须是add、remove或replace')
        return v


class UserBatchOperationResult(BaseModel):
    """批量操作结果模型"""
    total: int = Field(..., description="总数")
    success: int = Field(..., description="成功数")
    failed: int = Field(..., description="失败数")
    errors: List[Dict[str, Any]] = Field(default_factory=list, description="错误信息")
    warnings: List[Dict[str, Any]] = Field(default_factory=list, description="警告信息")


# =============================================================================
# 用户查询和搜索模型
# =============================================================================

class UserSearchRequest(BaseModel):
    """用户搜索请求模型"""
    keyword: Optional[str] = Field(None, description="关键词")
    role: Optional[UserRole] = Field(None, description="角色筛选")
    status: Optional[UserStatus] = Field(None, description="状态筛选")
    department: Optional[Department] = Field(None, description="部门筛选")
    created_start: Optional[datetime] = Field(None, description="创建时间开始")
    created_end: Optional[datetime] = Field(None, description="创建时间结束")
    last_login_start: Optional[datetime] = Field(None, description="最后登录开始时间")
    last_login_end: Optional[datetime] = Field(None, description="最后登录结束时间")
    include_inactive: bool = Field(False, description="是否包含非活跃用户")
    include_locked: bool = Field(False, description="是否包含锁定用户")
    sort_by: str = Field("created_at", description="排序字段")
    sort_order: str = Field("desc", description="排序顺序")
    page: int = Field(1, ge=1, description="页码")
    page_size: int = Field(20, ge=1, le=100, description="每页大小")


class UserSearchResponse(BaseModel):
    """用户搜索响应模型"""
    users: List[UserManagementInDB] = Field(..., description="用户列表")
    total: int = Field(..., description="总数")
    page: int = Field(..., description="页码")
    page_size: int = Field(..., description="每页大小")
    has_next: bool = Field(..., description="是否有下一页")


# =============================================================================
# 用户活动和审计模型
# =============================================================================

class UserActivity(BaseModel):
    """用户活动模型"""
    id: int = Field(..., description="活动ID")
    user_id: int = Field(..., description="用户ID")
    operation_type: OperationType = Field(..., description="操作类型")
    operation_detail: Optional[str] = Field(None, description="操作详情")
    ip_address: Optional[str] = Field(None, description="IP地址")
    user_agent: Optional[str] = Field(None, description="用户代理")
    result: str = Field(..., description="操作结果")
    created_at: datetime = Field(..., description="创建时间")
    
    class Config:
        from_attributes = True


class UserLoginHistory(BaseModel):
    """用户登录历史模型"""
    id: int = Field(..., description="历史ID")
    user_id: int = Field(..., description="用户ID")
    status: LoginStatus = Field(..., description="登录状态")
    ip_address: Optional[str] = Field(None, description="IP地址")
    user_agent: Optional[str] = Field(None, description="用户代理")
    login_time: datetime = Field(..., description="登录时间")
    logout_time: Optional[datetime] = Field(None, description="登出时间")
    session_duration: Optional[int] = Field(None, description="会话时长(秒)")
    failure_reason: Optional[str] = Field(None, description="失败原因")
    
    class Config:
        from_attributes = True


# =============================================================================
# 用户统计分析模型
# =============================================================================

class UserStatistics(BaseModel):
    """用户统计模型"""
    total_users: int = Field(..., description="总用户数")
    active_users: int = Field(..., description="活跃用户数")
    inactive_users: int = Field(..., description="非活跃用户数")
    suspended_users: int = Field(..., description="暂停用户数")
    locked_users: int = Field(..., description="锁定用户数")
    pending_users: int = Field(..., description="待审核用户数")
    users_by_role: Dict[str, int] = Field(..., description="按角色统计")
    users_by_department: Dict[str, int] = Field(..., description="按部门统计")
    recent_logins: int = Field(..., description="最近登录数(24小时)")
    failed_logins: int = Field(..., description="失败登录数(24小时)")


class UserActivityAnalytics(BaseModel):
    """用户活动分析模型"""
    daily_logins: List[Dict[str, Any]] = Field(..., description="每日登录统计")
    hourly_distribution: List[Dict[str, Any]] = Field(..., description="小时分布统计")
    popular_actions: List[Dict[str, Any]] = Field(..., description="热门操作统计")
    user_engagement: Dict[str, Any] = Field(..., description="用户参与度")


class UserSecurityReport(BaseModel):
    """用户安全报告模型"""
    security_score: float = Field(..., description="安全评分")
    risk_users: List[Dict[str, Any]] = Field(..., description="风险用户")
    suspicious_activities: List[Dict[str, Any]] = Field(..., description="可疑活动")
    password_health: Dict[str, Any] = Field(..., description="密码健康度")
    login_anomalies: List[Dict[str, Any]] = Field(..., description="登录异常")


# =============================================================================
# 导入导出模型
# =============================================================================

class UserImportData(BaseModel):
    """用户导入数据模型"""
    users: List[UserManagementCreate] = Field(..., description="用户列表")
    skip_duplicates: bool = Field(True, description="跳过重复用户")
    update_existing: bool = Field(False, description="更新已存在用户")
    send_welcome_emails: bool = Field(True, description="发送欢迎邮件")


class UserImportResult(BaseModel):
    """用户导入结果模型"""
    total: int = Field(..., description="总数")
    imported: int = Field(..., description="导入成功数")
    updated: int = Field(..., description="更新数")
    skipped: int = Field(..., description="跳过数")
    failed: int = Field(..., description="失败数")
    errors: List[Dict[str, Any]] = Field(default_factory=list, description="错误信息")
    warnings: List[Dict[str, Any]] = Field(default_factory=list, description="警告信息")


class UserExportRequest(BaseModel):
    """用户导出请求模型"""
    user_ids: Optional[List[int]] = Field(None, description="指定用户ID列表")
    filters: Optional[UserSearchRequest] = Field(None, description="筛选条件")
    include_contact_info: bool = Field(True, description="包含联系信息")
    include_job_info: bool = Field(True, description="包含工作信息")
    include_permissions: bool = Field(True, description="包含权限信息")
    include_activity: bool = Field(False, description="包含活动记录")
    export_format: str = Field("excel", description="导出格式")
    
    @validator('export_format')
    def validate_export_format(cls, v):
        if v not in ['excel', 'csv', 'json']:
            raise ValueError('export_format必须是excel、csv或json')
        return v


# =============================================================================
# 用户模板和快速创建模型
# =============================================================================

class UserTemplate(BaseModel):
    """用户模板模型"""
    id: int = Field(..., description="模板ID")
    name: str = Field(..., description="模板名称")
    description: Optional[str] = Field(None, description="模板描述")
    role: UserRole = Field(..., description="默认角色")
    permissions: List[str] = Field(default_factory=list, description="默认权限")
    job_info: Optional[UserJobInfo] = Field(None, description="默认工作信息")
    settings: UserSettings = Field(default_factory=UserSettings, description="默认设置")
    is_active: bool = Field(True, description="是否激活")
    created_at: datetime = Field(..., description="创建时间")
    updated_at: datetime = Field(..., description="更新时间")

    class Config:
        from_attributes = True


class UserQuickCreate(BaseModel):
    """快速创建用户模型"""
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    nickname: str = Field(..., min_length=1, max_length=100, description="昵称")
    email: Optional[EmailStr] = Field(None, description="邮箱")
    template_id: Optional[int] = Field(None, description="使用的模板ID")
    auto_generate_password: bool = Field(True, description="自动生成密码")
    password: Optional[str] = Field(None, description="自定义密码")
    send_credentials: bool = Field(True, description="发送登录凭据")


class UserQuickCreateResult(BaseModel):
    """快速创建用户结果模型"""
    user: UserManagementInDB = Field(..., description="创建的用户")
    generated_password: Optional[str] = Field(None, description="生成的密码")
    credentials_sent: bool = Field(..., description="是否已发送凭据")