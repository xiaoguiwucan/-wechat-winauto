"""
依赖注入
"""
from typing import Optional, List, Callable
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from database.base import get_db
from models.user import User
from services.auth_service import AuthService
from config.logging import api_logger

# HTTP Bearer Token 验证
security = HTTPBearer()


def get_auth_service(db: Session = Depends(get_db)) -> AuthService:
    """获取认证服务"""
    return AuthService(db)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    auth_service: AuthService = Depends(get_auth_service)
) -> User:
    """获取当前登录用户"""
    token = credentials.credentials
    user = auth_service.get_current_user(token)
    
    if not user:
        api_logger.warning(f"无效的访问令牌")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的访问令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return user


def get_current_active_user(
    current_user: User = Depends(get_current_user)
) -> User:
    """获取当前活跃用户"""
    if current_user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="用户账户已被禁用"
        )
    return current_user


def require_permission(permission: str) -> Callable:
    """权限装饰器工厂"""
    def permission_checker(
        current_user: User = Depends(get_current_active_user),
        auth_service: AuthService = Depends(get_auth_service)
    ) -> User:
        if not auth_service.check_permission(current_user, permission):
            api_logger.warning(
                f"用户 {current_user.username} 尝试访问需要权限 {permission} 的资源"
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足，需要权限: {permission}"
            )
        return current_user
    
    return permission_checker


def require_role(role: str) -> Callable:
    """角色装饰器工厂"""
    def role_checker(
        current_user: User = Depends(get_current_active_user)
    ) -> User:
        if current_user.role != role:
            api_logger.warning(
                f"用户 {current_user.username} 尝试访问需要角色 {role} 的资源"
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足，需要角色: {role}"
            )
        return current_user
    
    return role_checker


def require_admin(
    current_user: User = Depends(get_current_active_user)
) -> User:
    """要求管理员权限"""
    if current_user.role != "admin":
        api_logger.warning(
            f"非管理员用户 {current_user.username} 尝试访问管理员资源"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="需要管理员权限"
        )
    return current_user


def optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(HTTPBearer(auto_error=False)),
    auth_service: AuthService = Depends(get_auth_service)
) -> Optional[User]:
    """可选的用户认证(不强制要求登录)"""
    if not credentials:
        return None
    
    token = credentials.credentials
    user = auth_service.get_current_user(token)
    return user if user and user.status == "active" else None


class PermissionChecker:
    """权限检查器类"""
    
    def __init__(self, permissions: List[str], require_all: bool = False):
        """
        初始化权限检查器
        
        Args:
            permissions: 需要的权限列表
            require_all: 是否需要所有权限(True)或任一权限(False)
        """
        self.permissions = permissions
        self.require_all = require_all
    
    def __call__(
        self,
        current_user: User = Depends(get_current_active_user),
        auth_service: AuthService = Depends(get_auth_service)
    ) -> User:
        """权限检查"""
        user_permissions = auth_service.get_user_permissions(current_user)
        
        # 管理员拥有所有权限
        if "*" in user_permissions:
            return current_user
        
        if self.require_all:
            # 需要所有权限
            for permission in self.permissions:
                if not auth_service.check_permission(current_user, permission):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"权限不足，需要权限: {', '.join(self.permissions)}"
                    )
        else:
            # 需要任一权限
            has_permission = any(
                auth_service.check_permission(current_user, permission)
                for permission in self.permissions
            )
            if not has_permission:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"权限不足，需要以下权限之一: {', '.join(self.permissions)}"
                )
        
        return current_user


# 常用权限检查器实例
require_read_permission = require_permission("read")
require_write_permission = require_permission("write")
require_delete_permission = require_permission("delete")

# FAQ权限
require_faq_read = require_permission("faq:read")
require_faq_write = require_permission("faq:write")
require_faq_delete = require_permission("faq:delete")

# 用户管理权限
require_user_read = require_permission("user:read")
require_user_write = require_permission("user:write")
require_user_delete = require_permission("user:delete")

# 聊天配置管理权限
require_group_read = require_permission("group:read")
require_group_write = require_permission("group:write")
require_group_delete = require_permission("group:delete")
require_group_admin = require_permission("group:admin")
require_group_export = require_permission("group:export")

# 群组成员权限
require_group_member_read = require_permission("group_member:read")
require_group_member_write = require_permission("group_member:write")
require_group_member_delete = require_permission("group_member:delete")

# 群组规则权限
require_group_rule_read = require_permission("group_rule:read")
require_group_rule_write = require_permission("group_rule:write")
require_group_rule_delete = require_permission("group_rule:delete")
require_group_rule_execute = require_permission("group_rule:execute")

# 群组策略权限
require_group_strategy_read = require_permission("group_strategy:read")
require_group_strategy_write = require_permission("group_strategy:write")
require_group_strategy_delete = require_permission("group_strategy:delete")
require_group_strategy_execute = require_permission("group_strategy:execute")

# 关键词权限依赖

# 关键词权限
require_keyword_read = require_permission("keyword:read")
require_keyword_write = require_permission("keyword:write")
require_keyword_delete = require_permission("keyword:delete")

# 商品权限
require_product_read = require_permission("product:read")
require_product_write = require_permission("product:write")
require_product_delete = require_permission("product:delete")

# 微信权限
require_wechat_read = require_permission("wechat:read")
require_wechat_write = require_permission("wechat:write")
require_wechat_delete = require_permission("wechat:delete")

# LLM权限
require_llm_read = require_permission("llm:read")
require_llm_write = require_permission("llm:write")
require_llm_delete = require_permission("llm:delete")

# 消息处理权限
require_message_read = require_permission("message:read")
require_message_write = require_permission("message:write")
require_message_process = require_permission("message:process")
require_message_test = require_permission("message:test")

# 定时推送权限
require_scheduled_task_read = require_permission("scheduled_task:read")
require_scheduled_task_write = require_permission("scheduled_task:write")
require_scheduled_task_delete = require_permission("scheduled_task:delete")
require_scheduled_task_execute = require_permission("scheduled_task:execute")
require_scheduled_task_admin = require_permission("scheduled_task:admin")

# 统计分析权限
require_statistics_read = require_permission("statistics:read")
require_statistics_write = require_permission("statistics:write")
require_statistics_delete = require_permission("statistics:delete")
require_statistics_export = require_permission("statistics:export")
require_statistics_admin = require_permission("statistics:admin")

# 系统配置权限
require_system_read = require_permission("system:read")
require_system_write = require_permission("system:write")
require_system_delete = require_permission("system:delete")
require_system_admin = require_permission("system:admin")
require_system_export = require_permission("system:export")
require_system_backup = require_permission("system:backup")
require_system_restore = require_permission("system:restore")

# 用户管理权限
require_user_management_read = require_permission("user_management:read")
require_user_management_write = require_permission("user_management:write")
require_user_management_delete = require_permission("user_management:delete")
require_user_management_admin = require_permission("user_management:admin")
require_user_management_create = require_permission("user_management:create")
require_user_management_update = require_permission("user_management:update")
require_user_management_password_reset = require_permission("user_management:password_reset")
require_user_management_status_change = require_permission("user_management:status_change")
require_user_management_role_change = require_permission("user_management:role_change")
require_user_management_batch_operation = require_permission("user_management:batch_operation")
require_user_management_export = require_permission("user_management:export")
require_user_management_import = require_permission("user_management:import")
require_user_management_statistics = require_permission("user_management:statistics")
require_user_management_activity_view = require_permission("user_management:activity_view")
require_user_management_security_view = require_permission("user_management:security_view")

# 订单管理权限
require_order_read = require_permission("order:read")
require_order_write = require_permission("order:write")
require_order_delete = require_permission("order:delete")
require_order_admin = require_permission("order:admin")
require_order_create = require_permission("order:create")
require_order_update = require_permission("order:update")
require_order_status_change = require_permission("order:status_change")
require_order_payment_update = require_permission("order:payment_update")
require_order_batch_operation = require_permission("order:batch_operation")
require_order_export = require_permission("order:export")
require_order_import = require_permission("order:import")
require_order_statistics = require_permission("order:statistics")
require_order_cancel = require_permission("order:cancel")
require_order_refund = require_permission("order:refund")

# 客户管理权限
require_customer_read = require_permission("customer:read")
require_customer_write = require_permission("customer:write")
require_customer_delete = require_permission("customer:delete")
require_customer_admin = require_permission("customer:admin")
require_customer_create = require_permission("customer:create")
require_customer_update = require_permission("customer:update")
require_customer_batch_operation = require_permission("customer:batch_operation")
require_customer_export = require_permission("customer:export")
require_customer_import = require_permission("customer:import")
require_customer_statistics = require_permission("customer:statistics")
require_customer_merge = require_permission("customer:merge")