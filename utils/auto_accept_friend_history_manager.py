"""
自动通过好友验证历史记录管理器，使用 JSON 文件存储。
"""

import json
import os
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.datetime_utc import ensure_utc_aware, parse_iso_string_to_utc

logger = logging.getLogger(__name__)

HISTORY_FILE_PATH = Path(".auto_accept_friend_history.json")


class AutoAcceptFriendHistoryManager:
    """自动通过好友验证历史管理器"""

    def __init__(self, history_file_path: Optional[Path] = None):
        self.history_file_path = history_file_path or HISTORY_FILE_PATH

    def _get_default_data(self) -> Dict[str, Any]:
        return {"history": []}

    def load_data(self) -> Dict[str, Any]:
        try:
            if not self.history_file_path.exists():
                default_data = self._get_default_data()
                self._save_internal(default_data)
                return default_data

            with open(self.history_file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "history" not in data:
                data["history"] = []
            return data
        except json.JSONDecodeError as e:
            logger.error(f"自动验证历史 JSON 格式错误: {e}")
            default_data = self._get_default_data()
            self._save_internal(default_data)
            return default_data
        except Exception as e:
            logger.error(f"加载自动验证历史失败: {e}")
            return self._get_default_data()

    def _save_internal(self, data: Dict[str, Any]) -> bool:
        temp_file = str(self.history_file_path) + ".tmp"
        try:
            self.history_file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            if os.name == "nt":
                if self.history_file_path.exists():
                    os.remove(self.history_file_path)
                os.rename(temp_file, str(self.history_file_path))
            else:
                os.replace(temp_file, str(self.history_file_path))
            return True
        except Exception as e:
            logger.error(f"保存自动验证历史失败: {e}")
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            except OSError:
                pass
            return False

    def add_history_entry(
        self,
        friend_name: str,
        success: bool = True,
        config_id: Optional[int] = None,
    ) -> bool:
        try:
            data = self.load_data()
            entry = {
                "friend_name": friend_name,
                "success": success,
                "timestamp": datetime.now().astimezone().isoformat(),
            }
            if config_id is not None:
                entry["config_id"] = config_id
            data["history"].append(entry)
            return self._save_internal(data)
        except Exception as e:
            logger.error(f"添加自动验证历史失败: {e}", exc_info=True)
            return False

    def get_history(self) -> List[Dict[str, Any]]:
        try:
            return list(self.load_data().get("history", []))
        except Exception as e:
            logger.error(f"获取自动验证历史失败: {e}")
            return []

    def count_history(
        self,
        start: datetime,
        end: datetime,
        *,
        success_only: bool = True,
        config_id: Optional[int] = None,
    ) -> int:
        start_utc = ensure_utc_aware(start)
        end_utc = ensure_utc_aware(end)
        if start_utc is None or end_utc is None:
            return 0

        count = 0
        for entry in self.get_history():
            if success_only and not entry.get("success", False):
                continue
            if config_id is not None and entry.get("config_id") not in (None, config_id):
                continue
            ts = parse_iso_string_to_utc(entry.get("timestamp"))
            if ts is None:
                continue
            if start_utc <= ts < end_utc:
                count += 1
        return count


_manager_instance: Optional[AutoAcceptFriendHistoryManager] = None


def get_auto_accept_friend_history_manager() -> AutoAcceptFriendHistoryManager:
    global _manager_instance
    if _manager_instance is None:
        _manager_instance = AutoAcceptFriendHistoryManager()
    return _manager_instance
