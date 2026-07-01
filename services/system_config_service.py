"""
系统配置服务

提供系统配置管理的业务逻辑处理。
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, or_

from models.system_config import SystemConfig, ConfigHistory, MaintenanceRecord
from schemas.system_config import *
from utils.config_manager import ConfigManager, ConfigTemplateManager
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class SystemConfigService:
    """系统配置服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.config_manager = ConfigManager(db)
        self.template_manager = ConfigTemplateManager()
    
    def get_config(self, key: str, default: Any = None) -> Any:
        """获取配置值"""
        try:
            return self.config_manager.get_config(key, default)
        except Exception as e:
            logger.error(f"获取配置失败 {key}: {e}")
            return default
    
    def set_config(self, key: str, value: Any, user_id: int, 
                   reason: Optional[str] = None) -> bool:
        """设置配置值"""
        try:
            return self.config_manager.set_config(key, value, user_id, reason)
        except Exception as e:
            logger.error(f"设置配置失败 {key}: {e}")
            return False
    
    def create_config(self, config_data: ConfigCreate, user_id: int) -> Optional[ConfigInDB]:
        """创建配置"""
        try:
            # 检查配置是否已存在
            existing = self.db.query(SystemConfig).filter(
                SystemConfig.key == config_data.key
            ).first()
            
            if existing:
                raise ValueError(f"配置已存在: {config_data.key}")
            
            # 验证配置值
            validation_result = self.config_manager._validate_config_value(
                type('MockConfig', (), {
                    'type': config_data.type.value,
                    'validation_rules': config_data.validation_rules,
                    'is_required': config_data.is_required
                })(),
                config_data.value
            )
            
            if not validation_result[0]:
                raise ValueError(f"配置值验证失败: {', '.join(validation_result[1])}")
            
            # 创建配置
            db_config = SystemConfig(
                key=config_data.key,
                value=config_data.value,
                type=config_data.type.value,
                category=config_data.category.value,
                title=config_data.title,
                description=config_data.description,
                default_value=config_data.default_value,
                validation_rules=config_data.validation_rules,
                is_required=config_data.is_required,
                is_sensitive=config_data.is_sensitive,
                created_by=user_id
            )
            
            self.db.add(db_config)
            self.db.commit()
            self.db.refresh(db_config)
            
            # 记录历史
            self._record_config_change(
                db_config, 
                None,  # 创建时没有旧值
                config_data.value, 
                user_id, 
                "创建配置"
            )
            
            logger.info(f"配置创建成功: {config_data.key}")
            return ConfigInDB.model_validate(db_config.to_dict())
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建配置失败: {e}")
            raise
    
    def update_config(self, config_id: int, config_data: ConfigUpdate, 
                     user_id: int) -> Optional[ConfigInDB]:
        """更新配置"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.id == config_id
            ).first()
            
            if not config:
                return None
            
            # 保存旧值
            old_value = config.value
            
            # 更新字段
            update_data = config_data.model_dump(exclude_unset=True)
            
            for field, value in update_data.items():
                if hasattr(config, field):
                    setattr(config, field, value)
            
            # 验证更新后的配置
            if 'value' in update_data:
                validation_result = self.config_manager._validate_config_value(config, config.value)
                if not validation_result[0]:
                    raise ValueError(f"配置值验证失败: {', '.join(validation_result[1])}")
            
            config.updated_at = datetime.utcnow()
            config.version += 1
            
            # 先提交配置更新
            self.db.commit()
            self.db.refresh(config)
            
            # 然后记录历史（使用新的事务）
            if 'value' in update_data:
                self._record_config_change(
                    config, 
                    old_value,  # 使用旧值作为 old_value
                    config.value,  # 使用新值作为 new_value
                    user_id, 
                    "更新配置"
                )
            
            # 清除缓存
            self.config_manager.clear_cache()
            
            logger.info(f"配置更新成功: {config.key}")
            return ConfigInDB.model_validate(config.to_dict())
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新配置失败: {e}")
            raise
    
    def delete_config(self, config_id: int, user_id: int) -> bool:
        """删除配置"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.id == config_id
            ).first()
            
            if not config:
                return False
            
            # 检查是否为系统配置
            if config.is_system:
                raise ValueError("不能删除系统配置")
            
            # 记录删除历史
            self._record_config_change(
                config, 
                config.value,  # 删除时的旧值
                None,  # 删除时新值为None
                user_id, 
                "删除配置"
            )
            
            self.db.delete(config)
            self.db.commit()
            
            # 清除缓存
            self.config_manager.clear_cache()
            
            logger.info(f"配置删除成功: {config.key}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除配置失败: {e}")
            raise
    
    def get_configs(self, skip: int = 0, limit: int = 100, 
                   category: Optional[ConfigCategory] = None,
                   search: Optional[str] = None,
                   include_sensitive: bool = False) -> List[ConfigInDB]:
        """获取配置列表"""
        try:
            query = self.db.query(SystemConfig).filter(
                SystemConfig.is_active == True
            )
            
            if category:
                query = query.filter(SystemConfig.category == category.value)
            
            if search:
                query = query.filter(
                    or_(
                        SystemConfig.key.contains(search),
                        SystemConfig.title.contains(search),
                        SystemConfig.description.contains(search)
                    )
                )
            
            if not include_sensitive:
                query = query.filter(SystemConfig.is_sensitive == False)
            
            configs = query.order_by(SystemConfig.category, SystemConfig.key).offset(skip).limit(limit).all()
            
            return [ConfigInDB.model_validate(config.to_dict()) for config in configs]
            
        except Exception as e:
            logger.error(f"获取配置列表失败: {e}")
            return []
    
    def get_config_by_id(self, config_id: int) -> Optional[ConfigInDB]:
        """根据ID获取配置"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.id == config_id
            ).first()
            
            if config:
                return ConfigInDB.model_validate(config.to_dict())
            return None
            
        except Exception as e:
            logger.error(f"获取配置失败: {e}")
            return None
    
    def get_configs_by_category(self, category: ConfigCategory, 
                               include_sensitive: bool = False) -> Dict[str, Any]:
        """按分类获取配置"""
        try:
            return self.config_manager.get_configs_by_category(category, include_sensitive)
        except Exception as e:
            logger.error(f"获取分类配置失败: {e}")
            return {}
    
    def validate_config_value(self, key: str, value: Any) -> ConfigValidation:
        """验证配置值"""
        try:
            is_valid, errors = self.config_manager.validate_config(key, value)
            return ConfigValidation(
                is_valid=is_valid,
                errors=errors,
                warnings=[]
            )
        except Exception as e:
            logger.error(f"验证配置值失败: {e}")
            return ConfigValidation(
                is_valid=False,
                errors=[str(e)],
                warnings=[]
            )
    
    def export_configs(self, export_data: ConfigExportData) -> str:
        """导出配置"""
        try:
            return self.config_manager.export_configs(
                export_data.category,
                export_data.include_sensitive,
                export_data.format
            )
        except Exception as e:
            logger.error(f"导出配置失败: {e}")
            return ""
    
    def import_configs(self, import_data: ConfigImportData, 
                      user_id: int) -> Tuple[bool, List[str], Dict[str, int]]:
        """导入配置"""
        try:
            # 验证导入数据
            if import_data.validate_only:
                errors = []
                for config in import_data.configs:
                    validation = self.validate_config_value(config.key, config.value)
                    if not validation.is_valid:
                        errors.extend(validation.errors)
                
                return len(errors) == 0, errors, {"validated": len(import_data.configs)}
            
            # 执行导入
            config_list = []
            for config in import_data.configs:
                config_dict = config.model_dump()
                config_dict['type'] = config.type.value
                config_dict['category'] = config.category.value
                config_list.append(config_dict)
            
            import json
            import_json = json.dumps({
                'configs': config_list
            })
            
            return self.config_manager.import_configs(
                import_json, 
                user_id, 
                import_data.override_existing
            )
            
        except Exception as e:
            logger.error(f"导入配置失败: {e}")
            return False, [str(e)], {}
    
    def get_config_history(self, config_id: int, limit: int = 100) -> List[Dict[str, Any]]:
        """获取配置历史"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.id == config_id
            ).first()
            
            if not config:
                return []
            
            return self.config_manager.get_config_history(config.key, limit)
            
        except Exception as e:
            logger.error(f"获取配置历史失败: {e}")
            return []
    
    def reset_config(self, config_id: int, user_id: int) -> bool:
        """重置配置为默认值"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.id == config_id
            ).first()
            
            if not config:
                return False
            
            return self.config_manager.reset_config(config.key, user_id)
            
        except Exception as e:
            logger.error(f"重置配置失败: {e}")
            return False
    
    def get_config_templates(self) -> List[Dict[str, Any]]:
        """获取配置模板"""
        try:
            return self.template_manager.list_templates()
        except Exception as e:
            logger.error(f"获取配置模板失败: {e}")
            return []
    
    def apply_config_template(self, template_name: str, user_id: int, 
                             override_existing: bool = False) -> Tuple[bool, List[str]]:
        """应用配置模板"""
        try:
            return self.template_manager.apply_template(
                template_name, 
                self.db, 
                user_id, 
                override_existing
            )
        except Exception as e:
            logger.error(f"应用配置模板失败: {e}")
            return False, [str(e)]
    
    def get_system_info(self) -> SystemInfo:
        """获取系统信息"""
        try:
            import platform
            import psutil
            
            boot_time = datetime.fromtimestamp(psutil.boot_time())
            
            return SystemInfo(
                system_name="智能微信客服机器人系统",
                version="1.0.0",
                python_version=platform.python_version(),
                platform=platform.platform(),
                hostname=platform.node(),
                architecture=platform.architecture()[0],
                boot_time=boot_time,
                timezone=str(datetime.now().astimezone().tzinfo),
                locale="zh_CN.UTF-8",
                environment=self.get_config("system.environment", "development")
            )
            
        except Exception as e:
            logger.error(f"获取系统信息失败: {e}")
            raise
    
    def get_system_statistics(self) -> SystemStatistics:
        """获取系统统计"""
        try:
            # 配置统计
            total_configs = self.db.query(SystemConfig).count()
            active_configs = self.db.query(SystemConfig).filter(
                SystemConfig.is_active == True
            ).count()
            
            # 日志统计
            from utils.log_manager import get_log_manager
            log_manager = get_log_manager(self.db)
            log_files = log_manager.get_log_files()
            
            total_log_files = len(log_files)
            total_log_size = sum(f.size for f in log_files) // (1024 * 1024)  # MB
            
            # 系统运行时间
            import psutil
            boot_time = datetime.fromtimestamp(psutil.boot_time())
            uptime = datetime.now() - boot_time
            uptime_str = f"{uptime.days}天 {uptime.seconds // 3600}小时"
            
            # 最后备份时间
            from models.system_config import BackupRecord
            last_backup = self.db.query(BackupRecord).order_by(
                desc(BackupRecord.created_at)
            ).first()
            
            # 数据库连接数（模拟）
            database_connections = 5
            
            # 缓存命中率
            cache_info = self.config_manager.get_cache_info()
            cache_hit_rate = 85.5  # 模拟值
            
            # 错误和警告统计（最近24小时）
            from schemas.system_config import LogLevel, LogQuery
            error_query = LogQuery(
                level=LogLevel.ERROR,
                start_time=datetime.now() - timedelta(hours=24),
                limit=1000
            )
            warning_query = LogQuery(
                level=LogLevel.WARNING,
                start_time=datetime.now() - timedelta(hours=24),
                limit=1000
            )
            
            error_entries = log_manager.query_logs(error_query)
            warning_entries = log_manager.query_logs(warning_query)
            
            return SystemStatistics(
                total_configs=total_configs,
                active_configs=active_configs,
                total_log_files=total_log_files,
                total_log_size=total_log_size,
                system_uptime=uptime_str,
                last_backup=last_backup.created_at if last_backup else None,
                database_connections=database_connections,
                cache_hit_rate=cache_hit_rate,
                error_count_24h=len(error_entries),
                warning_count_24h=len(warning_entries)
            )
            
        except Exception as e:
            logger.error(f"获取系统统计失败: {e}")
            raise
    
    def create_maintenance_record(self, maintenance_data: Dict[str, Any], 
                                 user_id: int) -> MaintenanceRecord:
        """创建维护记录"""
        try:
            maintenance = MaintenanceRecord(
                maintenance_type=maintenance_data['maintenance_type'],
                title=maintenance_data['title'],
                description=maintenance_data.get('description'),
                planned_start=maintenance_data.get('planned_start'),
                planned_end=maintenance_data.get('planned_end'),
                affected_services=maintenance_data.get('affected_services', []),
                affected_users=maintenance_data.get('affected_users', []),
                is_emergency=maintenance_data.get('is_emergency', False),
                notification_message=maintenance_data.get('notification_message'),
                created_by=user_id,
                performed_by=user_id
            )
            
            self.db.add(maintenance)
            self.db.commit()
            self.db.refresh(maintenance)
            
            logger.info(f"维护记录创建成功: {maintenance.title}")
            return maintenance
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建维护记录失败: {e}")
            raise
    
    def update_maintenance_record(self, maintenance_id: int, 
                                 update_data: Dict[str, Any]) -> Optional[MaintenanceRecord]:
        """更新维护记录"""
        try:
            maintenance = self.db.query(MaintenanceRecord).filter(
                MaintenanceRecord.id == maintenance_id
            ).first()
            
            if not maintenance:
                return None
            
            for field, value in update_data.items():
                if hasattr(maintenance, field):
                    setattr(maintenance, field, value)
            
            maintenance.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(maintenance)
            
            logger.info(f"维护记录更新成功: {maintenance.title}")
            return maintenance
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新维护记录失败: {e}")
            raise
    
    def get_maintenance_records(self, skip: int = 0, limit: int = 100, 
                               status: Optional[str] = None) -> List[MaintenanceRecord]:
        """获取维护记录列表"""
        try:
            query = self.db.query(MaintenanceRecord)
            
            if status:
                query = query.filter(MaintenanceRecord.status == status)
            
            return query.order_by(desc(MaintenanceRecord.created_at)).offset(skip).limit(limit).all()
            
        except Exception as e:
            logger.error(f"获取维护记录失败: {e}")
            return []
    
    def _record_config_change(self, config: SystemConfig, old_value: Any, 
                             new_value: Any, user_id: int, reason: Optional[str] = None):
        """记录配置变更"""
        try:
            # 确定变更类型
            if new_value is None:
                change_type = "delete"
            else:
                change_type = "create" if old_value is None else "update"
            
            history = ConfigHistory(
                config_id=config.id,
                config_key=config.key,
                old_value=old_value,
                new_value=new_value,
                change_type=change_type,
                change_reason=reason,
                changed_by=user_id
            )
            
            self.db.add(history)
            self.db.commit()  # 提交历史记录
            
        except Exception as e:
            logger.error(f"记录配置变更失败: {e}")
    
    def clear_config_cache(self):
        """清除配置缓存"""
        try:
            self.config_manager.clear_cache()
            logger.info("配置缓存清除成功")
        except Exception as e:
            logger.error(f"清除配置缓存失败: {e}")
    
    def get_cache_info(self) -> Dict[str, Any]:
        """获取缓存信息"""
        try:
            return self.config_manager.get_cache_info()
        except Exception as e:
            logger.error(f"获取缓存信息失败: {e}")
            return {}