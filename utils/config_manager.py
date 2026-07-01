"""
配置管理工具

提供系统配置的读取、验证、导入导出等功能。
"""

import os
import json
import yaml
import logging
from typing import Dict, List, Any, Optional, Union, Tuple
from datetime import datetime
from pathlib import Path
import hashlib
import tempfile
import shutil
from sqlalchemy.orm import Session

from schemas.system_config import ConfigType, ConfigCategory, ConfigValueValidator
from models.system_config import SystemConfig, ConfigHistory

logger = logging.getLogger(__name__)


class ConfigManager:
    """配置管理器"""
    
    def __init__(self, db: Session):
        self.db = db
        self.validator = ConfigValueValidator()
        self._config_cache = {}
        self._cache_time = {}
        self.cache_ttl = 300  # 5分钟缓存
    
    def get_config(self, key: str, default: Any = None, use_cache: bool = True) -> Any:
        """获取配置值"""
        try:
            # 检查缓存
            if use_cache and key in self._config_cache:
                cache_time = self._cache_time.get(key, datetime.min)
                if (datetime.utcnow() - cache_time).total_seconds() < self.cache_ttl:
                    return self._config_cache[key]
            
            # 从数据库查询
            config = self.db.query(SystemConfig).filter(
                SystemConfig.key == key,
                SystemConfig.is_active == True
            ).first()
            
            if config:
                value = self._deserialize_value(config.value, config.type)
                
                # 更新缓存
                if use_cache:
                    self._config_cache[key] = value
                    self._cache_time[key] = datetime.utcnow()
                
                return value
            else:
                return default
                
        except Exception as e:
            logger.error(f"获取配置失败 {key}: {e}")
            return default

    def _should_force_json_type(self, key: str) -> bool:
        """部分配置项即使值为 None 也应保持 JSON 类型。"""
        return key.endswith(".selected_tools_calling")

    def _should_force_integer_type(self, key: str) -> bool:
        """部分配置项即使值为 None 也应保持 INTEGER 类型。"""
        return key.endswith("_llm_config_id") or key.endswith("_config_id")

    def _resolve_config_type(self, key: str, value: Any) -> str:
        """解析配置项应有的存储类型（含强制类型规则）。"""
        if self._should_force_json_type(key):
            return ConfigType.JSON.value
        if self._should_force_integer_type(key):
            return ConfigType.INTEGER.value
        return self._infer_config_type(value)

    def _try_repair_config_type_on_mismatch(
        self, key: str, config: SystemConfig, value: Any
    ) -> bool:
        """校验失败时尝试修正 config.type，修正且校验通过则返回 True。"""
        message_config_keys = [
            'wecom_third_party.auto_group.group_message1',
            'wecom_third_party.auto_group.group_message2',
            'wecom_third_party.auto_group.group_message3',
            'wecom_third_party.friend_auto_reply.friend_message1',
            'wecom_third_party.friend_auto_reply.friend_message2',
            'wecom_third_party.friend_auto_reply.friend_message3',
        ]

        candidate_types: List[str] = []
        if key in message_config_keys and config.type == ConfigType.EMAIL.value:
            candidate_types.append(ConfigType.STRING.value)

        resolved = self._resolve_config_type(key, value)
        if resolved not in candidate_types:
            candidate_types.append(resolved)

        inferred = self._infer_config_type(value)
        if inferred not in candidate_types:
            candidate_types.append(inferred)

        for new_type in candidate_types:
            if config.type == new_type:
                continue
            old_type = config.type
            config.type = new_type
            ok, _ = self._validate_config_value(config, value)
            if ok:
                logger.warning(
                    f"检测到配置类型错误，自动修复: {key} ({old_type} -> {new_type})"
                )
                return True
            config.type = old_type

        return False
    
    def set_config(self, key: str, value: Any, user_id: int, 
                   reason: Optional[str] = None) -> bool:
        """设置配置值"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.key == key
            ).first()
            
            if not config:
                # 配置不存在，自动创建
                config_type = self._resolve_config_type(key, value)
                serialized_value = self._serialize_value(value, config_type)
                
                # 创建新配置
                config = SystemConfig(
                    key=key,
                    value=serialized_value,
                    type=config_type,
                    category=ConfigCategory.SYSTEM,  # 默认为系统配置
                    title=f"自动创建的配置: {key}",
                    description=f"根据值类型自动推断的配置项",
                    is_required=False,
                    is_sensitive=False,
                    created_by=user_id
                )
                
                self.db.add(config)
                logger.info(f"自动创建配置: {key}, 类型: {config_type}")
            else:
                # 强制类型配置项：更新前预先纠正历史错误类型
                if self._should_force_json_type(key) or self._should_force_integer_type(key):
                    expected_type = self._resolve_config_type(key, value)
                    if config.type != expected_type:
                        logger.warning(
                            f"检测到配置类型错误，自动修复: {key} ({config.type} -> {expected_type})"
                        )
                        config.type = expected_type

                # 验证配置值
                validation_result = self._validate_config_value(config, value)
                if not validation_result[0]:
                    if self._try_repair_config_type_on_mismatch(key, config, value):
                        validation_result = self._validate_config_value(config, value)
                    if not validation_result[0]:
                        logger.error(f"配置验证失败 {key}: {validation_result[1]}")
                        return False
                
                # 序列化值
                serialized_value = self._serialize_value(value, config.type)
                
                # 记录历史
                self._record_config_change(config, serialized_value, user_id, reason)
                
                # 更新配置
                config.previous_value = config.value
                config.value = serialized_value
                config.version += 1
                config.updated_at = datetime.utcnow()
            
            self.db.commit()
            
            # 清除缓存
            if key in self._config_cache:
                del self._config_cache[key]
                del self._cache_time[key]
            
            logger.info(f"配置设置成功: {key}={config.value}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"设置配置失败 {key}: {e}")
            return False
    
    def get_configs_by_category(self, category: ConfigCategory, 
                               include_sensitive: bool = False) -> Dict[str, Any]:
        """按分类获取配置"""
        try:
            query = self.db.query(SystemConfig).filter(
                SystemConfig.category == category.value,
                SystemConfig.is_active == True
            )
            
            if not include_sensitive:
                query = query.filter(SystemConfig.is_sensitive == False)
            
            configs = query.all()
            result = {}
            
            for config in configs:
                try:
                    value = self._deserialize_value(config.value, config.type)
                    result[config.key] = {
                        'value': value,
                        'title': config.title,
                        'description': config.description,
                        'type': config.type,
                        'is_required': config.is_required,
                        'is_sensitive': config.is_sensitive
                    }
                except Exception as e:
                    logger.error(f"反序列化配置失败 {config.key}: {e}")
            
            return result
            
        except Exception as e:
            logger.error(f"获取分类配置失败 {category}: {e}")
            return {}
    
    def validate_config(self, key: str, value: Any) -> Tuple[bool, List[str]]:
        """验证配置值"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.key == key
            ).first()
            
            if not config:
                return False, ["配置不存在"]
            
            return self._validate_config_value(config, value)
            
        except Exception as e:
            logger.error(f"验证配置失败 {key}: {e}")
            return False, [str(e)]
    
    def export_configs(self, category: Optional[ConfigCategory] = None,
                      include_sensitive: bool = False, 
                      format_type: str = "json") -> str:
        """导出配置"""
        try:
            query = self.db.query(SystemConfig).filter(
                SystemConfig.is_active == True
            )
            
            if category:
                query = query.filter(SystemConfig.category == category.value)
            
            if not include_sensitive:
                query = query.filter(SystemConfig.is_sensitive == False)
            
            configs = query.all()
            
            export_data = {
                'exported_at': datetime.utcnow().isoformat(),
                'category': category.value if category else 'all',
                'include_sensitive': include_sensitive,
                'total_configs': len(configs),
                'configs': []
            }
            
            for config in configs:
                config_data = {
                    'key': config.key,
                    'value': config.value,
                    'type': config.type,
                    'category': config.category,
                    'title': config.title,
                    'description': config.description,
                    'default_value': config.default_value,
                    'validation_rules': config.validation_rules,
                    'is_required': config.is_required,
                    'is_sensitive': config.is_sensitive
                }
                export_data['configs'].append(config_data)
            
            # 序列化
            if format_type.lower() == "yaml":
                return yaml.dump(export_data, ensure_ascii=False, indent=2)
            else:
                return json.dumps(export_data, ensure_ascii=False, indent=2, default=str)
                
        except Exception as e:
            logger.error(f"导出配置失败: {e}")
            return ""
    
    def import_configs(self, data: str, user_id: int, 
                      override_existing: bool = False,
                      format_type: str = "json") -> Tuple[bool, List[str], Dict[str, int]]:
        """导入配置"""
        try:
            # 解析数据
            if format_type.lower() == "yaml":
                import_data = yaml.safe_load(data)
            else:
                import_data = json.loads(data)
            
            if 'configs' not in import_data:
                return False, ["无效的导入数据格式"], {}
            
            configs = import_data['configs']
            results = {
                'created': 0,
                'updated': 0,
                'skipped': 0,
                'errors': 0
            }
            errors = []
            
            for config_data in configs:
                try:
                    key = config_data['key']
                    existing_config = self.db.query(SystemConfig).filter(
                        SystemConfig.key == key
                    ).first()
                    
                    if existing_config:
                        if override_existing:
                            # 更新现有配置
                            for field in ['value', 'title', 'description', 'validation_rules', 
                                        'is_required', 'is_sensitive']:
                                if field in config_data:
                                    setattr(existing_config, field, config_data[field])
                            
                            existing_config.updated_at = datetime.utcnow()
                            existing_config.version += 1
                            
                            # 记录历史
                            self._record_config_change(
                                existing_config, 
                                config_data['value'], 
                                user_id, 
                                "配置导入更新"
                            )
                            
                            results['updated'] += 1
                        else:
                            results['skipped'] += 1
                    else:
                        # 创建新配置
                        new_config = SystemConfig(
                            key=config_data['key'],
                            value=config_data['value'],
                            type=config_data['type'],
                            category=config_data['category'],
                            title=config_data['title'],
                            description=config_data.get('description'),
                            default_value=config_data.get('default_value'),
                            validation_rules=config_data.get('validation_rules'),
                            is_required=config_data.get('is_required', False),
                            is_sensitive=config_data.get('is_sensitive', False),
                            created_by=user_id
                        )
                        
                        self.db.add(new_config)
                        results['created'] += 1
                        
                except Exception as e:
                    logger.error(f"导入配置项失败 {config_data.get('key', 'unknown')}: {e}")
                    errors.append(f"配置项 {config_data.get('key', 'unknown')}: {str(e)}")
                    results['errors'] += 1
            
            if results['errors'] == 0:
                self.db.commit()
                # 清除缓存
                self._config_cache.clear()
                self._cache_time.clear()
                return True, errors, results
            else:
                self.db.rollback()
                return False, errors, results
                
        except Exception as e:
            self.db.rollback()
            logger.error(f"导入配置失败: {e}")
            return False, [str(e)], {}
    
    def get_config_history(self, key: str, limit: int = 100) -> List[Dict[str, Any]]:
        """获取配置历史"""
        try:
            history = self.db.query(ConfigHistory).filter(
                ConfigHistory.config_key == key
            ).order_by(ConfigHistory.id.desc()).limit(limit).all()
            
            return [
                {
                    'id': h.id,
                    'old_value': h.old_value,
                    'new_value': h.new_value,
                    'change_type': h.change_type,
                    'change_reason': h.change_reason,
                    'changed_by': h.changed_by,
                    'changed_at': h.created_at,  # 使用 created_at 作为 changed_at
                    'ip_address': h.ip_address
                }
                for h in history
            ]
            
        except Exception as e:
            logger.error(f"获取配置历史失败 {key}: {e}")
            return []
    
    def reset_config(self, key: str, user_id: int, reason: str = "重置为默认值") -> bool:
        """重置配置为默认值"""
        try:
            config = self.db.query(SystemConfig).filter(
                SystemConfig.key == key
            ).first()
            
            if not config:
                return False
            
            if config.default_value is None:
                logger.error(f"配置无默认值: {key}")
                return False
            
            # 记录历史
            self._record_config_change(config, config.default_value, user_id, reason)
            
            # 重置值
            config.previous_value = config.value
            config.value = config.default_value
            config.version += 1
            config.updated_at = datetime.utcnow()
            
            self.db.commit()
            
            # 清除缓存
            if key in self._config_cache:
                del self._config_cache[key]
                del self._cache_time[key]
            
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"重置配置失败 {key}: {e}")
            return False
    
    def _validate_config_value(self, config: SystemConfig, value: Any) -> Tuple[bool, List[str]]:
        """验证配置值"""
        errors = []
        
        try:
            if value is None and not config.is_required:
                return True, []

            # 类型验证
            config_type = ConfigType(config.type)
            if not self.validator.validate_by_type(value, config_type):
                errors.append(f"值类型不匹配，期望: {config_type.value}")
            
            # 规则验证
            if config.validation_rules:
                rule_errors = self.validator.validate_by_rules(value, config.validation_rules)
                errors.extend(rule_errors)
            
            # 必需验证
            if config.is_required and (value is None or value == ""):
                errors.append("配置值不能为空")
            
            return len(errors) == 0, errors
            
        except Exception as e:
            logger.error(f"验证配置值异常: {e}")
            return False, [str(e)]
    
    def _infer_config_type(self, value: Any) -> str:
        """根据值类型推断配置类型"""
        if value is None:
            return ConfigType.STRING.value
        elif isinstance(value, bool):
            return ConfigType.BOOLEAN.value
        elif isinstance(value, int):
            return ConfigType.INTEGER.value
        elif isinstance(value, float):
            return ConfigType.FLOAT.value
        elif isinstance(value, str):
            # 尝试推断字符串类型
            if value.startswith('http://') or value.startswith('https://'):
                return ConfigType.URL.value
            # 使用正则表达式验证邮件格式，而不是简单的字符串包含检查
            elif self.validator.validate_by_type(value, ConfigType.EMAIL):
                return ConfigType.EMAIL.value
            elif value.startswith('/') or value.startswith('C:') or value.startswith('D:'):
                return ConfigType.FILE_PATH.value
            else:
                return ConfigType.STRING.value
        elif isinstance(value, (dict, list)):
            return ConfigType.JSON.value
        else:
            # 默认返回字符串类型
            return ConfigType.STRING.value

    def _serialize_value(self, value: Any, config_type: str) -> Any:
        """序列化配置值"""
        try:
            if config_type == ConfigType.JSON.value and not isinstance(value, (dict, list)):
                return json.loads(str(value))
            elif config_type == ConfigType.LIST.value and isinstance(value, str):
                return json.loads(value)
            else:
                return value
        except Exception as e:
            logger.error(f"序列化配置值失败: {e}")
            return value
    
    def _deserialize_value(self, value: Any, config_type: str) -> Any:
        """反序列化配置值"""
        try:
            if value is None:
                return None
            
            config_type_enum = ConfigType(config_type)
            
            if config_type_enum == ConfigType.INTEGER:
                return int(value)
            elif config_type_enum == ConfigType.FLOAT:
                return float(value)
            elif config_type_enum == ConfigType.BOOLEAN:
                if isinstance(value, bool):
                    return value
                elif isinstance(value, str):
                    return value.lower() in ['true', '1', 'yes', 'on']
                else:
                    return bool(value)
            elif config_type_enum == ConfigType.JSON:
                if isinstance(value, str):
                    return json.loads(value)
                return value
            elif config_type_enum == ConfigType.LIST:
                if isinstance(value, str):
                    return json.loads(value)
                return value if isinstance(value, list) else [value]
            else:
                return str(value)
                
        except Exception as e:
            logger.error(f"反序列化配置值失败: {e}")
            return value
    
    def _record_config_change(self, config: SystemConfig, new_value: Any, 
                             user_id: int, reason: Optional[str] = None):
        """记录配置变更"""
        # 暂时注释掉历史记录功能，避免影响性能
        # try:
        #     history = ConfigHistory(
        #         config_id=config.id,
        #         config_key=config.key,
        #         old_value=config.value,
        #         new_value=new_value,
        #         change_type="update",
        #         change_reason=reason,
        #         changed_by=user_id
        #     )
        #     
        #     self.db.add(history)
        #     
        # except Exception as e:
        #     logger.error(f"记录配置变更失败: {e}")
    
    def fix_message_config_types(self) -> Dict[str, bool]:
        """修复已知的消息配置项类型错误
        
        将错误推断为 EMAIL 类型的消息配置项更正为 STRING 类型。
        这些配置项是消息内容字段，不应该被推断为邮件类型。
        
        Returns:
            Dict[str, bool]: 修复结果，key为配置项key，value为是否修复成功
        """
        # 需要修复的消息配置项列表
        message_config_keys = [
            'wecom_third_party.auto_group.group_message1',
            'wecom_third_party.auto_group.group_message2',
            'wecom_third_party.auto_group.group_message3',
            'wecom_third_party.friend_auto_reply.friend_message1',
            'wecom_third_party.friend_auto_reply.friend_message2',
            'wecom_third_party.friend_auto_reply.friend_message3',
        ]
        
        results = {}
        
        for key in message_config_keys:
            try:
                config = self.db.query(SystemConfig).filter(
                    SystemConfig.key == key
                ).first()
                
                if config and config.type == ConfigType.EMAIL.value:
                    # 修复类型错误
                    config.type = ConfigType.STRING.value
                    config.version += 1
                    config.updated_at = datetime.utcnow()
                    self.db.commit()
                    
                    # 清除缓存
                    if key in self._config_cache:
                        del self._config_cache[key]
                        if key in self._cache_time:
                            del self._cache_time[key]
                    
                    logger.info(f"修复配置类型: {key} (EMAIL -> STRING)")
                    results[key] = True
                else:
                    results[key] = False
                    
            except Exception as e:
                logger.error(f"修复配置类型失败 {key}: {e}")
                self.db.rollback()
                results[key] = False
        
        return results
    
    def clear_cache(self):
        """清除配置缓存"""
        self._config_cache.clear()
        self._cache_time.clear()
    
    def get_cache_info(self) -> Dict[str, Any]:
        """获取缓存信息"""
        return {
            'cached_configs': len(self._config_cache),
            'cache_ttl': self.cache_ttl,
            'oldest_cache': min(self._cache_time.values()) if self._cache_time else None,
            'newest_cache': max(self._cache_time.values()) if self._cache_time else None
        }


class ConfigTemplateManager:
    """配置模板管理器"""
    
    def __init__(self):
        self.templates = {}
        self._load_builtin_templates()
    
    def _load_builtin_templates(self):
        """加载内置模板"""
        self.templates = {
            'database': {
                'name': '数据库配置',
                'description': '数据库连接和性能相关配置',
                'category': ConfigCategory.DATABASE,
                'configs': [
                    {
                        'key': 'database.url',
                        'title': '数据库连接URL',
                        'type': ConfigType.STRING,
                        'is_required': True,
                        'is_sensitive': True,
                        'validation_rules': {'pattern': r'^(sqlite|mysql|postgresql)://.*'}
                    },
                    {
                        'key': 'database.pool_size',
                        'title': '连接池大小',
                        'type': ConfigType.INTEGER,
                        'default_value': 20,
                        'validation_rules': {'min_value': 1, 'max_value': 100}
                    },
                    {
                        'key': 'database.pool_timeout',
                        'title': '连接池超时(秒)',
                        'type': ConfigType.INTEGER,
                        'default_value': 30,
                        'validation_rules': {'min_value': 5, 'max_value': 300}
                    }
                ]
            },
            'security': {
                'name': '安全配置',
                'description': '系统安全相关配置',
                'category': ConfigCategory.SECURITY,
                'configs': [
                    {
                        'key': 'security.jwt_secret',
                        'title': 'JWT密钥',
                        'type': ConfigType.PASSWORD,
                        'is_required': True,
                        'is_sensitive': True,
                        'validation_rules': {'min_length': 32}
                    },
                    {
                        'key': 'security.jwt_expire_hours',
                        'title': 'JWT过期时间(小时)',
                        'type': ConfigType.INTEGER,
                        'default_value': 24,
                        'validation_rules': {'min_value': 1, 'max_value': 168}
                    },
                    {
                        'key': 'security.password_min_length',
                        'title': '密码最小长度',
                        'type': ConfigType.INTEGER,
                        'default_value': 8,
                        'validation_rules': {'min_value': 6, 'max_value': 32}
                    }
                ]
            },
            'email': {
                'name': '邮件配置',
                'description': '邮件发送相关配置',
                'category': ConfigCategory.EMAIL,
                'configs': [
                    {
                        'key': 'email.smtp_host',
                        'title': 'SMTP服务器',
                        'type': ConfigType.STRING,
                        'is_required': True
                    },
                    {
                        'key': 'email.smtp_port',
                        'title': 'SMTP端口',
                        'type': ConfigType.INTEGER,
                        'default_value': 587,
                        'validation_rules': {'min_value': 1, 'max_value': 65535}
                    },
                    {
                        'key': 'email.smtp_username',
                        'title': 'SMTP用户名',
                        'type': ConfigType.STRING,
                        'is_required': True
                    },
                    {
                        'key': 'email.smtp_password',
                        'title': 'SMTP密码',
                        'type': ConfigType.PASSWORD,
                        'is_required': True,
                        'is_sensitive': True
                    }
                ]
            },
            'logging': {
                'name': '日志配置',
                'description': '系统日志相关配置',
                'category': ConfigCategory.LOGGING,
                'configs': [
                    {
                        'key': 'logging.level',
                        'title': '日志级别',
                        'type': ConfigType.STRING,
                        'default_value': 'INFO',
                        'validation_rules': {'enum': ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']}
                    },
                    {
                        'key': 'logging.max_file_size',
                        'title': '日志文件最大大小(MB)',
                        'type': ConfigType.INTEGER,
                        'default_value': 100,
                        'validation_rules': {'min_value': 1, 'max_value': 1000}
                    },
                    {
                        'key': 'logging.backup_count',
                        'title': '日志备份文件数',
                        'type': ConfigType.INTEGER,
                        'default_value': 5,
                        'validation_rules': {'min_value': 1, 'max_value': 50}
                    }
                ]
            }
        }
    
    def get_template(self, template_name: str) -> Optional[Dict[str, Any]]:
        """获取配置模板"""
        return self.templates.get(template_name)
    
    def list_templates(self) -> List[Dict[str, Any]]:
        """列出所有模板"""
        return [
            {
                'name': name,
                'title': template['name'],
                'description': template['description'],
                'category': template['category'].value,
                'config_count': len(template['configs'])
            }
            for name, template in self.templates.items()
        ]
    
    def apply_template(self, template_name: str, db: Session, 
                      user_id: int, override_existing: bool = False) -> Tuple[bool, List[str]]:
        """应用配置模板"""
        template = self.get_template(template_name)
        if not template:
            return False, [f"模板不存在: {template_name}"]
        
        errors = []
        created_count = 0
        
        try:
            for config_data in template['configs']:
                key = config_data['key']
                existing = db.query(SystemConfig).filter(SystemConfig.key == key).first()
                
                if existing and not override_existing:
                    continue
                
                if existing:
                    # 更新现有配置
                    for field, value in config_data.items():
                        if field != 'key' and hasattr(existing, field):
                            setattr(existing, field, value)
                    existing.updated_at = datetime.utcnow()
                else:
                    # 创建新配置
                    config = SystemConfig(
                        key=config_data['key'],
                        title=config_data['title'],
                        type=config_data['type'].value,
                        category=template['category'].value,
                        value=config_data.get('default_value'),
                        default_value=config_data.get('default_value'),
                        validation_rules=config_data.get('validation_rules'),
                        is_required=config_data.get('is_required', False),
                        is_sensitive=config_data.get('is_sensitive', False),
                        created_by=user_id
                    )
                    db.add(config)
                    created_count += 1
            
            db.commit()
            return True, [f"成功应用模板，创建/更新了 {created_count} 个配置项"]
            
        except Exception as e:
            db.rollback()
            logger.error(f"应用配置模板失败: {e}")
            return False, [str(e)]


# 全局配置管理器实例
def get_config_manager(db: Session) -> ConfigManager:
    """获取配置管理器实例"""
    return ConfigManager(db)


# 全局模板管理器实例
template_manager = ConfigTemplateManager()