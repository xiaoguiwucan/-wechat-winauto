"""
消息处理核心服务

整合所有已开发模块，提供智能的消息处理和回复生成功能
"""
import asyncio
import time
import uuid
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, desc

from models.message_processing import (
    Conversation, ConversationMessage, IntentPattern, ProcessingRule,
    ResponseTemplate, ProcessingLog, ContextSession, MessageProcessingConfig
)
from schemas.message_processing import (
    IncomingMessage, MessageContext, IntentRecognitionResult, ProcessingResult,
    ResponseCandidate, MessageProcessRequest, BatchProcessRequest, BatchProcessResult,
    ProcessingStrategy, IntentType, SentimentType, MessageType, ProcessingPriority,
    ProcessingConfig, ProcessingStats, MessageTestRequest, MessageTestResult,
    RoutingResult, ModuleResponse
)

# 导入其他服务
from services.faq_service import FAQService
from services.keyword_service import KeywordService
from services.product_service import ProductService
from services.llm_service import LLMService

# 导入工具
from utils.text_similarity import text_similarity
from utils.keyword_matcher import advanced_keyword_matcher
from utils.product_search import product_search_engine
from config.logging import api_logger


class IntentRecognizer:
    """意图识别器"""
    
    def __init__(self, db: Session):
        self.db = db
        
        # 预定义意图关键词
        self.intent_keywords = {
            IntentType.GREETING: ["你好", "hi", "hello", "早上好", "下午好", "晚上好", "在吗"],
            IntentType.FAQ_INQUIRY: ["怎么", "如何", "为什么", "什么是", "问题", "帮助"],
            IntentType.PRODUCT_INQUIRY: ["产品", "商品", "价格", "功能", "参数", "规格"],
            IntentType.PRODUCT_RECOMMEND: ["推荐", "建议", "哪个好", "选择", "比较"],
            IntentType.COMPLAINT: ["投诉", "不满", "问题", "故障", "bug", "错误"],
            IntentType.PRAISE: ["好", "棒", "优秀", "满意", "赞", "表扬"],
            IntentType.ORDER_INQUIRY: ["订单", "下单", "购买", "支付"],
            IntentType.REFUND_INQUIRY: ["退款", "退货", "退费", "取消订单"],
            IntentType.SHIPPING_INQUIRY: ["物流", "快递", "发货", "配送", "收货"],
            IntentType.PRICE_INQUIRY: ["多少钱", "价格", "费用", "成本", "优惠"],
            IntentType.GOODBYE: ["再见", "拜拜", "goodbye", "bye", "88"],
            IntentType.CHITCHAT: ["聊天", "闲聊", "无聊", "天气"]
        }
        
        # 情感关键词
        self.sentiment_keywords = {
            SentimentType.POSITIVE: ["好", "棒", "优秀", "满意", "开心", "高兴"],
            SentimentType.NEGATIVE: ["不好", "差", "糟糕", "不满", "生气", "愤怒"],
            SentimentType.ANGRY: ["愤怒", "气死了", "太气人", "恼火", "烦躁"],
            SentimentType.CONFUSED: ["不懂", "困惑", "不明白", "搞不清"],
            SentimentType.SATISFIED: ["满意", "不错", "挺好", "可以"]
        }
    
    async def recognize_intent(self, message: str, context: Optional[MessageContext] = None) -> IntentRecognitionResult:
        """识别消息意图"""
        try:
            # 基于关键词的简单意图识别
            best_intent = IntentType.UNKNOWN
            best_confidence = 0.0
            matched_keywords = []
            
            message_lower = message.lower()
            
            for intent, keywords in self.intent_keywords.items():
                matches = [kw for kw in keywords if kw in message_lower]
                if matches:
                    confidence = len(matches) / len(keywords)
                    if confidence > best_confidence:
                        best_confidence = confidence
                        best_intent = intent
                        matched_keywords = matches
            
            # 情感分析
            sentiment = SentimentType.NEUTRAL
            sentiment_score = 0.0
            
            for sent_type, keywords in self.sentiment_keywords.items():
                matches = [kw for kw in keywords if kw in message_lower]
                if matches:
                    sentiment = sent_type
                    sentiment_score = len(matches) / len(keywords)
                    break
            
            # 提取实体（简单实现）
            entities = self._extract_entities(message)
            
            return IntentRecognitionResult(
                intent=best_intent,
                confidence=min(best_confidence, 1.0),
                entities=entities,
                keywords=matched_keywords,
                sentiment=sentiment,
                sentiment_score=sentiment_score
            )
            
        except Exception as e:
            api_logger.error(f"意图识别失败: {e}")
            return IntentRecognitionResult(
                intent=IntentType.UNKNOWN,
                confidence=0.0,
                entities={},
                keywords=[],
                sentiment=SentimentType.NEUTRAL,
                sentiment_score=0.0
            )
    
    def _extract_entities(self, message: str) -> Dict[str, Any]:
        """提取实体（简单实现）"""
        entities = {}
        
        # 提取数字
        import re
        numbers = re.findall(r'\d+', message)
        if numbers:
            entities['numbers'] = numbers
        
        # 提取产品相关词汇
        product_words = ["手机", "电脑", "平板", "耳机", "音响", "电视", "冰箱"]
        found_products = [word for word in product_words if word in message]
        if found_products:
            entities['products'] = found_products
        
        return entities


class MessageRouter:
    """消息路由器"""
    
    def __init__(self, db: Session):
        self.db = db
        self.faq_service = FAQService(db)
        self.keyword_service = KeywordService(db)
        self.product_service = ProductService(db)
        self.llm_service = LLMService(db)
    
    async def route_message(
        self, 
        message: IncomingMessage, 
        intent_result: IntentRecognitionResult,
        strategy: ProcessingStrategy = ProcessingStrategy.SMART
    ) -> List[ResponseCandidate]:
        """路由消息到合适的处理模块"""
        candidates = []
        
        try:
            # 根据策略决定处理顺序
            if strategy == ProcessingStrategy.KEYWORD_FIRST:
                order = ["keyword", "faq", "product", "llm"]
            elif strategy == ProcessingStrategy.FAQ_FIRST:
                order = ["faq", "keyword", "product", "llm"]
            elif strategy == ProcessingStrategy.LLM_FIRST:
                order = ["llm", "faq", "keyword", "product"]
            else:  # SMART 或 BALANCED
                order = self._get_smart_order(intent_result.intent)
            
            # 并行处理模块
            tasks = []
            for module in order:
                if module == "keyword":
                    tasks.append(self._process_keyword(message.content))
                elif module == "faq":
                    tasks.append(self._process_faq(message.content))
                elif module == "product":
                    tasks.append(self._process_product(message.content, intent_result.intent))
                elif module == "llm":
                    tasks.append(self._process_llm(message.content, intent_result))
            
            # 并发执行
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # 处理结果
            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    api_logger.error(f"模块 {order[i]} 处理失败: {result}")
                    continue
                    
                if result:
                    candidates.extend(result)
            
            # 按置信度排序
            candidates.sort(key=lambda x: x.confidence, reverse=True)
            
            return candidates[:5]  # 返回前5个候选
            
        except Exception as e:
            api_logger.error(f"消息路由失败: {e}")
            return []
    
    def _get_smart_order(self, intent: IntentType) -> List[str]:
        """根据意图智能决定处理顺序"""
        if intent == IntentType.FAQ_INQUIRY:
            return ["faq", "keyword", "llm", "product"]
        elif intent in [IntentType.PRODUCT_INQUIRY, IntentType.PRODUCT_RECOMMEND]:
            return ["product", "keyword", "faq", "llm"]
        elif intent == IntentType.GREETING:
            return ["keyword", "faq", "llm"]
        else:
            return ["keyword", "faq", "product", "llm"]
    
    async def _process_keyword(self, message: str) -> List[ResponseCandidate]:
        """处理关键词匹配"""
        try:
            from schemas.keyword import KeywordSearchRequest
            
            search_req = KeywordSearchRequest(text=message, limit=3)
            matches = self.keyword_service.search_text(search_req)
            candidates = []
            
            for match in matches[:3]:  # 取前3个匹配
                candidates.append(ResponseCandidate(
                    content=match.reply_content,
                    source="keyword",
                    confidence=match.confidence,
                    response_type="keyword_match",
                    metadata={"keyword_id": match.keyword_id, "match_type": match.match_type}
                ))
            
            return candidates
            
        except Exception as e:
            api_logger.error(f"关键词处理失败: {e}")
            return []
    
    async def _process_faq(self, message: str) -> List[ResponseCandidate]:
        """处理FAQ匹配"""
        try:
            from schemas.faq import FAQSearchRequest
            
            search_req = FAQSearchRequest(query=message, limit=3)
            search_result = self.faq_service.search_faq(search_req)
            
            candidates = []
            for faq in search_result:
                candidates.append(ResponseCandidate(
                    content=faq.answer,
                    source="faq",
                    confidence=faq.similarity_score if hasattr(faq, 'similarity_score') else 0.7,
                    response_type="faq_match",
                    metadata={"faq_id": faq.id, "question": faq.question}
                ))
            
            return candidates
            
        except Exception as e:
            api_logger.error(f"FAQ处理失败: {e}")
            return []
    
    async def _process_product(self, message: str, intent: IntentType) -> List[ResponseCandidate]:
        """处理商品相关查询"""
        try:
            candidates = []
            
            if intent in [IntentType.PRODUCT_INQUIRY, IntentType.PRODUCT_RECOMMEND]:
                from schemas.product import ProductSearchRequest
                
                search_req = ProductSearchRequest(query=message, limit=3)
                search_result = self.product_service.search_products(search_req)
                
                for product in search_result.products:
                    if intent == IntentType.PRODUCT_RECOMMEND:
                        content = f"我推荐您看看这个商品：{product.name}\n{product.description}\n价格：{product.price}"
                    else:
                        content = f"找到相关商品：{product.name}\n{product.description}"
                    
                    candidates.append(ResponseCandidate(
                        content=content,
                        source="product",
                        confidence=0.8,
                        response_type="product_info",
                        metadata={"product_id": product.id, "intent": intent}
                    ))
            
            return candidates
            
        except Exception as e:
            api_logger.error(f"商品处理失败: {e}")
            return []
    
    async def _process_llm(self, message: str, intent_result: IntentRecognitionResult) -> List[ResponseCandidate]:
        """处理LLM生成回复"""
        try:
            from schemas.llm import ChatRequest, ChatMessage, MessageRole
            
            # 构建系统提示
            system_prompt = f"你是一个智能客服助手。用户的意图是：{intent_result.intent}，情感倾向：{intent_result.sentiment}。请友好、专业地回答用户问题。"
            
            chat_req = ChatRequest(
                messages=[
                    ChatMessage(role=MessageRole.SYSTEM, content=system_prompt),
                    ChatMessage(role=MessageRole.USER, content=message)
                ],
                temperature=0.3,
                max_tokens=200
            )
            
            response = await self.llm_service.chat(chat_req)
            
            if response and response.content:
                return [ResponseCandidate(
                    content=response.content,
                    source="llm",
                    confidence=0.6,  # LLM的基础置信度
                    response_type="llm_generated",
                    metadata={"model": response.model_used, "provider": response.provider_used}
                )]
            
            return []
            
        except Exception as e:
            api_logger.error(f"LLM处理失败: {e}")
            return []


class MessageProcessingService:
    """消息处理核心服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.intent_recognizer = IntentRecognizer(db)
        self.message_router = MessageRouter(db)
    
    async def process_message(self, request: MessageProcessRequest) -> ProcessingResult:
        """处理单个消息"""
        start_time = time.time()
        message_id = str(uuid.uuid4())
        
        try:
            # 1. 意图识别
            intent_result = await self.intent_recognizer.recognize_intent(
                request.message.content, 
                request.context
            )
            
            # 2. 消息路由和处理
            candidates = await self.message_router.route_message(
                request.message,
                intent_result,
                request.strategy
            )
            
            # 3. 选择最佳回复
            selected_response = self._select_best_response(candidates, intent_result)
            
            # 4. 判断是否需要人工干预
            needs_human = self._should_escalate_to_human(intent_result, candidates)
            
            # 5. 确定优先级
            priority = self._determine_priority(intent_result, request.message)
            
            processing_time = time.time() - start_time
            
            # 6. 保存处理结果
            result = ProcessingResult(
                message_id=message_id,
                intent_result=intent_result,
                candidates=candidates,
                selected_response=selected_response,
                processing_time=processing_time,
                used_modules=[c.source for c in candidates],
                should_reply=len(candidates) > 0,
                needs_human=needs_human,
                priority=priority
            )
            
            # 7. 记录日志
            await self._log_processing(request, result)
            
            # 8. 更新对话上下文
            if request.context:
                await self._update_conversation(request, result)
            
            return result
            
        except Exception as e:
            api_logger.error(f"消息处理失败: {e}")
            processing_time = time.time() - start_time
            
            return ProcessingResult(
                message_id=message_id,
                intent_result=IntentRecognitionResult(
                    intent=IntentType.UNKNOWN,
                    confidence=0.0,
                    entities={},
                    keywords=[],
                    sentiment=SentimentType.NEUTRAL,
                    sentiment_score=0.0
                ),
                candidates=[],
                selected_response=None,
                processing_time=processing_time,
                used_modules=[],
                should_reply=False,
                needs_human=True,
                priority=ProcessingPriority.HIGH
            )
    
    def _select_best_response(
        self, 
        candidates: List[ResponseCandidate], 
        intent_result: IntentRecognitionResult
    ) -> Optional[ResponseCandidate]:
        """选择最佳回复"""
        if not candidates:
            return None
        
        # 根据意图调整置信度权重
        weighted_candidates = []
        for candidate in candidates:
            weight = 1.0
            
            # 根据来源调整权重
            if intent_result.intent == IntentType.FAQ_INQUIRY and candidate.source == "faq":
                weight *= 1.5
            elif intent_result.intent in [IntentType.PRODUCT_INQUIRY, IntentType.PRODUCT_RECOMMEND] and candidate.source == "product":
                weight *= 1.5
            elif candidate.source == "keyword":
                weight *= 1.2
            
            # 根据置信度调整
            adjusted_confidence = candidate.confidence * weight
            weighted_candidates.append((candidate, adjusted_confidence))
        
        # 选择调整后置信度最高的
        weighted_candidates.sort(key=lambda x: x[1], reverse=True)
        
        best_candidate = weighted_candidates[0][0]
        
        # 如果最高置信度仍然很低，返回None
        if weighted_candidates[0][1] < 0.3:
            return None
        
        return best_candidate
    
    def _should_escalate_to_human(
        self, 
        intent_result: IntentRecognitionResult, 
        candidates: List[ResponseCandidate]
    ) -> bool:
        """判断是否需要人工干预"""
        # 意图识别置信度太低
        if intent_result.confidence < 0.3:
            return True
        
        # 没有合适的回复候选
        if not candidates or max(c.confidence for c in candidates) < 0.4:
            return True
        
        # 情感为愤怒
        if intent_result.sentiment == SentimentType.ANGRY:
            return True
        
        # 投诉类意图
        if intent_result.intent == IntentType.COMPLAINT:
            return True
        
        return False
    
    def _determine_priority(
        self, 
        intent_result: IntentRecognitionResult, 
        message: IncomingMessage
    ) -> ProcessingPriority:
        """确定处理优先级"""
        # VIP用户或重要群组
        if message.group_name and "VIP" in message.group_name:
            return ProcessingPriority.HIGH
        
        # 投诉或愤怒情绪
        if (intent_result.intent == IntentType.COMPLAINT or 
            intent_result.sentiment == SentimentType.ANGRY):
            return ProcessingPriority.URGENT
        
        # 订单或退款相关
        if intent_result.intent in [IntentType.ORDER_INQUIRY, IntentType.REFUND_INQUIRY]:
            return ProcessingPriority.HIGH
        
        return ProcessingPriority.NORMAL
    
    async def _log_processing(self, request: MessageProcessRequest, result: ProcessingResult):
        """记录处理日志"""
        try:
            log = ProcessingLog(
                message_id=result.message_id,
                conversation_id=request.context.conversation_id if request.context else None,
                user_id=request.message.sender_id,
                group_id=request.message.group_id,
                processing_strategy=request.strategy,
                used_modules=result.used_modules,
                processing_steps=[],  # 可以添加详细步骤
                intent_result=result.intent_result.dict(),
                response_candidates=[c.dict() for c in result.candidates],
                selected_response=result.selected_response.dict() if result.selected_response else None,
                processing_time=result.processing_time,
                module_timings={},  # 可以添加各模块耗时
                success=True,
                needs_human=result.needs_human
            )
            
            self.db.add(log)
            self.db.commit()
            
        except Exception as e:
            api_logger.error(f"记录处理日志失败: {e}")
    
    async def _update_conversation(self, request: MessageProcessRequest, result: ProcessingResult):
        """更新对话上下文"""
        try:
            if not request.context or not request.context.conversation_id:
                return
            
            # 查找或创建对话
            conversation = self.db.query(Conversation).filter(
                Conversation.conversation_id == request.context.conversation_id
            ).first()
            
            if not conversation:
                conversation = Conversation(
                    conversation_id=request.context.conversation_id,
                    user_id=request.message.sender_id,
                    user_name=request.message.sender_name,
                    group_id=request.message.group_id,
                    group_name=request.message.group_name,
                    source=request.message.source,
                    dominant_intent=result.intent_result.intent
                )
                self.db.add(conversation)
            
            # 更新对话信息
            conversation.message_count += 1
            conversation.last_activity = datetime.now()
            
            # 创建消息记录
            message_record = ConversationMessage(
                conversation_id=request.context.conversation_id,
                message_id=result.message_id,
                sequence_number=conversation.message_count,
                content=request.message.content,
                message_type=request.message.message_type,
                sender_type="user",
                sender_id=request.message.sender_id,
                sender_name=request.message.sender_name,
                intent_type=result.intent_result.intent,
                intent_confidence=result.intent_result.confidence,
                sentiment_type=result.intent_result.sentiment,
                sentiment_score=result.intent_result.sentiment_score,
                response_content=result.selected_response.content if result.selected_response else None,
                response_source=result.selected_response.source if result.selected_response else None,
                response_confidence=result.selected_response.confidence if result.selected_response else None,
                processing_time=result.processing_time,
                needs_human=result.needs_human,
                entities=result.intent_result.entities,
                keywords=result.intent_result.keywords,
                processed_at=datetime.now()
            )
            
            self.db.add(message_record)
            self.db.commit()
            
        except Exception as e:
            api_logger.error(f"更新对话上下文失败: {e}")
            self.db.rollback()
    
    async def batch_process(self, request: BatchProcessRequest) -> BatchProcessResult:
        """批量处理消息"""
        start_time = time.time()
        results = []
        errors = []
        
        # 使用信号量控制并发
        semaphore = asyncio.Semaphore(request.parallel_limit)
        
        async def process_single(message_req: MessageProcessRequest) -> Optional[ProcessingResult]:
            async with semaphore:
                try:
                    return await self.process_message(message_req)
                except Exception as e:
                    errors.append({
                        "message_id": str(uuid.uuid4()),
                        "error": str(e)
                    })
                    if request.fail_fast:
                        raise
                    return None
        
        # 并发处理
        tasks = [process_single(msg_req) for msg_req in request.messages]
        completed_results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 收集结果
        successful = 0
        for result in completed_results:
            if isinstance(result, ProcessingResult):
                results.append(result)
                successful += 1
            elif isinstance(result, Exception):
                errors.append({
                    "message_id": str(uuid.uuid4()),
                    "error": str(result)
                })
        
        processing_time = time.time() - start_time
        
        return BatchProcessResult(
            total=len(request.messages),
            successful=successful,
            failed=len(errors),
            results=results,
            errors=errors,
            processing_time=processing_time
        )
    
    async def test_message(self, request: MessageTestRequest) -> MessageTestResult:
        """测试消息处理"""
        try:
            # 构建测试请求
            test_message = IncomingMessage(
                content=request.message_content,
                message_type=MessageType.TEXT,
                source="test",
                sender_id=request.sender_id,
                group_id=request.group_id
            )
            
            process_req = MessageProcessRequest(
                message=test_message,
                strategy=request.strategy
            )
            
            # 处理消息
            result = await self.process_message(process_req)
            
            debug_info = None
            if request.include_debug:
                debug_info = {
                    "intent_confidence": result.intent_result.confidence,
                    "candidate_count": len(result.candidates),
                    "best_candidate_source": result.selected_response.source if result.selected_response else None,
                    "processing_modules": result.used_modules,
                    "needs_human": result.needs_human
                }
            
            return MessageTestResult(
                success=True,
                result=result,
                debug_info=debug_info,
                processing_steps=[
                    {"step": "intent_recognition", "status": "completed"},
                    {"step": "message_routing", "status": "completed"},
                    {"step": "response_selection", "status": "completed"}
                ]
            )
            
        except Exception as e:
            return MessageTestResult(
                success=False,
                error_message=str(e),
                processing_steps=[
                    {"step": "error", "status": "failed"}
                ]
            )
    
    def get_processing_stats(self, days: int = 7) -> ProcessingStats:
        """获取处理统计"""
        try:
            since = datetime.now() - timedelta(days=days)
            
            # 基础统计
            total_logs = self.db.query(ProcessingLog).filter(
                ProcessingLog.processed_at >= since
            ).count()
            
            successful_logs = self.db.query(ProcessingLog).filter(
                and_(
                    ProcessingLog.processed_at >= since,
                    ProcessingLog.success == True
                )
            ).count()
            
            # 平均处理时间
            avg_time_result = self.db.query(ProcessingLog).filter(
                and_(
                    ProcessingLog.processed_at >= since,
                    ProcessingLog.success == True
                )
            ).with_entities(ProcessingLog.processing_time).all()
            
            avg_processing_time = sum(t[0] for t in avg_time_result) / len(avg_time_result) if avg_time_result else 0
            
            # 意图分布（简化实现）
            intent_distribution = {}
            module_usage = {}
            response_sources = {}
            sentiment_distribution = {}
            
            # 人工干预率
            human_needed = self.db.query(ProcessingLog).filter(
                and_(
                    ProcessingLog.processed_at >= since,
                    ProcessingLog.needs_human == True
                )
            ).count()
            
            human_intervention_rate = human_needed / total_logs if total_logs > 0 else 0
            
            return ProcessingStats(
                total_messages=total_logs,
                processed_messages=successful_logs,
                avg_processing_time=avg_processing_time,
                intent_distribution=intent_distribution,
                module_usage=module_usage,
                response_sources=response_sources,
                sentiment_distribution=sentiment_distribution,
                human_intervention_rate=human_intervention_rate
            )
            
        except Exception as e:
            api_logger.error(f"获取处理统计失败: {e}")
            return ProcessingStats(
                total_messages=0,
                processed_messages=0,
                avg_processing_time=0,
                intent_distribution={},
                module_usage={},
                response_sources={},
                sentiment_distribution={},
                human_intervention_rate=0
            )