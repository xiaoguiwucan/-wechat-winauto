"""
日志管理工具

提供日志配置、日志查询、日志分析等功能。
"""

import os
import re
import gzip
import logging
import logging.handlers
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Tuple, Iterator
from pathlib import Path
import json
from collections import defaultdict, Counter
from sqlalchemy.orm import Session

from models.system_config import LogConfig
from schemas.system_config import LogLevel, LogQuery, LogEntry, LogFile

logger = logging.getLogger(__name__)


class LogManager:
    """日志管理器"""
    
    def __init__(self, db: Session):
        self.db = db
        self.loggers = {}
        self.log_configs = {}
        self._load_log_configs()
    
    def _load_log_configs(self):
        """加载日志配置"""
        try:
            configs = self.db.query(LogConfig).filter(
                LogConfig.is_enabled == True
            ).all()
            
            for config in configs:
                self.log_configs[config.logger_name] = config
                if config.logger_name not in self.loggers:
                    self._setup_logger(config)
                    
        except Exception as e:
            logger.error(f"加载日志配置失败: {e}")
    
    def _setup_logger(self, config: LogConfig):
        """设置日志器"""
        try:
            # 获取或创建日志器
            log = logging.getLogger(config.logger_name)
            log.setLevel(getattr(logging, config.level))
            
            # 清除现有处理器
            for handler in log.handlers[:]:
                log.removeHandler(handler)
            
            # 创建格式器
            formatter = logging.Formatter(
                config.format_string,
                datefmt=config.date_format or "%Y-%m-%d %H:%M:%S"
            )
            
            # 控制台处理器
            if config.is_console_output:
                console_handler = logging.StreamHandler()
                console_handler.setFormatter(formatter)
                log.addHandler(console_handler)
            
            # 文件处理器
            if config.is_file_output and config.file_path:
                # 确保日志目录存在
                log_dir = os.path.dirname(config.file_path)
                os.makedirs(log_dir, exist_ok=True)
                
                # 轮转文件处理器
                file_handler = logging.handlers.RotatingFileHandler(
                    config.file_path,
                    maxBytes=config.max_file_size,
                    backupCount=config.backup_count,
                    encoding='utf-8'
                )
                file_handler.setFormatter(formatter)
                log.addHandler(file_handler)
            
            # 存储日志器
            self.loggers[config.logger_name] = log
            
            logger.info(f"日志器设置成功: {config.logger_name}")
            
        except Exception as e:
            logger.error(f"设置日志器失败 {config.logger_name}: {e}")
    
    def get_logger(self, name: str) -> logging.Logger:
        """获取日志器"""
        if name not in self.loggers:
            # 尝试从配置创建
            config = self.log_configs.get(name)
            if config:
                self._setup_logger(config)
            else:
                # 使用默认配置
                return logging.getLogger(name)
        
        return self.loggers.get(name, logging.getLogger(name))
    
    def create_log_config(self, config_data: Dict[str, Any]) -> bool:
        """创建日志配置"""
        try:
            # 检查是否已存在
            existing = self.db.query(LogConfig).filter(
                LogConfig.logger_name == config_data['logger_name']
            ).first()
            
            if existing:
                logger.warning(f"日志配置已存在: {config_data['logger_name']}")
                return False
            
            # 创建配置
            log_config = LogConfig(
                logger_name=config_data['logger_name'],
                level=config_data['level'],
                file_path=config_data.get('file_path'),
                max_file_size=config_data.get('max_file_size', 10485760),
                backup_count=config_data.get('backup_count', 5),
                format_string=config_data.get('format_string', 
                    "%(asctime)s - %(name)s - %(levelname)s - %(message)s"),
                date_format=config_data.get('date_format'),
                filter_rules=config_data.get('filter_rules'),
                is_enabled=config_data.get('is_enabled', True),
                is_console_output=config_data.get('is_console_output', True),
                is_file_output=config_data.get('is_file_output', True)
            )
            
            self.db.add(log_config)
            self.db.commit()
            
            # 设置日志器
            self.log_configs[log_config.logger_name] = log_config
            self._setup_logger(log_config)
            
            logger.info(f"日志配置创建成功: {config_data['logger_name']}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建日志配置失败: {e}")
            return False
    
    def update_log_config(self, logger_name: str, updates: Dict[str, Any]) -> bool:
        """更新日志配置"""
        try:
            config = self.db.query(LogConfig).filter(
                LogConfig.logger_name == logger_name
            ).first()
            
            if not config:
                logger.error(f"日志配置不存在: {logger_name}")
                return False
            
            # 更新字段
            for field, value in updates.items():
                if hasattr(config, field):
                    setattr(config, field, value)
            
            config.updated_at = datetime.utcnow()
            
            self.db.commit()
            
            # 重新设置日志器
            self.log_configs[logger_name] = config
            self._setup_logger(config)
            
            logger.info(f"日志配置更新成功: {logger_name}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新日志配置失败: {e}")
            return False
    
    def delete_log_config(self, logger_name: str) -> bool:
        """删除日志配置"""
        try:
            config = self.db.query(LogConfig).filter(
                LogConfig.logger_name == logger_name
            ).first()
            
            if not config:
                return False
            
            self.db.delete(config)
            self.db.commit()
            
            # 清除日志器
            if logger_name in self.loggers:
                del self.loggers[logger_name]
            if logger_name in self.log_configs:
                del self.log_configs[logger_name]
            
            logger.info(f"日志配置删除成功: {logger_name}")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除日志配置失败: {e}")
            return False
    
    def get_log_files(self, logger_name: Optional[str] = None) -> List[LogFile]:
        """获取日志文件列表"""
        try:
            log_files = []
            
            if logger_name:
                configs = [self.log_configs.get(logger_name)]
            else:
                configs = list(self.log_configs.values())
            
            for config in configs:
                if not config or not config.file_path:
                    continue
                
                # 主日志文件
                if os.path.exists(config.file_path):
                    stat = os.stat(config.file_path)
                    log_files.append(LogFile(
                        name=os.path.basename(config.file_path),
                        path=config.file_path,
                        size=stat.st_size,
                        created_at=datetime.fromtimestamp(stat.st_ctime),
                        modified_at=datetime.fromtimestamp(stat.st_mtime),
                        lines_count=self._count_lines(config.file_path)
                    ))
                
                # 轮转文件
                log_dir = os.path.dirname(config.file_path)
                base_name = os.path.basename(config.file_path)
                
                for i in range(1, config.backup_count + 1):
                    backup_file = os.path.join(log_dir, f"{base_name}.{i}")
                    if os.path.exists(backup_file):
                        stat = os.stat(backup_file)
                        log_files.append(LogFile(
                            name=os.path.basename(backup_file),
                            path=backup_file,
                            size=stat.st_size,
                            created_at=datetime.fromtimestamp(stat.st_ctime),
                            modified_at=datetime.fromtimestamp(stat.st_mtime),
                            lines_count=self._count_lines(backup_file)
                        ))
            
            return sorted(log_files, key=lambda x: x.modified_at, reverse=True)
            
        except Exception as e:
            logger.error(f"获取日志文件列表失败: {e}")
            return []
    
    def query_logs(self, query: LogQuery) -> List[LogEntry]:
        """查询日志"""
        try:
            log_entries = []
            
            # 获取要查询的日志文件
            if query.logger_name:
                config = self.log_configs.get(query.logger_name)
                if not config or not config.file_path:
                    return []
                log_files = [config.file_path]
            else:
                log_files = []
                for config in self.log_configs.values():
                    if config.file_path and os.path.exists(config.file_path):
                        log_files.append(config.file_path)
            
            # 解析日志文件
            for log_file in log_files:
                entries = self._parse_log_file(log_file, query)
                log_entries.extend(entries)
            
            # 排序和限制
            log_entries.sort(key=lambda x: x.timestamp, reverse=True)
            
            # 应用偏移和限制
            start = query.offset
            end = start + query.limit
            
            return log_entries[start:end]
            
        except Exception as e:
            logger.error(f"查询日志失败: {e}")
            return []
    
    def _parse_log_file(self, file_path: str, query: LogQuery) -> List[LogEntry]:
        """解析日志文件"""
        entries = []
        
        try:
            # 日志格式解析正则
            log_pattern = re.compile(
                r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),?\d* - (\w+) - (\w+) - (.+)'
            )
            
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if not line:
                        continue
                    
                    match = log_pattern.match(line)
                    if not match:
                        continue
                    
                    timestamp_str, logger_name, level, message = match.groups()
                    
                    try:
                        timestamp = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
                    
                    # 应用过滤条件
                    if query.start_time and timestamp < query.start_time:
                        continue
                    if query.end_time and timestamp > query.end_time:
                        continue
                    if query.level and level != query.level.value:
                        continue
                    if query.keyword and query.keyword.lower() not in message.lower():
                        continue
                    
                    entry = LogEntry(
                        timestamp=timestamp,
                        logger_name=logger_name,
                        level=level,
                        message=message,
                        file_path=file_path,
                        line_number=line_num
                    )
                    
                    entries.append(entry)
            
        except Exception as e:
            logger.error(f"解析日志文件失败 {file_path}: {e}")
        
        return entries
    
    def analyze_logs(self, query: LogQuery) -> Dict[str, Any]:
        """分析日志"""
        try:
            entries = self.query_logs(query)
            
            if not entries:
                return {
                    'total_entries': 0,
                    'level_distribution': {},
                    'logger_distribution': {},
                    'error_patterns': [],
                    'time_distribution': {}
                }
            
            # 统计分析
            level_counts = Counter()
            logger_counts = Counter()
            hour_counts = Counter()
            error_messages = []
            
            for entry in entries:
                level_counts[entry.level] += 1
                logger_counts[entry.logger_name] += 1
                hour_counts[entry.timestamp.hour] += 1
                
                if entry.level in ['ERROR', 'CRITICAL']:
                    error_messages.append(entry.message)
            
            # 错误模式分析
            error_patterns = self._analyze_error_patterns(error_messages)
            
            # 时间分布
            time_distribution = {
                str(hour): count for hour, count in sorted(hour_counts.items())
            }
            
            return {
                'total_entries': len(entries),
                'level_distribution': dict(level_counts),
                'logger_distribution': dict(logger_counts),
                'error_patterns': error_patterns,
                'time_distribution': time_distribution,
                'analysis_period': {
                    'start': min(entry.timestamp for entry in entries),
                    'end': max(entry.timestamp for entry in entries)
                }
            }
            
        except Exception as e:
            logger.error(f"分析日志失败: {e}")
            return {}
    
    def _analyze_error_patterns(self, error_messages: List[str], top_n: int = 10) -> List[Dict[str, Any]]:
        """分析错误模式"""
        try:
            # 提取错误关键词
            pattern_counts = Counter()
            
            for message in error_messages:
                # 简单的关键词提取
                words = re.findall(r'\b\w+\b', message.lower())
                for word in words:
                    if len(word) > 3 and word not in ['error', 'failed', 'exception']:
                        pattern_counts[word] += 1
            
            # 返回最常见的模式
            patterns = []
            for pattern, count in pattern_counts.most_common(top_n):
                patterns.append({
                    'pattern': pattern,
                    'count': count,
                    'percentage': round(count / len(error_messages) * 100, 2)
                })
            
            return patterns
            
        except Exception as e:
            logger.error(f"分析错误模式失败: {e}")
            return []
    
    def _count_lines(self, file_path: str) -> Optional[int]:
        """统计文件行数"""
        try:
            with open(file_path, 'rb') as f:
                count = sum(1 for _ in f)
            return count
        except Exception:
            return None
    
    def export_logs(self, query: LogQuery, format_type: str = "json") -> str:
        """导出日志"""
        try:
            entries = self.query_logs(query)
            
            if format_type.lower() == "csv":
                import csv
                import io
                
                output = io.StringIO()
                writer = csv.writer(output)
                writer.writerow(['Timestamp', 'Logger', 'Level', 'Message'])
                
                for entry in entries:
                    writer.writerow([
                        entry.timestamp.isoformat(),
                        entry.logger_name,
                        entry.level,
                        entry.message
                    ])
                
                return output.getvalue()
            
            else:  # JSON格式
                data = {
                    'exported_at': datetime.utcnow().isoformat(),
                    'query': query.model_dump(),
                    'total_entries': len(entries),
                    'entries': []
                }
                
                for entry in entries:
                    data['entries'].append({
                        'timestamp': entry.timestamp.isoformat(),
                        'logger_name': entry.logger_name,
                        'level': entry.level,
                        'message': entry.message,
                        'file_path': entry.file_path,
                        'line_number': entry.line_number
                    })
                
                return json.dumps(data, ensure_ascii=False, indent=2)
                
        except Exception as e:
            logger.error(f"导出日志失败: {e}")
            return ""
    
    def cleanup_old_logs(self, days: int = 30) -> Tuple[int, int]:
        """清理旧日志文件"""
        try:
            cutoff_date = datetime.now() - timedelta(days=days)
            deleted_files = 0
            freed_bytes = 0
            
            for config in self.log_configs.values():
                if not config.file_path:
                    continue
                
                log_dir = os.path.dirname(config.file_path)
                if not os.path.exists(log_dir):
                    continue
                
                # 查找旧的轮转文件
                for file_name in os.listdir(log_dir):
                    file_path = os.path.join(log_dir, file_name)
                    
                    if not os.path.isfile(file_path):
                        continue
                    
                    # 检查文件修改时间
                    try:
                        mtime = datetime.fromtimestamp(os.path.getmtime(file_path))
                        if mtime < cutoff_date:
                            file_size = os.path.getsize(file_path)
                            os.remove(file_path)
                            deleted_files += 1
                            freed_bytes += file_size
                            logger.info(f"删除旧日志文件: {file_path}")
                    except Exception as e:
                        logger.error(f"删除日志文件失败 {file_path}: {e}")
            
            return deleted_files, freed_bytes
            
        except Exception as e:
            logger.error(f"清理旧日志失败: {e}")
            return 0, 0
    
    def get_log_statistics(self) -> Dict[str, Any]:
        """获取日志统计信息"""
        try:
            stats = {
                'total_loggers': len(self.log_configs),
                'active_loggers': sum(1 for c in self.log_configs.values() if c.is_enabled),
                'total_log_files': 0,
                'total_log_size': 0,
                'log_levels': Counter(),
                'latest_entries': []
            }
            
            # 统计日志文件
            log_files = self.get_log_files()
            stats['total_log_files'] = len(log_files)
            stats['total_log_size'] = sum(f.size for f in log_files)
            
            # 统计最近的日志级别分布
            recent_query = LogQuery(
                start_time=datetime.now() - timedelta(hours=24),
                limit=1000
            )
            
            recent_entries = self.query_logs(recent_query)
            for entry in recent_entries:
                stats['log_levels'][entry.level] += 1
            
            # 最新的错误日志
            error_query = LogQuery(
                level=LogLevel.ERROR,
                limit=10
            )
            
            error_entries = self.query_logs(error_query)
            stats['latest_errors'] = [
                {
                    'timestamp': entry.timestamp.isoformat(),
                    'logger': entry.logger_name,
                    'message': entry.message[:200] + '...' if len(entry.message) > 200 else entry.message
                }
                for entry in error_entries
            ]
            
            return stats
            
        except Exception as e:
            logger.error(f"获取日志统计失败: {e}")
            return {}
    
    def reload_configs(self):
        """重新加载日志配置"""
        try:
            self._load_log_configs()
            logger.info("日志配置重新加载成功")
        except Exception as e:
            logger.error(f"重新加载日志配置失败: {e}")


class LogRotationManager:
    """日志轮转管理器"""
    
    def __init__(self, log_manager: LogManager):
        self.log_manager = log_manager
    
    def rotate_logs(self, logger_name: Optional[str] = None) -> Dict[str, Any]:
        """手动轮转日志"""
        try:
            results = {}
            
            if logger_name:
                configs = [self.log_manager.log_configs.get(logger_name)]
            else:
                configs = list(self.log_manager.log_configs.values())
            
            for config in configs:
                if not config or not config.file_path:
                    continue
                
                try:
                    # 获取日志器
                    log = self.log_manager.get_logger(config.logger_name)
                    
                    # 执行轮转
                    for handler in log.handlers:
                        if isinstance(handler, logging.handlers.RotatingFileHandler):
                            handler.doRollover()
                    
                    results[config.logger_name] = "轮转成功"
                    
                except Exception as e:
                    results[config.logger_name] = f"轮转失败: {str(e)}"
            
            return results
            
        except Exception as e:
            logger.error(f"轮转日志失败: {e}")
            return {}
    
    def compress_old_logs(self, logger_name: Optional[str] = None) -> Dict[str, Any]:
        """压缩旧日志文件"""
        try:
            results = {}
            
            if logger_name:
                configs = [self.log_manager.log_configs.get(logger_name)]
            else:
                configs = list(self.log_manager.log_configs.values())
            
            for config in configs:
                if not config or not config.file_path:
                    continue
                
                log_dir = os.path.dirname(config.file_path)
                base_name = os.path.basename(config.file_path)
                compressed_count = 0
                
                try:
                    for i in range(1, config.backup_count + 1):
                        backup_file = os.path.join(log_dir, f"{base_name}.{i}")
                        compressed_file = f"{backup_file}.gz"
                        
                        if os.path.exists(backup_file) and not os.path.exists(compressed_file):
                            with open(backup_file, 'rb') as f_in:
                                with gzip.open(compressed_file, 'wb') as f_out:
                                    f_out.writelines(f_in)
                            
                            os.remove(backup_file)
                            compressed_count += 1
                    
                    results[config.logger_name] = f"压缩了 {compressed_count} 个文件"
                    
                except Exception as e:
                    results[config.logger_name] = f"压缩失败: {str(e)}"
            
            return results
            
        except Exception as e:
            logger.error(f"压缩旧日志失败: {e}")
            return {}


# 全局日志管理器实例
def get_log_manager(db: Session) -> LogManager:
    """获取日志管理器实例"""
    return LogManager(db)


def get_log_rotation_manager(log_manager: LogManager) -> LogRotationManager:
    """获取日志轮转管理器实例"""
    return LogRotationManager(log_manager)