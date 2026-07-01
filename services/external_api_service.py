"""
外部API服务
"""
import json
import logging
import hashlib
import time
import requests
from datetime import datetime
from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session

from models.external_api_config import ExternalApiConfig
from models.wechat_group import WeChatGroup

logger = logging.getLogger(__name__)


class ExternalApiService:
    """外部API服务"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def generate_signature(self, merchant_id: str, datas: str, secret_key: str, timestamp: int) -> str:
        """生成签名
        
        签名算法: sign = md5($id . $datas . $key . $time)
        """
        sign_string = f"{merchant_id}{datas}{secret_key}{timestamp}"
        sign = hashlib.md5(sign_string.encode()).hexdigest()
        logger.debug(f"生成签名: merchant_id={merchant_id}, timestamp={timestamp}, sign={sign}")
        return sign
    
    def fetch_messages(self, config_id: int) -> Dict[str, Any]:
        """调用外部API获取消息
        
        Returns:
            {
                "success": bool,
                "messages": List[Dict],  # [{"group_name": "群名", "message": "...", "id": "1-6"}, ...]
                "error": Optional[str]
            }
        """
        try:
            config = self.db.query(ExternalApiConfig).filter(
                ExternalApiConfig.id == config_id
            ).first()
            
            if not config:
                return {
                    "success": False,
                    "messages": [],
                    "error": f"配置不存在: {config_id}"
                }
            
            # 生成时间戳和签名（签名算法: sign = md5(id . datas . key . time)）
            timestamp = int(time.time())
            datas_str = "{}"
            sign = self.generate_signature(config.merchant_id, datas_str, config.secret_key, timestamp)
            
            # 准备请求参数（form-data格式，datas 为 JSON 字符串）
            data = {
                'id': config.merchant_id,
                'datas': datas_str,
                'time': str(timestamp),
                'sign': sign
            }
            
            logger.info(f"调用外部API: {config.api_url}, merchant_id={config.merchant_id}")
            
            # 发送HTTP请求
            response = requests.post(
                config.api_url,
                data=data,
                timeout=30
            )
            
            # 检查HTTP状态码
            if response.status_code != 200:
                error_msg = f"HTTP错误: {response.status_code}, {response.text}"
                logger.error(error_msg)
                return {
                    "success": False,
                    "messages": [],
                    "error": error_msg
                }
            
            # 解析JSON响应
            try:
                result = response.json()
            except Exception as e:
                error_msg = f"解析JSON失败: {str(e)}, 响应内容: {response.text}"
                logger.error(error_msg)
                return {
                    "success": False,
                    "messages": [],
                    "error": error_msg
                }
            
            # 检查API返回码
            if result.get('code') != 0:
                error_msg = f"API返回错误: code={result.get('code')}, message={result.get('message', '')}"
                logger.error(error_msg)
                return {
                    "success": False,
                    "messages": [],
                    "error": error_msg
                }
            
            # 提取消息列表
            messages = result.get('data', [])
            logger.info(f"成功获取 {len(messages)} 条消息 {messages}")
            
            return {
                "success": True,
                "messages": messages,
                "error": None
            }
            
        except requests.exceptions.RequestException as e:
            error_msg = f"请求异常: {str(e)}"
            logger.error(error_msg, exc_info=True)
            return {
                "success": False,
                "messages": [],
                "error": error_msg
            }
        except Exception as e:
            error_msg = f"获取消息失败: {str(e)}"
            logger.error(error_msg, exc_info=True)
            return {
                "success": False,
                "messages": [],
                "error": error_msg
            }
    
    def map_group_id_to_name(self, external_group_id: str, config_id: Optional[int] = None) -> Optional[str]:
        """映射外部聊天配置ID到微信群名称
        
        通过查询 wechat_groups 表，使用 group_id 字段匹配
        
        Args:
            external_group_id: 外部API返回的聊天配置ID
            config_id: 可选的微信配置ID，用于进一步过滤
        
        Returns:
            微信群名称，如果找不到则返回None
        """
        try:
            query = self.db.query(WeChatGroup).filter(
                WeChatGroup.group_id == external_group_id
            )
            
            # 如果提供了config_id，可以进一步过滤（虽然外部API配置可能对应多个微信配置）
            # 这里先不限制，因为一个group_id应该只对应一个群
            
            group = query.first()
            
            if group:
                logger.debug(f"找到群组映射: group_id={external_group_id} -> group_name={group.group_name}")
                return group.group_name
            else:
                logger.warning(f"未找到群组映射: group_id={external_group_id}")
                return None
                
        except Exception as e:
            logger.error(f"查询群组映射失败: {str(e)}", exc_info=True)
            return None
    
    def add_messages_to_queue(
        self,
        config_id: int,
        messages: List[Dict[str, str]],
        scheduled_time: datetime
    ) -> Dict[str, Any]:
        """将消息添加到BroadcastMessageQueue
        
        支持两种群组定位方式:
        - group_name: 直接使用群名称发送
        - group_id: 通过wechat_groups表映射到群名称
        
        Args:
            config_id: 外部API配置ID
            messages: 消息列表，格式: [{"group_name": "群名", "message": "..."}, ...]
                      或 [{"group_id": "123456", "message": "..."}, ...]
            scheduled_time: 计划发送时间
        """
        from models.wechat_group import BroadcastMessageQueue
        
        added_count = 0
        failed_count = 0
        errors = []
        
        try:
            for msg in messages:
                group_name = msg.get('group_name')
                external_group_id = msg.get('group_id')
                message_content = msg.get('message', '')
                external_message_id = msg.get('id')
                
                if not message_content:
                    identifier = group_name or external_group_id or '未知'
                    failed_count += 1
                    errors.append(f"群组 {identifier} 的消息内容为空")
                    continue
                
                # 优先使用 group_name，否则通过 group_id 映射
                if not group_name:
                    if not external_group_id:
                        failed_count += 1
                        errors.append("消息缺少group_name和group_id")
                        continue
                    group_name = self.map_group_id_to_name(external_group_id, config_id)
                    if not group_name:
                        failed_count += 1
                        errors.append(f"未找到群组映射: group_id={external_group_id}")
                        logger.warning(f"跳过消息，未找到群组映射: group_id={external_group_id}")
                        continue
                
                extra_data = None
                if external_message_id:
                    extra_data = {
                        "external_message_id": external_message_id,
                        "external_api_config_id": config_id
                    }
                
                queue_item = BroadcastMessageQueue(
                    schedule_id=config_id,
                    broadcast_config_id=None,
                    message_type="text",
                    message_content=message_content,
                    target_groups=[group_name],
                    scheduled_time=scheduled_time,
                    priority=0,
                    extra_data=extra_data
                )
                
                self.db.add(queue_item)
                added_count += 1
                logger.debug(f"添加消息到队列: group_name={group_name}, message={message_content[:50]}...")
            
            self.db.commit()
            logger.info(f"成功添加 {added_count} 条消息到队列，失败 {failed_count} 条")
            
            return {
                "success": True,
                "added_count": added_count,
                "failed_count": failed_count,
                "errors": errors
            }
            
        except Exception as e:
            self.db.rollback()
            error_msg = f"添加消息到队列失败: {str(e)}"
            logger.error(error_msg, exc_info=True)
            return {
                "success": False,
                "added_count": added_count,
                "failed_count": failed_count + len(messages) - added_count,
                "errors": errors + [error_msg]
            }
    
    def set_message_status(
        self,
        set_status_url: str,
        merchant_id: str,
        secret_key: str,
        external_message_id: str,
        status: str
    ) -> bool:
        """调用外部API设置消息状态
        
        Args:
            set_status_url: 设置消息状态的API URL
            merchant_id: 商家ID
            secret_key: 密钥
            external_message_id: 外部消息ID
            status: "1"=成功, "0"=失败
        """
        try:
            timestamp = int(time.time())
            datas = json.dumps({"id": external_message_id, "status": status})
            sign = self.generate_signature(merchant_id, datas, secret_key, timestamp)
            
            data = {
                'id': merchant_id,
                'datas': datas,
                'time': str(timestamp),
                'sign': sign
            }
            
            logger.info(f"设置消息状态: url={set_status_url}, message_id={external_message_id}, status={status}")
            
            response = requests.post(set_status_url, data=data, timeout=30)
            
            if response.status_code != 200:
                logger.error(f"设置消息状态HTTP错误: {response.status_code}, {response.text}")
                return False
            
            result = response.json()
            if result.get('code') != 0:
                logger.error(f"设置消息状态API错误: code={result.get('code')}, message={result.get('message', '')}")
                return False
            
            logger.info(f"消息状态设置成功: message_id={external_message_id}, status={status}")
            return True
            
        except Exception as e:
            logger.error(f"设置消息状态失败: {str(e)}", exc_info=True)
            return False

