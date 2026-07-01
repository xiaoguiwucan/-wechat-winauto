"""
自动添加好友配置管理器

管理自动添加好友功能的配置和历史记录，使用JSON文件存储。
"""

import json
import os
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional

from utils.datetime_utc import ensure_utc_aware, parse_iso_string_to_utc

logger = logging.getLogger(__name__)

# 配置文件路径（程序当前工作目录）
CONFIG_FILE_PATH = Path(".auto_add_friends_config.json")

# 按手机号/微信号添加好友的历史记录分组键
HISTORY_BUCKET_IDENTIFIER = "__by_identifier__"


class AutoAddFriendsConfigManager:
    """自动添加好友配置管理器"""
    
    def __init__(self, config_file_path: Optional[Path] = None):
        """
        初始化配置管理器
        
        Args:
            config_file_path: 配置文件路径，默认为 .auto_add_friends_config.json
        """
        self.config_file_path = config_file_path or CONFIG_FILE_PATH
    
    def _get_default_task(self) -> Dict[str, Any]:
        """获取默认任务状态"""
        return {
            "status": "idle",
            "stop_requested": False,
            "started_at": None,
            "updated_at": None,
            "request_snapshot": None,
            "progress": {
                "total": 0,
                "processed": 0,
                "success": 0,
                "failed": 0,
                "current_item": None,
            },
        }

    def _get_default_config(self) -> Dict[str, Any]:
        """获取默认配置"""
        return {
            "config": {
                "add_mode": "phone",
                "groups": [],
                "identifiers": [],
                "greeting_message": "",
                "excluded_contacts": [],
                "interval_minutes": 5,
                "remark": "",
                "tag": "",
                "time_windows": [],
            },
            "history": {},
            "task": self._get_default_task(),
        }
    
    def load_config(self) -> Dict[str, Any]:
        """
        加载配置文件
        
        Returns:
            配置字典，包含 config 和 history
        """
        try:
            if not self.config_file_path.exists():
                logger.info(f"配置文件不存在，创建默认配置: {self.config_file_path}")
                default_config = self._get_default_config()
                self._save_config_internal(default_config)
                return default_config
            
            with open(self.config_file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # 确保数据结构完整
            if "config" not in data:
                data["config"] = self._get_default_config()["config"]
            if "history" not in data:
                data["history"] = {}
            if "task" not in data:
                data["task"] = self._get_default_task()
            default_config = self._get_default_config()["config"]
            for key, value in default_config.items():
                data["config"].setdefault(key, value)
            default_task = self._get_default_task()
            for key, value in default_task.items():
                if key == "progress":
                    data["task"].setdefault("progress", default_task["progress"])
                else:
                    data["task"].setdefault(key, value)
            
            return data
        except json.JSONDecodeError as e:
            logger.error(f"配置文件JSON格式错误: {e}，使用默认配置")
            default_config = self._get_default_config()
            self._save_config_internal(default_config)
            return default_config
        except Exception as e:
            logger.error(f"加载配置文件失败: {e}")
            return self._get_default_config()
    
    def _save_config_internal(self, config_data: Dict[str, Any]) -> bool:
        """
        内部保存配置方法
        
        Args:
            config_data: 配置数据
            
        Returns:
            是否保存成功
        """
        try:
            # 确保目录存在
            self.config_file_path.parent.mkdir(parents=True, exist_ok=True)
            
            # 写入文件（使用临时文件确保原子性）
            temp_file = str(self.config_file_path) + ".tmp"
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(config_data, f, ensure_ascii=False, indent=2)
            
            # 原子性替换
            if os.name == 'nt':  # Windows
                if self.config_file_path.exists():
                    os.remove(self.config_file_path)
                os.rename(temp_file, str(self.config_file_path))
            else:  # Unix/Linux
                os.replace(temp_file, str(self.config_file_path))
            
            return True
        except Exception as e:
            logger.error(f"保存配置文件失败: {e}")
            # 清理临时文件
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            except:
                pass
            return False
    
    def save_config(self, config_data: Dict[str, Any]) -> bool:
        """
        保存配置
        
        Args:
            config_data: 配置数据，应包含 config 和 history
            
        Returns:
            是否保存成功
        """
        return self._save_config_internal(config_data)
    
    def save_config_only(self, config: Dict[str, Any]) -> bool:
        """
        只保存配置部分（不修改历史）
        
        Args:
            config: 配置数据，包含 groups, greeting_message, excluded_contacts, interval_minutes
            
        Returns:
            是否保存成功
        """
        try:
            current_data = self.load_config()
            current_data["config"] = config
            return self._save_config_internal(current_data)
        except Exception as e:
            logger.error(f"保存配置失败: {e}")
            return False
    
    def add_history_entry(
        self, 
        group_name: str, 
        friend_name: str, 
        success: bool
    ) -> bool:
        """
        添加历史记录
        
        Args:
            group_name: 群组/私聊名称
            friend_name: 好友名称
            success: 是否成功
            
        Returns:
            是否添加成功
        """
        try:
            logger.debug(f"开始添加历史记录: 群组={group_name}, 好友={friend_name}, 成功={success}")
            current_data = self.load_config()
            logger.debug(f"成功加载配置文件")
            
            # 确保 history 中存在该群组
            if group_name not in current_data["history"]:
                current_data["history"][group_name] = []
            
            # 添加历史记录
            entry = {
                "friend_name": friend_name,
                "success": success,
                "timestamp": datetime.now().isoformat()
            }
            
            current_data["history"][group_name].append(entry)
            logger.debug(f"已添加历史记录条目，准备保存配置")
            
            result = self._save_config_internal(current_data)
            if result:
                logger.debug(f"成功保存历史记录: 群组={group_name}, 好友={friend_name}")
            else:
                logger.warning(f"保存历史记录失败: 群组={group_name}, 好友={friend_name}")
            return result
        except Exception as e:
            logger.error(f"添加历史记录失败: 群组={group_name}, 好友={friend_name}, 错误={e}", exc_info=True)
            return False
    
    def get_history(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        获取历史记录
        
        Returns:
            历史记录字典，key为群组名，value为历史记录列表
        """
        try:
            data = self.load_config()
            return data.get("history", {})
        except Exception as e:
            logger.error(f"获取历史记录失败: {e}")
            return {}

    def clear_history(self) -> bool:
        """清空全部添加好友历史记录"""
        try:
            current_data = self.load_config()
            current_data["history"] = {}
            return self._save_config_internal(current_data)
        except Exception as e:
            logger.error(f"清空历史记录失败: {e}")
            return False

    def count_history(
        self,
        start: datetime,
        end: datetime,
        *,
        success_only: bool = True,
    ) -> int:
        start_utc = ensure_utc_aware(start)
        end_utc = ensure_utc_aware(end)
        if start_utc is None or end_utc is None:
            return 0

        count = 0
        for entries in self.get_history().values():
            for entry in entries:
                if success_only and not entry.get("success", False):
                    continue
                ts = parse_iso_string_to_utc(entry.get("timestamp"))
                if ts is None:
                    continue
                if start_utc <= ts < end_utc:
                    count += 1
        return count
    
    def get_config(self) -> Dict[str, Any]:
        """
        获取配置部分
        
        Returns:
            配置字典，包含 groups, greeting_message, excluded_contacts, interval_minutes
        """
        try:
            data = self.load_config()
            return data.get("config", self._get_default_config()["config"])
        except Exception as e:
            logger.error(f"获取配置失败: {e}")
            return self._get_default_config()["config"]

    def get_task(self) -> Dict[str, Any]:
        """获取当前任务状态"""
        try:
            data = self.load_config()
            return data.get("task", self._get_default_task())
        except Exception as e:
            logger.error(f"获取任务状态失败: {e}")
            return self._get_default_task()

    def save_task(self, task: Dict[str, Any]) -> bool:
        """保存任务状态（保留 config 与 history）"""
        try:
            current_data = self.load_config()
            current_data["task"] = task
            return self._save_config_internal(current_data)
        except Exception as e:
            logger.error(f"保存任务状态失败: {e}")
            return False

    def update_task(self, **updates) -> bool:
        """部分更新任务状态"""
        try:
            task = self.get_task()
            for key, value in updates.items():
                if key == "progress" and isinstance(value, dict):
                    task.setdefault("progress", {})
                    task["progress"].update(value)
                else:
                    task[key] = value
            return self.save_task(task)
        except Exception as e:
            logger.error(f"更新任务状态失败: {e}")
            return False

    def reset_task(self) -> bool:
        """重置任务为 idle"""
        return self.save_task(self._get_default_task())

    def was_processed_in_task(
        self,
        bucket: str,
        friend_name: str,
        task_started_at: Optional[str],
    ) -> bool:
        """检查联系人在当前任务开始后是否已有历史记录"""
        if not task_started_at:
            return False
        started = parse_iso_string_to_utc(task_started_at)
        if started is None:
            return False
        for entry in self.get_history().get(bucket, []):
            if entry.get("friend_name") != friend_name:
                continue
            ts = parse_iso_string_to_utc(entry.get("timestamp"))
            if ts is not None and ts >= started:
                return True
        return False


# 全局单例实例
_config_manager_instance: Optional[AutoAddFriendsConfigManager] = None


def get_auto_add_friends_config_manager() -> AutoAddFriendsConfigManager:
    """
    获取配置管理器单例
    
    Returns:
        配置管理器实例
    """
    global _config_manager_instance
    if _config_manager_instance is None:
        _config_manager_instance = AutoAddFriendsConfigManager()
    return _config_manager_instance

