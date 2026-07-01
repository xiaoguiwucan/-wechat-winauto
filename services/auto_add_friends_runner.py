"""
自动添加好友任务调度器

支持多时间段执行、运行状态持久化、手动停止与异常重启后续跑。
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from utils.auto_add_friends_config_manager import (
    HISTORY_BUCKET_IDENTIFIER,
    get_auto_add_friends_config_manager,
)
from utils.drip_schedule import (
    get_next_window_hint,
    is_in_time_window,
    sleep_interruptible,
)
from utils.wxauto_wrapper import wechat_wrapper

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = frozenset({"running", "waiting"})
WAIT_POLL_SECONDS = 30


class AutoAddFriendsRunner:
    """自动添加好友后台任务调度器（单例）"""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_requested = False
        self._config_manager = get_auto_add_friends_config_manager()

    def _should_stop(self) -> bool:
        return self._stop_requested or self._config_manager.get_task().get("stop_requested", False)

    def _now_iso(self) -> str:
        return datetime.now().isoformat()

    def get_status(self) -> Dict[str, Any]:
        task = self._config_manager.get_task()
        windows = self._get_task_time_windows(task)
        now = datetime.now()
        in_window = is_in_time_window(now, windows)
        status = task.get("status", "idle")
        if status == "running" and windows and not in_window:
            status = "waiting"
        progress = task.get("progress") or {}
        return {
            "status": status,
            "stop_requested": bool(task.get("stop_requested", False)),
            "started_at": task.get("started_at"),
            "updated_at": task.get("updated_at"),
            "progress": {
                "total": progress.get("total", 0),
                "processed": progress.get("processed", 0),
                "success": progress.get("success", 0),
                "failed": progress.get("failed", 0),
                "current_item": progress.get("current_item"),
            },
            "time_windows": windows,
            "in_time_window": in_window,
            "next_window_hint": get_next_window_hint(now, windows) if windows else None,
        }

    def _get_task_time_windows(self, task: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
        if task is None:
            task = self._config_manager.get_task()
        snapshot = task.get("request_snapshot") or {}
        windows = snapshot.get("time_windows")
        if windows is not None:
            return windows
        return self._config_manager.get_config().get("time_windows") or []

    def _is_active(self) -> bool:
        status = self._config_manager.get_task().get("status", "idle")
        return status in ACTIVE_STATUSES

    def _ensure_thread_running(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_requested = False
            self._thread = threading.Thread(
                target=self._run_loop,
                name="auto-add-friends-runner",
                daemon=True,
            )
            self._thread.start()

    def start(self, request: Dict[str, Any]) -> None:
        """启动新任务。若已有运行中任务则抛出 ValueError。"""
        with self._lock:
            if self._is_active():
                raise ValueError("已有自动添加好友任务正在运行")
            if self._thread is not None and self._thread.is_alive():
                raise ValueError("已有自动添加好友任务正在运行")

            started_at = self._now_iso()
            total = self._estimate_total(request)
            time_windows = request.get("time_windows") or []

            task = {
                "status": "running",
                "stop_requested": False,
                "started_at": started_at,
                "updated_at": started_at,
                "request_snapshot": request,
                "progress": {
                    "total": total,
                    "processed": 0,
                    "success": 0,
                    "failed": 0,
                    "current_item": None,
                },
            }
            self._config_manager.save_task(task)
            self._stop_requested = False
            self._thread = threading.Thread(
                target=self._run_loop,
                name="auto-add-friends-runner",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> bool:
        """请求停止当前任务。"""
        task = self._config_manager.get_task()
        if task.get("status") not in ACTIVE_STATUSES:
            return False
        self._stop_requested = True
        self._config_manager.update_task(
            stop_requested=True,
            updated_at=self._now_iso(),
        )
        return True

    def resume_if_needed(self) -> None:
        """微信连接成功后，若存在未完成任务则恢复执行。"""
        task = self._config_manager.get_task()
        status = task.get("status", "idle")
        if status not in ACTIVE_STATUSES:
            return
        if not wechat_wrapper.wx:
            logger.info("自动添加好友任务待续跑，但微信尚未连接")
            return
        logger.info("检测到未完成的自动添加好友任务，准备续跑")
        self._ensure_thread_running()

    def _estimate_total(self, request: Dict[str, Any]) -> int:
        if request.get("add_mode") == "phone":
            contacts = request.get("contacts") or []
            if contacts:
                excluded = set(request.get("excluded_contacts") or [])
                return sum(
                    1 for c in contacts
                    if (c.get("identifier") or "").strip() not in excluded
                )
            identifiers = request.get("identifiers") or []
            excluded = set(request.get("excluded_contacts") or [])
            return sum(1 for i in identifiers if i not in excluded)
        return 0

    def _wait_for_time_window(self, windows: List[Dict[str, str]]) -> bool:
        """等待进入允许时段。返回 True 表示应停止任务。"""
        while not is_in_time_window(datetime.now(), windows):
            if self._should_stop():
                return True
            self._config_manager.update_task(status="waiting", updated_at=self._now_iso())
            if sleep_interruptible(WAIT_POLL_SECONDS, self._should_stop):
                return True
        self._config_manager.update_task(status="running", updated_at=self._now_iso())
        return False

    def _on_progress(self, update: Dict[str, Any]) -> None:
        task = self._config_manager.get_task()
        progress = dict(task.get("progress") or {})
        progress.update(update)
        self._config_manager.update_task(
            progress=progress,
            updated_at=self._now_iso(),
        )

    def _finalize(self, status: str) -> None:
        self._config_manager.update_task(
            status=status,
            updated_at=self._now_iso(),
            progress={"current_item": None},
        )

    def _run_loop(self) -> None:
        try:
            task = self._config_manager.get_task()
            snapshot = task.get("request_snapshot")
            if not snapshot:
                self._finalize("idle")
                return

            windows = self._get_task_time_windows(task)
            started_at = task.get("started_at")

            while True:
                if self._should_stop():
                    self._finalize("stopped")
                    return

                if not wechat_wrapper.wx:
                    logger.warning("微信未连接，自动添加好友任务暂停等待")
                    if sleep_interruptible(WAIT_POLL_SECONDS, self._should_stop):
                        self._finalize("stopped")
                        return
                    continue

                if windows:
                    if self._wait_for_time_window(windows):
                        self._finalize("stopped")
                        return

                if self._should_stop():
                    self._finalize("stopped")
                    return

                result = self._execute_once(snapshot, started_at)
                if result == "stopped":
                    self._finalize("stopped")
                    return
                if result == "completed":
                    self._finalize("completed")
                    return
                # result == "continue" — 群模式可能需多轮（动态成员列表）
                if snapshot.get("add_mode") == "phone":
                    self._finalize("completed")
                    return

        except Exception as e:
            logger.error(f"自动添加好友任务异常: {e}", exc_info=True)
            self._finalize("stopped")
        finally:
            with self._lock:
                self._stop_requested = False

    def _execute_once(
        self,
        snapshot: Dict[str, Any],
        started_at: Optional[str],
    ) -> str:
        """执行一轮添加。返回 stopped / completed / continue。"""
        from core.license_guard import require_worker_capability
        if not require_worker_capability("auto_add_friends._execute_once"):
            return "stopped"
        should_stop = self._should_stop
        on_progress = self._on_progress

        if snapshot.get("add_mode") == "phone":
            contacts = snapshot.get("contacts") or []
            if not contacts:
                contacts = [
                    {
                        "identifier": item,
                        "remark": "",
                        "tags": "",
                        "greeting_message": "",
                    }
                    for item in (snapshot.get("identifiers") or [])
                ]
            result = wechat_wrapper.auto_add_friends_by_contacts(
                contacts=contacts,
                default_greeting=snapshot.get("greeting_message", ""),
                excluded_contacts=snapshot.get("excluded_contacts") or [],
                interval_seconds=snapshot.get("interval_seconds", 300),
                should_stop=should_stop,
                task_started_at=started_at,
                on_progress=on_progress,
            )
            if result.get("stopped"):
                return "stopped"
            return "completed"

        result = wechat_wrapper.auto_add_friends(
            groups=snapshot.get("groups") or [],
            greeting_message=snapshot.get("greeting_message", ""),
            excluded_contacts=snapshot.get("excluded_contacts") or [],
            interval_seconds=snapshot.get("interval_seconds", 300),
            should_stop=should_stop,
            task_started_at=started_at,
            on_progress=on_progress,
        )
        if result.get("stopped"):
            return "stopped"
        return "completed"


_runner_instance: Optional[AutoAddFriendsRunner] = None


def get_auto_add_friends_runner() -> AutoAddFriendsRunner:
    global _runner_instance
    if _runner_instance is None:
        _runner_instance = AutoAddFriendsRunner()
    return _runner_instance
