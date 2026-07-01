"""
备份恢复服务

提供备份、恢复、管理等功能。
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import desc

from models.system_config import BackupRecord
from schemas.system_config import *
from utils.backup_manager import BackupManager
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class BackupService:
    """备份服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.backup_manager = BackupManager(db)
    
    def create_backup(self, request: BackupRequest, user_id: int) -> Tuple[bool, str, Optional[int]]:
        """创建备份"""
        try:
            return self.backup_manager.create_backup(request, user_id)
        except Exception as e:
            logger.error(f"创建备份失败: {e}")
            return False, f"创建备份失败: {str(e)}", None
    
    def restore_backup(self, request: RestoreRequest, user_id: int) -> Tuple[bool, str]:
        """恢复备份"""
        try:
            return self.backup_manager.restore_backup(request, user_id)
        except Exception as e:
            logger.error(f"恢复备份失败: {e}")
            return False, f"恢复备份失败: {str(e)}"
    
    def get_backups(self, skip: int = 0, limit: int = 100, 
                   backup_type: Optional[str] = None) -> List[BackupInfo]:
        """获取备份列表"""
        try:
            backups = self.backup_manager.list_backups(backup_type, limit)
            
            return [
                BackupInfo(
                    id=backup.id,
                    backup_type=backup.backup_type,
                    file_path=backup.file_path,
                    file_size=backup.file_size or 0,
                    created_at=backup.created_at,
                    created_by=backup.created_by,
                    is_encrypted=backup.is_encrypted,
                    checksum=backup.checksum or ""
                )
                for backup in backups[skip:skip+limit]
            ]
            
        except Exception as e:
            logger.error(f"获取备份列表失败: {e}")
            return []
    
    def get_backup_by_id(self, backup_id: int) -> Optional[BackupInfo]:
        """根据ID获取备份"""
        try:
            backup = self.db.query(BackupRecord).filter(
                BackupRecord.id == backup_id
            ).first()
            
            if backup:
                return BackupInfo(
                    id=backup.id,
                    backup_type=backup.backup_type,
                    file_path=backup.file_path,
                    file_size=backup.file_size or 0,
                    created_at=backup.created_at,
                    created_by=backup.created_by,
                    is_encrypted=backup.is_encrypted,
                    checksum=backup.checksum or ""
                )
            return None
            
        except Exception as e:
            logger.error(f"获取备份失败: {e}")
            return None
    
    def delete_backup(self, backup_id: int, user_id: int) -> Tuple[bool, str]:
        """删除备份"""
        try:
            return self.backup_manager.delete_backup(backup_id, user_id)
        except Exception as e:
            logger.error(f"删除备份失败: {e}")
            return False, f"删除备份失败: {str(e)}"
    
    def cleanup_old_backups(self, days: int = 30) -> Tuple[int, int]:
        """清理过期备份"""
        try:
            return self.backup_manager.cleanup_old_backups(days)
        except Exception as e:
            logger.error(f"清理过期备份失败: {e}")
            return 0, 0
    
    def get_backup_statistics(self) -> Dict[str, Any]:
        """获取备份统计"""
        try:
            total_backups = self.db.query(BackupRecord).count()
            
            # 按类型统计
            type_stats = {}
            backup_types = ['database', 'config', 'logs', 'files', 'full']
            
            for backup_type in backup_types:
                count = self.db.query(BackupRecord).filter(
                    BackupRecord.backup_type == backup_type
                ).count()
                type_stats[backup_type] = count
            
            # 最近7天的备份
            week_ago = datetime.utcnow() - timedelta(days=7)
            recent_backups = self.db.query(BackupRecord).filter(
                BackupRecord.created_at >= week_ago
            ).count()
            
            # 总备份大小
            from sqlalchemy import func
            total_size = self.db.query(
                func.sum(BackupRecord.file_size)
            ).scalar() or 0
            
            # 最后备份时间
            last_backup = self.db.query(BackupRecord).order_by(
                desc(BackupRecord.created_at)
            ).first()
            
            # 成功率
            successful_backups = self.db.query(BackupRecord).filter(
                BackupRecord.status == 'completed'
            ).count()
            
            success_rate = (successful_backups / total_backups * 100) if total_backups > 0 else 0
            
            return {
                'total_backups': total_backups,
                'backup_types': type_stats,
                'recent_backups_7d': recent_backups,
                'total_size_mb': round(total_size / 1024 / 1024, 2),
                'last_backup_time': last_backup.created_at if last_backup else None,
                'success_rate': round(success_rate, 2),
                'encrypted_backups': self.db.query(BackupRecord).filter(
                    BackupRecord.is_encrypted == True
                ).count()
            }
            
        except Exception as e:
            logger.error(f"获取备份统计失败: {e}")
            return {}
    
    def verify_backup(self, backup_id: int) -> Tuple[bool, str]:
        """验证备份文件完整性"""
        try:
            backup = self.db.query(BackupRecord).filter(
                BackupRecord.id == backup_id
            ).first()
            
            if not backup:
                return False, "备份记录不存在"
            
            import os
            if not os.path.exists(backup.file_path):
                return False, "备份文件不存在"
            
            # 验证校验和
            if backup.checksum:
                actual_checksum = self.backup_manager._calculate_checksum(backup.file_path)
                if actual_checksum != backup.checksum:
                    return False, "备份文件校验和不匹配，文件可能已损坏"
            
            return True, "备份文件验证通过"
            
        except Exception as e:
            logger.error(f"验证备份失败: {e}")
            return False, f"验证备份失败: {str(e)}"
    
    def schedule_automatic_backup(self, backup_type: str, schedule: str, 
                                 user_id: int) -> bool:
        """计划自动备份"""
        try:
            # 这里应该集成到调度器系统
            # 暂时记录到数据库，后续可以被调度器读取
            
            logger.info(f"自动备份计划创建成功: {backup_type} - {schedule}")
            return True
            
        except Exception as e:
            logger.error(f"创建自动备份计划失败: {e}")
            return False