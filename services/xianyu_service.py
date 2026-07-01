"""
闲鱼会话管理与消息处理服务
"""
import asyncio
import json
import threading
import time
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from config.logging import get_logger
from utils.datetime_utc import utc_now
from sqlalchemy.orm import Session

logger = get_logger("wxservice.xianyu")

from database.base import SessionLocal
from models.wechat_group import WeChatConfig, WeChatGroup, WeChatMessage
from schemas.wechat import ChatType
from services.intelligent_reply_service import IntelligentReplyService
from utils.config_manager import get_config_manager
from xianyu import XianyuSession


class XianyuService:
    """闲鱼会话管理：维护活跃 session、处理消息回调、集成智能回复流水线"""

    _sessions: Dict[int, XianyuSession] = {}
    _llm_message_buffer: Dict[Tuple[int, str, str], Dict[str, Any]] = {}
    _llm_buffer_lock = threading.Lock()
    _llm_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="xianyu-llm")
    _group_locks: Dict[str, threading.Lock] = {}
    _group_locks_mutex = threading.Lock()
    # 人工接管状态：key (config_id, message_group_id), value True 表示已接管（关闭自动回复）
    _manual_takeover_status: Dict[Tuple[int, str], bool] = {}
    # 会话最近一条客户 user_id，用于己方发接管命令后发送提示消息的 to_id；key (config_id, chat_id)
    _last_customer_id_by_chat: Dict[Tuple[int, str], str] = {}
    # 发送节流：按账号（config_id）维护锁与最近发送时间
    _send_locks: Dict[int, threading.Lock] = {}
    _send_locks_mutex = threading.Lock()
    _last_send_times: Dict[int, float] = {}
    _auto_restart_thread: Optional[threading.Thread] = None
    _auto_restart_stop_event = threading.Event()
    _auto_restart_lock = threading.Lock()
    _auto_restart_in_progress: set[int] = set()
    _last_auto_restart_at: Dict[int, float] = {}
    _auto_restart_scan_interval_seconds = 3600

    def __init__(self, db: Session):
        self.db = db
        self.intelligent_reply_service = IntelligentReplyService(db)

    @classmethod
    def _get_group_lock(cls, group_id: str) -> threading.Lock:
        with cls._group_locks_mutex:
            if group_id not in cls._group_locks:
                cls._group_locks[group_id] = threading.Lock()
            return cls._group_locks[group_id]

    @classmethod
    def _get_send_lock(cls, config_id: int) -> threading.Lock:
        """获取指定账号的发送锁"""
        with cls._send_locks_mutex:
            if config_id not in cls._send_locks:
                cls._send_locks[config_id] = threading.Lock()
            return cls._send_locks[config_id]

    @classmethod
    def is_manual_takeover(cls, config_id: int, message_group_id: str) -> bool:
        """检查指定闲鱼会话是否处于人工接管状态"""
        return cls._manual_takeover_status.get((config_id, message_group_id), False)

    @classmethod
    def set_manual_takeover(cls, config_id: int, message_group_id: str, enabled: bool) -> bool:
        """显式设置闲鱼会话人工接管状态（仅修改内存状态，不发送提示消息）"""
        if not config_id:
            raise ValueError("config_id 不能为空")
        normalized_group_id = (message_group_id or "").strip()
        if not normalized_group_id:
            raise ValueError("message_group_id 不能为空")
        cls._manual_takeover_status[(int(config_id), normalized_group_id)] = bool(enabled)
        logger.info(
            "[XianyuService] 显式设置人工接管状态: config=%s, group=%s, manual_takeover=%s",
            config_id,
            normalized_group_id,
            bool(enabled),
        )
        return True

    def _check_manual_takeover_command(
        self,
        config_id: int,
        message_group_id: str,
        content: str,
        chat_id: str,
        session: XianyuSession,
        db: Session,
    ) -> bool:
        """检查是否为人工接管命令，若是则切换该会话的接管状态并可选发送提示，返回 True"""
        try:
            config_manager = get_config_manager(db)
            takeover_command = (config_manager.get_config("xianyu.manual_takeover_command", "") or "").strip()
            if not takeover_command:
                return False
            message_content = (content or "").strip()
            if message_content != takeover_command:
                return False

            key = (config_id, message_group_id)
            current_status = XianyuService._manual_takeover_status.get(key, False)
            new_status = not current_status
            XianyuService._manual_takeover_status[key] = new_status

            status_text = "已关闭" if new_status else "已开启"
            logger.info(
                f"[XianyuService] 人工接管命令触发 - config={config_id}, group={message_group_id}, 自动回复状态: {status_text}"
            )

            if new_status:
                tip_message_content = (
                    config_manager.get_config(
                        "xianyu.manual_takeover_close_message",
                        "人工已接管，机器人自动回复关闭！",
                    )
                    or ""
                ).strip()
            else:
                tip_message_content = (
                    config_manager.get_config(
                        "xianyu.manual_takeover_open_message",
                        "机器人自动回复继续为您服务！",
                    )
                    or ""
                ).strip()

            if tip_message_content:
                to_id = XianyuService._last_customer_id_by_chat.get((config_id, chat_id))
                if to_id:
                    try:
                        # 提示消息不受人工接管开关限制，但仍遵守发送间隔
                        self._send_reply(config_id, session, chat_id, to_id, tip_message_content)
                        logger.info(
                            f"[XianyuService] 人工接管状态提示已发送 - group={message_group_id}, 状态: {status_text}"
                        )
                    except Exception as e:
                        logger.warning(f"[XianyuService] 发送人工接管提示失败: {e}")
                else:
                    logger.debug(f"[XianyuService] 无缓存 to_id，仅切换状态不发送提示 - chat_id={chat_id}")

            return True
        except Exception as e:
            logger.exception(f"[XianyuService] 检查人工接管命令失败: {e}")
            return False

    def _on_xianyu_start_error(self, config_id: int, message: str) -> None:
        """闲鱼启动失败或运行中 WebSocket 因刷新 token 连续失败退出：更新配置状态、移除会话，便于用户重新启动。"""
        self._sessions.pop(config_id, None)
        db = SessionLocal()
        try:
            cfg = db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
            if cfg:
                cfg.connection_status = "error"
                stats = (cfg.stats or {}).copy() if isinstance(cfg.stats, dict) else {}
                stats["connection_error"] = message
                cfg.stats = stats
                db.commit()
                logger.info(f"[XianyuService] 会话 {config_id} 启动失败已记录: {message[:80]}")
        finally:
            db.close()

    def start_session(self, config_id: int) -> dict:
        """启动闲鱼会话"""
        XianyuService.start_auto_restart_worker()
        config = self.db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
        if not config:
            raise ValueError(f"配置不存在: {config_id}")
        if config.account_type != "xianyu":
            raise ValueError(f"配置 {config_id} 不是闲鱼类型")

        if config_id in self._sessions:
            return {"message": "会话已在运行中", "config_id": config_id}

        id_string = config.wxid
        if not id_string:
            raise ValueError("闲鱼配置缺少账号ID (wxid)")

        config.connection_status = "connecting"
        stats = (config.stats or {}).copy() if isinstance(config.stats, dict) else {}
        stats.pop("connection_error", None)
        config.stats = stats
        self.db.commit()

        stored_config_id = config_id

        def on_ready():
            db = SessionLocal()
            try:
                cfg = db.query(WeChatConfig).filter(WeChatConfig.id == stored_config_id).first()
                if cfg:
                    cfg.connection_status = "connected"
                    s = (cfg.stats or {}).copy() if isinstance(cfg.stats, dict) else {}
                    s.pop("connection_error", None)
                    cfg.stats = s
                    db.commit()
                    logger.info(f"[XianyuService] 会话 {stored_config_id} 已连接")
            finally:
                db.close()

        def on_message(msg_type: str, payload: dict, session: XianyuSession):
            self._on_message(stored_config_id, msg_type, payload, session)

        session = XianyuSession(
            id_string=id_string,
            callback=on_message,
            on_ready=on_ready,
            on_error=lambda msg: self._on_xianyu_start_error(stored_config_id, msg),
        )
        self._sessions[config_id] = session
        XianyuService._last_auto_restart_at[config_id] = time.time()
        session.start()

        logger.info(f"[XianyuService] 闲鱼会话 {config_id} 启动中，请在浏览器中登录")
        return {"message": "会话启动中，请在弹出的浏览器中登录闲鱼", "config_id": config_id}

    def get_items(self, config_id: int) -> list[dict]:
        """获取指定闲鱼账号的宝贝列表（从内存缓存中读取）"""
        session = self._sessions.get(config_id)
        if session is None:
            raise ValueError(f"会话未运行: {config_id}")
        if not session.wait_ready(timeout=0):
            raise ValueError(f"会话尚未就绪: {config_id}")
        return session.get_all_items()

    def get_item_detail(self, config_id: int, item_id: str) -> dict:
        """按配置与宝贝ID拉取宝贝详情（itemDO）。需会话已启动且就绪。"""
        session = self._sessions.get(config_id)
        if session is None:
            raise ValueError("请先启动该闲鱼账号")
        if not session.wait_ready(timeout=0):
            raise ValueError("请先启动该闲鱼账号")
        res = session.get_item_info(item_id, force_refresh=True)
        if isinstance(res, dict) and res.get("error"):
            raise ValueError(res.get("error", "获取宝贝详情失败"))
        data = (res or {}).get("data") if isinstance(res, dict) else None
        item_do = data.get("itemDO") if isinstance(data, dict) else None
        if not item_do or not isinstance(item_do, dict):
            raise ValueError("获取宝贝详情失败，未返回商品信息")
        return item_do

    def stop_session(self, config_id: int) -> dict:
        """停止闲鱼会话"""
        session = self._sessions.pop(config_id, None)
        if session is not None:
            session.stop()
        db = SessionLocal()
        try:
            cfg = db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
            if cfg:
                cfg.connection_status = "disconnected"
                db.commit()
        finally:
            db.close()
        if session is None:
            return {"message": "会话未运行", "config_id": config_id}
        XianyuService._last_auto_restart_at.pop(config_id, None)
        logger.info(f"[XianyuService] 会话 {config_id} 已停止")
        return {"message": "会话已停止", "config_id": config_id}

    @classmethod
    def _get_auto_restart_config(cls, config: WeChatConfig) -> tuple[bool, float]:
        """从账号 stats 中读取自动重启配置，缺失时走默认值。"""
        enabled = True
        interval_hours = 48.0
        stats = getattr(config, "stats", None) or {}
        if isinstance(stats, str):
            try:
                stats = json.loads(stats)
            except Exception:
                stats = {}
        item_filter = stats.get("xianyu_item_filter")
        if isinstance(item_filter, dict):
            enabled = bool(item_filter.get("auto_restart_enabled", True))
            try:
                interval_hours = float(item_filter.get("auto_restart_interval_hours", 48) or 48)
            except (TypeError, ValueError):
                interval_hours = 48.0
        if interval_hours <= 0:
            interval_hours = 48.0
        return enabled, interval_hours

    @classmethod
    def start_auto_restart_worker(cls):
        """启动闲鱼账号自动重启后台线程（幂等）。"""
        with cls._auto_restart_lock:
            if cls._auto_restart_thread and cls._auto_restart_thread.is_alive():
                return
            cls._auto_restart_stop_event.clear()
            cls._auto_restart_thread = threading.Thread(
                target=cls._auto_restart_worker_loop,
                daemon=True,
                name="xianyu-auto-restart-worker",
            )
            cls._auto_restart_thread.start()
            logger.info("[XianyuService] 自动重启检查线程已启动（每小时扫描一次）")

    @classmethod
    def stop_auto_restart_worker(cls):
        """停止闲鱼账号自动重启后台线程。"""
        with cls._auto_restart_lock:
            cls._auto_restart_stop_event.set()
            worker = cls._auto_restart_thread
            cls._auto_restart_thread = None
        if worker and worker.is_alive():
            worker.join(timeout=5)
        logger.info("[XianyuService] 自动重启检查线程已停止")

    @classmethod
    def _auto_restart_worker_loop(cls):
        """自动重启轮询：每小时扫描在线闲鱼账号，到期后执行 stop/start。"""
        while not cls._auto_restart_stop_event.is_set():
            try:
                cls._run_auto_restart_scan_once()
            except Exception as e:
                logger.exception(f"[XianyuService] 自动重启扫描异常: {e}")
            cls._auto_restart_stop_event.wait(cls._auto_restart_scan_interval_seconds)

    @classmethod
    def _run_auto_restart_scan_once(cls):
        db = SessionLocal()
        try:
            xianyu_configs: list[WeChatConfig] = (
                db.query(WeChatConfig)
                .filter(
                    WeChatConfig.account_type == "xianyu",
                    WeChatConfig.connection_status == "connected",
                )
                .all()
            )
        finally:
            db.close()

        now = time.time()
        for config in xianyu_configs:
            if config.id not in cls._sessions:
                continue

            enabled, interval_hours = cls._get_auto_restart_config(config)
            if not enabled:
                continue

            interval_seconds = max(interval_hours * 3600, 3600)
            last_restart_at = cls._last_auto_restart_at.get(config.id)
            if last_restart_at is None:
                cls._last_auto_restart_at[config.id] = now
                continue

            if now - last_restart_at < interval_seconds:
                continue

            if config.id in cls._auto_restart_in_progress:
                continue
            cls._auto_restart_in_progress.add(config.id)

            service_db = SessionLocal()
            try:
                svc = cls(service_db)
                logger.info(
                    f"[XianyuService] 触发自动重启: config_id={config.id}, interval_hours={interval_hours}"
                )
                svc.stop_session(config.id)
                logger.info(f"[XianyuService] 自动重启：已停止 config_id={config.id}，等待 30 秒后再启动")
                time.sleep(30)
                svc.start_session(config.id)
                cls._last_auto_restart_at[config.id] = time.time()
            except Exception as e:
                logger.exception(f"[XianyuService] 自动重启失败: config_id={config.id}, error={e}")
            finally:
                service_db.close()
                cls._auto_restart_in_progress.discard(config.id)

    def _on_message(self, config_id: int, msg_type: str, payload: dict, session: XianyuSession):
        """收到闲鱼消息后的回调（在 XianyuSession 的后台线程中执行）"""
        if msg_type != "chat":
            logger.debug(f"[XianyuService] 忽略非聊天消息: type={msg_type}")
            return

        item_id = payload.get("item_id", "")
        user_id = payload.get("user_id", "")
        user_name = payload.get("user_name", "")
        chat_id = payload.get("chat_id", "")
        content = payload.get("content", "")
        create_time = payload.get("create_time", 0)

        if not content or not content.strip():
            return

        is_self = payload.get("is_self") is True
        # 统一用 item_id + 客户id 作为会话标识：客户消息用 user_id，己方消息根据 chat_id 查客户 id（无则用 chat_id 兜底）
        if is_self:
            customer_id = XianyuService._last_customer_id_by_chat.get((config_id, chat_id))
            other_id = customer_id or chat_id
            message_group_id = f"{item_id}_{other_id}" if item_id else other_id
        else:
            message_group_id = f"{item_id}_{user_id}" if item_id else user_id

        logger.info(
            f"[XianyuService] 收到消息: config={config_id}, item={item_id}, "
            f"user={user_name}({user_id}), content={content[:60]}"
        )

        db = SessionLocal()
        try:
            config = db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
            if not config:
                logger.error(f"[XianyuService] 配置不存在: {config_id}")
                return

            # 检查服务器授权状态（如果是服务器授权模式）
            from core.license_guard import require_inbound_capability
            if not require_inbound_capability("xianyu.inbound_message"):
                return

            # 查找回复配置：优先按 item_id 匹配宝贝配置，找不到则用默认配置
            group_config = self._find_reply_config(db, config_id, item_id)
            if getattr(group_config, "message_save_enabled", True):
                save_sender_id = "self" if is_self else user_id
                save_sender_name = "self" if is_self else user_name
                self._save_message(
                    db, config_id, group_config, message_group_id,
                    content, save_sender_id, save_sender_name, create_time,
                )

            if is_self:
                self._check_manual_takeover_command(
                    config_id, message_group_id, content, chat_id, session, db
                )
                logger.debug(f"[XianyuService] 己方消息，跳过自动回复: group={message_group_id}")
                return

            # 更新该会话最近一条客户 user_id，便于己方发接管命令时能发提示
            XianyuService._last_customer_id_by_chat[(config_id, chat_id)] = user_id

            if not getattr(config, "auto_reply_enabled", True):
                logger.debug(f"[XianyuService] 账号自动回复已禁用: config={config_id}")
                return
            if not getattr(group_config, "auto_reply_enabled", True):
                logger.debug(f"[XianyuService] 宝贝自动回复已禁用: group={group_config.group_id}")
                return

            if item_id and not self._check_item_filter(config, item_id):
                logger.debug(
                    f"[XianyuService] 宝贝被过滤，跳过自动回复: config={config_id}, item={item_id}"
                )
                return

            if self.is_manual_takeover(config_id, message_group_id):
                logger.info(
                    f"[XianyuService] 会话处于人工接管状态，跳过自动回复: config={config_id}, group={message_group_id}"
                )
                return

            self._handle_auto_reply(
                config=config,
                group_config=group_config,
                message_content=content,
                sender_id=user_id,
                sender_name=user_name,
                chat_id=chat_id,
                session=session,
                message_group_id=message_group_id,
                db=db,
            )
        except Exception as e:
            logger.exception(f"[XianyuService] 消息处理异常: {e}")
        finally:
            db.close()

    @staticmethod
    def _check_item_filter(config: WeChatConfig, item_id: str) -> bool:
        """
        检查宝贝是否通过过滤规则。返回 True 表示允许回复，False 表示跳过回复。
        过滤配置存储在 config.stats['xianyu_item_filter'] 中。
        """
        stats = getattr(config, "stats", None) or {}
        if isinstance(stats, str):
            try:
                stats = json.loads(stats)
            except Exception:
                return True
        item_filter = stats.get("xianyu_item_filter")
        if not item_filter or not isinstance(item_filter, dict):
            return True
        filter_mode = item_filter.get("filter_mode", "none")
        if filter_mode == "none":
            return True
        item_ids = item_filter.get("item_ids", [])
        if not item_ids:
            return True
        item_ids_set = set(str(i) for i in item_ids)
        if filter_mode == "whitelist":
            return str(item_id) in item_ids_set
        elif filter_mode == "blacklist":
            return str(item_id) not in item_ids_set
        return True

    def _find_reply_config(self, db: Session, config_id: int, item_id: str) -> WeChatGroup:
        """查找用于回复的宝贝聊天配置：先按 item_id 匹配，再回退到默认配置"""
        if item_id:
            item_config = (
                db.query(WeChatGroup)
                .filter(WeChatGroup.config_id == config_id, WeChatGroup.group_id == item_id)
                .first()
            )
            if item_config:
                logger.debug(f"[XianyuService] 匹配到宝贝配置: item_id={item_id}")
                return item_config

        default_group_id = f"xianyu_default_{config_id}"
        default_config = (
            db.query(WeChatGroup)
            .filter(WeChatGroup.config_id == config_id, WeChatGroup.group_id == default_group_id)
            .first()
        )
        if default_config:
            logger.debug(f"[XianyuService] 使用默认宝贝配置: config_id={config_id}")
            return default_config

        # 兜底：如果默认配置也没有（不应该发生），创建一个
        logger.warning(f"[XianyuService] 未找到默认宝贝配置，自动创建: config_id={config_id}")
        group = WeChatGroup(
            config_id=config_id,
            group_id=default_group_id,
            group_name=f"闲鱼默认配置-{config_id}",
            auto_reply_enabled=True,
            keyword_detection_enabled=True,
            faq_enabled=True,
            llm_enabled=True,
            status="active",
            message_save_enabled=True,
            message_save_type="database",
            message_save_scope="all",
            context_config={"max_history_messages": 15, "llm_message_merge_delay_seconds": 3},
        )
        db.add(group)
        db.commit()
        db.refresh(group)
        return group

    def _save_message(
        self,
        db: Session,
        config_id: int,
        group: WeChatGroup,
        message_group_id: str,
        content: str,
        sender_id: str,
        sender_name: str,
        create_time: int,
    ):
        """保存闲鱼聊天消息，message_group_id 用于标识具体会话（item_id + user_id）"""
        try:
            if create_time:
                msg_time = datetime.fromtimestamp(create_time / 1000, tz=timezone.utc)
            else:
                msg_time = utc_now()
            message_id = f"{message_group_id}_{int(msg_time.timestamp())}"
            message = WeChatMessage(
                config_id=config_id,
                message_id=message_id,
                group_id=message_group_id,
                receiver_id=message_group_id,
                sender_id=sender_id or "",
                sender_name=sender_name or "未知用户",
                message_type="text",
                content=content or "",
                timestamp=msg_time,
                direction="incoming",
                status="received",
                processed=False,
                auto_reply=False,
            )
            db.add(message)
            db.commit()
            logger.debug(f"[XianyuService] 消息已保存: {message_id}")
        except Exception as e:
            logger.error(f"[XianyuService] 保存消息失败: {e}")
            db.rollback()

    @staticmethod
    def save_outgoing_text_message(config_id: int, group_id: str, content: str) -> None:
        """将己方发送的文本写入 wechat_messages（与自动回复落库字段一致）。"""
        gid = (group_id or "").strip()
        if not gid:
            logger.warning("[XianyuService] save_outgoing_text_message 跳过：group_id 为空")
            return
        db = SessionLocal()
        try:
            msg_time = utc_now()
            message_id = f"{gid}_reply_{int(msg_time.timestamp())}"
            message = WeChatMessage(
                config_id=config_id,
                message_id=message_id,
                group_id=gid,
                receiver_id=gid,
                sender_id="self",
                sender_name="self",
                message_type="text",
                content=content or "",
                timestamp=msg_time,
                direction="outgoing",
                status="sent",
                processed=True,
                auto_reply=True,
            )
            db.add(message)
            db.commit()
        except Exception as e:
            logger.error(f"[XianyuService] 保存回复消息失败: {e}")
            db.rollback()
        finally:
            db.close()

    def _save_reply_message(
        self,
        config_id: int,
        group_id: str,
        content: str,
    ):
        """保存机器人回复消息"""
        XianyuService.save_outgoing_text_message(config_id, group_id, content)

    @staticmethod
    def _normalize_reply_type(reply_type: Any) -> str:
        """将 reply_type 规范为小写字符串（兼容 str 与 str Enum）。"""
        if reply_type is None:
            return "text"
        if isinstance(reply_type, str):
            return reply_type.lower()
        value = getattr(reply_type, "value", None)
        if isinstance(value, str):
            return value.lower()
        return str(reply_type).lower()

    @staticmethod
    def _run_coro_sync(coro, timeout: float = 30.0):
        """在任意线程中安全运行协程（与 _handle_auto_reply 中原有逻辑一致，供智能回复与 action 复用）。"""
        async def _runner():
            return await coro

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(lambda: asyncio.run(_runner()))
                    return future.result(timeout=timeout)
            return loop.run_until_complete(_runner())
        except RuntimeError:
            return asyncio.run(_runner())

    @staticmethod
    def _group_to_dict(group: WeChatGroup) -> Dict[str, Any]:
        return {
            "group_id": group.group_id,
            "group_name": group.group_name,
            "config_id": group.config_id,
            "chat_type": ChatType.FRIEND,
            "auto_reply_enabled": group.auto_reply_enabled,
            "keyword_detection_enabled": group.keyword_detection_enabled,
            "faq_enabled": group.faq_enabled,
            "llm_enabled": group.llm_enabled,
            "llm_prompt": group.llm_prompt,
            "knowledge_base": group.knowledge_base,
            "trigger_word": group.trigger_word,
            "context_config": group.context_config or {},
            "is_xianyu": True,
            "llm_platform": "xianyu",
        }

    def _handle_auto_reply(
        self,
        config: WeChatConfig,
        group_config: WeChatGroup,
        message_content: str,
        sender_id: str,
        sender_name: str,
        chat_id: str,
        session: XianyuSession,
        message_group_id: str = "",
        db: Optional[Session] = None,
    ):
        """处理闲鱼消息自动回复（关键词 -> FAQ -> 大模型）"""
        reply_group_id = message_group_id or group_config.group_id
        group_config_dict = self._group_to_dict(group_config)
        # 用实际会话的 group_id 覆盖配置的 group_id，用于获取正确的聊天历史
        group_config_dict["group_id"] = reply_group_id
        # 闲鱼会话信息，供 LLM 工具调用（如 send_media）时从 context 取 chat_id / to_id
        group_config_dict["xianyu_chat_id"] = chat_id
        group_config_dict["xianyu_to_id"] = sender_id
        # 始终带上该账号默认配置名，使「宝贝配置」与「默认配置」两种规则都能命中
        config_id = getattr(group_config, "config_id", None)
        default_group_name: Optional[str] = None
        if config_id is not None and db is not None:
            default_group = (
                db.query(WeChatGroup)
                .filter(
                    WeChatGroup.config_id == config_id,
                    WeChatGroup.group_id == f"xianyu_default_{config_id}",
                )
                .first()
            )
            if default_group:
                default_group_name = default_group.group_name
        if default_group_name is None and config_id is not None:
            default_group_name = f"闲鱼默认配置-{config_id}"
        if default_group_name:
            group_config_dict["keyword_match_group_name"] = default_group_name

        async def run_reply():
            return await self.intelligent_reply_service.process_message_async(
                group_config=group_config_dict,
                user_message=message_content,
                user_id=sender_id,
                user_name=sender_name,
            )

        try:
            reply_result = XianyuService._run_coro_sync(run_reply(), timeout=30.0)
        except Exception as e:
            logger.error(f"[XianyuService] 智能回复异常: {e}", exc_info=True)
            return

        reply_content = reply_result.get("content")

        if reply_result.get("success") and reply_result.get("match_type") == "keyword" and (
            reply_content is None or (isinstance(reply_content, str) and not reply_content.strip())
        ):
            return

        if reply_result.get("success") and reply_content:
            # 再次检查人工接管状态，避免在状态切换后仍发送自动回复
            if self.is_manual_takeover(config.id, reply_group_id):
                logger.info(
                    f"[XianyuService] 会话处于人工接管状态（发送前二次检查），跳过自动回复: "
                    f"config={config.id}, group={reply_group_id}"
                )
                return
            reply_type = XianyuService._normalize_reply_type(reply_result.get("reply_type"))
            metadata = reply_result.get("metadata") or {}
            if reply_type == "combined":
                self._send_combined_reply(
                    config.id, session, chat_id, sender_id, reply_group_id, reply_content
                )
            elif reply_type == "action":
                self._send_action_reply(
                    config=config,
                    session=session,
                    chat_id=chat_id,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    reply_group_id=reply_group_id,
                    group_name=getattr(group_config, "group_name", "") or "",
                    message_content=message_content,
                    reply_content=reply_content,
                    metadata=metadata,
                )
            elif reply_type == "image":
                self._send_reply(
                    config.id, session, chat_id, sender_id, text="", image_path_or_url=reply_content
                )
                self._save_reply_message(config.id, reply_group_id, reply_content)
            else:
                self._send_reply(config.id, session, chat_id, sender_id, reply_content)
                self._save_reply_message(config.id, reply_group_id, reply_content)
            logger.info(
                f"[XianyuService] 自动回复已发送: group={reply_group_id}, type={reply_result.get('match_type')}, reply_type={reply_type}"
            )
            return

        if reply_result.get("async_llm_pending") or reply_result.get("needs_llm") or (
            getattr(group_config, "llm_enabled", False) and not reply_result.get("success")
        ):
            self._buffer_llm_message(
                config_id=config.id,
                group_config=group_config,
                message_content=message_content,
                sender_id=sender_id,
                sender_name=sender_name,
                chat_id=chat_id,
                session=session,
                message_group_id=reply_group_id,
            )

    def _send_combined_reply(
        self,
        config_id: int,
        session: XianyuSession,
        chat_id: str,
        to_id: str,
        reply_group_id: str,
        reply_content: str,
    ) -> None:
        """解析关键词「组合消息」JSON，按条发送文本或图片（与微信侧语义一致）。"""
        try:
            combined_messages = json.loads(reply_content)
        except json.JSONDecodeError as e:
            logger.error(f"[XianyuService] 解析组合消息 JSON 失败: {e}, 内容: {reply_content[:200]!r}")
            return
        if not isinstance(combined_messages, list):
            logger.error(f"[XianyuService] 组合消息格式错误（非列表）: {reply_content[:200]!r}")
            return
        for i, msg_data in enumerate(combined_messages):
            if not isinstance(msg_data, dict):
                logger.warning(f"[XianyuService] 组合消息第 {i + 1} 条格式无效，已跳过")
                continue
            raw_content = msg_data.get("content", "")
            if not isinstance(raw_content, str) or not raw_content.strip():
                continue
            item_type = str(msg_data.get("type", "text") or "text").lower()
            try:
                if item_type == "image":
                    path_or_url = raw_content.strip()
                    self._send_reply(
                        config_id, session, chat_id, to_id, text="", image_path_or_url=path_or_url
                    )
                    XianyuService.save_outgoing_text_message(config_id, reply_group_id, path_or_url)
                else:
                    text_out = raw_content.strip()
                    self._send_reply(config_id, session, chat_id, to_id, text_out)
                    XianyuService.save_outgoing_text_message(config_id, reply_group_id, text_out)
                logger.info(
                    f"[XianyuService] 组合消息第 {i + 1}/{len(combined_messages)} 条已发送: type={item_type}"
                )
            except Exception as e:
                logger.error(
                    f"[XianyuService] 组合消息第 {i + 1} 条发送失败: type={item_type}, err={e}",
                    exc_info=True,
                )

    def _send_action_reply(
        self,
        config: WeChatConfig,
        session: XianyuSession,
        chat_id: str,
        sender_id: str,
        sender_name: str,
        reply_group_id: str,
        group_name: str,
        message_content: str,
        reply_content: str,
        metadata: Dict[str, Any],
    ) -> None:
        """执行关键词「动作」Python 代码，将 stdout 作为文本发到闲鱼会话。"""
        tool_service = getattr(self.intelligent_reply_service, "tool_execution_service", None)
        if tool_service is None:
            logger.error("[XianyuService] 工具执行服务未初始化，跳过 action 关键词回复")
            return
        from schemas.tool_calling import ToolCall, ToolExecutionRequest, ToolType

        # 与 WeChatService._send_reply_message 中 action 分支对齐，并补充闲鱼会话字段
        context_info: Dict[str, Any] = {
            "user_id": sender_id,
            "group_id": reply_group_id,
            "group_name": group_name,
            "message_content": message_content,
            "keyword": metadata.get("keyword", ""),
            "message_timestamp": datetime.now(timezone.utc).isoformat(),
            "message_type": "",
            "sender_id": sender_id,
            "sender_name": sender_name,
            "chat_type": ChatType.FRIEND.value,
            "direction": "incoming",
            "xianyu_chat_id": chat_id,
            "xianyu_to_id": sender_id,
        }
        tool_call = ToolCall(
            tool_name="python_code_executor",
            tool_type=ToolType.SYSTEM_ACTION,
            parameters={"code": reply_content, "context": context_info},
        )
        tool_request = ToolExecutionRequest(
            tool_calls=[tool_call],
            user_id=sender_id,
            group_id=reply_group_id,
            group_name=group_name,
            config_id=config.id,
            parallel_execution=False,
        )
        try:
            execution_result = XianyuService._run_coro_sync(
                tool_service.execute_tools(tool_request),
                timeout=120.0,
            )
        except Exception as e:
            logger.error(f"[XianyuService] action 关键词工具执行异常: {e}", exc_info=True)
            return
        if not execution_result.success or not execution_result.results:
            logger.error(
                f"[XianyuService] action 关键词工具执行失败: errors={getattr(execution_result, 'errors', None)}"
            )
            return
        result_data = execution_result.results[0].result_data or {}
        if not result_data.get("success", False):
            logger.info("[XianyuService] action 关键词代码执行未返回 success，不向买家发送错误详情")
            return
        nested_result = result_data.get("result", {}) or {}
        output = nested_result.get("stdout", "")
        if not (isinstance(output, str) and output.strip()):
            logger.info("[XianyuService] action 关键词执行成功但 stdout 为空，不发送消息")
            return
        text_out = output.strip()
        self._send_reply(config.id, session, chat_id, sender_id, text_out)
        XianyuService.save_outgoing_text_message(config.id, reply_group_id, text_out)

    def _send_reply(
        self,
        config_id: int,
        session: XianyuSession,
        chat_id: str,
        to_id: str,
        text: str,
        image_path_or_url: str | None = None,
    ):
        """通过 XianyuSession 发送回复（按账号节流）。支持仅发图或仅发文。"""
        send_lock = self._get_send_lock(config_id)

        with send_lock:
            now = time.time()
            last_time = XianyuService._last_send_times.get(config_id)

            # 只有存在上次发送记录时才需要检查最小间隔和随机延时
            if last_time is not None:
                try:
                    db = SessionLocal()
                    config_manager = get_config_manager(db)
                    min_interval = float(
                        config_manager.get_config("xianyu.api_call_min_interval", 3.0) or 0.0
                    )
                    delay_min = float(
                        config_manager.get_config("xianyu.api_call_delay_range_min", 1.0) or 0.0
                    )
                    delay_max = float(
                        config_manager.get_config("xianyu.api_call_delay_range_max", 5.0) or 0.0
                    )
                except Exception as e:
                    logger.warning(f"[XianyuService] 获取发送间隔配置失败，使用默认值: {e}")
                    min_interval, delay_min, delay_max = 3.0, 1.0, 5.0
                finally:
                    try:
                        db.close()
                    except Exception:
                        pass

                if min_interval > 0:
                    elapsed = now - last_time
                    if elapsed < min_interval:
                        base_wait = min_interval - elapsed
                        extra_wait = 0.0
                        if delay_max > 0 and delay_max >= delay_min >= 0:
                            extra_wait = random.uniform(delay_min, delay_max)
                        sleep_seconds = max(base_wait, extra_wait)
                        logger.info(
                            f"[XianyuService] 发送节流：config_id={config_id}, "
                            f"elapsed={elapsed:.2f}s, sleep={sleep_seconds:.2f}s"
                        )
                        try:
                            time.sleep(sleep_seconds)
                        except Exception:
                            # sleep 被中断不应影响后续发送
                            pass

            try:
                if image_path_or_url:
                    session.send_image(chat_id, to_id, image_path_or_url)
                else:
                    session.send_message(chat_id, to_id, text)
                XianyuService._last_send_times[config_id] = time.time()
            except Exception as e:
                logger.error(f"[XianyuService] 发送消息失败: {e}")

    def _buffer_llm_message(
        self,
        config_id: int,
        group_config: WeChatGroup,
        message_content: str,
        sender_id: str,
        sender_name: str,
        chat_id: str,
        session: XianyuSession,
        message_group_id: str = "",
    ):
        """将需大模型回复的消息加入缓冲，支持多条消息合并"""
        group_id = message_group_id or group_config.group_id
        context_config = getattr(group_config, "context_config", None) or {}
        merge_delay = context_config.get("llm_message_merge_delay_seconds", 3)
        try:
            merge_delay = float(merge_delay)
        except (TypeError, ValueError):
            merge_delay = 3

        message_data = {
            "chat_id": chat_id,
            "sender_id": sender_id,
            "sender_name": sender_name,
            "content": message_content,
            "config_id": config_id,
        }
        group_config_dict = self._group_to_dict(group_config)
        group_config_dict["group_id"] = group_id
        group_config_dict["xianyu_chat_id"] = chat_id
        group_config_dict["xianyu_to_id"] = sender_id
        buffer_key = (config_id, group_id, str(sender_id))

        if merge_delay <= 0:
            logger.info(f"[XianyuService] LLM 消息合并已关闭，直接处理: group={group_id}")
            self._llm_executor.submit(
                self._send_llm_reply, config_id, message_data, group_config_dict, chat_id, group_id, session
            )
            return

        def _do_flush():
            self._flush_llm_buffer(config_id, group_id, str(sender_id), chat_id, session)

        with XianyuService._llm_buffer_lock:
            if buffer_key in XianyuService._llm_message_buffer:
                entry = XianyuService._llm_message_buffer[buffer_key]
                entry["messages"].append(message_data)
                if entry.get("timer"):
                    try:
                        entry["timer"].cancel()
                    except Exception:
                        pass
                entry["timer"] = threading.Timer(merge_delay, _do_flush)
                entry["timer"].daemon = True
                entry["timer"].start()
                logger.info(
                    f"[XianyuService] LLM 消息追加到缓冲，共 {len(entry['messages'])} 条: group={group_id}"
                )
            else:
                XianyuService._llm_message_buffer[buffer_key] = {
                    "messages": [message_data],
                    "group_config_dict": group_config_dict,
                    "chat_id": chat_id,
                    "session": session,
                    "timer": None,
                }
                entry = XianyuService._llm_message_buffer[buffer_key]
                entry["timer"] = threading.Timer(merge_delay, _do_flush)
                entry["timer"].daemon = True
                entry["timer"].start()
                logger.info(
                    f"[XianyuService] LLM 消息加入缓冲，等待 {merge_delay}s: group={group_id}"
                )

    def _flush_llm_buffer(
        self, config_id: int, group_id: str, sender_id: str, chat_id: str, session: XianyuSession
    ):
        """从缓冲中取出消息，合并后提交大模型"""
        with XianyuService._llm_buffer_lock:
            buffer_key = (config_id, group_id, sender_id)
            if buffer_key not in XianyuService._llm_message_buffer:
                return
            entry = XianyuService._llm_message_buffer.pop(buffer_key)
            if entry.get("timer"):
                try:
                    entry["timer"].cancel()
                except Exception:
                    pass

        messages = entry["messages"]
        if not messages:
            return
        logger.info(f"[XianyuService] 合并 {len(messages)} 条消息提交大模型: group={group_id}")

        def _run_batch():
            db = SessionLocal()
            try:
                svc = XianyuService(db)
                svc._send_llm_reply_batch(
                    config_id=config_id,
                    messages_data=messages,
                    group_config=entry["group_config_dict"],
                    chat_id=chat_id,
                    message_group_id=group_id,
                    session=session,
                )
            finally:
                db.close()

        self._llm_executor.submit(_run_batch)

    def _send_llm_reply(
        self,
        config_id: int,
        message_data: Dict[str, Any],
        group_config: Dict[str, Any],
        chat_id: str,
        message_group_id: str,
        session: XianyuSession,
    ):
        """单条消息大模型回复"""
        self._send_llm_reply_batch(config_id, [message_data], group_config, chat_id, message_group_id, session)

    def _send_llm_reply_batch(
        self,
        config_id: int,
        messages_data: List[Dict[str, Any]],
        group_config: Dict[str, Any],
        chat_id: str,
        message_group_id: str,
        session: XianyuSession,
    ):
        """批量消息大模型回复"""
        if not messages_data:
            return

        first_msg = messages_data[0]
        group_id = group_config.get("group_id", "")
        group_lock = self._get_group_lock(group_id)
        group_lock.acquire()

        try:
            intelligent_reply_service = self.intelligent_reply_service
            if intelligent_reply_service is None:
                logger.warning("[XianyuService] 智能回复服务未初始化")
                return

            processed_messages = [m.get("content", "") for m in messages_data]
            llm_result = self._run_coroutine_in_new_loop(
                intelligent_reply_service._llm_reply(
                    message=processed_messages,
                    group_config=group_config,
                    user_id=first_msg.get("sender_id", ""),
                    user_name=first_msg.get("sender_name", ""),
                )
            )

            if llm_result.get("success"):
                reply_content = llm_result.get("content")
                tool_execution_request = llm_result.get("metadata", {}).get("tool_execution_request")
                requires_tool_result = bool(
                    llm_result.get("metadata", {}).get("requires_tool_result")
                    or (tool_execution_request or {}).get("requires_tool_result")
                )

                second_reply = None
                if requires_tool_result and tool_execution_request:
                    logger.info("[XianyuService] 触发双阶段流程，先执行工具后生成最终回复")
                    try:
                        tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="XianyuService",
                        )
                        tool_summary = self._build_tool_result_summary(tool_response)
                        second_reply = self._generate_followup_reply_with_tool_result(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            tool_summary=tool_summary,
                            log_prefix="XianyuService",
                        )
                        if second_reply:
                            reply_content = second_reply
                    except Exception as e:
                        logger.error(f"[XianyuService] 双阶段流程执行异常，回退首轮回复: {e}", exc_info=True)

                reply_sent = False
                llm_reply_type = "text" if second_reply else llm_result.get("reply_type", "text")
                llm_reply_type = self._normalize_reply_type(llm_reply_type)
                if reply_content or llm_reply_type == "combined":
                    sender_id = first_msg.get("sender_id", "")
                    target_group_id = message_group_id or group_id
                    if self.is_manual_takeover(config_id, target_group_id):
                        logger.info(
                            f"[XianyuService] 会话处于人工接管状态（LLM 发送前二次检查），跳过自动回复: "
                            f"config={config_id}, group={target_group_id}"
                        )
                    elif llm_reply_type == "combined" and reply_content:
                        self._send_combined_reply(
                            config_id, session, chat_id, sender_id, target_group_id, reply_content
                        )
                        reply_sent = True
                        logger.info(f"[XianyuService] LLM 组合回复已发送: group={target_group_id}")
                    elif reply_content and str(reply_content).strip():
                        self._send_reply(config_id, session, chat_id, sender_id, reply_content)
                        self._save_reply_message(config_id, target_group_id, reply_content)
                        reply_sent = True
                        logger.info(f"[XianyuService] LLM 批量回复已发送: group={target_group_id}")
                else:
                    logger.debug(f"[XianyuService] LLM 回复内容为空: group={group_id}")

                if tool_execution_request and not requires_tool_result:
                    n_nonblocking = len(tool_execution_request.get("tool_calls", []))
                    if reply_sent:
                        logger.info(
                            f"[XianyuService] 回复已发送，开始执行 {n_nonblocking} 个非阻塞工具..."
                        )
                    else:
                        logger.info(
                            f"[XianyuService] 无首轮回复或本轮未成功发送，仍执行 {n_nonblocking} 个非阻塞工具"
                        )
                    try:
                        self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="XianyuService",
                        )
                    except Exception as e:
                        logger.error(f"[XianyuService] 工具执行异常: {e}", exc_info=True)
            else:
                logger.warning(
                    f"[XianyuService] LLM 回复失败: {llm_result.get('error', '未知错误')}"
                )
        except Exception as e:
            logger.exception(f"[XianyuService] LLM 处理异常: {e}")
        finally:
            group_lock.release()

    @staticmethod
    def _run_coroutine_in_new_loop(coro):
        """在独立事件循环中同步执行协程。"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(coro)
        finally:
            try:
                loop.stop()
            except Exception:
                pass
            if not loop.is_closed():
                loop.close()

    def _execute_tool_request(
        self,
        intelligent_reply_service: Any,
        tool_execution_request: Dict[str, Any],
        log_prefix: str,
    ):
        from schemas.tool_calling import ToolExecutionRequest, ToolCall, ToolCallStatus

        if not tool_execution_request:
            return None

        if intelligent_reply_service.tool_execution_service is None:
            logger.error(f"[{log_prefix}] 工具执行服务未初始化，跳过工具调用")
            return None

        tool_calls = [ToolCall(**tc) for tc in tool_execution_request.get("tool_calls", [])]
        if not tool_calls:
            logger.info(f"[{log_prefix}] 工具调用列表为空，跳过执行")
            return None

        tool_request = ToolExecutionRequest(
            tool_calls=tool_calls,
            user_id=tool_execution_request.get("user_id"),
            group_id=tool_execution_request.get("group_id"),
            group_name=tool_execution_request.get("group_name"),
            config_id=tool_execution_request.get("config_id"),
            llm_config_id=tool_execution_request.get("llm_config_id"),
            context=tool_execution_request.get("context", {}),
        )
        tool_response = self._run_coroutine_in_new_loop(
            intelligent_reply_service.tool_execution_service.execute_tools(tool_request)
        )
        from services.tool_execution_service import strip_recent_chat_history_if_cleared

        strip_recent_chat_history_if_cleared(tool_execution_request, tool_response)
        logger.info(
            f"[{log_prefix}] 工具执行完成 - 成功: {tool_response.success_count}, 失败: {tool_response.failed_count}"
        )
        for tool_result in tool_response.results:
            if tool_result.status == ToolCallStatus.SUCCESS:
                logger.info(f"[{log_prefix}] 工具 {tool_result.tool_name} 执行成功")
            else:
                logger.warning(f"[{log_prefix}] 工具 {tool_result.tool_name} 执行失败: {tool_result.error_message}")
        return tool_response

    @staticmethod
    def _build_tool_result_summary(tool_response: Any) -> str:
        if not tool_response:
            return "未执行任何工具。"
        lines: List[str] = []
        lines.append(f"工具执行汇总：成功 {tool_response.success_count}，失败 {tool_response.failed_count}。")
        for idx, item in enumerate(tool_response.results, start=1):
            if item.status.value == "success":
                result_json = json.dumps(item.result_data or {}, ensure_ascii=False)
                lines.append(f"{idx}. {item.tool_name}：成功，结果={result_json}")
            else:
                lines.append(f"{idx}. {item.tool_name}：失败，错误={item.error_message or '未知错误'}")
        return "\n".join(lines)

    def _generate_followup_reply_with_tool_result(
        self,
        intelligent_reply_service: Any,
        tool_execution_request: Dict[str, Any],
        tool_summary: str,
        log_prefix: str,
    ) -> Optional[str]:
        llm_service = getattr(intelligent_reply_service, "llm_service", None)
        if llm_service is None:
            logger.warning(f"[{log_prefix}] LLM 服务不可用，无法进行二次回复")
            return None

        original_user_message = tool_execution_request.get("original_user_message", "")
        followup_style_prompt = (tool_execution_request.get("followup_style_prompt") or "").strip()
        logger.info(
            f"[{log_prefix}] 二次LLM是否注入首轮风格提示: {bool(followup_style_prompt)}, "
            f"提示词长度: {len(followup_style_prompt)}"
        )
        system_parts: List[str] = []
        system_parts.append("你是客服回复助手。请基于工具执行结果给出最终可发送给用户的答复。")
        if followup_style_prompt:
            system_parts.append("【首轮风格与角色约束】")
            system_parts.append(followup_style_prompt)
        system_parts.append(
            "【输出要求】不要输出 JSON，不要描述内部执行过程。若与风格设定冲突，以本条输出要求和工具结果事实为准。"
        )
        system_message = "\n\n".join(system_parts)
        user_message = (
            f"用户原始问题：{original_user_message}\n\n"
            f"【工具执行结果】\n{tool_summary}\n\n"
            "请直接输出最终回复内容。"
        )
        llm_config_id = tool_execution_request.get("llm_config_id")
        llm_response = self._run_coroutine_in_new_loop(
            llm_service.generate_response_with_messages(
                system_message=system_message,
                user_message=user_message,
                config_id=llm_config_id,
            )
        )
        if not llm_response.get("success"):
            logger.warning(f"[{log_prefix}] 二次 LLM 生成失败: {llm_response.get('error', '未知错误')}")
            return None
        return (llm_response.get("content") or "").strip() or None

    @staticmethod
    def reset_all_connection_status():
        """服务器启动时重置所有闲鱼配置的连接状态"""
        db = SessionLocal()
        try:
            db.query(WeChatConfig).filter(WeChatConfig.account_type == "xianyu").update(
                {"connection_status": "disconnected"}
            )
            db.commit()
            logger.info("[XianyuService] 已重置所有闲鱼配置连接状态为 disconnected")
        except Exception as e:
            logger.error(f"[XianyuService] 重置连接状态失败: {e}")
            db.rollback()
        finally:
            db.close()
