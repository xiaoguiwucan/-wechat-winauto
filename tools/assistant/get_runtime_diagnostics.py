"""
助手工具：运行时诊断（非敏感配置快照 + 最近日志）
"""

import json
import os
from datetime import datetime
from typing import Dict, Any, List, Optional

from sqlalchemy.orm import Session

from config.settings import settings
from schemas.base_tool import BaseTool
from schemas.tool_calling import ToolType, ToolCall, ToolExecutionRequest
from models.system_config import SystemConfig
from utils.config_manager import ConfigManager
from config.logging import api_logger


def _mask_url_credentials(url: str) -> str:
    """脱敏 URL 中的用户名/密码部分。"""
    try:
        if "://" not in url or "@" not in url:
            return url
        prefix, rest = url.split("://", 1)
        creds, host = rest.split("@", 1)
        if ":" in creds:
            user, _pwd = creds.split(":", 1)
            creds = f"{user}:***"
        else:
            creds = "***"
        return f"{prefix}://{creds}@{host}"
    except Exception:
        return url


def _truncate_text(s: str, max_chars: int) -> str:
    if len(s) <= max_chars:
        return s
    return s[:max_chars] + "...(truncated)"


def _tail_file_lines(path: str, line_limit: int) -> List[str]:
    """读取文件末尾 N 行（尽量少读，避免大文件内存膨胀）。"""
    line_limit = max(int(line_limit), 0)
    if line_limit == 0:
        return []

    try:
        if not os.path.exists(path):
            return []

        path = os.path.abspath(path)
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_pos = f.tell()
            block_size = 8192
            data = b""
            newline_count = 0

            while file_pos > 0 and newline_count <= line_limit:
                read_size = min(block_size, file_pos)
                file_pos -= read_size
                f.seek(file_pos)
                chunk = f.read(read_size)
                data = chunk + data
                newline_count = data.count(b"\n")

                if file_pos == 0:
                    break

            # splitlines() 会自动处理末尾不带换行的情况
            lines = data.splitlines()
            tail_lines = lines[-line_limit:]
            return [line.decode("utf-8", errors="replace") for line in tail_lines]
    except Exception as e:
        api_logger.warning(f"[get_runtime_diagnostics] tail file failed: {path}, err={e}")
        return []


class AssistantGetRuntimeDiagnosticsTool(BaseTool):
    def __init__(self, db: Session):
        self.db = db

    def get_name(self) -> str:
        return "assistant_get_runtime_diagnostics"

    def get_description(self) -> str:
        return "获取非敏感运行时诊断信息：包含配置快照（排除敏感项）与 wxservice.log / wxservice_error.log 最近 N 行。"

    def get_tool_type(self) -> ToolType:
        return ToolType.DATA_QUERY

    def get_parameters(self) -> Dict[str, Any]:
        return {
            "line_limit": {"type": "integer", "required": False, "description": "每个日志文件读取的最近行数，默认100，建议<=200"},
        }

    async def execute(self, tool_call: ToolCall, request: ToolExecutionRequest) -> Dict[str, Any]:
        p = tool_call.parameters or {}
        line_limit = int(p.get("line_limit") or 100)
        line_limit = max(min(line_limit, 200), 10)

        # 1) 安全配置快照（只包含白名单/脱敏后的内容）
        safe_app_snapshot: Dict[str, Any] = {
            "app_name": settings.app_name,
            "app_version": settings.app_version,
            "debug": settings.debug,
            "host": settings.host,
            "port": settings.port,
            "log_level": settings.log_level,
            "log_file": os.path.basename(settings.log_file),
            "wechat_timeout": settings.wechat_timeout,
            "redis_enabled": settings.redis_enabled,
            "database_url": _mask_url_credentials(settings.database_url),
        }

        # 2) 数据库中的非敏感系统配置（基于 system_configs 表）
        cm = ConfigManager(self.db)
        configs: List[SystemConfig] = (
            self.db.query(SystemConfig)
            .filter(SystemConfig.is_active == True, SystemConfig.is_sensitive == False)  # noqa: E712
            .all()
        )

        sensitive_key_hints = ("key", "secret", "token", "password")
        database_configs: Dict[str, Any] = {}
        for cfg in configs:
            try:
                if not cfg.key:
                    continue

                key_lower = cfg.key.lower()
                if any(h in key_lower for h in sensitive_key_hints):
                    continue

                value = cm._deserialize_value(cfg.value, cfg.type)
                if isinstance(value, (dict, list)):
                    value_dump = json.dumps(value, ensure_ascii=False, default=str)
                    value_dump = _truncate_text(value_dump, 2000)
                    value_out: Any = value_dump
                elif isinstance(value, str):
                    value_out = _truncate_text(value, 2000)
                else:
                    # 保持数字/布尔等原始类型，复杂对象转字符串
                    value_out = value if isinstance(value, (int, float, bool, type(None))) else str(value)

                database_configs[cfg.key] = {
                    "value": value_out,
                    "title": cfg.title,
                    "category": cfg.category,
                    "type": cfg.type,
                }
            except Exception as e:
                api_logger.warning(f"[get_runtime_diagnostics] deserialize config failed: {cfg.key}, err={e}")

        # 3) 最近日志
        log_file_path = os.path.abspath(settings.log_file)
        error_log_file_path = os.path.abspath(settings.log_file.replace(".log", "_error.log"))

        logs: Dict[str, Any] = {
            "wxservice": {
                "log_file": os.path.basename(log_file_path),
                "tail_line_limit": line_limit,
                "lines": _tail_file_lines(log_file_path, line_limit),
                "exists": os.path.exists(log_file_path),
            },
            "wxservice_error": {
                "log_file": os.path.basename(error_log_file_path),
                "tail_line_limit": line_limit,
                "lines": _tail_file_lines(error_log_file_path, line_limit),
                "exists": os.path.exists(error_log_file_path),
            },
        }

        return {
            "meta": {
                "generated_at": datetime.utcnow().isoformat(),
                "line_limit": line_limit,
            },
            "app": safe_app_snapshot,
            "database_configs": database_configs,
            "logs": logs,
        }

