"""
备份恢复管理工具

提供数据库备份、文件备份、配置备份等功能。
"""

import os
import sys
import gzip
import shutil
import zipfile
import tarfile
import sqlite3
import hashlib
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path
import tempfile
import subprocess
import json
from sqlalchemy.orm import Session
from cryptography.fernet import Fernet

from models.system_config import BackupRecord
from schemas.system_config import BackupRequest, RestoreRequest

logger = logging.getLogger(__name__)


class BackupManager:
    """备份管理器"""
    
    def __init__(self, db: Session, backup_dir: str = "./backups"):
        self.db = db
        self.backup_dir = Path(backup_dir)
        self.backup_dir.mkdir(exist_ok=True)
        
        # 支持的备份类型
        self.backup_types = {
            'database': self._backup_database,
            'config': self._backup_config,
            'logs': self._backup_logs,
            'files': self._backup_files,
            'full': self._backup_full
        }
    
    def create_backup(self, request: BackupRequest, user_id: int) -> Tuple[bool, str, Optional[int]]:
        """创建备份"""
        try:
            if request.backup_type not in self.backup_types:
                return False, f"不支持的备份类型: {request.backup_type}", None
            
            # 生成备份名称
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_name = f"{request.backup_type}_{timestamp}"
            
            # 创建备份记录
            backup_record = BackupRecord(
                backup_type=request.backup_type,
                backup_name=backup_name,
                file_path="",  # 稍后更新
                status="pending",
                included_files=request.include_files,
                excluded_items=request.exclude_files,
                is_encrypted=request.encrypt,
                created_by=user_id,
                started_at=datetime.utcnow()
            )
            
            self.db.add(backup_record)
            self.db.commit()
            self.db.refresh(backup_record)
            
            try:
                # 更新状态为进行中
                backup_record.status = "running"
                backup_record.progress = 10
                self.db.commit()
                
                # 执行备份
                backup_func = self.backup_types[request.backup_type]
                file_path = backup_func(backup_record, request)
                
                # 压缩文件
                if request.compression:
                    file_path = self._compress_backup(file_path, backup_record)
                
                # 加密文件
                if request.encrypt and request.password:
                    file_path = self._encrypt_backup(file_path, request.password, backup_record)
                
                # 计算校验和
                checksum = self._calculate_checksum(file_path)
                
                # 更新备份记录
                backup_record.file_path = str(file_path)
                backup_record.file_size = os.path.getsize(file_path)
                backup_record.checksum = checksum
                backup_record.status = "completed"
                backup_record.progress = 100
                backup_record.completed_at = datetime.utcnow()
                
                self.db.commit()
                
                logger.info(f"备份创建成功: {backup_name}")
                return True, f"备份创建成功: {backup_name}", backup_record.id
                
            except Exception as e:
                # 更新失败状态
                backup_record.status = "failed"
                backup_record.error_message = str(e)
                backup_record.completed_at = datetime.utcnow()
                self.db.commit()
                
                logger.error(f"备份创建失败: {e}")
                return False, f"备份创建失败: {str(e)}", backup_record.id
                
        except Exception as e:
            logger.error(f"创建备份记录失败: {e}")
            return False, f"创建备份记录失败: {str(e)}", None
    
    def restore_backup(self, request: RestoreRequest, user_id: int) -> Tuple[bool, str]:
        """恢复备份"""
        try:
            # 获取备份记录
            backup_record = self.db.query(BackupRecord).filter(
                BackupRecord.id == request.backup_id
            ).first()
            
            if not backup_record:
                return False, "备份记录不存在"
            
            if not os.path.exists(backup_record.file_path):
                return False, "备份文件不存在"
            
            # 验证校验和
            if not self._verify_checksum(backup_record.file_path, backup_record.checksum):
                return False, "备份文件校验失败，可能已损坏"
            
            file_path = backup_record.file_path
            
            # 解密文件
            if backup_record.is_encrypted:
                if not request.password:
                    return False, "需要提供解密密码"
                file_path = self._decrypt_backup(file_path, request.password)
            
            # 解压文件
            if backup_record.compression_type:
                file_path = self._decompress_backup(file_path, backup_record.compression_type)
            
            # 执行恢复
            success, message = self._restore_from_file(
                file_path, 
                backup_record.backup_type,
                request.restore_type,
                request.selected_items
            )
            
            if success:
                # 更新恢复统计
                backup_record.restore_count += 1
                backup_record.last_restored_at = datetime.utcnow()
                backup_record.last_restored_by = user_id
                self.db.commit()
                
                logger.info(f"备份恢复成功: {backup_record.backup_name}")
            
            return success, message
            
        except Exception as e:
            logger.error(f"恢复备份失败: {e}")
            return False, f"恢复备份失败: {str(e)}"
    
    def list_backups(self, backup_type: Optional[str] = None, 
                    limit: int = 100) -> List[BackupRecord]:
        """列出备份"""
        try:
            query = self.db.query(BackupRecord).order_by(BackupRecord.created_at.desc())
            
            if backup_type:
                query = query.filter(BackupRecord.backup_type == backup_type)
            
            return query.limit(limit).all()
            
        except Exception as e:
            logger.error(f"列出备份失败: {e}")
            return []
    
    def delete_backup(self, backup_id: int, user_id: int) -> Tuple[bool, str]:
        """删除备份"""
        try:
            backup_record = self.db.query(BackupRecord).filter(
                BackupRecord.id == backup_id
            ).first()
            
            if not backup_record:
                return False, "备份记录不存在"
            
            # 删除文件
            if os.path.exists(backup_record.file_path):
                os.remove(backup_record.file_path)
            
            # 删除记录
            self.db.delete(backup_record)
            self.db.commit()
            
            logger.info(f"备份删除成功: {backup_record.backup_name}")
            return True, "备份删除成功"
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除备份失败: {e}")
            return False, f"删除备份失败: {str(e)}"
    
    def cleanup_old_backups(self, days: int = 30) -> Tuple[int, int]:
        """清理过期备份"""
        try:
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            
            old_backups = self.db.query(BackupRecord).filter(
                BackupRecord.created_at < cutoff_date
            ).all()
            
            deleted_files = 0
            deleted_records = 0
            
            for backup in old_backups:
                try:
                    # 删除文件
                    if os.path.exists(backup.file_path):
                        os.remove(backup.file_path)
                        deleted_files += 1
                    
                    # 删除记录
                    self.db.delete(backup)
                    deleted_records += 1
                    
                except Exception as e:
                    logger.error(f"删除过期备份失败 {backup.id}: {e}")
            
            self.db.commit()
            
            logger.info(f"清理过期备份完成: 删除 {deleted_records} 条记录, {deleted_files} 个文件")
            return deleted_records, deleted_files
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"清理过期备份失败: {e}")
            return 0, 0
    
    def _backup_database(self, record: BackupRecord, request: BackupRequest) -> str:
        """备份数据库"""
        output_file = self.backup_dir / f"{record.backup_name}_database.sql"
        
        try:
            # 更新进度
            record.progress = 30
            self.db.commit()
            
            # 获取数据库连接信息
            from config.settings import settings
            db_url = settings.DATABASE_URL
            
            if db_url.startswith("sqlite"):
                # SQLite备份
                db_path = db_url.replace("sqlite:///", "")
                self._backup_sqlite(db_path, str(output_file))
            elif db_url.startswith("mysql"):
                # MySQL备份
                self._backup_mysql(db_url, str(output_file))
            elif db_url.startswith("postgresql"):
                # PostgreSQL备份
                self._backup_postgresql(db_url, str(output_file))
            else:
                raise ValueError(f"不支持的数据库类型: {db_url}")
            
            record.progress = 80
            self.db.commit()
            
            return str(output_file)
            
        except Exception as e:
            logger.error(f"数据库备份失败: {e}")
            raise
    
    def _backup_config(self, record: BackupRecord, request: BackupRequest) -> str:
        """备份配置"""
        output_file = self.backup_dir / f"{record.backup_name}_config.json"
        
        try:
            from models.system_config import SystemConfig
            
            # 获取所有配置
            configs = self.db.query(SystemConfig).filter(
                SystemConfig.is_active == True
            ).all()
            
            config_data = {
                'exported_at': datetime.utcnow().isoformat(),
                'total_configs': len(configs),
                'configs': []
            }
            
            for config in configs:
                config_info = {
                    'key': config.key,
                    'value': config.value,
                    'type': config.type,
                    'category': config.category,
                    'title': config.title,
                    'description': config.description,
                    'is_required': config.is_required,
                    'is_sensitive': config.is_sensitive,
                    'created_at': config.created_at.isoformat()
                }
                config_data['configs'].append(config_info)
            
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(config_data, f, ensure_ascii=False, indent=2, default=str)
            
            record.progress = 80
            self.db.commit()
            
            return str(output_file)
            
        except Exception as e:
            logger.error(f"配置备份失败: {e}")
            raise
    
    def _backup_logs(self, record: BackupRecord, request: BackupRequest) -> str:
        """备份日志"""
        output_file = self.backup_dir / f"{record.backup_name}_logs.tar.gz"
        
        try:
            # 查找日志文件
            log_files = []
            log_dirs = ["./logs", "./var/log"]
            
            for log_dir in log_dirs:
                if os.path.exists(log_dir):
                    for root, dirs, files in os.walk(log_dir):
                        for file in files:
                            if file.endswith(('.log', '.txt')):
                                log_files.append(os.path.join(root, file))
            
            # 创建tar.gz文件
            with tarfile.open(output_file, 'w:gz') as tar:
                for log_file in log_files:
                    if os.path.exists(log_file):
                        tar.add(log_file, arcname=os.path.relpath(log_file))
            
            record.progress = 80
            self.db.commit()
            
            return str(output_file)
            
        except Exception as e:
            logger.error(f"日志备份失败: {e}")
            raise
    
    def _backup_files(self, record: BackupRecord, request: BackupRequest) -> str:
        """备份文件"""
        output_file = self.backup_dir / f"{record.backup_name}_files.tar.gz"
        
        try:
            include_files = request.include_files or []
            exclude_files = request.exclude_files or []
            
            with tarfile.open(output_file, 'w:gz') as tar:
                for file_path in include_files:
                    if os.path.exists(file_path) and file_path not in exclude_files:
                        tar.add(file_path, arcname=os.path.relpath(file_path))
            
            record.progress = 80
            self.db.commit()
            
            return str(output_file)
            
        except Exception as e:
            logger.error(f"文件备份失败: {e}")
            raise
    
    def _backup_full(self, record: BackupRecord, request: BackupRequest) -> str:
        """完整备份"""
        output_file = self.backup_dir / f"{record.backup_name}_full.tar.gz"
        
        try:
            # 创建临时目录
            with tempfile.TemporaryDirectory() as temp_dir:
                temp_path = Path(temp_dir)
                
                # 备份数据库
                db_file = temp_path / "database.sql"
                self._backup_database_to_file(str(db_file))
                
                record.progress = 25
                self.db.commit()
                
                # 备份配置
                config_file = temp_path / "configs.json"
                self._backup_config_to_file(str(config_file))
                
                record.progress = 50
                self.db.commit()
                
                # 备份重要文件
                files_to_backup = [
                    "./logs",
                    "./uploads",
                    "./exports",
                    "./.env"
                ]
                
                # 创建完整备份包
                with tarfile.open(output_file, 'w:gz') as tar:
                    # 添加数据库和配置
                    tar.add(str(db_file), arcname="database.sql")
                    tar.add(str(config_file), arcname="configs.json")
                    
                    # 添加其他文件
                    for file_path in files_to_backup:
                        if os.path.exists(file_path):
                            tar.add(file_path, arcname=os.path.basename(file_path))
                
                record.progress = 80
                self.db.commit()
            
            return str(output_file)
            
        except Exception as e:
            logger.error(f"完整备份失败: {e}")
            raise
    
    def _backup_sqlite(self, db_path: str, output_file: str):
        """备份SQLite数据库"""
        try:
            # 使用.backup命令
            conn = sqlite3.connect(db_path)
            with open(output_file, 'w') as f:
                for line in conn.iterdump():
                    f.write('%s\n' % line)
            conn.close()
            
        except Exception as e:
            logger.error(f"SQLite备份失败: {e}")
            raise
    
    def _backup_mysql(self, db_url: str, output_file: str):
        """备份MySQL数据库"""
        try:
            # 解析连接信息
            import urllib.parse as urlparse
            parsed = urlparse.urlparse(db_url)
            
            cmd = [
                'mysqldump',
                '-h', parsed.hostname or 'localhost',
                '-P', str(parsed.port or 3306),
                '-u', parsed.username,
                f'-p{parsed.password}',
                parsed.path[1:]  # 移除开头的/
            ]
            
            with open(output_file, 'w') as f:
                subprocess.run(cmd, stdout=f, check=True)
                
        except Exception as e:
            logger.error(f"MySQL备份失败: {e}")
            raise
    
    def _backup_postgresql(self, db_url: str, output_file: str):
        """备份PostgreSQL数据库"""
        try:
            # 使用pg_dump
            cmd = ['pg_dump', db_url]
            
            with open(output_file, 'w') as f:
                subprocess.run(cmd, stdout=f, check=True)
                
        except Exception as e:
            logger.error(f"PostgreSQL备份失败: {e}")
            raise
    
    def _compress_backup(self, file_path: str, record: BackupRecord) -> str:
        """压缩备份文件"""
        try:
            compressed_file = file_path + ".gz"
            
            with open(file_path, 'rb') as f_in:
                with gzip.open(compressed_file, 'wb') as f_out:
                    shutil.copyfileobj(f_in, f_out)
            
            # 删除原文件
            os.remove(file_path)
            
            record.compression_type = "gzip"
            
            return compressed_file
            
        except Exception as e:
            logger.error(f"压缩备份失败: {e}")
            raise
    
    def _encrypt_backup(self, file_path: str, password: str, record: BackupRecord) -> str:
        """加密备份文件"""
        try:
            # 生成密钥
            key = self._derive_key(password)
            fernet = Fernet(key)
            
            encrypted_file = file_path + ".enc"
            
            with open(file_path, 'rb') as f_in:
                data = f_in.read()
                encrypted_data = fernet.encrypt(data)
                
                with open(encrypted_file, 'wb') as f_out:
                    f_out.write(encrypted_data)
            
            # 删除原文件
            os.remove(file_path)
            
            record.encryption_algorithm = "Fernet"
            
            return encrypted_file
            
        except Exception as e:
            logger.error(f"加密备份失败: {e}")
            raise
    
    def _decrypt_backup(self, file_path: str, password: str) -> str:
        """解密备份文件"""
        try:
            key = self._derive_key(password)
            fernet = Fernet(key)
            
            decrypted_file = file_path.replace(".enc", "")
            
            with open(file_path, 'rb') as f_in:
                encrypted_data = f_in.read()
                decrypted_data = fernet.decrypt(encrypted_data)
                
                with open(decrypted_file, 'wb') as f_out:
                    f_out.write(decrypted_data)
            
            return decrypted_file
            
        except Exception as e:
            logger.error(f"解密备份失败: {e}")
            raise
    
    def _derive_key(self, password: str) -> bytes:
        """从密码派生密钥"""
        import base64
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
        
        # 使用固定盐值（生产环境应该使用随机盐值并存储）
        salt = b"backup_salt_12345"
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        
        key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
        return key
    
    def _calculate_checksum(self, file_path: str) -> str:
        """计算文件校验和"""
        try:
            hash_sha256 = hashlib.sha256()
            
            with open(file_path, 'rb') as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_sha256.update(chunk)
            
            return hash_sha256.hexdigest()
            
        except Exception as e:
            logger.error(f"计算校验和失败: {e}")
            return ""
    
    def _verify_checksum(self, file_path: str, expected_checksum: str) -> bool:
        """验证文件校验和"""
        try:
            actual_checksum = self._calculate_checksum(file_path)
            return actual_checksum == expected_checksum
            
        except Exception as e:
            logger.error(f"验证校验和失败: {e}")
            return False
    
    def _restore_from_file(self, file_path: str, backup_type: str, 
                          restore_type: str, selected_items: Optional[List[str]]) -> Tuple[bool, str]:
        """从文件恢复"""
        try:
            if backup_type == "database":
                return self._restore_database(file_path)
            elif backup_type == "config":
                return self._restore_config(file_path)
            elif backup_type == "logs":
                return self._restore_logs(file_path)
            elif backup_type == "files":
                return self._restore_files(file_path, selected_items)
            elif backup_type == "full":
                return self._restore_full(file_path, restore_type, selected_items)
            else:
                return False, f"不支持的备份类型: {backup_type}"
                
        except Exception as e:
            logger.error(f"文件恢复失败: {e}")
            return False, f"文件恢复失败: {str(e)}"
    
    def _restore_database(self, file_path: str) -> Tuple[bool, str]:
        """恢复数据库"""
        try:
            from config.settings import settings
            db_url = settings.DATABASE_URL
            
            if db_url.startswith("sqlite"):
                # SQLite恢复
                db_path = db_url.replace("sqlite:///", "")
                
                # 备份当前数据库
                backup_current = f"{db_path}.backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                shutil.copy2(db_path, backup_current)
                
                # 执行恢复
                conn = sqlite3.connect(db_path)
                with open(file_path, 'r') as f:
                    sql_script = f.read()
                conn.executescript(sql_script)
                conn.close()
                
                return True, "数据库恢复成功"
            else:
                return False, "暂不支持此数据库类型的恢复"
                
        except Exception as e:
            logger.error(f"数据库恢复失败: {e}")
            return False, f"数据库恢复失败: {str(e)}"
    
    def _restore_config(self, file_path: str) -> Tuple[bool, str]:
        """恢复配置"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                config_data = json.load(f)
            
            from models.system_config import SystemConfig
            
            restored_count = 0
            
            for config_info in config_data['configs']:
                existing = self.db.query(SystemConfig).filter(
                    SystemConfig.key == config_info['key']
                ).first()
                
                if existing:
                    # 更新现有配置
                    existing.value = config_info['value']
                    existing.updated_at = datetime.utcnow()
                else:
                    # 创建新配置
                    new_config = SystemConfig(
                        key=config_info['key'],
                        value=config_info['value'],
                        type=config_info['type'],
                        category=config_info['category'],
                        title=config_info['title'],
                        description=config_info.get('description'),
                        is_required=config_info.get('is_required', False),
                        is_sensitive=config_info.get('is_sensitive', False),
                        created_by=1  # 系统用户
                    )
                    self.db.add(new_config)
                
                restored_count += 1
            
            self.db.commit()
            
            return True, f"配置恢复成功，恢复了 {restored_count} 个配置项"
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"配置恢复失败: {e}")
            return False, f"配置恢复失败: {str(e)}"
    
    def _restore_logs(self, file_path: str) -> Tuple[bool, str]:
        """恢复日志"""
        try:
            # 解压日志文件到logs目录
            with tarfile.open(file_path, 'r:gz') as tar:
                tar.extractall("./logs_restored")
            
            return True, "日志恢复成功，文件保存到 logs_restored 目录"
            
        except Exception as e:
            logger.error(f"日志恢复失败: {e}")
            return False, f"日志恢复失败: {str(e)}"
    
    def _restore_files(self, file_path: str, selected_items: Optional[List[str]]) -> Tuple[bool, str]:
        """恢复文件"""
        try:
            with tarfile.open(file_path, 'r:gz') as tar:
                if selected_items:
                    for item in selected_items:
                        tar.extract(item, "./")
                else:
                    tar.extractall("./")
            
            return True, "文件恢复成功"
            
        except Exception as e:
            logger.error(f"文件恢复失败: {e}")
            return False, f"文件恢复失败: {str(e)}"
    
    def _restore_full(self, file_path: str, restore_type: str, 
                     selected_items: Optional[List[str]]) -> Tuple[bool, str]:
        """恢复完整备份"""
        try:
            # 解压到临时目录
            with tempfile.TemporaryDirectory() as temp_dir:
                with tarfile.open(file_path, 'r:gz') as tar:
                    tar.extractall(temp_dir)
                
                results = []
                
                # 恢复数据库
                db_file = os.path.join(temp_dir, "database.sql")
                if os.path.exists(db_file):
                    success, message = self._restore_database(db_file)
                    results.append(f"数据库: {message}")
                
                # 恢复配置
                config_file = os.path.join(temp_dir, "configs.json")
                if os.path.exists(config_file):
                    success, message = self._restore_config(config_file)
                    results.append(f"配置: {message}")
                
                # 恢复其他文件
                for item in os.listdir(temp_dir):
                    item_path = os.path.join(temp_dir, item)
                    if os.path.isdir(item_path) and item not in ["database.sql", "configs.json"]:
                        target_path = os.path.join("./", item)
                        if os.path.exists(target_path):
                            shutil.rmtree(target_path)
                        shutil.copytree(item_path, target_path)
                        results.append(f"目录 {item}: 恢复成功")
                
                return True, "完整恢复成功：" + "; ".join(results)
                
        except Exception as e:
            logger.error(f"完整恢复失败: {e}")
            return False, f"完整恢复失败: {str(e)}"


# 辅助函数
def get_backup_manager(db: Session) -> BackupManager:
    """获取备份管理器实例"""
    return BackupManager(db)