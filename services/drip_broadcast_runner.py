"""
顺序滴灌式定时群发 —— 后台任务调度器（单例）

特性：随机间隔逐个发送、时段/发送日门控、逐联系人 DB 持久化、断点续传、
手动停止、完成后可手动开始下一轮。同一时刻仅 1 个任务运行。
"""

from __future__ import annotations

import logging
import random
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from database.base import SessionLocal
from database.drip_broadcast_repository import (
    DripBroadcastConfigRepository,
    DripBroadcastContactRepository,
)
from services.drip_channel import get_drip_channel
from utils.drip_schedule import (
    get_next_window_hint,
    is_in_time_window,
    is_send_day,
    pick_message_group_index,
    pick_random_interval,
    sleep_interruptible,
)

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = frozenset({"running", "waiting"})
WAIT_POLL_SECONDS = 30


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sync_personal_tag_to_catalog(
    config_id: int, display_name: str, tag: str
) -> None:
    """个人微信打标签成功后，同步 chat_session_catalog（best-effort）。"""
    try:
        from core.wechat_manager import get_wechat_service

        result = get_wechat_service().sync_friend_tags_to_catalog(
            config_id, display_name, tag, None
        )
        if not result.get("success"):
            logger.warning(
                f"[drip] 本地目录标签同步失败 config_id={config_id} "
                f"display_name={display_name!r}: {result.get('message')}"
            )
    except Exception as e:
        logger.warning(
            f"[drip] 本地目录标签同步异常 config_id={config_id} "
            f"display_name={display_name!r}: {e}"
        )


class DripBroadcastRunner:
    """顺序滴灌式群发后台调度器（单例）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_requested = False
        self._active_config_id: Optional[int] = None

    # ------------------------------------------------------------------ #
    # 对外接口
    # ------------------------------------------------------------------ #
    def start(self, config_id: int) -> None:
        """启动一轮新的群发。已有任务运行中则抛 ValueError。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ValueError("已有群发任务正在运行")

            db = SessionLocal()
            try:
                cfg_repo = DripBroadcastConfigRepository(db)
                if cfg_repo.has_active_config():
                    raise ValueError("已有群发任务正在运行")

                config = cfg_repo.get(config_id)
                if not config:
                    raise ValueError("群发配置不存在")

                round_number = (config.current_round or 0) + 1
                config.current_round = round_number
                config.status = "running"
                config.stop_requested = False
                config.started_at = _utcnow()
                config.completed_at = None
                config.sent_count = 0
                config.failed_count = 0
                db.commit()

                total = self._materialize_contacts(db, config, round_number)
                config.total_contacts = total
                db.commit()
            finally:
                db.close()

            self._stop_requested = False
            self._active_config_id = config_id
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(config_id, round_number),
                name="drip-broadcast-runner",
                daemon=True,
            )
            self._thread.start()

    def stop(self, config_id: int) -> bool:
        """请求停止当前任务。"""
        db = SessionLocal()
        try:
            cfg_repo = DripBroadcastConfigRepository(db)
            config = cfg_repo.get(config_id)
            if not config or config.status not in ACTIVE_STATUSES:
                return False
            config.stop_requested = True
            db.commit()
        finally:
            db.close()
        if self._active_config_id == config_id:
            self._stop_requested = True
        return True

    def start_next_round(self, config_id: int) -> None:
        """完成后手动开始下一轮。仅当配置处于 completed 时允许。"""
        db = SessionLocal()
        try:
            config = DripBroadcastConfigRepository(db).get(config_id)
            if not config:
                raise ValueError("群发配置不存在")
            if config.status != "completed":
                raise ValueError("仅在已完成状态下可开始下一轮")
        finally:
            db.close()
        self.start(config_id)

    def resume_if_needed(self) -> None:
        """重启后若存在未完成任务则续跑。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            db = SessionLocal()
            try:
                cfg_repo = DripBroadcastConfigRepository(db)
                active = cfg_repo.get_active_configs()
                if not active:
                    return
                config = active[0]
                config_id = config.id
                round_number = config.current_round or 1
                if config.stop_requested:
                    config.status = "stopped"
                    db.commit()
                    return
            finally:
                db.close()

            logger.info(f"检测到未完成的滴灌群发任务 config_id={config_id}，准备续跑")
            self._stop_requested = False
            self._active_config_id = config_id
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(config_id, round_number),
                name="drip-broadcast-runner",
                daemon=True,
            )
            self._thread.start()

    def get_status(self, config_id: int) -> Dict[str, Any]:
        db = SessionLocal()
        try:
            config = DripBroadcastConfigRepository(db).get(config_id)
            if not config:
                return {"config_id": config_id, "status": "idle"}

            round_number = config.current_round or 0
            counts = DripBroadcastContactRepository(db).count_by_status(
                config_id, round_number
            )
            windows = config.time_windows or []
            now = datetime.now()
            in_window = is_in_time_window(now, windows)
            send_day = is_send_day(
                now,
                config.day_mode,
                config.weekdays or [],
                config.month_days or [],
                config.dates or [],
            )
            status = config.status or "idle"
            if status == "running" and ((windows and not in_window) or not send_day):
                status = "waiting"

            current_identifier = None
            next_pending = DripBroadcastContactRepository(db).get_next_pending(
                config_id, round_number
            )
            if next_pending:
                current_identifier = next_pending.identifier

            channel = config.channel or "personal"
            tag_supported = True
            if channel == "personal":
                try:
                    from utils.wxauto_wrapper import wechat_wrapper

                    tag_supported = not wechat_wrapper._is_wxauto4()
                except Exception:
                    tag_supported = False

            return {
                "config_id": config_id,
                "status": status,
                "channel": channel,
                "current_round": round_number,
                "progress": {
                    "total": counts.get("total", 0),
                    "sent": counts.get("sent", 0),
                    "failed": counts.get("failed", 0),
                    "pending": counts.get("pending", 0),
                    "current_identifier": current_identifier,
                },
                "time_windows": windows,
                "in_time_window": in_window,
                "next_window_hint": get_next_window_hint(now, windows) if windows else None,
                "is_send_day": send_day,
                "tag_supported": tag_supported,
                "started_at": config.started_at.isoformat() if config.started_at else None,
                "completed_at": (
                    config.completed_at.isoformat() if config.completed_at else None
                ),
            }
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # 内部实现
    # ------------------------------------------------------------------ #
    def _should_stop(self) -> bool:
        return self._stop_requested

    def _materialize_contacts(self, db, config, round_number: int) -> int:
        """按 contacts_source 为本轮生成联系人记录，预分配随机消息组。"""
        source: List[Dict[str, Any]] = list(config.contacts_source or [])
        num_groups = len(config.message_groups or [])
        # 打乱顺序，更像人工操作
        random.shuffle(source)
        contacts = []
        for idx, item in enumerate(source):
            identifier = (item.get("identifier") or "").strip()
            if not identifier:
                continue
            contacts.append(
                {
                    "identifier": identifier,
                    "display_name": item.get("display_name"),
                    "sequence": idx,
                    "message_group_index": pick_message_group_index(num_groups),
                }
            )
        if not contacts:
            return 0
        return DripBroadcastContactRepository(db).bulk_create_contacts(
            config.id, round_number, contacts
        )

    def _has_pending(self, config_id: int, round_number: int) -> bool:
        db = SessionLocal()
        try:
            return (
                DripBroadcastContactRepository(db).get_next_pending(config_id, round_number)
                is not None
            )
        finally:
            db.close()

    def _set_status(self, config_id: int, status: str) -> None:
        db = SessionLocal()
        try:
            config = DripBroadcastConfigRepository(db).get(config_id)
            if config and config.status != status:
                config.status = status
                db.commit()
        finally:
            db.close()

    def _finalize(self, config_id: int, status: str) -> None:
        db = SessionLocal()
        try:
            config = DripBroadcastConfigRepository(db).get(config_id)
            if config:
                config.status = status
                config.stop_requested = False
                if status == "completed":
                    config.completed_at = _utcnow()
                db.commit()
        finally:
            db.close()

    def _run_loop(self, config_id: int, round_number: int) -> None:
        channel_db = SessionLocal()
        try:
            config = DripBroadcastConfigRepository(channel_db).get(config_id)
            if not config:
                return

            channel = get_drip_channel(
                config.channel or "personal", channel_db, config.wechat_config_id
            )
            message_groups = list(config.message_groups or [])
            windows = list(config.time_windows or [])
            day_mode = config.day_mode
            weekdays = list(config.weekdays or [])
            month_days = list(config.month_days or [])
            dates = list(config.dates or [])
            interval_min = (
                config.interval_min_seconds if config.interval_min_seconds is not None else 60
            )
            interval_max = (
                config.interval_max_seconds if config.interval_max_seconds is not None else 300
            )
            tag_on_success = (config.tag_on_success or "").strip()

            # 释放该会话的读事务，避免长期持有 SQLite 读锁阻塞后续写入
            channel_db.rollback()

            while True:
                if self._should_stop():
                    self._finalize(config_id, "stopped")
                    return

                from core.license_guard import require_worker_capability
                if not require_worker_capability(f"drip_broadcast._run_loop:{config_id}"):
                    if sleep_interruptible(WAIT_POLL_SECONDS, self._should_stop):
                        self._finalize(config_id, "stopped")
                        return
                    continue

                # 通道就绪门
                if not channel.is_ready():
                    self._set_status(config_id, "waiting")
                    if sleep_interruptible(WAIT_POLL_SECONDS, self._should_stop):
                        self._finalize(config_id, "stopped")
                        return
                    continue

                now = datetime.now()
                # 发送日门
                if not is_send_day(now, day_mode, weekdays, month_days, dates):
                    self._set_status(config_id, "waiting")
                    if sleep_interruptible(WAIT_POLL_SECONDS, self._should_stop):
                        self._finalize(config_id, "stopped")
                        return
                    continue
                # 时段门
                if windows and not is_in_time_window(now, windows):
                    self._set_status(config_id, "waiting")
                    if sleep_interruptible(WAIT_POLL_SECONDS, self._should_stop):
                        self._finalize(config_id, "stopped")
                        return
                    continue

                # 取下一个待发送联系人并发送（短事务）
                done = self._process_next(
                    config_id,
                    round_number,
                    channel,
                    message_groups,
                    tag_on_success,
                )
                if done == "completed":
                    self._finalize(config_id, "completed")
                    return
                if done == "stopped":
                    self._finalize(config_id, "stopped")
                    return

                # 发完最后一个后立即完成，无需再等待一个间隔
                if not self._has_pending(config_id, round_number):
                    self._finalize(config_id, "completed")
                    return

                # 随机间隔
                gap = pick_random_interval(interval_min, interval_max)
                if sleep_interruptible(gap, self._should_stop):
                    self._finalize(config_id, "stopped")
                    return

        except Exception as e:
            logger.error(f"滴灌群发任务异常 config_id={config_id}: {e}", exc_info=True)
            self._finalize(config_id, "stopped")
        finally:
            channel_db.close()
            with self._lock:
                self._stop_requested = False
                self._active_config_id = None

    def _process_next(
        self,
        config_id: int,
        round_number: int,
        channel,
        message_groups: List[Any],
        tag_on_success: str,
    ) -> str:
        """处理一个待发送联系人。返回 'continue' / 'completed' / 'stopped'。"""
        db = SessionLocal()
        try:
            cfg_repo = DripBroadcastConfigRepository(db)
            contact_repo = DripBroadcastContactRepository(db)
            contact = contact_repo.get_next_pending(config_id, round_number)
            if contact is None:
                return "completed"

            config = cfg_repo.get(config_id)
            if config and config.status != "running":
                config.status = "running"

            group_idx = contact.message_group_index or 0
            if group_idx >= len(message_groups):
                group_idx = 0
            items = message_groups[group_idx] if message_groups else []

            contact.attempt_count = (contact.attempt_count or 0) + 1

            ok_all = True
            err: Optional[str] = None
            sent_n = 0
            for item in items:
                if self._should_stop():
                    db.commit()
                    return "stopped"
                ok, e = channel.send(contact.identifier, item)
                if not ok:
                    ok_all = False
                    err = e
                    break
                sent_n += 1
            contact.messages_sent = sent_n

            if ok_all:
                contact.status = "sent"
                contact.sent_at = _utcnow()
                if tag_on_success:
                    tok, terr = channel.set_tag(contact.identifier, tag_on_success)
                    contact.tag_set = bool(tok)
                    if not tok:
                        contact.tag_error = terr
                    elif (
                        config
                        and (config.channel or "personal") == "personal"
                        and config.wechat_config_id
                    ):
                        catalog_name = (
                            contact.display_name or contact.identifier or ""
                        ).strip()
                        if catalog_name:
                            _sync_personal_tag_to_catalog(
                                config.wechat_config_id,
                                catalog_name,
                                tag_on_success,
                            )
                if config:
                    config.sent_count = (config.sent_count or 0) + 1
            else:
                contact.status = "failed"
                contact.error = err
                if config:
                    config.failed_count = (config.failed_count or 0) + 1

            db.commit()
            return "continue"
        finally:
            db.close()


_runner_instance: Optional[DripBroadcastRunner] = None


def get_drip_broadcast_runner() -> DripBroadcastRunner:
    global _runner_instance
    if _runner_instance is None:
        _runner_instance = DripBroadcastRunner()
    return _runner_instance
