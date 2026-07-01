"""
日志管理服务

提供日志配置、查询、分析等功能。
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import desc

from models.system_config import LogConfig
from schemas.system_config import *
from utils.log_manager import LogManager, LogRotationManager
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class LogManagementService:
    """日志管理服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.log_manager = LogManager(db)
        self.rotation_manager = LogRotationManager(self.log_manager)
    
    def create_log_config(self, config_data: LogConfigCreate) -> LogConfigInDB:
        """创建日志配置"""
        try:
            # 检查是否已存在
            existing = self.db.query(LogConfig).filter(
                LogConfig.logger_name == config_data.logger_name
            ).first()
            
            if existing:
                raise ValueError(f"日志配置已存在: {config_data.logger_name}")
            
            # 创建配置
            log_config = LogConfig(
                logger_name=config_data.logger_name,
                level=config_data.level.value,
                file_path=config_data.file_path,
                max_file_size=config_data.max_file_size,
                backup_count=config_data.backup_count,
                format_string=config_data.format_string,
                is_enabled=config_data.is_enabled
            )
            
            self.db.add(log_config)
            self.db.commit()
            self.db.refresh(log_config)
            
            # 设置日志器
            self.log_manager._setup_logger(log_config)
            
            logger.info(f"日志配置创建成功: {config_data.logger_name}")
            return LogConfigInDB.model_validate(log_config)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建日志配置失败: {e}")
            raise
    
    def get_log_configs(self, skip: int = 0, limit: int = 100) -> List[LogConfigInDB]:
        """获取日志配置列表"""
        try:
            configs = self.db.query(LogConfig).order_by(
                LogConfig.logger_name
            ).offset(skip).limit(limit).all()
            
            return [LogConfigInDB.model_validate(config) for config in configs]
            
        except Exception as e:
            logger.error(f"获取日志配置列表失败: {e}")
            return []
    
    def update_log_config(self, config_id: int, 
                         config_data: LogConfigUpdate) -> Optional[LogConfigInDB]:
        """更新日志配置"""
        try:
            config = self.db.query(LogConfig).filter(
                LogConfig.id == config_id
            ).first()
            
            if not config:
                return None
            
            # 更新字段
            update_data = config_data.model_dump(exclude_unset=True)
            for field, value in update_data.items():
                if hasattr(config, field):
                    if field == 'level' and hasattr(value, 'value'):
                        setattr(config, field, value.value)
                    else:
                        setattr(config, field, value)
            
            config.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(config)
            
            # 重新设置日志器
            self.log_manager._setup_logger(config)
            
            logger.info(f"日志配置更新成功: {config.logger_name}")
            return LogConfigInDB.model_validate(config)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新日志配置失败: {e}")
            raise
    
    def delete_log_config(self, config_id: int) -> bool:
        """删除日志配置"""
        try:
            config = self.db.query(LogConfig).filter(
                LogConfig.id == config_id
            ).first()
            
            if not config:
                return False
            
            logger_name = config.logger_name
            
            self.db.delete(config)
            self.db.commit()
            
            # 清除日志器
            if logger_name in self.log_manager.loggers:
                del self.log_manager.loggers[logger_name]
            if logger_name in self.log_manager.log_configs:
                del self.log_manager.log_configs[logger_name]
            
            logger.info(f"日志配置删除成功: {logger_name}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除日志配置失败: {e}")
            return False
    
    def get_log_files(self, logger_name: Optional[str] = None) -> List[LogFile]:
        """获取日志文件列表"""
        try:
            return self.log_manager.get_log_files(logger_name)
        except Exception as e:
            logger.error(f"获取日志文件列表失败: {e}")
            return []
    
    def query_logs(self, query: LogQuery) -> List[LogEntry]:
        """查询日志"""
        try:
            return self.log_manager.query_logs(query)
        except Exception as e:
            logger.error(f"查询日志失败: {e}")
            return []
    
    def analyze_logs(self, query: LogQuery) -> Dict[str, Any]:
        """分析日志"""
        try:
            return self.log_manager.analyze_logs(query)
        except Exception as e:
            logger.error(f"分析日志失败: {e}")
            return {}
    
    def export_logs(self, query: LogQuery, format_type: str = "json") -> str:
        """导出日志"""
        try:
            return self.log_manager.export_logs(query, format_type)
        except Exception as e:
            logger.error(f"导出日志失败: {e}")
            return ""
    
    def rotate_logs(self, logger_name: Optional[str] = None) -> Dict[str, Any]:
        """轮转日志"""
        try:
            return self.rotation_manager.rotate_logs(logger_name)
        except Exception as e:
            logger.error(f"轮转日志失败: {e}")
            return {}
    
    def compress_old_logs(self, logger_name: Optional[str] = None) -> Dict[str, Any]:
        """压缩旧日志"""
        try:
            return self.rotation_manager.compress_old_logs(logger_name)
        except Exception as e:
            logger.error(f"压缩旧日志失败: {e}")
            return {}
    
    def cleanup_old_logs(self, days: int = 30) -> Tuple[int, int]:
        """清理旧日志"""
        try:
            return self.log_manager.cleanup_old_logs(days)
        except Exception as e:
            logger.error(f"清理旧日志失败: {e}")
            return 0, 0
    
    def get_log_statistics(self) -> Dict[str, Any]:
        """获取日志统计"""
        try:
            return self.log_manager.get_log_statistics()
        except Exception as e:
            logger.error(f"获取日志统计失败: {e}")
            return {}
    
    def reload_log_configs(self):
        """重新加载日志配置"""
        try:
            self.log_manager.reload_configs()
            logger.info("日志配置重新加载成功")
        except Exception as e:
            logger.error(f"重新加载日志配置失败: {e}")
            raise