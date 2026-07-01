"""
文件查询服务 - 处理文件夹遍历和文件查询相关业务
"""
import os
import re
import time
import threading
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session

from schemas.wechat import MessageSend, MessageType
from config.logging import api_logger


class FileSearchService:
    """文件查询服务类"""
    
    # 类级别的缓存字典，用于存储用户状态
    # 格式: {cache_key: {'current_path': str, 'timestamp': float}}
    _user_cache: Dict[str, Dict[str, Any]] = {}
    _cache_lock = threading.Lock()  # 线程安全锁
    _cache_timeout = 3600  # 1小时过期时间（秒）
    
    def __init__(self, db: Session):
        self.db = db
    
    def handleCommand(
        self, 
        context: Dict[str, Any],
        rootFolder: str
    ) -> Dict[str, Any]:
        """
        处理文件查询命令
        
        Args:
            context: 包含聊天信息的Dict，包含以下key：
                'user_id', 'group_id', 'group_name', 'message_content', 
                'keyword', 'message_timestamp', 'message_type', 'sender_id', 
                'sender_name', 'chat_type', 'direction'
            rootFolder: 保存资料的根目录路径
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = context.get('message_content', '').strip()
            group_id = context.get('group_id') or context.get('group_name', '')
            sender_id = context.get('sender_id') or context.get('user_id', '')
            sender_name = context.get('sender_name', '')
            group_name = context.get('group_name', '')
            
            if not message_content:
                # 空消息，显示顶层文件夹
                return self._show_root_folder(rootFolder, group_name, sender_name)
            
            # 清理过期缓存
            self._cleanup_expired_cache()
            
            # 获取用户当前文件夹路径
            current_path = self._get_current_folder_path(group_id, sender_id)
            if not current_path:
                # 没有缓存，显示顶层文件夹
                current_path = rootFolder
            
            # 规范化路径
            root_folder = os.path.abspath(rootFolder)
            current_path = os.path.abspath(current_path)
            
            # 确保当前路径在根目录下
            if not current_path.startswith(root_folder):
                current_path = root_folder
            
            api_logger.info(f"[FileSearchService] 处理命令 - 群组: {group_id}, 用户: {sender_id}, 当前路径: {current_path}, 消息: {message_content}")
            
            # 尝试匹配数字序号
            number_match = re.match(r'^(\d+)$', message_content.strip())
            if number_match:
                number = int(number_match.group(1))
                return self._handle_number_selection(
                    current_path, number, root_folder, group_name, sender_name, group_id, sender_id
                )
            
            # 尝试匹配关键词（完整描述）
            matched_item = self._find_item_by_keyword(current_path, message_content)
            if matched_item:
                item_path, item_name = matched_item
                return self._handle_item_selection(
                    item_path, item_name, root_folder, group_name, sender_name, group_id, sender_id
                )
            
            # 没有匹配到，重置到顶层文件夹
            api_logger.info(f"[FileSearchService] 未找到匹配项，重置到顶层文件夹")
            return self._show_root_folder(rootFolder, group_name, sender_name, group_id, sender_id)
            
        except Exception as e:
            api_logger.error(f"[FileSearchService] handleCommand 异常: {str(e)}")
            import traceback
            api_logger.error(f"[FileSearchService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def _get_cache_key(self, group_id: str, user_id: str) -> str:
        """生成缓存键"""
        return f"{group_id}:{user_id}"
    
    def _get_current_folder_path(self, group_id: str, user_id: str) -> Optional[str]:
        """获取用户当前文件夹路径"""
        cache_key = self._get_cache_key(group_id, user_id)
        with self._cache_lock:
            cache_data = self._user_cache.get(cache_key)
            if cache_data:
                # 检查是否过期
                if time.time() - cache_data.get('timestamp', 0) < self._cache_timeout:
                    return cache_data.get('current_path')
                else:
                    # 过期，删除
                    del self._user_cache[cache_key]
        return None
    
    def _set_current_folder_path(self, group_id: str, user_id: str, folder_path: str):
        """设置用户当前文件夹路径"""
        cache_key = self._get_cache_key(group_id, user_id)
        with self._cache_lock:
            self._user_cache[cache_key] = {
                'current_path': folder_path,
                'timestamp': time.time()
            }
        api_logger.info(f"[FileSearchService] 设置用户路径 - 键: {cache_key}, 路径: {folder_path}")
    
    def _clear_user_cache(self, group_id: str, user_id: str):
        """清除用户缓存"""
        cache_key = self._get_cache_key(group_id, user_id)
        with self._cache_lock:
            if cache_key in self._user_cache:
                del self._user_cache[cache_key]
                api_logger.info(f"[FileSearchService] 清除用户缓存 - 键: {cache_key}")
    
    def _cleanup_expired_cache(self):
        """清理过期缓存"""
        current_time = time.time()
        with self._cache_lock:
            expired_keys = [
                key for key, data in self._user_cache.items()
                if current_time - data.get('timestamp', 0) >= self._cache_timeout
            ]
            for key in expired_keys:
                del self._user_cache[key]
            if expired_keys:
                api_logger.info(f"[FileSearchService] 清理过期缓存: {len(expired_keys)} 个")
    
    def _list_folder_contents(self, folder_path: str) -> List[Tuple[str, str, bool]]:
        """
        列出文件夹内容
        
        Returns:
            List[Tuple[item_name, item_path, is_directory]]
        """
        items = []
        if not os.path.exists(folder_path) or not os.path.isdir(folder_path):
            return items
        
        try:
            for item_name in os.listdir(folder_path):
                item_path = os.path.join(folder_path, item_name)
                is_directory = os.path.isdir(item_path)
                items.append((item_name, item_path, is_directory))
            
            # 按数字序号排序
            def get_number(name: str) -> int:
                match = re.match(r'^(\d+)[)）]', name)
                if match:
                    return int(match.group(1))
                return 999999  # 没有数字的排在后面
            
            items.sort(key=lambda x: get_number(x[0]))
            return items
        except Exception as e:
            api_logger.error(f"[FileSearchService] 列出文件夹内容失败: {str(e)}")
            return []
    
    def _parse_folder_item(self, item_name: str) -> Optional[Tuple[int, str]]:
        """
        解析文件夹项，提取数字序号和描述
        
        Returns:
            (number, description) 或 None
        """
        match = re.match(r'^(\d+)[)）]\s*(.+)$', item_name)
        if match:
            number = int(match.group(1))
            description = match.group(2).strip()
            return (number, description)
        return None
    
    def _find_item_by_keyword(self, folder_path: str, keyword: str) -> Optional[Tuple[str, str]]:
        """
        通过关键词查找文件夹或文件
        
        Returns:
            (item_path, item_name) 或 None
        """
        items = self._list_folder_contents(folder_path)
        keyword_lower = keyword.lower().strip()
        
        for item_name, item_path, _ in items:
            # 尝试解析数字和描述
            parsed = self._parse_folder_item(item_name)
            if parsed:
                _, description = parsed
                # 完全匹配描述
                if description.lower() == keyword_lower:
                    return (item_path, item_name)
                # 包含关键词
                if keyword_lower in description.lower():
                    return (item_path, item_name)
            # 直接匹配文件名（去掉扩展名）
            name_without_ext = os.path.splitext(item_name)[0]
            if keyword_lower in name_without_ext.lower():
                return (item_path, item_name)
        
        return None
    
    def _is_text_file(self, file_path: str) -> bool:
        """判断是否为文本文件（仅 .txt 结尾）"""
        return file_path.lower().endswith('.txt')
    
    def _read_text_file(self, file_path: str) -> Optional[str]:
        """读取文本文件内容"""
        try:
            # 先尝试 UTF-8
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            return content
        except UnicodeDecodeError:
            # 尝试 GBK
            try:
                with open(file_path, 'r', encoding='gbk') as f:
                    content = f.read()
                return content
            except Exception as e:
                api_logger.error(f"[FileSearchService] 读取文本文件失败: {str(e)}")
                return None
        except Exception as e:
            api_logger.error(f"[FileSearchService] 读取文本文件异常: {str(e)}")
            return None
    
    def _show_root_folder(
        self, 
        root_folder: str, 
        group_name: str, 
        sender_name: str,
        group_id: Optional[str] = None,
        sender_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """显示顶层文件夹内容"""
        # 清除用户缓存，重置到顶层
        if group_id and sender_id:
            self._set_current_folder_path(group_id, sender_id, root_folder)
        
        items = self._list_folder_contents(root_folder)
        if not items:
            return self._send_message(
                group_name,
                sender_name,
                "顶层文件夹为空",
                MessageType.TEXT
            )
        
        # 构建消息内容
        message_lines = [f"请输入完整关键词或序号获得内容（仅 @{sender_name} 有效）："]
        for item_name, _, is_directory in items:
            message_lines.append(item_name)
        
        message_text = "\n".join(message_lines)
        return self._send_message(
            group_name,
            sender_name,
            message_text,
            MessageType.TEXT
        )
    
    def _handle_number_selection(
        self,
        current_path: str,
        number: int,
        root_folder: str,
        group_name: str,
        sender_name: str,
        group_id: str,
        sender_id: str
    ) -> Dict[str, Any]:
        """处理数字序号选择"""
        items = self._list_folder_contents(current_path)
        
        # 查找对应序号的项
        selected_item = None
        for item_name, item_path, is_directory in items:
            parsed = self._parse_folder_item(item_name)
            if parsed and parsed[0] == number:
                selected_item = (item_path, item_name, is_directory)
                break
        
        if not selected_item:
            # 未找到，重置到顶层
            return self._show_root_folder(root_folder, group_name, sender_name, group_id, sender_id)
        
        item_path, item_name, is_directory = selected_item
        
        if is_directory:
            # 是文件夹，进入并显示内容
            self._set_current_folder_path(group_id, sender_id, item_path)
            items = self._list_folder_contents(item_path)
            if not items:
                return self._send_message(
                    group_name,
                    sender_name,
                    f"文件夹 {item_name} 为空",
                    MessageType.TEXT
                )
            
            message_lines = [f"请输入完整关键词或序号获得内容（仅 @{sender_name} 有效）："]
            for sub_item_name, _, _ in items:
                message_lines.append(sub_item_name)
            
            message_text = "\n".join(message_lines)
            return self._send_message(
                group_name,
                sender_name,
                message_text,
                MessageType.TEXT
            )
        else:
            # 是文件，发送文件内容
            return self._handle_file_selection(
                item_path, item_name, root_folder, group_name, sender_name, group_id, sender_id
            )
    
    def _handle_item_selection(
        self,
        item_path: str,
        item_name: str,
        root_folder: str,
        group_name: str,
        sender_name: str,
        group_id: str,
        sender_id: str
    ) -> Dict[str, Any]:
        """处理关键词匹配的项选择"""
        if os.path.isdir(item_path):
            # 是文件夹，进入并显示内容
            self._set_current_folder_path(group_id, sender_id, item_path)
            items = self._list_folder_contents(item_path)
            if not items:
                return self._send_message(
                    group_name,
                    sender_name,
                    f"文件夹 {item_name} 为空",
                    MessageType.TEXT
                )
            
            message_lines = [f"请输入完整关键词或序号获得内容（仅 @{sender_name} 有效）："]
            for sub_item_name, _, _ in items:
                message_lines.append(sub_item_name)
            
            message_text = "\n".join(message_lines)
            return self._send_message(
                group_name,
                sender_name,
                message_text,
                MessageType.TEXT
            )
        else:
            # 是文件，发送文件内容
            return self._handle_file_selection(
                item_path, item_name, root_folder, group_name, sender_name, group_id, sender_id
            )
    
    def _handle_file_selection(
        self,
        file_path: str,
        file_name: str,
        root_folder: str,
        group_name: str,
        sender_name: str,
        group_id: str,
        sender_id: str
    ) -> Dict[str, Any]:
        """处理文件选择"""
        if not os.path.exists(file_path):
            # 文件不存在，重置到顶层
            return self._show_root_folder(root_folder, group_name, sender_name, group_id, sender_id)
        
        # 清除用户缓存（命令周期结束）
        self._clear_user_cache(group_id, sender_id)
        
        if self._is_text_file(file_path):
            # 文本文件，读取内容并发送
            content = self._read_text_file(file_path)
            if content is None:
                return self._send_message(
                    group_name,
                    sender_name,
                    f"读取文件 {file_name} 失败",
                    MessageType.TEXT
                )
            
            api_logger.info(f"[FileSearchService] 发送文本文件内容: {file_name}")
            return self._send_message(
                group_name,
                sender_name,
                content,
                MessageType.TEXT
            )
        else:
            # 其他文件，发送文件
            api_logger.info(f"[FileSearchService] 发送文件: {file_path}")
            return self._send_message(
                group_name,
                sender_name,
                file_path,  # 文件路径
                MessageType.FILE
            )
    
    def _send_message(
        self,
        group_name: Optional[str],
        sender_name: Optional[str],
        content: str,
        message_type: MessageType
    ) -> Dict[str, Any]:
        """发送消息"""
        try:
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            from core.wechat_manager import get_wechat_service
            wechat_service = get_wechat_service()
            message_send = MessageSend(
                chat_id=group_name,
                content=content,
                message_type=message_type
            )
            send_result = wechat_service.send_message(message_send)
            if send_result.success:
                api_logger.info(f"[FileSearchService] 消息发送成功到: {group_name}, 类型: {message_type}")
                return {
                    "success": True,
                    "message": content if message_type == MessageType.TEXT else f"文件: {content}"
                }
            else:
                api_logger.warning(f"[FileSearchService] 消息发送失败: {send_result.error}")
                return {
                    "success": False,
                    "message": f"发送消息失败: {send_result.error}"
                }
        except Exception as e:
            api_logger.error(f"[FileSearchService] 发送消息异常: {str(e)}")
            return {
                "success": False,
                "message": f"发送消息异常: {str(e)}"
            }


