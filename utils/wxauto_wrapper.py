"""
wxauto封装工具类
"""
import json
import time
import threading
import os
from typing import Optional, List, Dict, Any, Callable, Union, Tuple, Set
from datetime import datetime, timezone
from pathlib import Path
import asyncio
from enum import Enum
import random

from config.logging import api_logger
from schemas.wechat import (
    MessageType, MessageDirection, ChatType, WeChatConnectionStatus,
    MessageCreate, MessageSend, MessageSendResult, WeChatStatus,
    GroupBase, GroupMember, GroupRole, GroupMemberRemove, GroupMemberRemoveResult
)
from utils.auto_add_friends_config_manager import (
    get_auto_add_friends_config_manager,
    HISTORY_BUCKET_IDENTIFIER,
)

try:
    from wxauto import WeChat as WxAuto
    from wxauto.msgs import FriendMessage
    from wxauto.param import WxResponse
    # 注意：wxauto可能没有GroupMessage，只有FriendMessage
    GroupMessage = FriendMessage  # 使用FriendMessage作为替代
    WXAUTO_AVAILABLE = True
except ImportError:
    WxAuto = None
    FriendMessage = None
    GroupMessage = None
    WxResponse = None
    WXAUTO_AVAILABLE = False
    api_logger.warning("wxauto库未安装，微信3.9.12功能将不可用")

# 添加wxauto4支持
try:
    from wxauto4 import WeChat as WxAuto4
    from wxauto4.msgs.base import Message as WxAuto4Message
    WXAUTO4_AVAILABLE = True
except ImportError:
    WxAuto4 = None
    WxAuto4Message = None
    WXAUTO4_AVAILABLE = False
    api_logger.warning("wxauto4库未安装，微信4.x功能将不可用")


class WeChatWrapper:
    """微信封装类"""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.wx = None
        self.status = WeChatConnectionStatus.DISCONNECTED
        self.current_user = None
        self.login_time = None
        self.last_heartbeat = None
        self.error_message = None
        
        # 微信配置ID，用于区分不同微信账号
        self.config_id: Optional[int] = None
        # 数据库中的 wxid，用于识别「自己发送」的消息（与昵称并列）
        self.bot_wxid: Optional[str] = None
        
        # 监听相关
        self._listeners = {}
        self._message_handlers = []
        self._running = False
        self._listen_thread = None
        self._wxauto_listeners = []  # 记录wxauto监听器列表
        self._listen_mode = None  # 当前监听模式: 'chat' | 'polling' | 'chat_and_polling'
        self._poll_stop_event = None
        self._listening_groups = set()  # 记录当前需要监听的群名称集合
        
        # 群组配置检查回调函数
        # 用于检查指定群组是否应该保存图片/文件
        # 参数: chat_id (str), config_id (Optional[int]) -> bool
        self._group_save_check_callback: Optional[Callable[[str, Optional[int]], bool]] = None
        # 用于检查指定群组是否应自动接收转账（context_config.auto_accept_transfer）
        self._should_auto_accept_transfer_callback: Optional[Callable[[str, Optional[int]], bool]] = None
        # 用于检查指定群组是否应自动抢红包（context_config.auto_grab_red_packet）
        self._should_auto_grab_red_packet_callback: Optional[Callable[[str, Optional[int]], bool]] = None
        
        # 初始化配置参数
        self._init_config_params()
        
        # 统计信息
        self.groups_count = 0
        self.friends_count = 0
        self.messages_sent = 0
        self.messages_received = 0
        
        # 版本信息
        self._wx_version = None
    
    def _init_config_params(self):
        """初始化配置参数（从self.config读取并设置）"""
        self.timeout = self.config.get('timeout', 30)
        self.retry_times = self.config.get('retry_times', 3)
        self.retry_delay = self.config.get('retry_delay', 1.0)
        self.auto_send_delay_min = self.config.get('auto_send_delay_min', 3.0)
        self.auto_send_delay_max = self.config.get('auto_send_delay_max', 10.0)
        self.save_images = self.config.get('save_images', False)
        self.save_files = self.config.get('save_files', False)
        self.extract_text_from_images = self.config.get('extract_text_from_images', False)
        self.image_save_path = Path(self.config.get('image_save_path', './uploads/images'))
        self.file_save_path = Path(self.config.get('file_save_path', './uploads/files'))
        self.new_messages_polling_interval = self.config.get('new_messages_polling_interval', 60)
        self.auto_accept_friend = self.config.get('auto_accept_friend', False)
        self.monitor_all_groups = self.config.get('monitor_all_groups', False)
        self.auto_accept_friend_set_remark = self.config.get('auto_accept_friend_set_remark', False)
        self.auto_accept_friend_remark_template = self.config.get(
            'auto_accept_friend_remark_template', '{用户名}-{日期}-{时间}'
        )
        self.auto_accept_friend_set_tags = self.config.get('auto_accept_friend_set_tags', False)
        self.auto_accept_friend_tags = self.config.get('auto_accept_friend_tags', '')
        self.auto_accept_friend_send_messages = self.config.get('auto_accept_friend_send_messages', False)
        self.auto_accept_friend_messages = self.config.get('auto_accept_friend_messages', []) or []
        
        # 创建保存目录
        self.image_save_path.mkdir(parents=True, exist_ok=True)
        self.file_save_path.mkdir(parents=True, exist_ok=True)
    
    def _update_config_params(self):
        """更新配置参数（从self.config重新读取）"""
        self._init_config_params()
    
    def update_config(self, config: Dict[str, Any]) -> None:
        """更新配置并重新初始化相关参数"""
        self.config.update(config)
        self._update_config_params()
        api_logger.info(f"配置已更新: 保存图片 {self.save_images} 保存文件 {self.save_files} 提取图片文字 {self.extract_text_from_images} 图片保存路径 {self.image_save_path} 文件保存路径 {self.file_save_path}")
    
    def set_group_save_check_callback(self, callback: Optional[Callable[[str, Optional[int]], bool]]) -> None:
        """设置群组保存检查回调函数
        
        Args:
            callback: 回调函数，接收 chat_id (str) 和 config_id (Optional[int]) 参数，返回 bool
                      True 表示应该保存，False 表示不应该保存
                      如果为 None，则不进行群组检查（保持原有行为）
        """
        self._group_save_check_callback = callback
        api_logger.info(f"群组保存检查回调函数已{'设置' if callback else '清除'}")
    
    def set_group_auto_accept_transfer_callback(self, callback: Optional[Callable[[str, Optional[int]], bool]]) -> None:
        """设置群组自动接收转账检查回调（从 context_config.auto_accept_transfer 读取）"""
        self._should_auto_accept_transfer_callback = callback
        api_logger.info(f"群组自动接收转账检查回调已{'设置' if callback else '清除'}")
    
    def _should_auto_accept_transfer_for_group(self, chat_id: str) -> bool:
        """检查指定群组是否应自动接收转账"""
        if self._should_auto_accept_transfer_callback is None:
            return False
        try:
            return self._should_auto_accept_transfer_callback(chat_id, self.config_id)
        except Exception as e:
            api_logger.error(f"检查群组 {chat_id} 自动接收转账配置时出错: {e}")
            return False

    def set_group_auto_grab_red_packet_callback(self, callback: Optional[Callable[[str, Optional[int]], bool]]) -> None:
        """设置群组自动抢红包检查回调（从 context_config.auto_grab_red_packet 读取）"""
        self._should_auto_grab_red_packet_callback = callback
        api_logger.info(f"群组自动抢红包检查回调已{'设置' if callback else '清除'}")

    def _should_auto_grab_red_packet_for_group(self, chat_id: str) -> bool:
        """检查指定群组是否应自动抢红包"""
        if self._should_auto_grab_red_packet_callback is None:
            return False
        try:
            return self._should_auto_grab_red_packet_callback(chat_id, self.config_id)
        except Exception as e:
            api_logger.error(f"检查群组 {chat_id} 自动抢红包配置时出错: {e}")
            return False
    
    def _should_save_for_group(self, chat_id: str) -> bool:
        """检查指定群组是否应该保存图片/文件
        
        Args:
            chat_id: 聊天配置ID或名称
            
        Returns:
            True 表示应该保存，False 表示不应该保存
        """
        # 如果没有设置回调函数，默认返回 True（保持原有行为）
        if self._group_save_check_callback is None:
            return True
        
        try:
            result = self._group_save_check_callback(chat_id, self.config_id)
            api_logger.debug(f"群组 {chat_id} 保存检查结果: {result}")
            return result
        except Exception as e:
            api_logger.error(f"检查群组 {chat_id} 保存配置时出错: {e}")
            # 出错时默认返回 True，避免影响正常流程
            return True
    
    def initialize(self) -> bool:
        """初始化微信连接 - 支持3.9.12和4.x版本"""
        if not WXAUTO_AVAILABLE and not WXAUTO4_AVAILABLE:
            self.error_message = "wxauto和wxauto4库都未安装"
            self.status = WeChatConnectionStatus.ERROR
            return False
        
        try:
            api_logger.info("开始初始化微信连接...")
            self.status = WeChatConnectionStatus.CONNECTING
            
            # 重新读取配置参数（因为config可能已经更新）
            self._update_config_params()
            
            # 先尝试wxauto (3.9.12版本)
            if WXAUTO_AVAILABLE:
                if self._try_initialize_wxauto():
                    return True
                else:
                    api_logger.warning("wxauto连接失败，尝试wxauto4...")
            
            # 如果wxauto失败，尝试wxauto4 (4.x版本)
            if WXAUTO4_AVAILABLE:
                if self._try_initialize_wxauto4():
                    return True
                else:
                    api_logger.error("wxauto4连接也失败")
            
            # 两个版本都失败
            self.status = WeChatConnectionStatus.ERROR
            self.error_message = self._get_initialization_error_message()
            return False
                
        except Exception as e:
            self.status = WeChatConnectionStatus.ERROR
            self.error_message = str(e)
            api_logger.error(f"初始化微信连接失败: {e}")
            return False
    
    def _try_initialize_wxauto(self) -> bool:
        """尝试初始化wxauto (3.9.12版本) - 只尝试一次"""
        try:
            api_logger.info("尝试初始化wxauto (微信3.9.12)...")
            self.wx = WxAuto()
            
            # 检查连接状态
            if self._check_connection():
                self.status = WeChatConnectionStatus.CONNECTED
                self.login_time = datetime.now(timezone.utc)
                self.last_heartbeat = datetime.now(timezone.utc)
                self.error_message = None
                self._update_basic_info()
                api_logger.info(f"微信3.9.12连接成功，当前用户: {self.current_user}")
                return True
            else:
                api_logger.warning("wxauto连接失败")
                return False
                
        except Exception as e:
            error_msg = str(e)
            api_logger.warning(f"wxauto初始化失败: {error_msg}")
            return False
    
    def _try_initialize_wxauto4(self) -> bool:
        """尝试初始化wxauto4 (4.x版本) - 只尝试一次"""
        try:
            api_logger.info("尝试初始化wxauto4 (微信4.x)...")
            self.wx = WxAuto4()
            
            # 检查连接状态
            if self._check_connection():
                self.status = WeChatConnectionStatus.CONNECTED
                self.login_time = datetime.now(timezone.utc)
                self.last_heartbeat = datetime.now(timezone.utc)
                self.error_message = None
                self._update_basic_info()
                api_logger.info(f"微信4.x连接成功，当前用户: {self.current_user}")
                return True
            else:
                api_logger.warning("wxauto4连接失败")
                return False
                
        except Exception as e:
            error_msg = str(e)
            api_logger.warning(f"wxauto4初始化失败: {error_msg}")
            return False
    
    def _is_wechat_updating(self) -> bool:
        """检查微信是否正在更新"""
        try:
            # 检查常见的微信更新路径
            update_paths = [
                r"C:\Users\{}\AppData\Roaming\Tencent\xwechat\update".format(os.getenv('USERNAME', '')),
                r"C:\Users\{}\AppData\Roaming\Tencent\WeChat\update".format(os.getenv('USERNAME', '')),
            ]
            
            for path in update_paths:
                if os.path.exists(path):
                    # 检查是否有下载中的文件
                    for root, dirs, files in os.walk(path):
                        for file in files:
                            if file.endswith('.zip') or file.endswith('.tmp'):
                                api_logger.info(f"检测到微信更新文件: {os.path.join(root, file)}")
                                return True
            return False
        except Exception:
            return False
    
    def _get_initialization_error_message(self) -> str:
        """获取初始化失败的错误消息和建议"""
        if self._is_wechat_updating():
            return ("微信正在更新中，请等待更新完成后再试。\n"
                   "建议：关闭微信，等待更新完成，然后重新启动微信。")
        
        # 检查微信进程是否运行
        try:
            import psutil
            wechat_processes = [p for p in psutil.process_iter(['name']) 
                              if 'wechat' in p.info['name'].lower() or 'xwechat' in p.info['name'].lower()]
            if not wechat_processes:
                return ("微信未启动，请先启动微信并登录。\n"
                       "建议：1. 启动微信 2. 登录微信 3. 重新尝试连接")
        except ImportError:
            pass
        
        return ("无法连接到微信，请确保：\n"
               "1. 微信已启动并登录\n"
               "2. 微信版本兼容（支持3.9.12或4.x版本）\n"
               "3. 没有其他程序占用微信资源\n"
               "4. 微信未在更新中")
    
    def _check_connection(self) -> bool:
        """检查连接状态 - 适配两个版本"""
        if not self.wx:
            return False
        
        try:
            # 检查是否有nickname属性（两个版本都有）
            if hasattr(self.wx, 'nickname') and self.wx.nickname:
                return True
            
            # 检查是否有core属性（wxauto4特有）
            if hasattr(self.wx, 'core') and self.wx.core:
                return True
                
            # 检查是否有其他标识连接成功的属性
            if hasattr(self.wx, 'current_user') and self.wx.current_user:
                return True
                
            # 尝试调用一个简单的方法来验证连接
            try:
                # wxauto4可能有不同的方法
                if self._is_wxauto4():
                    # wxauto4的检查方法
                    if hasattr(self.wx, 'nickname'):
                        return bool(self.wx.nickname)
                else:
                    # wxauto3的检查方法
                    if hasattr(self.wx, 'nickname'):
                        return bool(self.wx.nickname)
            except:
                pass
                
            return False
        except Exception as e:
            api_logger.error(f"检查微信连接失败: {e}")
            return False
    
    def _update_basic_info(self):
        """更新基本信息"""
        try:
            # 获取群聊列表
            groups = self.get_groups()
            self.groups_count = len(groups)
            
            # 获取好友列表
            friends = self.get_friends()
            self.friends_count = len(friends)
            
            # 更新当前用户
            if self.wx and hasattr(self.wx, 'nickname'):
                self.current_user = self.wx.nickname
            else:
                self.current_user = "微信用户"  # 备用方案
            
        except Exception as e:
            api_logger.error(f"更新基本信息失败: {e}")
    
    def _get_wx_version(self) -> str:
        """获取当前使用的微信版本"""
        if not self.wx:
            return "unknown"
        
        # 检查是否是wxauto4
        if hasattr(self.wx, '__class__') and 'wxauto4' in str(self.wx.__class__.__module__):
            return "4.x"
        else:
            return "3.9.12"

    def _is_wxauto4(self) -> bool:
        """检查是否使用wxauto4"""
        return self._get_wx_version() == "4.x"

    def _get_wx_main(self):
        """wxauto3: wx.core；wxauto4: wx._api (WeChatMainWnd)。"""
        if not self.wx:
            return None
        if self._is_wxauto4():
            return getattr(self.wx, "_api", None)
        return getattr(self.wx, "core", None)

    @staticmethod
    def _is_open_chat_detail_failure(result) -> bool:
        """_open_chat_more_info 失败时返回 wxauto3/4 的 WxResponse，成功为 ChatRoomDetailWnd 类对象。"""
        if hasattr(result, "get_group_members"):
            return False
        if getattr(result, "is_success", None) is False:
            return True
        try:
            status = result.get("status") if hasattr(result, "get") else None
            if status in ("失败", "错误"):
                return True
        except Exception:
            pass
        return True

    @staticmethod
    def _open_chat_detail_error_message(result, default: str = "未知错误") -> str:
        msg = getattr(result, "message", None)
        if msg:
            return str(msg)
        try:
            if hasattr(result, "get"):
                msg = result.get("message")
                if msg:
                    return str(msg)
        except Exception:
            pass
        return default

    def get_status(self) -> WeChatStatus:
        """获取微信状态"""
        return WeChatStatus(
            status=self.status,
            current_user=self.current_user,
            login_time=self.login_time,
            last_heartbeat=self.last_heartbeat,
            version=None,  # wxauto可能没有版本信息
            groups_count=self.groups_count,
            friends_count=self.friends_count,
            error_message=self.error_message
        )
    
    def reconnect(self) -> bool:
        """重新连接"""
        api_logger.info("尝试重新连接微信...")
        self.disconnect()
        time.sleep(2)
        return self.initialize()
    
    def disconnect(self):
        """断开连接"""
        try:
            if self._running:
                self.stop_listening()
            
            if self.wx:
                # wxauto可能没有显式的关闭方法
                self.wx = None
            
            self.status = WeChatConnectionStatus.DISCONNECTED
            self.current_user = None
            self.bot_wxid = None
            self.login_time = None
            self.last_heartbeat = None
            self.error_message = None
            
            api_logger.info("微信连接已断开")
            
        except Exception as e:
            api_logger.error(f"断开微信连接失败: {e}")
    
    def _normalize_wx_sender_for_self(
        self, sender_id: str, sender_name: str, msg: Any
    ) -> Tuple[str, str]:
        """将当前账号自己发出的消息统一为 sender_id/sender_name='self'。"""
        sid = (sender_id or "").strip()
        sname = (sender_name or "").strip()

        if getattr(msg, "direction", "") == "right":
            return "self", "self"

        if sid == "self" or sname == "self":
            return "self", "self"

        bw = (self.bot_wxid or "").strip()
        if bw and sid and sid == bw:
            return "self", "self"

        cu = (self.current_user or "").strip()
        if cu:
            if sname and sname == cu:
                return "self", "self"
            if sid and sid == cu:
                return "self", "self"

        return sid if sid else sender_id, sname if sname else sender_name
    
    # 消息发送相关
    
    def send_message(self, message: MessageSend) -> MessageSendResult:
        """发送消息"""
        if not self._check_ready():
            return MessageSendResult(
                success=False,
                error="微信未连接",
                timestamp=datetime.now(timezone.utc)
            )

        from core.license_guard import require_send_capability
        if not require_send_capability("wxauto.send_message"):
            return MessageSendResult(
                success=False,
                error="授权不可用",
                timestamp=datetime.now(timezone.utc)
            )
        
        # 使用 wx._lock 保护整个发送流程，确保与图片下载等UI操作串行执行
        # 这与 _convert_wxauto_message_to_internal 中使用的锁保持一致
        wx_lock = getattr(self.wx, "_lock", None) if hasattr(self, "wx") and self.wx else None
        
        if wx_lock is not None:
            # 检查锁的状态
            lock_acquired_by_current_thread = False
            if hasattr(wx_lock, '_is_owned'):
                lock_acquired_by_current_thread = wx_lock._is_owned()
            elif hasattr(wx_lock, '_owner'):
                lock_acquired_by_current_thread = wx_lock._owner == threading.get_ident()
            
            # 如果当前线程已经持有锁（例如在消息处理回调中触发发送消息），
            # 直接发送，不再获取锁（RLock 可以重入，但这里避免重复获取）
            if lock_acquired_by_current_thread:
                try:
                    return self._send_message_internal(message)
                except Exception as e:
                    api_logger.error(f"发送消息失败: {e}", exc_info=True)
                    return MessageSendResult(
                        success=False,
                        error=str(e),
                        timestamp=datetime.now(timezone.utc)
                    )
            
            # 有锁时，在锁保护下执行
            try:
                with wx_lock:
                    return self._send_message_internal(message)
            except Exception as e:
                api_logger.error(f"发送消息失败: {e}", exc_info=True)
                return MessageSendResult(
                    success=False,
                    error=str(e),
                    timestamp=datetime.now(timezone.utc)
                )
        else:
            # 无锁时，直接执行（向后兼容）
            return self._send_message_internal(message)
    
    def _send_message_internal(self, message: MessageSend) -> MessageSendResult:
        """发送消息的内部实现（在锁保护下调用）"""
        try:
            success = False
            message_id = None
            
            if message.message_type == MessageType.TEXT:
                success = self._send_text_message(message)
            elif message.message_type == MessageType.IMAGE:
                success = self._send_image_message(message)
            elif message.message_type == MessageType.FILE:
                success = self._send_file_message(message)
            elif message.message_type == MessageType.VIDEO:
                success = self._send_file_message(message)
            else:
                return MessageSendResult(
                    success=False,
                    error=f"不支持的消息类型: {message.message_type}",
                    timestamp=datetime.now(timezone.utc)
                )
            
            if success:
                self.messages_sent += 1
                message_id = f"msg_{int(time.time() * 1000)}"
            
            return MessageSendResult(
                success=success,
                message_id=message_id,
                error=None if success else "发送失败",
                timestamp=datetime.now(timezone.utc)
            )
            
        except Exception as e:
            api_logger.error(f"发送消息内部处理失败: {e}")
            # 便于外部 API 和队列记录失败原因（如：群名未完全匹配）
            err_msg = str(e)
            return MessageSendResult(
                success=False,
                error=err_msg,
                timestamp=datetime.now(timezone.utc)
            )
    
    def _send_text_message(self, message: MessageSend) -> bool:
        """发送文本消息 - 适配两个版本"""
        try:
            # 构建消息内容
            content = message.content
            
            # 处理@用户
            if message.at_users:
                at_text = " ".join([f"@{user}" for user in message.at_users])
                content = f"{at_text} {content}"
            
            # 计算延时时间（从配置中读取，如果不存在则使用默认值）
            delay = None
            try:
                delay_min = self.config.get('auto_send_delay_min', self.auto_send_delay_min)
                delay_max = self.config.get('auto_send_delay_max', self.auto_send_delay_max)
                if delay_min is not None and delay_max is not None and delay_min >= 0 and delay_max >= 0:
                    # 确保最小值不大于最大值
                    if delay_min > delay_max:
                        delay_min, delay_max = delay_max, delay_min
                    # 如果最小值和最大值都是0，则不延时
                    if delay_min == 0 and delay_max == 0:
                        delay = None
                    else:
                        # 生成随机延时
                        delay = random.uniform(delay_min, delay_max)
                        api_logger.debug(f"计算发送消息延时: {delay:.2f}秒 (范围: {delay_min:.2f}-{delay_max:.2f}秒)")
            except Exception as e:
                api_logger.warning(f"计算发送消息延时失败，将跳过延时: {e}")
                delay = None
            
            # 发送消息 - 两个版本的API均支持delay参数；exact=True 仅完全匹配群名/好友名才发送
            result = self.wx.SendMsg(content, message.chat_id, exact=True, delay=delay)
            return result is not None
            
        except AttributeError as e:
            # 精确匹配失败时 wx 层 _get_chatbox 返回 None，导致 None.send_msg 抛出 AttributeError
            if "'NoneType'" in str(e) or "send_msg" in str(e):
                api_logger.warning(f"群名或好友名未完全匹配，未发送: chat_id={message.chat_id}")
                raise ValueError("群名或好友名未完全匹配，未发送") from e
            raise
        except Exception as e:
            api_logger.error(f"发送文本消息失败: {e}")
            return False
    
    def _send_image_message(self, message: MessageSend) -> bool:
        """发送图片消息 - 适配两个版本"""
        try:
            # content应该是图片路径
            image_path = message.content
            # 处理相对路径：相对路径基于 uploads 目录
            if not os.path.exists(image_path) and not os.path.isabs(image_path):
                image_path = os.path.join("uploads", image_path)
            if not os.path.exists(image_path):
                api_logger.error(f"图片文件不存在: {image_path}")
                return False
            
            # 发送图片 - 两个版本的API基本相同；exact=True 仅完全匹配群名/好友名才发送
            result = self.wx.SendFiles(image_path, message.chat_id, exact=True)
            if result is None:
                return False
            if isinstance(result, bool):
                return result
            if hasattr(result, "is_success"):
                return bool(getattr(result, "is_success"))
            if isinstance(result, dict) and "status" in result:
                return result.get("status") == "成功"
            return True
            
        except AttributeError as e:
            if "'NoneType'" in str(e) or "send_file" in str(e):
                api_logger.warning(f"群名或好友名未完全匹配，未发送图片: chat_id={message.chat_id}")
                raise ValueError("群名或好友名未完全匹配，未发送") from e
            raise
        except Exception as e:
            api_logger.error(f"发送图片消息失败: {e}")
            return False
    
    def _send_file_message(self, message: MessageSend) -> bool:
        """发送文件消息 - 适配两个版本"""
        try:
            # content应该是文件路径
            file_path = message.content
            # 处理相对路径：相对路径基于 uploads 目录
            if not os.path.exists(file_path) and not os.path.isabs(file_path):
                file_path = os.path.join("uploads", file_path)
            if not os.path.exists(file_path):
                api_logger.error(f"文件不存在: {file_path}")
                return False
            
            # 发送文件 - 两个版本的API基本相同；exact=True 仅完全匹配群名/好友名才发送
            result = self.wx.SendFiles(file_path, message.chat_id, exact=True)
            if result is None:
                return False
            if isinstance(result, bool):
                return result
            if hasattr(result, "is_success"):
                return bool(getattr(result, "is_success"))
            if isinstance(result, dict) and "status" in result:
                return result.get("status") == "成功"
            return True
            
        except AttributeError as e:
            if "'NoneType'" in str(e) or "send_file" in str(e):
                api_logger.warning(f"群名或好友名未完全匹配，未发送文件: chat_id={message.chat_id}")
                raise ValueError("群名或好友名未完全匹配，未发送") from e
            raise
        except Exception as e:
            api_logger.error(f"发送文件消息失败: {e}")
            return False
    
    def send_batch_messages(self, messages: List[MessageSend], delay: float = 1.0) -> List[MessageSendResult]:
        """批量发送消息"""
        results = []
        
        for i, message in enumerate(messages):
            result = self.send_message(message)
            results.append(result)
            
            # 延迟发送
            if i < len(messages) - 1:
                time.sleep(delay)
        
        return results

    def send_favorite_content(
        self, item_name: str, recipient: Optional[str] = None
    ) -> Dict[str, Any]:
        """从微信收藏发送指定条目到联系人（wxauto 3.9 / wxauto4 4.x）。"""
        if not self._check_ready():
            return {"success": False, "message": "微信未连接", "data": None}

        if not hasattr(self.wx, "SendFavoriteContent"):
            return {
                "success": False,
                "message": "当前微信客户端不支持发送收藏",
                "data": None,
            }

        wx_lock = getattr(self.wx, "_lock", None) if hasattr(self, "wx") and self.wx else None

        def _run() -> Dict[str, Any]:
            return self._send_favorite_content_internal(item_name, recipient)

        if wx_lock is not None:
            lock_acquired_by_current_thread = False
            if hasattr(wx_lock, "_is_owned"):
                lock_acquired_by_current_thread = wx_lock._is_owned()
            elif hasattr(wx_lock, "_owner"):
                lock_acquired_by_current_thread = wx_lock._owner == threading.get_ident()

            try:
                if lock_acquired_by_current_thread:
                    return _run()
                with wx_lock:
                    return _run()
            except Exception as e:
                api_logger.error(f"发送收藏失败: {e}", exc_info=True)
                return {"success": False, "message": str(e), "data": None}
        return _run()

    def _send_favorite_content_internal(
        self, item_name: str, recipient: Optional[str] = None
    ) -> Dict[str, Any]:
        result = self.wx.SendFavoriteContent(item_name, recipient)
        success = bool(result) if result is not None else False
        message = ""
        data = None
        if isinstance(result, dict):
            success = result.get("status") == "成功"
            message = result.get("message") or ("发送成功" if success else "发送失败")
            data = result.get("data")
        elif hasattr(result, "is_success"):
            success = result.is_success
            message = getattr(result, "message", None) or (
                "发送成功" if success else "发送失败"
            )
            data = getattr(result, "data", None)
        return {"success": success, "message": message, "data": data}

    def set_friend_remark_and_tags(
        self,
        recipient: str,
        remark: Optional[str] = None,
        tags: Optional[str] = None,
        remove_tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """为好友设置备注和/或标签（wxauto 3.9）。"""
        if not self._check_ready():
            return {"success": False, "message": "微信未连接", "data": None}

        if self._is_wxauto4():
            return {
                "success": False,
                "message": "设置好友备注和标签暂不支持微信 4.x",
                "data": None,
            }

        if not hasattr(self.wx, "SetFriendRemarkAndTags"):
            return {
                "success": False,
                "message": "当前微信客户端不支持设置好友备注和标签",
                "data": None,
            }

        wx_lock = getattr(self.wx, "_lock", None) if hasattr(self, "wx") and self.wx else None

        def _run() -> Dict[str, Any]:
            return self._set_friend_remark_and_tags_internal(
                recipient, remark, tags, remove_tags
            )

        if wx_lock is not None:
            lock_acquired_by_current_thread = False
            if hasattr(wx_lock, "_is_owned"):
                lock_acquired_by_current_thread = wx_lock._is_owned()
            elif hasattr(wx_lock, "_owner"):
                lock_acquired_by_current_thread = wx_lock._owner == threading.get_ident()

            try:
                if lock_acquired_by_current_thread:
                    return _run()
                with wx_lock:
                    return _run()
            except Exception as e:
                api_logger.error(f"设置好友备注和标签失败: {e}", exc_info=True)
                return {"success": False, "message": str(e), "data": None}
        return _run()

    def _set_friend_remark_and_tags_internal(
        self,
        recipient: str,
        remark: Optional[str] = None,
        tags: Optional[str] = None,
        remove_tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        result = self.wx.SetFriendRemarkAndTags(
            recipient, remark, tags, remove_tags=remove_tags
        )
        success = bool(result) if result is not None else False
        message = ""
        data = None
        if isinstance(result, dict):
            success = result.get("status") == "成功"
            message = result.get("message") or ("设置成功" if success else "设置失败")
            data = result.get("data")
        elif hasattr(result, "is_success"):
            success = result.is_success
            message = getattr(result, "message", None) or (
                "设置成功" if success else "设置失败"
            )
            data = getattr(result, "data", None)
        return {"success": success, "message": message, "data": data}
    
    def chat_with(
        self,
        chat_id: str,
        exact: bool = False,
        force: bool = False,
        force_wait: Union[float, int] = 0.5,
    ) -> Optional[Any]:
        """激活/切换到指定聊天窗口，并返回 ChatBox 实例供后续复用。

        优先使用 WeChatMainWnd._get_chatbox 实现与 send_msg 相同的切换与激活逻辑，
        避免走主窗口搜索路径；如需强制切换可回退到 switch_chat/ChatWith。

        Args:
            chat_id: 聊天对象标识（通常为群名或好友名）
            exact: 是否精确匹配
            force: 强制切换（忽略匹配结果，等待后直接回车）
            force_wait: 强制切换时的等待秒数

        Returns:
            ChatBox 实例；失败返回 None（可用于 bool 判断）
        """
        try:
            core = self._get_wx_main()
            if core is None:
                api_logger.warning("无法激活聊天窗口：微信主窗口 API 不存在")
                return None

            def _activate(chatbox) -> Optional[Any]:
                if not chatbox:
                    return None
                try:
                    chatbox._show()
                except Exception:
                    pass
                api_logger.info(f"切换到聊天窗口: {chat_id}")
                return chatbox

            # 使用与 send_msg 相同的方式获取并激活 ChatBox
            chatbox = core._get_chatbox(nickname=chat_id, exact=exact)
            result = _activate(chatbox)
            if result:
                return result

            # 未获取到 chatbox 时，可选回退到更激进的切换方式
            if force:
                try:
                    core.switch_chat(
                        chat_id, exact=exact, force=force, force_wait=force_wait
                    )
                    chatbox = core._get_chatbox()
                    result = _activate(chatbox)
                    if result:
                        api_logger.info(f"通过 force 回退切换到聊天窗口: {chat_id}")
                        return result
                except Exception:
                    pass
                try:
                    self.wx.ChatWith(
                        chat_id, exact=exact, force=force, force_wait=force_wait
                    )
                    core = self._get_wx_main()
                    if core:
                        chatbox = core._get_chatbox()
                        result = _activate(chatbox)
                        if result:
                            api_logger.info(
                                f"通过 ChatWith 回退切换到聊天窗口: {chat_id}"
                            )
                            return result
                except Exception:
                    pass

            return None
        except Exception as e:
            api_logger.error(f"切换聊天窗口失败: {e}")
            return None

    @staticmethod
    def _sleep_interruptible(
        seconds: float,
        should_stop: Optional[Callable[[], bool]] = None,
        step: float = 1.0,
    ) -> bool:
        """可中断 sleep，返回 True 表示被停止。"""
        if not should_stop:
            time.sleep(seconds)
            return False
        remaining = max(0.0, float(seconds))
        while remaining > 0:
            if should_stop():
                return True
            chunk = min(step, remaining)
            time.sleep(chunk)
            remaining -= chunk
        return should_stop()

    def auto_add_friends(
        self,
        groups: List[str],
        greeting_message: str,
        excluded_contacts: List[str] = None,
        interval_seconds: int = 5,
        should_stop: Optional[Callable[[], bool]] = None,
        task_started_at: Optional[str] = None,
        on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """自动添加好友
        
        Args:
            groups: 群组/私聊名称列表
            greeting_message: 打招呼内容
            excluded_contacts: 排除的联系人列表
            interval_seconds: 添加好友之间的时间间隔（秒）
            
        Returns:
            Dict: 包含统计结果的字典
        """
        if not self._check_ready():
            raise Exception("微信未连接，请先连接微信")
        
        if excluded_contacts is None:
            excluded_contacts = []
        
        # 转换为集合以便快速查找
        excluded_set = set(excluded_contacts)
        
        total_groups = len(groups)
        total_members = 0
        success_count = 0
        failed_count = 0
        details = []
        stopped = False
        
        api_logger.info(f"开始自动添加好友，群组数量: {total_groups}")
        
        config_manager = get_auto_add_friends_config_manager()

        def _report_progress(current_item: Optional[str] = None) -> None:
            if on_progress:
                on_progress({
                    "processed": success_count + failed_count,
                    "success": success_count,
                    "failed": failed_count,
                    "current_item": current_item,
                })

        try:
            core = self._get_wx_main()
            if core is None:
                raise Exception("无法获取微信主窗口 API")

            # 遍历每个群组
            for group_idx, group_name in enumerate(groups):
                if should_stop and should_stop():
                    stopped = True
                    break
                group_detail = {
                    'group_name': group_name,
                    'members_count': 0,
                    'success_count': 0,
                    'failed_count': 0,
                    'error': None
                }
                
                try:
                    api_logger.info(f"处理群组 {group_idx + 1}/{total_groups}: {group_name}")
                    
                    # 1. 切换到群组并获取 ChatBox（避免重复 switch_chat）
                    chatbox = self.chat_with(group_name, exact=True)
                    if not chatbox:
                        error_msg = f"无法切换到群组: {group_name}"
                        api_logger.error(error_msg)
                        group_detail['error'] = error_msg
                        details.append(group_detail)
                        continue
                    
                    time.sleep(0.5)
                    
                    # 2. 打开聊天信息窗口
                    api_logger.debug(f"打开群组 {group_name} 的聊天信息窗口")
                    chat_room_detail = chatbox._open_chat_more_info()
                    if self._is_open_chat_detail_failure(chat_room_detail):
                        err_detail = self._open_chat_detail_error_message(chat_room_detail)
                        error_msg = f"无法打开聊天信息窗口: {group_name}, {err_detail}"
                        api_logger.error(error_msg)
                        group_detail['error'] = error_msg
                        details.append(group_detail)
                        continue
                    
                    time.sleep(0.5)
                    
                    # 4. 获取成员控件列表
                    api_logger.debug(f"获取群组 {group_name} 的成员列表")
                    member_controls = chat_room_detail.get_group_members(control=True)
                    if not member_controls:
                        api_logger.warning(f"群组 {group_name} 没有成员或无法获取成员列表")
                        chat_room_detail.close()
                        group_detail['error'] = "无法获取成员列表"
                        details.append(group_detail)
                        continue
                    
                    # 5. 过滤排除的联系人，存储成员名称列表
                    filtered_member_names = []
                    for member_control in member_controls:
                        member_name = member_control.Name
                        if member_name in excluded_set:
                            api_logger.debug(f"跳过排除的联系人: {member_name}")
                            continue
                        if task_started_at and config_manager.was_processed_in_task(
                            group_name, member_name, task_started_at
                        ):
                            api_logger.debug(f"跳过本任务已处理成员: {member_name}")
                            continue
                        filtered_member_names.append(member_name)
                    
                    group_detail['members_count'] = len(filtered_member_names)
                    total_members += len(filtered_member_names)
                    
                    api_logger.info(f"群组 {group_name} 共有 {len(filtered_member_names)} 个需要添加的成员")
                    
                    # 6. 遍历每个成员，添加好友
                    for member_idx, member_name in enumerate(filtered_member_names):
                        if should_stop and should_stop():
                            stopped = True
                            break
                        _report_progress(member_name)
                        api_logger.info(f"处理成员 {member_idx + 1}/{len(filtered_member_names)}: {member_name}")
                        
                        # 检查聊天信息窗口是否仍然打开
                        if not chat_room_detail.control.Exists(0):
                            api_logger.debug(f"聊天信息窗口已关闭，重新打开群组 {group_name} 的聊天信息窗口")
                            chat_room_detail = chatbox._open_chat_more_info()
                            if self._is_open_chat_detail_failure(chat_room_detail):
                                err_detail = self._open_chat_detail_error_message(chat_room_detail)
                                error_msg = f"无法重新打开聊天信息窗口: {group_name}, {err_detail}"
                                api_logger.error(error_msg)
                                failed_count += 1
                                group_detail['failed_count'] += 1
                                try:
                                    config_manager.add_history_entry(group_name, member_name, False)
                                except Exception as e:
                                    api_logger.warning(f"保存历史记录失败: {e}")
                                continue
                            
                            time.sleep(0.5)
                            
                            # 重新获取成员控件列表
                            api_logger.debug(f"重新获取群组 {group_name} 的成员列表")
                            member_controls = chat_room_detail.get_group_members(control=True)
                            if not member_controls:
                                api_logger.warning(f"群组 {group_name} 无法重新获取成员列表")
                                failed_count += 1
                                group_detail['failed_count'] += 1
                                try:
                                    config_manager.add_history_entry(group_name, member_name, False)
                                except Exception as e:
                                    api_logger.warning(f"保存历史记录失败: {e}")
                                continue
                        
                        # 根据成员名称查找对应的控件
                        member_control = None
                        for control in member_controls:
                            if control.Name == member_name:
                                member_control = control
                                break
                        
                        if not member_control:
                            api_logger.warning(f"无法找到成员控件: {member_name}，可能已离开群组")
                            failed_count += 1
                            group_detail['failed_count'] += 1
                            try:
                                config_manager.add_history_entry(group_name, member_name, False)
                            except Exception as e:
                                api_logger.warning(f"保存历史记录失败: {e}")
                            continue
                        
                        try:
                            result = chat_room_detail.add_friend_from_member(
                                member_control,
                                greeting_message
                            )
                            
                            if result.is_success:
                                success_count += 1
                                group_detail['success_count'] += 1
                                api_logger.info(f"成功添加好友: {member_name}")
                                # 保存成功记录到历史
                                try:
                                    config_manager.add_history_entry(group_name, member_name, True)
                                except Exception as e:
                                    api_logger.warning(f"保存历史记录失败: {e}")
                                _report_progress(None)

                                # 等待时间间隔（只有成功才等待，最后一个成员不需要等待）
                                if member_idx < len(filtered_member_names) - 1:
                                    if self._sleep_interruptible(interval_seconds, should_stop):
                                        stopped = True
                                        break
                                    
                                    # 添加好友后，窗口可能被关闭，检查窗口状态
                                    if not chat_room_detail.control.Exists(0):
                                        api_logger.debug(f"添加好友后窗口已关闭，将在下次循环时重新打开")
                            else:
                                failed_count += 1
                                group_detail['failed_count'] += 1
                                api_logger.warning(f"添加好友失败: {member_name}, {result.message}")
                                # 保存失败记录到历史
                                try:
                                    config_manager.add_history_entry(group_name, member_name, False)
                                except Exception as e:
                                    api_logger.warning(f"保存历史记录失败: {e}")
                                _report_progress(None)
                                
                        except Exception as e:
                            failed_count += 1
                            group_detail['failed_count'] += 1
                            api_logger.error(f"添加好友异常: {member_name}, {str(e)}")
                            # 保存异常记录到历史
                            try:
                                config_manager = get_auto_add_friends_config_manager()
                                config_manager.add_history_entry(group_name, member_name, False)
                            except Exception as save_error:
                                api_logger.warning(f"保存历史记录失败: {save_error}")
                            # 继续处理下一个成员
                            continue

                    if stopped:
                        break
                    
                    # 7. 关闭聊天信息窗口
                    try:
                        chat_room_detail.close()
                        time.sleep(0.3)
                    except:
                        pass
                    
                    api_logger.info(f"群组 {group_name} 处理完成: 成功 {group_detail['success_count']}, 失败 {group_detail['failed_count']}")
                    
                except Exception as e:
                    error_msg = f"处理群组 {group_name} 时发生异常: {str(e)}"
                    api_logger.error(error_msg)
                    group_detail['error'] = error_msg
                    # 尝试关闭可能打开的窗口
                    try:
                        if 'chatbox' in locals() and chatbox:
                            chat_room_detail = chatbox._open_chat_more_info()
                            if hasattr(chat_room_detail, 'close'):
                                chat_room_detail.close()
                    except:
                        pass
                
                details.append(group_detail)
                if stopped:
                    break
            
            api_logger.info(f"自动添加好友完成: 总群组 {total_groups}, 总成员 {total_members}, 成功 {success_count}, 失败 {failed_count}")
            
            return {
                'total_groups': total_groups,
                'total_members': total_members,
                'success_count': success_count,
                'failed_count': failed_count,
                'details': details,
                'stopped': stopped,
            }
            
        except Exception as e:
            api_logger.error(f"自动添加好友过程中发生异常: {str(e)}")
            import traceback
            api_logger.error(f"异常堆栈: {traceback.format_exc()}")
            raise

    def auto_add_friends_by_contacts(
        self,
        contacts: List[Dict[str, Any]],
        default_greeting: str,
        excluded_contacts: List[str] = None,
        interval_seconds: int = 5,
        should_stop: Optional[Callable[[], bool]] = None,
        task_started_at: Optional[str] = None,
        on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """按联系人明细自动添加好友（微信 3.9 / 4.x）"""
        if not self._check_ready():
            raise Exception("微信未连接，请先连接微信")
        if not hasattr(self.wx, "AddFriendByIdentifier"):
            raise Exception("当前微信版本不支持按手机号/微信号添加好友")

        if excluded_contacts is None:
            excluded_contacts = []

        config_manager = get_auto_add_friends_config_manager()
        bucket = HISTORY_BUCKET_IDENTIFIER
        excluded_set = set(excluded_contacts)
        filtered_contacts = []
        for c in contacts:
            identifier = (c.get("identifier") or "").strip()
            if identifier in excluded_set:
                continue
            if task_started_at and config_manager.was_processed_in_task(
                bucket, identifier, task_started_at
            ):
                api_logger.debug(f"跳过本任务已处理联系人: {identifier}")
                continue
            filtered_contacts.append(c)

        total_members = len(filtered_contacts)
        success_count = 0
        failed_count = 0
        stopped = False
        detail = {
            "group_name": bucket,
            "members_count": total_members,
            "success_count": 0,
            "failed_count": 0,
            "error": None,
        }

        def _report_progress(current_item: Optional[str] = None) -> None:
            if on_progress:
                on_progress({
                    "total": total_members,
                    "processed": success_count + failed_count,
                    "success": success_count,
                    "failed": failed_count,
                    "current_item": current_item,
                })

        api_logger.info(
            f"开始按联系人添加好友，数量: {total_members}，"
            f"微信版本: {'4.x' if self._is_wxauto4() else '3.9'}"
        )

        try:
            for idx, contact in enumerate(filtered_contacts):
                if should_stop and should_stop():
                    stopped = True
                    break
                identifier = (contact.get("identifier") or "").strip()
                _report_progress(identifier)
                greeting = (contact.get("greeting_message") or "").strip() or default_greeting
                remark = (contact.get("remark") or "").strip() or None
                tags = (contact.get("tags") or "").strip() or None

                api_logger.info(
                    f"处理 {idx + 1}/{total_members}: {identifier}"
                )
                try:
                    result = self.wx.AddFriendByIdentifier(
                        identifier,
                        greeting,
                        remark=remark,
                        tags=tags,
                    )
                    if result.is_success:
                        success_count += 1
                        detail["success_count"] += 1
                        api_logger.info(f"成功添加好友: {identifier}")
                        try:
                            config_manager.add_history_entry(
                                bucket, identifier, True
                            )
                        except Exception as e:
                            api_logger.warning(f"保存历史记录失败: {e}")
                        _report_progress(None)
                        if idx < total_members - 1:
                            if self._sleep_interruptible(interval_seconds, should_stop):
                                stopped = True
                                break
                    else:
                        failed_count += 1
                        detail["failed_count"] += 1
                        api_logger.warning(
                            f"添加好友失败: {identifier}, {result.message}"
                        )
                        try:
                            config_manager.add_history_entry(
                                bucket, identifier, False
                            )
                        except Exception as e:
                            api_logger.warning(f"保存历史记录失败: {e}")
                        _report_progress(None)
                except Exception as e:
                    failed_count += 1
                    detail["failed_count"] += 1
                    api_logger.error(f"添加好友异常: {identifier}, {e}")
                    try:
                        config_manager.add_history_entry(
                            bucket, identifier, False
                        )
                    except Exception as save_error:
                        api_logger.warning(f"保存历史记录失败: {save_error}")
                    _report_progress(None)

            api_logger.info(
                f"按联系人添加好友完成: 总数 {total_members}, "
                f"成功 {success_count}, 失败 {failed_count}"
            )

            return {
                "total_groups": 1,
                "total_members": total_members,
                "success_count": success_count,
                "failed_count": failed_count,
                "details": [detail],
                "stopped": stopped,
            }
        except Exception as e:
            api_logger.error(f"按联系人添加好友过程中发生异常: {e}")
            import traceback
            api_logger.error(f"异常堆栈: {traceback.format_exc()}")
            raise

    def auto_add_friends_by_identifiers(
        self,
        identifiers: List[str],
        greeting_message: str,
        excluded_contacts: List[str] = None,
        interval_seconds: int = 5,
    ) -> Dict[str, Any]:
        """按手机号/微信号自动添加好友（向后兼容）"""
        contacts = [
            {
                "identifier": item,
                "remark": "",
                "tags": "",
                "greeting_message": "",
            }
            for item in identifiers
        ]
        return self.auto_add_friends_by_contacts(
            contacts=contacts,
            default_greeting=greeting_message,
            excluded_contacts=excluded_contacts,
            interval_seconds=interval_seconds,
        )
    
    # 消息监听相关
    
    def start_listening(self, groups: Optional[List] = None, listenMode: str = "chat", excluded_groups: Optional[List[str]] = None, monitor_muted_groups: bool = False, monitor_only_groups: Optional[List[str]] = None):
        """开始监听消息
        
        Args:
            groups: 需要监听的群组列表（包含`group_name`字段）
            listenMode: 监听模式，"chat" 使用 AddListenChat，"polling" 使用 GetNextNewMessage 轮询
            excluded_groups: 不监听的群组/私聊名称列表
            monitor_muted_groups: 是否监听免打扰群组和聊天，True表示监听，False表示不监听（对应filter_mute的反值）
            monitor_only_groups: 只监听指定的群组或聊天名称列表，None或空列表表示监听所有
        """
        if not self._check_ready():
            api_logger.error("微信未连接，无法开始监听")
            return False
        
        if self._running:
            api_logger.warning("消息监听已在运行")
            return True
        
        try:
            # 清除之前的监听器
            self._clear_all_listeners()
            
            # 初始化wxauto监听器列表
            self._wxauto_listeners = []

            # 记录监听模式
            mode = (listenMode or "chat").lower()
            if mode not in ("chat", "polling", "chat_and_polling"):
                api_logger.warning(f"未知的监听模式 {listenMode}，将使用 chat 模式")
                mode = "chat"
            self._listen_mode = mode
            api_logger.info(f"监听模式: {self._listen_mode}")

            # 记录需要监听的群名称集合（用于 polling 模式过滤）
            self._listening_groups = set()
            if groups:
                for group in groups:
                    nickname = getattr(group, 'group_name', None)
                    if nickname:
                        self._listening_groups.add(nickname)
            
            # 记录排除的群组/私聊名称集合
            self._excluded_groups = set(excluded_groups) if excluded_groups else set()
            if self._excluded_groups:
                api_logger.info(f"排除监听的群组: {', '.join(self._excluded_groups)}")
            
            # 记录监听免打扰群组的设置（monitor_muted_groups对应filter_mute的反值）
            self._monitor_muted_groups = monitor_muted_groups
            # filter_mute = not monitor_muted_groups（monitor_muted_groups为True时，filter_mute为False，表示不过滤免打扰）
            self._filter_mute = not monitor_muted_groups
            api_logger.info(f"监听免打扰群组设置: {monitor_muted_groups} (filter_mute={self._filter_mute})")
            
            # 记录只监听的群组/私聊名称集合
            self._monitor_only_groups = set(monitor_only_groups) if monitor_only_groups else None
            if self._monitor_only_groups:
                api_logger.info(f"只监听以下群组或聊天: {', '.join(self._monitor_only_groups)}")

            if self._listen_mode == "chat" or self._listen_mode == "chat_and_polling":
                # 添加聊天配置监听器（需要打开对应聊天窗口）
                if groups:
                    for group in groups:
                        nickname = getattr(group, 'group_name', None)
                        if nickname:
                            self.wx.AddListenChat(nickname=nickname, callback=self._on_message_received)
                            self._wxauto_listeners.append(nickname)
                            api_logger.info(f"添加聊天配置监听: {nickname}")
                self._running = True
                api_logger.info(f"开始监听(窗口)微信消息，共监听 {len(self._listening_groups)} 个群组")
            if self._listen_mode == "polling" or self._listen_mode == "chat_and_polling":
                # 轮询模式：启动后台线程轮询新消息
                self._poll_stop_event = threading.Event()

                def _polling_worker():
                    api_logger.info("轮询线程已启动")
                    try:
                        while not self._poll_stop_event.is_set() and self._running:
                            try:
                                # wxauto3 / wxauto4：循环调用 GetNextNewMessage 直到返回空
                                drained_count = 0
                                while not self._poll_stop_event.is_set() and self._running:
                                    try:
                                        new_messages = self.wx.GetNextNewMessage(
                                            filter_mute=self._filter_mute,
                                            monitor_only_groups=list(self._monitor_only_groups) if self._monitor_only_groups else None
                                        )
                                    except Exception as inner_e:
                                        api_logger.error(f"轮询获取新消息失败: {inner_e}", exc_info=True)
                                        new_messages = None

                                    if not new_messages:
                                        break

                                    drained_count += 1
                                    try:
                                        chat_name = new_messages.get('chat_name')
                                        msgs = new_messages.get('msg')
                                        if msgs is None:
                                            msgs = []
                                        if not isinstance(msgs, list):
                                            msgs = [msgs]
                                        api_logger.info(f"轮询获取新消息成功，群组：{chat_name}, 新消息数量: {len(msgs)}")

                                        # 检查是否在排除列表中
                                        should_process = chat_name not in self._excluded_groups if chat_name else False

                                        if should_process and chat_name:
                                            # 先收集所有消息，转换为内部格式
                                            internal_messages = []
                                            for msg in msgs:
                                                try:
                                                    internal_msg = self._convert_wxauto_message_to_internal(msg, chat_name, already_locked=False)
                                                    if internal_msg:
                                                        internal_messages.append(internal_msg)
                                                except Exception as convert_e:
                                                    api_logger.error(f"转换消息格式失败: {convert_e}", exc_info=True)

                                            if internal_messages:
                                                self._process_batch_messages_grouped(internal_messages)

                                        time.sleep(3)  # 每个会话处理完后稍作间隔，避免 UI 刷新过快
                                    except Exception as pack_e:
                                        api_logger.error(f"解析轮询消息失败: {pack_e}")

                                if drained_count:
                                    api_logger.info(f"本轮回询共处理 {drained_count} 个会话的新消息")
                                self._try_auto_accept_friends()
                                api_logger.info(f"轮询无新消息，等待{self.new_messages_polling_interval}秒后继续轮询")
                                time.sleep(self.new_messages_polling_interval)
                            except Exception as inner_e:
                                api_logger.error(f"轮询获取新消息失败: {inner_e}", exc_info=True)
                                time.sleep(self.new_messages_polling_interval)
                    finally:
                        api_logger.info("轮询线程已退出")

                self._running = True
                self._listen_thread = threading.Thread(target=_polling_worker, name="WeChatPollingThread", daemon=True)
                self._listen_thread.start()
                api_logger.info(f"开始监听(轮询)微信消息，共监听 {len(self._listening_groups)} 个群组")
            return True
            
        except Exception as e:
            api_logger.error(f"启动消息监听失败: {e}", exc_info=True)
            self._running = False
            return False
    
    def _try_auto_accept_friends(self) -> None:
        """轮询周期内：通讯录有红点时自动通过好友验证（wxauto 3.9 / wxauto4）。"""
        if not self.auto_accept_friend:
            return
        if not self.monitor_all_groups:
            return
        if not self._check_ready():
            return
        if not hasattr(self.wx, 'AcceptPendingFriendRequests'):
            return
        try:
            main = self._get_wx_main()
            if main is None:
                return
            navigation = (
                getattr(main, '_navigation_api', None)
                or getattr(main, 'navigation', None)
            )
            if navigation is None or not navigation.has_contact_badge():
                return
            api_logger.info("检测到通讯录红点，开始自动通过好友验证")
            result = self.wx.AcceptPendingFriendRequests(
                set_remark=self.auto_accept_friend_set_remark,
                remark_template=self.auto_accept_friend_remark_template,
                set_tags=self.auto_accept_friend_set_tags,
                tags=self.auto_accept_friend_tags,
            )
            accepted = 0
            accepted_names: List[str] = []
            if result is not None:
                data = getattr(result, 'data', None) or (
                    result.get('data') if isinstance(result, dict) else None
                )
                if isinstance(data, dict):
                    accepted = data.get('accepted', 0)
                    accepted_names = list(data.get('accepted_names') or [])
            if accepted > 0:
                from utils.auto_accept_friend_history_manager import (
                    get_auto_accept_friend_history_manager,
                )
                history_manager = get_auto_accept_friend_history_manager()
                config_id = getattr(self, 'config_id', None)
                if accepted_names:
                    for name in accepted_names:
                        history_manager.add_history_entry(name, success=True, config_id=config_id)
                else:
                    for _ in range(accepted):
                        history_manager.add_history_entry("未知好友", success=True, config_id=config_id)
            api_logger.info(f"自动通过好友验证完成，处理 {accepted} 条")
            # 全部通过后，再逐个给新好友发送欢迎消息（不在通过循环内发送）
            if (
                accepted > 0
                and self.auto_accept_friend_send_messages
                and self.auto_accept_friend_messages
                and accepted_names
            ):
                self._send_welcome_messages(accepted_names)
        except Exception as e:
            api_logger.error(f"自动通过好友验证失败: {e}", exc_info=True)

    def _send_welcome_messages(self, names: List[str]) -> None:
        """给本轮通过的好友逐个发送配置的欢迎消息（支持文字/图片与 {用户名} 占位符）。"""
        messages = self.auto_accept_friend_messages or []
        for name in names:
            if not name:
                continue
            for idx, msg in enumerate(messages, 1):
                try:
                    if not isinstance(msg, dict):
                        continue
                    msg_type = (msg.get('type') or 'text').strip()
                    content = (msg.get('content') or '').strip()
                    if not content:
                        continue
                    # 占位符替换：{用户名} -> 好友会话名（备注名或昵称）
                    content = content.replace('{用户名}', name)

                    if msg_type == 'image':
                        send_type = MessageType.IMAGE
                    else:
                        send_type = MessageType.TEXT

                    result = self.send_message(MessageSend(
                        chat_id=name,
                        content=content,
                        message_type=send_type,
                    ))
                    if result and result.success:
                        api_logger.info(f"已向新好友发送欢迎消息: {name!r} 第{idx}条({msg_type})")
                    else:
                        err = getattr(result, 'error', None)
                        api_logger.warning(f"向新好友发送欢迎消息失败: {name!r} 第{idx}条({msg_type}) 原因: {err}")
                except Exception as e:
                    api_logger.error(f"向新好友 {name!r} 发送第{idx}条欢迎消息异常: {e}", exc_info=True)

    def stop_listening(self):
        """停止监听消息（根据当前监听模式做不同清理）"""
        if not self._running:
            return
        
        self._running = False

        try:
            if self._listen_mode == "polling" or self._listen_mode == "chat_and_polling":
                # 停止轮询线程
                if self._poll_stop_event:
                    self._poll_stop_event.set()
                if self._listen_thread and self._listen_thread.is_alive():
                    self._listen_thread.join(timeout=5)
                self._listen_thread = None
                self._poll_stop_event = None
                # 清理记录的群集合
                self._listening_groups.clear()
                api_logger.info("已停止轮询模式监听")
            else:
                # 窗口监听模式：清除wxauto监听器
                self._clear_all_listeners()
                api_logger.info("已停止窗口模式监听")
        finally:
            self._listen_mode = None
            api_logger.info("停止监听微信消息")
    
    def is_listening(self) -> bool:
        """检查是否正在监听消息"""
        return self._running
    
    def _process_batch_messages_grouped(self, messages: List[MessageCreate]):
        """批量处理消息，按发送者和聊天ID分组
        
        Args:
            messages: 消息列表
        """
        if not messages:
            return
        
        # 按发送者和聊天ID分组
        grouped_messages: Dict[tuple, List[MessageCreate]] = {}
        for msg in messages:
            # 只处理文本、未知、图片、语音类型的消息
            if msg.message_type not in [MessageType.TEXT, MessageType.UNKNOWN, MessageType.IMAGE, MessageType.VOICE]:
                # 非文本类型消息单独处理
                self._process_message(msg)
                continue
            
            
            key = (msg.chat_id, msg.sender_id)
            if key not in grouped_messages:
                grouped_messages[key] = []
            grouped_messages[key].append(msg)
        
        # 对每组消息进行批量处理
        for (chat_id, sender_id), msg_group in grouped_messages.items():
            if len(msg_group) == 1:
                # 单条消息，直接处理
                self._process_message(msg_group[0])
            else:
                # 多条消息，批量处理
                api_logger.info(f"批量处理 {len(msg_group)} 条来自 {msg_group[0].sender_name}({sender_id}) 的消息，聊天: {chat_id}")
                # 尝试获取 wechat_service 实例并调用批量处理方法
                try:
                    from core.wechat_manager import get_wechat_service
                    wechat_service = get_wechat_service()
                    if hasattr(wechat_service, '_process_batch_messages'):
                        import concurrent.futures
                        def run_batch_handler():
                            try:
                                loop = asyncio.new_event_loop()
                                asyncio.set_event_loop(loop)
                                try:
                                    return loop.run_until_complete(
                                        wechat_service._process_batch_messages(msg_group)
                                    )
                                finally:
                                    try:
                                        loop.stop()
                                        if not loop.is_closed():
                                            loop.close()
                                    except Exception:
                                        pass
                            except Exception as e:
                                api_logger.error(f"批量处理消息失败: {e}", exc_info=True)
                        
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                            executor.submit(run_batch_handler)
                    else:
                        # 不支持批量处理，逐条处理
                        api_logger.warning("wechat_service 不支持批量处理，回退到逐条处理")
                        for msg in msg_group:
                            self._process_message(msg)
                except Exception as e:
                    api_logger.error(f"批量消息处理失败: {e}", exc_info=True)
                    # 失败时回退到逐条处理
                    for msg in msg_group:
                        self._process_message(msg)
    
    def _process_message(self, message: MessageCreate):
        """处理消息"""
        # 检查锁的状态
        wx_lock = getattr(self.wx, "_lock", None) if hasattr(self, "wx") and self.wx else None
        lock_acquired_by_current_thread = False
        if wx_lock is not None:
            if hasattr(wx_lock, '_is_owned'):
                lock_acquired_by_current_thread = wx_lock._is_owned()
            elif hasattr(wx_lock, '_owner'):
                lock_acquired_by_current_thread = wx_lock._owner == threading.get_ident()
        
        # 定义一个内部函数来执行处理器，这个函数可以在锁外执行
        def _execute_handlers():
            try:
                # 调用所有消息处理器
                for handler in self._message_handlers:
                    try:
                        # 检查处理器是否是协程函数
                        if asyncio.iscoroutinefunction(handler):
                            # 如果是异步函数，使用线程池运行
                            api_logger.info(f"异步执行处理器: {handler.__name__}")
                            import concurrent.futures
                            
                            def run_async_handler():
                                try:
                                    # 检查是否已有事件循环
                                    try:
                                        current_loop = asyncio.get_running_loop()
                                        api_logger.debug(f"检测到已有事件循环，直接使用asyncio.run")
                                        # 如果已有事件循环，使用asyncio.run
                                        return asyncio.run(handler(message))
                                    except RuntimeError:
                                        # 没有事件循环，创建新的
                                        api_logger.debug(f"没有事件循环，创建新的事件循环")
                                        loop = asyncio.new_event_loop()
                                        asyncio.set_event_loop(loop)
                                        try:
                                            return loop.run_until_complete(handler(message))
                                        finally:
                                            # 改进事件循环关闭逻辑
                                            try:
                                                loop.stop()
                                                if not loop.is_closed():
                                                    loop.close()
                                            except Exception as e:
                                                api_logger.warning(f"清理事件循环时出现警告: {e}")
                                except Exception as e:
                                    api_logger.error(f"异步处理器执行失败: {e}")
                            
                            # 在线程中运行异步函数
                            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                                executor.submit(run_async_handler)
                        else:
                            # 如果是同步函数，直接调用
                            handler(message)
                            api_logger.debug(f"同步执行处理器: {handler.__name__}")
                    except Exception as e:
                        api_logger.error(f"消息处理器执行失败: {e}")
                
                # 调用特定聊天的监听器
                if message.chat_id in self._listeners:
                    try:
                        self._listeners[message.chat_id](message)
                    except Exception as e:
                        api_logger.error(f"消息监听器执行失败: {e}")
            except Exception as e:
                api_logger.error(f"处理消息失败: {e}")
        
        # 如果当前线程持有锁，先释放锁再执行处理器，避免死锁
        # 因为处理器可能会在线程池中执行，需要发送消息，而发送消息需要获取锁
        if lock_acquired_by_current_thread and wx_lock is not None:
            # 使用线程池在线程外执行处理器，避免死锁
            import concurrent.futures
            # 注意：不使用 with 语句，因为 with 会在退出时等待所有任务完成，导致阻塞
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            executor.submit(_execute_handlers)
            executor.shutdown(wait=False)  # 不等待任务完成，立即返回
        else:
            # 如果不在锁保护下，直接执行
            _execute_handlers()
    
    def add_message_handler(self, handler: Callable[[MessageCreate], None]):
        """添加消息处理器"""
        # 检查是否已经注册过相同的处理器
        handler_name = handler.__name__ if hasattr(handler, '__name__') else str(handler)
        
        # 检查是否已经存在相同的处理器
        for existing_handler in self._message_handlers:
            existing_name = existing_handler.__name__ if hasattr(existing_handler, '__name__') else str(existing_handler)
            if existing_name == handler_name:
                api_logger.info(f"消息处理器已存在，跳过重复注册: {handler_name}")
                return
        
        # 添加新的处理器
        self._message_handlers.append(handler)
        api_logger.info(f"添加消息处理器: {handler_name}")
    
    def remove_message_handler(self, handler: Callable[[MessageCreate], None]):
        """移除消息处理器"""
        if handler in self._message_handlers:
            self._message_handlers.remove(handler)
            api_logger.info(f"移除消息处理器: {handler.__name__}")
    
    def _clear_all_listeners(self):
        """清除所有监听器"""
        try:
            # 清除内部监听器
            self._listeners.clear()
            
            # 清除wxauto监听器
            # 注意：wxauto需要逐个移除监听器，这里我们记录已添加的监听器
            if hasattr(self, '_wxauto_listeners'):
                for nickname in self._wxauto_listeners:
                    try:
                        self.wx.RemoveListenChat(nickname=nickname)
                        api_logger.info(f"移除wxauto监听器: {nickname}")
                    except Exception as e:
                        api_logger.error(f"移除wxauto监听器失败 {nickname}: {e}")
                self._wxauto_listeners.clear()
            
            # 清除轮询模式下记录的群集合
            if hasattr(self, '_listening_groups'):
                self._listening_groups.clear()
            
            api_logger.info("清除所有监听器")
            
        except Exception as e:
            api_logger.error(f"清除监听器失败: {e}")

    def add_group_listener(self, group) -> bool:
        """添加单个群组监听器
        
        Args:
            group: GroupBase对象或包含group_name字段的对象
            
        Returns:
            bool: 是否添加成功
        """
        if not self._check_ready():
            api_logger.error("微信未连接，无法添加聊天配置监听器")
            return False
        
        try:
            # 获取群组/私聊名称
            group_name = getattr(group, 'group_name', None)
            if not group_name:
                api_logger.error("群组对象缺少group_name字段")
                return False
            
            if self._listen_mode == "polling":
                # 轮询模式：仅记录群名称
                if group_name in self._listening_groups:
                    api_logger.warning(f"群组 {group_name} 已在监听列表中")
                    return True
                self._listening_groups.add(group_name)
                api_logger.info(f"成功添加(轮询)群组监听器: {group_name}")
                return True
            else:
                # 检查是否已经在监听列表中
                if group_name in self._wxauto_listeners:
                    api_logger.warning(f"群组 {group_name} 已在监听列表中")
                    return True
                # 添加监听器到wxauto
                self.wx.AddListenChat(nickname=group_name, callback=self._on_message_received)
                self._wxauto_listeners.append(group_name)
                api_logger.info(f"成功添加聊天配置监听器: {group_name}")
                return True
            
        except Exception as e:
            api_logger.error(f"添加聊天配置监听器失败: {e}")
            return False

    def remove_group_listener(self, group) -> bool:
        """移除单个群组监听器
        
        Args:
            group: GroupBase对象或包含group_name字段的对象
            
        Returns:
            bool: 是否移除成功
        """
        if not self._check_ready():
            api_logger.error("微信未连接，无法移除群组监听器")
            return False
        
        try:
            # 获取群组/私聊名称
            group_name = getattr(group, 'group_name', None)
            if not group_name:
                api_logger.error("群组对象缺少group_name字段")
                return False
            
            if self._listen_mode == "polling":
                # 轮询模式：仅从集合中移除
                if group_name not in self._listening_groups:
                    api_logger.warning(f"群组 {group_name} 不在监听列表中")
                    return True
                self._listening_groups.discard(group_name)
                api_logger.info(f"成功移除(轮询)群组监听器: {group_name}")
                return True
            else:
                # 检查是否在监听列表中
                if group_name not in self._wxauto_listeners:
                    api_logger.warning(f"群组 {group_name} 不在监听列表中")
                    return True
                # 从wxauto移除监听器
                self.wx.RemoveListenChat(nickname=group_name)
                self._wxauto_listeners.remove(group_name)
                api_logger.info(f"成功移除群组监听器: {group_name}")
                return True
            
        except Exception as e:
            api_logger.error(f"移除群组监听器失败: {e}")
            return False
    
    def _on_message_received(self, msg, chat, already_locked: bool = None):
        """wxauto消息接收回调函数
        
        Args:
            msg: wxauto消息对象
            chat: wxauto聊天对象或字符串
            already_locked: 是否已经在锁保护下
                          None表示自动检测（从wxauto回调调用时通常在锁保护下）
                          True表示已在锁保护下（例如从wxauto的_safe_callback调用）
                          False表示不在锁保护下（例如从轮询线程调用）
        """
        try:
            # 检查锁的状态
            wx_lock = getattr(self.wx, "_lock", None) if hasattr(self, "wx") and self.wx else None
            lock_acquired_by_current_thread = False
            if wx_lock is not None:
                if hasattr(wx_lock, '_is_owned'):
                    lock_acquired_by_current_thread = wx_lock._is_owned()
                elif hasattr(wx_lock, '_owner'):
                    lock_acquired_by_current_thread = wx_lock._owner == threading.get_ident()
            
            # 如果 already_locked 为 None，尝试检测是否在锁保护下
            # 由于 Python 的 RLock 没有提供检查方法，我们假设：
            # - 从 wxauto 的 AddListenChat 回调调用时，已经在 _safe_callback 的锁保护下
            # - 从轮询线程调用时，不在锁保护下
            if already_locked is None:
                # 根据实际锁状态来设置
                already_locked = lock_acquired_by_current_thread
            
            # 如果当前线程持有锁，将整个消息处理推迟到锁外执行
            # 这样可以确保回调函数尽快返回，释放锁，避免死锁
            if lock_acquired_by_current_thread:
                # 使用线程池在线程外执行消息处理，避免死锁
                import concurrent.futures
                
                def process_message_outside_lock():
                    try:
                        # 在锁外转换消息格式（需要获取锁）
                        message = self._convert_wxauto_message_to_internal(msg, chat, already_locked=False)
                        if message:
                            # 处理消息（不在锁保护下）
                            self._process_message(message)
                    except Exception as e:
                        api_logger.error(f"处理消息失败: {e}", exc_info=True)
                
                # 提交到线程池执行，不等待结果，让回调函数尽快返回
                # 注意：不使用 with 语句，因为 with 会在退出时等待所有任务完成，导致阻塞
                executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                executor.submit(process_message_outside_lock)
                executor.shutdown(wait=False)  # 不等待任务完成，立即返回
            else:
                # 如果不在锁保护下，正常处理
                # 转换消息格式
                message = self._convert_wxauto_message_to_internal(msg, chat, already_locked=already_locked)
                if message:
                    # 处理消息
                    self._process_message(message)
                
        except Exception as e:
            api_logger.error(f"处理wxauto消息失败: {e}", exc_info=True)
    
    def _convert_wxauto_message_to_internal(self, msg, chat, already_locked: bool = False) -> Optional[MessageCreate]:
        """转换wxauto消息为内部格式 - 支持两个版本
        
        Args:
            msg: wxauto消息对象
            chat: wxauto聊天对象
            already_locked: 是否已经在锁保护下（例如从聊天窗口监听回调调用时），
                           True表示已经在锁保护下，不需要再次获取锁
        """
        try:
            wx_lock = getattr(self.wx, "_lock", None) if hasattr(self, "wx") and self.wx else None
            
            # 如果已经在锁保护下（例如从聊天窗口监听回调调用），直接转换，不再获取锁
            # 这样可以避免死锁：回调函数已经在 _safe_callback 的锁保护下
            if already_locked:
                is_wxauto4 = hasattr(msg, '__class__') and 'wxauto4' in str(msg.__class__.__module__)
                if is_wxauto4:
                    return self._convert_wxauto4_message_to_internal(msg, chat)
                else:
                    return self._convert_wxauto3_message_to_internal(msg, chat)
            
            # 如果不在锁保护下（例如从轮询线程调用），需要获取锁保护
            if wx_lock is not None:
                with wx_lock:
                    is_wxauto4 = hasattr(msg, '__class__') and 'wxauto4' in str(msg.__class__.__module__)
                    if is_wxauto4:
                        return self._convert_wxauto4_message_to_internal(msg, chat)
                    else:
                        return self._convert_wxauto3_message_to_internal(msg, chat)
            else:
                # 无可用的 WxAuto 锁时，按原逻辑处理
                is_wxauto4 = hasattr(msg, '__class__') and 'wxauto4' in str(msg.__class__.__module__)
                if is_wxauto4:
                    return self._convert_wxauto4_message_to_internal(msg, chat)
                else:
                    return self._convert_wxauto3_message_to_internal(msg, chat)
        except Exception as e:
            api_logger.error(f"转换消息格式失败: {e}", exc_info=True)
            return None

    def _convert_wxauto3_message_to_internal(self, msg, chat) -> Optional[MessageCreate]:
        """转换wxauto3消息为内部格式"""
        try:
            # 添加详细的调试日志
            api_logger.info(f"开始转换wxauto3消息，msg类型: {type(msg)}, chat类型: {type(chat)}")
            api_logger.info(f"msg对象: {msg}")
            api_logger.info(f"chat对象: {chat}")
            
            # 处理chat参数 - 可能是Chat对象或字符串
            chat_id = ""
            chat_name = ""
            if hasattr(chat, 'name'):
                # 如果是Chat对象，获取其name属性
                chat_id = str(chat.name)
                chat_name = str(chat.name)
                api_logger.info(f"从Chat对象获取名称: {chat_name}")
            elif hasattr(chat, '__str__'):
                # 尝试从字符串表示中提取名称
                chat_str = str(chat)
                # 尝试从格式 "<wxauto - Chat object("文瑛")>" 中提取名称
                import re
                match = re.search(r'Chat object\("([^"]+)"\)', chat_str)
                if match:
                    chat_name = match.group(1)
                    chat_id = chat_name
                    api_logger.info(f"从Chat对象字符串中提取名称: {chat_name}")
                else:
                    chat_id = chat_str
                    chat_name = chat_str
                    api_logger.info(f"无法提取Chat名称，使用完整字符串: {chat_str}")
            elif isinstance(chat, str):
                # 如果已经是字符串
                chat_id = chat
                chat_name = chat
                api_logger.info(f"chat是字符串: {chat}")
            else:
                # 尝试转换为字符串
                chat_id = str(chat)
                chat_name = str(chat)
                api_logger.info(f"将chat转换为字符串: {chat_name}")
            
            # 判断消息类型
            message_type = MessageType.TEXT
            if hasattr(msg, 'type'):
                type_mapping = {
                    'text': MessageType.TEXT,
                    'image': MessageType.IMAGE,
                    'voice': MessageType.VOICE,
                    'video': MessageType.VIDEO,
                    'file': MessageType.FILE,
                    'link': MessageType.LINK,
                    'card': MessageType.CARD,
                    'location': MessageType.LOCATION,
                    'system': MessageType.SYSTEM,
                    'revoke': MessageType.REVOKE,
                    'transfer': MessageType.TRANSFER,
                    'base': MessageType.SYSTEM,  # BaseMessage的type是'base'，但attr是'system'时应该是系统消息
                }
                message_type = type_mapping.get(msg.type, MessageType.UNKNOWN)
                api_logger.info(f"消息类型: {msg.type} -> {message_type}")
            
            # 特殊处理：如果type是'base'但attr是'system'，则应该是系统消息
            if hasattr(msg, 'attr') and msg.attr == 'system':
                message_type = MessageType.SYSTEM
                api_logger.info(f"根据attr属性修正消息类型: {msg.attr} -> {message_type}")
            
            # 判断聊天类型
            chat_type = ChatType.GROUP
            if hasattr(msg, 'chat_type'):
                chat_type = ChatType.GROUP if msg.chat_type == 'group' else ChatType.FRIEND
                api_logger.info(f"聊天类型: {msg.chat_type} -> {chat_type}")
            
            # 获取基本信息
            content = getattr(msg, 'content', '')
            sender_name = getattr(msg, 'sender', '') or getattr(msg, 'nickname', '')
            
            # 特殊处理：语音消息转文字
            if message_type == MessageType.VOICE and hasattr(msg, 'to_text'):
                try:
                    api_logger.info(f"检测到语音消息，原始content: {content}")
                    api_logger.info("开始调用语音转文字功能")
                    voice_to_text_result = msg.to_text()
                    
                    # 检查返回结果
                    if hasattr(voice_to_text_result, 'is_success') and voice_to_text_result.is_success:
                        # WxResponse.success() 的情况
                        converted_text = voice_to_text_result.data if hasattr(voice_to_text_result, 'data') else str(voice_to_text_result)
                        if converted_text and converted_text.strip():
                            content = converted_text
                            api_logger.info(f"语音转文字成功: {content}")
                        else:
                            api_logger.warning("语音转文字返回空内容")
                    elif isinstance(voice_to_text_result, str) and voice_to_text_result.strip():
                        # 直接返回字符串的情况
                        content = voice_to_text_result
                        api_logger.info(f"语音转文字成功: {content}")
                    else:
                        api_logger.warning(f"语音转文字失败，使用原始内容: {voice_to_text_result}")
                except Exception as voice_e:
                    api_logger.error(f"语音转文字过程中出现异常: {voice_e}")
                    # 如果转换失败，保持原始内容
            
            # 特殊处理：图片和文件消息下载以及文字提取
            downloaded_file_path = None
            extracted_text = ''
            text_extracted = False  # 标记是否已经执行过文字提取
            
            # 检查是否需要处理图片（保存或提取文字）
            need_save_image = message_type == MessageType.IMAGE and self.save_images and hasattr(msg, 'download')
            need_extract_text = message_type == MessageType.IMAGE and self.extract_text_from_images and hasattr(msg, 'download')
            
            if need_save_image or need_extract_text:
                # 检查群组配置，确认是否应该保存图片/提取文字
                if self._should_save_for_group(chat_id):
                    try:
                        if need_save_image and need_extract_text:
                            # 同时启用保存图片和提取文字，合并UI操作
                            api_logger.info(f"检测到图片消息，需要保存图片和提取文字，群组 {chat_id} 允许操作，开始处理")
                            
                            # 使用download_and_extract_text方法合并操作
                            try:
                                if hasattr(msg, 'download_and_extract_text'):
                                    result = msg.download_and_extract_text(dir_path=str(self.image_save_path), timeout=30)
                                    
                                    # 检查返回结果类型
                                    from wxauto.param import WxResponse
                                    if isinstance(result, tuple) and len(result) == 2:
                                        # 成功返回 (文件路径, 提取的文字)
                                        downloaded_file_path, extracted_text = result
                                        downloaded_file_path = str(downloaded_file_path) if downloaded_file_path else None
                                        text_extracted = True  # 标记已执行提取操作
                                        
                                        if downloaded_file_path:
                                            api_logger.info(f"图片下载成功: {downloaded_file_path}")
                                        if extracted_text:
                                            api_logger.info(f"成功提取图片文字: {extracted_text[:50]}...")
                                        else:
                                            api_logger.warning("提取图片文字失败或未找到文字")
                                        
                                        # 格式化content（使用 JSON 以便 OCR 中含引号等字符时仍可正确解析）
                                        if downloaded_file_path:
                                            content = downloaded_file_path
                                            if extracted_text:
                                                content = f"{downloaded_file_path} {json.dumps({'text': extracted_text}, ensure_ascii=False)}"
                                        elif extracted_text:
                                            content = f"[图片消息] {json.dumps({'text': extracted_text}, ensure_ascii=False)}"
                                    elif isinstance(result, WxResponse) and not result:
                                        # 失败返回WxResponse.failure
                                        api_logger.warning(f"下载并提取文字失败: {result.message if hasattr(result, 'message') else '未知错误'}")
                                    else:
                                        api_logger.warning(f"download_and_extract_text返回了意外的结果类型: {type(result)}")
                                else:
                                    # 如果msg没有download_and_extract_text方法，回退到原来的方式
                                    api_logger.warning("消息对象没有download_and_extract_text方法，回退到分别调用")
                                    # 先保存图片
                                    download_result = msg.download(dir_path=str(self.image_save_path), timeout=30)
                                    if isinstance(download_result, (str, Path)) and str(download_result):
                                        downloaded_file_path = str(download_result)
                                        api_logger.info(f"图片下载成功: {downloaded_file_path}")
                                        content = downloaded_file_path
                                    else:
                                        api_logger.warning(f"图片下载失败: {download_result}")
                            except Exception as e:
                                api_logger.error(f"下载并提取文字过程中出现异常: {e}", exc_info=True)
                                
                        elif need_save_image:
                            # 只保存图片
                            api_logger.info(f"检测到图片消息且配置为保存图片，群组 {chat_id} 允许保存，开始下载")
                            download_result = msg.download(dir_path=str(self.image_save_path), timeout=30)
                            
                            if isinstance(download_result, (str, Path)) and str(download_result):
                                downloaded_file_path = str(download_result)
                                content = downloaded_file_path
                                api_logger.info(f"图片下载成功: {downloaded_file_path}")
                            else:
                                api_logger.warning(f"图片下载失败: {download_result}")
                                
                    except Exception as image_e:
                        api_logger.error(f"图片下载过程中出现异常: {image_e}")
                else:
                    api_logger.info(f"群组 {chat_id} 未配置保存消息，跳过图片处理")
        
                # 只在前面没有执行过提取操作时才执行提取文字
                if need_extract_text and not text_extracted:
                    # 只提取文字
                    api_logger.info(f"检测到图片消息且配置为提取文字，群组 {chat_id} 允许操作，开始提取")
                    
                    try:
                        # 使用ImageMessage的extract_text方法提取文字
                        if hasattr(msg, 'extract_text'):
                            result = msg.extract_text(timeout=10)
                            
                            # 检查返回结果类型：成功返回字符串，失败返回WxResponse
                            if isinstance(result, str) and result:
                                api_logger.info(f"成功提取图片文字: {result[:50]}...")
                                content = f"[图片消息] {json.dumps({'text': result}, ensure_ascii=False)}"
                            elif isinstance(result, WxResponse):
                                api_logger.warning(f"提取图片文字失败: {result.message}")
                            else:
                                api_logger.warning("提取图片文字失败或未找到文字")
                        else:
                            api_logger.warning("图片消息对象不支持extract_text方法")
                    except Exception as text_e:
                        api_logger.error(f"提取图片文字过程中出现异常: {text_e}", exc_info=True)
                                
            
            elif message_type == MessageType.VIDEO and self.save_images and hasattr(msg, 'download'):
                # 与「保存图片」共用配置与目录：复用 MediaMessage.download（视频为 视频_yyyyMMddHHmmss.mp4）
                if self._should_save_for_group(chat_id):
                    try:
                        api_logger.info(
                            f"检测到视频消息且已开启保存图片（同时保存视频），群组 {chat_id} 允许保存，开始下载"
                        )
                        download_result = msg.download(dir_path=str(self.image_save_path), timeout=30)
                        if isinstance(download_result, (str, Path)) and str(download_result):
                            downloaded_file_path = str(download_result)
                            content = downloaded_file_path
                            api_logger.info(f"视频下载成功: {downloaded_file_path}")
                        else:
                            api_logger.warning(f"视频下载失败: {download_result}")
                    except Exception as video_e:
                        api_logger.error(f"视频下载过程中出现异常: {video_e}")
                else:
                    api_logger.info(f"群组 {chat_id} 未配置保存消息，跳过视频下载")
            
            elif message_type == MessageType.FILE and self.save_files and hasattr(msg, 'download'):
                # 检查群组配置，确认是否应该保存文件
                if self._should_save_for_group(chat_id):
                    try:
                        api_logger.info(f"检测到文件消息且配置为保存文件，群组 {chat_id} 允许保存，开始下载")
                        download_result = msg.download(dir_path=str(self.file_save_path), force_click=True, timeout=30)
                        
                        # 检查下载结果
                        if isinstance(download_result, (str, Path)) and str(download_result):
                            # 直接返回路径的情况
                            downloaded_file_path = str(download_result)
                            content = downloaded_file_path
                            api_logger.info(f"文件下载成功: {downloaded_file_path}")
                        else:
                            api_logger.warning(f"文件下载失败: {download_result}")
                    except Exception as file_e:
                        api_logger.error(f"文件下载过程中出现异常: {file_e}")
                else:
                    api_logger.info(f"群组 {chat_id} 未配置保存消息，跳过文件下载")
            
            # 转账消息：群组开启自动接收转账时执行收款
            transfer_auto_received = False
            if message_type == MessageType.TRANSFER and self._should_auto_accept_transfer_for_group(chat_id):
                if hasattr(msg, 'accept_receive'):
                    try:
                        api_logger.info(f"群组 {chat_id} 已开启自动接收转账，执行收款")
                        result = msg.accept_receive(timeout=10)
                        transfer_auto_received = getattr(result, 'is_success', False) if result is not None else False
                        if transfer_auto_received:
                            api_logger.info("转账收款成功")
                        else:
                            api_logger.warning(f"转账收款失败: {getattr(result, 'message', '未知') if result else '无返回'}")
                    except Exception as e:
                        api_logger.error(f"自动接收转账异常: {e}", exc_info=True)
                else:
                    api_logger.warning("消息对象不支持 accept_receive")
            
            api_logger.info(f"消息内容: {content}")
            api_logger.info(f"发送者: {sender_name}")
            
            # 创建MessageCreate对象
            extra_data = {
                'wxauto_type': getattr(msg, 'type', ''),
                'wxauto_attr': getattr(msg, 'attr', ''),
                'original_msg': str(msg),
                'original_chat': str(chat),
                'voice_converted': message_type == MessageType.VOICE,  # 标记是否为语音转换的消息
                'wxauto_version': '3.9.12'  # 标记版本
            }
            
            if message_type == MessageType.TRANSFER:
                extra_data['transfer_auto_received'] = transfer_auto_received
            
            # 如果有下载的文件，添加到extra_data中
            if downloaded_file_path:
                extra_data['downloaded_file_path'] = downloaded_file_path
                extra_data['file_downloaded'] = True
                api_logger.info(f"文件下载信息已添加到消息数据中: {downloaded_file_path}")
            
            message_create = MessageCreate(
                content=content,
                message_type=message_type,
                chat_id=chat_id,
                chat_name=chat_name,
                chat_type=chat_type,
                sender_id=sender_name,
                sender_name=sender_name,
                timestamp=datetime.now(timezone.utc),
                direction=MessageDirection.INCOMING,
                config_id=self.config_id,
                extra_data=extra_data
            )
            
            api_logger.info(f"成功创建MessageCreate对象: {message_create}")
            return message_create
            
        except Exception as e:
            api_logger.error(f"转换wxauto3消息格式失败: {e}")
            api_logger.error(f"错误详情 - msg: {msg}, chat: {chat}")
            api_logger.error(f"错误类型: {type(e)}, 错误信息: {str(e)}")
            return None

    def _convert_wxauto4_message_to_internal(self, msg, chat) -> Optional[MessageCreate]:
        """转换wxauto4消息为内部格式"""
        try:
            # 添加详细的调试日志
            api_logger.info(f"开始转换wxauto4消息，msg类型: {type(msg)}, chat类型: {type(chat)}")
            api_logger.info(f"msg对象: {msg}")
            api_logger.info(f"chat对象: {chat}")
            
            # 处理chat参数 - wxauto4的Chat对象
            chat_id = ""
            chat_name = ""
            if hasattr(chat, 'who'):
                # wxauto4的Chat对象有who属性
                chat_id = str(chat.who)
                chat_name = str(chat.who)
                api_logger.info(f"从wxauto4 Chat对象获取名称: {chat_name}")
            elif hasattr(chat, 'nickname'):
                # 备用方案
                chat_id = str(chat.nickname)
                chat_name = str(chat.nickname)
                api_logger.info(f"从wxauto4 Chat对象nickname获取名称: {chat_name}")
            elif hasattr(chat, '__str__'):
                # 尝试从字符串表示中提取名称
                chat_str = str(chat)
                # 尝试从格式中提取名称
                import re
                match = re.search(r'Chat object\("([^"]+)"\)', chat_str)
                if match:
                    chat_name = match.group(1)
                    chat_id = chat_name
                    api_logger.info(f"从Chat对象字符串中提取名称: {chat_name}")
                else:
                    chat_id = chat_str
                    chat_name = chat_str
                    api_logger.info(f"无法提取Chat名称，使用完整字符串: {chat_str}")
            elif isinstance(chat, str):
                # 如果已经是字符串
                chat_id = chat
                chat_name = chat
                api_logger.info(f"chat是字符串: {chat}")
            else:
                # 尝试转换为字符串
                chat_id = str(chat)
                chat_name = str(chat)
                api_logger.info(f"将chat转换为字符串: {chat_name}")
            
            # 判断消息类型 - wxauto4可能有不同的类型系统
            message_type = MessageType.TEXT
            if hasattr(msg, 'type'):
                type_mapping = {
                    'text': MessageType.TEXT,
                    'image': MessageType.IMAGE,
                    'voice': MessageType.VOICE,
                    'video': MessageType.VIDEO,
                    'file': MessageType.FILE,
                    'link': MessageType.LINK,
                    'card': MessageType.CARD,
                    'location': MessageType.LOCATION,
                    'system': MessageType.SYSTEM,
                    'revoke': MessageType.REVOKE,
                    'red_packet': MessageType.RED_PACKET,
                    'transfer': MessageType.TRANSFER,
                    'base': MessageType.SYSTEM,
                }
                message_type = type_mapping.get(msg.type, MessageType.UNKNOWN)
                api_logger.info(f"wxauto4消息类型: {msg.type} -> {message_type}")
            
            # 特殊处理：如果type是'base'但attr是'system'，则应该是系统消息
            if hasattr(msg, 'attr') and msg.attr == 'system':
                message_type = MessageType.SYSTEM
                api_logger.info(f"根据attr属性修正消息类型: {msg.attr} -> {message_type}")
            
            # 会话类型：wxauto4 消息对象通常无 chat_type，从 Chat.ChatInfo()（同 ChatBox.get_info）读取
            chat_type = ChatType.FRIEND
            wx4_chat_info = None
            chat_info_fn = getattr(chat, "ChatInfo", None)
            if callable(chat_info_fn):
                try:
                    wx4_chat_info = chat_info_fn()
                except Exception as e:
                    api_logger.debug(f"wxauto4 Chat.ChatInfo 调用失败: {e}")
            if isinstance(wx4_chat_info, dict):
                ct = (wx4_chat_info.get("chat_type") or "").strip().lower()
                if ct == "group":
                    chat_type = ChatType.GROUP
                else:
                    chat_type = ChatType.FRIEND
                api_logger.info(
                    f"wxauto4 ChatInfo chat_type={wx4_chat_info.get('chat_type')!r} -> {chat_type}"
                )
            elif hasattr(msg, "chat_type"):
                chat_type = ChatType.GROUP if msg.chat_type == "group" else ChatType.FRIEND
                api_logger.info(f"聊天类型(msg.chat_type): {msg.chat_type} -> {chat_type}")
            else:
                api_logger.info(f"未取到 ChatInfo/msg.chat_type，默认 chat_type={chat_type}")
            
            # 获取基本信息
            content = getattr(msg, 'content', '')
            sender_name = getattr(msg, 'sender', '') or getattr(msg, 'nickname', '')
            
            # 如果sender_name为空，根据direction判断
            if not sender_name:
                direction_value = getattr(msg, 'direction', '')
                if direction_value == 'right':
                    sender_name = 'self'
                    api_logger.info(f"根据direction='right'设置sender_name为'self'")
            
            # 特殊处理：语音消息转文字 - wxauto4可能有不同的方法
            if message_type == MessageType.VOICE and hasattr(msg, 'to_text'):
                try:
                    api_logger.info(f"检测到语音消息，原始content: {content}")
                    api_logger.info("开始调用语音转文字功能")
                    voice_to_text_result = msg.to_text()
                    
                    # 检查返回结果
                    if hasattr(voice_to_text_result, 'is_success') and voice_to_text_result.is_success:
                        # WxResponse.success() 的情况
                        converted_text = voice_to_text_result.data if hasattr(voice_to_text_result, 'data') else str(voice_to_text_result)
                        if converted_text and converted_text.strip():
                            content = converted_text
                            api_logger.info(f"语音转文字成功: {content}")
                        else:
                            api_logger.warning("语音转文字返回空内容")
                    elif isinstance(voice_to_text_result, str) and voice_to_text_result.strip():
                        # 直接返回字符串的情况
                        content = voice_to_text_result
                        api_logger.info(f"语音转文字成功: {content}")
                    else:
                        api_logger.warning(f"语音转文字失败，使用原始内容: {voice_to_text_result}")
                except Exception as voice_e:
                    api_logger.error(f"语音转文字过程中出现异常: {voice_e}")
                    # 如果转换失败，保持原始内容
            
            # 特殊处理：图片和文件消息下载以及文字提取 - wxauto4（Qt）走 ImageMessage 原生方法
            downloaded_file_path = None
            extracted_text = ''

            # 检查是否需要处理图片（保存或提取文字）
            need_save_image = message_type == MessageType.IMAGE and self.save_images and hasattr(msg, 'download')
            need_extract_text = message_type == MessageType.IMAGE and self.extract_text_from_images and hasattr(msg, 'download')
            
            if need_save_image or need_extract_text:
                from wxauto4.param import WxResponse as Wx4Response
                # 检查群组配置，确认是否应该保存图片/提取文字
                if self._should_save_for_group(chat_id):
                    try:
                        if need_save_image and need_extract_text:
                            # 同时启用保存图片和提取文字，合并UI操作
                            api_logger.info(f"检测到图片消息，需要保存图片和提取文字，群组 {chat_id} 允许操作，开始处理")
                            
                            # 使用download_and_extract_text方法合并操作
                            try:
                                if hasattr(msg, 'download_and_extract_text'):
                                    result = msg.download_and_extract_text(dir_path=str(self.image_save_path), timeout=30)
                                    
                                    # 检查返回结果类型
                                    if isinstance(result, tuple) and len(result) == 2:
                                        # 成功返回 (文件路径, 提取的文字)
                                        downloaded_file_path, extracted_text = result
                                        downloaded_file_path = str(downloaded_file_path) if downloaded_file_path else None
                                        
                                        if downloaded_file_path:
                                            api_logger.info(f"图片下载成功: {downloaded_file_path}")
                                        if extracted_text:
                                            api_logger.info(f"成功提取图片文字: {extracted_text[:50]}...")
                                        else:
                                            api_logger.warning("提取图片文字失败或未找到文字")
                                        
                                        # 格式化content（使用 JSON 以便 OCR 中含引号等字符时仍可正确解析）
                                        if downloaded_file_path:
                                            content = downloaded_file_path
                                            if extracted_text:
                                                content = f"{downloaded_file_path} {json.dumps({'text': extracted_text}, ensure_ascii=False)}"
                                        elif extracted_text:
                                            content = f"[图片消息] {json.dumps({'text': extracted_text}, ensure_ascii=False)}"
                                    elif isinstance(result, Wx4Response) and not result:
                                        # 失败返回 WxResponse.failure（wxauto4）
                                        api_logger.warning(f"下载并提取文字失败: {result.message if hasattr(result, 'message') else '未知错误'}")
                                    else:
                                        api_logger.warning(f"download_and_extract_text返回了意外的结果类型: {type(result)}")
                                else:
                                    # 如果msg没有download_and_extract_text方法，回退到原来的方式
                                    api_logger.warning("消息对象没有download_and_extract_text方法，回退到分别调用")
                                    # 先保存图片
                                    download_result = msg.download(dir_path=str(self.image_save_path), timeout=30)
                                    if isinstance(download_result, (str, Path)) and str(download_result):
                                        downloaded_file_path = str(download_result)
                                        api_logger.info(f"图片下载成功: {downloaded_file_path}")
                                        content = downloaded_file_path
                                    else:
                                        api_logger.warning(f"图片下载失败: {download_result}")
                            except Exception as e:
                                api_logger.error(f"下载并提取文字过程中出现异常: {e}", exc_info=True)
                                
                        elif need_save_image:
                            # 只保存图片
                            api_logger.info(f"检测到图片消息且配置为保存图片，群组 {chat_id} 允许保存，开始下载")
                            download_result = msg.download(dir_path=str(self.image_save_path), timeout=30)
                            
                            if isinstance(download_result, (str, Path)) and str(download_result):
                                downloaded_file_path = str(download_result)
                                content = downloaded_file_path
                                api_logger.info(f"图片下载成功: {downloaded_file_path}")
                            else:
                                api_logger.warning(f"图片下载失败: {download_result}")
                                
                        elif need_extract_text:
                            # 只提取文字
                            api_logger.info(f"检测到图片消息且配置为提取文字，群组 {chat_id} 允许操作，开始提取")
                            
                            try:
                                if hasattr(msg, 'extract_text'):
                                    result = msg.extract_text(timeout=10)
                                    if isinstance(result, str) and result.strip():
                                        extracted_text = result.strip()
                                        api_logger.info(f"成功提取图片文字: {extracted_text[:50]}...")
                                        content = f"[图片消息] {json.dumps({'text': extracted_text}, ensure_ascii=False)}"
                                    elif isinstance(result, Wx4Response) and not result:
                                        api_logger.warning(f"提取文字失败: {result.message if hasattr(result, 'message') else '未知错误'}")
                                    else:
                                        api_logger.warning("extract_text 返回空或未找到文字")
                                else:
                                    api_logger.warning("图片消息对象不支持 extract_text 方法")
                            except Exception as text_e:
                                api_logger.error(f"提取图片文字过程中出现异常: {text_e}")
                                
                    except Exception as image_e:
                        api_logger.error(f"图片处理过程中出现异常: {image_e}")
                else:
                    api_logger.info(f"群组 {chat_id} 未配置保存消息，跳过图片处理")
            
            elif message_type == MessageType.VIDEO and self.save_images and hasattr(msg, 'download'):
                # 与 wxauto3 转换路径一致：与「保存图片」共用开关与目录
                if self._should_save_for_group(chat_id):
                    try:
                        api_logger.info(
                            f"检测到视频消息且已开启保存图片（同时保存视频），群组 {chat_id} 允许保存，开始下载"
                        )
                        download_result = msg.download(dir_path=str(self.image_save_path), timeout=30)
                        if isinstance(download_result, (str, Path)) and str(download_result):
                            downloaded_file_path = str(download_result)
                            content = downloaded_file_path
                            api_logger.info(f"视频下载成功: {downloaded_file_path}")
                        else:
                            api_logger.warning(f"视频下载失败: {download_result}")
                    except Exception as video_e:
                        api_logger.error(f"视频下载过程中出现异常: {video_e}")
                else:
                    api_logger.info(f"群组 {chat_id} 未配置保存消息，跳过视频下载")
            
            elif message_type == MessageType.FILE and self.save_files and hasattr(msg, 'download'):
                # 检查群组配置，确认是否应该保存文件
                if self._should_save_for_group(chat_id):
                    try:
                        api_logger.info(f"检测到文件消息且配置为保存文件，群组 {chat_id} 允许保存，开始下载")
                        download_result = msg.download(dir_path=str(self.file_save_path), force_click=True, timeout=30)
                        
                        # 检查下载结果
                        if isinstance(download_result, (str, Path)) and str(download_result):
                            # 直接返回路径的情况
                            downloaded_file_path = str(download_result)
                            content = downloaded_file_path
                            api_logger.info(f"文件下载成功: {downloaded_file_path}")
                        else:
                            api_logger.warning(f"文件下载失败: {download_result}")
                    except Exception as file_e:
                        api_logger.error(f"文件下载过程中出现异常: {file_e}")
                else:
                    api_logger.info(f"群组 {chat_id} 未配置保存消息，跳过文件下载")
            
            # 红包消息：群组开启自动抢红包时执行抢红包
            red_packet_grabbed = False
            if message_type == MessageType.RED_PACKET and self._should_auto_grab_red_packet_for_group(chat_id):
                if hasattr(msg, 'grab_red_packet'):
                    try:
                        api_logger.info(f"群组 {chat_id} 已开启自动抢红包，执行抢红包")
                        result = msg.grab_red_packet(timeout=5)
                        red_packet_grabbed = getattr(result, 'is_success', False) if result is not None else False
                        if red_packet_grabbed:
                            api_logger.info("红包抢取成功")
                        else:
                            api_logger.warning(f"红包抢取失败: {getattr(result, 'message', '未知') if result else '无返回'}")
                    except Exception as e:
                        api_logger.error(f"自动抢红包异常: {e}", exc_info=True)
                else:
                    api_logger.warning("消息对象不支持 grab_red_packet")
            
            # 转账消息：群组开启自动接收转账时执行收款
            transfer_auto_received = False
            if message_type == MessageType.TRANSFER and self._should_auto_accept_transfer_for_group(chat_id):
                if hasattr(msg, 'accept_receive'):
                    try:
                        api_logger.info(f"群组 {chat_id} 已开启自动接收转账，执行收款")
                        result = msg.accept_receive(timeout=10)
                        transfer_auto_received = getattr(result, 'is_success', False) if result is not None else False
                        if transfer_auto_received:
                            api_logger.info("转账收款成功")
                        else:
                            api_logger.warning(f"转账收款失败: {getattr(result, 'message', '未知') if result else '无返回'}")
                    except Exception as e:
                        api_logger.error(f"自动接收转账异常: {e}", exc_info=True)
                else:
                    api_logger.warning("消息对象不支持 accept_receive")
            
            api_logger.info(f"消息内容: {content}")
            api_logger.info(f"发送者: {sender_name}")

            sender_wxid = (getattr(msg, "sender_wxid", "") or "").strip()
            msg_attr = getattr(msg, "attr", "") or ""
            if (
                chat_type == ChatType.FRIEND
                and msg_attr == "friend"
                and not sender_wxid
                and sender_name in ("friend", "")
                and chat_name
            ):
                sender_name = chat_name
                api_logger.info(f"私聊对方消息：发送者使用会话名 chat_name={chat_name!r}")

            if sender_wxid:
                sender_id = sender_wxid
            else:
                sender_id = sender_name
            
            # 创建MessageCreate对象
            extra_data = {
                'wxauto_type': getattr(msg, 'type', ''),
                'wxauto_attr': getattr(msg, 'attr', ''),
                'original_msg': str(msg),
                'original_chat': str(chat),
                'voice_converted': message_type == MessageType.VOICE,  # 标记是否为语音转换的消息
                'wxauto_version': '4.x'  # 标记版本
            }
            
            if message_type == MessageType.RED_PACKET:
                extra_data['red_packet_grabbed'] = red_packet_grabbed
            if message_type == MessageType.TRANSFER:
                extra_data['transfer_auto_received'] = transfer_auto_received
            
            # 如果有下载的文件，添加到extra_data中
            if downloaded_file_path:
                extra_data['downloaded_file_path'] = downloaded_file_path
                extra_data['file_downloaded'] = True
                api_logger.info(f"文件下载信息已添加到消息数据中: {downloaded_file_path}")
            
            message_create = MessageCreate(
                content=content,
                message_type=message_type,
                chat_id=chat_id,
                chat_name=chat_name,
                chat_type=chat_type,
                sender_id=sender_id,
                sender_name=sender_name,
                timestamp=datetime.now(timezone.utc),
                direction=MessageDirection.INCOMING,
                config_id=self.config_id,
                extra_data=extra_data
            )
            
            api_logger.info(f"成功创建MessageCreate对象: {message_create}")
            return message_create
            
        except Exception as e:
            api_logger.error(f"转换wxauto4消息格式失败: {e}")
            api_logger.error(f"错误详情 - msg: {msg}, chat: {chat}")
            api_logger.error(f"错误类型: {type(e)}, 错误信息: {str(e)}")
            return None
    
    # 群组和好友管理
    
    def get_groups(self) -> List[GroupBase]:
        """获取群组列表"""
        groups = []
        
        if not self._check_ready():
            return groups
        
        try:
            # wxauto获取群聊列表的方法可能不同
            # 这里需要根据实际wxauto API调整
            group_list = []  # self.wx.GetChatList() 或类似方法
            
            for group_info in group_list:
                group = GroupBase(
                    group_id=group_info.get('id', ''),
                    group_name=group_info.get('name', ''),
                    nickname=group_info.get('nickname'),
                    description=group_info.get('description'),
                    avatar_url=group_info.get('avatar'),
                    member_count=group_info.get('member_count', 0),
                    owner_id=group_info.get('owner_id'),
                    owner_name=group_info.get('owner_name')
                )
                groups.append(group)
            
        except Exception as e:
            api_logger.error(f"获取群组列表失败: {e}")
        
        return groups
    
    def get_group_names(self) -> List[str]:
        """获取所有群组/私聊名称 - 适配两个版本"""
        if not self._check_ready():
            return []
        
        try:
            if self._is_wxauto4():
                # wxauto4使用GetSession方法获取会话列表
                sessions = self.wx.GetSession()
                chat_names = []
                for session in sessions:
                    nm = getattr(session, "name", None)
                    if nm:
                        chat_names.append(str(nm).strip())
                    else:
                        raw = getattr(session, "content", None) or ""
                        line = str(raw).split("\n")[0].strip()
                        if line:
                            chat_names.append(line)
                api_logger.info(f"wxauto4获取到 {len(chat_names)} 个会话")
                return chat_names
            else:
                # wxauto3使用GetAllChatNames方法
                if hasattr(self.wx, 'GetAllChatNames'):
                    chat_names = self.wx.GetAllChatNames()
                    api_logger.info(f"wxauto3获取到 {len(chat_names)} 个聊天")
                    return chat_names
                else:
                    # 备用方案：使用GetSession
                    sessions = self.wx.GetSession()
                    chat_names = [session.name for session in sessions]
                    api_logger.info(f"wxauto3备用方案获取到 {len(chat_names)} 个会话")
                    return chat_names
            
        except Exception as e:
            api_logger.error(f"获取群组/私聊名称失败: {e}")
            return []

    def _get_sessionbox(self):
        """wxauto3: core.sessionbox；wxauto4: SessionBox（_session_api）。"""
        if not self.wx:
            return None
        if self._is_wxauto4():
            return getattr(self.wx, "SessionBox", None)
        core = getattr(self.wx, "core", None)
        return getattr(core, "sessionbox", None) if core else None

    def _session_go_top(self, sb) -> None:
        if sb is None:
            return
        try:
            sb.go_top()
            time.sleep(0.3)
        except Exception as e:
            api_logger.warning(f"go_top 会话列表失败: {e}")

    def _session_roll_down(self, sb) -> None:
        if sb is None:
            return
        try:
            if self._is_wxauto4():
                sb.roll_down(5)
            else:
                sb.roll_down(
                    ratioX=0.5,
                    ratioY=0.5,
                    wheelTimes=8,
                    interval=0.1,
                    waitTime=0.5,
                )
        except Exception as e:
            api_logger.warning(f"roll_down 会话列表失败: {e}")

    def _normalize_session_row(self, session) -> Optional[Dict[str, Any]]:
        """将 wxauto SessionElement 转为与 chat_session_catalog 一致的字典（无 id）。"""
        from utils.chat_session_catalog import compute_session_sig

        try:
            if self._is_wxauto4():
                from wxauto4.ui.sessionbox import (
                    is_folded_session_row_name,
                    parse_session_row_text,
                )

                raw_full = str(getattr(session, "raw", "") or "")
                parsed = parse_session_row_text(raw_full) if raw_full.strip() else {}

                display_name = str(parsed.get("name") or getattr(session, "name", "") or "").strip()
                preview_raw = parsed.get("content")
                if preview_raw is None or preview_raw == "":
                    preview_val = getattr(session, "content", None)
                    preview_raw = preview_val
                preview = (
                    None
                    if preview_raw is None
                    else (str(preview_raw).strip() or None)
                )
                time_str = parsed.get("time")
                if not time_str:
                    time_val = getattr(session, "time", None)
                    time_str = (
                        None
                        if time_val is None
                        else (str(time_val).strip() or None)
                    )
                ismute = bool(parsed.get("ismute", getattr(session, "ismute", False)))
                isnew = bool(parsed.get("isnew", getattr(session, "isnew", False)))
                new_count = int(parsed.get("new_count", getattr(session, "new_count", 0) or 0) or 0)

                if is_folded_session_row_name(display_name) or not display_name:
                    return None

                sig = compute_session_sig(
                    display_name,
                    time_str,
                    preview,
                    raw_fallback=raw_full or None,
                )
                info = getattr(session, "info", None) or {}
                return {
                    "display_name": display_name,
                    "time": time_str,
                    "preview": preview,
                    "ismute": ismute,
                    "isnew": isnew,
                    "new_count": new_count,
                    "sig": sig,
                    "tags": [],
                    "raw": {"raw": raw_full, "parsed": parsed or info},
                    "source": "wxauto4",
                }
            # wxauto3
            try:
                if hasattr(session, "control") and session.control.BoundingRectangle.height() == 0:
                    return None
            except Exception:
                pass
            name = getattr(session, "name", None)
            name = "" if name is None else str(name).strip()
            time_str = getattr(session, "time", None)
            time_str = None if time_str is None else str(time_str).strip()
            content = getattr(session, "content", None)
            content = None if content is None else str(content).strip()
            ismute = bool(getattr(session, "ismute", False))
            isnew = bool(getattr(session, "isnew", False))
            new_count = int(getattr(session, "new_count", 0) or 0)
            sig = compute_session_sig(name, time_str, content)
            return {
                "display_name": name,
                "time": time_str,
                "preview": content,
                "ismute": ismute,
                "isnew": isnew,
                "new_count": new_count,
                "sig": sig,
                "tags": [],
                "raw": getattr(session, "info", None) or {},
                "source": "wxauto3",
            }
        except Exception as e:
            api_logger.debug(f"规范化会话行失败: {e}")
            return None

    def _get_normalized_visible_sessions(self) -> List[Dict[str, Any]]:
        if not self._check_ready():
            return []
        try:
            sessions = self.wx.GetSession()
        except Exception as e:
            api_logger.error(f"GetSession 失败: {e}")
            return []
        out: List[Dict[str, Any]] = []
        for s in sessions or []:
            row = self._normalize_session_row(s)
            if row and row.get("display_name"):
                out.append(row)
        return out

    def _with_wx_ui_lock(self, fn):
        wx_lock = getattr(self.wx, "_lock", None) if self.wx else None
        if wx_lock is not None:
            with wx_lock:
                return fn()
        return fn()

    def collect_chat_sessions_incremental(
        self,
        known_session_sigs: Optional[Set[str]],
        max_items: int,
        max_scroll_rounds: int,
        *,
        bottom_no_new_rounds: int = 3,
    ) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]], bool]:
        """
        自顶向下滚动采集增量前缀 head。
        停滚条件（满足其一）：
        1) 当前屏非空且每条 sig 均与缓存完全一致（整屏皆旧）；
        2) 连续 bottom_no_new_rounds 屏未向 head 新增任何 sig（视为滚到底部）。
        返回 (head, boundary_row_or_none, partial)。无 boundary 时 partial 通常为 True。
        known_session_sigs 为空时退化为全量采集。
        """
        if not self._check_ready():
            return [], None, True

        def _run():
            if not known_session_sigs:
                full, partial = self.collect_chat_sessions_full(max_items, max_scroll_rounds)
                return full, None, partial
            from utils.chat_session_catalog import page_sigs_all_in_known

            known = known_session_sigs
            sb = self._get_sessionbox()
            self._session_go_top(sb)
            head: List[Dict[str, Any]] = []
            head_sigs: Set[str] = set()
            no_new_rounds = 0
            for _ in range(max_scroll_rounds):
                page = self._get_normalized_visible_sessions()
                if not page:
                    time.sleep(0.15)
                    no_new_rounds += 1
                    if no_new_rounds >= bottom_no_new_rounds:
                        return head, None, True
                    self._session_roll_down(sb)
                    continue

                new_in_page = 0
                for entry in page:
                    sig = entry.get("sig")
                    if sig and sig in known:
                        continue
                    if sig in head_sigs:
                        continue
                    if sig:
                        head_sigs.add(sig)
                    head.append(entry)
                    new_in_page += 1
                    if len(head) >= max_items:
                        return head, None, True

                if page_sigs_all_in_known(page, known):
                    boundary = page[0]
                    return head, boundary, False

                if new_in_page == 0:
                    no_new_rounds += 1
                    if no_new_rounds >= bottom_no_new_rounds:
                        return head, None, True
                else:
                    no_new_rounds = 0

                self._session_roll_down(sb)
            return head, None, True

        return self._with_wx_ui_lock(_run)

    def collect_chat_sessions_full(
        self, max_items: int, max_scroll_rounds: int
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """滚动收集会话，顺序为首次见到的顺序；partial 表示是否因上限或未再出现新行而截断。"""
        if not self._check_ready():
            return [], True

        def _run():
            sb = self._get_sessionbox()
            self._session_go_top(sb)
            ordered: List[Dict[str, Any]] = []
            seen = set()
            no_new = 0
            for _ in range(max_scroll_rounds):
                page = self._get_normalized_visible_sessions()
                new_in_page = 0
                for entry in page:
                    sig = entry["sig"]
                    if sig in seen:
                        continue
                    seen.add(sig)
                    ordered.append(entry)
                    new_in_page += 1
                    if len(ordered) >= max_items:
                        return ordered, True
                if new_in_page == 0:
                    no_new += 1
                    if no_new >= 3:
                        break
                else:
                    no_new = 0
                self._session_roll_down(sb)
            partial = len(ordered) >= max_items
            return ordered, partial

        return self._with_wx_ui_lock(_run)

    def collect_contact_display_names(
        self, max_items: int, max_scroll_rounds: int
    ) -> Tuple[List[str], bool]:
        """从微信通讯录采集好友展示名（3.9 备注优先；4.x 列表项 Name）。"""
        if not self._check_ready():
            return [], True

        def _run():
            try:
                if self._is_wxauto4():
                    from wxauto4.ui.contacts_collect import collect_contact_display_names_4

                    api = getattr(self.wx, "_api", None)
                    if api is None:
                        return [], True
                    return collect_contact_display_names_4(
                        api, max_items, max_scroll_rounds
                    )
                from wxauto.ui.contacts_collect import collect_contact_display_names_39

                core = getattr(self.wx, "core", None)
                if core is None:
                    return [], True
                return collect_contact_display_names_39(
                    core, max_items, max_scroll_rounds
                )
            except Exception as e:
                api_logger.error(f"采集通讯录联系人失败: {e}", exc_info=True)
                return [], True

        return self._with_wx_ui_lock(_run)
    
    def get_group_members(self, group_id: str) -> List[GroupMember]:
        """获取群成员列表"""
        members = []
        
        if not self._check_ready():
            return members
        
        try:
            # wxauto获取群成员的方法
            # 这里需要根据实际wxauto API调整
            member_list = []  # self.wx.GetGroupMembers(group_id) 或类似方法
            
            for member_info in member_list:
                member = GroupMember(
                    member_id=member_info.get('id', ''),
                    member_name=member_info.get('name', ''),
                    nickname=member_info.get('nickname'),
                    avatar_url=member_info.get('avatar'),
                    role=GroupRole.MEMBER,  # 默认为普通成员
                    join_time=None,
                    last_speak_time=None,
                    message_count=0,
                    is_active=True
                )
                members.append(member)
            
        except Exception as e:
            api_logger.error(f"获取群成员列表失败: {e}")
        
        return members
    
    def get_group_members_by_name(self, group_name: str) -> List[str]:
        """根据群组/私聊名称获取所有成员名称列表
        
        Args:
            group_name: 群组/私聊名称
            
        Returns:
            List[str]: 成员名称列表
        """
        if not self._check_ready():
            raise Exception("微信未连接，请先连接微信")
        
        member_names = []
        
        try:
            core = self._get_wx_main()
            if core is None:
                raise Exception("无法获取微信主窗口 API")
            
            # 1. 切换到群组并获取 ChatBox
            chatbox = self.chat_with(group_name, exact=True)
            if not chatbox:
                raise Exception(f"无法切换到群组: {group_name}")
            
            time.sleep(0.5)
            
            # 2. 打开聊天信息窗口
            api_logger.debug(f"打开群组 {group_name} 的聊天信息窗口")
            chat_room_detail = chatbox._open_chat_more_info()
            if self._is_open_chat_detail_failure(chat_room_detail):
                err_detail = self._open_chat_detail_error_message(chat_room_detail)
                raise Exception(f"无法打开聊天信息窗口: {group_name}, {err_detail}")
            
            time.sleep(0.5)
            
            # 4. 获取成员控件列表
            api_logger.debug(f"获取群组 {group_name} 的成员列表")
            member_controls = chat_room_detail.get_group_members(control=True)
            if not member_controls:
                api_logger.warning(f"群组 {group_name} 没有成员或无法获取成员列表")
                chat_room_detail.close()
                return member_names
            
            # 5. 提取成员名称
            for member_control in member_controls:
                member_name = member_control.Name
                if member_name:
                    member_names.append(member_name)
            
            # 6. 关闭聊天信息窗口
            chat_room_detail.close()
            
            api_logger.info(f"成功获取群组 {group_name} 的 {len(member_names)} 个成员")
            
        except Exception as e:
            api_logger.error(f"获取群组 {group_name} 的成员列表失败: {e}")
            raise
        
        return member_names
    
    def remove_group_members(self, remove_request: GroupMemberRemove) -> GroupMemberRemoveResult:
        """移除群成员"""
        if not self._check_ready():
            return GroupMemberRemoveResult(
                success=False,
                total_members=0,
                success_count=0,
                failed_count=0,
                failed_members=[],
                error="微信未连接",
                timestamp=datetime.now(timezone.utc)
            )
        
        try:
            # 处理成员名称列表
            if isinstance(remove_request.member_names, str):
                member_names = [remove_request.member_names]
            else:
                member_names = remove_request.member_names
            
            total_members = len(member_names)
            
            result = self.wx.RemoveGroupMember(
                member_names=member_names,
                who=remove_request.chat_id,
                exact=remove_request.exact
            )
            
            # 解析 WxResponse 结果
            if result and result.is_success:
                # 解析成功和失败的成员信息
                success_count = 0
                failed_members = []
                message = result.get('message', '操作完成')
                
                # 尝试从消息中解析详细结果
                if '成功移出' in message:
                    try:
                        # 解析类似 "成功移出 2/3 个成员，失败的成员: user1" 的消息
                        import re
                        match = re.search(r'成功移出\s*(\d+)/(\d+)\s*个成员', message)
                        if match:
                            success_count = int(match.group(1))
                        
                        # 提取失败的成员
                        if '失败的成员:' in message:
                            failed_part = message.split('失败的成员:')[1].strip()
                            failed_members = [name.strip() for name in failed_part.split(',') if name.strip()]
                    except Exception as parse_e:
                        api_logger.warning(f"解析移除结果消息失败: {parse_e}")
                        # 如果解析失败，假设全部成功
                        success_count = total_members
                
                else:
                    # 如果没有详细信息，假设全部成功
                    success_count = total_members
                
                failed_count = total_members - success_count
                
                return GroupMemberRemoveResult(
                    success=True,
                    total_members=total_members,
                    success_count=success_count,
                    failed_count=failed_count,
                    failed_members=failed_members,
                    message=message,
                    error=None,
                    timestamp=datetime.now(timezone.utc)
                )
            else:
                # 操作失败
                error_message = result.get('message', '移除群成员失败') if result else '移除群成员失败'
                return GroupMemberRemoveResult(
                    success=False,
                    total_members=total_members,
                    success_count=0,
                    failed_count=total_members,
                    failed_members=member_names,
                    message=None,
                    error=error_message,
                    timestamp=datetime.now(timezone.utc)
                )
            
        except Exception as e:
            api_logger.error(f"移除群成员失败: {e}")
            return GroupMemberRemoveResult(
                success=False,
                total_members=len(member_names) if 'member_names' in locals() else 0,
                success_count=0,
                failed_count=len(member_names) if 'member_names' in locals() else 0,
                failed_members=member_names if 'member_names' in locals() else [],
                message=None,
                error=str(e),
                timestamp=datetime.now(timezone.utc)
            )
    
    def get_friends(self) -> List[Dict[str, Any]]:
        """获取好友列表"""
        friends = []
        
        if not self._check_ready():
            return friends
        
        try:
            # wxauto获取好友列表的方法
            # 这里需要根据实际wxauto API调整
            friend_list = []  # self.wx.GetFriends() 或类似方法
            
            for friend_info in friend_list:
                friend = {
                    'friend_id': friend_info.get('id', ''),
                    'friend_name': friend_info.get('name', ''),
                    'nickname': friend_info.get('nickname'),
                    'avatar_url': friend_info.get('avatar'),
                    'remark': friend_info.get('remark'),
                    'is_active': True
                }
                friends.append(friend)
            
        except Exception as e:
            api_logger.error(f"获取好友列表失败: {e}")
        
        return friends
    
    # 文件处理
    
    def download_file(self, file_url: str, save_path: Optional[str] = None) -> Optional[str]:
        """下载文件"""
        try:
            if not save_path:
                filename = f"file_{int(time.time() * 1000)}"
                save_path = self.file_save_path / filename
            
            # 这里需要实现文件下载逻辑
            # wxauto可能有相应的文件下载方法
            
            return str(save_path)
            
        except Exception as e:
            api_logger.error(f"下载文件失败: {e}")
            return None
    
    def save_image(self, image_data: bytes, filename: Optional[str] = None) -> Optional[str]:
        """保存图片"""
        try:
            if not filename:
                filename = f"image_{int(time.time() * 1000)}.jpg"
            
            save_path = self.image_save_path / filename
            
            with open(save_path, 'wb') as f:
                f.write(image_data)
            
            return str(save_path)
            
        except Exception as e:
            api_logger.error(f"保存图片失败: {e}")
            return None
    
    # 辅助方法
    
    def _check_ready(self) -> bool:
        """检查是否准备就绪"""
        return (self.wx is not None and 
                self.status == WeChatConnectionStatus.CONNECTED)
    
    def get_chat_list(self) -> List[Dict[str, Any]]:
        """获取聊天列表"""
        chat_list = []
        
        try:
            # 获取群聊
            groups = self.get_groups()
            for group in groups:
                chat_list.append({
                    'chat_id': group.group_id,
                    'chat_name': group.group_name,
                    'chat_type': ChatType.GROUP,
                    'member_count': group.member_count,
                    'avatar_url': group.avatar_url
                })
            
            # 获取好友
            friends = self.get_friends()
            for friend in friends:
                chat_list.append({
                    'chat_id': friend['friend_id'],
                    'chat_name': friend['friend_name'],
                    'chat_type': ChatType.FRIEND,
                    'avatar_url': friend['avatar_url']
                })
            
        except Exception as e:
            api_logger.error(f"获取聊天列表失败: {e}")
        
        return chat_list
    
    def heartbeat(self):
        """心跳检测"""
        if self._check_connection():
            self.last_heartbeat = datetime.now(timezone.utc)
            return True
        else:
            api_logger.warning("心跳检测失败，微信连接异常")
            self.status = WeChatConnectionStatus.ERROR
            return False


# 全局实例
wechat_wrapper = WeChatWrapper()