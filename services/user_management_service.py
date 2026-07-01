"""
用户管理服务层
负责用户管理相关的业务逻辑
"""

import hashlib
import secrets
import string
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func, text
from sqlalchemy.exc import SQLAlchemyError

from database.repository import BaseRepository
from models import (
    User, UserActivity, UserLoginHistory, UserProfile, UserTemplate, 
    UserSession, UserNotification, UserSecurityLog
)
from schemas.user_management import (
    UserManagementCreate, UserManagementUpdate, UserManagementInDB,
    UserPasswordReset, UserStatusChange, UserRoleChange, UserPermissionChange,
    UserBatchOperation, UserBatchOperationResult, UserSearchRequest,
    UserSearchResponse, UserStatistics, UserActivityAnalytics,
    UserSecurityReport, UserImportData, UserImportResult,
    UserQuickCreate, UserQuickCreateResult, UserContactInfo, UserJobInfo,
    UserSettings, OperationType, LoginStatus, NotificationType
)
from core.security import get_password_hash, verify_password
from utils.response import success_response, error_response
from config.logging import get_logger

# 创建日志实例
user_management_logger = get_logger("user_management")


class UserManagementRepository(BaseRepository):
    """用户管理数据访问层"""
    
    def __init__(self, model, db: Session):
        super().__init__(model, db)
    
    def search_users(
        self, 
        search_request: UserSearchRequest
    ) -> Tuple[List[User], int]:
        """高级用户搜索"""
        query = self.db.query(User)
        
        # 关键词搜索
        if search_request.keyword:
            keyword = f"%{search_request.keyword}%"
            query = query.filter(
                or_(
                    User.username.ilike(keyword),
                    User.nickname.ilike(keyword),
                    User.email.ilike(keyword)
                )
            )
        
        # 角色筛选
        if search_request.role:
            query = query.filter(User.role == search_request.role.value)
        
        # 状态筛选
        if search_request.status:
            query = query.filter(User.status == search_request.status.value)
        
        # 创建时间筛选
        if search_request.created_start:
            query = query.filter(User.created_at >= search_request.created_start)
        if search_request.created_end:
            query = query.filter(User.created_at <= search_request.created_end)
        
        # 最后登录时间筛选
        if search_request.last_login_start or search_request.last_login_end:
            query = query.join(UserProfile, User.id == UserProfile.user_id, isouter=True)
            if search_request.last_login_start:
                query = query.filter(UserProfile.last_login_at >= search_request.last_login_start)
            if search_request.last_login_end:
                query = query.filter(UserProfile.last_login_at <= search_request.last_login_end)
        
        # 部门筛选
        if search_request.department:
            if not hasattr(query.column_descriptions[0]['type'], 'profile'):
                query = query.join(UserProfile, User.id == UserProfile.user_id, isouter=True)
            query = query.filter(UserProfile.department == search_request.department.value)
        
        # 排除非活跃用户
        if not search_request.include_inactive:
            query = query.filter(User.status != "inactive")
        
        # 排除锁定用户
        if not search_request.include_locked:
            query = query.filter(User.status != "locked")
        
        # 总数查询
        total = query.count()
        
        # 排序
        if search_request.sort_by == "created_at":
            if search_request.sort_order == "desc":
                query = query.order_by(User.created_at.desc())
            else:
                query = query.order_by(User.created_at.asc())
        elif search_request.sort_by == "username":
            if search_request.sort_order == "desc":
                query = query.order_by(User.username.desc())
            else:
                query = query.order_by(User.username.asc())
        elif search_request.sort_by == "last_login":
            if not hasattr(query.column_descriptions[0]['type'], 'profile'):
                query = query.join(UserProfile, User.id == UserProfile.user_id, isouter=True)
            if search_request.sort_order == "desc":
                query = query.order_by(UserProfile.last_login_at.desc())
            else:
                query = query.order_by(UserProfile.last_login_at.asc())
        
        # 分页
        offset = (search_request.page - 1) * search_request.page_size
        users = query.offset(offset).limit(search_request.page_size).all()
        
        return users, total
    
    def get_user_statistics(self) -> Dict[str, Any]:
        """获取用户统计信息"""
        try:
            # 基础统计
            total_users = self.db.query(User).count()
            active_users = self.db.query(User).filter(User.status == "active").count()
            inactive_users = self.db.query(User).filter(User.status == "inactive").count()
            suspended_users = self.db.query(User).filter(User.status == "suspended").count()
            locked_users = self.db.query(User).filter(User.status == "locked").count()
            pending_users = self.db.query(User).filter(User.status == "pending").count()
            
            # 按角色统计
            role_stats = self.db.query(
                User.role, func.count(User.id)
            ).group_by(User.role).all()
            users_by_role = {role: count for role, count in role_stats}
            
            # 按部门统计
            dept_stats = self.db.query(
                UserProfile.department, func.count(UserProfile.user_id)
            ).filter(UserProfile.department.isnot(None)).group_by(UserProfile.department).all()
            users_by_department = {dept: count for dept, count in dept_stats}
            
            # 最近24小时登录统计
            recent_time = datetime.now() - timedelta(hours=24)
            recent_logins = self.db.query(UserLoginHistory).filter(
                and_(
                    UserLoginHistory.login_time >= recent_time,
                    UserLoginHistory.status == "success"
                )
            ).count()
            
            # 最近24小时失败登录统计
            failed_logins = self.db.query(UserLoginHistory).filter(
                and_(
                    UserLoginHistory.login_time >= recent_time,
                    UserLoginHistory.status == "failed"
                )
            ).count()
            
            return {
                "total_users": total_users,
                "active_users": active_users,
                "inactive_users": inactive_users,
                "suspended_users": suspended_users,
                "locked_users": locked_users,
                "pending_users": pending_users,
                "users_by_role": users_by_role,
                "users_by_department": users_by_department,
                "recent_logins": recent_logins,
                "failed_logins": failed_logins
            }
        except Exception as e:
            user_management_logger.error(f"获取用户统计失败: {str(e)}")
            return {}


class UserManagementService:
    """用户管理业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.user_repo = UserManagementRepository(User, db)
        self.activity_repo = BaseRepository(UserActivity, db)
        self.login_history_repo = BaseRepository(UserLoginHistory, db)
        self.profile_repo = BaseRepository(UserProfile, db)
        self.template_repo = BaseRepository(UserTemplate, db)
        self.session_repo = BaseRepository(UserSession, db)
        self.notification_repo = BaseRepository(UserNotification, db)
        self.security_log_repo = BaseRepository(UserSecurityLog, db)
    
    # =============================================================================
    # 用户基础管理
    # =============================================================================
    
    def create_user_with_profile(self, user_data: UserManagementCreate) -> User:
        """创建用户并创建相关资料"""
        try:
            # 检查用户名是否已存在
            existing_user = self.user_repo.get_by_field("username", user_data.username)
            if existing_user:
                raise ValueError(f"用户名已存在: {user_data.username}")
            
            # 检查邮箱是否已存在
            if user_data.email:
                existing_email = self.user_repo.get_by_field("email", user_data.email)
                if existing_email:
                    raise ValueError(f"邮箱已存在: {user_data.email}")
            
            # 创建用户
            user_dict = {
                "username": user_data.username,
                "nickname": user_data.nickname,
                "email": user_data.email,
                "avatar": user_data.avatar,
                "role": user_data.role.value,
                "status": user_data.status.value,
                "password_hash": get_password_hash(user_data.password),
                "permissions": user_data.permissions or []
            }
            
            user = self.user_repo.create(user_dict)
            
            # 创建用户资料
            profile_dict = {
                "user_id": user.id,
                "language": user_data.settings.language if user_data.settings else "zh-CN",
                "timezone": user_data.settings.timezone if user_data.settings else "Asia/Shanghai",
                "theme": user_data.settings.theme if user_data.settings else "light",
                "auto_logout_minutes": user_data.settings.auto_logout_minutes if user_data.settings else 60,
                "notification_preferences": user_data.settings.notification_preferences if user_data.settings else {},
                "password_last_changed": datetime.now()
            }
            
            # 添加联系信息
            if user_data.contact_info:
                profile_dict.update({
                    "phone": user_data.contact_info.phone,
                    "mobile": user_data.contact_info.mobile,
                    "address": user_data.contact_info.address,
                    "emergency_contact": user_data.contact_info.emergency_contact,
                    "emergency_phone": user_data.contact_info.emergency_phone
                })
            
            # 添加工作信息
            if user_data.job_info:
                profile_dict.update({
                    "department": user_data.job_info.department.value if user_data.job_info.department else None,
                    "position": user_data.job_info.position,
                    "employee_id": user_data.job_info.employee_id,
                    "hire_date": user_data.job_info.hire_date,
                    "supervisor_id": user_data.job_info.supervisor_id,
                    "cost_center": user_data.job_info.cost_center
                })
            
            self.profile_repo.create(profile_dict)
            
            # 记录活动
            self._log_user_activity(
                user.id,
                OperationType.CREATE,
                f"创建用户: {user.username}",
                "success"
            )
            
            # 发送欢迎通知
            if user_data.send_welcome_email:
                self._send_welcome_notification(user)
            
            user_management_logger.info(f"用户创建成功: {user.username}")
            return user
            
        except Exception as e:
            user_management_logger.error(f"创建用户失败: {str(e)}")
            raise
    
    def update_user_with_profile(self, user_id: int, user_data: UserManagementUpdate) -> Optional[User]:
        """更新用户及相关资料"""
        try:
            user = self.user_repo.get(user_id)
            if not user:
                return None
            
            # 更新用户基础信息
            user_updates = {}
            for field in ["nickname", "email", "avatar", "role", "status"]:
                value = getattr(user_data, field, None)
                if value is not None:
                    if field in ["role", "status"]:
                        user_updates[field] = value.value
                    else:
                        user_updates[field] = value
            
            if user_data.permissions is not None:
                user_updates["permissions"] = user_data.permissions
            
            if user_updates:
                self.user_repo.update(user, user_updates)
            
            # 更新用户资料
            if any([user_data.contact_info, user_data.job_info, user_data.settings]):
                profile = self.profile_repo.get_by_field("user_id", user_id)
                if not profile:
                    # 创建资料
                    profile_dict = {"user_id": user_id}
                    profile = self.profile_repo.create(profile_dict)
                
                profile_updates = {}
                
                # 更新联系信息
                if user_data.contact_info:
                    contact_updates = {
                        "phone": user_data.contact_info.phone,
                        "mobile": user_data.contact_info.mobile,
                        "address": user_data.contact_info.address,
                        "emergency_contact": user_data.contact_info.emergency_contact,
                        "emergency_phone": user_data.contact_info.emergency_phone
                    }
                    profile_updates.update(contact_updates)
                
                # 更新工作信息
                if user_data.job_info:
                    job_updates = {
                        "department": user_data.job_info.department.value if user_data.job_info.department else profile.department,
                        "position": user_data.job_info.position,
                        "employee_id": user_data.job_info.employee_id,
                        "hire_date": user_data.job_info.hire_date,
                        "supervisor_id": user_data.job_info.supervisor_id,
                        "cost_center": user_data.job_info.cost_center
                    }
                    profile_updates.update(job_updates)
                
                # 更新设置信息
                if user_data.settings:
                    settings_updates = {
                        "language": user_data.settings.language,
                        "timezone": user_data.settings.timezone,
                        "theme": user_data.settings.theme,
                        "auto_logout_minutes": user_data.settings.auto_logout_minutes,
                        "notification_preferences": user_data.settings.notification_preferences
                    }
                    profile_updates.update(settings_updates)
                
                if profile_updates:
                    self.profile_repo.update(profile, profile_updates)
            
            # 记录活动
            self._log_user_activity(
                user_id,
                OperationType.UPDATE,
                f"更新用户信息: {user.username}",
                "success"
            )
            
            user_management_logger.info(f"用户更新成功: {user.username}")
            return user
            
        except Exception as e:
            user_management_logger.error(f"更新用户失败: {str(e)}")
            raise
    
    def delete_user_safely(self, user_id: int, reason: str = None) -> bool:
        """安全删除用户(软删除)"""
        try:
            user = self.user_repo.get(user_id)
            if not user:
                return False
            
            # 软删除 - 设置状态为inactive
            self.user_repo.update(user, {"status": "inactive"})
            
            # 注销所有会话
            self._invalidate_user_sessions(user_id)
            
            # 记录活动
            self._log_user_activity(
                user_id,
                OperationType.DELETE,
                f"删除用户: {user.username}, 原因: {reason or '无'}",
                "success"
            )
            
            user_management_logger.info(f"用户删除成功: {user.username}")
            return True
            
        except Exception as e:
            user_management_logger.error(f"删除用户失败: {str(e)}")
            return False
    
    # =============================================================================
    # 密码和安全管理
    # =============================================================================
    
    def reset_user_password(self, user_id: int, password_data: UserPasswordReset, operator_id: int = None) -> bool:
        """重置用户密码"""
        try:
            user = self.user_repo.get(user_id)
            if not user:
                return False
            
            # 更新密码
            password_hash = get_password_hash(password_data.new_password)
            self.user_repo.update(user, {"password_hash": password_hash})
            
            # 更新资料中的密码修改时间
            profile = self.profile_repo.get_by_field("user_id", user_id)
            if profile:
                self.profile_repo.update(profile, {
                    "password_last_changed": datetime.now(),
                    "failed_login_count": 0,
                    "account_locked_until": None
                })
            
            # 注销所有会话
            self._invalidate_user_sessions(user_id)
            
            # 记录活动
            self._log_user_activity(
                user_id,
                OperationType.PASSWORD_RESET,
                f"管理员重置密码: {user.username}",
                "success",
                operator_id
            )
            
            # 发送通知
            if password_data.send_notification:
                self._send_password_reset_notification(user)
            
            user_management_logger.info(f"密码重置成功: {user.username}")
            return True
            
        except Exception as e:
            user_management_logger.error(f"密码重置失败: {str(e)}")
            return False
    
    def change_user_status(self, user_id: int, status_data: UserStatusChange, operator_id: int = None) -> bool:
        """变更用户状态"""
        try:
            user = self.user_repo.get(user_id)
            if not user:
                return False
            
            old_status = user.status
            new_status = status_data.status.value
            
            # 更新状态
            self.user_repo.update(user, {"status": new_status})
            
            # 如果是锁定状态，注销所有会话
            if new_status in ["locked", "suspended", "inactive"]:
                self._invalidate_user_sessions(user_id)
            
            # 记录活动
            self._log_user_activity(
                user_id,
                OperationType.STATUS_CHANGE,
                f"状态变更: {old_status} -> {new_status}, 原因: {status_data.reason or '无'}",
                "success",
                operator_id
            )
            
            # 发送通知
            if status_data.send_notification:
                self._send_status_change_notification(user, old_status, new_status, status_data.reason)
            
            user_management_logger.info(f"用户状态变更: {user.username} {old_status} -> {new_status}")
            return True
            
        except Exception as e:
            user_management_logger.error(f"状态变更失败: {str(e)}")
            return False
    
    def change_user_role(self, user_id: int, role_data: UserRoleChange, operator_id: int = None) -> bool:
        """变更用户角色和权限"""
        try:
            user = self.user_repo.get(user_id)
            if not user:
                return False
            
            old_role = user.role
            new_role = role_data.role.value
            
            # 更新角色和权限
            updates = {"role": new_role}
            if role_data.permissions is not None:
                updates["permissions"] = role_data.permissions
            
            self.user_repo.update(user, updates)
            
            # 记录活动
            self._log_user_activity(
                user_id,
                OperationType.ROLE_CHANGE,
                f"角色变更: {old_role} -> {new_role}, 原因: {role_data.reason or '无'}",
                "success",
                operator_id
            )
            
            # 发送通知
            if role_data.send_notification:
                self._send_role_change_notification(user, old_role, new_role, role_data.reason)
            
            user_management_logger.info(f"用户角色变更: {user.username} {old_role} -> {new_role}")
            return True
            
        except Exception as e:
            user_management_logger.error(f"角色变更失败: {str(e)}")
            return False
    
    # =============================================================================
    # 批量操作
    # =============================================================================
    
    def batch_update_users(self, operation: UserBatchOperation, operator_id: int = None) -> UserBatchOperationResult:
        """批量用户操作"""
        result = UserBatchOperationResult(
            total=len(operation.user_ids),
            success=0,
            failed=0,
            errors=[],
            warnings=[]
        )
        
        try:
            for user_id in operation.user_ids:
                try:
                    user = self.user_repo.get(user_id)
                    if not user:
                        result.failed += 1
                        result.errors.append({
                            "user_id": user_id,
                            "error": "用户不存在"
                        })
                        continue
                    
                    # 根据操作类型执行相应操作
                    success = False
                    if operation.operation == "status_change":
                        if "status" in operation.data:
                            status_data = UserStatusChange(
                                status=operation.data["status"],
                                reason=operation.reason,
                                send_notification=operation.send_notification
                            )
                            success = self.change_user_status(user_id, status_data, operator_id)
                    
                    elif operation.operation == "role_change":
                        if "role" in operation.data:
                            role_data = UserRoleChange(
                                role=operation.data["role"],
                                permissions=operation.data.get("permissions"),
                                reason=operation.reason,
                                send_notification=operation.send_notification
                            )
                            success = self.change_user_role(user_id, role_data, operator_id)
                    
                    elif operation.operation == "permission_change":
                        if "permissions" in operation.data:
                            perm_data = UserPermissionChange(
                                permissions=operation.data["permissions"],
                                reason=operation.reason,
                                send_notification=operation.send_notification
                            )
                            success = self._change_user_permissions(user_id, perm_data, operator_id)
                    
                    if success:
                        result.success += 1
                    else:
                        result.failed += 1
                        result.errors.append({
                            "user_id": user_id,
                            "error": "操作执行失败"
                        })
                
                except Exception as e:
                    result.failed += 1
                    result.errors.append({
                        "user_id": user_id,
                        "error": str(e)
                    })
            
            user_management_logger.info(f"批量操作完成: 成功{result.success}, 失败{result.failed}")
            return result
            
        except Exception as e:
            user_management_logger.error(f"批量操作失败: {str(e)}")
            raise
    
    # =============================================================================
    # 用户搜索和统计
    # =============================================================================
    
    def search_users(self, search_request: UserSearchRequest) -> UserSearchResponse:
        """搜索用户"""
        try:
            users, total = self.user_repo.search_users(search_request)
            
            # 转换为响应格式
            user_list = []
            for user in users:
                # 获取用户资料
                profile = self.profile_repo.get_by_field("user_id", user.id)
                
                user_dict = UserManagementInDB(
                    id=user.id,
                    username=user.username,
                    nickname=user.nickname,
                    email=user.email,
                    avatar=user.avatar,
                    role=user.role,
                    status=user.status,
                    permissions=user.permissions or [],
                    contact_info=UserContactInfo(
                        phone=profile.phone if profile else None,
                        mobile=profile.mobile if profile else None,
                        address=profile.address if profile else None,
                        emergency_contact=profile.emergency_contact if profile else None,
                        emergency_phone=profile.emergency_phone if profile else None
                    ) if profile else None,
                    job_info=UserJobInfo(
                        department=profile.department if profile else None,
                        position=profile.position if profile else None,
                        employee_id=profile.employee_id if profile else None,
                        hire_date=profile.hire_date if profile else None,
                        supervisor_id=profile.supervisor_id if profile else None,
                        cost_center=profile.cost_center if profile else None
                    ) if profile else None,
                    settings=UserSettings(
                        language=profile.language if profile else "zh-CN",
                        timezone=profile.timezone if profile else "Asia/Shanghai",
                        theme=profile.theme if profile else "light",
                        auto_logout_minutes=profile.auto_logout_minutes if profile else 60,
                        notification_preferences=profile.notification_preferences if profile else {}
                    ) if profile else UserSettings(),
                    last_login=profile.last_login_at if profile else None,
                    last_login_ip=profile.last_login_ip if profile else None,
                    login_count=profile.login_count if profile else 0,
                    failed_login_count=profile.failed_login_count if profile else 0,
                    last_failed_login=None,
                    password_last_changed=profile.password_last_changed if profile else None,
                    account_locked_until=profile.account_locked_until if profile else None,
                    created_at=user.created_at,
                    updated_at=user.updated_at,
                    created_by=None,
                    updated_by=None
                )
                user_list.append(user_dict)
            
            has_next = (search_request.page * search_request.page_size) < total
            
            return UserSearchResponse(
                users=user_list,
                total=total,
                page=search_request.page,
                page_size=search_request.page_size,
                has_next=has_next
            )
            
        except Exception as e:
            user_management_logger.error(f"用户搜索失败: {str(e)}")
            raise
    
    def get_user_statistics(self) -> UserStatistics:
        """获取用户统计信息"""
        try:
            stats_data = self.user_repo.get_user_statistics()
            return UserStatistics(**stats_data)
        except Exception as e:
            user_management_logger.error(f"获取用户统计失败: {str(e)}")
            raise
    
    # =============================================================================
    # 快速创建和模板管理
    # =============================================================================
    
    def quick_create_user(self, quick_data: UserQuickCreate) -> UserQuickCreateResult:
        """快速创建用户"""
        try:
            # 生成密码
            password = quick_data.password
            if quick_data.auto_generate_password or not password:
                password = self._generate_random_password()
            
            # 获取模板配置
            template = None
            if quick_data.template_id:
                template = self.template_repo.get(quick_data.template_id)
            
            # 构建用户创建数据
            user_create_data = UserManagementCreate(
                username=quick_data.username,
                nickname=quick_data.nickname,
                email=quick_data.email,
                password=password,
                confirm_password=password,
                role=template.role if template else "viewer",
                permissions=template.permissions if template else [],
                job_info=UserJobInfo(
                    department=template.default_department if template else None,
                    position=template.default_position if template else None,
                    cost_center=template.default_cost_center if template else None
                ) if template else None,
                settings=UserSettings(**template.default_settings) if template and template.default_settings else UserSettings(),
                send_welcome_email=quick_data.send_credentials
            )
            
            # 创建用户
            user = self.create_user_with_profile(user_create_data)
            
            # 更新模板使用次数
            if template:
                self.template_repo.update(template, {"usage_count": template.usage_count + 1})
            
            # 发送登录凭据
            credentials_sent = False
            if quick_data.send_credentials:
                credentials_sent = self._send_user_credentials(user, password)
            
            return UserQuickCreateResult(
                user=UserManagementInDB(
                    id=user.id,
                    username=user.username,
                    nickname=user.nickname,
                    email=user.email,
                    avatar=user.avatar,
                    role=user.role,
                    status=user.status,
                    permissions=user.permissions or [],
                    created_at=user.created_at,
                    updated_at=user.updated_at
                ),
                generated_password=password if quick_data.auto_generate_password else None,
                credentials_sent=credentials_sent
            )
            
        except Exception as e:
            user_management_logger.error(f"快速创建用户失败: {str(e)}")
            raise
    
    # =============================================================================
    # 私有辅助方法
    # =============================================================================
    
    def _log_user_activity(
        self, 
        user_id: int, 
        operation_type: OperationType, 
        detail: str, 
        result: str,
        operator_id: int = None
    ):
        """记录用户活动"""
        try:
            activity_data = {
                "user_id": user_id,
                "operation_type": operation_type.value,
                "operation_detail": detail,
                "result": result,
                "additional_data": {"operator_id": operator_id} if operator_id else None
            }
            self.activity_repo.create(activity_data)
        except Exception as e:
            user_management_logger.error(f"记录用户活动失败: {str(e)}")
    
    def _invalidate_user_sessions(self, user_id: int):
        """注销用户所有会话"""
        try:
            sessions = self.session_repo.get_multi(filters={"user_id": user_id, "is_active": True})
            for session in sessions:
                self.session_repo.update(session, {"is_active": False})
        except Exception as e:
            user_management_logger.error(f"注销用户会话失败: {str(e)}")
    
    def _generate_random_password(self, length: int = 12) -> str:
        """生成随机密码"""
        characters = string.ascii_letters + string.digits + "!@#$%^&*"
        return ''.join(secrets.choice(characters) for _ in range(length))
    
    def _send_welcome_notification(self, user: User):
        """发送欢迎通知"""
        try:
            notification_data = {
                "user_id": user.id,
                "type": "in_app",
                "title": "欢迎加入系统",
                "content": f"欢迎 {user.nickname} 加入智能微信客服机器人系统！",
                "category": "welcome",
                "priority": "normal"
            }
            self.notification_repo.create(notification_data)
        except Exception as e:
            user_management_logger.error(f"发送欢迎通知失败: {str(e)}")
    
    def _send_password_reset_notification(self, user: User):
        """发送密码重置通知"""
        try:
            notification_data = {
                "user_id": user.id,
                "type": "email",
                "title": "密码已重置",
                "content": f"您的账户 {user.username} 的密码已被管理员重置，请及时登录并修改密码。",
                "category": "security",
                "priority": "high"
            }
            self.notification_repo.create(notification_data)
        except Exception as e:
            user_management_logger.error(f"发送密码重置通知失败: {str(e)}")
    
    def _send_status_change_notification(self, user: User, old_status: str, new_status: str, reason: str = None):
        """发送状态变更通知"""
        try:
            notification_data = {
                "user_id": user.id,
                "type": "in_app",
                "title": "账户状态变更",
                "content": f"您的账户状态已从 {old_status} 变更为 {new_status}。{f'原因：{reason}' if reason else ''}",
                "category": "account",
                "priority": "high"
            }
            self.notification_repo.create(notification_data)
        except Exception as e:
            user_management_logger.error(f"发送状态变更通知失败: {str(e)}")
    
    def _send_role_change_notification(self, user: User, old_role: str, new_role: str, reason: str = None):
        """发送角色变更通知"""
        try:
            notification_data = {
                "user_id": user.id,
                "type": "in_app",
                "title": "角色变更",
                "content": f"您的角色已从 {old_role} 变更为 {new_role}。{f'原因：{reason}' if reason else ''}",
                "category": "account",
                "priority": "normal"
            }
            self.notification_repo.create(notification_data)
        except Exception as e:
            user_management_logger.error(f"发送角色变更通知失败: {str(e)}")
    
    def _send_user_credentials(self, user: User, password: str) -> bool:
        """发送用户凭据"""
        try:
            notification_data = {
                "user_id": user.id,
                "type": "email",
                "title": "账户登录信息",
                "content": f"您的账户已创建。用户名：{user.username}，初始密码：{password}。请及时登录并修改密码。",
                "category": "credentials",
                "priority": "high"
            }
            self.notification_repo.create(notification_data)
            return True
        except Exception as e:
            user_management_logger.error(f"发送用户凭据失败: {str(e)}")
            return False
    
    def _change_user_permissions(self, user_id: int, perm_data: UserPermissionChange, operator_id: int = None) -> bool:
        """变更用户权限"""
        try:
            user = self.user_repo.get(user_id)
            if not user:
                return False
            
            # 更新权限
            self.user_repo.update(user, {"permissions": perm_data.permissions})
            
            # 记录活动
            self._log_user_activity(
                user_id,
                OperationType.PERMISSION_CHANGE,
                f"权限变更: {perm_data.reason or '无'}",
                "success",
                operator_id
            )
            
            return True
        except Exception as e:
            user_management_logger.error(f"权限变更失败: {str(e)}")
            return False