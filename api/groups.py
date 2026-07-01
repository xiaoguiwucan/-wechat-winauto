"""
聊天配置管理API路由
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, Path, Body
from sqlalchemy.orm import Session
from database.base import get_db
from core.dependencies import (
    get_current_user, require_admin,
    require_read_permission, require_write_permission, require_delete_permission
)
from services.groups_service import GroupsService
from models.group import Group
from schemas.groups import (
    # 群组相关
    GroupCreate, GroupUpdate, GroupInDB, GroupSearchRequest, GroupSearchResponse,
    GroupStatistics, GroupAnalytics, GroupConfigUpdate, GroupConfigTemplate,
    # 成员相关
    GroupMemberCreate, GroupMemberUpdate, GroupMemberInDB,
    # 规则相关
    GroupRuleCreate, GroupRuleUpdate, GroupRuleInDB,
    # 策略相关
    GroupStrategyCreate, GroupStrategyUpdate, GroupStrategyInDB,
    # 批量操作
    GroupBatchOperation, GroupBatchResult,
    # 导入导出
    GroupExportRequest, GroupImportRequest
)
from schemas.auth import UserInDB
from utils.response import success_response, error_response, pagination_response, PaginationResponse
from utils.group_manager import RuleExecutionContext
from config.logging import get_logger

router = APIRouter()
logger = get_logger(__name__)


def convert_group_to_response(group: Group) -> GroupInDB:
    """将Group对象转换为GroupInDB响应格式"""
    group_dict = group.__dict__.copy()
    
    # 设置owner_name，如果为空则使用owner_id
    if not group_dict.get('owner_name'):
        group_dict['owner_name'] = group_dict.get('owner_id')
    
    # 确保last_active_time字段存在
    if not group_dict.get('last_active_time'):
        group_dict['last_active_time'] = group_dict.get('last_activity_time')
    
    # 移除SQLAlchemy特有的属性
    group_dict.pop('_sa_instance_state', None)
    
    # 确保枚举类型被正确序列化
    if 'group_type' in group_dict and hasattr(group_dict['group_type'], 'value'):
        group_dict['group_type'] = group_dict['group_type'].value
    if 'status' in group_dict and hasattr(group_dict['status'], 'value'):
        group_dict['status'] = group_dict['status'].value
    
    return GroupInDB(**group_dict)


def convert_rule_to_response(rule) -> GroupRuleInDB:
    """将GroupRule对象转换为GroupRuleInDB响应格式，处理枚举序列化"""
    rule_dict = rule.__dict__.copy()
    
    # 移除SQLAlchemy特有的属性
    rule_dict.pop('_sa_instance_state', None)
    
    # 确保枚举类型被正确序列化
    enum_fields = ['rule_type', 'trigger_type', 'action']
    for field in enum_fields:
        if field in rule_dict and hasattr(rule_dict[field], 'value'):
            rule_dict[field] = rule_dict[field].value
    
    return GroupRuleInDB(**rule_dict)


# ===================== 聊天配置管理接口 =====================

@router.post("/", response_model=dict, summary="创建群组")
async def create_group(
    group_data: GroupCreate,
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """创建新群组"""
    try:
        service = GroupsService(db)
        group = service.create_group(group_data, current_user.id)
        return success_response(data=GroupInDB.from_orm(group))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"创建群组失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建群组失败"
        )

@router.get("/", summary="获取群组列表")
async def get_groups(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    keyword: Optional[str] = Query(None, description="关键词搜索"),
    group_type: Optional[str] = Query(None, description="群组类型"),
    group_status: Optional[str] = Query(None, description="群组状态"),
    category: Optional[str] = Query(None, description="群组分类"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """获取群组列表"""
    # 记录函数开始和参数
    logger.info(f"开始获取群组列表 - 用户ID: {current_user.id}, 用户名: {current_user.username}")
    logger.debug(f"查询参数 - page: {page}, page_size: {page_size}, keyword: {keyword}, "
                f"group_type: {group_type}, group_status: {group_status}, category: {category}")
    
    try:
        # 记录服务初始化
        logger.debug("初始化GroupsService")
        service = GroupsService(db)
        logger.debug("GroupsService初始化成功")
        
        # 计算skip值
        skip = (page - 1) * page_size
        logger.debug(f"计算分页参数 - skip: {skip}, page: {page}, page_size: {page_size}")
        
        # 构建搜索请求
        logger.debug("构建搜索请求对象")
        search_request = GroupSearchRequest(
            keyword=keyword,
            group_type=group_type,
            status=group_status,
            category=category
        )
        logger.debug(f"搜索请求构建完成: {search_request}")
        
        # 执行搜索
        logger.debug(f"开始执行群组搜索 - skip: {skip}, page_size: {page_size}")
        groups, total = service.search_groups(search_request, skip, page_size)
        logger.info(f"群组搜索完成 - 找到 {len(groups)} 个群组，总数: {total}")
        
        # 转换为响应格式
        logger.debug("开始转换群组数据格式")
        groups_data = [convert_group_to_response(group) for group in groups]
        logger.debug(f"数据格式转换完成，共转换 {len(groups_data)} 个群组")
        
        # 构建分页响应
        logger.debug("构建分页响应")
        response = pagination_response(
            list_data=groups_data,
            page=page,
            page_size=page_size,
            total=total
        )
        logger.info(f"群组列表获取成功 - 返回 {len(groups_data)} 个群组，总页数: {(total + page_size - 1) // page_size}")
        
        return response
        
    except ValueError as e:
        logger.error(f"获取群组列表参数错误: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"参数错误: {str(e)}"
        )
    except Exception as e:
        logger.error(f"获取群组列表失败 - 错误类型: {type(e).__name__}, 错误信息: {str(e)}")
        logger.exception("获取群组列表详细错误信息:")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组列表失败"
        )

@router.post("/search", response_model=dict, summary="搜索群组")
async def search_groups(
    search_request: GroupSearchRequest,
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """高级搜索群组"""
    try:
        service = GroupsService(db)
        
        # 计算skip值
        skip = (page - 1) * page_size
        
        groups, total = service.search_groups(search_request, skip, page_size)
        groups_data = [GroupInDB.from_orm(group) for group in groups]
        
        return success_response(data=GroupSearchResponse(
            groups=groups_data,
            total=total,
            page=page,
            size=page_size,
            has_next=(skip + page_size) < total
        ))
    except Exception as e:
        logger.error(f"搜索群组失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="搜索群组失败"
        )

@router.get("/{group_id}", response_model=dict, summary="获取群组详情")
async def get_group(
    group_id: int = Path(..., description="聊天配置ID"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """获取指定群组的详细信息"""
    try:
        service = GroupsService(db)
        group = service.get_group(group_id)
        
        if not group:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="群组不存在"
            )
        
        return success_response(data=convert_group_to_response(group))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取群组详情失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组详情失败"
        )

@router.put("/{group_id}", response_model=dict, summary="更新群组")
async def update_group(
    group_id: int = Path(..., description="聊天配置ID"),
    group_data: GroupUpdate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """更新群组信息"""
    try:
        service = GroupsService(db)
        group = service.update_group(group_id, group_data, current_user.id)
        return success_response(data=GroupInDB.from_orm(group))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"更新群组失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群组失败"
        )

@router.delete("/{group_id}", summary="删除群组")
async def delete_group(
    group_id: int = Path(..., description="聊天配置ID"),
    current_user: UserInDB = Depends(require_delete_permission),
    db: Session = Depends(get_db)
):
    """删除群组"""
    try:
        service = GroupsService(db)
        success = service.delete_group(group_id, current_user.id)
        
        if success:
            return success_response(message="删除群组成功")
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="删除群组失败"
            )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"删除群组失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除群组失败"
        )

@router.get("/{group_id}/statistics", response_model=dict, summary="获取群组统计")
async def get_group_statistics(
    group_id: int = Path(..., description="聊天配置ID"),
    days: int = Query(30, ge=1, le=365, description="统计天数"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """获取群组统计数据"""
    try:
        service = GroupsService(db)
        stats = service.get_group_statistics(group_id, days)
        return success_response(data=stats)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"获取群组统计失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组统计失败"
        )

# ===================== 群组成员管理接口 =====================

@router.post("/{group_id}/members", response_model=dict, summary="添加群组成员")
async def add_group_member(
    group_id: int = Path(..., description="聊天配置ID"),
    member_data: GroupMemberCreate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """添加群组成员"""
    try:
        service = GroupsService(db)
        member = service.add_member(group_id, member_data, current_user.id)
        return success_response(data=GroupMemberInDB.from_orm(member))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"添加群组成员失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="添加群组成员失败"
        )

@router.get("/{group_id}/members", response_model=dict, summary="获取群组成员列表")
async def get_group_members(
    group_id: int = Path(..., description="聊天配置ID"),
    role: Optional[str] = Query(None, description="角色过滤"),
    is_active: Optional[str] = Query(None, description="活跃状态过滤"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """获取群组成员列表"""
    try:
        service = GroupsService(db)
        
        # 处理活跃状态过滤
        processed_is_active = None
        if is_active is not None and is_active.strip():
            if is_active.strip().lower() in ['true', '1', 'yes', 'on']:
                processed_is_active = True
            elif is_active.strip().lower() in ['false', '0', 'no', 'off']:
                processed_is_active = False
        
        members = service.get_group_members(group_id, role, processed_is_active)
        members_data = [GroupMemberInDB.from_orm(member) for member in members]
        return success_response(data=members_data)
    except Exception as e:
        logger.error(f"获取群组成员列表失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组成员列表失败"
        )

@router.put("/{group_id}/members/{member_id}", response_model=dict, summary="更新群组成员")
async def update_group_member(
    group_id: int = Path(..., description="聊天配置ID"),
    member_id: str = Path(..., description="成员ID"),
    member_data: GroupMemberUpdate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """更新群组成员信息"""
    try:
        service = GroupsService(db)
        member = service.update_member(group_id, member_id, member_data, current_user.id)
        return success_response(data=GroupMemberInDB.from_orm(member))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"更新群组成员失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群组成员失败"
        )

@router.delete("/{group_id}/members/{member_id}", summary="移除群组成员")
async def remove_group_member(
    group_id: int = Path(..., description="聊天配置ID"),
    member_id: str = Path(..., description="成员ID"),
    current_user: UserInDB = Depends(require_delete_permission),
    db: Session = Depends(get_db)
):
    """移除群组成员"""
    try:
        service = GroupsService(db)
        success = service.remove_member(group_id, member_id, current_user.id)
        
        if success:
            return success_response(message="移除群组成员成功")
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="移除群组成员失败"
            )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"移除群组成员失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="移除群组成员失败"
        )

@router.get("/{group_id}/members/{member_id}/activity", summary="分析成员活跃度")
async def analyze_member_activity(
    group_id: int = Path(..., description="聊天配置ID"),
    member_id: str = Path(..., description="成员ID"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """分析群组成员活跃度"""
    try:
        service = GroupsService(db)
        analysis = service.analyze_member_activity(group_id, member_id)
        return success_response(data=analysis)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"分析成员活跃度失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="分析成员活跃度失败"
        )

# ===================== 群组规则管理接口 =====================

@router.post("/{group_id}/rules", response_model=dict, summary="创建群组规则")
async def create_group_rule(
    group_id: int = Path(..., description="聊天配置ID"),
    rule_data: GroupRuleCreate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """创建群组规则"""
    try:
        service = GroupsService(db)
        rule = service.create_rule(group_id, rule_data, current_user.id)
        return success_response(data=convert_rule_to_response(rule))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"创建群组规则失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建群组规则失败"
        )

@router.get("/{group_id}/rules", response_model=dict, summary="获取群组规则列表")
async def get_group_rules(
    group_id: int = Path(..., description="聊天配置ID"),
    is_enabled: Optional[str] = Query(None, description="启用状态过滤"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """获取群组规则列表"""
    try:
        service = GroupsService(db)
        
        # 处理启用状态过滤
        processed_is_enabled = None
        if is_enabled is not None and is_enabled.strip():
            if is_enabled.strip().lower() in ['true', '1', 'yes', 'on']:
                processed_is_enabled = True
            elif is_enabled.strip().lower() in ['false', '0', 'no', 'off']:
                processed_is_enabled = False
        
        rules = service.get_group_rules(group_id, processed_is_enabled)
        rules_data = [convert_rule_to_response(rule) for rule in rules]
        return success_response(data=rules_data)
    except Exception as e:
        logger.error(f"获取群组规则列表失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取群组规则列表失败"
        )

@router.put("/rules/{rule_id}", response_model=dict, summary="更新群组规则")
async def update_group_rule(
    rule_id: int = Path(..., description="规则ID"),
    rule_data: GroupRuleUpdate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """更新群组规则"""
    try:
        service = GroupsService(db)
        rule = service.update_rule(rule_id, rule_data, current_user.id)
        return success_response(data=convert_rule_to_response(rule))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"更新群组规则失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群组规则失败"
        )

@router.delete("/rules/{rule_id}", summary="删除群组规则")
async def delete_group_rule(
    rule_id: int = Path(..., description="规则ID"),
    current_user: UserInDB = Depends(require_delete_permission),
    db: Session = Depends(get_db)
):
    """删除群组规则"""
    try:
        service = GroupsService(db)
        success = service.delete_rule(rule_id, current_user.id)
        
        if success:
            return success_response(message="删除群组规则成功")
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="删除群组规则失败"
            )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"删除群组规则失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除群组规则失败"
        )

@router.post("/{group_id}/rules/test", summary="测试群组规则")
async def test_group_rules(
    group_id: int = Path(..., description="聊天配置ID"),
    test_data: dict = Body(..., description="测试数据"),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """测试群组规则执行"""
    try:
        service = GroupsService(db)
        
        # 构建测试上下文
        context = RuleExecutionContext(
            group_id=group_id,
            member_id=test_data.get("member_id", "test_user"),
            message=test_data.get("message"),
            event_type=test_data.get("event_type"),
            metadata=test_data.get("metadata", {})
        )
        
        results = service.execute_rules(group_id, context)
        return success_response(data=results)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"测试群组规则失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="测试群组规则失败"
        )

# ===================== 群组策略管理接口 =====================

@router.post("/{group_id}/strategies", response_model=dict, summary="创建群组策略")
async def create_group_strategy(
    group_id: int = Path(..., description="聊天配置ID"),
    strategy_data: GroupStrategyCreate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """创建群组运营策略"""
    try:
        service = GroupsService(db)
        strategy = service.create_strategy(group_id, strategy_data, current_user.id)
        return success_response(data=GroupStrategyInDB.from_orm(strategy))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"创建群组策略失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建群组策略失败"
        )

@router.post("/strategies/{strategy_id}/execute", summary="执行群组策略")
async def execute_group_strategy(
    strategy_id: int = Path(..., description="策略ID"),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """手动执行群组策略"""
    try:
        service = GroupsService(db)
        result = service.execute_strategy(strategy_id)
        return success_response(data=result)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"执行群组策略失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="执行群组策略失败"
        )

# ===================== 群组配置管理接口 =====================

@router.put("/{group_id}/config", response_model=dict, summary="更新群组配置")
async def update_group_config(
    group_id: int = Path(..., description="聊天配置ID"),
    config_data: GroupConfigUpdate = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """更新群组配置"""
    try:
        service = GroupsService(db)
        group = service.update_group_config(group_id, config_data, current_user.id)
        return success_response(data=GroupInDB.from_orm(group))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"更新群组配置失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新群组配置失败"
        )

@router.get("/config/templates", response_model=dict, summary="获取配置模板")
async def get_config_templates(
    group_type: Optional[str] = Query(None, description="群组类型"),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """获取群组配置模板"""
    try:
        # 这里可以返回预定义的配置模板
        templates = [
            {
                "name": "标准微信群配置",
                "description": "适用于一般微信群的标准配置",
                "config": {
                    "welcome_message": "欢迎加入群聊！",
                    "auto_reply_enabled": True,
                    "work_time_start": "09:00",
                    "work_time_end": "18:00"
                },
                "applicable_types": ["wechat"],
                "is_default": True
            }
        ]
        
        if group_type:
            templates = [t for t in templates if group_type in t["applicable_types"]]
        
        return success_response(data=templates)
    except Exception as e:
        logger.error(f"获取配置模板失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取配置模板失败"
        )

# ===================== 批量操作接口 =====================

@router.post("/batch", response_model=dict, summary="批量操作群组")
async def batch_group_operation(
    operation: GroupBatchOperation = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """执行群组批量操作"""
    try:
        service = GroupsService(db)
        result = service.batch_operation(operation, current_user.id)
        return success_response(data=result)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"批量操作失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="批量操作失败"
        )

# ===================== 导入导出接口 =====================

@router.post("/export", summary="导出聊天配置数据")
async def export_groups(
    export_request: GroupExportRequest = Body(...),
    current_user: UserInDB = Depends(require_read_permission),
    db: Session = Depends(get_db)
):
    """导出聊天配置数据"""
    try:
        # 这里需要实现具体的导出逻辑
        return success_response(
            message="导出功能开发中...",
            data={"export_request": export_request.dict()}
        )
    except Exception as e:
        logger.error(f"导出聊天配置数据失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="导出聊天配置数据失败"
        )

@router.post("/import", summary="导入聊天配置数据")
async def import_groups(
    import_request: GroupImportRequest = Body(...),
    current_user: UserInDB = Depends(require_write_permission),
    db: Session = Depends(get_db)
):
    """导入聊天配置数据"""
    try:
        # 这里需要实现具体的导入逻辑
        return success_response(
            message="导入功能开发中...",
            data={"import_request": import_request.dict()}
        )
    except Exception as e:
        logger.error(f"导入聊天配置数据失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="导入聊天配置数据失败"
        )