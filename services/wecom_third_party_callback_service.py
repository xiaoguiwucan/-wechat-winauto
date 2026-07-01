"""
企业微信第三方API消息回调处理服务

处理第三方API推送的各种消息类型
"""
import logging
import copy
import asyncio
import json
import threading
import time
import base64
import os
import requests
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import inspect, desc

from services.wecom_third_party_service import WeComThirdPartyInstanceRepository, WeComThirdPartyService
from services.intelligent_reply_service import IntelligentReplyService
from services.friend_auto_reply_service import FriendAutoReplyService
from models.llm_config import LLMConfig
from models.wechat_group import WeChatMessage, WeChatGroup, WeChatConfig, WeChatFriend
from schemas.wechat import ChatType
from config.logging import api_logger
from utils.config_manager import get_config_manager
from utils.wecom_image_llm_recognition import is_wecom_image_recognized_for_auto_reply
from database.base import SessionLocal
from utils.datetime_utc import timestamp_to_utc, utc_now
from services.tool_execution_service import (
    cancel_no_reply_followup_after_blocking_tools_if_requested,
    tool_response_sent_wechat_notification_to_chat,
)

logger = logging.getLogger(__name__)

# 企微第三方协议：系统/通知类 msgType（cmd=15000），不保存、不取消待回复、不自动回复。
# 1006（群新增）、1011（好友添加成功）有单独业务逻辑，不在此集合内。
WECOM_SKIP_NORMAL_MSG_TYPES = frozenset({
    1001, 1003, 1005, 1022, 1023, 1043,
    2001, 2002, 2005, 2055,
    2104, 2115, 2118, 2131, 2160, 2161, 2185, 2186, 2188, 2313,
})

# 群成员变化通知 msgType（出站回调 group_member_join / group_member_quit）
WECOM_GROUP_MEMBER_CHANGE_MSG_TYPES = frozenset({1002, 1005})

# 线程本地存储：为每个线程创建独立的服务实例
_thread_local = threading.local()


class WeComThirdPartyCallbackService:
    """企业微信第三方API回调处理服务"""
    
    # 类变量：人工接管状态管理（所有实例共享，避免每次请求重置状态）
    # key: chat_id (聊天配置ID或私聊ID), value: bool (True表示被人工接管，自动回复已关闭)
    _manual_takeover_status: Dict[str, bool] = {}
    # 类变量：群组消息处理锁（所有实例共享）
    # key: group_id (聊天配置ID或私聊ID), value: threading.Lock
    _group_locks: Dict[str, threading.Lock] = {}
    _group_locks_lock = threading.Lock()
    # 同聊天入站串行：语音转写与自动回复顺序与微信一致
    _chat_inbound_locks: Dict[str, threading.Lock] = {}
    _chat_inbound_locks_lock = threading.Lock()
    # 类变量：最新的服务器地址（所有实例共享，用于同步更新）
    _latest_server_url: Optional[str] = None
    _server_url_lock = threading.Lock()
    # 类变量：LLM 消息缓冲，用于合并同人同聊天的多条消息
    # key: (guid, chat_id, sender_id), value: {messages, timer, group_config_dict, license_code}
    _llm_message_buffer: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    _llm_buffer_lock: threading.Lock = threading.Lock()
    # 类变量：异步文件下载待处理映射。key: requestId，value: {"full_path": Path, "relative_path": str}
    # 发送异步下载请求后仅得到 requestId 时写入；cmd=20000 回调里拿到 cloudUrl 后根据 requestId 取路径并下载落盘
    _pending_async_downloads: Dict[str, Dict[str, Any]] = {}
    _pending_async_downloads_lock: threading.Lock = threading.Lock()
    # 无回复续聊计时（企微第三方通路；与个人微信 WeChatService 实例内计时器独立）
    _no_reply_followup_timers: Dict[str, threading.Timer] = {}
    _no_reply_followup_timers_lock = threading.Lock()
    _no_reply_followup_sent_count: Dict[str, int] = {}
    _outbound_callback_executor: ThreadPoolExecutor = ThreadPoolExecutor(
        max_workers=3, thread_name_prefix="WeCom-Outbound-Callback"
    )

    def __init__(self, db: Session):
        """
        初始化回调处理服务
        
        Args:
            db: 数据库会话
        """
        self.db = db
        self.repo = WeComThirdPartyInstanceRepository(db)
        # 初始化配置管理器（在初始化时设置一次，避免重复获取）
        self.config_manager = get_config_manager(db)
        # 初始化智能回复服务
        self.intelligent_reply_service = IntelligentReplyService(db)
        # 初始化第三方API服务（用于发送消息）
        # 从配置中获取服务器地址
        server_url = self.config_manager.get_config('wecom_third_party.server_url', '')
        if not server_url:
            logger.warning("企业微信第三方API服务器地址未配置，wecom_service可能无法正常工作")
            server_url = ''  # 使用空字符串作为默认值，避免初始化失败
        self.wecom_service = WeComThirdPartyService(server_url=server_url, db=db)
        # 初始化好友自动回复服务
        self.friend_auto_reply_service = FriendAutoReplyService(db)
        
        # 创建线程池用于异步处理大模型回复
        self._llm_executor = ThreadPoolExecutor(max_workers=5, thread_name_prefix="WeCom-LLM-Reply")
        
        # 待回复任务字典：key为chat_id，value为该群组的待回复任务列表
        self.pending_reply_tasks: Dict[str, List[asyncio.Task]] = {}
    
    def _safe_commit(self, max_retries: int = 3) -> bool:
        """
        安全地提交数据库会话，处理并发冲突
        
        Args:
            max_retries: 最大重试次数
        
        Returns:
            True if commit succeeded, False otherwise
        """
        from sqlalchemy.exc import IllegalStateChangeError, InvalidRequestError
        
        for attempt in range(max_retries):
            try:
                # 检查会话是否处于有效状态
                if self.db.is_active:
                    self.db.commit()
                    return True
                else:
                    logger.warning(f"数据库会话不活跃，无法提交 (尝试 {attempt + 1}/{max_retries})")
                    if attempt < max_retries - 1:
                        time.sleep(0.1 * (attempt + 1))  # 指数退避
                        continue
                    return False
            except (IllegalStateChangeError, InvalidRequestError) as e:
                error_msg = str(e)
                if "commit() is already in progress" in error_msg or "CLOSED" in error_msg:
                    logger.warning(
                        f"数据库提交冲突 (尝试 {attempt + 1}/{max_retries}): {error_msg}. "
                        f"等待后重试..."
                    )
                    if attempt < max_retries - 1:
                        # 尝试回滚并等待
                        try:
                            self.db.rollback()
                        except Exception:
                            pass  # 忽略回滚错误
                        time.sleep(0.1 * (attempt + 1))  # 指数退避
                        continue
                    else:
                        logger.error(f"数据库提交失败，已重试 {max_retries} 次: {error_msg}")
                        try:
                            self.db.rollback()
                        except Exception:
                            pass
                        return False
                else:
                    # 其他类型的错误，直接返回
                    logger.error(f"数据库提交失败: {error_msg}", exc_info=True)
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    return False
            except Exception as e:
                logger.error(f"数据库提交时发生未知错误: {e}", exc_info=True)
                try:
                    self.db.rollback()
                except Exception:
                    pass
                return False
        
        return False
    
    def _safe_rollback(self) -> bool:
        """
        安全地回滚数据库会话
        
        Returns:
            True if rollback succeeded, False otherwise
        """
        try:
            if self.db.is_active:
                self.db.rollback()
                return True
            return False
        except Exception as e:
            logger.warning(f"数据库回滚失败: {e}")
            return False
    
    def update_server_url(self, server_url: str):
        """
        更新服务器地址
        
        同时更新类变量，确保所有线程的服务实例都能获取到最新的地址。
        
        Args:
            server_url: 新的服务器地址
        """
        # 更新类变量（所有实例共享）
        with WeComThirdPartyCallbackService._server_url_lock:
            WeComThirdPartyCallbackService._latest_server_url = server_url
        
        # 更新当前实例的服务器地址
        if self.wecom_service:
            self.wecom_service.update_server_url(server_url)
            logger.info(f"回调服务已更新服务器地址: {server_url}")
        else:
            logger.warning("回调服务的wecom_service未初始化，无法更新服务器地址")
    
    def process_callback(self, callback_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理回调消息
        
        Args:
            callback_data: 回调数据（JSON格式）
        
        Returns:
            处理结果
        """
        try:
            # 检查服务器授权状态（如果是服务器授权模式）
            from core.license_guard import require_inbound_capability
            if not require_inbound_capability("wecom_third_party.process_callback"):
                return {
                    'code': 0,
                    'msg': 'success',
                    'data': []
                }
            
            logger.info("=== 开始处理回调消息 ===")
            logger.debug(f"回调数据完整内容: {callback_data}")
            code = callback_data.get('code', -1)
            msg = callback_data.get('msg', '')
            data_list = callback_data.get('data', [])
            
            logger.info(
                f"回调消息基本信息 - "
                f"code: {code}, "
                f"msg: {msg}, "
                f"data_list_type: {type(data_list).__name__}, "
                f"data_list_length: {len(data_list) if isinstance(data_list, list) else 'N/A'}"
            )
            
            if code != 0:
                logger.warning(
                    f"回调消息code不为0 - "
                    f"code: {code}, "
                    f"msg: {msg}, "
                    f"callback_data: {callback_data}"
                )
                return {'success': False, 'message': msg}
            
            if not isinstance(data_list, list) or not data_list:
                logger.warning(f"回调数据列表为空或格式错误 - data_list: {data_list}")
                return {'success': True, 'message': '数据列表为空，无需处理'}
            
            logger.info(f"开始处理 {len(data_list)} 条回调数据")
            
            # 处理数据列表
            processed_count = 0
            skipped_count = 0
            error_count = 0
            
            for idx, data in enumerate(data_list):
                logger.debug(f"处理第 {idx + 1}/{len(data_list)} 条数据: {data}")
                
                cmd = data.get('cmd')
                guid = data.get('guid')
                msg_type = data.get('msgType')
                
                logger.info(
                    f"处理回调数据项[{idx}] - "
                    f"cmd: {cmd}, "
                    f"guid: {guid}, "
                    f"msgType: {msg_type}, "
                    f"data_keys: {list(data.keys())}"
                )
                
                if not guid:
                    logger.warning(f"回调数据项[{idx}]缺少guid，跳过处理 - data: {data}")
                    skipped_count += 1
                    continue
                
                # 根据cmd类型处理
                try:
                    if cmd == 11016:
                        # 账号状态变化消息
                        logger.info(f"处理账号状态变化消息 - guid: {guid}, cmd: {cmd}")
                        self._handle_account_status_change(guid, data)
                        processed_count += 1
                    elif cmd == 20000:
                        # API异步消息
                        logger.info(f"处理API异步消息 - guid: {guid}, cmd: {cmd}")
                        self._handle_api_async_message(guid, data)
                        processed_count += 1
                    elif cmd == 15500:
                        # 系统消息
                        logger.info(f"处理系统消息 - guid: {guid}, cmd: {cmd}, msgType: {msg_type}")
                        self._handle_system_message(guid, data)
                        processed_count += 1
                    elif cmd == 15000:
                        # 普通消息
                        logger.info(f"处理普通消息 - guid: {guid}, cmd: {cmd}, msgType: {msg_type}")
                        self._handle_normal_message(guid, data)
                        processed_count += 1
                    else:
                        logger.debug(
                            f"未处理的cmd类型 - "
                            f"guid: {guid}, "
                            f"cmd: {cmd}, "
                            f"data: {data}"
                        )
                        skipped_count += 1
                except Exception as e:
                    error_count += 1
                    logger.error(
                        f"处理回调数据项[{idx}]失败 - "
                        f"guid: {guid}, "
                        f"cmd: {cmd}, "
                        f"error: {e}, "
                        f"error_type: {type(e).__name__}",
                        exc_info=True
                    )
            
            logger.info(
                f"回调消息处理完成 - "
                f"总计: {len(data_list)}, "
                f"已处理: {processed_count}, "
                f"已跳过: {skipped_count}, "
                f"错误: {error_count}"
            )
            
            return {'success': True, 'message': '处理成功'}
            
        except Exception as e:
            logger.error(
                f"处理回调消息失败 - "
                f"callback_data: {callback_data}, "
                f"error: {e}, "
                f"error_type: {type(e).__name__}",
                exc_info=True
            )
            return {'success': False, 'message': str(e)}
    
    def _handle_account_status_change(self, guid: str, data: Dict[str, Any]):
        """处理账号状态变化消息（cmd=11016）"""
        logger.info(f"=== 开始处理账号状态变化消息 - guid: {guid} ===")
        logger.debug(f"账号状态变化数据: {data}")
        
        try:
            msg_data = data.get('msgData', {})
            status_code = msg_data.get('code')
            status = msg_data.get('status')
            msg = msg_data.get('msg', '')
            
            logger.info(
                f"账号状态变化详情 - "
                f"guid: {guid}, "
                f"status_code: {status_code}, "
                f"status: {status}, "
                f"msg: {msg}, "
                f"msg_data_keys: {list(msg_data.keys())}"
            )
            
            # 更新实例状态
            if status is not None:
                logger.info(f"更新实例状态 - guid: {guid}, 新状态: {status}")
                self.repo.update_status(guid, status)
                logger.debug(f"实例状态更新成功 - guid: {guid}")
            else:
                logger.debug(f"状态为None，跳过状态更新 - guid: {guid}")
            
            # 如果状态码表示登录失效，更新状态为-1
            login_invalid_codes = [10000, 11013, 11017, 11022, 11023, 11024, 11025]
            if status_code in login_invalid_codes:
                logger.warning(
                    f"检测到登录失效状态码 - "
                    f"guid: {guid}, "
                    f"status_code: {status_code}, "
                    f"失效码列表: {login_invalid_codes}"
                )
                self.repo.update_status(guid, -1)
                logger.warning(f"实例登录状态已更新为失效 - guid: {guid}, 状态: -1")
            
            logger.info(f"账号状态变化消息处理完成 - guid: {guid}")
            
        except Exception as e:
            logger.error(
                f"处理账号状态变化消息失败 - "
                f"guid: {guid}, "
                f"data: {data}, "
                f"error: {e}",
                exc_info=True
            )
    
    def _handle_api_async_message(self, guid: str, data: Dict[str, Any]):
        """处理API异步消息（cmd=20000）。含异步文件下载完成回调：msgData.cloudUrl + 顶层 requestId，据此落盘。"""
        logger.info(f"=== 开始处理API异步消息 - guid: {guid} ===")
        logger.debug(f"API异步消息数据: {data}")
        
        try:
            msg_data = data.get('msgData') or {}
            if not isinstance(msg_data, dict):
                msg_data = {}
            msg_type = data.get('msgType')
            request_id = data.get('requestId')
            if request_id is not None:
                request_id = str(request_id)
            cloud_url = msg_data.get('cloudUrl') if isinstance(msg_data, dict) else None

            logger.info(
                f"API异步消息详情 - guid: {guid}, msgType: {msg_type}, "
                f"requestId: {request_id[:20] if request_id else None}..., has_cloudUrl: {bool(cloud_url)}"
            )

            # 异步文件下载完成：根据 requestId 取待写入路径，用 cloudUrl 下载并落盘
            if request_id and cloud_url:
                with self._pending_async_downloads_lock:
                    pending = self._pending_async_downloads.pop(request_id, None)
                if pending:
                    full_path = pending.get("full_path")
                    relative_path = pending.get("relative_path", "")
                    if full_path is not None:
                        try:
                            # 从 cloudUrl 解析真实扩展名，避免保存为 .png 而实际为 .jpg 等
                            url_path = urlparse(cloud_url).path or ""
                            url_basename = url_path.rstrip("/").split("/")[-1]
                            new_ext = ""
                            if "." in url_basename:
                                raw_ext = url_basename.rsplit(".", 1)[-1].lower()
                                if raw_ext and len(raw_ext) <= 8 and raw_ext.isalnum():
                                    new_ext = "." + raw_ext
                            if not new_ext:
                                new_ext = Path(full_path).suffix
                            full_path_obj = Path(full_path)
                            new_full_path = full_path_obj.with_suffix(new_ext)
                            new_relative_path = relative_path
                            if "." in relative_path:
                                new_relative_path = relative_path.rsplit(".", 1)[0] + new_ext

                            import requests
                            r = requests.get(cloud_url, timeout=60)
                            r.raise_for_status()
                            if r.content:
                                new_full_path.parent.mkdir(parents=True, exist_ok=True)
                                with open(new_full_path, "wb") as f:
                                    f.write(r.content)
                                logger.info(
                                    f"[异步下载完成] requestId={request_id[:16]}..., "
                                    f"path={new_full_path}, size={len(r.content)}, relative_path={new_relative_path}"
                                )
                                # 若登记时带了 config_id 与 msg_unique_identifier，则更新消息 content 为最终路径
                                cfg_id = pending.get("config_id")
                                msg_uid = pending.get("msg_unique_identifier")
                                if cfg_id is not None and msg_uid:
                                    try:
                                        db = SessionLocal()
                                        try:
                                            msg = db.query(WeChatMessage).filter(
                                                WeChatMessage.config_id == cfg_id,
                                                WeChatMessage.message_id == msg_uid,
                                            ).first()
                                            if msg:
                                                msg.content = new_relative_path
                                                db.commit()
                                                logger.debug(
                                                    f"[异步下载完成] 已更新消息 content - message_id={msg_uid[:20]}..., content={new_relative_path}"
                                                )
                                        finally:
                                            db.close()
                                    except Exception as db_err:
                                        logger.warning(
                                            f"[异步下载完成] 更新消息 content 失败 - requestId={request_id[:16]}..., error={db_err}"
                                        )
                                followup = pending.get("image_recognition_followup")
                                if followup:
                                    try:
                                        self._complete_async_wecom_image_recognition(
                                            new_full_path=new_full_path,
                                            new_relative_path=new_relative_path,
                                            followup=followup,
                                        )
                                    except Exception as rec_e:
                                        logger.error(
                                            f"[异步下载完成] 图片识别后续失败 - requestId={request_id[:16]}..., error={rec_e}",
                                            exc_info=True,
                                        )
                            else:
                                logger.warning(f"[异步下载完成] cloudUrl 返回空内容 - requestId={request_id[:16]}...")
                        except Exception as e:
                            logger.error(
                                f"[异步下载完成] 下载或写入失败 - requestId={request_id[:16]}..., path={full_path}, error={e}",
                                exc_info=True
                            )
                            # 放回 pending 可考虑重试，这里简单丢弃
                else:
                    logger.debug(f"[异步下载完成] 未找到 requestId 对应的待下载项(可能已过期) - requestId={request_id[:16]}...")
            else:
                logger.debug(f"API异步消息无 requestId+cloudUrl，仅记录 - guid: {guid}")
            
        except Exception as e:
            logger.error(
                f"处理API异步消息失败 - guid: {guid}, data: {data}, error: {e}",
                exc_info=True
            )
    
    def _handle_system_message(self, guid: str, data: Dict[str, Any]):
        """处理系统消息（cmd=15500）"""
        logger.info(f"=== 开始处理系统消息 - guid: {guid} ===")
        logger.debug(f"系统消息数据: {data}")
        
        try:
            msg_type = data.get('msgType')
            msg_data = data.get('msgData', {})
            
            logger.info(
                f"系统消息详情 - "
                f"guid: {guid}, "
                f"msgType: {msg_type}, "
                f"data_keys: {list(data.keys())}, "
                f"msg_data_keys: {list(msg_data.keys()) if isinstance(msg_data, dict) else 'N/A'}"
            )
            logger.debug(f"系统消息完整内容 - guid: {guid}, msg_data: {msg_data}")
            
            # 处理好友申请通知
            if msg_type == 2357 or msg_type == 2132:
                logger.info(f"检测到好友申请通知: msgType={msg_type}, guid={guid}")
                try:
                    # 获取实例信息以获取授权码
                    instance = self.repo.get_by_guid(guid)
                    if not instance:
                        logger.warning(f"未找到实例: guid={guid}")
                        return
                    
                    license_code = instance.license_code
                    if not license_code:
                        logger.warning(f"实例缺少授权码: guid={guid}")
                        return
                    
                    # 获取 msgUniqueIdentifier
                    msg_unique_identifier = data.get('msgUniqueIdentifier', '')
                    
                    # 调用好友自动回复服务处理
                    self.friend_auto_reply_service.handle_friend_apply(
                        guid=guid,
                        msg_type=msg_type,
                        msg_data=msg_data if isinstance(msg_data, dict) else {},
                        license_code=license_code,
                        msg_unique_identifier=msg_unique_identifier
                    )
                except Exception as e:
                    logger.error(
                        f"处理好友申请通知失败 - "
                        f"guid: {guid}, "
                        f"msgType: {msg_type}, "
                        f"error: {e}",
                        exc_info=True
                    )
                return
            
            # 根据msgType处理其他类型的系统消息
            # 这里可以根据需要实现具体的处理逻辑
            # 例如：群成员变动、群信息变更等
            logger.info(f"系统消息处理完成（当前仅记录日志） - guid: {guid}, msgType: {msg_type}")
            
        except Exception as e:
            logger.error(
                f"处理系统消息失败 - "
                f"guid: {guid}, "
                f"data: {data}, "
                f"error: {e}",
                exc_info=True
            )

    def _get_outbound_callback_settings(self) -> Tuple[str, bool, bool]:
        """读取全局出站回调配置。"""
        url = (self.config_manager.get_config('wecom_third_party.outbound_callback_url', '') or '').strip()
        group_change = bool(
            self.config_manager.get_config('wecom_third_party.outbound_callback_group_member_change', False)
        )
        normal_message = bool(
            self.config_manager.get_config('wecom_third_party.outbound_callback_normal_message', False)
        )
        return url, group_change, normal_message

    def _build_outbound_callback_payload(
        self,
        guid: str,
        event_type: str,
        event_data: Dict[str, Any],
        config_id: Optional[int] = None,
        wecom_user_id: Optional[str] = None,
        timestamp: Any = None,
    ) -> Dict[str, Any]:
        ts = timestamp if timestamp is not None else event_data.get('timestamp', 0)
        try:
            occurred_at = timestamp_to_utc(int(ts)).isoformat() if ts else utc_now().isoformat()
        except (TypeError, ValueError, OSError):
            occurred_at = utc_now().isoformat()
        return {
            "event_type": event_type,
            "config_id": config_id,
            "guid": guid,
            "wecom_user_id": wecom_user_id,
            "occurred_at": occurred_at,
            "data": event_data,
        }

    def _decode_optional_base64_text(self, value: Any) -> Optional[str]:
        """解码 Base64 文本；纯数字 userId 或解码失败时返回 None。"""
        if not value:
            return None
        try:
            decoded = base64.b64decode(str(value)).decode('utf-8').strip()
            if not decoded or decoded.isdigit():
                return None
            return decoded
        except Exception:
            return None

    def _infer_join_source(self, text: Optional[str]) -> Optional[str]:
        if not text:
            return None
        if '邀请' in text:
            return 'invite'
        if '扫码' in text or '二维码' in text:
            return 'qrcode'
        return 'unknown'

    def _msg_type_to_name(self, msg_type: int) -> str:
        if msg_type in (0, 2):
            return 'text'
        if msg_type in (7, 14, 101, 29, 104):
            return 'image'
        if msg_type in (22, 23, 103, 141, 146):
            return 'video'
        if msg_type in (20, 15, 102):
            return 'file'
        if msg_type == 16:
            return 'voice'
        if msg_type == 6:
            return 'location'
        if msg_type == 13:
            return 'link'
        if msg_type == 41:
            return 'card'
        if msg_type == 26:
            return 'red_packet'
        if msg_type == 78:
            return 'miniprogram'
        if msg_type == 123:
            return 'mixed'
        return 'unknown'

    def _resolve_room_name(
        self,
        guid: str,
        room_id: Any,
        instance: Any,
    ) -> Optional[str]:
        if not room_id:
            return None
        room_id_str = str(room_id)
        try:
            room_detail = self.wecom_service.get_room_by_id_from_cache(guid, room_id_str)
            if room_detail and room_detail.get('roomName'):
                return room_detail.get('roomName')
            license_code = getattr(instance, 'license_code', None)
            if license_code:
                api_result = self.wecom_service.batch_get_room_detail(
                    guid, [room_id_str], license_code
                )
                room_list = api_result.get('roomList') or []
                if room_list and isinstance(room_list, list):
                    name = room_list[0].get('roomName')
                    if name:
                        return name
        except Exception as e:
            logger.warning(
                f"[出站回调] 获取群名称失败 guid={guid} room_id={room_id_str}: {e}"
            )
        return None

    def _resolve_user_display_names(
        self,
        guid: str,
        user_ids: List[str],
        config_id: Optional[int],
        instance: Any,
    ) -> Dict[str, str]:
        names: Dict[str, str] = {}
        unique_ids = []
        seen = set()
        for uid in user_ids:
            uid_str = str(uid).strip()
            if uid_str and uid_str not in seen:
                seen.add(uid_str)
                unique_ids.append(uid_str)
        if not unique_ids:
            return names

        if config_id is not None:
            friends = self.db.query(WeChatFriend).filter(
                WeChatFriend.config_id == config_id,
                WeChatFriend.wxid.in_(unique_ids),
            ).all()
            for friend in friends:
                if friend.nickname and friend.nickname != '未知用户':
                    names[str(friend.wxid)] = friend.nickname

        missing = [uid for uid in unique_ids if uid not in names]
        license_code = getattr(instance, 'license_code', None)
        if missing and license_code:
            try:
                api_result = self.wecom_service.batch_get_userinfo(
                    guid=guid,
                    user_id_list=missing,
                    license_code=license_code,
                )
                for contact in api_result.get('contactList') or []:
                    uid = str(contact.get('userId') or contact.get('user_id') or '')
                    contact_name = contact.get('nickname') or contact.get('realName') or ''
                    if uid and contact_name:
                        names[uid] = contact_name
            except Exception as e:
                logger.warning(f"[出站回调] batch_get_userinfo 失败: {e}")

        if config_id is not None:
            for uid in unique_ids:
                if uid not in names:
                    names[uid] = self._get_sender_name(guid, uid, config_id, instance)
        else:
            for uid in unique_ids:
                if uid not in names:
                    names[uid] = uid
        return names

    def _build_group_member_join_data(
        self,
        guid: str,
        data: Dict[str, Any],
        config_id: Optional[int],
        instance: Any,
    ) -> Optional[Dict[str, Any]]:
        msg_data = data.get('msgData') or {}
        from_room_id = data.get('fromRoomId', 0)
        if not from_room_id:
            return None

        member_ids = self._decode_member_list(msg_data.get('changedMemberList', ''))
        if not member_ids:
            raw_b64 = data.get('base64RawData') or msg_data.get('changedMemberList')
            if raw_b64:
                try:
                    decoded = base64.b64decode(str(raw_b64)).decode('utf-8').strip()
                    if decoded:
                        member_ids = [m.strip() for m in decoded.split(';') if m.strip()]
                except Exception:
                    pass
        if not member_ids:
            return None

        name_map = self._resolve_user_display_names(guid, member_ids, config_id, instance)
        members = [
            {"user_id": mid, "nickname": name_map.get(mid, mid)}
            for mid in member_ids
        ]

        join_source_text = self._decode_optional_base64_text(data.get('base64RawData'))
        join_source = self._infer_join_source(join_source_text)
        member_id_set = set(member_ids)

        inviter: Optional[Dict[str, Any]] = None
        sender_id = data.get('senderId')
        if sender_id is not None:
            sender_id_str = str(sender_id)
            if sender_id_str not in member_id_set:
                sender_name_raw = (data.get('senderName') or '').strip()
                inviter = {
                    "user_id": sender_id_str,
                    "nickname": self._get_sender_name(
                        guid, sender_id_str, config_id, instance
                    ) if config_id is not None else sender_id_str,
                    "name_from_message": sender_name_raw or None,
                }

        return {
            "room_id": str(from_room_id),
            "room_name": self._resolve_room_name(guid, from_room_id, instance),
            "members": members,
            "inviter": inviter,
            "join_source_text": join_source_text,
            "join_source": join_source,
        }

    def _build_group_member_quit_data(
        self,
        guid: str,
        data: Dict[str, Any],
        config_id: Optional[int],
        instance: Any,
    ) -> Optional[Dict[str, Any]]:
        msg_data = data.get('msgData') or {}
        from_room_id = data.get('fromRoomId', 0)
        member_id = msg_data.get('changedMemberId') or data.get('senderId')
        if not from_room_id or member_id is None:
            return None

        member_id_str = str(member_id)
        sender_name_raw = (data.get('senderName') or '').strip()
        nickname = (
            self._get_sender_name(guid, member_id_str, config_id, instance)
            if config_id is not None
            else member_id_str
        )
        return {
            "room_id": str(from_room_id),
            "room_name": self._resolve_room_name(guid, from_room_id, instance),
            "member": {
                "user_id": member_id_str,
                "nickname": nickname,
                "name_from_message": sender_name_raw or None,
            },
            "quit_type": "self",
        }

    def _build_normal_message_data(
        self,
        guid: str,
        data: Dict[str, Any],
        config_id: Optional[int],
        instance: Any,
        sender_display_name: str,
    ) -> Dict[str, Any]:
        msg_type = data.get('msgType', 0)
        msg_data = data.get('msgData')
        from_room_id = data.get('fromRoomId', 0)
        sender_id = data.get('senderId')
        sender_name_raw = (data.get('senderName') or '').strip()
        is_group = bool(from_room_id)
        chat_type = 'group' if is_group else 'private'
        room_id = str(from_room_id) if is_group else None
        if is_group:
            chat_name = self._resolve_room_name(guid, from_room_id, instance)
        else:
            chat_name = sender_display_name or None

        return {
            "chat_type": chat_type,
            "room_id": room_id,
            "chat_name": chat_name,
            "sender": {
                "user_id": str(sender_id) if sender_id is not None else None,
                "nickname": sender_display_name or None,
                "name_from_message": sender_name_raw or None,
            },
            "message": {
                "msg_type": msg_type,
                "msg_type_name": self._msg_type_to_name(msg_type),
                "content": self._extract_message_content(msg_type, msg_data),
            },
        }

    def _post_outbound_callback_payload(
        self,
        url: str,
        payload: Dict[str, Any],
        event_type: str,
        guid: str,
    ) -> None:
        try:
            resp = requests.post(url, json=payload, timeout=10)
            logger.info(
                f"[出站回调] POST event_type={event_type} guid={guid} status={resp.status_code}"
            )
        except Exception as e:
            logger.warning(
                f"[出站回调] POST 失败 event_type={event_type} guid={guid}: {e}",
                exc_info=True,
            )

    def _submit_outbound_callback(
        self,
        guid: str,
        event_type: str,
        build_fn,
        raw_data: Dict[str, Any],
        config_id: Optional[int] = None,
        wecom_user_id: Optional[str] = None,
        build_kwargs: Optional[Dict[str, Any]] = None,
    ) -> None:
        """在后台线程构建规范化 data 并 POST。"""
        url, group_change, normal_message = self._get_outbound_callback_settings()
        if not url:
            return
        if event_type in ('group_member_join', 'group_member_quit') and not group_change:
            return
        if event_type == 'normal_message' and not normal_message:
            return

        timestamp = raw_data.get('timestamp', 0)
        extra = build_kwargs or {}

        def _task() -> None:
            try:
                instance = self.repo.get_by_guid(guid)
                if not instance:
                    logger.warning(f"[出站回调] 实例不存在 guid={guid}")
                    return
                resolved_config_id = config_id
                resolved_wecom_user_id = wecom_user_id
                if resolved_config_id is None or resolved_wecom_user_id is None:
                    config = self.wecom_service.get_or_create_config(instance)
                    if config and resolved_config_id is None:
                        resolved_config_id = config.id
                    if resolved_wecom_user_id is None:
                        resolved_wecom_user_id = (
                            str(raw_data.get('userId') or instance.wecom_user_id or '')
                            or None
                        )

                event_data = build_fn(
                    guid,
                    raw_data,
                    resolved_config_id,
                    instance,
                    **extra,
                )
                if not event_data:
                    return

                task_url, task_group_change, task_normal_message = self._get_outbound_callback_settings()
                if not task_url:
                    return
                if event_type in ('group_member_join', 'group_member_quit') and not task_group_change:
                    return
                if event_type == 'normal_message' and not task_normal_message:
                    return

                payload = self._build_outbound_callback_payload(
                    guid=guid,
                    event_type=event_type,
                    event_data=event_data,
                    config_id=resolved_config_id,
                    wecom_user_id=resolved_wecom_user_id,
                    timestamp=timestamp,
                )
                self._post_outbound_callback_payload(task_url, payload, event_type, guid)
            except Exception as e:
                logger.warning(
                    f"[出站回调] 构建或发送失败 event_type={event_type} guid={guid}: {e}",
                    exc_info=True,
                )

        self._outbound_callback_executor.submit(_task)

    def _maybe_forward_group_member_change_callback(self, guid: str, msg_type: int, data: Dict[str, Any]) -> None:
        if msg_type not in WECOM_GROUP_MEMBER_CHANGE_MSG_TYPES:
            return

        event_type = 'group_member_join' if msg_type == 1002 else 'group_member_quit'
        build_fn = (
            self._build_group_member_join_data
            if msg_type == 1002
            else self._build_group_member_quit_data
        )
        self._submit_outbound_callback(
            guid=guid,
            event_type=event_type,
            build_fn=build_fn,
            raw_data=data,
        )

    def _maybe_forward_normal_message_callback(
        self,
        guid: str,
        data: Dict[str, Any],
        config_id: int,
        instance: Any,
        wecom_user_id: Optional[str],
        sender_display_name: str,
    ) -> None:
        self._submit_outbound_callback(
            guid=guid,
            event_type='normal_message',
            build_fn=self._build_normal_message_data,
            raw_data=data,
            config_id=config_id,
            wecom_user_id=wecom_user_id,
            build_kwargs={'sender_display_name': sender_display_name},
        )
    
    def _handle_normal_message(self, guid: str, data: Dict[str, Any]):
        """处理普通消息（cmd=15000）"""
        logger.info(f"=== 开始处理普通消息 - guid: {guid} ===")
        logger.debug(f"普通消息数据: {data}")
        
        try:
            msg_type = data.get('msgType', 0)
            msg_data = data.get('msgData')
            sender_id = data.get('senderId')
            sender_name = data.get('senderName', '')
            receiver_id = data.get('receiverId')  # 获取接收者ID
            from_room_id = data.get('fromRoomId', 0)
            timestamp = data.get('timestamp', 0)
            msg_server_id = data.get('msgServerId', 0)
            msg_unique_identifier = data.get('msgUniqueIdentifier', '')
            
            logger.info(
                f"普通消息基本信息 - "
                f"guid: {guid}, "
                f"msgType: {msg_type}, "
                f"senderId: {sender_id}, "
                f"senderName: {sender_name}, "
                f"fromRoomId: {from_room_id}, "
                f"timestamp: {timestamp}, "
                f"msgServerId: {msg_server_id}, "
                f"msgUniqueIdentifier: {msg_unique_identifier}, "
                f"is_group_message: {bool(from_room_id)}"
            )
            logger.debug(f"普通消息msgData: {msg_data}")
            
            # 处理群新增通知（msgType=1006，系统消息通知）
            if msg_type == 1006:
                logger.info(f"检测到群新增通知: msgType={msg_type}, guid={guid}")
                try:
                    self._handle_group_creation_notification(guid, data)
                except Exception as e:
                    logger.error(
                        f"处理群新增通知失败 - "
                        f"guid: {guid}, "
                        f"msgType: {msg_type}, "
                        f"error: {e}",
                        exc_info=True
                    )
                return
            
            # 处理好友添加成功通知（msgType=1011）
            if msg_type == 1011:
                logger.info(f"检测到好友添加成功通知: msgType={msg_type}, guid={guid}")
                try:
                    # 获取base64RawData（可能在data.base64RawData或data.msgData.base64RawData）
                    base64_data = data.get('base64RawData') or (msg_data.get('base64RawData') if isinstance(msg_data, dict) else None)
                    
                    if base64_data:
                        try:
                            # 解码base64数据为UTF-8字符串
                            decoded_text = base64.b64decode(base64_data).decode('utf-8')
                            logger.debug(f"解码后的消息内容: {decoded_text}")
                            
                            # 检查是否以"你已添加了"开头
                            if decoded_text.startswith('你已添加了'):
                                logger.info(f"检测到好友添加成功消息: guid={guid}, decoded_text={decoded_text[:50]}")
                                
                                # 获取senderId（对方好友的ID）
                                friend_id = data.get('senderId')
                                if not friend_id:
                                    logger.warning(f"好友添加成功通知缺少senderId: guid={guid}")
                                    return
                                
                                friend_id = str(friend_id)
                                
                                # 获取实例信息和授权码
                                instance = self.repo.get_by_guid(guid)
                                if not instance:
                                    logger.warning(f"未找到实例: guid={guid}")
                                    return
                                
                                license_code = instance.license_code
                                if not license_code:
                                    logger.warning(f"实例缺少授权码: guid={guid}")
                                    return
                                
                                # 获取config（用于获取好友名称）
                                config = self.wecom_service.get_or_create_config(instance)
                                if not config:
                                    logger.warning(f"无法获取或创建配置: guid={guid}")
                                    return
                                
                                # 获取好友名称
                                friend_name = self._get_sender_name(
                                    guid=guid,
                                    sender_id=friend_id,
                                    config_id=config.id,
                                    instance=instance
                                )
                                
                                logger.info(
                                    f"准备为新添加的好友创建群组: "
                                    f"guid={guid}, friend_id={friend_id}, friend_name={friend_name}"
                                )
                                
                                # 调用自动拉群函数（建新群）
                                self.friend_auto_reply_service.handle_auto_group_for_new_friend(
                                    guid=guid,
                                    new_friend_id=friend_id,
                                    new_friend_name=friend_name,
                                    license_code=license_code
                                )

                                # 调用自动加群函数（拉进选中的现有群，与上面相互独立）
                                self.friend_auto_reply_service.handle_auto_join_group_for_new_friend(
                                    guid=guid,
                                    new_friend_id=friend_id,
                                    new_friend_name=friend_name,
                                    license_code=license_code
                                )
                        except Exception as decode_error:
                            logger.error(
                                f"解码base64RawData失败: guid={guid}, error={decode_error}",
                                exc_info=True
                            )
                    else:
                        logger.debug(f"好友添加成功通知缺少base64RawData: guid={guid}, msgType={msg_type}")
                except Exception as e:
                    logger.error(
                        f"处理好友添加成功通知失败 - "
                        f"guid: {guid}, "
                        f"msgType: {msg_type}, "
                        f"error: {e}",
                        exc_info=True
                    )
                return

            self._maybe_forward_group_member_change_callback(guid, msg_type, data)

            if msg_type in WECOM_SKIP_NORMAL_MSG_TYPES:
                logger.debug(
                    f"跳过系统/通知类消息 - guid: {guid}, msgType: {msg_type}"
                )
                return
            
            # 获取实例信息
            logger.debug(f"查询实例信息 - guid: {guid}")
            instance = self.repo.get_by_guid(guid)
            if not instance:
                logger.warning(f"实例不存在，终止处理 - guid: {guid}")
                return
            
            logger.info(f"实例信息获取成功 - guid: {guid}, instance_id: {instance.id if hasattr(instance, 'id') else 'N/A'}")
            
            # 获取或创建微信配置
            logger.debug(f"获取或创建微信配置 - guid: {guid}")
            config = self.wecom_service.get_or_create_config(instance)
            if not config:
                logger.warning(f"无法获取或创建配置，终止处理 - guid: {guid}")
                return
            
            logger.info(f"微信配置获取成功 - guid: {guid}, config_id: {config.id if hasattr(config, 'id') else 'N/A'}")
            
            # 如果sender_name为空，尝试从数据库或API获取
            if not sender_name and sender_id:
                logger.debug(f"sender_name为空，尝试从数据库或API获取 - guid: {guid}, senderId: {sender_id}")
                sender_name = self._get_sender_name(
                    guid=guid,
                    sender_id=str(sender_id),
                    config_id=config.id,
                    instance=instance
                )
                logger.info(f"获取到发送者名字 - guid: {guid}, senderId: {sender_id}, senderName: {sender_name}")
            
            # 获取当前用户的 user id（用于判断是否是自己发送的消息）
            current_user_id = config.wxid or instance.wecom_user_id
            if current_user_id:
                current_user_id = str(current_user_id)
            else:
                logger.warning(f"无法获取当前用户ID，使用默认值 - guid: {guid}")
                current_user_id = "self"  # 如果无法获取，使用默认值作为fallback

            is_current_user = bool(sender_id and str(sender_id) == current_user_id)
            if not is_current_user and msg_type not in WECOM_GROUP_MEMBER_CHANGE_MSG_TYPES:
                self._maybe_forward_normal_message_callback(
                    guid=guid,
                    data=data,
                    config_id=config.id,
                    instance=instance,
                    wecom_user_id=current_user_id if current_user_id != "self" else instance.wecom_user_id,
                    sender_display_name=sender_name or '',
                )
            
            # 提取消息内容
            logger.debug(f"提取消息内容 - guid: {guid}, msgType: {msg_type}")
            message_content = self._extract_message_content(msg_type, msg_data)
            logger.info(
                f"消息内容提取完成 - "
                f"guid: {guid}, "
                f"msgType: {msg_type}, "
                f"content_length: {len(message_content) if message_content else 0}, "
                f"content_preview: {message_content[:50] if message_content and len(message_content) > 50 else message_content}"
            )

            # 若开启保存图片/文件且为媒体类型，则下载并保存到配置目录，并将 content 设为相对路径
            save_images = self.config_manager.get_config('wecom_third_party.save_images', False)
            save_files = self.config_manager.get_config('wecom_third_party.save_files', False)
            image_save_path = self.config_manager.get_config('wecom_third_party.image_save_path', './uploads/images')
            file_save_path = self.config_manager.get_config('wecom_third_party.file_save_path', './uploads/files')
            wecom_async_image_request_id: Optional[str] = None
            if (save_images or save_files) and msg_data and msg_type in [7, 14, 101, 22, 23, 29, 104, 20, 15, 102, 103, 141, 146]:
                logger.info(
                    f"[媒体保存] 尝试下载并保存 - guid={guid}, msgType={msg_type}, "
                    f"save_images={save_images}, save_files={save_files}, "
                    f"image_save_path={image_save_path}, file_save_path={file_save_path}"
                )
                try:
                    rel_path, dl_async_rid = self._download_and_save_wecom_media(
                        guid=guid,
                        instance=instance,
                        msg_type=msg_type,
                        msg_data=msg_data,
                        save_images=save_images,
                        save_files=save_files,
                        image_save_path=image_save_path,
                        file_save_path=file_save_path,
                        msg_unique_identifier=msg_unique_identifier,
                        config_id=getattr(config, "id", None),
                    )
                    if rel_path:
                        message_content = rel_path
                        logger.info(f"[媒体保存] 成功，content 已设为相对路径 - guid={guid}, msgType={msg_type}, rel_path={rel_path}")
                    if msg_type in (7, 14, 101, 29, 104) and dl_async_rid:
                        wecom_async_image_request_id = dl_async_rid
                    if not rel_path:
                        logger.debug(f"[媒体保存] 未得到保存路径（可能未开启对应开关或下载失败）- guid={guid}, msgType={msg_type}")
                except Exception as e:
                    logger.error(f"[媒体保存] 下载并保存媒体异常: guid={guid}, msgType={msg_type}, error={e}", exc_info=True)

            # 如果是群消息
            if from_room_id:
                logger.info(f"处理群消息 - guid: {guid}, roomId: {from_room_id}")
                
                # 获取群组配置
                logger.debug(f"获取群组配置 - guid: {guid}, roomId: {from_room_id}")
                group_config = self.wecom_service._get_group_config(config, str(from_room_id))
                
                if group_config and getattr(group_config, 'status', None) == 'active':
                    logger.info(f"群组配置获取成功 - guid: {guid}, group_id: {getattr(group_config, 'group_id', None)}")
                    
                    chat_id = str(from_room_id)
                    
                    # 将群组配置转换为字典，用于判断是否为真人客服
                    group_config_dict = self._group_to_dict(group_config, is_private=False)
                    image_recognition_on = self.config_manager.get_config(
                        "wecom_third_party.image_recognition_enabled", False
                    )
                    
                    # 判断是否为真人客服或当前账号的消息
                    is_human_service = False
                    is_current_user = (str(sender_id) == current_user_id)
                    
                    if not is_current_user:
                        # 检查是否为真人客服
                        is_human_service = self.intelligent_reply_service._is_human_service_staff(
                            group_config_dict,
                            user_id=str(sender_id) if sender_id else None,
                            user_name=sender_name
                        )
                    
                    # 如果是真人客服或当前账号的消息，取消该群组的所有待回复任务
                    if is_human_service or is_current_user:
                        logger.info(
                            f"检测到真人客服或当前账号消息，取消待回复任务 - "
                            f"guid: {guid}, "
                            f"chat_id: {chat_id}, "
                            f"is_human_service: {is_human_service}, "
                            f"is_current_user: {is_current_user}"
                        )
                        self._cancel_pending_replies(chat_id)
                        self._cancel_no_reply_followup_timer(chat_id)

                    # 检查群配置中的消息保存设置
                    message_save_enabled = getattr(group_config, 'message_save_enabled', True)  # 默认为True以保持向后兼容
                    saved_message_id: Optional[str] = None
                    if message_save_enabled:
                        # 保存消息
                        logger.debug(f"保存群消息 - guid: {guid}, roomId: {from_room_id}")
                        saved_message_id = self._save_message(
                            config_id=config.id,
                            group=group_config,
                            msg_type=msg_type,
                            content=message_content,
                            sender_id=str(sender_id) if sender_id else '',
                            sender_name=sender_name or '未知用户',
                            timestamp=timestamp,
                            msg_server_id=msg_server_id,
                            msg_unique_identifier=msg_unique_identifier,
                            raw_data=data
                        )
                        logger.info(f"群消息保存成功 - guid: {guid}, roomId: {from_room_id}, msgType: {msg_type}")
                    else:
                        logger.debug(
                            f"群配置中消息保存已禁用，跳过消息保存 - "
                            f"guid: {guid}, "
                            f"roomId: {from_room_id}, "
                            f"group_id: {group_config.id if hasattr(group_config, 'id') else 'N/A'}"
                        )
                    
                    # 如果是自己发送的消息，检查是否为人工接管命令（仅处理文本消息）
                    # 注意：人工接管命令也会被保存，但会切换自动回复状态
                    if is_current_user and msg_type in [0, 2] and message_content:
                        chat_name = getattr(group_config, 'group_name', '')
                        self._check_manual_takeover_command(
                            guid=guid,
                            chat_id=chat_id,
                            message_content=message_content,
                            instance=instance,
                            chat_name=chat_name
                        )
                    
                    if (
                        wecom_async_image_request_id
                        and save_images
                        and image_recognition_on
                        and saved_message_id
                        and msg_type in (7, 14, 101, 29, 104)
                    ):
                        ctx_cfg = group_config_dict.get("context_config") or {}
                        self._merge_wecom_image_followup_into_pending(
                            wecom_async_image_request_id,
                            {
                                "wechat_config_id": config.id,
                                "saved_message_id": saved_message_id,
                                "relative_path": message_content,
                                "image_save_path": image_save_path,
                                "group_config_dict": copy.deepcopy(group_config_dict),
                                "guid": guid,
                                "chat_id": chat_id,
                                "sender_id": str(sender_id) if sender_id else "",
                                "sender_name": sender_name or "未知用户",
                                "is_private": False,
                                "is_current_user": is_current_user,
                                "is_human_service": is_human_service,
                                "message_save_enabled": message_save_enabled,
                                "wait_seconds": ctx_cfg.get("human_service_wait_seconds", 0),
                                "reload_group_id": str(group_config.group_id),
                            },
                        )
                    
                    # 语音转写（完成后才自动回复）+ 文本/语音自动回复；同 chat 串行
                    inbound_lock = self._get_chat_inbound_lock(chat_id)
                    with inbound_lock:
                        if msg_type == 16:
                            stt_on = self.config_manager.get_config(
                                'wecom_third_party.voice_stt_enabled', True
                            )
                            lic = getattr(instance, 'license_code', None) or ''
                            if stt_on and lic and msg_server_id:
                                logger.info(
                                    f"[语音转文字] 开始 guid={guid} msg_server_id={msg_server_id} chat_id={chat_id}"
                                )
                                transcript = self.wecom_service.voice_to_text_wait(
                                    guid, msg_server_id, lic
                                )
                                if transcript:
                                    message_content = transcript
                                    if saved_message_id:
                                        self._update_message_content(
                                            config.id, saved_message_id, transcript
                                        )
                                else:
                                    logger.info(
                                        f"[语音转文字] 未得到有效文本，跳过自动回复 "
                                        f"guid={guid} msg_server_id={msg_server_id}"
                                    )

                        if (
                            msg_type in (7, 14, 101, 29, 104)
                            and save_images
                            and image_recognition_on
                            and saved_message_id
                            and not wecom_async_image_request_id
                        ):
                            rel_line = (message_content or "").strip()
                            if rel_line and "\n" not in rel_line:
                                upd = self._try_update_wecom_image_recognition_sync(
                                    relative_path=rel_line,
                                    image_save_path=image_save_path,
                                    group_config_dict=group_config_dict,
                                    wechat_config_id=config.id,
                                    saved_message_id=saved_message_id,
                                )
                                if upd:
                                    message_content = upd

                        text_ok = msg_type in [0, 2] and bool(message_content)
                        voice_ok = (
                            msg_type == 16
                            and bool(message_content and message_content.strip())
                            and message_content != '[语音]'
                        )
                        image_ok = is_wecom_image_recognized_for_auto_reply(
                            msg_type, message_content or ""
                        )
                        # 处理自动回复（文本，或已成功转写的语音，或已完成识别的图片）
                        if (
                            (text_ok or voice_ok or image_ok)
                            and message_content
                            and not is_current_user
                            and not is_human_service
                        ):
                            # 客户有新消息：取消该聊天的「无回复续聊」计时（与个人微信通路一致）
                            self._cancel_no_reply_followup_timer(chat_id)
                            # 检查是否处于人工接管状态
                            if self.is_manual_takeover(chat_id):
                                logger.debug(
                                    f"群组处于人工接管状态，跳过自动回复 - "
                                    f"guid: {guid}, "
                                    f"roomId: {from_room_id}"
                                )
                            else:
                                # 获取等待秒数配置
                                context_config = group_config_dict.get("context_config", {})
                                wait_seconds = context_config.get("human_service_wait_seconds", 0)
                            
                                if wait_seconds and wait_seconds > 0:
                                    # 有等待时间，创建延迟任务
                                    logger.info(
                                        f"创建延迟回复任务 - "
                                        f"guid: {guid}, "
                                        f"roomId: {from_room_id}, "
                                        f"wait_seconds: {wait_seconds}, "
                                        f"senderId: {sender_id}, "
                                        f"senderName: {sender_name}"
                                    )
                                
                                    # 创建任务信息
                                    task_info = {
                                        'future': None,
                                        'cancelled': False
                                    }
                                
                                    # 保存需要的信息，以便在延迟任务中重新获取对象
                                    config_id = config.id
                                    group_id = group_config.group_id
                                
                                    # 创建延迟回复的异步函数
                                    async def delayed_auto_reply():
                                        # 在新线程中创建新的数据库会话
                                        db = SessionLocal()
                                        try:
                                            # 等待指定秒数，每0.1秒检查一次是否被取消
                                            for _ in range(int(wait_seconds * 10)):
                                                await asyncio.sleep(0.1)
                                                # 检查任务是否已被取消
                                                if task_info.get('cancelled', False):
                                                    logger.debug(f"延迟回复任务已被取消 - chat_id: {chat_id}")
                                                    return
                                        
                                            # 再次检查是否被取消
                                            if task_info.get('cancelled', False):
                                                logger.debug(f"延迟回复任务已被取消 - chat_id: {chat_id}")
                                                return
                                        
                                            # 重新获取数据库对象（使用新的会话）
                                            config = db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
                                            if not config:
                                                logger.error(f"无法找到配置对象 - config_id: {config_id}")
                                                return
                                        
                                            # 创建新的服务实例，使用新的数据库会话
                                            callback_service = WeComThirdPartyCallbackService(db)
                                        
                                            group_config = callback_service.wecom_service._get_group_config(config, group_id)
                                            if not group_config:
                                                logger.error(f"无法找到群组配置 - group_id: {group_id}")
                                                return
                                        
                                            # 重新获取实例
                                            instance = callback_service.repo.get_by_guid(guid)
                                            if not instance:
                                                logger.error(f"无法找到实例 - guid: {guid}")
                                                return
                                        
                                            # 执行自动回复
                                            logger.info(f"延迟等待完成，开始执行自动回复 - chat_id: {chat_id}")
                                            callback_service._handle_auto_reply(
                                                guid=guid,
                                                config=config,
                                                group_config=group_config,
                                                message_content=message_content,
                                                sender_id=str(sender_id) if sender_id else '',
                                                sender_name=sender_name or '未知用户',
                                                instance=instance
                                            )
                                        except asyncio.CancelledError:
                                            logger.debug(f"延迟回复任务被取消 - chat_id: {chat_id}")
                                        except Exception as e:
                                            logger.error(f"延迟回复任务执行失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
                                        finally:
                                            db.close()
                                
                                    # 创建异步任务
                                    try:
                                        # 在新线程中运行异步函数
                                        def run_delayed_reply():
                                            try:
                                                asyncio.run(delayed_auto_reply())
                                            except Exception as e:
                                                logger.error(f"运行延迟回复任务失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
                                    
                                        # 使用线程池执行
                                        import concurrent.futures
                                        future = self._llm_executor.submit(run_delayed_reply)
                                    
                                        # 更新任务信息
                                        task_info['future'] = future
                                    
                                        # 将任务添加到管理列表
                                        self._add_pending_reply_task(chat_id, task_info)
                                    
                                        # 添加完成回调，清理任务
                                        def cleanup_on_done(f):
                                            try:
                                                if chat_id in self.pending_reply_tasks:
                                                    self.pending_reply_tasks[chat_id] = [
                                                        t for t in self.pending_reply_tasks[chat_id] 
                                                        if t != task_info
                                                    ]
                                                    if not self.pending_reply_tasks[chat_id]:
                                                        del self.pending_reply_tasks[chat_id]
                                            except Exception as e:
                                                logger.warning(f"清理任务列表失败 - chat_id: {chat_id}, error: {e}")
                                    
                                        future.add_done_callback(cleanup_on_done)
                                    except Exception as e:
                                        logger.error(f"创建延迟回复任务失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
                                        # 如果创建任务失败，直接执行回复（降级处理）
                                        self._handle_auto_reply(
                                            guid=guid,
                                            config=config,
                                            group_config=group_config,
                                            message_content=message_content,
                                            sender_id=str(sender_id) if sender_id else '',
                                            sender_name=sender_name or '未知用户',
                                            instance=instance
                                        )
                                else:
                                    # 没有等待时间，直接执行回复
                                    logger.info(
                                        f"触发自动回复处理 - "
                                        f"guid: {guid}, "
                                        f"roomId: {from_room_id}, "
                                        f"msgType: {msg_type}, "
                                        f"senderId: {sender_id}, "
                                        f"senderName: {sender_name}"
                                    )
                                    self._handle_auto_reply(
                                        guid=guid,
                                        config=config,
                                        group_config=group_config,
                                        message_content=message_content,
                                        sender_id=str(sender_id) if sender_id else '',
                                        sender_name=sender_name or '未知用户',
                                        instance=instance
                                    )
                                    logger.debug(f"自动回复处理完成 - guid: {guid}, roomId: {from_room_id}")
                        else:
                            logger.debug(
                                f"跳过自动回复 - "
                                f"guid: {guid}, "
                                f"msgType: {msg_type}, "
                                f"has_content: {bool(message_content)}, "
                                f"senderId: {sender_id}, "
                                f"is_current_user: {is_current_user}, "
                                f"is_human_service: {is_human_service}"
                            )
                else:
                    logger.warning(f"无法获取群组配置，跳过消息处理 - guid: {guid}, roomId: {from_room_id}")
            else:
                # 处理私聊消息
                logger.info(f"处理私聊消息 - guid: {guid}, senderId: {sender_id}")
                
                if sender_id:
                    # 获取群组配置（私聊的配置也存储在WechatGroup表里，group_id为sender_id）
                    logger.debug(f"获取私聊群组配置 - guid: {guid}, senderId: {sender_id}")
                    group_config = self.wecom_service._get_group_config(config, str(sender_id))
                    
                    if group_config and getattr(group_config, 'status', None) == 'active':
                        logger.info(f"私聊群组配置获取成功 - guid: {guid}, group_id: {getattr(group_config, 'group_id', sender_id)}")
                        
                        # 对于私聊消息，chat_id 应该是"对方"的ID
                        # 如果发送者是当前账号，则 chat_id 是接收者（对方）
                        # 如果发送者不是当前账号，则 chat_id 是发送者（对方）
                        if str(sender_id) == current_user_id:
                            # 当前账号发送消息，对方是接收者
                            chat_id = str(receiver_id) if receiver_id else str(sender_id)
                        else:
                            # 对方发送消息，对方是发送者
                            chat_id = str(sender_id)
                        
                        # 将群组配置转换为字典，用于判断是否为真人客服
                        group_config_dict = self._group_to_dict(group_config, is_private=True)
                        image_recognition_on = self.config_manager.get_config(
                            "wecom_third_party.image_recognition_enabled", False
                        )
                        
                        # 判断是否为真人客服或当前账号的消息
                        is_human_service = False
                        is_current_user = (str(sender_id) == current_user_id)
                        
                        if not is_current_user:
                            # 检查是否为真人客服
                            is_human_service = self.intelligent_reply_service._is_human_service_staff(
                                group_config_dict,
                                user_id=str(sender_id) if sender_id else None,
                                user_name=sender_name
                            )
                        
                        # 如果是真人客服或当前账号的消息，取消该私聊的所有待回复任务
                        if is_human_service or is_current_user:
                            logger.info(
                                f"检测到真人客服或当前账号消息，取消待回复任务 - "
                                f"guid: {guid}, "
                                f"chat_id: {chat_id}, "
                                f"is_human_service: {is_human_service}, "
                                f"is_current_user: {is_current_user}"
                            )
                            self._cancel_pending_replies(chat_id)
                            self._cancel_no_reply_followup_timer(chat_id)

                        # 检查群配置中的消息保存设置
                        message_save_enabled = getattr(group_config, 'message_save_enabled', True)  # 默认为True以保持向后兼容
                        saved_message_id: Optional[str] = None
                        if message_save_enabled:
                            # 保存消息
                            logger.debug(f"保存私聊消息 - guid: {guid}, senderId: {sender_id}")
                            saved_message_id = self._save_message(
                                config_id=config.id,
                                group=group_config,
                                msg_type=msg_type,
                                content=message_content,
                                sender_id=str(sender_id) if sender_id else '',
                                sender_name=sender_name or '未知用户',
                                timestamp=timestamp,
                                msg_server_id=msg_server_id,
                                msg_unique_identifier=msg_unique_identifier,
                                raw_data=data
                            )
                            logger.info(f"私聊消息保存成功 - guid: {guid}, senderId: {sender_id}, msgType: {msg_type}")
                        else:
                            logger.debug(
                                f"私聊配置中消息保存已禁用，跳过消息保存 - "
                                f"guid: {guid}, "
                                f"senderId: {sender_id}, "
                                f"group_id: {getattr(group_config, 'id', 'N/A')}"
                            )
                        
                        # 如果是自己发送的消息，检查是否为人工接管命令（仅处理文本消息）
                        # 注意：人工接管命令也会被保存，但会切换自动回复状态
                        if is_current_user and msg_type in [0, 2] and message_content:
                            chat_name = getattr(group_config, 'group_name', '')
                            self._check_manual_takeover_command(
                                guid=guid,
                                chat_id=chat_id,
                                message_content=message_content,
                                instance=instance,
                                chat_name=chat_name
                            )
                        
                        if (
                            wecom_async_image_request_id
                            and save_images
                            and image_recognition_on
                            and saved_message_id
                            and msg_type in (7, 14, 101, 29, 104)
                        ):
                            ctx_cfg = group_config_dict.get("context_config") or {}
                            self._merge_wecom_image_followup_into_pending(
                                wecom_async_image_request_id,
                                {
                                    "wechat_config_id": config.id,
                                    "saved_message_id": saved_message_id,
                                    "relative_path": message_content,
                                    "image_save_path": image_save_path,
                                    "group_config_dict": copy.deepcopy(group_config_dict),
                                    "guid": guid,
                                    "chat_id": chat_id,
                                    "sender_id": str(sender_id) if sender_id else "",
                                    "sender_name": sender_name or "未知用户",
                                    "is_private": True,
                                    "is_current_user": is_current_user,
                                    "is_human_service": is_human_service,
                                    "message_save_enabled": message_save_enabled,
                                    "wait_seconds": ctx_cfg.get("human_service_wait_seconds", 0),
                                    "reload_group_id": str(group_config.group_id),
                                },
                            )
                        
                        inbound_lock = self._get_chat_inbound_lock(chat_id)
                        with inbound_lock:
                            if msg_type == 16:
                                stt_on = self.config_manager.get_config(
                                    'wecom_third_party.voice_stt_enabled', True
                                )
                                lic = getattr(instance, 'license_code', None) or ''
                                if stt_on and lic and msg_server_id:
                                    logger.info(
                                        f"[语音转文字] 私聊开始 guid={guid} msg_server_id={msg_server_id} chat_id={chat_id}"
                                    )
                                    transcript = self.wecom_service.voice_to_text_wait(
                                        guid, msg_server_id, lic
                                    )
                                    if transcript:
                                        message_content = transcript
                                        if saved_message_id:
                                            self._update_message_content(
                                                config.id, saved_message_id, transcript
                                            )
                                    else:
                                        logger.info(
                                            f"[语音转文字] 私聊未得到有效文本，跳过自动回复 "
                                            f"guid={guid} msg_server_id={msg_server_id}"
                                        )

                            if (
                                msg_type in (7, 14, 101, 29, 104)
                                and save_images
                                and image_recognition_on
                                and saved_message_id
                                and not wecom_async_image_request_id
                            ):
                                rel_line = (message_content or "").strip()
                                if rel_line and "\n" not in rel_line:
                                    upd = self._try_update_wecom_image_recognition_sync(
                                        relative_path=rel_line,
                                        image_save_path=image_save_path,
                                        group_config_dict=group_config_dict,
                                        wechat_config_id=config.id,
                                        saved_message_id=saved_message_id,
                                    )
                                    if upd:
                                        message_content = upd

                            text_ok = msg_type in [0, 2] and bool(message_content)
                            voice_ok = (
                                msg_type == 16
                                and bool(message_content and message_content.strip())
                                and message_content != '[语音]'
                            )
                            image_ok = is_wecom_image_recognized_for_auto_reply(
                                msg_type, message_content or ""
                            )
                            if (
                                (text_ok or voice_ok or image_ok)
                                and message_content
                                and not is_current_user
                                and not is_human_service
                            ):
                                # 客户有新消息：取消该聊天的「无回复续聊」计时（与个人微信通路一致）
                                self._cancel_no_reply_followup_timer(chat_id)
                                # 检查是否处于人工接管状态
                                if self.is_manual_takeover(chat_id):
                                    logger.debug(
                                        f"私聊处于人工接管状态，跳过自动回复 - "
                                        f"guid: {guid}, "
                                        f"senderId: {sender_id}"
                                    )
                                else:
                                    # 获取等待秒数配置
                                    context_config = group_config_dict.get("context_config", {})
                                    wait_seconds = context_config.get("human_service_wait_seconds", 0)
                                    
                                    if wait_seconds and wait_seconds > 0:
                                        # 有等待时间，创建延迟任务
                                        logger.info(
                                            f"创建私聊延迟回复任务 - "
                                            f"guid: {guid}, "
                                            f"chat_id: {chat_id}, "
                                            f"wait_seconds: {wait_seconds}, "
                                            f"senderId: {sender_id}, "
                                            f"senderName: {sender_name}"
                                        )
                                    
                                        # 创建任务信息
                                        task_info = {
                                            'future': None,
                                            'cancelled': False
                                        }
                                    
                                        # 保存需要的信息，以便在延迟任务中重新获取对象
                                        config_id = config.id
                                        group_id = str(sender_id)  # 私聊的group_id就是sender_id
                                    
                                        # 创建延迟回复的异步函数
                                        async def delayed_auto_reply():
                                            # 在新线程中创建新的数据库会话
                                            db = SessionLocal()
                                            try:
                                                # 等待指定秒数，每0.1秒检查一次是否被取消
                                                for _ in range(int(wait_seconds * 10)):
                                                    await asyncio.sleep(0.1)
                                                    # 检查任务是否已被取消
                                                    if task_info.get('cancelled', False):
                                                        logger.debug(f"延迟回复任务已被取消 - chat_id: {chat_id}")
                                                        return
                                            
                                                # 再次检查是否被取消
                                                if task_info.get('cancelled', False):
                                                    logger.debug(f"延迟回复任务已被取消 - chat_id: {chat_id}")
                                                    return
                                            
                                                # 重新获取数据库对象（使用新的会话）
                                                config = db.query(WeChatConfig).filter(WeChatConfig.id == config_id).first()
                                                if not config:
                                                    logger.error(f"无法找到配置对象 - config_id: {config_id}")
                                                    return
                                            
                                                # 创建新的服务实例，使用新的数据库会话
                                                callback_service = WeComThirdPartyCallbackService(db)
                                            
                                                group_config = callback_service.wecom_service._get_group_config(config, group_id)
                                                if not group_config:
                                                    logger.error(f"无法找到群组配置 - group_id: {group_id}")
                                                    return
                                            
                                                # 重新获取实例
                                                instance = callback_service.repo.get_by_guid(guid)
                                                if not instance:
                                                    logger.error(f"无法找到实例 - guid: {guid}")
                                                    return
                                            
                                                # 执行自动回复
                                                logger.info(f"延迟等待完成，开始执行私聊自动回复 - chat_id: {chat_id}")
                                                callback_service._handle_auto_reply(
                                                    guid=guid,
                                                    config=config,
                                                    group_config=group_config,
                                                    message_content=message_content,
                                                    sender_id=str(sender_id) if sender_id else '',
                                                    sender_name=sender_name or '未知用户',
                                                    instance=instance,
                                                    is_private=True
                                                )
                                            except asyncio.CancelledError:
                                                logger.debug(f"延迟回复任务被取消 - chat_id: {chat_id}")
                                            except Exception as e:
                                                logger.error(f"延迟回复任务执行失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
                                            finally:
                                                db.close()
                                    
                                        # 创建异步任务
                                        try:
                                            # 在新线程中运行异步函数
                                            def run_delayed_reply():
                                                try:
                                                    asyncio.run(delayed_auto_reply())
                                                except Exception as e:
                                                    logger.error(f"运行延迟回复任务失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
                                        
                                            # 使用线程池执行
                                            import concurrent.futures
                                            future = self._llm_executor.submit(run_delayed_reply)
                                        
                                            # 更新任务信息
                                            task_info['future'] = future
                                        
                                            # 将任务添加到管理列表
                                            self._add_pending_reply_task(chat_id, task_info)
                                        
                                            # 添加完成回调，清理任务
                                            def cleanup_on_done(f):
                                                try:
                                                    if chat_id in self.pending_reply_tasks:
                                                        self.pending_reply_tasks[chat_id] = [
                                                            t for t in self.pending_reply_tasks[chat_id] 
                                                            if t != task_info
                                                        ]
                                                        if not self.pending_reply_tasks[chat_id]:
                                                            del self.pending_reply_tasks[chat_id]
                                                except Exception as e:
                                                    logger.warning(f"清理任务列表失败 - chat_id: {chat_id}, error: {e}")
                                        
                                            future.add_done_callback(cleanup_on_done)
                                        except Exception as e:
                                            logger.error(f"创建延迟回复任务失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
                                            # 如果创建任务失败，直接执行回复（降级处理）
                                            self._handle_auto_reply(
                                                guid=guid,
                                                config=config,
                                                group_config=group_config,
                                                message_content=message_content,
                                                sender_id=str(sender_id) if sender_id else '',
                                                sender_name=sender_name or '未知用户',
                                                instance=instance,
                                                is_private=True
                                            )
                                    else:
                                        # 没有等待时间，直接执行回复
                                        logger.info(
                                            f"触发私聊自动回复处理 - "
                                            f"guid: {guid}, "
                                            f"senderId: {sender_id}, "
                                            f"senderName: {sender_name}, "
                                            f"msgType: {msg_type}"
                                        )
                                        self._handle_auto_reply(
                                            guid=guid,
                                            config=config,
                                            group_config=group_config,
                                            message_content=message_content,
                                            sender_id=str(sender_id) if sender_id else '',
                                            sender_name=sender_name or '未知用户',
                                            instance=instance,
                                            is_private=True
                                        )
                                        logger.debug(f"私聊自动回复处理完成 - guid: {guid}, senderId: {sender_id}")
                            else:
                                logger.debug(
                                    f"跳过私聊自动回复 - "
                                    f"guid: {guid}, "
                                    f"msgType: {msg_type}, "
                                    f"has_content: {bool(message_content)}, "
                                    f"senderId: {sender_id}, "
                                    f"is_current_user: {is_current_user}, "
                                    f"is_human_service: {is_human_service}"
                                )
                    else:
                        logger.warning(f"无法获取私聊群组配置，跳过消息处理 - guid: {guid}, senderId: {sender_id}")
                else:
                    logger.warning(f"私聊消息缺少 senderId，无法保存 - guid: {guid}")
            
            logger.info(f"普通消息处理完成 - guid: {guid}")
            
        except Exception as e:
            logger.error(
                f"处理普通消息失败 - "
                f"guid: {guid}, "
                f"data: {data}, "
                f"error: {e}",
                exc_info=True
            )
    
    def _get_or_create_group(self, config_id: int, group_id: str, instance) -> Optional[WeChatGroup]:
        """获取或创建群组"""
        try:
            # 查找群组
            group = self.db.query(WeChatGroup).filter(
                WeChatGroup.config_id == config_id,
                WeChatGroup.group_id == group_id
            ).first()
            
            if group:
                return group
            
            # 创建默认群组
            group = WeChatGroup(
                config_id=config_id,
                group_id=group_id,
                group_name=f"企业微信群-{group_id}",
                status='active'
            )
            self.db.add(group)
            if not self._safe_commit():
                raise Exception("提交群组创建失败")
            self.db.refresh(group)
            
            logger.info(f"创建群组: {group.group_name} (ID: {group.id})")
            return group
            
        except Exception as e:
            logger.error(f"获取或创建群组失败: {e}", exc_info=True)
            self._safe_rollback()
            return None
    
    def _get_or_create_friend(self, config_id: int, wxid: str, nickname: str) -> Optional[WeChatFriend]:
        """获取或创建好友记录"""
        try:
            # 查找好友
            friend = self.db.query(WeChatFriend).filter(
                WeChatFriend.config_id == config_id,
                WeChatFriend.wxid == wxid
            ).first()
            
            if friend:
                # 更新昵称（如果变化）
                if nickname and friend.nickname != nickname:
                    friend.nickname = nickname
                    if not self._safe_commit():
                        logger.warning(f"更新好友昵称提交失败: {friend.wxid}")
                return friend
            
            # 创建新好友记录
            friend = WeChatFriend(
                config_id=config_id,
                wxid=wxid,
                nickname=nickname or '未知用户',
                status='active'
            )
            self.db.add(friend)
            if not self._safe_commit():
                raise Exception("提交好友创建失败")
            self.db.refresh(friend)
            
            logger.info(f"创建好友记录: {friend.nickname} (wxid: {wxid})")
            return friend
            
        except Exception as e:
            logger.error(f"获取或创建好友记录失败: {e}", exc_info=True)
            self._safe_rollback()
            return None
    
    def _get_sender_name(self, guid: str, sender_id: str, config_id: int, instance) -> str:
        """
        获取发送者名字，按以下优先级：
        1. 查询WeChatFriend表中的nickname
        2. 如果nickname也为空，调用API获取联系人信息
        3. 更新数据库中的记录
        
        Args:
            guid: 实例设备ID
            sender_id: 发送者ID
            config_id: 配置ID
            instance: 实例对象
        
        Returns:
            发送者名字，如果都获取不到则返回'未知用户'
        """
        if not sender_id:
            return '未知用户'
        
        try:
            # 先查询数据库中的WeChatFriend记录
            friend = self.db.query(WeChatFriend).filter(
                WeChatFriend.config_id == config_id,
                WeChatFriend.wxid == str(sender_id)
            ).first()
            
            # 如果找到记录且有nickname，直接返回
            if friend and friend.nickname and friend.nickname != '未知用户':
                logger.debug(f"从数据库获取发送者名字 - senderId: {sender_id}, nickname: {friend.nickname}")
                return friend.nickname
            
            # 如果数据库中没有记录或nickname为空，调用API获取
            logger.info(f"数据库中没有找到发送者名字，调用API获取 - guid: {guid}, senderId: {sender_id}")
            
            # 获取授权码
            license_code = instance.license_code if hasattr(instance, 'license_code') else None
            if not license_code:
                logger.warning(f"实例缺少授权码，无法调用API获取联系人信息 - guid: {guid}")
                return friend.nickname if friend else '未知用户'
            
            # 调用API获取联系人信息
            try:
                api_result = self.wecom_service.batch_get_userinfo(
                    guid=guid,
                    user_id_list=[str(sender_id)],
                    license_code=license_code
                )
                
                contact_list = api_result.get('contactList', [])
                if contact_list and len(contact_list) > 0:
                    contact_info = contact_list[0]
                    # 优先使用nickname，如果没有则使用realName
                    contact_name = contact_info.get('nickname') or contact_info.get('realName', '')
                    
                    if contact_name:
                        logger.info(f"从API获取到联系人名字 - senderId: {sender_id}, name: {contact_name}")
                        
                        # 更新或创建数据库记录
                        try:
                            if friend:
                                # 更新现有记录
                                friend.nickname = contact_name
                                # 更新其他可能的信息
                                if contact_info.get('avatarUrl'):
                                    friend.avatar = contact_info.get('avatarUrl')
                                if self._safe_commit():
                                    logger.debug(f"已更新好友记录 - senderId: {sender_id}, nickname: {contact_name}")
                                else:
                                    logger.warning(f"更新好友记录提交失败 - senderId: {sender_id}")
                            else:
                                # 创建新记录
                                new_friend = WeChatFriend(
                                    config_id=config_id,
                                    wxid=str(sender_id),
                                    nickname=contact_name,
                                    avatar=contact_info.get('avatarUrl'),
                                    status='active'
                                )
                                self.db.add(new_friend)
                                if self._safe_commit():
                                    logger.info(f"已创建好友记录 - senderId: {sender_id}, nickname: {contact_name}")
                                else:
                                    logger.warning(f"创建好友记录提交失败 - senderId: {sender_id}")
                        except Exception as db_error:
                            logger.error(f"更新数据库记录失败 - senderId: {sender_id}, error: {db_error}", exc_info=True)
                            self._safe_rollback()
                            # 即使数据库更新失败，仍然返回从API获取的名字
                        
                        return contact_name
                    else:
                        logger.warning(f"API返回的联系人信息中没有名字 - senderId: {sender_id}")
                else:
                    logger.warning(f"API未返回联系人信息 - senderId: {sender_id}")
                    
            except Exception as api_error:
                logger.error(f"调用API获取联系人信息失败 - senderId: {sender_id}, error: {api_error}", exc_info=True)
                # API调用失败时，如果有数据库记录就返回数据库中的名字（可能为空）
                if friend:
                    return friend.nickname or '未知用户'
                return '未知用户'
            
            # 如果API调用成功但没有获取到名字，返回数据库中的名字或默认值
            if friend:
                return friend.nickname or '未知用户'
            return '未知用户'
            
        except Exception as e:
            logger.error(f"获取发送者名字失败 - senderId: {sender_id}, error: {e}", exc_info=True)
            return '未知用户'
    
    def _extract_message_content(self, msg_type: int, msg_data: Optional[Dict[str, Any]]) -> str:
        """提取消息内容"""
        if not msg_data:
            return ''
        
        # 根据消息类型提取内容
        if msg_type in [0, 2]:
            # 文本消息
            return msg_data.get('content', '')
        elif msg_type in [7, 14, 101, 29, 104]:
            # 图片消息（包括Gif: 29, 104）
            return '[图片]'
        elif msg_type in [22, 23, 103, 141, 146]:
            # 视频消息（包括视频号: 141, 直播: 146）
            return '[视频]'
        elif msg_type in [20, 15, 102]:
            # 文件消息（包括大文件）
            return '[文件]'
        elif msg_type == 16:
            # 语音消息
            return '[语音]'
        elif msg_type == 6:
            # 位置消息
            from utils.wecom_location_message import format_wecom_location_content_from_msg_data
            return format_wecom_location_content_from_msg_data(msg_data)
        elif msg_type == 13:
            # 链接消息
            link_info = msg_data.get('link', {})
            if link_info:
                return f"[链接] {link_info.get('title', '')} - {link_info.get('url', '')}"
            return '[链接]'
        elif msg_type == 41:
            # 名片消息
            card_info = msg_data.get('card', {})
            if card_info:
                return f"[名片] {card_info.get('name', '')}"
            return '[名片]'
        elif msg_type == 26:
            # 红包消息
            return '[红包]'
        elif msg_type == 78:
            # 小程序消息
            app_info = msg_data.get('app', {})
            if app_info:
                return f"[小程序] {app_info.get('title', '')}"
            return '[小程序]'
        elif msg_type == 123:
            # 图文混合消息
            return '[图文混合消息]'
        else:
            return f'[消息类型: {msg_type}]'

    def _msg_type_to_file_type_and_ext(self, msg_type: int, msg_data: Dict[str, Any]) -> Tuple[int, str]:
        """根据 msgType 和 msgData 得到接口 fileType(1~5) 和文件扩展名。"""
        # 1=大图 2=小图 3=缩略图 4=视频 5=文件/语音
        image_has_hd = msg_data.get('imageHasHd', False) if msg_data else False
        if msg_type in [7, 14, 101, 29, 104]:
            file_type = 1 if image_has_hd else 2
            ext = '.png'
            return file_type, ext
        if msg_type in [22, 23, 103, 141, 146]:
            return 4, '.mp4'
        if msg_type in [20, 15, 102]:
            ext = '.bin'
            if msg_data:
                # 个微：filename 为明文，如 '训练内容.txt'
                plain_fn = msg_data.get('filename')
                if isinstance(plain_fn, str) and plain_fn and '.' in plain_fn:
                    ext = '.' + plain_fn.rsplit('.', 1)[-1].strip().lower()
                else:
                    # 企微：fileName 可能为 base64
                    fn = msg_data.get('fileName') or msg_data.get('fileNameExt') or ''
                    if isinstance(fn, str) and fn:
                        try:
                            decoded = base64.b64decode(fn).decode('utf-8', errors='ignore')
                            if '.' in decoded:
                                ext = '.' + decoded.rsplit('.', 1)[-1].lower()
                        except Exception:
                            pass
            return 5, ext
        return 5, '.bin'

    def _get_file_original_basename(self, msg_data: Optional[Dict[str, Any]]) -> Optional[str]:
        """从文件消息的 msgData 中取原始文件名（仅 basename，已做安全字符处理），用于保存时包含在文件名中。"""
        if not msg_data:
            return None
        name = None
        # 个微：filename 明文
        plain = msg_data.get('filename')
        if isinstance(plain, str) and plain.strip():
            try:
                name = plain.strip()
            except Exception:
                pass
        if not name:
            # 企微：fileName 可能 base64
            fn = msg_data.get('fileName')
            if isinstance(fn, str) and fn:
                try:
                    decoded = base64.b64decode(fn).decode('utf-8', errors='ignore')
                    if decoded.strip():
                        name = decoded.strip()
                except Exception:
                    pass
        if not name:
            return None
        # 只取 basename，去掉路径
        name = os.path.basename(name)
        # 替换不安全字符为下划线，限制长度
        for c in '\\/:*?"<>|':
            name = name.replace(c, '_')
        name = name.strip().strip('.') or None
        if name and len(name) > 200:
            name = name[:200]
        return name

    def _download_and_save_wecom_media(
        self,
        guid: str,
        instance: Any,
        msg_type: int,
        msg_data: Optional[Dict[str, Any]],
        save_images: bool,
        save_files: bool,
        image_save_path: str,
        file_save_path: str,
        msg_unique_identifier: Optional[str] = None,
        config_id: Optional[int] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        若配置开启且为图片/视频/文件消息，则下载并保存到配置目录。
        返回 (相对路径, 异步 requestId)；同步落盘时第二项为 None；失败为 (None, None)。
        """
        if not msg_data:
            logger.debug("[媒体保存] _download_and_save_wecom_media: msg_data 为空，跳过")
            return None, None
        license_code = getattr(instance, 'license_code', None) or ''
        if not license_code:
            logger.warning("[媒体保存] 实例无 license_code，跳过媒体下载")
            return None, None

        # 图片：仅当 save_images 且 msgType 为图片时
        if msg_type in [7, 14, 101, 29, 104]:
            if not save_images:
                logger.debug(f"[媒体保存] msgType={msg_type} 为图片但 save_images=False，跳过")
                return None, None
            save_dir = Path(image_save_path)
            is_personal = msg_type in [101, 104]  # 个微
        elif msg_type in [22, 23, 103, 141, 146]:
            if not save_files:
                logger.debug(f"[媒体保存] msgType={msg_type} 为视频但 save_files=False，跳过")
                return None, None
            save_dir = Path(file_save_path)
            is_personal = msg_type == 103
        elif msg_type in [20, 15, 102]:
            if not save_files:
                logger.debug(f"[媒体保存] msgType={msg_type} 为文件但 save_files=False，跳过")
                return None, None
            save_dir = Path(file_save_path)
            is_personal = msg_type == 102
        else:
            return None, None

        logger.info(f"[媒体保存] 开始下载 - guid={guid}, msgType={msg_type}, is_personal(个微)={is_personal}, save_dir={save_dir}")

        file_type, ext = self._msg_type_to_file_type_and_ext(msg_type, msg_data)
        file_md5 = (msg_data.get('fileMd5') or '').strip() or 'unknown'
        ts = int(time.time() * 1000)
        # 文件消息尽量使用消息中的原始文件名并保持扩展名一致
        original_basename = None
        if msg_type in [20, 15, 102]:
            original_basename = self._get_file_original_basename(msg_data)
        if original_basename:
            # 若原始名已含扩展名则直接用，否则补上 ext
            if '.' in original_basename:
                filename = f"{file_md5}_{ts}_{original_basename}"
            else:
                filename = f"{file_md5}_{ts}_{original_basename}{ext}"
        else:
            filename = f"{file_md5}_{ts}{ext}"

        # 解析为绝对路径并确保目录存在
        if not save_dir.is_absolute():
            save_dir = Path(os.path.abspath(save_dir))
        save_dir.mkdir(parents=True, exist_ok=True)
        full_path = save_dir / filename
        logger.debug(f"[媒体保存] 目标文件: full_path={full_path}, file_type(API)={file_type}, ext={ext}")

        content_bytes: Optional[bytes] = None
        request_id: Optional[str] = None
        if not is_personal:
            # 企微：fileId, fileAeskey/fileAesKey, fileSize
            file_id = msg_data.get('fileId')
            file_aeskey = msg_data.get('fileAesKey') or msg_data.get('fileAeskey')
            file_size = msg_data.get('fileSize', 0)
            logger.debug(f"[媒体保存] 企微分支 - 有 fileId={bool(file_id)}, fileAeskey={bool(file_aeskey)}, fileSize={file_size}")
            if file_id and file_aeskey is not None:
                content_bytes, request_id = self.wecom_service.wx_work_download_async(
                    guid=guid,
                    license_code=license_code,
                    file_id=file_id,
                    file_aeskey=file_aeskey,
                    file_size=int(file_size) if file_size else 0,
                    file_type=file_type,
                )
                if content_bytes is not None:
                    logger.info(f"[媒体保存] 企微异步下载返回数据 - guid={guid}, size={len(content_bytes)}")
                elif request_id:
                    logger.info(f"[媒体保存] 企微异步下载返回 requestId，等待 cmd=20000 回调 - guid={guid}, requestId={request_id[:16]}...")
            else:
                logger.warning(f"[媒体保存] 企微分支缺少 fileId 或 fileAeskey - guid={guid}, has_fileId={bool(file_id)}, has_fileAeskey={file_aeskey is not None}")
        else:
            # 个微：fileUrl, fileAuthKey/fileAuthkey, fileAesKey/fileAeskey, fileSize（API 可能用大写 K）
            file_url = (
                msg_data.get('fileBigHttpUrl') or msg_data.get('fileMiddleHttpUrl')
                or msg_data.get('fileHttpUrl') or msg_data.get('fileThumbHttpUrl') or ''
            )
            file_authkey = msg_data.get('fileAuthKey') or msg_data.get('fileAuthkey') or ''
            file_aeskey = msg_data.get('fileAesKey') or msg_data.get('fileAeskey') or ''
            file_size = msg_data.get('fileSize', 0)
            logger.debug(
                f"[媒体保存] 个微分支 - 有 fileUrl={bool(file_url)}, fileAuthkey={bool(file_authkey)}, "
                f"fileAeskey={bool(file_aeskey)}, fileSize={file_size}, fileUrl 前80字符={repr(file_url[:80]) if file_url else ''}"
            )
            if file_url and file_authkey:
                content_bytes, request_id = self.wecom_service.wx_download_async(
                    guid=guid,
                    license_code=license_code,
                    file_url=file_url,
                    file_authkey=file_authkey,
                    file_aeskey=file_aeskey,
                    file_size=int(file_size) if file_size else 0,
                    file_type=file_type,
                )
                if content_bytes is not None:
                    logger.info(f"[媒体保存] 个微异步下载返回数据 - guid={guid}, size={len(content_bytes)}")
                elif request_id:
                    logger.info(f"[媒体保存] 个微异步下载返回 requestId，等待 cmd=20000 回调 - guid={guid}, requestId={request_id[:16]}...")
            else:
                logger.warning(f"[媒体保存] 个微分支缺少 fileUrl 或 fileAuthkey - guid={guid}, has_fileUrl={bool(file_url)}, has_fileAuthkey={bool(file_authkey)}")

        # 相对路径：取最后两段（如 images/xxx.png）便于前端或统一根解析
        parts = full_path.parts
        if len(parts) >= 2:
            relative = f"{parts[-2]}/{parts[-1]}"
        else:
            relative = parts[-1] if parts else filename

        if content_bytes:
            try:
                with open(full_path, 'wb') as f:
                    f.write(content_bytes)
                logger.info(f"[媒体保存] 文件已写入 - path={full_path}, size={len(content_bytes)}")
                logger.info(f"[媒体保存] 完成 - path={full_path}, content相对路径={relative}")
                return relative, None
            except Exception as e:
                logger.error(f"[媒体保存] 写入媒体文件失败: path={full_path}, error={e}", exc_info=True)
                return None, None
        if request_id:
            # 仅得到 requestId：登记待下载，消息 content 仍用预定的相对路径，等 cmd=20000 回调再落盘
            with self._pending_async_downloads_lock:
                self._pending_async_downloads[request_id] = {
                    "full_path": str(full_path),
                    "relative_path": relative,
                    "config_id": config_id,
                    "msg_unique_identifier": msg_unique_identifier or "",
                }
            logger.info(f"[媒体保存] 已登记 requestId 待回调落盘 - requestId={request_id[:16]}..., relative_path={relative}")
            return relative, request_id
        logger.debug(f"[媒体保存] 未获取到内容或 requestId - guid={guid}, msgType={msg_type}")
        return None, None

    def _save_message(
        self,
        config_id: int,
        group: WeChatGroup,
        msg_type: int,
        content: str,
        sender_id: str,
        sender_name: str,
        timestamp: int,
        msg_server_id: int,
        msg_unique_identifier: str,
        raw_data: Optional[Dict[str, Any]] = None
    ) -> Optional[str]:
        """保存消息到数据库，成功返回 message_id，失败返回 None"""
        try:
            msg_time = timestamp_to_utc(timestamp) if timestamp else utc_now()
            
            # 生成消息ID
            message_id = msg_unique_identifier or f"{group.group_id}_{int(msg_time.timestamp())}"
            
            # 确定消息类型（根据企业微信消息类型映射）
            if msg_type in [0, 2]:
                message_type = 'text'
            elif msg_type in [7, 14, 101, 29, 104]:
                # 图片消息（包括Gif: 29, 104）
                message_type = 'image'
            elif msg_type in [22, 23, 103, 141, 146]:
                # 视频消息（包括视频号: 141, 直播: 146）
                message_type = 'video'
            elif msg_type in [20, 15, 102]:
                # 文件消息（包括大文件）
                message_type = 'file'
            elif msg_type == 16:
                message_type = 'voice'
            elif msg_type == 6:
                message_type = 'location'
            elif msg_type == 13:
                message_type = 'link'
            elif msg_type == 41:
                message_type = 'card'
            elif msg_type in [26, 78, 123]:
                # 红包、小程序、图文混合消息等暂不支持的类型
                message_type = 'unknown'
            else:
                message_type = 'unknown'
            
            # 创建消息记录
            message = WeChatMessage(
                config_id=config_id,
                message_id=message_id,
                group_id=group.group_id,  # 使用字符串类型的group_id
                receiver_id=group.group_id,  # 群消息的接收者ID就是聊天配置ID
                sender_id=sender_id or '',
                sender_name=sender_name or '未知用户',
                message_type=message_type,
                content=content or '',
                timestamp=msg_time,
                direction='incoming',
                status='received',
                processed=False,
                auto_reply=False
            )
            self.db.add(message)
            if self._safe_commit():
                logger.debug(f"消息已保存: message_id={message_id}, group_id={group.group_id}, sender={sender_name}")
                return message_id
            logger.error(f"保存消息提交失败: message_id={message_id}, group_id={group.group_id}")
            raise Exception("消息保存提交失败")
            
        except Exception as e:
            logger.error(f"保存消息失败: {e}", exc_info=True)
            self._safe_rollback()
            return None
    
    def _save_private_message(
        self,
        config_id: int,
        sender_id: str,
        sender_name: str,
        msg_type: int,
        content: str,
        timestamp: int,
        msg_server_id: int,
        msg_unique_identifier: str,
        raw_data: Optional[Dict[str, Any]] = None
    ) -> Optional[str]:
        """保存私聊消息到数据库，成功返回 message_id，失败返回 None"""
        try:
            msg_time = timestamp_to_utc(timestamp) if timestamp else utc_now()
            
            # 生成消息ID
            message_id = msg_unique_identifier or f"{sender_id}_{int(msg_time.timestamp())}"
            
            # 确定消息类型（根据企业微信消息类型映射）
            if msg_type in [0, 2]:
                message_type = 'text'
            elif msg_type in [7, 14, 101, 29, 104]:
                # 图片消息（包括Gif: 29, 104）
                message_type = 'image'
            elif msg_type in [22, 23, 103, 141, 146]:
                # 视频消息（包括视频号: 141, 直播: 146）
                message_type = 'video'
            elif msg_type in [20, 15, 102]:
                # 文件消息（包括大文件）
                message_type = 'file'
            elif msg_type == 16:
                message_type = 'voice'
            elif msg_type == 6:
                message_type = 'location'
            elif msg_type == 13:
                message_type = 'link'
            elif msg_type == 41:
                message_type = 'card'
            elif msg_type in [26, 78, 123]:
                # 红包、小程序、图文混合消息等暂不支持的类型
                message_type = 'unknown'
            else:
                message_type = 'unknown'
            
            # 创建消息记录
            # 对于私聊消息，使用 sender_id 作为 group_id（会话ID）
            message = WeChatMessage(
                config_id=config_id,
                message_id=message_id,
                group_id=sender_id,  # 使用 sender_id 作为会话ID
                receiver_id=sender_id,  # 私聊消息的接收者ID就是发送者ID
                sender_id=sender_id or '',
                sender_name=sender_name or '未知用户',
                message_type=message_type,
                content=content or '',
                timestamp=msg_time,
                direction='incoming',
                status='received',
                processed=False,
                auto_reply=False
            )
            self.db.add(message)
            if self._safe_commit():
                logger.debug(f"私聊消息已保存: message_id={message_id}, sender_id={sender_id}, sender={sender_name}")
                return message_id
            logger.error(f"保存私聊消息提交失败: message_id={message_id}, sender_id={sender_id}")
            raise Exception("私聊消息保存提交失败")
            
        except Exception as e:
            logger.error(f"保存私聊消息失败: {e}", exc_info=True)
            self._safe_rollback()
            return None
    
    def _update_message_content(self, config_id: int, message_id: str, new_content: str) -> bool:
        """将已入库消息的 content 更新为转写后的文本（如语音）。"""
        if not message_id:
            return False
        try:
            row = (
                self.db.query(WeChatMessage)
                .filter(
                    WeChatMessage.config_id == config_id,
                    WeChatMessage.message_id == message_id,
                )
                .first()
            )
            if not row:
                logger.warning(
                    f"未找到消息记录无法更新 content: config_id={config_id} message_id={message_id}"
                )
                return False
            row.content = new_content or ""
            if self._safe_commit():
                logger.debug(f"已更新消息 content: message_id={message_id}")
                return True
            return False
        except Exception as e:
            logger.error(f"更新消息 content 失败: {e}", exc_info=True)
            self._safe_rollback()
            return False
    
    def _load_llm_config_for_wecom_image_recognition(
        self, group_config_dict: Dict[str, Any]
    ) -> Optional[LLMConfig]:
        sys_raw = self.config_manager.get_config(
            "wecom_third_party.image_recognition_llm_config_id", None
        )
        try:
            sys_llm_id = int(sys_raw) if sys_raw is not None else None
        except (TypeError, ValueError):
            sys_llm_id = None
        if sys_llm_id is not None and sys_llm_id <= 0:
            sys_llm_id = None
        if sys_llm_id:
            sys_row = self.db.query(LLMConfig).filter(LLMConfig.id == sys_llm_id).first()
            if sys_row:
                return sys_row

        raw = (group_config_dict.get("context_config") or {}).get("llm_config_id")
        try:
            llm_id = int(raw) if raw is not None else None
        except (TypeError, ValueError):
            llm_id = None
        if llm_id is not None and llm_id <= 0:
            llm_id = None
        if llm_id:
            row = self.db.query(LLMConfig).filter(LLMConfig.id == llm_id).first()
            if row:
                return row
        return (
            self.db.query(LLMConfig)
            .filter(LLMConfig.enabled == True)
            .order_by(desc(LLMConfig.priority), desc(LLMConfig.id))
            .first()
        )

    def _absolute_path_for_saved_wecom_image(
        self, image_save_path: str, relative_path: str
    ) -> Path:
        root = Path(image_save_path)
        if not root.is_absolute():
            root = Path(os.path.abspath(str(root)))
        return root / Path(relative_path).name

    def _try_update_wecom_image_recognition_sync(
        self,
        *,
        relative_path: str,
        image_save_path: str,
        group_config_dict: Dict[str, Any],
        wechat_config_id: int,
        saved_message_id: str,
    ) -> Optional[str]:
        """读本地已保存图片并调用 LLM，成功则更新 DB 并返回新 content。"""
        from utils import wecom_image_llm_recognition as imgllm

        full = self._absolute_path_for_saved_wecom_image(image_save_path, relative_path)
        if not full.is_file():
            logger.warning("[图片识别] 本地文件不存在，跳过: %s", full)
            return None
        try:
            data = full.read_bytes()
        except OSError as e:
            logger.error("[图片识别] 读文件失败: %s", e)
            return None
        cfg = self._load_llm_config_for_wecom_image_recognition(group_config_dict)
        if not cfg:
            logger.warning("[图片识别] 无可用大模型配置")
            return None
        mime = imgllm._mime_from_relative_path(relative_path)
        result = imgllm.recognize_image_with_openai_compatible_vision(cfg, data, mime)
        if not result:
            return None
        text, desc = result
        new_content = imgllm.format_wecom_image_content(relative_path, text, desc)
        if self._update_message_content(wechat_config_id, saved_message_id, new_content):
            return new_content
        return None

    def _merge_wecom_image_followup_into_pending(
        self,
        request_id: str,
        followup: Dict[str, Any],
    ) -> None:
        if not request_id:
            return
        with self._pending_async_downloads_lock:
            ent = self._pending_async_downloads.get(request_id)
            if ent is not None:
                ent["image_recognition_followup"] = followup

    def _run_wecom_auto_reply_after_image_recognition(
        self,
        *,
        guid: str,
        chat_id: str,
        message_content: str,
        sender_id: str,
        sender_name: str,
        is_private: bool,
        is_current_user: bool,
        is_human_service: bool,
        wait_seconds: int,
        reload_group_id: str,
        wechat_config_id: int,
    ) -> None:
        """识别完成后触发与入站一致的自动回复（含延迟等待）。"""
        if is_current_user or is_human_service or not message_content:
            return
        self._cancel_no_reply_followup_timer(chat_id)
        if self.is_manual_takeover(chat_id):
            logger.debug(
                "[图片识别] 人工接管中，跳过自动回复 chat_id=%s", chat_id
            )
            return

        if wait_seconds and wait_seconds > 0:
            task_info: Dict[str, Any] = {"future": None, "cancelled": False}

            async def delayed_auto_reply():
                db = SessionLocal()
                try:
                    for _ in range(int(wait_seconds * 10)):
                        await asyncio.sleep(0.1)
                        if task_info.get("cancelled", False):
                            return
                    if task_info.get("cancelled", False):
                        return
                    cfg = db.query(WeChatConfig).filter(WeChatConfig.id == wechat_config_id).first()
                    if not cfg:
                        return
                    cb = WeComThirdPartyCallbackService(db)
                    gc = cb.wecom_service._get_group_config(cfg, reload_group_id)
                    if not gc:
                        return
                    inst = cb.repo.get_by_guid(guid)
                    if not inst:
                        return
                    logger.info(
                        "[图片识别] 延迟结束，执行自动回复 chat_id=%s", chat_id
                    )
                    cb._handle_auto_reply(
                        guid=guid,
                        config=cfg,
                        group_config=gc,
                        message_content=message_content,
                        sender_id=sender_id,
                        sender_name=sender_name,
                        instance=inst,
                        is_private=is_private,
                    )
                finally:
                    db.close()

            def run_delayed_reply():
                try:
                    asyncio.run(delayed_auto_reply())
                except Exception as e:
                    logger.error(
                        "[图片识别] 延迟自动回复失败 chat_id=%s err=%s",
                        chat_id,
                        e,
                        exc_info=True,
                    )

            try:
                fut = self._llm_executor.submit(run_delayed_reply)
                task_info["future"] = fut
                self._add_pending_reply_task(chat_id, task_info)

                def cleanup_on_done(f):
                    try:
                        if chat_id in self.pending_reply_tasks:
                            self.pending_reply_tasks[chat_id] = [
                                t
                                for t in self.pending_reply_tasks[chat_id]
                                if t != task_info
                            ]
                            if not self.pending_reply_tasks[chat_id]:
                                del self.pending_reply_tasks[chat_id]
                    except Exception as e:
                        logger.warning(
                            "[图片识别] 清理延迟任务失败 chat_id=%s err=%s",
                            chat_id,
                            e,
                        )

                fut.add_done_callback(cleanup_on_done)
            except Exception as e:
                logger.error(
                    "[图片识别] 创建延迟任务失败，降级立即回复 chat_id=%s err=%s",
                    chat_id,
                    e,
                    exc_info=True,
                )
                cfg = self.db.query(WeChatConfig).filter(WeChatConfig.id == wechat_config_id).first()
                if cfg:
                    gc = self.wecom_service._get_group_config(cfg, reload_group_id)
                    if gc:
                        self._handle_auto_reply(
                            guid=guid,
                            config=cfg,
                            group_config=gc,
                            message_content=message_content,
                            sender_id=sender_id,
                            sender_name=sender_name,
                            instance=self.repo.get_by_guid(guid),
                            is_private=is_private,
                        )
            return

        logger.info("[图片识别] 立即触发自动回复 chat_id=%s", chat_id)
        cfg = self.db.query(WeChatConfig).filter(WeChatConfig.id == wechat_config_id).first()
        if not cfg:
            return
        gc = self.wecom_service._get_group_config(cfg, reload_group_id)
        if not gc:
            return
        inst = self.repo.get_by_guid(guid)
        if not inst:
            return
        self._handle_auto_reply(
            guid=guid,
            config=cfg,
            group_config=gc,
            message_content=message_content,
            sender_id=sender_id,
            sender_name=sender_name,
            instance=inst,
            is_private=is_private,
        )

    def _complete_async_wecom_image_recognition(
        self,
        *,
        new_full_path: Path,
        new_relative_path: str,
        followup: Dict[str, Any],
    ) -> None:
        """异步落盘完成后：LLM 识别并触发自动回复。"""
        db = SessionLocal()
        try:
            cm = get_config_manager(db)
            if not cm.get_config("wecom_third_party.save_images", False):
                return
            if not cm.get_config("wecom_third_party.image_recognition_enabled", False):
                return
            cb = WeComThirdPartyCallbackService(db)
            upd = cb._try_update_wecom_image_recognition_sync(
                relative_path=new_relative_path,
                image_save_path=str(followup.get("image_save_path") or "./uploads/images"),
                group_config_dict=followup.get("group_config_dict") or {},
                wechat_config_id=int(followup["wechat_config_id"]),
                saved_message_id=str(followup["saved_message_id"]),
            )
            if not upd:
                return
            cb._run_wecom_auto_reply_after_image_recognition(
                guid=str(followup["guid"]),
                chat_id=str(followup["chat_id"]),
                message_content=upd,
                sender_id=str(followup.get("sender_id") or ""),
                sender_name=str(followup.get("sender_name") or "未知用户"),
                is_private=bool(followup.get("is_private")),
                is_current_user=bool(followup.get("is_current_user")),
                is_human_service=bool(followup.get("is_human_service")),
                wait_seconds=int(followup.get("wait_seconds") or 0),
                reload_group_id=str(followup.get("reload_group_id") or ""),
                wechat_config_id=int(followup["wechat_config_id"]),
            )
        except Exception as e:
            logger.error(
                "[图片识别] 异步识别/自动回复失败: %s",
                e,
                exc_info=True,
            )
        finally:
            db.close()

    def _group_to_dict(self, group: WeChatGroup, is_private: bool = False) -> Dict[str, Any]:
        """
        将 WeChatGroup 对象转换为字典
        
        Args:
            group: WeChatGroup 对象
            is_private: 是否为私聊消息
        
        Returns:
            群组配置字典
        """
        # 根据 is_private 设置聊天类型
        chat_type = ChatType.FRIEND if is_private else ChatType.GROUP
        
        # 关键词/FAQ 匹配用：优先用「从默认群复制」时带的名称，否则查该账号默认群名，使具体群与默认群两种规则都能命中
        keyword_match_group_name = getattr(group, "_keyword_match_group_name", None)
        if keyword_match_group_name is None and getattr(group, "config_id", None) is not None:
            try:
                config = self.db.query(WeChatConfig).filter(WeChatConfig.id == group.config_id).first()
                if config and getattr(config, "wxid", None):
                    default_group = (
                        self.db.query(WeChatGroup)
                        .filter(
                            WeChatGroup.config_id == group.config_id,
                            WeChatGroup.group_id == config.wxid,
                            WeChatGroup.status == "active",
                        )
                        .first()
                    )
                    if default_group:
                        keyword_match_group_name = default_group.group_name
            except Exception as e:
                logger.debug(f"_group_to_dict 查询默认群组名失败: {e}")
        
        return {
            "group_id": group.group_id,
            "group_name": group.group_name,
            "config_id": group.config_id,  # 添加 config_id 用于工具调用
            "llm_platform": "wecom_third_party",
            "chat_type": chat_type,  # 添加聊天类型
            "keyword_match_group_name": keyword_match_group_name,
            "auto_reply_enabled": group.auto_reply_enabled,
            "keyword_detection_enabled": group.keyword_detection_enabled,
            "faq_enabled": group.faq_enabled,
            "llm_enabled": group.llm_enabled,
            "llm_prompt": group.llm_prompt,
            "knowledge_base": group.knowledge_base,
            "trigger_word": group.trigger_word,
            "context_config": group.context_config or {}
        }
    
    def _cancel_pending_replies(self, chat_id: str):
        """
        取消指定群组的所有待回复任务
        
        Args:
            chat_id: 聊天配置ID或私聊ID
        """
        try:
            tasks = self.pending_reply_tasks.get(chat_id, [])
            if not tasks:
                return
            
            cancelled_count = 0
            for task_info in tasks:
                if not task_info.get('cancelled', False):
                    task_info['cancelled'] = True
                    cancelled_count += 1
                    # 如果是真正的asyncio.Task，尝试取消
                    if 'task' in task_info and hasattr(task_info['task'], 'cancel'):
                        try:
                            task_info['task'].cancel()
                        except Exception:
                            pass
            
            # 清理已取消的任务
            if cancelled_count > 0:
                logger.info(f"取消群组待回复任务 - chat_id: {chat_id}, 取消数量: {cancelled_count}")
                # 从字典中移除该群组的任务列表
                if chat_id in self.pending_reply_tasks:
                    # 只保留未取消的任务
                    self.pending_reply_tasks[chat_id] = [
                        t for t in self.pending_reply_tasks[chat_id] 
                        if not t.get('cancelled', False)
                    ]
                    # 如果列表为空，删除该群组的键
                    if not self.pending_reply_tasks[chat_id]:
                        del self.pending_reply_tasks[chat_id]
        except Exception as e:
            logger.error(f"取消待回复任务失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
    
    def _add_pending_reply_task(self, chat_id: str, task_info: Dict[str, Any]):
        """
        将任务添加到对应群组的待回复任务列表
        
        Args:
            chat_id: 聊天配置ID或私聊ID
            task_info: 任务信息字典，包含 'task' 和 'cancelled' 字段
        """
        try:
            if chat_id not in self.pending_reply_tasks:
                self.pending_reply_tasks[chat_id] = []
            
            self.pending_reply_tasks[chat_id].append(task_info)
        except Exception as e:
            logger.error(f"添加待回复任务失败 - chat_id: {chat_id}, error: {e}", exc_info=True)
    
    def _get_group_lock(self, group_id: str) -> threading.Lock:
        """获取或创建群组锁，确保同一群组的消息按顺序处理"""
        with WeComThirdPartyCallbackService._group_locks_lock:
            if group_id not in WeComThirdPartyCallbackService._group_locks:
                WeComThirdPartyCallbackService._group_locks[group_id] = threading.Lock()
            return WeComThirdPartyCallbackService._group_locks[group_id]
    
    def _get_chat_inbound_lock(self, chat_id: str) -> threading.Lock:
        """同 chat 入站串行（语音转写 + 自动回复），保证顺序与并发安全。"""
        with WeComThirdPartyCallbackService._chat_inbound_locks_lock:
            if chat_id not in WeComThirdPartyCallbackService._chat_inbound_locks:
                WeComThirdPartyCallbackService._chat_inbound_locks[chat_id] = threading.Lock()
            return WeComThirdPartyCallbackService._chat_inbound_locks[chat_id]
    
    def _check_manual_takeover_command(
        self,
        guid: str,
        chat_id: str,
        message_content: str,
        instance,
        chat_name: str = ""
    ) -> bool:
        """检查是否为人工接管命令，如果是则切换状态并返回True"""
        try:
            # 获取系统配置（使用实例变量，避免重复获取）
            manual_takeover_command = self.config_manager.get_config('wecom_third_party.manual_takeover_command', '')
            
            if not manual_takeover_command or not manual_takeover_command.strip():
                return False
            
            takeover_command = manual_takeover_command.strip()
            
            # 检查消息内容是否匹配命令（精确匹配，去除首尾空格）
            message_content_stripped = message_content.strip() if message_content else ""
            if message_content_stripped != takeover_command:
                return False
            
            # 切换该群组/私聊的自动回复状态（使用类变量，所有实例共享）
            current_status = WeComThirdPartyCallbackService._manual_takeover_status.get(chat_id, False)
            new_status = not current_status
            
            WeComThirdPartyCallbackService._manual_takeover_status[chat_id] = new_status
            
            status_text = "已关闭" if new_status else "已开启"
            logger.info(f"人工接管命令触发 - guid: {guid}, 群组/私聊: {chat_name or chat_id}({chat_id}), 自动回复状态: {status_text}")
            
            # 发送状态切换提示消息（如果配置了提示信息）
            try:
                # 根据新状态选择对应的提示信息
                if new_status:
                    # 关闭状态，使用关闭提示信息
                    tip_message_content = self.config_manager.get_config(
                        'wecom_third_party.manual_takeover_close_message',
                        '人工已接管，机器人自动回复关闭！'
                    )
                else:
                    # 开启状态，使用开启提示信息
                    tip_message_content = self.config_manager.get_config(
                        'wecom_third_party.manual_takeover_open_message',
                        '机器人自动回复继续为您服务！'
                    )
                
                # 只有当提示信息非空时才发送
                if tip_message_content and tip_message_content.strip():
                    # 获取授权码
                    license_code = instance.license_code if hasattr(instance, 'license_code') else None
                    if not license_code:
                        logger.warning(f"实例 {guid} 缺少授权码，无法发送人工接管状态提示消息")
                    else:
                        # 发送提示消息
                        result = self.wecom_service.send_text_message(
                            guid=guid,
                            content=tip_message_content.strip(),
                            to_id=chat_id,
                            license_code=license_code
                        )
                        if result:
                            logger.info(f"人工接管状态提示消息发送成功 - guid: {guid}, 群组/私聊: {chat_name or chat_id}({chat_id}), 状态: {status_text}")
                        else:
                            logger.warning(f"人工接管状态提示消息发送失败 - guid: {guid}, 群组/私聊: {chat_name or chat_id}({chat_id})")
                else:
                    logger.debug(f"提示信息为空，跳过发送 - guid: {guid}, 群组/私聊: {chat_name or chat_id}({chat_id}), 状态: {status_text}")
            except Exception as e:
                logger.error(f"发送人工接管状态提示消息失败 - guid: {guid}, error: {e}", exc_info=True)
            
            return True
        except Exception as e:
            logger.error(f"检查人工接管命令失败 - guid: {guid}, error: {e}", exc_info=True)
            return False
    
    def is_manual_takeover(self, chat_id: str) -> bool:
        """检查指定群组/私聊是否处于人工接管状态（使用类变量，所有实例共享）"""
        return WeComThirdPartyCallbackService._manual_takeover_status.get(chat_id, False)

    @classmethod
    def _cancel_no_reply_followup_timer(cls, chat_id: str) -> None:
        """取消该聊天的无回复续聊计时并清除本链已发送计数。"""
        with cls._no_reply_followup_timers_lock:
            t = cls._no_reply_followup_timers.pop(chat_id, None)
            cls._no_reply_followup_sent_count.pop(chat_id, None)
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    @classmethod
    def _arm_no_reply_followup_timer(
        cls,
        guid: str,
        license_code: str,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
        delay_sec: float,
    ) -> None:
        def _fire() -> None:
            try:
                cls._execute_no_reply_followup_task(
                    guid=guid,
                    license_code=license_code,
                    chat_id=chat_id,
                    chat_name=chat_name,
                    user_id=user_id,
                    user_name=user_name,
                    config_id=config_id,
                    chat_type=chat_type,
                )
            except Exception as e:
                logger.error(
                    f"[no_reply_followup] 定时任务异常 chat_id={chat_id}: {e}",
                    exc_info=True,
                )

        timer = threading.Timer(delay_sec, _fire)
        timer.daemon = True
        with cls._no_reply_followup_timers_lock:
            cls._no_reply_followup_timers[chat_id] = timer
        timer.start()
        logger.info(
            f"[no_reply_followup] 已启动无回复续聊计时(企微) chat_id={chat_id} delay_sec={delay_sec}"
        )

    @classmethod
    def _schedule_no_reply_followup_after_bot_reply(
        cls,
        guid: str,
        license_code: str,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
    ) -> None:
        """机器人成功发出非空文本回复后，按配置启动/重置无回复续聊计时器。"""
        from services.wechat_service import WeChatService

        db = SessionLocal()
        try:
            ws = WeChatService(db)
            minutes = ws._read_no_reply_timeout_minutes(
                chat_id, chat_name, config_id, chat_type
            )
        finally:
            db.close()

        if minutes <= 0:
            cls._cancel_no_reply_followup_timer(chat_id)
            return

        cls._cancel_no_reply_followup_timer(chat_id)
        delay_sec = float(minutes) * 60.0

        cls._arm_no_reply_followup_timer(
            guid,
            license_code,
            chat_id,
            chat_name,
            user_id,
            user_name,
            config_id,
            chat_type,
            delay_sec,
        )
        logger.info(
            f"[no_reply_followup] 无回复续聊链路已就绪(企微) chat_id={chat_id} minutes={minutes}"
        )

    @classmethod
    def _maybe_schedule_no_reply_followup_from_tool_response(
        cls,
        tool_response: Any,
        guid: str,
        license_code: str,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
        group_id: str = "",
    ) -> bool:
        """send_notification 成功发往当前会话时启动无回复续聊（reply_content 为空时的补偿）。"""
        if not license_code:
            return False
        if not tool_response_sent_wechat_notification_to_chat(
            tool_response, chat_id, chat_name, group_id
        ):
            return False
        cls._schedule_no_reply_followup_after_bot_reply(
            guid=guid,
            license_code=license_code,
            chat_id=chat_id,
            chat_name=chat_name,
            user_id=user_id,
            user_name=user_name,
            config_id=config_id,
            chat_type=chat_type,
        )
        cancel_no_reply_followup_after_blocking_tools_if_requested(tool_response, chat_id)
        return True

    @classmethod
    def _execute_no_reply_followup_task(
        cls,
        guid: str,
        license_code: str,
        chat_id: str,
        chat_name: str,
        user_id: str,
        user_name: str,
        config_id: Optional[int],
        chat_type: Optional[Any],
    ) -> None:
        """计时到期：生成续聊话术并通过企微 API 发送。

        空内容或非成功则不发送且不递增本条链路上的续聊次数。发送成功后记数；
        未达配置的「无回复续聊最大次数」时按相同等待分钟数继续定时。
        """
        import services.wechat_service as wechat_service_module
        from services.wechat_service import WeChatService

        with cls._no_reply_followup_timers_lock:
            cls._no_reply_followup_timers.pop(chat_id, None)

        if cls._manual_takeover_status.get(chat_id, False):
            logger.info(f"[no_reply_followup] 人工接管中，跳过续聊 chat_id={chat_id}")
            return

        db = SessionLocal()
        try:
            ws = WeChatService(db)
            ctx = wechat_service_module._NoReplyTimerContextMessage(
                chat_id, chat_name, config_id, chat_type
            )
            group_config = ws._get_group_config_with_fallback(
                chat_id,
                context="no_reply_followup",
                copy_default=True,
                message=ctx,
            )
            if not group_config:
                logger.warning(f"[no_reply_followup] 无群组配置，跳过 chat_id={chat_id}")
                return

            raw_m = (group_config.get("context_config") or {}).get(
                "no_reply_timeout_minutes", 0
            )
            try:
                minutes = int(raw_m)
            except (TypeError, ValueError):
                minutes = 0
            minutes = max(0, minutes)
            if minutes <= 0:
                logger.debug(f"[no_reply_followup] 配置已关闭，跳过 chat_id={chat_id}")
                return

            followup_cap = WeChatService._parse_no_reply_followup_max_count(
                group_config.get("context_config")
            )

            if not group_config.get("llm_enabled", True):
                logger.debug(f"[no_reply_followup] llm_enabled=False，跳过 chat_id={chat_id}")
                return

            if group_config.get("chat_type") is None and chat_type is not None:
                group_config["chat_type"] = chat_type

            irs = ws.intelligent_reply_service
            if irs is None:
                logger.warning(f"[no_reply_followup] 智能回复服务不可用 chat_id={chat_id}")
                return

            result = WeChatService._run_coroutine_in_new_loop(
                irs.llm_no_reply_followup(
                    group_config=group_config,
                    user_id=user_id,
                    user_name=user_name,
                )
            )
            if not result.get("success"):
                logger.warning(
                    f"[no_reply_followup] LLM 失败 chat_id={chat_id}: "
                    f"{result.get('error', 'unknown')}"
                )
                return

            text = (result.get("content") or "").strip()
            if not text:
                logger.info(f"[no_reply_followup] 模型返回空，不发送 chat_id={chat_id}")
                return

            wcb = WeComThirdPartyCallbackService(db)
            wcb._send_reply_message_by_type(
                guid=guid,
                to_id=chat_id,
                msg_type="text",
                content=text,
                msg_data={},
                license_code=license_code,
            )
            logger.info(f"[no_reply_followup] 续聊消息已发送(企微) chat_id={chat_id}")
            with cls._no_reply_followup_timers_lock:
                n = cls._no_reply_followup_sent_count.get(chat_id, 0) + 1
                cls._no_reply_followup_sent_count[chat_id] = n
            if n < followup_cap:
                cls._arm_no_reply_followup_timer(
                    guid,
                    license_code,
                    chat_id,
                    chat_name,
                    user_id,
                    user_name,
                    config_id,
                    chat_type,
                    float(minutes) * 60.0,
                )
        finally:
            db.close()

    def _handle_auto_reply(
        self,
        guid: str,
        config: WeChatConfig,
        group_config: WeChatGroup,
        message_content: str,
        sender_id: str,
        sender_name: str,
        instance,
        is_private: bool = False
    ):
        """
        处理自动回复
        
        Args:
            guid: 实例GUID
            config: 微信配置对象
            group_config: 群组配置对象（WeChatGroup）
            message_content: 消息内容
            sender_id: 发送者ID
            sender_name: 发送者名称
            instance: 实例对象
            is_private: 是否为私聊消息
        """
        try:
            # 从 group_config 对象获取 group_id
            group_id = group_config.group_id
            
            # 首先检查账号级别的自动回复开关
            if not getattr(config, 'auto_reply_enabled', True):
                logger.info(f"账号配置中自动回复已禁用，跳过自动回复: config_id={config.id}, group_id={group_id}")
                return
            
            # 然后检查群组级别的自动回复开关
            if not getattr(group_config, 'auto_reply_enabled', True):
                logger.debug(f"群组配置中自动回复已禁用，跳过: group_id={group_id}")
                return
            
            # 使用智能回复服务处理消息
            logger.info(f"开始处理自动回复: group_id={group_id}, group_name={group_config.group_name}, sender={sender_name}, content={message_content[:50]}...")
            
            # 将 WeChatGroup 对象转换为字典，因为 intelligent_reply_service 期望字典类型
            group_config_dict = self._group_to_dict(group_config, is_private=is_private)
            license_code_reply = getattr(instance, "license_code", None) or ""
            followup_chat_name = group_config_dict.get("group_name") or ""
            followup_config_id = group_config_dict.get("config_id")
            followup_chat_type = group_config_dict.get("chat_type")

            # 由于process_message_async是异步方法，需要在事件循环中运行
            # 创建一个新的独立事件循环来运行异步方法
            async def run_reply():
                return await self.intelligent_reply_service.process_message_async(
                    group_config=group_config_dict,
                    user_message=message_content,
                    user_id=sender_id,
                    user_name=sender_name
                )
            
            # 运行异步方法
            try:
                # 尝试获取当前事件循环
                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        # 如果循环正在运行，在新线程中运行
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor() as executor:
                            future = executor.submit(lambda: asyncio.run(run_reply()))
                            reply_result = future.result(timeout=30)
                    else:
                        reply_result = loop.run_until_complete(run_reply())
                except RuntimeError:
                    # 没有事件循环，创建新的
                    reply_result = asyncio.run(run_reply())
            except Exception as e:
                logger.error(f"运行异步回复方法失败: {e}", exc_info=True)
                return
            
            # 检查回复结果
            reply_content = reply_result.get("content")
            
            # 如果回复内容为空或仅空白，且是关键词匹配，则只激活对应聊天窗口（企业微信暂不支持）
            if reply_result.get("success") and reply_result.get("match_type") == "keyword" and (reply_content is None or (isinstance(reply_content, str) and not reply_content.strip())):
                logger.debug(f"关键词匹配但回复内容为空，跳过发送: group_id={group_id}")
                return
            
            if reply_result.get("success") and reply_content:
                # 立即回复（关键词或FAQ匹配）
                reply_type = reply_result.get("reply_type", "text")
                
                if reply_type == "combined":
                    # 处理组合消息
                    try:
                        combined_messages = json.loads(reply_content)
                        if isinstance(combined_messages, list):
                            combined_any_nonempty_sent = False
                            for i, msg_data in enumerate(combined_messages):
                                if isinstance(msg_data, dict) and msg_data.get("content", "").strip():
                                    # 发送单个消息
                                    msg_type = msg_data.get("type", "text")
                                    self._send_reply_message_by_type(
                                        guid=guid,
                                        to_id=group_id,
                                        msg_type=msg_type,
                                        content=msg_data.get("content", ""),
                                        msg_data=msg_data,
                                        instance=instance
                                    )
                                    combined_any_nonempty_sent = True
                                    
                                    logger.info(f"组合消息 {i+1} 发送成功: group_id={group_id}, type={msg_type}")
                                    
                                    # 组合消息之间添加短暂延迟
                                    if i < len(combined_messages) - 1:
                                        time.sleep(0.5)
                            if combined_any_nonempty_sent and license_code_reply:
                                self._schedule_no_reply_followup_after_bot_reply(
                                    guid=guid,
                                    license_code=license_code_reply,
                                    chat_id=str(group_id),
                                    chat_name=followup_chat_name,
                                    user_id=sender_id,
                                    user_name=sender_name,
                                    config_id=followup_config_id,
                                    chat_type=followup_chat_type,
                                )
                        else:
                            logger.error(f"组合消息格式错误: {reply_content}")
                    except json.JSONDecodeError as e:
                        logger.error(f"解析组合消息JSON失败: {e}, 内容: {reply_content}")
                    except Exception as e:
                        logger.error(f"发送组合消息失败: {e}", exc_info=True)
                elif reply_type == "action":
                    # 处理Python代码执行
                    try:
                        from core.tool_execution_manager import get_tool_execution_service
                        from schemas.tool_calling import ToolCall, ToolExecutionRequest, ToolType
                        
                        # 创建上下文信息
                        context_info = {
                            "user_id": sender_id,
                            "group_id": group_id,
                            "group_name": getattr(group_config, "group_name", ""),
                            "message_content": message_content,
                            "keyword": reply_result.get("metadata", {}).get("keyword", ""),
                            "message_timestamp": datetime.now().isoformat(),
                            "sender_id": sender_id,
                            "sender_name": sender_name,
                            "is_private": is_private
                        }
                        
                        # 创建工具调用请求
                        tool_call = ToolCall(
                            tool_name="python_code_executor",
                            tool_type=ToolType.SYSTEM_ACTION,
                            parameters={
                                "code": reply_content,
                                "context": context_info
                            }
                        )
                        
                        tool_request = ToolExecutionRequest(
                            tool_calls=[tool_call],
                            group_id=group_config.group_id,
                            group_name=group_config.group_name,
                            config_id=group_config.config_id,  # 传递 config_id
                            parallel_execution=False
                        )
                        
                        # 执行Python代码（需要在事件循环中运行）
                        async def run_tool_execution():
                            tool_service = get_tool_execution_service()
                            return await tool_service.execute_tools(tool_request)
                        
                        try:
                            try:
                                loop = asyncio.get_event_loop()
                                if loop.is_running():
                                    import concurrent.futures
                                    with concurrent.futures.ThreadPoolExecutor() as executor:
                                        future = executor.submit(lambda: asyncio.run(run_tool_execution()))
                                        execution_result = future.result(timeout=60)
                                else:
                                    execution_result = loop.run_until_complete(run_tool_execution())
                            except RuntimeError:
                                execution_result = asyncio.run(run_tool_execution())
                        except Exception as e:
                            logger.error(f"执行Python代码失败: {e}", exc_info=True)
                            # 发送错误消息
                            self._send_reply_message_by_type(
                                guid=guid,
                                to_id=group_id,
                                msg_type="text",
                                content=f"代码执行失败: {str(e)}",
                                msg_data={},
                                instance=instance
                            )
                            return
                        
                        if execution_result.success and execution_result.results:
                            result_data = execution_result.results[0].result_data
                            
                            if result_data.get("success", False):
                                # 代码执行成功，发送执行结果
                                nested_result = result_data.get("result", {})
                                output = nested_result.get("stdout", "")
                                if output.strip():
                                    self._send_reply_message_by_type(
                                        guid=guid,
                                        to_id=group_id,
                                        msg_type="text",
                                        content=f"{output}",
                                        msg_data={},
                                        instance=instance
                                    )
                                    logger.info(f"Python代码执行结果发送成功: group_id={group_id}")
                                    if license_code_reply:
                                        self._schedule_no_reply_followup_after_bot_reply(
                                            guid=guid,
                                            license_code=license_code_reply,
                                            chat_id=str(group_id),
                                            chat_name=followup_chat_name,
                                            user_id=sender_id,
                                            user_name=sender_name,
                                            config_id=followup_config_id,
                                            chat_type=followup_chat_type,
                                        )
                                else:
                                    logger.info(f"Python代码执行成功但无输出: group_id={group_id}")
                            else:
                                # 代码执行失败
                                error_msg = result_data.get("error", "未知错误")
                                logger.warning(f"Python代码执行失败: {error_msg}")
                        else:
                            logger.error(f"Python代码执行服务调用失败: {execution_result.errors if hasattr(execution_result, 'errors') else '未知错误'}")
                            
                    except Exception as e:
                        logger.error(f"执行Python代码失败: {e}", exc_info=True)
                        # 发送错误消息
                        try:
                            self._send_reply_message_by_type(
                                guid=guid,
                                to_id=group_id,
                                msg_type="text",
                                content=f"代码执行失败: {str(e)}",
                                msg_data={},
                                instance=instance
                            )
                        except Exception as send_error:
                            logger.error(f"发送错误消息失败: {send_error}")
                else:
                    # 处理普通消息（含 text/image/video/file）：按回复类型发送
                    reply_type_val = reply_result.get("reply_type", "text")
                    msg_type = getattr(reply_type_val, "value", reply_type_val) if reply_type_val else "text"
                    if isinstance(msg_type, str):
                        msg_type = msg_type.strip().lower() if msg_type else "text"
                    else:
                        msg_type = "text"
                    if msg_type not in ("text", "image", "video", "file"):
                        msg_type = "text"
                    self._send_reply_message_by_type(
                        guid=guid,
                        to_id=group_id,
                        msg_type=msg_type,
                        content=reply_content,
                        msg_data=reply_result.get("msg_data") or {},
                        instance=instance
                    )
                    logger.info(f"智能回复发送成功: group_id={group_id}, 策略: {reply_result.get('metadata', {}).get('strategy', 'unknown')}, 类型: {msg_type}")
                    if (
                        license_code_reply
                        and msg_type == "text"
                        and isinstance(reply_content, str)
                        and reply_content.strip()
                    ):
                        self._schedule_no_reply_followup_after_bot_reply(
                            guid=guid,
                            license_code=license_code_reply,
                            chat_id=str(group_id),
                            chat_name=followup_chat_name,
                            user_id=sender_id,
                            user_name=sender_name,
                            config_id=followup_config_id,
                            chat_type=followup_chat_type,
                        )
            elif reply_result.get("async_llm_pending"):
                # 大模型回复：先加入缓冲，支持同人同聊天的多条消息合并
                self._add_to_llm_buffer(
                    guid=guid,
                    config=config,
                    group_config=group_config,
                    message_content=message_content,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    instance=instance,
                    is_private=is_private
                )
            else:
                logger.debug(f"智能回复未找到匹配内容: {reply_result.get('error', '未知原因')}")
                
        except Exception as e:
            logger.error(f"处理自动回复失败: {e}", exc_info=True)
    
    def _add_to_llm_buffer(
        self,
        guid: str,
        config: WeChatConfig,
        group_config: WeChatGroup,
        message_content: str,
        sender_id: str,
        sender_name: str,
        instance,
        is_private: bool = False
    ):
        """将需大模型回复的消息加入缓冲，支持同人同聊天的多条消息合并
        
        Args:
            guid: 实例GUID
            config: 微信配置对象
            group_config: 群组配置对象
            message_content: 消息内容
            sender_id: 发送者ID
            sender_name: 发送者名称
            instance: 实例对象
            is_private: 是否为私聊消息
        """
        group_id = group_config.group_id
        license_code = instance.license_code
        if not license_code:
            logger.warning(f"实例 {guid} 缺少授权码，无法启动后台大模型处理")
            return
        
        context_config = getattr(group_config, "context_config", None) or {}
        merge_delay = context_config.get("llm_message_merge_delay_seconds", 3)
        try:
            merge_delay = float(merge_delay)
        except (TypeError, ValueError):
            merge_delay = 3
        
        message_data = {
            "chat_id": group_id,
            "sender_id": sender_id,
            "sender_name": sender_name,
            "content": message_content,
            "config_id": config.id,
            "is_private": is_private
        }
        group_config_dict = self._group_to_dict(group_config, is_private=is_private)
        
        # 延迟为 0 时不缓冲，直接提交
        if merge_delay <= 0:
            logger.info(f"LLM 消息合并已关闭(延迟=0)，直接处理 - 聊天配置ID: {group_id}")
            self._llm_executor.submit(
                self._send_llm_reply_async,
                guid,
                message_data,
                group_config_dict,
                license_code
            )
            return
        
        buffer_key = (guid, group_id, str(sender_id))
        
        def _do_flush():
            self._flush_llm_buffer(guid, group_id, str(sender_id))
        
        with WeComThirdPartyCallbackService._llm_buffer_lock:
            if buffer_key in WeComThirdPartyCallbackService._llm_message_buffer:
                entry = WeComThirdPartyCallbackService._llm_message_buffer[buffer_key]
                entry["messages"].append(message_data)
                if entry.get("timer"):
                    try:
                        entry["timer"].cancel()
                    except Exception:
                        pass
                entry["timer"] = threading.Timer(merge_delay, _do_flush)
                entry["timer"].daemon = True
                entry["timer"].start()
                logger.info(f"LLM 消息已追加到缓冲，共 {len(entry['messages'])} 条 - 聊天配置ID: {group_id}, 发送者: {sender_name}")
            else:
                WeComThirdPartyCallbackService._llm_message_buffer[buffer_key] = {
                    "messages": [message_data],
                    "group_config_dict": group_config_dict,
                    "license_code": license_code,
                    "timer": None
                }
                entry = WeComThirdPartyCallbackService._llm_message_buffer[buffer_key]
                entry["timer"] = threading.Timer(merge_delay, _do_flush)
                entry["timer"].daemon = True
                entry["timer"].start()
                logger.info(f"LLM 消息已加入缓冲，等待 {merge_delay}s 合并 - 聊天配置ID: {group_id}, 发送者: {sender_name}")
    
    def _flush_llm_buffer(self, guid: str, chat_id: str, sender_id: str):
        """从缓冲中取出同人同聊天的消息，合并后提交给大模型处理"""
        with WeComThirdPartyCallbackService._llm_buffer_lock:
            buffer_key = (guid, chat_id, sender_id)
            if buffer_key not in WeComThirdPartyCallbackService._llm_message_buffer:
                return
            entry = WeComThirdPartyCallbackService._llm_message_buffer.pop(buffer_key)
            if entry.get("timer"):
                try:
                    entry["timer"].cancel()
                except Exception:
                    pass
                entry["timer"] = None
        
        messages = entry["messages"]
        if not messages:
            return
        
        logger.info(f"[_flush_llm_buffer] 合并 {len(messages)} 条消息，提交大模型处理 - 聊天配置ID: {chat_id}")
        
        # 在新线程中创建新的数据库会话，避免原请求会话已关闭
        def _run_batch():
            db = SessionLocal()
            try:
                svc = WeComThirdPartyCallbackService(db)
                svc._send_llm_reply_async_batch(
                    guid=guid,
                    messages_data=messages,
                    group_config=entry["group_config_dict"],
                    license_code=entry["license_code"]
                )
            finally:
                db.close()
        
        self._llm_executor.submit(_run_batch)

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
        """构建工具执行结果摘要，供二次 LLM 生成最终回复。"""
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

    @staticmethod
    def _build_followup_context_summary(tool_execution_request: Dict[str, Any]) -> str:
        """构建二次回复所需上下文摘要（群组信息、用户信息、最近聊天记录）。"""
        context = tool_execution_request.get("context") or {}
        group_info = context.get("group_info") or {}
        user_info = context.get("user_info") or {}
        chat_history = context.get("recent_chat_history") or []

        lines: List[str] = []
        lines.append("【对话上下文】")
        lines.append(
            f"聊天配置ID: {group_info.get('id', '')} | 群组/私聊名称: {group_info.get('name', '')} | 聊天类型: {group_info.get('chat_type', '')}"
        )
        lines.append(f"用户ID: {user_info.get('id', '')} | 用户名称: {user_info.get('name', '')}")
        if chat_history:
            lines.append("最近聊天记录（最多最近8条）：")
            for item in chat_history[-8:]:
                sender_name = item.get("sender_name", "")
                content = item.get("content", "")
                timestamp = item.get("timestamp", "")
                lines.append(f"- [{timestamp}] {sender_name}: {content}")
        else:
            lines.append("最近聊天记录: 无")
        return "\n".join(lines)

    def _generate_followup_reply_with_tool_result(
        self,
        intelligent_reply_service: Any,
        tool_execution_request: Dict[str, Any],
        tool_summary: str,
        log_prefix: str,
    ) -> Optional[str]:
        """基于工具结果做二次 LLM 生成。"""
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
            f"{self._build_followup_context_summary(tool_execution_request)}\n\n"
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
    
    def _send_llm_reply_async_batch(
        self,
        guid: str,
        messages_data: List[Dict[str, Any]],
        group_config: Dict[str, Any],
        license_code: str
    ):
        """批量处理大模型回复并发送消息（合并多条消息内容后一次性调用 LLM）"""
        if not messages_data:
            return
        
        first_msg = messages_data[0]
        group_id = first_msg.get("chat_id", "")
        
        group_lock = self._get_group_lock(group_id)
        logger.info(f"[_send_llm_reply_async_batch] 等待群组锁 - 聊天配置ID: {group_id}, 消息数: {len(messages_data)}")
        group_lock.acquire()
        
        try:
            logger.info(f"[_send_llm_reply_async_batch] 已获取群组锁，开始批量处理 - 聊天配置ID: {group_id}")
            intelligent_reply_service = self.intelligent_reply_service
            if intelligent_reply_service is None:
                logger.warning("智能回复服务未初始化，无法处理大模型回复")
                return
            
            processed_messages = [m.get("content", "") for m in messages_data]
            
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                llm_result = loop.run_until_complete(
                    intelligent_reply_service._llm_reply(
                        message=processed_messages,
                        group_config=group_config,
                        user_id=first_msg.get("sender_id", ""),
                        user_name=first_msg.get("sender_name", "")
                    )
                )
            finally:
                try:
                    loop.stop()
                except Exception:
                    pass
                if not loop.is_closed():
                    loop.close()
            
            logger.info(f"[_send_llm_reply_async_batch] 大模型批量处理完成 - 聊天配置ID: {group_id}")
            
            if llm_result.get("success"):
                reply_content = llm_result.get("content")
                tool_execution_request = llm_result.get("metadata", {}).get("tool_execution_request")
                requires_tool_result = bool(
                    llm_result.get("metadata", {}).get("requires_tool_result")
                    or (tool_execution_request or {}).get("requires_tool_result")
                )

                blocking_tool_response = None
                second_reply = None
                if requires_tool_result and tool_execution_request:
                    logger.info("[_send_llm_reply_async_batch] 触发双阶段流程，先执行工具后生成最终回复")
                    try:
                        blocking_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async_batch",
                        )
                        tool_summary = self._build_tool_result_summary(blocking_tool_response)
                        second_reply = self._generate_followup_reply_with_tool_result(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            tool_summary=tool_summary,
                            log_prefix="_send_llm_reply_async_batch",
                        )
                        if second_reply:
                            reply_content = second_reply
                    except Exception as e:
                        logger.error(f"[_send_llm_reply_async_batch] 双阶段流程执行异常，回退首轮回复: {e}", exc_info=True)

                reply_sent_batch = False
                followup_scheduled = False
                llm_reply_type = "text" if second_reply else llm_result.get("reply_type", "text")
                if reply_content or llm_reply_type == "combined":
                    reply_sent_batch = self._send_llm_reply_content(
                        guid=guid,
                        to_id=group_id,
                        content=reply_content,
                        reply_type=llm_reply_type,
                        license_code=license_code,
                    )
                if reply_sent_batch:
                    logger.info(f"后台大模型批量回复发送成功: group_id={group_id}")
                    if license_code:
                        self._schedule_no_reply_followup_after_bot_reply(
                            guid=guid,
                            license_code=license_code,
                            chat_id=group_id,
                            chat_name=group_config.get("group_name") or "",
                            user_id=first_msg.get("sender_id", ""),
                            user_name=first_msg.get("sender_name", ""),
                            config_id=group_config.get("config_id"),
                            chat_type=group_config.get("chat_type"),
                        )
                        cancel_no_reply_followup_after_blocking_tools_if_requested(
                            blocking_tool_response, group_id
                        )
                        followup_scheduled = True
                elif license_code and self._maybe_schedule_no_reply_followup_from_tool_response(
                    blocking_tool_response,
                    guid=guid,
                    license_code=license_code,
                    chat_id=group_id,
                    chat_name=group_config.get("group_name") or "",
                    user_id=first_msg.get("sender_id", ""),
                    user_name=first_msg.get("sender_name", ""),
                    config_id=group_config.get("config_id"),
                    chat_type=group_config.get("chat_type"),
                    group_id=(tool_execution_request or {}).get("group_id", ""),
                ):
                    followup_scheduled = True
                else:
                    logger.debug(f"后台大模型回复内容为空: group_id={group_id}")

                if tool_execution_request and not requires_tool_result:
                    if reply_sent_batch:
                        logger.info(
                            f"[_send_llm_reply_async_batch] 开始执行 {len(tool_execution_request.get('tool_calls', []))} 个非阻塞工具..."
                        )
                    else:
                        logger.info(
                            f"[_send_llm_reply_async_batch] 无首轮回复或未发送，仍执行 {len(tool_execution_request.get('tool_calls', []))} 个非阻塞工具"
                        )
                    try:
                        nb_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async_batch",
                        )
                        if not followup_scheduled:
                            self._maybe_schedule_no_reply_followup_from_tool_response(
                                nb_tool_response,
                                guid=guid,
                                license_code=license_code,
                                chat_id=group_id,
                                chat_name=group_config.get("group_name") or "",
                                user_id=first_msg.get("sender_id", ""),
                                user_name=first_msg.get("sender_name", ""),
                                config_id=group_config.get("config_id"),
                                chat_type=group_config.get("chat_type"),
                                group_id=tool_execution_request.get("group_id", ""),
                            )
                    except Exception as e:
                        logger.error(f"[_send_llm_reply_async_batch] 工具执行异常: {e}", exc_info=True)
            else:
                logger.warning(f"后台大模型批量回复失败: {llm_result.get('error', '未知错误')}")
        except Exception as e:
            logger.error(f"[_send_llm_reply_async_batch] 后台大模型处理失败: {e}", exc_info=True)
        finally:
            group_lock.release()
            logger.info(f"[_send_llm_reply_async_batch] 已释放群组锁 - 聊天配置ID: {group_id}")
    
    def _send_llm_reply_content(
        self,
        guid: str,
        to_id: str,
        content: Optional[str],
        reply_type: Any,
        license_code: Optional[str] = None,
        instance=None,
    ) -> bool:
        """发送 LLM 回复；combined 时按段逐条发送。返回是否至少发出一条非空消息。"""
        from utils.reply_content_normalize import iter_combined_messages

        rt = reply_type
        if hasattr(rt, "value"):
            rt = rt.value
        rt = (str(rt) if rt else "text").strip().lower()

        if rt == "combined" and content:
            combined_messages = iter_combined_messages(content)
            if not combined_messages:
                logger.warning(f"组合消息解析为空，跳过发送: to_id={to_id}")
                return False
            any_sent = False
            for i, msg_data in enumerate(combined_messages):
                segment = (msg_data.get("content") or "").strip()
                if not segment:
                    continue
                msg_type = msg_data.get("type", "text")
                if isinstance(msg_type, str):
                    msg_type = msg_type.strip().lower() or "text"
                else:
                    msg_type = "text"
                if msg_type not in ("text", "image", "video", "file"):
                    msg_type = "text"
                self._send_reply_message_by_type(
                    guid=guid,
                    to_id=to_id,
                    msg_type=msg_type,
                    content=segment,
                    msg_data=msg_data,
                    license_code=license_code,
                    instance=instance,
                )
                any_sent = True
                logger.info(f"组合消息 {i + 1} 发送成功: to_id={to_id}, type={msg_type}")
                if i < len(combined_messages) - 1:
                    time.sleep(0.5)
            return any_sent

        if content and str(content).strip():
            self._send_reply_message_by_type(
                guid=guid,
                to_id=to_id,
                msg_type="text",
                content=content,
                msg_data={},
                license_code=license_code,
                instance=instance,
            )
            return True
        return False

    def _send_reply_message_by_type(
        self,
        guid: str,
        to_id: str,
        msg_type: str,
        content: str,
        msg_data: Dict[str, Any],
        license_code: Optional[str] = None,
        instance = None
    ):
        """
        根据消息类型发送回复消息
        
        Args:
            guid: 实例GUID
            to_id: 接收者ID（群ID或用户ID）
            msg_type: 消息类型（text/image/video/file）
            content: 消息内容（文本内容或文件路径）
            msg_data: 消息数据字典（包含文件相关参数）
            license_code: 授权码（优先使用，避免在后台线程中访问分离的instance对象）
            instance: 实例对象（可选，如果license_code未提供则从instance获取）
        """
        try:
            # 获取授权码（优先使用传入的license_code，避免在后台线程中访问分离的instance对象）
            if license_code is None:
                if instance is None:
                    logger.error(f"缺少授权码和实例对象，无法发送消息: guid={guid}")
                    return
                license_code = instance.license_code
                if not license_code:
                    logger.warning(f"实例 {guid} 缺少授权码，无法发送消息")
                    return
            
            if msg_type == "text":
                # 发送文本消息
                result = self.wecom_service.send_text_message(
                    guid=guid,
                    content=content,
                    to_id=to_id,
                    license_code=license_code
                )
                logger.info(f"文本消息发送成功: guid={guid}, to_id={to_id}")
            elif msg_type == "image":
                # 发送图片消息
                file_id = msg_data.get("file_id", "")
                file_md5 = msg_data.get("file_md5", "")
                file_size = msg_data.get("file_size", 0)
                filename = msg_data.get("filename", "image.jpg")
                file_aes_key = msg_data.get("file_aes_key")
                
                # 如果没有file_id，说明需要从content中获取文件路径并上传
                if not file_id:
                    file_path = content.strip()
                    if not file_path:
                        logger.error(f"图片消息缺少文件路径: content={content}")
                        return
                    
                    try:
                        result = self.wecom_service.send_image_message_by_file_name(
                            guid=guid,
                            filename_or_path=file_path,
                            to_id=to_id,
                            license_code=license_code
                        )
                        logger.info(f"图片消息发送成功: guid={guid}, to_id={to_id}, file_path={file_path}")
                    except FileNotFoundError as e:
                        logger.error(f"图片文件不存在: {file_path}, error={e}")
                        return
                    except Exception as e:
                        logger.error(f"上传图片文件失败: file_path={file_path}, error={e}", exc_info=True)
                        return
                else:
                    if not file_md5:
                        logger.error(f"图片消息缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                        return
                    
                    result = self.wecom_service.send_image_message(
                        guid=guid,
                        file_id=file_id,
                        file_md5=file_md5,
                        file_size=file_size,
                        filename=filename,
                        to_id=to_id,
                        license_code=license_code,
                        file_aes_key=file_aes_key
                    )
                    logger.info(f"图片消息发送成功: guid={guid}, to_id={to_id}, filename={filename}")
            elif msg_type == "video":
                # 发送视频消息
                file_id = msg_data.get("file_id", "")
                file_md5 = msg_data.get("file_md5", "")
                file_size = msg_data.get("file_size", 0)
                filename = msg_data.get("filename", "video.mp4")
                cover_image_size = msg_data.get("cover_image_size", 0)
                duration = msg_data.get("duration", 0)
                file_aes_key = msg_data.get("file_aes_key")
                preview_img_url = msg_data.get("preview_img_url")
                
                # 如果没有file_id，说明需要从content中获取文件路径并上传
                if not file_id:
                    file_path = content.strip()
                    if not file_path:
                        logger.error(f"视频消息缺少文件路径: content={content}")
                        return
                    
                    try:
                        # 上传文件到CDN (fileType=4: mp4视频)
                        upload_result = self.wecom_service.upload_file_to_cdn(
                            guid=guid,
                            file_path=file_path,
                            file_type=4,
                            license_code=license_code
                        )
                        
                        # 从上传结果中提取参数
                        file_id = upload_result.get("fileId", "")
                        file_md5 = upload_result.get("fileMd5", "")
                        file_size = upload_result.get("fileSize", 0)
                        filename = upload_result.get("filename", filename)
                        file_aes_key = upload_result.get("fileAesKey")
                        
                        if not file_id or not file_md5:
                            logger.error(f"文件上传后缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                            return
                        
                        logger.info(f"视频文件上传成功: file_path={file_path}, file_id={file_id}")
                    except FileNotFoundError as e:
                        logger.error(f"视频文件不存在: {file_path}, error={e}")
                        return
                    except Exception as e:
                        logger.error(f"上传视频文件失败: file_path={file_path}, error={e}", exc_info=True)
                        return
                elif not file_md5:
                    logger.error(f"视频消息缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                    return
                
                result = self.wecom_service.send_video_message(
                    guid=guid,
                    file_id=file_id,
                    file_md5=file_md5,
                    file_size=file_size,
                    filename=filename,
                    cover_image_size=cover_image_size,
                    duration=duration,
                    to_id=to_id,
                    license_code=license_code,
                    file_aes_key=file_aes_key,
                    preview_img_url=preview_img_url
                )
                logger.info(f"视频消息发送成功: guid={guid}, to_id={to_id}, filename={filename}")
            elif msg_type == "file":
                # 发送文件消息
                file_id = msg_data.get("file_id", "")
                file_md5 = msg_data.get("file_md5", "")
                file_size = msg_data.get("file_size", 0)
                filename = msg_data.get("filename", "file")
                file_aes_key = msg_data.get("file_aes_key")
                
                # 如果没有file_id，说明需要从content中获取文件路径并上传
                if not file_id:
                    file_path = content.strip()
                    if not file_path:
                        logger.error(f"文件消息缺少文件路径: content={content}")
                        return
                    
                    try:
                        # 上传文件到CDN (fileType=5: 文件，包括语音amr文件)
                        upload_result = self.wecom_service.upload_file_to_cdn(
                            guid=guid,
                            file_path=file_path,
                            file_type=5,
                            license_code=license_code
                        )
                        
                        # 从上传结果中提取参数
                        file_id = upload_result.get("fileId", "")
                        file_md5 = upload_result.get("fileMd5", "")
                        file_size = upload_result.get("fileSize", 0)
                        filename = upload_result.get("filename", filename)
                        file_aes_key = upload_result.get("fileAesKey")
                        
                        if not file_id or not file_md5:
                            logger.error(f"文件上传后缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                            return
                        
                        logger.info(f"文件上传成功: file_path={file_path}, file_id={file_id}")
                    except FileNotFoundError as e:
                        logger.error(f"文件不存在: {file_path}, error={e}")
                        return
                    except Exception as e:
                        logger.error(f"上传文件失败: file_path={file_path}, error={e}", exc_info=True)
                        return
                elif not file_md5:
                    logger.error(f"文件消息缺少必要参数: file_id={file_id}, file_md5={file_md5}")
                    return
                
                result = self.wecom_service.send_file_message(
                    guid=guid,
                    file_id=file_id,
                    file_size=file_size,
                    file_md5=file_md5,
                    filename=filename,
                    to_id=to_id,
                    license_code=license_code,
                    file_aes_key=file_aes_key
                )
                logger.info(f"文件消息发送成功: guid={guid}, to_id={to_id}, filename={filename}")
            else:
                logger.warning(f"不支持的消息类型: {msg_type}，尝试作为文本消息发送")
                # 不支持的类型，尝试作为文本发送
                result = self.wecom_service.send_text_message(
                    guid=guid,
                    content=content or f"[不支持的消息类型: {msg_type}]",
                    to_id=to_id,
                    license_code=license_code
                )
            
        except Exception as e:
            logger.error(f"发送回复消息失败: msg_type={msg_type}, error={e}", exc_info=True)
    
    def _send_llm_reply_async(
        self,
        guid: str,
        message_data: Dict[str, Any],
        group_config: Dict[str, Any],
        license_code: str
    ):
        """在后台线程中处理大模型回复并发送消息
        
        注意：此方法会获取群组锁，确保同一群组的消息按顺序处理，
        避免并发处理导致聊天记录不完整的问题。
        
        Args:
            guid: 实例GUID
            message_data: 消息数据字典
            group_config: 群组配置
            license_code: 授权码（在主线程中获取，避免DetachedInstanceError）
        """
        group_id = message_data.get("chat_id", "")
        
        # 获取群组锁，确保同一群组的消息按顺序处理
        group_lock = self._get_group_lock(group_id)
        
        logger.info(f"[_send_llm_reply_async] 等待群组锁 - 聊天配置ID: {group_id}")
        
        # 获取锁（阻塞直到获取到锁）
        group_lock.acquire()
        try:
            logger.info(f"[_send_llm_reply_async] 已获取群组锁，开始处理 - 聊天配置ID: {group_id}")
            
            intelligent_reply_service = self.intelligent_reply_service
            
            # 检查智能回复服务是否可用
            if intelligent_reply_service is None:
                logger.warning("智能回复服务未初始化，无法处理大模型回复")
                return  # 这里return会在finally块中释放锁
            
            # 在后台线程中统一创建事件循环并执行一次调用
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                processed_message = message_data.get("content", "")
                llm_result = loop.run_until_complete(
                    intelligent_reply_service._llm_reply(
                        message=processed_message,
                        group_config=group_config,
                        user_id=message_data.get("sender_id", ""),
                        user_name=message_data.get("sender_name", "")
                    )
                )
            finally:
                try:
                    loop.stop()
                except Exception:
                    pass
                if not loop.is_closed():
                    loop.close()
            
            logger.info(f"[_send_llm_reply_async] 大模型处理完成，准备释放锁 - 聊天配置ID: {group_id}")
            
            if llm_result.get("success"):
                reply_content = llm_result.get("content")
                tool_execution_request = llm_result.get("metadata", {}).get("tool_execution_request")
                requires_tool_result = bool(
                    llm_result.get("metadata", {}).get("requires_tool_result")
                    or (tool_execution_request or {}).get("requires_tool_result")
                )
                blocking_tool_response = None
                second_reply = None
                if requires_tool_result and tool_execution_request:
                    logger.info("[_send_llm_reply_async] 触发双阶段流程，先执行工具后生成最终回复")
                    try:
                        blocking_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async",
                        )
                        tool_summary = self._build_tool_result_summary(blocking_tool_response)
                        second_reply = self._generate_followup_reply_with_tool_result(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            tool_summary=tool_summary,
                            log_prefix="_send_llm_reply_async",
                        )
                        if second_reply:
                            reply_content = second_reply
                    except Exception as e:
                        logger.error(f"[_send_llm_reply_async] 双阶段流程执行异常，回退首轮回复: {e}", exc_info=True)

                reply_sent_wc = False
                followup_scheduled = False
                llm_reply_type = "text" if second_reply else llm_result.get("reply_type", "text")
                if reply_content or llm_reply_type == "combined":
                    reply_sent_wc = self._send_llm_reply_content(
                        guid=guid,
                        to_id=group_id,
                        content=reply_content,
                        reply_type=llm_reply_type,
                        license_code=license_code,
                    )
                if reply_sent_wc:
                    logger.info(f"后台大模型回复发送成功: group_id={group_id}, 策略: {llm_result.get('metadata', {}).get('strategy', 'unknown')}")
                    if license_code:
                        self._schedule_no_reply_followup_after_bot_reply(
                            guid=guid,
                            license_code=license_code,
                            chat_id=group_id,
                            chat_name=group_config.get("group_name") or "",
                            user_id=message_data.get("sender_id", ""),
                            user_name=message_data.get("sender_name", ""),
                            config_id=group_config.get("config_id"),
                            chat_type=group_config.get("chat_type"),
                        )
                        cancel_no_reply_followup_after_blocking_tools_if_requested(
                            blocking_tool_response, group_id
                        )
                        followup_scheduled = True
                elif not reply_content and llm_reply_type != "combined":
                    logger.debug(f"后台大模型回复内容为空: group_id={group_id}")

                if not followup_scheduled and license_code:
                    if self._maybe_schedule_no_reply_followup_from_tool_response(
                        blocking_tool_response,
                        guid=guid,
                        license_code=license_code,
                        chat_id=group_id,
                        chat_name=group_config.get("group_name") or "",
                        user_id=message_data.get("sender_id", ""),
                        user_name=message_data.get("sender_name", ""),
                        config_id=group_config.get("config_id"),
                        chat_type=group_config.get("chat_type"),
                        group_id=(tool_execution_request or {}).get("group_id", ""),
                    ):
                        followup_scheduled = True

                if tool_execution_request and not requires_tool_result:
                    n_nb = len(tool_execution_request.get("tool_calls", []))
                    if reply_sent_wc:
                        logger.info(f"[_send_llm_reply_async] 开始执行 {n_nb} 个非阻塞工具...")
                    else:
                        logger.info(
                            f"[_send_llm_reply_async] 无有效首轮回复或未发送，仍执行 {n_nb} 个非阻塞工具"
                        )
                    try:
                        nb_tool_response = self._execute_tool_request(
                            intelligent_reply_service=intelligent_reply_service,
                            tool_execution_request=tool_execution_request,
                            log_prefix="_send_llm_reply_async",
                        )
                        if not followup_scheduled:
                            self._maybe_schedule_no_reply_followup_from_tool_response(
                                nb_tool_response,
                                guid=guid,
                                license_code=license_code,
                                chat_id=group_id,
                                chat_name=group_config.get("group_name") or "",
                                user_id=message_data.get("sender_id", ""),
                                user_name=message_data.get("sender_name", ""),
                                config_id=group_config.get("config_id"),
                                chat_type=group_config.get("chat_type"),
                                group_id=tool_execution_request.get("group_id", ""),
                            )
                    except Exception as e:
                        logger.error(f"[_send_llm_reply_async] 工具执行异常: {e}", exc_info=True)
            else:
                logger.warning(f"后台大模型回复失败: {llm_result.get('error', '未知错误')}")
                
        except Exception as e:
            logger.error(f"[_send_llm_reply_async] 后台大模型处理失败: {e}", exc_info=True)
        finally:
            # 释放群组锁，允许下一个消息处理
            group_lock.release()
            logger.info(f"[_send_llm_reply_async] 已释放群组锁 - 聊天配置ID: {group_id}")
    
    def _decode_member_list(self, base64_member_list: str) -> List[str]:
        """
        解码 base64 编码的成员列表
        
        Args:
            base64_member_list: base64 编码的成员列表字符串
        
        Returns:
            解码后的成员列表（可能是分号分隔的字符串，需要进一步解析）
        """
        try:
            if not base64_member_list:
                return []
            
            # 解码 base64
            decoded_bytes = base64.b64decode(base64_member_list)
            decoded_str = decoded_bytes.decode('utf-8')
            
            # 解析成员列表（可能是分号分隔的字符串）
            # 例如: "userId1;userId2;userId3"
            member_list = [m.strip() for m in decoded_str.split(';') if m.strip()]
            
            logger.debug(f"解码成员列表成功: base64_length={len(base64_member_list)}, member_count={len(member_list)}")
            return member_list
            
        except Exception as e:
            logger.error(f"解码成员列表失败: base64_member_list={base64_member_list}, error={e}", exc_info=True)
            return []
    
    def _handle_group_creation_notification(self, guid: str, data: Dict[str, Any]):
        """
        处理群新增通知（msgType=1006）
        
        Args:
            guid: 实例设备ID
            data: 回调数据
        """
        try:
            logger.info(f"=== 开始处理群新增通知 - guid: {guid} ===")
            
            # 从回调数据中提取信息
            user_id = data.get('userId')  # 创建群的用户ID
            from_room_id = data.get('fromRoomId', 0)  # 聊天配置ID
            msg_data = data.get('msgData', {})
            changed_member_list_base64 = msg_data.get('changedMemberList', '')
            
            logger.info(
                f"群新增通知详情 - "
                f"guid: {guid}, "
                f"userId: {user_id}, "
                f"fromRoomId: {from_room_id}, "
                f"changedMemberList_base64_length: {len(changed_member_list_base64) if changed_member_list_base64 else 0}"
            )
            
            if not user_id or not from_room_id:
                logger.warning(f"群新增通知缺少必要信息: guid={guid}, userId={user_id}, fromRoomId={from_room_id}")
                return
            
            # 解码成员列表
            callback_member_list = self._decode_member_list(changed_member_list_base64)
            if not callback_member_list:
                logger.warning(f"群新增通知成员列表为空: guid={guid}, fromRoomId={from_room_id}")
                return
            
            logger.info(
                f"群新增通知成员列表解码成功: guid={guid}, "
                f"fromRoomId={from_room_id}, member_count={len(callback_member_list)}"
            )
            
            # 在 FriendAutoReplyService 中查找匹配的 pending 请求
            pending_request = self.friend_auto_reply_service._find_pending_group_creation(
                guid=guid,
                user_id=str(user_id),
                callback_member_list=callback_member_list
            )
            
            if not pending_request:
                logger.debug(
                    f"未找到匹配的待处理群创建请求: guid={guid}, "
                    f"userId={user_id}, fromRoomId={from_room_id}"
                )
                return
            
            # 找到匹配的请求，执行后续操作
            request_id = pending_request.get('request_id')
            group_name = pending_request.get('group_name')
            group_config = pending_request.get('group_config')
            license_code = pending_request.get('license_code')
            new_friend_name = pending_request.get('new_friend_name')
            
            logger.info(
                f"找到匹配的待处理群创建请求，开始执行后续操作: "
                f"request_id={request_id}, roomId={from_room_id}, group_name={group_name}"
            )
            
            # 获取实例信息
            instance = self.repo.get_by_guid(guid)
            if not instance:
                logger.warning(f"未找到实例: guid={guid}")
                return
            
            # 重命名群组
            try:
                time.sleep(2)  # 等待2秒，确保群组已创建完成
                self.wecom_service.modify_room_name(
                    guid=guid,
                    room_id=str(from_room_id),
                    name=group_name,
                    license_code=license_code
                )
                logger.info(
                    f"群组重命名成功: roomId={from_room_id}, groupName={group_name}"
                )
            except Exception as e:
                logger.warning(
                    f"群组重命名失败: roomId={from_room_id}, groupName={group_name}, error={e}"
                )
            
            # 发送群组欢迎消息
            try:
                time.sleep(2)  # 等待2秒
                self.friend_auto_reply_service.send_group_messages(
                    guid=guid,
                    room_id=str(from_room_id),
                    license_code=license_code,
                    group_config=group_config,
                    new_friend_name=new_friend_name
                )
                logger.info(
                    f"群组欢迎消息发送成功: roomId={from_room_id}, groupName={group_name}"
                )
            except Exception as e:
                logger.warning(
                    f"群组欢迎消息发送失败: roomId={from_room_id}, groupName={group_name}, error={e}",
                    exc_info=True
                )
            
            # 移除已处理的请求
            self.friend_auto_reply_service._remove_pending_group_creation(request_id)
            
            logger.info(
                f"群新增通知处理完成: request_id={request_id}, "
                f"roomId={from_room_id}, groupName={group_name}"
            )
            
        except Exception as e:
            logger.error(
                f"处理群新增通知失败: guid={guid}, error={e}",
                exc_info=True
            )


def get_shared_callback_service(db: Session) -> WeComThirdPartyCallbackService:
    """
    获取线程本地的回调服务实例（线程本地存储模式）
    
    每个线程拥有独立的服务实例和数据库会话，确保线程安全。
    类变量（如 _manual_takeover_status, _group_locks）仍然在所有实例间共享。
    自动检查并同步最新的 server_url。
    
    Args:
        db: 数据库会话（每个线程应该传入自己的会话）
    
    Returns:
        当前线程的服务实例
    """
    # 检查当前线程是否已有服务实例
    if not hasattr(_thread_local, 'callback_service'):
        # 为当前线程创建新的服务实例
        _thread_local.callback_service = WeComThirdPartyCallbackService(db)
        logger.debug(f"为线程 {threading.current_thread().name} 创建新的回调服务实例")
    else:
        # 如果已有实例，更新其数据库会话（确保使用当前线程的会话）
        service = _thread_local.callback_service
        service.db = db
        # 更新依赖服务的数据库会话
        service.repo = WeComThirdPartyInstanceRepository(db)
        service.config_manager = get_config_manager(db)
        service.intelligent_reply_service = IntelligentReplyService(db)
        
        # 检查并同步最新的 server_url（如果类变量中有更新的地址）
        current_server_url = service.wecom_service.server_url if hasattr(service.wecom_service, 'server_url') else ''
        with WeComThirdPartyCallbackService._server_url_lock:
            latest_server_url = WeComThirdPartyCallbackService._latest_server_url
        
        # 如果类变量中有更新的 server_url，使用它；否则使用当前的
        target_server_url = latest_server_url if latest_server_url is not None else current_server_url
        
        # 如果 server_url 有变化，更新服务
        if target_server_url != current_server_url:
            logger.debug(
                f"线程 {threading.current_thread().name} 同步 server_url: "
                f"{current_server_url} -> {target_server_url}"
            )
            service.wecom_service = WeComThirdPartyService(server_url=target_server_url, db=db)
        else:
            # 即使 server_url 没变化，也要更新 wecom_service 的数据库会话
            service.wecom_service = WeComThirdPartyService(server_url=current_server_url, db=db)
        
        service.friend_auto_reply_service = FriendAutoReplyService(db)
    
    return _thread_local.callback_service


def update_all_threads_server_url(server_url: str) -> None:
    """
    更新所有线程的 callback_service 的 server_url
    
    通过设置类变量，所有线程在下次调用 get_shared_callback_service 时会自动同步。
    已经在运行的线程会在下次获取服务实例时自动更新。
    
    Args:
        server_url: 新的服务器地址
    """
    with WeComThirdPartyCallbackService._server_url_lock:
        WeComThirdPartyCallbackService._latest_server_url = server_url
    logger.info(f"已设置全局 server_url，所有线程将在下次使用时自动同步: {server_url}")

