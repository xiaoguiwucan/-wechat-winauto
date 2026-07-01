"""
聊天配置管理服务
实现聊天配置管理的核心业务逻辑
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func, desc, asc
from config.logging import get_logger
from models.group import Group
from models.groups import (
    GroupRule, GroupMember, GroupStrategy, GroupStatistics,
    GroupInvitation, GroupPermission, GroupAuditLog
)
from schemas.groups import (
    GroupCreate, GroupUpdate, GroupSearchRequest,
    GroupMemberCreate, GroupMemberUpdate,
    GroupRuleCreate, GroupRuleUpdate,
    GroupStrategyCreate, GroupStrategyUpdate,
    GroupConfigUpdate, GroupBatchOperation
)
from utils.group_manager import (
    group_rule_engine, group_member_analyzer, group_operation_strategy,
    group_config_manager, RuleExecutionContext
)
from database.repository import BaseRepository

logger = get_logger(__name__)


class GroupRepository(BaseRepository[Group]):
    """群组数据访问层"""
    
    def __init__(self, db: Session):
        super().__init__(Group, db)
    
    def get_by_platform_id(self, platform_group_id: str) -> Optional[Group]:
        """根据平台聊天配置ID获取群组"""
        return self.db.query(self.model).filter(self.model.platform_group_id == platform_group_id).first()
    
    def search_groups(self, search_request: GroupSearchRequest, skip: int = 0, limit: int = 100) -> Tuple[List[Group], int]:
        """搜索群组"""
        logger.info(f"GroupRepository开始搜索群组 - skip: {skip}, limit: {limit}")
        logger.debug(f"搜索请求详情: {search_request}")
        
        try:
            query = self.db.query(self.model)
            logger.debug("初始化查询对象")
            
            # 关键词搜索
            if search_request.keyword:
                keyword = f"%{search_request.keyword}%"
                query = query.filter(
                    or_(
                        self.model.name.ilike(keyword),
                        self.model.description.ilike(keyword)
                    )
                )
                logger.debug(f"添加关键词过滤: {search_request.keyword}")
            
            # 群组类型过滤
            if search_request.group_type:
                query = query.filter(self.model.group_type == search_request.group_type)
                logger.debug(f"添加聊天配置类型过滤: {search_request.group_type}")
            
            # 状态过滤
            if search_request.status:
                query = query.filter(self.model.status == search_request.status)
                logger.debug(f"添加状态过滤: {search_request.status}")
            
            # 分类过滤
            if search_request.category:
                query = query.filter(self.model.category == search_request.category)
                logger.debug(f"添加分类过滤: {search_request.category}")
            
            # 标签过滤
            if search_request.tags:
                for tag in search_request.tags:
                    query = query.filter(self.model.tags.contains([tag]))
                logger.debug(f"添加标签过滤: {search_request.tags}")
            
            # 群主过滤
            if search_request.owner_id:
                query = query.filter(self.model.owner_id == search_request.owner_id)
                logger.debug(f"添加群主过滤: {search_request.owner_id}")
            
            # 成员数量过滤
            if search_request.member_count_min is not None:
                query = query.filter(self.model.member_count >= search_request.member_count_min)
                logger.debug(f"添加最小成员数过滤: {search_request.member_count_min}")
            if search_request.member_count_max is not None:
                query = query.filter(self.model.member_count <= search_request.member_count_max)
                logger.debug(f"添加最大成员数过滤: {search_request.member_count_max}")
            
            # 创建时间过滤
            if search_request.created_after:
                query = query.filter(self.model.created_at >= search_request.created_after)
                logger.debug(f"添加创建时间起过滤: {search_request.created_after}")
            if search_request.created_before:
                query = query.filter(self.model.created_at <= search_request.created_before)
                logger.debug(f"添加创建时间止过滤: {search_request.created_before}")
            
            # 获取总数
            logger.debug("执行count查询获取总数")
            total = query.count()
            logger.info(f"查询总数: {total}")
            
            # 排序
            sort_column = getattr(self.model, search_request.sort_by, self.model.created_at)
            if search_request.sort_order == "asc":
                query = query.order_by(asc(sort_column))
            else:
                query = query.order_by(desc(sort_column))
            logger.debug(f"添加排序: {search_request.sort_by} {search_request.sort_order}")
            
            # 分页
            logger.debug(f"执行分页查询 - offset: {skip}, limit: {limit}")
            groups = query.offset(skip).limit(limit).all()
            logger.info(f"查询完成 - 返回 {len(groups)} 个群组")
            logger.debug(f"返回的聊天配置ID: {[g.id for g in groups]}")
            
            return groups, total
            
        except Exception as e:
            logger.error(f"GroupRepository搜索群组失败 - 错误类型: {type(e).__name__}, 错误信息: {str(e)}")
            logger.exception("GroupRepository搜索群组详细错误信息:")
            raise


class GroupRuleRepository(BaseRepository[GroupRule]):
    """群组规则数据访问层"""
    
    def __init__(self, db: Session):
        super().__init__(GroupRule, db)
    
    def get_by_group_id(self, group_id: int, is_enabled: Optional[bool] = None) -> List[GroupRule]:
        """获取群组规则"""
        query = self.db.query(self.model).filter(self.model.group_id == group_id)
        
        if is_enabled is not None:
            query = query.filter(self.model.is_enabled == is_enabled)
        
        return query.order_by(self.model.priority.desc()).all()


class GroupMemberRepository(BaseRepository[GroupMember]):
    """群组成员数据访问层"""
    
    def __init__(self, db: Session):
        super().__init__(GroupMember, db)
    
    def get_by_group_and_member(self, group_id: int, member_id: str) -> Optional[GroupMember]:
        """获取特定群组成员"""
        return self.db.query(self.model).filter(
            and_(self.model.group_id == group_id, self.model.member_id == member_id)
        ).first()
    
    def get_by_group_id(self, group_id: int, role: Optional[str] = None, 
                       is_active: Optional[bool] = None) -> List[GroupMember]:
        """获取群组成员列表"""
        query = self.db.query(self.model).filter(self.model.group_id == group_id)
        
        if role:
            query = query.filter(self.model.role == role)
        
        if is_active is not None:
            query = query.filter(self.model.is_active == is_active)
        
        return query.order_by(self.model.join_time.desc()).all()


class GroupStrategyRepository(BaseRepository[GroupStrategy]):
    """群组策略数据访问层"""
    
    def __init__(self, db: Session):
        super().__init__(GroupStrategy, db)
    
    def get_by_group_id(self, group_id: int, is_enabled: Optional[bool] = None) -> List[GroupStrategy]:
        """获取群组策略"""
        query = self.db.query(self.model).filter(self.model.group_id == group_id)
        
        if is_enabled is not None:
            query = query.filter(self.model.is_enabled == is_enabled)
        
        return query.all()


class GroupsService:
    """聊天配置管理服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.group_repo = GroupRepository(db)
        self.rule_repo = GroupRuleRepository(db)
        self.member_repo = GroupMemberRepository(db)
        self.strategy_repo = GroupStrategyRepository(db)
        self.logger = get_logger(f"{__name__}.GroupsService")
    
    # ===================== 聊天配置管理 =====================
    
    def create_group(self, group_data: GroupCreate, creator_id: str) -> Group:
        """创建群组"""
        try:
            # 检查平台聊天配置ID唯一性
            if group_data.platform_group_id:
                existing = self.group_repo.get_by_platform_id(group_data.platform_group_id)
                if existing:
                    raise ValueError(f"平台聊天配置ID已存在: {group_data.platform_group_id}")
            
            # 获取默认配置
            default_config = group_config_manager.get_default_config(group_data.group_type)
            
            # 合并初始配置
            if group_data.initial_config:
                config = group_config_manager.merge_configs(default_config, group_data.initial_config)
            else:
                config = default_config
            
            # 验证配置
            is_valid, errors = group_config_manager.validate_config(config)
            if not is_valid:
                raise ValueError(f"配置验证失败: {', '.join(errors)}")
            
            # 创建群组数据字典
            group_dict = {
                "name": group_data.name,
                "description": group_data.description,
                "group_type": group_data.group_type,
                "platform_group_id": group_data.platform_group_id,
                "category": group_data.category,
                "tags": group_data.tags or [],
                "max_members": group_data.max_members,
                "is_public": group_data.is_public,
                "owner_id": group_data.owner_id or creator_id,
                "created_by": creator_id,
                "config": config,
                "stats": {}
            }
            
            group = self.group_repo.create(group_dict)
            
            # 记录审计日志
            self._log_group_action(group.id, creator_id, "create_group", "success", {
                "group_name": group.name,
                "group_type": group.group_type
            })
            
            self.logger.info(f"创建群组成功: {group.name} (ID: {group.id})")
            return group
            
        except Exception as e:
            self.logger.error(f"创建群组失败: {e}")
            raise
    
    def update_group(self, group_id: int, group_data: GroupUpdate, updater_id: str) -> Group:
        """更新群组"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            # 更新字段
            update_data = group_data.dict(exclude_unset=True)
            
            # 特殊处理config字段
            if "config" in update_data:
                config_data = update_data.pop("config")
                current_config = group.config or {}
                
                # 合并配置
                new_config = group_config_manager.merge_configs(current_config, config_data)
                
                # 验证配置
                is_valid, errors = group_config_manager.validate_config(new_config)
                if not is_valid:
                    raise ValueError(f"配置验证失败: {', '.join(errors)}")
                
                # 将合并后的配置添加到更新数据中
                update_data["config"] = new_config
            
            group = self.group_repo.update(group, update_data)
            
            # 记录审计日志
            self._log_group_action(group.id, updater_id, "update_group", "success", update_data)
            
            self.logger.info(f"更新群组成功: {group.name} (ID: {group.id})")
            return group
            
        except Exception as e:
            self.logger.error(f"更新群组失败: {e}")
            raise
    
    def delete_group(self, group_id: int, deleter_id: str) -> bool:
        """删除群组"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            group_name = group.name
            
            # 删除群组（会级联删除相关数据）
            self.group_repo.delete(group_id)
            
            # 记录审计日志
            self._log_group_action(group_id, deleter_id, "delete_group", "success", {
                "group_name": group_name
            })
            
            self.logger.info(f"删除群组成功: {group_name} (ID: {group_id})")
            return True
            
        except Exception as e:
            self.logger.error(f"删除群组失败: {e}")
            raise
    
    def get_group(self, group_id: int) -> Optional[Group]:
        """获取群组详情"""
        return self.group_repo.get(group_id)
    
    def search_groups(self, search_request: GroupSearchRequest, skip: int = 0, limit: int = 100) -> Tuple[List[Group], int]:
        """搜索群组"""
        self.logger.info(f"开始搜索群组 - skip: {skip}, limit: {limit}")
        self.logger.debug(f"搜索请求参数: {search_request}")
        
        try:
            # 调用repository执行搜索
            self.logger.debug("调用GroupRepository.search_groups")
            groups, total = self.group_repo.search_groups(search_request, skip, limit)
            
            self.logger.info(f"群组搜索完成 - 找到 {len(groups)} 个群组，总数: {total}")
            self.logger.debug(f"搜索结果详情 - 聊天配置ID列表: {[g.id for g in groups]}")
            
            return groups, total
            
        except Exception as e:
            self.logger.error(f"搜索群组失败 - 错误类型: {type(e).__name__}, 错误信息: {str(e)}")
            self.logger.exception("搜索群组详细错误信息:")
            raise
    
    def get_group_statistics(self, group_id: int, days: int = 30) -> Dict[str, Any]:
        """获取群组统计数据"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            # 获取成员统计
            members = self.member_repo.get_by_group_id(group_id)
            active_members = [m for m in members if m.is_active]
            
            # 获取规则统计
            rules = self.rule_repo.get_by_group_id(group_id)
            enabled_rules = [r for r in rules if r.is_enabled]
            
            # 获取策略统计
            strategies = self.strategy_repo.get_by_group_id(group_id)
            enabled_strategies = [s for s in strategies if s.is_enabled]
            
            # 计算活跃度指标
            recent_activity = self._calculate_recent_activity(group_id, days)
            
            return {
                "group_id": group_id,
                "member_count": len(members),
                "active_member_count": len(active_members),
                "rule_count": len(rules),
                "enabled_rule_count": len(enabled_rules),
                "strategy_count": len(strategies),
                "enabled_strategy_count": len(enabled_strategies),
                "recent_activity": recent_activity,
                "last_updated": datetime.now()
            }
            
        except Exception as e:
            self.logger.error(f"获取群组统计失败: {e}")
            raise
    
    # ===================== 群组成员管理 =====================
    
    def add_member(self, group_id: int, member_data: GroupMemberCreate, operator_id: str) -> GroupMember:
        """添加群组成员"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            # 检查成员是否已存在
            existing = self.member_repo.get_by_group_and_member(group_id, member_data.member_id)
            if existing:
                raise ValueError(f"成员已存在: {member_data.member_id}")
            
            # 检查群组成员限制
            if group.max_members:
                current_count = len(self.member_repo.get_by_group_id(group_id, is_active=True))
                if current_count >= group.max_members:
                    raise ValueError(f"群组成员已达上限: {group.max_members}")
            
            # 创建成员数据字典
            member_dict = {
                "group_id": group_id,
                "member_id": member_data.member_id,
                "member_name": member_data.member_name,
                "nickname": member_data.nickname,
                "role": member_data.role,
                "join_source": member_data.join_source,
                "invitation_code": member_data.invitation_code,
                "join_time": datetime.now()
            }
            
            member = self.member_repo.create(member_dict)
            
            # 更新群组成员数量
            member_count = len(self.member_repo.get_by_group_id(group_id, is_active=True))
            self.group_repo.update(group, {"member_count": member_count})
            
            # 记录审计日志
            self._log_group_action(group_id, operator_id, "add_member", "success", {
                "member_id": member_data.member_id,
                "role": member_data.role
            })
            
            self.logger.info(f"添加群组成员成功: {member_data.member_id} -> 群组 {group_id}")
            return member
            
        except Exception as e:
            self.logger.error(f"添加群组成员失败: {e}")
            raise
    
    def update_member(self, group_id: int, member_id: str, member_data: GroupMemberUpdate, operator_id: str) -> GroupMember:
        """更新群组成员"""
        try:
            member = self.member_repo.get_by_group_and_member(group_id, member_id)
            if not member:
                raise ValueError(f"成员不存在: {member_id}")
            
            # 更新字段
            update_data = member_data.dict(exclude_unset=True)
            
            member = self.member_repo.update(member, update_data)
            
            # 记录审计日志
            self._log_group_action(group_id, operator_id, "update_member", "success", {
                "member_id": member_id,
                "updates": update_data
            })
            
            self.logger.info(f"更新群组成员成功: {member_id} in 群组 {group_id}")
            return member
            
        except Exception as e:
            self.logger.error(f"更新群组成员失败: {e}")
            raise
    
    def remove_member(self, group_id: int, member_id: str, operator_id: str) -> bool:
        """移除群组成员"""
        try:
            member = self.member_repo.get_by_group_and_member(group_id, member_id)
            if not member:
                raise ValueError(f"成员不存在: {member_id}")
            
            # 删除成员
            self.member_repo.delete(member.id)
            
            # 更新群组成员数量
            group = self.group_repo.get(group_id)
            if group:
                member_count = len(self.member_repo.get_by_group_id(group_id, is_active=True))
                self.group_repo.update(group, {"member_count": member_count})
            
            # 记录审计日志
            self._log_group_action(group_id, operator_id, "remove_member", "success", {
                "member_id": member_id
            })
            
            self.logger.info(f"移除群组成员成功: {member_id} from 群组 {group_id}")
            return True
            
        except Exception as e:
            self.logger.error(f"移除群组成员失败: {e}")
            raise
    
    def get_group_members(self, group_id: int, role: Optional[str] = None, is_active: Optional[bool] = None) -> List[GroupMember]:
        """获取群组成员列表"""
        return self.member_repo.get_by_group_id(group_id, role, is_active)
    
    def analyze_member_activity(self, group_id: int, member_id: str) -> Dict[str, Any]:
        """分析成员活跃度"""
        try:
            member = self.member_repo.get_by_group_and_member(group_id, member_id)
            if not member:
                raise ValueError(f"成员不存在: {member_id}")
            
            # 构建成员数据用于分析
            member_data = {
                "member_id": member.member_id,
                "member_name": member.member_name,
                "join_time": member.join_time,
                "message_count": member.message_count,
                "last_active_time": member.last_active_time,
                "role": member.role,
                "messages": [],  # 这里需要从消息记录中获取
                "stats": member.stats or {}
            }
            
            # 使用分析器分析活跃度
            analysis = group_member_analyzer.analyze_member_activity(member_data)
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"分析成员活跃度失败: {e}")
            raise
    
    # ===================== 群组规则管理 =====================
    
    def create_rule(self, group_id: int, rule_data: GroupRuleCreate, creator_id: str) -> GroupRule:
        """创建群组规则"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            rule_dict = {
                "group_id": group_id,
                "name": rule_data.name,
                "rule_type": rule_data.rule_type,
                "description": rule_data.description,
                "trigger_type": rule_data.trigger_type,
                "trigger_config": rule_data.trigger_config,
                "action": rule_data.action,
                "action_config": rule_data.action_config,
                "priority": rule_data.priority,
                "is_enabled": rule_data.is_enabled,
                "created_by": creator_id
            }
            
            rule = self.rule_repo.create(rule_dict)
            
            # 记录审计日志
            self._log_group_action(group_id, creator_id, "create_rule", "success", {
                "rule_name": rule_data.name,
                "rule_type": rule_data.rule_type
            })
            
            self.logger.info(f"创建群组规则成功: {rule_data.name} for 群组 {group_id}")
            return rule
            
        except Exception as e:
            self.logger.error(f"创建群组规则失败: {e}")
            raise
    
    def update_rule(self, rule_id: int, rule_data: GroupRuleUpdate, updater_id: str) -> GroupRule:
        """更新群组规则"""
        try:
            rule = self.rule_repo.get(rule_id)
            if not rule:
                raise ValueError(f"规则不存在: {rule_id}")
            
            # 更新字段
            update_data = rule_data.dict(exclude_unset=True)
            
            rule = self.rule_repo.update(rule, update_data)
            
            # 记录审计日志
            self._log_group_action(rule.group_id, updater_id, "update_rule", "success", {
                "rule_id": rule_id,
                "updates": update_data
            })
            
            self.logger.info(f"更新群组规则成功: {rule.name} (ID: {rule_id})")
            return rule
            
        except Exception as e:
            self.logger.error(f"更新群组规则失败: {e}")
            raise
    
    def delete_rule(self, rule_id: int, deleter_id: str) -> bool:
        """删除群组规则"""
        try:
            rule = self.rule_repo.get(rule_id)
            if not rule:
                raise ValueError(f"规则不存在: {rule_id}")
            
            rule_name = rule.name
            group_id = rule.group_id
            
            self.rule_repo.delete(rule_id)
            
            # 记录审计日志
            self._log_group_action(group_id, deleter_id, "delete_rule", "success", {
                "rule_id": rule_id,
                "rule_name": rule_name
            })
            
            self.logger.info(f"删除群组规则成功: {rule_name} (ID: {rule_id})")
            return True
            
        except Exception as e:
            self.logger.error(f"删除群组规则失败: {e}")
            raise
    
    def get_group_rules(self, group_id: int, is_enabled: Optional[bool] = None) -> List[GroupRule]:
        """获取群组规则列表"""
        return self.rule_repo.get_by_group_id(group_id, is_enabled)
    
    def execute_rules(self, group_id: int, context: RuleExecutionContext) -> List[Dict[str, Any]]:
        """执行群组规则"""
        try:
            rules = self.rule_repo.get_by_group_id(group_id, is_enabled=True)
            results = []
            
            for rule in rules:
                try:
                    # 将数据库模型转换为字典
                    rule_dict = {
                        "id": rule.id,
                        "name": rule.name,
                        "rule_type": rule.rule_type,
                        "trigger_type": rule.trigger_type,
                        "trigger_config": rule.trigger_config or {},
                        "action": rule.action,
                        "action_config": rule.action_config or {},
                        "priority": rule.priority
                    }
                    
                    # 评估触发器
                    if group_rule_engine.evaluate_trigger(rule_dict, context):
                        # 执行动作
                        action_result = group_rule_engine.execute_action(rule_dict, context)
                        
                        # 更新执行统计
                        self.rule_repo.update(rule, {
                            "execution_count": rule.execution_count + 1,
                            "last_execution_time": datetime.now()
                        })
                        
                        results.append({
                            "rule_id": rule.id,
                            "rule_name": rule.name,
                            "matched": True,
                            "action_result": action_result
                        })
                        
                        # 如果动作成功，记录日志
                        if action_result.get("success"):
                            self._log_group_action(group_id, context.member_id, "rule_executed", "success", {
                                "rule_id": rule.id,
                                "rule_name": rule.name,
                                "action": rule.action
                            })
                    
                except Exception as e:
                    self.logger.error(f"执行规则失败: {rule.name}, {e}")
                    results.append({
                        "rule_id": rule.id,
                        "rule_name": rule.name,
                        "matched": False,
                        "error": str(e)
                    })
            
            return results
            
        except Exception as e:
            self.logger.error(f"执行群组规则失败: {e}")
            raise
    
    # ===================== 群组策略管理 =====================
    
    def create_strategy(self, group_id: int, strategy_data: GroupStrategyCreate, creator_id: str) -> GroupStrategy:
        """创建群组策略"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            strategy_dict = {
                "group_id": group_id,
                "name": strategy_data.name,
                "strategy_type": strategy_data.strategy_type,
                "description": strategy_data.description,
                "config": strategy_data.config,
                "schedule_config": strategy_data.schedule_config,
                "is_enabled": strategy_data.is_enabled,
                "created_by": creator_id
            }
            
            strategy = self.strategy_repo.create(strategy_dict)
            
            # 记录审计日志
            self._log_group_action(group_id, creator_id, "create_strategy", "success", {
                "strategy_name": strategy_data.name,
                "strategy_type": strategy_data.strategy_type
            })
            
            self.logger.info(f"创建群组策略成功: {strategy_data.name} for 群组 {group_id}")
            return strategy
            
        except Exception as e:
            self.logger.error(f"创建群组策略失败: {e}")
            raise
    
    def execute_strategy(self, strategy_id: int) -> Dict[str, Any]:
        """执行群组策略"""
        try:
            strategy = self.strategy_repo.get(strategy_id)
            if not strategy:
                raise ValueError(f"策略不存在: {strategy_id}")
            
            if not strategy.is_enabled:
                raise ValueError(f"策略未启用: {strategy_id}")
            
            # 执行策略
            config = strategy.config or {}
            
            if strategy.strategy_type == "engagement":
                result = group_operation_strategy.execute_engagement_strategy(strategy.group_id, config)
            elif strategy.strategy_type == "content_promotion":
                result = group_operation_strategy.execute_content_promotion_strategy(strategy.group_id, config)
            else:
                result = {"success": False, "error": f"未支持的策略类型: {strategy.strategy_type}"}
            
            # 更新执行统计
            update_data = {
                "execution_count": strategy.execution_count + 1,
                "last_execution_time": datetime.now()
            }
            
            # 如果有调度配置，计算下次执行时间
            if strategy.schedule_config:
                update_data["next_execution_time"] = self._calculate_next_execution_time(strategy.schedule_config)
            
            self.strategy_repo.update(strategy, update_data)
            
            # 记录审计日志
            self._log_group_action(strategy.group_id, "system", "strategy_executed", 
                                 "success" if result.get("success") else "error", {
                "strategy_id": strategy_id,
                "strategy_name": strategy.name,
                "result": result
            })
            
            return result
            
        except Exception as e:
            self.logger.error(f"执行群组策略失败: {e}")
            raise
    
    # ===================== 群组配置管理 =====================
    
    def update_group_config(self, group_id: int, config_data: GroupConfigUpdate, updater_id: str) -> Group:
        """更新群组配置"""
        try:
            group = self.group_repo.get(group_id)
            if not group:
                raise ValueError(f"群组不存在: {group_id}")
            
            # 获取当前配置
            current_config = group.config or {}
            
            # 构建更新配置
            update_config = config_data.dict(exclude_unset=True)
            if update_config.get("custom_config"):
                update_config.update(update_config.pop("custom_config"))
            
            # 合并配置
            new_config = group_config_manager.merge_configs(current_config, update_config)
            
            # 验证配置
            is_valid, errors = group_config_manager.validate_config(new_config)
            if not is_valid:
                raise ValueError(f"配置验证失败: {', '.join(errors)}")
            
            # 更新群组配置
            group = self.group_repo.update(group, {"config": new_config})
            
            # 记录审计日志
            self._log_group_action(group_id, updater_id, "update_config", "success", {
                "config_updates": update_config
            })
            
            self.logger.info(f"更新群组配置成功: 群组 {group_id}")
            return group
            
        except Exception as e:
            self.logger.error(f"更新群组配置失败: {e}")
            raise
    
    # ===================== 批量操作 =====================
    
    def batch_operation(self, operation: GroupBatchOperation, operator_id: str) -> Dict[str, Any]:
        """执行批量操作"""
        try:
            results = []
            success_count = 0
            failed_count = 0
            errors = []
            
            for group_id in operation.group_ids:
                try:
                    if operation.operation == "activate":
                        group = self.group_repo.get(group_id)
                        if group:
                            self.group_repo.update(group, {"status": "active"})
                            results.append({"group_id": group_id, "status": "success"})
                            success_count += 1
                        else:
                            results.append({"group_id": group_id, "status": "failed", "error": "群组不存在"})
                            failed_count += 1
                    
                    elif operation.operation == "deactivate":
                        group = self.group_repo.get(group_id)
                        if group:
                            self.group_repo.update(group, {"status": "inactive"})
                            results.append({"group_id": group_id, "status": "success"})
                            success_count += 1
                        else:
                            results.append({"group_id": group_id, "status": "failed", "error": "群组不存在"})
                            failed_count += 1
                    
                    else:
                        results.append({"group_id": group_id, "status": "failed", "error": f"未知操作: {operation.operation}"})
                        failed_count += 1
                        
                except Exception as e:
                    results.append({"group_id": group_id, "status": "failed", "error": str(e)})
                    failed_count += 1
                    errors.append(f"群组 {group_id}: {str(e)}")
            
            # 记录批量操作日志
            self._log_group_action(0, operator_id, f"batch_{operation.operation}", "completed", {
                "operation": operation.operation,
                "total_groups": len(operation.group_ids),
                "success_count": success_count,
                "failed_count": failed_count
            })
            
            return {
                "success_count": success_count,
                "failed_count": failed_count,
                "results": results,
                "errors": errors
            }
            
        except Exception as e:
            self.logger.error(f"批量操作失败: {e}")
            raise
    
    # ===================== 私有方法 =====================
    
    def _log_group_action(self, group_id: int, user_id: str, action: str, result: str, details: Dict[str, Any]):
        """记录群组操作审计日志"""
        try:
            log = GroupAuditLog(
                group_id=group_id,
                user_id=user_id,
                action=action,
                result=result,
                details=details
            )
            
            self.db.add(log)
            self.db.commit()
            
        except Exception as e:
            self.logger.error(f"记录审计日志失败: {e}")
    
    def _calculate_recent_activity(self, group_id: int, days: int) -> Dict[str, Any]:
        """计算最近活动指标"""
        # 这里需要实现具体的活动统计逻辑
        # 暂时返回模拟数据
        return {
            "active_days": days,
            "message_count": 0,
            "member_joins": 0,
            "member_leaves": 0,
            "rule_executions": 0,
            "strategy_executions": 0
        }
    
    def _calculate_next_execution_time(self, schedule_config: Dict[str, Any]) -> Optional[datetime]:
        """计算下次执行时间"""
        # 这里需要实现调度逻辑
        # 暂时返回一小时后
        return datetime.now() + timedelta(hours=1)