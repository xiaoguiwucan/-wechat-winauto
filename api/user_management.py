"""
用户管理API端点
提供完整的用户管理功能
"""

from fastapi import APIRouter, Depends, HTTPException, status, Query, Body
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any

from database.base import get_db
from models import User
from schemas.user_management import (
    UserManagementCreate, UserManagementUpdate, UserManagementInDB,
    UserPasswordReset, UserStatusChange, UserRoleChange, UserPermissionChange,
    UserBatchOperation, UserBatchOperationResult, UserSearchRequest,
    UserSearchResponse, UserStatistics, UserActivityAnalytics,
    UserSecurityReport, UserImportData, UserImportResult,
    UserQuickCreate, UserQuickCreateResult, UserTemplate,
    UserStatus, UserRole, Department, OperationType
)
from services.user_management_service import UserManagementService
from core.dependencies import (
    get_current_user, require_user_read, require_user_write, 
    require_user_delete, require_user_management_admin
)
from utils.response import success_response, error_response, pagination_response
from config.logging import get_logger

# 创建路由器
router = APIRouter()

# 创建日志实例
logger = get_logger("user_management_api")


# =============================================================================
# 用户基础管理接口
# =============================================================================

@router.post("/", response_model=dict, summary="创建用户")
async def create_user(
    user_data: UserManagementCreate,
    current_user: User = Depends(require_user_write),
    db: Session = Depends(get_db)
):
    """
    创建新用户
    
    - **username**: 用户名(必填)
    - **nickname**: 昵称(必填)
    - **email**: 邮箱地址
    - **password**: 密码(必填)
    - **role**: 用户角色
    - **contact_info**: 联系信息
    - **job_info**: 工作信息
    - **permissions**: 权限列表
    """
    try:
        service = UserManagementService(db)
        user = service.create_user_with_profile(user_data)
        
        return success_response(
            data={"user_id": user.id, "username": user.username},
            message="用户创建成功"
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"创建用户失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建用户失败"
        )


@router.get("/", response_model=dict, summary="搜索用户")
async def search_users(
    keyword: Optional[str] = Query(None, description="搜索关键词"),
    role: Optional[UserRole] = Query(None, description="角色筛选"),
    status: Optional[UserStatus] = Query(None, description="状态筛选"),
    department: Optional[Department] = Query(None, description="部门筛选"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    include_inactive: bool = Query(False, description="是否包含非活跃用户"),
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    搜索和筛选用户列表
    
    支持按关键词、角色、状态、部门等条件搜索和筛选用户
    """
    try:
        service = UserManagementService(db)
        search_request = UserSearchRequest(
            keyword=keyword,
            role=role,
            status=status,
            department=department,
            page=page,
            page_size=page_size,
            include_inactive=include_inactive
        )
        
        result = service.search_users(search_request)
        
        return success_response(
            data={
                "users": [user.dict() for user in result.users],
                "pagination": {
                    "total": result.total,
                    "page": result.page,
                    "page_size": result.page_size,
                    "has_next": result.has_next
                }
            },
            message="用户列表获取成功"
        )
    except Exception as e:
        logger.error(f"获取用户列表失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户列表失败"
        )


@router.post("/search", response_model=dict, summary="高级用户搜索")
async def advanced_search_users(
    search_request: UserSearchRequest,
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    高级用户搜索
    
    支持复杂的搜索条件和时间范围筛选
    """
    try:
        service = UserManagementService(db)
        result = service.search_users(search_request)
        
        return success_response(
            data=result.dict(),
            message="用户搜索完成"
        )
    except Exception as e:
        logger.error(f"用户搜索失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="用户搜索失败"
        )


@router.get("/{user_id}", response_model=dict, summary="获取用户详情")
async def get_user_detail(
    user_id: int,
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取指定用户的详细信息
    """
    try:
        service = UserManagementService(db)
        
        # 简单查询用户基础信息
        user = service.user_repo.get(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        # 获取用户资料
        profile = service.profile_repo.get_by_field("user_id", user_id)
        
        # 组装详细信息
        user_detail = UserManagementInDB(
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
        )
        
        return success_response(
            data=user_detail.dict(),
            message="用户详情获取成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取用户详情失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户详情失败"
        )


@router.put("/{user_id}", response_model=dict, summary="更新用户信息")
async def update_user(
    user_id: int,
    user_data: UserManagementUpdate,
    current_user: User = Depends(require_user_write),
    db: Session = Depends(get_db)
):
    """
    更新用户信息
    """
    try:
        service = UserManagementService(db)
        user = service.update_user_with_profile(user_id, user_data)
        
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        return success_response(
            data={"user_id": user.id, "username": user.username},
            message="用户信息更新成功"
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"更新用户信息失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新用户信息失败"
        )


@router.delete("/{user_id}", response_model=dict, summary="删除用户")
async def delete_user(
    user_id: int,
    reason: Optional[str] = Query(None, description="删除原因"),
    current_user: User = Depends(require_user_delete),
    db: Session = Depends(get_db)
):
    """
    删除用户(软删除)
    """
    try:
        service = UserManagementService(db)
        success = service.delete_user_safely(user_id, reason)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在或删除失败"
            )
        
        return success_response(
            message="用户删除成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除用户失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除用户失败"
        )


# =============================================================================
# 密码和安全管理接口
# =============================================================================

@router.post("/{user_id}/reset-password", response_model=dict, summary="重置用户密码")
async def reset_user_password(
    user_id: int,
    password_data: UserPasswordReset,
    current_user: User = Depends(require_user_management_admin),
    db: Session = Depends(get_db)
):
    """
    管理员重置用户密码
    """
    try:
        service = UserManagementService(db)
        success = service.reset_user_password(user_id, password_data, current_user.id)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在或重置失败"
            )
        
        return success_response(
            message="密码重置成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"重置密码失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="重置密码失败"
        )


@router.post("/{user_id}/change-status", response_model=dict, summary="变更用户状态")
async def change_user_status(
    user_id: int,
    status_data: UserStatusChange,
    current_user: User = Depends(require_user_management_admin),
    db: Session = Depends(get_db)
):
    """
    变更用户账户状态
    """
    try:
        service = UserManagementService(db)
        success = service.change_user_status(user_id, status_data, current_user.id)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在或状态变更失败"
            )
        
        return success_response(
            message="用户状态变更成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"状态变更失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="状态变更失败"
        )


@router.post("/{user_id}/change-role", response_model=dict, summary="变更用户角色")
async def change_user_role(
    user_id: int,
    role_data: UserRoleChange,
    current_user: User = Depends(require_user_management_admin),
    db: Session = Depends(get_db)
):
    """
    变更用户角色和权限
    """
    try:
        service = UserManagementService(db)
        success = service.change_user_role(user_id, role_data, current_user.id)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在或角色变更失败"
            )
        
        return success_response(
            message="用户角色变更成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"角色变更失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="角色变更失败"
        )


# =============================================================================
# 批量操作接口
# =============================================================================

@router.post("/batch/operation", response_model=dict, summary="批量用户操作")
async def batch_user_operation(
    operation: UserBatchOperation,
    current_user: User = Depends(require_user_management_admin),
    db: Session = Depends(get_db)
):
    """
    批量用户操作
    
    支持批量状态变更、角色变更、权限变更等操作
    """
    try:
        service = UserManagementService(db)
        result = service.batch_update_users(operation, current_user.id)
        
        return success_response(
            data=result.dict(),
            message=f"批量操作完成: 成功{result.success}个, 失败{result.failed}个"
        )
    except Exception as e:
        logger.error(f"批量操作失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="批量操作失败"
        )


@router.post("/batch/activate", response_model=dict, summary="批量激活用户")
async def batch_activate_users(
    user_ids: List[int] = Body(..., description="用户ID列表"),
    reason: Optional[str] = Body(None, description="激活原因"),
    current_user: User = Depends(require_user_management_admin),
    db: Session = Depends(get_db)
):
    """
    批量激活用户账户
    """
    try:
        service = UserManagementService(db)
        operation = UserBatchOperation(
            user_ids=user_ids,
            operation="status_change",
            data={"status": UserStatus.ACTIVE},
            reason=reason,
            send_notification=True
        )
        
        result = service.batch_update_users(operation, current_user.id)
        
        return success_response(
            data=result.dict(),
            message=f"批量激活完成: 成功{result.success}个, 失败{result.failed}个"
        )
    except Exception as e:
        logger.error(f"批量激活失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="批量激活失败"
        )


@router.post("/batch/suspend", response_model=dict, summary="批量暂停用户")
async def batch_suspend_users(
    user_ids: List[int] = Body(..., description="用户ID列表"),
    reason: Optional[str] = Body(None, description="暂停原因"),
    current_user: User = Depends(require_user_management_admin),
    db: Session = Depends(get_db)
):
    """
    批量暂停用户账户
    """
    try:
        service = UserManagementService(db)
        operation = UserBatchOperation(
            user_ids=user_ids,
            operation="status_change",
            data={"status": UserStatus.SUSPENDED},
            reason=reason,
            send_notification=True
        )
        
        result = service.batch_update_users(operation, current_user.id)
        
        return success_response(
            data=result.dict(),
            message=f"批量暂停完成: 成功{result.success}个, 失败{result.failed}个"
        )
    except Exception as e:
        logger.error(f"批量暂停失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="批量暂停失败"
        )


# =============================================================================
# 统计分析接口
# =============================================================================

@router.get("/statistics/overview", response_model=dict, summary="获取用户统计概览")
async def get_user_statistics(
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取用户统计概览信息
    """
    try:
        service = UserManagementService(db)
        statistics = service.get_user_statistics()
        
        return success_response(
            data=statistics.dict(),
            message="用户统计获取成功"
        )
    except Exception as e:
        logger.error(f"获取用户统计失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户统计失败"
        )


@router.get("/statistics/activity", response_model=dict, summary="获取用户活动分析")
async def get_user_activity_analytics(
    days: int = Query(7, ge=1, le=30, description="统计天数"),
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取用户活动分析数据
    """
    try:
        service = UserManagementService(db)
        
        # 这里可以扩展实现具体的活动分析逻辑
        # 暂时返回模拟数据
        activity_data = {
            "daily_logins": [],
            "hourly_distribution": [],
            "popular_actions": [],
            "user_engagement": {}
        }
        
        return success_response(
            data=activity_data,
            message="用户活动分析获取成功"
        )
    except Exception as e:
        logger.error(f"获取用户活动分析失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户活动分析失败"
        )


# =============================================================================
# 快速创建和模板管理接口
# =============================================================================

@router.post("/quick-create", response_model=dict, summary="快速创建用户")
async def quick_create_user(
    quick_data: UserQuickCreate,
    current_user: User = Depends(require_user_write),
    db: Session = Depends(get_db)
):
    """
    基于模板快速创建用户
    """
    try:
        service = UserManagementService(db)
        result = service.quick_create_user(quick_data)
        
        return success_response(
            data=result.dict(),
            message="用户快速创建成功"
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"快速创建用户失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="快速创建用户失败"
        )


@router.get("/templates", response_model=dict, summary="获取用户模板列表")
async def get_user_templates(
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取可用的用户模板列表
    """
    try:
        service = UserManagementService(db)
        templates = service.template_repo.get_multi(
            filters={"is_active": True},
            order_by="-usage_count"
        )
        
        return success_response(
            data={"templates": [template.dict() for template in templates]},
            message="用户模板获取成功"
        )
    except Exception as e:
        logger.error(f"获取用户模板失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户模板失败"
        )


# =============================================================================
# 用户活动查询接口
# =============================================================================

@router.get("/{user_id}/activities", response_model=dict, summary="获取用户活动记录")
async def get_user_activities(
    user_id: int,
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    operation_type: Optional[str] = Query(None, description="操作类型筛选"),
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取指定用户的活动记录
    """
    try:
        service = UserManagementService(db)
        
        # 检查用户是否存在
        user = service.user_repo.get(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        # 构建查询条件
        filters = {"user_id": user_id}
        
        # 处理操作类型过滤
        if operation_type and operation_type.strip():
            try:
                processed_operation_type = OperationType(operation_type.strip())
                filters["operation_type"] = processed_operation_type.value
            except ValueError:
                # 如果操作类型无效，忽略该过滤条件
                pass
        
        # 查询活动记录
        offset = (page - 1) * page_size
        activities = service.activity_repo.get_multi(
            skip=offset,
            limit=page_size,
            filters=filters,
            order_by="-created_at"
        )
        
        total = service.activity_repo.count(filters=filters)
        
        return pagination_response(
            list_data=[{
                "id": activity.id,
                "operation_type": activity.operation_type,
                "operation_detail": activity.operation_detail,
                "result": activity.result,
                "ip_address": activity.ip_address,
                "created_at": activity.created_at.isoformat() if activity.created_at else ""
            } for activity in activities],
            total=total,
            page=page,
            page_size=page_size
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取用户活动记录失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户活动记录失败"
        )


@router.get("/{user_id}/login-history", response_model=dict, summary="获取用户登录历史")
async def get_user_login_history(
    user_id: int,
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    current_user: User = Depends(require_user_read),
    db: Session = Depends(get_db)
):
    """
    获取指定用户的登录历史记录
    """
    try:
        service = UserManagementService(db)
        
        # 检查用户是否存在
        user = service.user_repo.get(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="用户不存在"
            )
        
        # 查询登录历史
        offset = (page - 1) * page_size
        login_history = service.login_history_repo.get_multi(
            skip=offset,
            limit=page_size,
            filters={"user_id": user_id},
            order_by="-login_time"
        )
        
        total = service.login_history_repo.count(filters={"user_id": user_id})
        
        return pagination_response(
            list_data=[{
                "id": record.id,
                "status": record.status,
                "ip_address": record.ip_address,
                "login_time": record.login_time.isoformat() if record.login_time else "",
                "logout_time": record.logout_time.isoformat() if record.logout_time else "",
                "session_duration": record.session_duration,
                "failure_reason": record.failure_reason,
                "is_suspicious": record.is_suspicious
            } for record in login_history],
            total=total,
            page=page,
            page_size=page_size
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取用户登录历史失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取用户登录历史失败"
        )


# =============================================================================
# 枚举值查询接口
# =============================================================================

@router.get("/enums/user-roles", response_model=dict, summary="获取用户角色枚举")
async def get_user_roles():
    """获取所有可用的用户角色"""
    return success_response(
        data={"roles": [{"value": role.value, "label": role.value} for role in UserRole]},
        message="用户角色获取成功"
    )


@router.get("/enums/user-statuses", response_model=dict, summary="获取用户状态枚举")
async def get_user_statuses():
    """获取所有可用的用户状态"""
    return success_response(
        data={"statuses": [{"value": status.value, "label": status.value} for status in UserStatus]},
        message="用户状态获取成功"
    )


@router.get("/enums/departments", response_model=dict, summary="获取部门枚举")
async def get_departments():
    """获取所有可用的部门"""
    return success_response(
        data={"departments": [{"value": dept.value, "label": dept.value} for dept in Department]},
        message="部门列表获取成功"
    )


@router.get("/enums/operation-types", response_model=dict, summary="获取操作类型枚举")
async def get_operation_types():
    """获取所有可用的操作类型"""
    return success_response(
        data={"operation_types": [{"value": op.value, "label": op.value} for op in OperationType]},
        message="操作类型获取成功"
    )