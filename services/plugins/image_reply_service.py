"""
图片回复服务 - 处理图片自动回复相关业务
"""
import os
import queue
import random
import threading
import time
from pathlib import Path
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session

from schemas.wechat import MessageSend, MessageType
from utils.config_manager import get_config_manager
from config.logging import api_logger


class ImageReplyService:
    """图片回复服务类"""
    
    # 支持的图片文件扩展名
    IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'}
    
    def __init__(self, db: Session):
        self.db = db
        
        # 任务队列，每个元素是一个包含任务信息的Dict
        # 使用两个队列：正常队列和重试队列，优先处理重试队列
        self.task_queue = queue.Queue()  # 正常任务队列
        self.retry_queue = queue.Queue()  # 重试任务队列（优先处理）
        
        # 处理线程锁
        self._lock = threading.Lock()
        self._processing = False
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        
        # 启动后台处理线程
        self._start_processing()
    
    def handleCommand(
        self, 
        context: Dict[str, Any],
        hasImageReply: str = "@{_sender_}",
        noImageReply: str = "@{_sender_}",
        sendNewImageFirst: int = 0
    ) -> Dict[str, Any]:
        """
        处理命令
        
        Args:
            context: 包含聊天信息的Dict，包含以下key：
                'user_id', 'group_id', 'group_name', 'message_content', 
                'keyword', 'message_timestamp', 'message_type', 'sender_id', 
                'sender_name', 'chat_type', 'direction'
            hasImageReply: 有图片时的回复内容（字符串），可包含 {_sender_} 变量
            noImageReply: 没有图片时的回复内容（字符串），可包含 {_sender_} 变量
            sendNewImageFirst: 是否先发送最新的图片（默认0发送最老的图片，1则发送最新的图片）
        
        Returns:
            处理结果Dict
        """
        try:
            group_name = context.get('group_name')
            sender_name = context.get('sender_name')
            
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            # 直接将任务放入队列，由job来处理图片是否存在判断
            self.task_queue.put({
                'type': 'process_image_request',
                'context': dict(context),  # 创建副本避免引用问题
                'has_image_reply': hasImageReply,
                'no_image_reply': noImageReply,
                'send_new_image_first': sendNewImageFirst
            })
            api_logger.info(f"[ImageReplyService] 已将图片处理任务加入队列，sender: {sender_name}, group: {group_name}")
            
            return {
                "success": True,
                "message": "任务已加入队列，等待处理"
            }
                    
        except Exception as e:
            api_logger.error(f"[ImageReplyService] handleCommand 异常: {str(e)}")
            import traceback
            api_logger.error(f"[ImageReplyService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def _get_image_save_path(self) -> Path:
        """获取图片保存路径"""
        try:
            config_manager = get_config_manager(self.db)
            # 优先从微信配置获取，如果没有则从企业微信配置获取
            image_path = config_manager.get_config(
                "wechat.image_save_path", 
                config_manager.get_config("wecom_third_party.image_save_path", "./uploads/images")
            )
            return Path(image_path)
        except Exception as e:
            api_logger.error(f"[ImageReplyService] 获取图片保存路径失败: {str(e)}")
            return Path("./uploads/images")
    
    def _get_images(self, image_path: Path) -> List[Path]:
        """
        获取图片目录下的所有图片文件，按修改时间排序（最老的在前）
        
        Args:
            image_path: 图片目录路径
        
        Returns:
            图片文件路径列表，按修改时间排序
        """
        try:
            if not image_path.exists() or not image_path.is_dir():
                api_logger.warning(f"[ImageReplyService] 图片目录不存在: {image_path}")
                return []
            
            images = []
            for file_path in image_path.iterdir():
                if file_path.is_file() and file_path.suffix.lower() in self.IMAGE_EXTENSIONS:
                    images.append(file_path)
            
            # 按修改时间排序（最老的在前）
            images.sort(key=lambda p: p.stat().st_mtime)
            
            return images
        except Exception as e:
            api_logger.error(f"[ImageReplyService] 获取图片列表失败: {str(e)}")
            return []
    
    def _start_processing(self):
        """启动后台处理线程"""
        with self._lock:
            if self._processing:
                return
            
            self._processing = True
            self._stop_event.clear()
            
            self._worker_thread = threading.Thread(
                target=self._processing_loop,
                daemon=True,
                name="ImageReplyProcessor"
            )
            self._worker_thread.start()
            api_logger.info("[ImageReplyService] 后台处理线程已启动")
    
    def _processing_loop(self):
        """处理循环 - 从队列中取出任务并处理"""
        api_logger.info("[ImageReplyService] 后台处理线程开始运行")
        
        while self._processing:
            try:
                # 优先从重试队列获取任务，如果没有则从正常队列获取
                task = None
                from_retry_queue = False
                
                try:
                    # 先尝试从重试队列获取（不阻塞）
                    task = self.retry_queue.get_nowait()
                    from_retry_queue = True
                except queue.Empty:
                    # 重试队列为空，从正常队列获取（阻塞等待，最多等待1秒）
                    try:
                        task = self.task_queue.get(timeout=1)
                        from_retry_queue = False
                    except queue.Empty:
                        continue
                
                if task:
                    # 处理任务
                    if task.get('type') == 'process_image_request':
                        self._process_image_request_task(task, from_retry_queue)
                    else:
                        api_logger.warning(f"[ImageReplyService] 未知任务类型: {task.get('type')}")
                    
                    # 标记任务完成
                    if from_retry_queue:
                        self.retry_queue.task_done()
                    else:
                        self.task_queue.task_done()
                
            except Exception as e:
                api_logger.error(f"[ImageReplyService] 处理任务异常: {str(e)}")
                import traceback
                api_logger.error(f"[ImageReplyService] 处理异常堆栈: {traceback.format_exc()}")
        
        api_logger.info("[ImageReplyService] 后台处理线程已停止")
    
    def _process_image_request_task(self, task: Dict[str, Any], from_retry_queue: bool = False):
        """
        处理图片请求任务
        
        逻辑：
        1. 检查图片是否存在
        2. 如果存在：发送hasImageReply消息、发送图片、删除图片
        3. 如果不存在：发送noImageReply消息、等待10秒、重新将任务放回重试队列（优先处理）
        
        Args:
            task: 任务信息，包含：
                'context': 上下文信息
                'has_image_reply': 有图片时的回复内容（字符串）
                'no_image_reply': 没有图片时的回复内容（字符串）
            from_retry_queue: 是否来自重试队列
        """
        try:
            context = task.get('context', {})
            has_image_reply = task.get('has_image_reply', '')
            no_image_reply = task.get('no_image_reply', '')
            send_new_image_first = task.get('send_new_image_first', 0)
            
            group_name = context.get('group_name')
            sender_name = context.get('sender_name', '')
            
            if not group_name:
                api_logger.error("[ImageReplyService] 群组/私聊名称为空，无法处理图片请求")
                return
            
            # 获取图片保存路径
            image_path = self._get_image_save_path()
            
            # 检查是否有图片
            images = self._get_images(image_path)
            
            if images:
                # 有图片：发送hasImageReply消息、发送图片、删除图片
                api_logger.info(f"[ImageReplyService] 检测到图片，开始处理，sender: {sender_name}")
                
                # 替换变量并发送hasImageReply消息
                if has_image_reply:
                    reply_content = self._replace_variables(has_image_reply, sender_name)
                    # 模拟人类操作，延迟5-10秒后再发送消息
                    # self._human_like_delay(5.0, 10.0)
                    try:
                        from core.wechat_manager import get_wechat_service
                        wechat_service = get_wechat_service()
                        message_send = MessageSend(
                            chat_id=group_name,
                            content=reply_content,
                            message_type=MessageType.TEXT
                        )
                        send_result = wechat_service.send_message(message_send)
                        if not send_result.success:
                            api_logger.warning(f"[ImageReplyService] 发送hasImageReply消息失败: {send_result.error}")
                    except Exception as e:
                        api_logger.error(f"[ImageReplyService] 发送hasImageReply消息异常: {str(e)}")
                
                # 根据send_new_image_first参数选择图片：1则发送最新的，0则发送最老的
                if send_new_image_first == 1:
                    selected_image = images[-1]  # 已按修改时间排序，最后一个是最新的
                    api_logger.info(f"[ImageReplyService] 选择最新图片: {selected_image}")
                else:
                    selected_image = images[0]  # 已按修改时间排序，第一个是最老的
                    api_logger.info(f"[ImageReplyService] 选择最老图片: {selected_image}")
                # 模拟人类操作，延迟1-5秒后再发送图片
                # self._human_like_delay(1.0, 5.0)
                try:
                    from core.wechat_manager import get_wechat_service
                    wechat_service = get_wechat_service()
                    message_send = MessageSend(
                        chat_id=group_name,
                        content=str(selected_image),
                        message_type=MessageType.IMAGE
                    )
                    send_result = wechat_service.send_message(message_send)
                    api_logger.info(f"[ImageReplyService] 图片发送成功: {selected_image}, sender: {sender_name}")
                        
                    self._delete_image_file(selected_image)
                        
                except Exception as e:
                    api_logger.error(f"[ImageReplyService] 发送图片异常: {str(e)}")
                    import traceback
                    api_logger.error(f"[ImageReplyService] 发送图片异常堆栈: {traceback.format_exc()}")
                
            else:
                # 没有图片：如果来自重试队列，不发送noImageReply消息；否则发送noImageReply消息
                if not from_retry_queue:
                    # 第一次处理，发送noImageReply消息
                    api_logger.info(f"[ImageReplyService] 未检测到图片，发送noImageReply消息，sender: {sender_name}")
                    
                    # 替换变量并发送noImageReply消息
                    if no_image_reply:
                        reply_content = self._replace_variables(no_image_reply, sender_name)
                        # 模拟人类操作，延迟5-10秒后再发送消息
                        # self._human_like_delay(5.0, 10.0)
                        try:
                            from core.wechat_manager import get_wechat_service
                            wechat_service = get_wechat_service()
                            message_send = MessageSend(
                                chat_id=group_name,
                                content=reply_content,
                                message_type=MessageType.TEXT
                            )
                            send_result = wechat_service.send_message(message_send)
                            if not send_result.success:
                                api_logger.warning(f"[ImageReplyService] 发送noImageReply消息失败: {send_result.error}")
                        except Exception as e:
                            api_logger.error(f"[ImageReplyService] 发送noImageReply消息异常: {str(e)}")
                        
                        
                else:
                    # 来自重试队列，不发送noImageReply消息，直接等待
                    api_logger.info(f"[ImageReplyService] 未检测到图片（来自重试队列），跳过noImageReply消息，sender: {sender_name}")

                    # 遍历正常队列中的所有任务，发送消息并移到重试队列
                    api_logger.info(f"[ImageReplyService] 开始处理正常队列中的其他任务")
                    pending_tasks = []
                    
                    # 从正常队列中取出所有任务
                    while True:
                        try:
                            pending_task = self.task_queue.get_nowait()
                            pending_tasks.append(pending_task)
                        except queue.Empty:
                            break
                    
                    # 遍历所有待处理任务，发送消息并移到重试队列
                    for pending_task in pending_tasks:
                        try:
                            pending_context = pending_task.get('context', {})
                            pending_group_name = pending_context.get('group_name')
                            pending_sender_name = pending_context.get('sender_name', '')
                            pending_no_image_reply = pending_task.get('no_image_reply', '')
                            
                            if pending_group_name and pending_no_image_reply:
                                # 发送"暂时没有图片，稍后处理"的消息
                                pending_reply_content = self._replace_variables(pending_no_image_reply, pending_sender_name)
                                try:
                                    from core.wechat_manager import get_wechat_service
                                    wechat_service = get_wechat_service()
                                    message_send = MessageSend(
                                        chat_id=pending_group_name,
                                        content=pending_reply_content,
                                        message_type=MessageType.TEXT
                                    )
                                    send_result = wechat_service.send_message(message_send)
                                    if not send_result.success:
                                        api_logger.warning(f"[ImageReplyService] 发送待处理任务消息失败: {send_result.error}, sender: {pending_sender_name}")
                                    else:
                                        api_logger.info(f"[ImageReplyService] 已通知待处理任务，sender: {pending_sender_name}")
                                except Exception as e:
                                    api_logger.error(f"[ImageReplyService] 发送待处理任务消息异常: {str(e)}, sender: {pending_sender_name}")
                            
                            # 将任务移到重试队列
                            self.retry_queue.put(pending_task)
                            api_logger.info(f"[ImageReplyService] 已将待处理任务移到重试队列，sender: {pending_sender_name}")
                        except Exception as e:
                            api_logger.error(f"[ImageReplyService] 处理待处理任务异常: {str(e)}")
                            import traceback
                            api_logger.error(f"[ImageReplyService] 处理待处理任务异常堆栈: {traceback.format_exc()}")
                    
                    if pending_tasks:
                        api_logger.info(f"[ImageReplyService] 已处理 {len(pending_tasks)} 个正常队列中的任务，全部移到重试队列")
                
                # 等待10秒后重新将任务放回重试队列（优先处理）
                api_logger.info(f"[ImageReplyService] 等待10秒后重新检查图片，sender: {sender_name}")
                time.sleep(10)
                
                # 重新将任务放回重试队列（优先处理）
                self.retry_queue.put(task)
                api_logger.info(f"[ImageReplyService] 已将任务重新放回重试队列（优先处理），等待下次检查，sender: {sender_name}")
                
        except Exception as e:
            api_logger.error(f"[ImageReplyService] 处理图片请求任务异常: {str(e)}")
            import traceback
            api_logger.error(f"[ImageReplyService] 处理异常堆栈: {traceback.format_exc()}")
    
    def _human_like_delay(self, min_seconds: float = 5.0, max_seconds: float = 10.0):
        """
        模拟人类操作延迟，避免被识别为机器人
        
        Args:
            min_seconds: 最小延迟秒数（默认5秒）
            max_seconds: 最大延迟秒数（默认10秒）
        """
        delay = random.uniform(min_seconds, max_seconds)
        api_logger.info(f"[ImageReplyService] 模拟人类操作，延迟 {delay:.2f} 秒")
        time.sleep(delay)
    
    def _replace_variables(self, text: str, sender_name: str) -> str:
        """
        替换文本中的变量
        
        Args:
            text: 原始文本
            sender_name: 发送者名称
        
        Returns:
            替换后的文本
        """
        if not text:
            return text
        
        # 替换 {_sender_} 变量
        result = text.replace('{_sender_}', sender_name if sender_name else '')
        
        return result
    
    def _delete_image_file(self, image_path: Path, max_retries: int = 3, retry_delay: float = 0.5):
        """
        删除图片文件（带重试机制）
        
        Args:
            image_path: 图片文件路径
            max_retries: 最大重试次数
            retry_delay: 重试延迟（秒）
        """
        if not image_path.exists():
            api_logger.warning(f"[ImageReplyService] 图片文件不存在，无需删除: {image_path}")
            return
        
        for attempt in range(max_retries):
            try:
                # 尝试删除文件
                image_path.unlink(missing_ok=True)
                
                # 等待文件系统更新
                time.sleep(0.1)
                
                # 验证文件是否真的被删除
                if not image_path.exists():
                    api_logger.info(f"[ImageReplyService] 图片文件已成功删除: {image_path}")
                    return
                else:
                    api_logger.warning(f"[ImageReplyService] 删除后文件仍存在（尝试 {attempt + 1}/{max_retries}）: {image_path}")
                    
                    if attempt < max_retries - 1:
                        # 尝试使用 os.remove
                        try:
                            os.remove(str(image_path))
                            time.sleep(0.1)
                            if not image_path.exists():
                                api_logger.info(f"[ImageReplyService] 使用os.remove删除成功: {image_path}")
                                return
                        except Exception as e:
                            api_logger.warning(f"[ImageReplyService] os.remove删除失败: {image_path}, 错误: {str(e)}")
                        
                        # 等待后重试
                        time.sleep(retry_delay)
                    
            except PermissionError as e:
                api_logger.warning(f"[ImageReplyService] 删除文件权限错误（尝试 {attempt + 1}/{max_retries}）: {image_path}, 错误: {str(e)}")
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                else:
                    api_logger.error(f"[ImageReplyService] 删除文件权限错误，已达到最大重试次数: {image_path}")
            except Exception as e:
                api_logger.error(f"[ImageReplyService] 删除图片文件失败（尝试 {attempt + 1}/{max_retries}）: {image_path}, 错误: {str(e)}")
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                else:
                    import traceback
                    api_logger.error(f"[ImageReplyService] 删除异常堆栈: {traceback.format_exc()}")
        
        # 所有重试都失败
        api_logger.error(f"[ImageReplyService] 删除图片文件失败，已达到最大重试次数: {image_path}")
    
    def stop(self):
        """停止服务"""
        try:
            api_logger.info("[ImageReplyService] 正在停止服务...")
            
            # 停止轮询任务
            self._stop_event.set()
            
            # 停止处理线程
            with self._lock:
                self._processing = False
            
            # 等待线程结束
            if self._worker_thread and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=5)
            
            
            api_logger.info("[ImageReplyService] 服务已停止")
        except Exception as e:
            api_logger.error(f"[ImageReplyService] 停止服务异常: {str(e)}")

