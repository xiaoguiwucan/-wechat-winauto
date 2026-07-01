"""
智能回复服务
"""
from typing import Dict, Any, Optional, List, Union
from datetime import datetime

from utils.datetime_utc import format_local_datetime, format_local_now
import copy
import json
import asyncio
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy.orm import Session

from config.logging import api_logger
from database.base import get_db
from models.wechat_group import WeChatGroup, WeChatMessage, WeChatConfig
from models.faq import FAQ
from models.product import Product
from models.order import Customer
from services.fts5_search_service import fts5_search_service
from services.context_compressor import context_manager
from core.llm_manager import get_llm_service
from services.faq_service import FAQService
from services.keyword_service import KeywordService
from schemas.faq import FAQSearchRequest
from schemas.keyword import KeywordSearchRequest
from schemas.wechat import MessageType, ChatType
from schemas.tool_calling import (
    LLMResponseWithTools, ToolCall, ToolType, ToolExecutionRequest, 
    tool_registry
)
from core.tool_execution_manager import get_tool_execution_service
from utils.config_manager import get_config_manager
from utils.trigger_words import parse_trigger_words, trigger_gating
from utils.llm_tool_parse import parse_llm_response_with_tools


class IntelligentReplyService:
    """智能回复服务"""
    
    def __init__(self, db: Session):
        self.db = db
        
        # 初始化依赖的服务
        self.keyword_service = KeywordService(db)
        self.faq_service = FAQService(db)
        
        # 使用全局ToolExecutionService实例
        try:
            self.tool_execution_service = get_tool_execution_service()
        except RuntimeError as e:
            api_logger.warning(f"ToolExecutionService未初始化: {e}")
            self.tool_execution_service = None
        
        # 使用全局LLMService实例，避免重复初始化
        try:
            self.llm_service = get_llm_service()
        except RuntimeError as e:
            api_logger.warning(f"LLMService未初始化: {e}")
            self.llm_service = None
        
        # 回复策略映射
        self.reply_strategies = {
            "keyword": self._keyword_reply,
            "faq": self._faq_reply,
            "llm": self._llm_reply
        }
        
        api_logger.info("[IntelligentReplyService] 智能回复服务初始化完成")
        api_logger.debug(f"[IntelligentReplyService] 已初始化服务: keyword_service, faq_service, llm_service")
    
    def _get_human_service_staff_list(self, group_config: Dict[str, Any]) -> list:
        """获取真人客服列表"""
        try:
            context_config = group_config.get("context_config", {})
            human_service_staff = context_config.get("human_service_staff", [])
            
            if not human_service_staff:
                return []
            
            # 支持数组格式和字符串格式（换行分隔）
            if isinstance(human_service_staff, list):
                staff_list = [str(item).strip() for item in human_service_staff if item]
            else:
                # 兼容旧格式（字符串，换行分隔）
                staff_list = [line.strip() for line in str(human_service_staff).split('\n') if line.strip()]
            
            return staff_list
        except Exception as e:
            api_logger.warning(f"[_get_human_service_staff_list] 获取真人客服列表失败: {e}")
            return []
    
    def _is_human_service_staff(
        self, 
        group_config: Dict[str, Any], 
        user_id: str = None, 
        user_name: str = None
    ) -> bool:
        """检查是否为真人客服"""
        try:
            staff_list = self._get_human_service_staff_list(group_config)
            
            if not staff_list:
                return False
            
            # 检查 user_id 或 user_name 是否在列表中（精确匹配，区分大小写）
            if user_id and str(user_id).strip() in staff_list:
                api_logger.info(f"[_is_human_service_staff] 匹配到真人客服 - 用户ID: {user_id}")
                return True
            if user_name and str(user_name).strip() in staff_list:
                api_logger.info(f"[_is_human_service_staff] 匹配到真人客服 - 用户名: {user_name}")
                return True
            
            return False
        except Exception as e:
            api_logger.warning(f"[_is_human_service_staff] 检查真人客服失败: {e}")
            return False
    
    async def process_message(
        self, 
        group_config: Dict[str, Any], 
        user_message: str, 
        user_id: str = None,
        user_name: str = None
    ) -> Dict[str, Any]:
        """处理消息并生成回复"""
        group_id = group_config.get("group_id")
        api_logger.info(f"[process_message] 开始处理消息 - 聊天配置ID: {group_id}, 用户: {user_name}({user_id})")
        api_logger.debug(f"[process_message] 用户消息: {user_message[:100]}...")
        api_logger.debug(f"[process_message] 群组配置详情: {group_config}")
        
        try:
            # 1. 检查是否启用自动回复
            auto_reply_enabled = group_config.get("auto_reply_enabled", True)
            api_logger.debug(f"[process_message] 自动回复状态: {auto_reply_enabled}")
            if not auto_reply_enabled:
                api_logger.info(f"[process_message] 自动回复已禁用 - 聊天配置ID: {group_id}")
                return {"success": False, "error": "自动回复已禁用"}
            
            # 2. 检查是否为真人客服
            if self._is_human_service_staff(group_config, user_id, user_name):
                api_logger.info(f"[process_message] 真人客服消息，跳过自动回复 - 聊天配置ID: {group_id}, 用户: {user_name}({user_id})")
                return {"success": False, "error": "真人客服消息，不进行自动回复"}
            
            # 3. 检查是否处于人工接管状态
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                if wechat_service.is_manual_takeover(group_id):
                    api_logger.info(f"[process_message] 群组/私聊处于人工接管状态 - 聊天配置ID: {group_id}")
                    return {"success": False, "error": "人工接管中，自动回复已关闭"}
            except Exception as e:
                api_logger.warning(f"[process_message] 检查人工接管状态失败: {e}")
                # 如果检查失败，继续处理，不影响正常流程
            
            # 4. 检查触发条件
            api_logger.debug(f"[process_message] 开始检查触发条件...")
            should_trigger, processed_message = self._should_trigger_reply(user_message, group_config)
            api_logger.debug(f"[process_message] 触发条件检查结果: {should_trigger}")
            if not should_trigger:
                api_logger.info(f"[process_message] 未满足触发条件 - 聊天配置ID: {group_id}")
                return {"success": False, "error": "未满足触发条件"}
            
            # 5. 执行多级回复策略
            api_logger.info(f"[process_message] 开始执行回复策略...")
            reply_result = await self._execute_reply_strategy(
                processed_message, group_config, user_id, user_name
            )
            
            api_logger.info(f"[process_message] 回复策略执行完成 - 成功: {reply_result.get('success')}, 策略: {reply_result.get('reply_type')}")
            api_logger.debug(f"[process_message] 回复结果详情: {reply_result}")
            
            # 6. 记录回复历史
            api_logger.debug(f"[process_message] 开始记录回复历史...")
            self._record_reply_history(group_id, user_message, reply_result)
            
            api_logger.info(f"[process_message] 消息处理完成 - 聊天配置ID: {group_id}, 用户: {user_name}")
            return reply_result
            
        except Exception as e:
            api_logger.error(f"[process_message] 智能回复处理失败: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    async def process_message_async(
        self, 
        group_config: Dict[str, Any], 
        user_message: str, 
        user_id: str = None,
        user_name: str = None
    ) -> Dict[str, Any]:
        """异步处理消息并生成回复 - 大模型调用在后台进行"""
        group_id = group_config.get("group_id")
        api_logger.info(f"[process_message_async] 开始异步处理消息 - 聊天配置ID: {group_id}, 用户: {user_name}({user_id})")
        api_logger.debug(f"[process_message_async] 用户消息: {user_message[:100]}...")
        api_logger.debug(f"[process_message_async] 群组配置详情: {group_config}")
        
        try:
            # 1. 检查是否启用自动回复
            auto_reply_enabled = group_config.get("auto_reply_enabled", True)
            api_logger.debug(f"[process_message_async] 自动回复状态: {auto_reply_enabled}")
            if not auto_reply_enabled:
                api_logger.info(f"[process_message_async] 自动回复已禁用 - 聊天配置ID: {group_id}")
                return {"success": False, "error": "自动回复已禁用"}
            
            # 2. 检查是否为真人客服
            if self._is_human_service_staff(group_config, user_id, user_name):
                api_logger.info(f"[process_message_async] 真人客服消息，跳过自动回复 - 聊天配置ID: {group_id}, 用户: {user_name}({user_id})")
                return {"success": False, "error": "真人客服消息，不进行自动回复"}
            
            # 3. 检查是否处于人工接管状态
            try:
                from core.wechat_manager import get_wechat_service
                wechat_service = get_wechat_service()
                if wechat_service.is_manual_takeover(group_id):
                    api_logger.info(f"[process_message_async] 群组/私聊处于人工接管状态 - 聊天配置ID: {group_id}")
                    return {"success": False, "error": "人工接管中，自动回复已关闭"}
            except Exception as e:
                api_logger.warning(f"[process_message_async] 检查人工接管状态失败: {e}")
                # 如果检查失败，继续处理，不影响正常流程
            
            # 4. 检查触发条件
            api_logger.debug(f"[process_message_async] 开始检查触发条件...")
            should_trigger, processed_message = self._should_trigger_reply(user_message, group_config)
            api_logger.debug(f"[process_message_async] 触发条件检查结果: {should_trigger}")
            if not should_trigger:
                api_logger.info(f"[process_message_async] 未满足触发条件 - 聊天配置ID: {group_id}")
                return {"success": False, "error": "未满足触发条件"}
            
            # 5. 快速检查关键词和FAQ匹配（同步处理）
            api_logger.info(f"[process_message_async] 开始快速检查关键词和FAQ匹配...")
            
            # 关键词匹配
            keyword_enabled = group_config.get("keyword_detection_enabled", True)
            if keyword_enabled:
                api_logger.debug(f"[process_message_async] 尝试关键词匹配...")
                keyword_result = self._keyword_reply(processed_message, group_config)
                if keyword_result["success"]:
                    api_logger.info(f"[process_message_async] 关键词匹配成功，立即返回")
                    return keyword_result
            
            # FAQ匹配
            faq_enabled = group_config.get("faq_enabled", True)
            if faq_enabled:
                api_logger.debug(f"[process_message_async] 尝试FAQ匹配...")
                faq_result = self._faq_reply(processed_message, group_config)
                if faq_result["success"]:
                    api_logger.info(f"[process_message_async] FAQ匹配成功，立即返回")
                    return faq_result
            
            # 6. 如果关键词和FAQ都失败，启动后台大模型处理
            llm_enabled = group_config.get("llm_enabled", True)
            if llm_enabled:
                api_logger.info(f"[process_message_async] 关键词和FAQ匹配失败，启动后台大模型处理...")
                return {
                    "success": True,
                    "async_llm_pending": True,
                    "reply_type": "llm_async",
                    "content": None,
                    "metadata": {
                        "strategy": "llm_async",
                        "message": "大模型回复正在后台处理中..."
                    }
                }
            else:
                api_logger.info(f"[process_message_async] LLM回复已禁用，使用默认回复")
                return {
                    "success": False,
                    "reply_type": "default",
                    "content": "抱歉，我暂时无法理解您的问题，请稍后再试。",
                    "confidence": 0.0,
                    "metadata": {"strategy": "default"}
                }
            
        except Exception as e:
            api_logger.error(f"[process_message_async] 异步消息处理失败: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    def _should_trigger_reply(self, message: str, group_config: Dict[str, Any]) -> tuple[bool, str]:
        """检查是否应该触发回复，并返回处理后的消息"""
        api_logger.debug(f"[_should_trigger_reply] 开始检查触发条件 - 消息长度: {len(message)} 字符")
        api_logger.debug(f"[_should_trigger_reply] 消息内容: {message[:100]}...")
        words = parse_trigger_words(group_config.get("trigger_word"))
        api_logger.debug(f"[_should_trigger_reply] 触发词(解析后): {words}")
        ok, processed = trigger_gating(message, group_config.get("trigger_word"))
        if ok and words:
            matched = [w for w in words if w in message]
            api_logger.info(f"[_should_trigger_reply] 触发条件满足 - 命中: {matched}")
        elif not ok:
            api_logger.debug(f"[_should_trigger_reply] 触发条件不满足 - 消息未包含任一触发词")
        else:
            api_logger.debug(f"[_should_trigger_reply] 触发词为空，任何消息都触发")
        api_logger.debug(f"[_should_trigger_reply] 移除触发词后的消息: '{processed}'")
        return ok, processed
    
    async def _execute_reply_strategy(
        self, 
        user_message: str, 
        group_config: Dict[str, Any],
        user_id: str = None,
        user_name: str = None
    ) -> Dict[str, Any]:
        """执行回复策略"""
        api_logger.info(f"[_execute_reply_strategy] 开始执行回复策略 - 聊天配置ID: {group_config.get('group_id')}, 用户: {user_name}({user_id})")
        api_logger.debug(f"[_execute_reply_strategy] 用户消息: {user_message[:100]}...")
        
        group_config_copy = group_config.copy()
        api_logger.debug(f"[_execute_reply_strategy] 群组配置复制完成")
        
        # 1. 关键词匹配 (优先级最高)
        keyword_enabled = group_config_copy.get("keyword_detection_enabled", True)
        api_logger.debug(f"[_execute_reply_strategy] 关键词检测状态: {keyword_enabled}")
        
        if keyword_enabled:
            api_logger.info(f"[_execute_reply_strategy] 开始尝试关键词匹配...")
            keyword_result = self._keyword_reply(user_message, group_config_copy)
            api_logger.debug(f"[_execute_reply_strategy] 关键词匹配结果: {keyword_result}")
            
            if keyword_result["success"]:
                api_logger.info(f"[_execute_reply_strategy] 关键词匹配成功，返回结果")
                return keyword_result
            else:
                api_logger.debug(f"[_execute_reply_strategy] 关键词匹配失败，继续尝试FAQ匹配")
        else:
            api_logger.debug(f"[_execute_reply_strategy] 关键词检测已禁用，跳过关键词匹配")
        
        # 2. FAQ匹配 (优先级中等)
        faq_enabled = group_config_copy.get("faq_enabled", True)
        api_logger.debug(f"[_execute_reply_strategy] FAQ匹配状态: {faq_enabled}")
        
        if faq_enabled:
            api_logger.info(f"[_execute_reply_strategy] 开始尝试FAQ匹配...")
            faq_result = self._faq_reply(user_message, group_config_copy)
            api_logger.debug(f"[_execute_reply_strategy] FAQ匹配结果: {faq_result}")
            
            if faq_result["success"]:
                api_logger.info(f"[_execute_reply_strategy] FAQ匹配成功，返回结果")
                return faq_result
            else:
                api_logger.debug(f"[_execute_reply_strategy] FAQ匹配失败，继续尝试LLM回复")
        else:
            api_logger.debug(f"[_execute_reply_strategy] FAQ匹配已禁用，跳过FAQ匹配")
        
        # 3. 大模型智能回复 (兜底方案)
        llm_enabled = group_config_copy.get("llm_enabled", True)
        api_logger.debug(f"[_execute_reply_strategy] LLM回复状态: {llm_enabled}")
        
        if llm_enabled:
            api_logger.info(f"[_execute_reply_strategy] 开始尝试LLM智能回复...")
            llm_result = await self._llm_reply(
                user_message, group_config_copy, user_id, user_name
            )
            api_logger.debug(f"[_execute_reply_strategy] LLM回复结果: {llm_result}")
            
            if llm_result["success"]:
                api_logger.info(f"[_execute_reply_strategy] LLM回复成功，返回结果")
                return llm_result
            else:
                api_logger.debug(f"[_execute_reply_strategy] LLM回复失败，使用默认回复")
        else:
            api_logger.debug(f"[_execute_reply_strategy] LLM回复已禁用，跳过LLM回复")
        
        # 4. 默认回复
        api_logger.info(f"[_execute_reply_strategy] 所有策略都失败，使用默认回复")
        default_result = {
            "success": True,
            "reply_type": "default",
            "content": "抱歉，我暂时无法理解您的问题，请稍后再试。",
            "confidence": 0.0,
            "metadata": {"strategy": "default"}
        }
        api_logger.debug(f"[_execute_reply_strategy] 默认回复: {default_result}")
        return default_result
    
    def _extract_main_message(self, message: str) -> str:
        """提取主消息内容，忽略换行后以“引用 … 的消息 :”开始的被引用内容"""
        try:
            if not message:
                return message
            normalized = message.replace("\r\n", "\n")
            # 仅保留“\n引用”之前的主消息部分
            main_part = normalized.split("\n引用  的消息", 1)[0].strip()
            return main_part
        except Exception:
            return message
    
    def _keyword_reply(self, message: str, group_config: Dict[str, Any]) -> Dict[str, Any]:
        """关键词回复"""
        api_logger.info(f"[_keyword_reply] 开始关键词回复处理 - 聊天配置ID: {group_config.get('group_id')}")
        api_logger.debug(f"[_keyword_reply] 用户消息: {message[:100]}...")
        
        try:
            # 提取主消息，忽略引用内容
            sanitized_message = self._extract_main_message(message)
            if sanitized_message != message:
                api_logger.debug(f"[_keyword_reply] 已提取主消息用于匹配: '{sanitized_message[:100]}'")
            
            # 有效群组名列表（keyword_match_group_name + group_name 去重），一次搜索同时匹配「仅默认群组」与「仅当前群名」规则
            group_names = list(dict.fromkeys([x for x in [group_config.get("keyword_match_group_name"), group_config.get("group_name")] if x]))
            api_logger.debug(f"[_keyword_reply] 创建关键词搜索请求...")
            search_request = KeywordSearchRequest(
                text=sanitized_message,
                group_names=group_names if group_names else None,
                group_name=group_config.get("group_name") if not group_names else None,
                limit=1,
                enabled_only=True
            )
            api_logger.debug(f"[_keyword_reply] 搜索请求参数: text长度={len(sanitized_message)}, group_names={group_names}, limit=1, enabled_only=True")
            
            # 使用已初始化的关键词服务进行匹配
            api_logger.info(f"[_keyword_reply] 开始搜索关键词匹配...")
            matches = self.keyword_service.search_text(search_request)
            api_logger.debug(f"[_keyword_reply] 关键词搜索完成，找到 {len(matches) if matches else 0} 个匹配")
            
            if matches and len(matches) > 0:
                best_match = matches[0]
                api_logger.info(f"[_keyword_reply] 找到最佳匹配 - 关键词ID: {best_match.keyword_id}, 关键词: {best_match.keyword}, 匹配类型: {best_match.match_type}, 回复类型: {best_match.reply_type}")
                api_logger.debug(f"[_keyword_reply] 回复内容: {best_match.reply_content[:100]}...")
                
                result = {
                    "success": True,
                    "match_type": "keyword",
                    "reply_type": best_match.reply_type,
                    "content": best_match.reply_content,
                    "confidence": 0.9,  # 关键词匹配置信度较高
                    "metadata": {
                        "strategy": "keyword",
                        "keyword_id": best_match.keyword_id,
                        "keyword": best_match.keyword,
                        "match_type": best_match.match_type
                    }
                }
                
                api_logger.info(f"[_keyword_reply] 关键词回复成功 - 置信度: 0.9")
                return result
            else:
                api_logger.info(f"[_keyword_reply] 未找到匹配的关键词")
                return {"success": False, "error": "未找到匹配的关键词"}
            
        except Exception as e:
            api_logger.error(f"[_keyword_reply] 关键词回复失败: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    def _faq_reply(self, message: str, group_config: Dict[str, Any]) -> Dict[str, Any]:
        """FAQ回复"""
        api_logger.info(f"[_faq_reply] 开始FAQ回复处理 - 聊天配置ID: {group_config.get('group_id')}")
        api_logger.debug(f"[_faq_reply] 用户消息: {message[:100]}...")
        
        try:
            # 提取主消息，忽略引用内容
            sanitized_message = self._extract_main_message(message)
            if sanitized_message != message:
                api_logger.debug(f"[_faq_reply] 已提取主消息用于匹配: '{sanitized_message[:100]}'")
            
            # 有效群组名列表（与关键词一致），一次搜索同时匹配「仅默认群组」与「仅当前群名」规则
            group_names = list(dict.fromkeys([x for x in [group_config.get("keyword_match_group_name"), group_config.get("group_name")] if x]))
            api_logger.debug(f"[_faq_reply] 开始使用faq_service搜索相关FAQ...")
            search_request = FAQSearchRequest(
                query=sanitized_message,
                group_names=group_names if group_names else None,
                group_name=group_config.get("group_name") if not group_names else None,
                limit=3
            )
            
            search_response = self.faq_service.search_faq(search_request)
            api_logger.debug(f"[_faq_reply] FAQ搜索完成，找到 {len(search_response) if search_response else 0} 个结果")
            
            if not search_response:
                api_logger.info(f"[_faq_reply] 未找到相关FAQ")
                return {"success": False, "error": "未找到相关FAQ"}
            
            # 选择最相关的FAQ
            best_faq = search_response[0]
            api_logger.info(f"[_faq_reply] 找到最佳FAQ匹配 - FAQ ID: {best_faq.faq_id}, 问题: {best_faq.question[:50]}...")
            api_logger.debug(f"[_faq_reply] FAQ详情: 相似度={best_faq.similarity}, 置信度={best_faq.confidence}")
            
            # 检查置信度
            confidence = best_faq.confidence
            api_logger.debug(f"[_faq_reply] FAQ置信度: {confidence:.3f}")
            
            if confidence < 0.3:  # 置信度太低，不回复
                api_logger.info(f"[_faq_reply] FAQ置信度太低 ({confidence:.3f} < 0.3)，不回复")
                return {"success": False, "error": "FAQ置信度太低"}
            
            api_logger.info(f"[_faq_reply] FAQ置信度满足要求 ({confidence:.3f} >= 0.3)")
            api_logger.debug(f"[_faq_reply] FAQ回复内容: {best_faq.answer[:100]}...")
            
            result = {
                "success": True,
                "match_type": "faq",
                "reply_type": MessageType.TEXT, # 缺省用文本类型
                "content": best_faq.answer,
                "confidence": confidence,
                "metadata": {
                    "strategy": "faq",
                    "faq_id": best_faq.faq_id,
                    "question": best_faq.question,
                    "similarity": best_faq.similarity,
                    "match_type": best_faq.match_type
                }
            }
            
            api_logger.info(f"[_faq_reply] FAQ回复成功 - 置信度: {confidence:.3f}")
            return result
            
        except Exception as e:
            api_logger.error(f"[_faq_reply] FAQ回复失败: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    async def _llm_reply(
        self, 
        message: Union[str, List[str]], 
        group_config: Dict[str, Any],
        user_id: str = None,
        user_name: str = None
    ) -> Dict[str, Any]:
        """LLM回复策略 - 支持工具调用和多条消息合并
        
        Args:
            message: 单条消息字符串或多条消息列表
            group_config: 群组配置
            user_id: 用户ID
            user_name: 用户名称
        """
        # 处理多条消息的情况
        if isinstance(message, list):
            api_logger.info(f"[_llm_reply] 收到多条消息，数量: {len(message)}")
            # 合并多条消息
            if len(message) == 1:
                combined_message = message[0]
            else:
                # 使用换行符分隔多条消息，每条消息前加上序号
                combined_message = "\n\n".join([f"{msg}" for i, msg in enumerate(message)])
                api_logger.debug(f"[_llm_reply] 合并后的消息: {combined_message[:200]}...")
            message = combined_message
        
        api_logger.info(f"[_llm_reply] 开始处理LLM回复请求 - 聊天配置ID: {group_config.get('group_id')}, 用户: {user_name}({user_id})")
        api_logger.debug(f"[_llm_reply] 原始消息: {message[:100]}...")
        
        # 检查LLM服务是否可用（兜底重取，避免实例构造早于全局初始化）
        if self.llm_service is None:
            try:
                self.llm_service = get_llm_service()
                api_logger.info("[_llm_reply] 运行时获取到全局LLM服务")
            except RuntimeError as e:
                api_logger.warning(f"[_llm_reply] LLM服务未初始化，跳过LLM回复: {e}")
                return {"success": False, "error": "LLM服务未初始化"}
        
        try:
            # 1. 构建上下文
            api_logger.info(f"[_llm_reply] 开始构建上下文...")
            context = self._build_context(message, group_config, user_id, user_name)
            api_logger.info(f"[_llm_reply] 上下文构建完成 - 包含字段: {list(context.keys())}")
            
            # 2. 压缩上下文
            api_logger.info(f"[_llm_reply] 开始压缩上下文...")
            compressed_context = context_manager.get_optimal_context(
                context, "qwen-plus", message
            )
            api_logger.info(f"[_llm_reply] 上下文压缩完成 - Token数: {compressed_context.token_count}, 压缩比: {compressed_context.compression_ratio:.2f}")
            
            # 3. 判断是否需要工具调用
            needs_tools = self._should_use_tools(message, context, group_config)
            api_logger.info(f"[_llm_reply] 工具调用判断结果: {needs_tools}")
            
            # 4. 构建提示词
            api_logger.debug(f"[_llm_reply] 开始构建提示词...")
            if needs_tools:
                prompt_structure = self._build_tool_calling_prompt(
                    user_name, message, group_config, compressed_context, user_id=user_id
                )
            else:
                prompt_structure = self._build_prompt(
                    user_name, message, group_config, compressed_context, user_id=user_id
                )
            api_logger.debug(f"[_llm_reply] 提示词构建完成 - system长度: {len(prompt_structure['system'])} 字符, user长度: {len(prompt_structure['user'])} 字符")
            api_logger.debug(f"[_llm_reply] System提示词: {prompt_structure['system'][:100]}...")
            api_logger.debug(f"[_llm_reply] User提示词: {prompt_structure['user'][:200]}...")
            
            # 5. 调用大模型（按群组选中的配置或默认配置）
            raw_llm_config_id = (group_config.get("context_config") or {}).get("llm_config_id")
            try:
                llm_config_id = int(raw_llm_config_id) if raw_llm_config_id is not None else None
            except (TypeError, ValueError):
                llm_config_id = None
            if llm_config_id is not None and llm_config_id <= 0:
                llm_config_id = None
            api_logger.info(f"[_llm_reply] 开始调用LLM服务... config_id={llm_config_id}")
            
            llm_response = await self.llm_service.generate_response_with_messages(
                system_message=prompt_structure['system'],
                user_message=prompt_structure['user'],
                config_id=llm_config_id
            )
            
            api_logger.info(f"[_llm_reply] LLM调用完成 - 成功: {llm_response['success']}")
            
            if not llm_response["success"]:
                error_msg = llm_response.get("error", "未知错误")
                api_logger.error(f"[_llm_reply] LLM调用失败: {error_msg}")
                return {"success": False, "error": f"大模型调用失败: {error_msg}"}
            
            # 6. 解析响应
            if needs_tools:
                api_logger.info(f"[_llm_reply] 开始解析LLM响应:{llm_response['content']}")
                parsed_response = parse_llm_response_with_tools(llm_response["content"])
                if not parsed_response:
                    # 如果解析失败，返回普通文本回复
                    api_logger.warning("[_llm_reply] LLM响应解析失败，返回普通文本回复")
                    return self._build_simple_result(llm_response["content"], llm_response, compressed_context)
                
                # 只返回工具调用信息，不执行工具（由上层函数在发送消息后执行）
                tool_execution_request = None
                if parsed_response.tool_calls:
                    allowed_tool_names = self._resolve_allowed_tool_names(group_config)
                    executable_tool_calls = []
                    for tc in parsed_response.tool_calls:
                        if tc.tool_name in allowed_tool_names:
                            executable_tool_calls.append(tc)
                        else:
                            api_logger.warning(
                                f"[_llm_reply] 跳过未授权工具: {tc.tool_name}"
                            )
                    api_logger.info(
                        f"[_llm_reply] 发现 {len(parsed_response.tool_calls)} 个工具调用，"
                        f"可执行 {len(executable_tool_calls)} 个，返回工具调用信息给上层"
                    )
                    followup_style_prompt = (group_config.get("llm_prompt") or "").strip()
                    tool_execution_request = {
                        "tool_calls": [tc.model_dump() for tc in executable_tool_calls],
                        "user_id": user_id,
                        "group_id": group_config.get('group_id'),
                        "group_name": group_config.get('group_name'),
                        "config_id": group_config.get('config_id'),  # 添加 config_id 用于识别微信类型
                        "llm_config_id": llm_config_id,
                        "context": context,
                        "requires_tool_result": parsed_response.requires_tool_result,
                        "original_user_message": message,
                        "followup_style_prompt": followup_style_prompt,
                        "followup_prompt_source": "llm_prompt" if followup_style_prompt else "",
                    }
                
                # 构建工具调用结果
                result = {
                    "success": True,
                    "match_type": "llm",
                    "reply_type": parsed_response.reply_type,
                    "content": parsed_response.reply_content,
                    "confidence": parsed_response.confidence,
                    "metadata": {
                        "strategy": "llm_with_tools",
                        "model": llm_response.get("model_used", "unknown"),
                        "provider": llm_response.get("provider_used", "unknown"),
                        "context_tokens": compressed_context.token_count,
                        "compression_ratio": compressed_context.compression_ratio,
                        "tool_calls_count": len(executable_tool_calls) if parsed_response.tool_calls else 0,
                        "requires_tool_result": parsed_response.requires_tool_result,
                        "tool_execution_request": tool_execution_request  # 返回工具执行请求信息
                    }
                }
            else:
                # 普通文本回复
                result = self._build_simple_result(llm_response["content"], llm_response, compressed_context)
            
            api_logger.info(f"[_llm_reply] LLM回复处理完成 - 模型: {result['metadata']['model']}, 提供商: {result['metadata']['provider']}")
            api_logger.debug(f"[_llm_reply] 回复内容: {(result.get('content') or '')[:100]}...")
            
            return result
            
        except Exception as e:
            api_logger.error(f"[_llm_reply] 大模型回复处理异常: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    def _build_no_reply_followup_prompt(
        self,
        user_name: Optional[str],
        group_config: Dict[str, Any],
        compressed_context: Any,
        user_id: Optional[str] = None,
    ) -> Dict[str, str]:
        """无客户新消息时的续聊提示词：仅依据历史记录生成跟进话术或不输出任何内容。"""
        llm_prompt = group_config.get("llm_prompt")
        base_prompt = (llm_prompt or "").strip()

        user_content_parts: List[str] = []
        if base_prompt:
            user_content_parts.append(base_prompt)
            user_content_parts.append("")

        group_id = group_config.get("group_id", "")
        group_name = group_config.get("group_name", "")
        chat_type = group_config.get("chat_type")
        if group_id or group_name:
            user_content_parts.append("## 群组信息")
            if group_id:
                user_content_parts.append(f"聊天配置ID: {group_id}")
            if group_name:
                user_content_parts.append(f"群组/私聊名称: {group_name}")
            if chat_type:
                if chat_type == ChatType.GROUP:
                    chat_type_text = "群组"
                elif chat_type == ChatType.FRIEND:
                    chat_type_text = "私聊"
                else:
                    chat_type_text = str(chat_type)
                user_content_parts.append(f"聊天类型: {chat_type_text}")

            staff_list = self._get_human_service_staff_list(group_config)
            if staff_list:
                staff_list_formatted = "[" + ", ".join([f"'{item}'" for item in staff_list]) + "]"
                user_content_parts.append(f"群内客服名单: {staff_list_formatted}")
            else:
                user_content_parts.append("群内客服名单: []")
            user_content_parts.append("")

        knowledge_base = group_config.get("knowledge_base")
        if knowledge_base:
            section_title = "## 当前商品描述" if group_config.get("is_xianyu") else "## 群组知识库"
            user_content_parts.append(section_title)
            user_content_parts.append(knowledge_base)
            user_content_parts.append("")

        user_content_parts.append("## 上下文信息")
        user_content_parts.append(f"当前时间：{format_local_now()}")
        user_content_parts.append("")
        user_content_parts.append(compressed_context.content)
        user_content_parts.append("")
        user_content_parts.append(f"用户名称：{user_name or '客户'}")
        user_content_parts.append("")
        remark = self._get_customer_remark(user_id, user_name)
        if remark:
            user_content_parts.append(f"用户备注：{remark}")
            user_content_parts.append("")
        user_content_parts.append("## 续聊任务说明")
        user_content_parts.append("当前没有客户发来的新消息。")
        user_content_parts.append(
            "仅在「客户上一轮需要回复消息，但之后长时间无新消息」时，"
            "才写一条简短、自然的跟进话术，推动对话继续。"
        )
        user_content_parts.append(
            "若客户已得到满意答复、对话自然停顿、客户已婉拒或道别、或不宜再主动打扰，"
            "则不要发送任何消息：回复内容必须为零字符，不要输出任何文字、标点、解释、"
            "markdown、引号，也不要输出「无」「空」「空字符串」「NULL」等占位说明。"
        )
        user_content_parts.append(
            "客户最后一条发言若含或明显表达下列任一类意思，同样不要发送任何消息，"
            "严禁再发活动、试用、优惠、反问式推销（例如「要不要体验一下」「最近有活动要不要了解下」等）："
            "「不用了」「先不用」「暂时不需要」「我先看看」「有需要再找你」「下次再说」「算了」"
            "及含义相近的婉拒、暂不需要、结束话题。"
        )
        user_content_parts.append(
            "若上文角色设定或业务话术与本段续聊规则冲突，以本段续聊规则为准。"
        )
        user_content_parts.append(
            "输出要求：需要续聊时，只输出要发送给客户的一段纯文本；"
            "不需要续聊时，不要输出任何内容；不要输出 JSON；不要描述思考过程。"
        )

        user_content = "\n".join(user_content_parts)
        system_message = (
            "你是「无回复续聊」任务的执行模型。硬规则：\n"
            "1）仅当从客户最后一条消息中判断出客户需要回复消息，但之后客户长时间无新消息时，才可输出一条简短跟进；\n"
            "2）客户在最后一条消息中已婉拒、道别、表示暂不需要、或对话已可自然结束时，"
            "不要输出任何内容，禁止输出「空字符串」「无」等占位词，"
            "也不得输出活动/试用/优惠/反问推销；\n"
            "3）用户消息中的「续聊任务说明」含具体触发与禁发情形，须严格遵守。"
        )
        return {"system": system_message, "user": user_content}

    async def llm_no_reply_followup(
        self,
        group_config: Dict[str, Any],
        user_id: Optional[str] = None,
        user_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """客户在配置时间内未回复时触发的续聊生成（不启用工具调用）。"""
        gc = copy.deepcopy(group_config)
        cc = dict(gc.get("context_config") or {})
        cc["include_faq_info"] = False
        cc["include_product_info"] = False
        gc["context_config"] = cc

        internal_message = "（系统：无客户新输入，仅依据历史记录判断是否续聊）"

        if self.llm_service is None:
            try:
                self.llm_service = get_llm_service()
            except RuntimeError as e:
                api_logger.warning(f"[llm_no_reply_followup] LLM服务未初始化: {e}")
                return {"success": False, "error": "LLM服务未初始化"}

        try:
            context = self._build_context(internal_message, gc, user_id, user_name)
            compressed_context = context_manager.get_optimal_context(
                context, "qwen-plus", internal_message
            )
            prompt_structure = self._build_no_reply_followup_prompt(
                user_name, gc, compressed_context, user_id=user_id
            )

            raw_llm_config_id = (gc.get("context_config") or {}).get("llm_config_id")
            try:
                llm_config_id = int(raw_llm_config_id) if raw_llm_config_id is not None else None
            except (TypeError, ValueError):
                llm_config_id = None
            if llm_config_id is not None and llm_config_id <= 0:
                llm_config_id = None

            llm_response = await self.llm_service.generate_response_with_messages(
                system_message=prompt_structure["system"],
                user_message=prompt_structure["user"],
                config_id=llm_config_id,
            )
            if not llm_response.get("success"):
                err = llm_response.get("error", "未知错误")
                api_logger.error(f"[llm_no_reply_followup] LLM调用失败: {err}")
                return {"success": False, "error": err}

            raw = (llm_response.get("content") or "").strip()
            parsed = parse_llm_response_with_tools(raw)
            if parsed is not None:
                text = (parsed.reply_content or "").strip()
                if parsed.tool_calls:
                    api_logger.info(
                        f"[llm_no_reply_followup] 忽略续聊响应中的工具调用: "
                        f"{[tc.tool_name for tc in parsed.tool_calls]}"
                    )
            else:
                text = raw
            return {"success": True, "content": text}
        except Exception as e:
            api_logger.error(f"[llm_no_reply_followup] 异常: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    def _build_context(
        self, 
        message: str, 
        group_config: Dict[str, Any],
        user_id: str = None,
        user_name: str = None
    ) -> Dict[str, Any]:
        """构建上下文"""
        api_logger.debug(f"[_build_context] 开始构建上下文 - 聊天配置ID: {group_config.get('group_id')}, 用户: {user_name}({user_id})")
        
        context = {
            "user_message": message,
            "group_info": {
                "id": group_config["group_id"],
                "name": group_config["group_name"]
            }
        }
        
        # 如果群组配置中有聊天类型，也添加到上下文中
        if "chat_type" in group_config:
            context["group_info"]["chat_type"] = group_config["chat_type"]
        # 闲鱼会话：供 send_media 等工具从 context 取 chat_id / to_id
        if group_config.get("is_xianyu"):
            if "xianyu_chat_id" in group_config:
                context["group_info"]["xianyu_chat_id"] = group_config["xianyu_chat_id"]
            if "xianyu_to_id" in group_config:
                context["group_info"]["xianyu_to_id"] = group_config["xianyu_to_id"]

        cfg_id = group_config.get("config_id")
        if cfg_id is not None:
            try:
                wc = (
                    self.db.query(WeChatConfig)
                    .filter(WeChatConfig.id == int(cfg_id))
                    .first()
                )
                if wc and getattr(wc, "wxid", None):
                    wxid = str(wc.wxid).strip()
                    if wxid:
                        context["group_info"]["bot_user_id"] = wxid
                    nick = (getattr(wc, "nickname", None) or "").strip()
                    if nick:
                        context["group_info"]["bot_display_name"] = nick
            except (TypeError, ValueError) as e:
                api_logger.debug(f"[_build_context] 跳过 bot 身份解析 config_id={cfg_id}: {e}")

        api_logger.info(f"[_build_context] 基础上下文构建完成 - 群组信息: {context['group_info']}")
        
        context_config = group_config.get("context_config", {})
        api_logger.info(f"[_build_context] 上下文配置: {context_config}")
        
        # 添加用户信息
        if context_config.get("include_user_info", True) and user_name:
            context["user_info"] = {
                "id": user_id,
                "name": user_name
            }
            api_logger.info(f"[_build_context] 添加用户信息: {context['user_info']}")
        else:
            api_logger.debug(f"[_build_context] 跳过用户信息 - include_user_info: {context_config.get('include_user_info', True)}, user_name: {user_name}")
        
        # 添加聊天配置知识库
        if group_config.get("knowledge_base"):
            context["group_knowledge"] = group_config["knowledge_base"]
            api_logger.info(f"[_build_context] 添加聊天配置知识库 - 长度: {len(str(group_config['knowledge_base']))} 字符")
        else:
            api_logger.info(f"[_build_context] 群组知识库为空")
        
        # 搜索相关FAQ和产品
        search_results = None
        if context_config.get("include_faq_info", True) or context_config.get("include_product_info", True):
            api_logger.info(f"[_build_context] 开始搜索相关FAQ和产品...")
            search_results = fts5_search_service.search_with_keywords(
                message, 
                limit=max(
                    context_config.get("max_faq_items", 3),
                    context_config.get("max_product_items", 2)
                )
            )
        
        # 处理FAQ结果
        if context_config.get("include_faq_info", True):
            if search_results and search_results.get("faqs"):
                context["relevant_faqs"] = search_results["faqs"]
                api_logger.info(f"[_build_context] 找到 {len(search_results['faqs'])} 个相关FAQ")
            else:
                api_logger.info(f"[_build_context] 未找到相关FAQ")
        else:
            api_logger.info(f"[_build_context] 跳过FAQ搜索 - include_faq_info: {context_config.get('include_faq_info', True)}")
        
        # 处理产品结果
        if context_config.get("include_product_info", True):
            if search_results and search_results.get("products"):
                context["relevant_products"] = search_results["products"]
                api_logger.info(f"[_build_context] 找到 {len(search_results['products'])} 个相关产品")
            else:
                api_logger.info(f"[_build_context] 未找到相关产品")
        else:
            api_logger.debug(f"[_build_context] 跳过产品搜索 - include_product_info: {context_config.get('include_product_info', True)}")
        
        # 添加最近的聊天记录
        if context_config.get("include_chat_history", True):
            try:
                max_history_messages = context_config.get("max_history_messages", 15)
                api_logger.info(f"[_build_context] 开始获取群组最近聊天记录... max_history_messages: {max_history_messages}")
                # 直接查询群组的最近消息
                from sqlalchemy import desc, or_
                msg_q = self.db.query(WeChatMessage).filter(
                    or_(
                        WeChatMessage.group_id == group_config.get("group_id"),
                        WeChatMessage.group_id == group_config.get("group_name"),
                    ),
                    WeChatMessage.sender_id != "system",
                )
                cfg_id = group_config.get("config_id")
                if cfg_id is not None:
                    try:
                        msg_q = msg_q.filter(
                            WeChatMessage.config_id == int(cfg_id)
                        )
                    except (TypeError, ValueError):
                        pass
                recent_messages = msg_q.order_by(
                    desc(WeChatMessage.timestamp)
                ).limit(max_history_messages).all()
                
                if recent_messages:
                    # 按时间正序排列（最老的在前）
                    recent_messages.reverse()
                    
                    chat_history = []
                    for msg in recent_messages:
                        # 跳过当前正在处理的消息（避免重复）
                        # if msg.content == message and msg.sender_name == user_name:
                            # continue
                            
                        chat_history.append({
                            "sender_id": msg.sender_id,
                            "sender_name": msg.sender_name,
                            "content": msg.content,
                            "timestamp": format_local_datetime(msg.timestamp, "%H:%M:%S"),
                            "message_type": msg.message_type,
                        })
                    
                    if chat_history:
                        context["recent_chat_history"] = chat_history
                        api_logger.info(f"[_build_context] 添加最近聊天记录 - 共 {len(chat_history)} 条消息")
                    else:
                        api_logger.info(f"[_build_context] 过滤后无可用聊天记录")
                else:
                    api_logger.info(f"[_build_context] 未找到最近聊天记录")
                    
            except Exception as e:
                api_logger.error(f"[_build_context] 获取聊天记录失败: {str(e)}")
        else:
            api_logger.debug(f"[_build_context] 跳过聊天记录 - include_chat_history: {context_config.get('include_chat_history', True)}")
        
        api_logger.info(f"[_build_context] 上下文构建完成 - 包含字段: {list(context.keys())}")
        return context
    
    def _get_customer_remark(
        self, user_id: Optional[str], user_name: Optional[str]
    ) -> Optional[str]:
        """根据 user_id（微信号）或 user_name（客户姓名）查 customers 表，返回备注；无匹配或备注为空则返回 None。"""
        customer = None
        if user_id and str(user_id).strip():
            customer = (
                self.db.query(Customer)
                .filter(Customer.wechat_id == user_id.strip())
                .first()
            )
        if customer is None and user_name and str(user_name).strip():
            customer = (
                self.db.query(Customer)
                .filter(Customer.name == user_name.strip())
                .first()
            )
        if not customer:
            return None
        notes = (customer.notes or "").strip()
        return notes if notes else None
    
    def _build_prompt(
        self, 
        user_name: str,
        message: str, 
        group_config: Dict[str, Any],
        compressed_context: Any,
        user_id: Optional[str] = None,
    ) -> Dict[str, str]:
        """构建提示词 - 返回system和user消息"""
        api_logger.debug(f"[_build_prompt] 开始构建提示词 - 聊天配置ID: {group_config.get('group_id')}")
        
        # 基础角色设定（放在user消息中）
        # 处理 llm_prompt 为 None 或空字符串的情况
        llm_prompt = group_config.get("llm_prompt")
        if not llm_prompt or not llm_prompt.strip():
            # base_prompt = "你是一个专业的客服助手，请根据用户的问题提供准确、友好的回答。"
            base_prompt = ""
        else:
            base_prompt = llm_prompt
        api_logger.debug(f"[_build_prompt] 基础角色设定: {base_prompt[:100] if base_prompt else '(空)'}...")
        
        # 构建user消息内容
        user_content_parts = []
        
        # 首先添加聊天配置定义的大模型提示词
        user_content_parts.append(base_prompt)
        user_content_parts.append("")
        
        # 添加聊天配置信息
        group_id = group_config.get("group_id", "")
        group_name = group_config.get("group_name", "")
        chat_type = group_config.get("chat_type")
        if group_id or group_name:
            user_content_parts.append(f"## 群组信息")
            if group_id:
                user_content_parts.append(f"聊天配置ID: {group_id}")
            if group_name:
                user_content_parts.append(f"群组/私聊名称: {group_name}")
            if chat_type:
                # 将 ChatType 枚举转换为中文显示
                if chat_type == ChatType.GROUP:
                    chat_type_text = "群组"
                elif chat_type == ChatType.FRIEND:
                    chat_type_text = "私聊"
                else:
                    chat_type_text = str(chat_type)
                user_content_parts.append(f"聊天类型: {chat_type_text}")
            
            # 添加群内客服名单
            staff_list = self._get_human_service_staff_list(group_config)
            if staff_list:
                # 将列表格式化为Python列表格式，每个元素用引号包裹
                staff_list_formatted = "[" + ", ".join([f"'{item}'" for item in staff_list]) + "]"
                user_content_parts.append(f"群内客服名单: {staff_list_formatted}")
            else:
                user_content_parts.append(f"群内客服名单: []")
            
            user_content_parts.append("")
        
        # 添加聊天配置知识库或闲鱼当前商品描述（如果存在）
        knowledge_base = group_config.get("knowledge_base")
        if knowledge_base:
            section_title = "## 当前商品描述" if group_config.get("is_xianyu") else "## 群组知识库"
            user_content_parts.append(section_title)
            user_content_parts.append(knowledge_base)
            user_content_parts.append("")
        
        # 添加上下文和用户问题
        user_content_parts.append("## 上下文信息")
        user_content_parts.append(f"当前时间：{format_local_now()}")
        user_content_parts.append("")
        user_content_parts.append(compressed_context.content)
        user_content_parts.append("")
        user_content_parts.append(f"用户名称：{user_name}")
        user_content_parts.append("")
        remark = self._get_customer_remark(user_id, user_name)
        if remark:
            user_content_parts.append(f"用户备注：{remark}")
            user_content_parts.append("")
        user_content_parts.append(f"用户问题：{message}")
        user_content_parts.append("")
        # user_content_parts.append("请根据以上信息，为用户提供准确、有用的回答。回答要简洁明了。")
        
        user_content = "\n".join(user_content_parts)
        
        # System消息为空或使用默认提示
        system_content = ""
        
        prompt_structure = {
            "system": system_content,
            "user": user_content
        }
        
        api_logger.debug(f"[_build_prompt] 提示词构建完成 - system长度: {len(base_prompt)} 字符, user长度: {len(user_content)} 字符")
        api_logger.debug(f"[_build_prompt] 压缩上下文长度: {len(compressed_context.content)} 字符")
        api_logger.info(f"[_build_prompt] System提示词: {base_prompt}")
        api_logger.info(f"[_build_prompt] User提示词: {user_content[:200]}...")
        
        return prompt_structure
    
    def _resolve_allowed_tool_names(self, group_config: Dict[str, Any]) -> set[str]:
        """
        根据平台配置与 selected_tools_calling 解析允许的工具集合。
        - selected_tools_calling 为 None/'None' => 全选（仅包含 tool.is_enabled 的工具）
        - selected_tools_calling 为 [] => 允许集合为空（不触发工具调用）
        """
        try:
            config_manager = get_config_manager(self.db)
            group_config = group_config or {}

            platform = group_config.get("llm_platform")
            if not platform:
                platform = "xianyu" if group_config.get("is_xianyu") else "wechat"

            enable_tools_calling = config_manager.get_config(f"{platform}.enable_tools_calling", False)
            if not enable_tools_calling:
                api_logger.debug(f"[_resolve_allowed_tool_names] {platform} 未启用工具调用，跳过")
                return set()

            selected_value = config_manager.get_config(f"{platform}.selected_tools_calling", None)

            # 规范化：None/'None' => None（全选），list/array => set（子集）
            selected_normalized: Optional[set[str]]
            if selected_value is None:
                selected_normalized = None
            elif isinstance(selected_value, str):
                v = selected_value.strip()
                if v.lower() in ("none", "null", ""):
                    selected_normalized = None
                else:
                    # 兼容 value 被错误存成字符串的情况（如 "['tool_a']"）
                    try:
                        parsed = json.loads(v)
                        if isinstance(parsed, list):
                            selected_normalized = set(str(x) for x in parsed)
                        else:
                            selected_normalized = None
                    except Exception:
                        selected_normalized = None
            elif isinstance(selected_value, list):
                selected_normalized = set(str(x) for x in selected_value)
            else:
                selected_normalized = None

            allowed: set[str] = set()
            for tool_name in tool_registry.list_tools():
                tool = tool_registry.get_tool(tool_name)
                if not tool or not tool.is_enabled():
                    continue
                if selected_normalized is None:
                    allowed.add(tool_name)
                elif tool_name in selected_normalized:
                    allowed.add(tool_name)

            if not allowed:
                api_logger.debug(f"[_resolve_allowed_tool_names] {platform} 允许工具为空，跳过工具调用")
            return allowed
        except Exception as e:
            api_logger.warning(f"[_resolve_allowed_tool_names] 解析允许工具失败: {e}")
            return set()

    def _should_use_tools(self, message: str, context: Any, group_config: Dict[str, Any]) -> bool:
        """判断是否需要使用工具调用 - 基于平台配置与选中工具"""
        allowed_tool_names = self._resolve_allowed_tool_names(group_config)
        return bool(allowed_tool_names)
    
    def _build_tool_calling_prompt(
        self, 
        user_name: str, 
        message: str, 
        group_config: Dict[str, Any], 
        compressed_context: Any,
        user_id: Optional[str] = None,
    ) -> Dict[str, str]:
        """构建支持工具调用的提示词 - 返回system和user消息"""
        tools_description = self._get_tools_description(group_config)
        
        # 获取群组定义的大模型提示词
        # 处理 llm_prompt 为 None 或空字符串的情况
        llm_prompt = group_config.get("llm_prompt")
        if not llm_prompt or not llm_prompt.strip():
            base_prompt = "你是一个专业的客服助手，请根据用户的问题提供准确、友好的回答。"
        else:
            base_prompt = llm_prompt
        api_logger.debug(f"[_build_tool_calling_prompt] 群组提示词: {base_prompt[:100] if base_prompt else '(空)'}...")
        
        # System消息：只包含工具调用相关说明
        system_content = f"""你是一个智能AI助手，可以调用各种工具来帮助用户。

## 可用工具
{tools_description}

## 回复格式
当需要调用工具时，请使用以下JSON格式：
- `reply_content` 可为字符串（单条消息），或数组（多条消息依次发送）：字符串数组如 `["段1","段2"]`，或与关键词组合消息相同的对象数组 `[{{"type":"text","content":"段1"}}]`；多条时 `reply_type` 设为 `combined`。
- `tool_calls` 中只需填写 `tool_name` 与 `parameters`（`tool_type` 可省略，系统会按工具名称自动识别）。
```json
{{
  "reply_content": "回复给用户的内容",
  "reply_type": "text",
  "requires_tool_result": false,
  "tool_calls": [
    {{
      "tool_name": "工具名称",
      "parameters": {{"参数名": "参数值"}},
      "description": "工具调用描述（可选）"
    }}
  ],
  "confidence": 0.9
}}
```
多段回复示例：
```json
{{
  "reply_content": ["第一段说明", "第二段补充"],
  "reply_type": "combined",
  "requires_tool_result": false,
  "tool_calls": [],
  "confidence": 0.9
}}
```

关于 `requires_tool_result` 的规则：
- 默认设置为 `false`，保持单回合回复（先回复，再后台执行工具）。
- 仅当用户消息或群组提示词明确要求“必须基于工具结果再生成最终回复”时，设置为 `true`。

## 无需回复
当用户问题已在聊天记录中被 self 回复过、或当前无需向用户发送任何消息时：
- 必须返回 JSON，禁止输出解释性中文或思考过程。
- 使用空回复格式：
```json
{{
  "reply_content": "",
  "reply_type": "text",
  "requires_tool_result": false,
  "tool_calls": [],
  "confidence": 0.9
}}
```
- 禁止输出「无需回复」「没有新消息」「等待用户回应」等说明文字；这些不是发给用户的内容。

## 输出要求
无论是否需要回复、是否需要调用工具，**每次都必须只输出一条合法 JSON**，禁止输出纯文本或非 JSON 内容。

请根据用户的消息和上下文生成合适的 JSON 回复；需要调用工具时在 tool_calls 中填写，无需回复时使用上述空回复 JSON。"""

        # User消息：当前上下文和用户问题
        # 构建用户消息内容
        user_content_parts = []
        
        # 首先添加聊天配置定义的大模型提示词
        user_content_parts.append(base_prompt)
        user_content_parts.append("")
        
        # 添加聊天配置信息
        group_id = group_config.get("group_id", "")
        group_name = group_config.get("group_name", "")
        chat_type = group_config.get("chat_type")
        if group_id or group_name:
            user_content_parts.append(f"## 群组信息")
            if group_id:
                user_content_parts.append(f"聊天配置ID: {group_id}")
            if group_name:
                user_content_parts.append(f"群组/私聊名称: {group_name}")
            if chat_type:
                # 将 ChatType 枚举转换为中文显示
                if chat_type == ChatType.GROUP:
                    chat_type_text = "群组"
                elif chat_type == ChatType.FRIEND:
                    chat_type_text = "私聊"
                else:
                    chat_type_text = str(chat_type)
                user_content_parts.append(f"聊天类型: {chat_type_text}")
            
            # 添加群内客服名单
            staff_list = self._get_human_service_staff_list(group_config)
            if staff_list:
                # 将列表格式化为Python列表格式，每个元素用引号包裹
                staff_list_formatted = "[" + ", ".join([f"'{item}'" for item in staff_list]) + "]"
                user_content_parts.append(f"群内客服名单: {staff_list_formatted}")
            else:
                user_content_parts.append(f"群内客服名单: []")
            
            user_content_parts.append("")
        
        # 添加聊天配置知识库或闲鱼当前商品描述（如果存在）
        knowledge_base = group_config.get("knowledge_base")
        if knowledge_base:
            section_title = "## 当前商品描述" if group_config.get("is_xianyu") else "## 群组知识库"
            user_content_parts.append(section_title)
            user_content_parts.append(knowledge_base)
            user_content_parts.append("")
        
        # 添加当前对话上下文
        user_content_parts.append("## 上下文信息")
        user_content_parts.append(f"当前时间：{format_local_now()}")
        user_content_parts.append("")
        user_content_parts.append(compressed_context.content)
        user_content_parts.append("")
        user_content_parts.append(f"用户名称：{user_name}")
        user_content_parts.append("")
        remark = self._get_customer_remark(user_id, user_name)
        if remark:
            user_content_parts.append(f"用户备注：{remark}")
            user_content_parts.append("")
        user_content_parts.append(f"用户问题：{message}")
        user_content_parts.append("")
        # user_content_parts.append("请根据以上信息，为用户提供准确、有用的回答。回答要简洁明了。")
        user_content = "\n".join(user_content_parts)

        return {
            "system": system_content,
            "user": user_content
        }
    
    def _get_tools_description(self, group_config: Dict[str, Any]) -> str:
        """获取（当前平台）允许的工具描述"""
        allowed_tool_names = self._resolve_allowed_tool_names(group_config)
        if not allowed_tool_names:
            return "暂无可用工具"

        tools_info: List[str] = []
        for tool_name in sorted(allowed_tool_names):
            tool = tool_registry.get_tool(tool_name)
            if not tool or not tool.is_enabled():
                continue
            tool_info = tool.get_tool_info()
            tools_info.append(
                f"""
### {tool_info['description']}
- 工具名称: {tool_name}
- 参数: {json.dumps(tool_info['parameters'], ensure_ascii=False, indent=2)}
"""
            )

        return "\n".join(tools_info) if tools_info else "暂无可用工具"
    
    
    def _build_simple_result(self, content: str, llm_response: Dict[str, Any], compressed_context: Any) -> Dict[str, Any]:
        """构建简单文本回复结果"""
        return {
            "success": True,
            "match_type": "llm",
            "reply_type": MessageType.TEXT,
            "content": content,
            "confidence": 0.8,
            "metadata": {
                "strategy": "llm",
                "model": llm_response.get("model_used", "unknown"),
                "provider": llm_response.get("provider_used", "unknown"),
                "context_tokens": compressed_context.token_count,
                "compression_ratio": compressed_context.compression_ratio
            }
        }
    
    def _record_reply_history(
        self, 
        group_id: str, 
        user_message: str, 
        reply_result: Dict[str, Any]
    ):
        """记录回复历史"""
        api_logger.debug(f"[_record_reply_history] 开始记录回复历史 - 聊天配置ID: {group_id}")
        api_logger.debug(f"[_record_reply_history] 用户消息长度: {len(user_message)} 字符")
        api_logger.debug(f"[_record_reply_history] 回复结果: {reply_result}")
        
        try:
            # 这里应该记录到聊天记录表
            # 暂时只记录日志
            strategy = reply_result.get('metadata', {}).get('strategy', 'unknown')
            success = reply_result.get('success', False)
            reply_type = reply_result.get('reply_type', 'unknown')
            
            api_logger.info(f"[_record_reply_history] 回复历史记录 - 群组: {group_id}, 策略: {strategy}, 成功: {success}, 类型: {reply_type}")
            
            if success:
                confidence = reply_result.get('confidence', 0.0)
                content_length = len(reply_result.get('content', ''))
                api_logger.debug(f"[_record_reply_history] 回复详情 - 置信度: {confidence}, 内容长度: {content_length} 字符")
                
                # 记录策略特定的元数据
                metadata = reply_result.get('metadata', {})
                if strategy == 'keyword':
                    api_logger.debug(f"[_record_reply_history] 关键词回复元数据 - 关键词ID: {metadata.get('keyword_id')}, 关键词: {metadata.get('keyword')}")
                elif strategy == 'faq':
                    api_logger.debug(f"[_record_reply_history] FAQ回复元数据 - FAQ ID: {metadata.get('faq_id')}, 分类: {metadata.get('category')}")
                elif strategy == 'llm':
                    api_logger.debug(f"[_record_reply_history] LLM回复元数据 - 模型: {metadata.get('model')}, 提供商: {metadata.get('provider')}, 上下文Token: {metadata.get('context_tokens')}")
            else:
                error = reply_result.get('error', '未知错误')
                api_logger.debug(f"[_record_reply_history] 回复失败 - 错误: {error}")
            
            api_logger.debug(f"[_record_reply_history] 回复历史记录完成")
            
        except Exception as e:
            api_logger.error(f"[_record_reply_history] 记录回复历史失败: {e}", exc_info=True)