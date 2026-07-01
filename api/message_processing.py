"""
消息处理API接口
"""
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, Path
from sqlalchemy.orm import Session

from database.base import get_db
from services.message_processing_service import MessageProcessingService
from schemas.message_processing import (
    MessageProcessRequest, ProcessingResult, BatchProcessRequest, BatchProcessResult,
    MessageTestRequest, MessageTestResult, ProcessingStats, ProcessingStrategy,
    IncomingMessage, MessageContext, ProcessingConfig, MessageProcessingUpdate
)
from core.dependencies import get_current_active_user, require_permission
from utils.response import success_response, error_response
from config.logging import api_logger


router = APIRouter()


@router.post("/process", response_model=dict, summary="处理单个消息")
async def process_message(
    request: MessageProcessRequest,
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:process"))
):
    """
    处理单个消息，返回智能回复结果
    
    - **message**: 输入消息内容和元数据
    - **context**: 可选的对话上下文信息
    - **strategy**: 处理策略（keyword_first, faq_first, llm_first, smart）
    - **rules**: 可选的自定义处理规则
    - **options**: 其他处理选项
    """
    try:
        service = MessageProcessingService(db)
        result = await service.process_message(request)
        
        return success_response(
            data=result.dict(),
            message="消息处理完成"
        )
        
    except Exception as e:
        api_logger.error(f"处理消息失败: {e}")
        return error_response(
            message="消息处理失败",
            details=str(e)
        )


@router.post("/process/batch", response_model=dict, summary="批量处理消息")
async def batch_process_messages(
    request: BatchProcessRequest,
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:process"))
):
    """
    批量处理多个消息
    
    - **messages**: 消息列表
    - **parallel_limit**: 并发处理限制（1-20）
    - **fail_fast**: 是否快速失败
    """
    try:
        service = MessageProcessingService(db)
        result = await service.batch_process(request)
        
        return success_response(
            data=result.dict(),
            message=f"批量处理完成，成功: {result.successful}，失败: {result.failed}"
        )
        
    except Exception as e:
        api_logger.error(f"批量处理消息失败: {e}")
        return error_response(
            message="批量处理失败",
            details=str(e)
        )


@router.post("/test", response_model=dict, summary="测试消息处理")
async def test_message_processing(
    request: MessageTestRequest,
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:test"))
):
    """
    测试消息处理功能
    
    - **message_content**: 测试消息内容
    - **sender_id**: 测试用户ID
    - **group_id**: 可选的测试聊天配置ID
    - **strategy**: 处理策略
    - **include_debug**: 是否包含调试信息
    """
    try:
        service = MessageProcessingService(db)
        result = await service.test_message(request)
        
        return success_response(
            data=result.dict(),
            message="测试完成"
        )
        
    except Exception as e:
        api_logger.error(f"测试消息处理失败: {e}")
        return error_response(
            message="测试失败",
            details=str(e)
        )


@router.get("/stats", response_model=dict, summary="获取处理统计")
async def get_processing_stats(
    days: int = Query(7, ge=1, le=365, description="统计天数"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:read"))
):
    """
    获取消息处理统计信息
    
    - **days**: 统计时间范围（天数）
    """
    try:
        service = MessageProcessingService(db)
        stats = service.get_processing_stats(days)
        
        return success_response(
            data=stats.dict(),
            message="获取统计信息成功"
        )
        
    except Exception as e:
        api_logger.error(f"获取处理统计失败: {e}")
        return error_response(
            message="获取统计失败",
            details=str(e)
        )


@router.post("/quick-process", response_model=dict, summary="快速处理消息")
async def quick_process_message(
    content: str = Query(..., description="消息内容"),
    sender_id: str = Query("quick_user", description="发送者ID"),
    group_id: Optional[str] = Query(None, description="聊天配置ID"),
    strategy: ProcessingStrategy = Query(ProcessingStrategy.SMART, description="处理策略"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:process"))
):
    """
    快速处理单个消息（简化接口）
    """
    try:
        # 构建请求
        message = IncomingMessage(
            content=content,
            message_type="text",
            source="api",
            sender_id=sender_id,
            group_id=group_id
        )
        
        request = MessageProcessRequest(
            message=message,
            strategy=strategy
        )
        
        service = MessageProcessingService(db)
        result = await service.process_message(request)
        
        # 简化返回结果
        response_data = {
            "message_id": result.message_id,
            "intent": result.intent_result.intent,
            "confidence": result.intent_result.confidence,
            "response": result.selected_response.content if result.selected_response else None,
            "source": result.selected_response.source if result.selected_response else None,
            "should_reply": result.should_reply,
            "needs_human": result.needs_human,
            "processing_time": result.processing_time
        }
        
        return success_response(
            data=response_data,
            message="快速处理完成"
        )
        
    except Exception as e:
        api_logger.error(f"快速处理失败: {e}")
        return error_response(
            message="快速处理失败",
            details=str(e)
        )


@router.get("/conversations/{conversation_id}", response_model=dict, summary="获取对话详情")
async def get_conversation_details(
    conversation_id: str = Path(..., description="对话ID"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:read"))
):
    """
    获取指定对话的详细信息
    """
    try:
        from models.message_processing import Conversation, ConversationMessage
        
        # 获取对话信息
        conversation = db.query(Conversation).filter(
            Conversation.conversation_id == conversation_id
        ).first()
        
        if not conversation:
            raise HTTPException(status_code=404, detail="对话不存在")
        
        # 获取消息列表
        messages = db.query(ConversationMessage).filter(
            ConversationMessage.conversation_id == conversation_id
        ).order_by(ConversationMessage.sequence_number).all()
        
        # 构建返回数据
        conversation_data = {
            "conversation_id": conversation.conversation_id,
            "user_id": conversation.user_id,
            "user_name": conversation.user_name,
            "group_id": conversation.group_id,
            "group_name": conversation.group_name,
            "status": conversation.status,
            "message_count": conversation.message_count,
            "start_time": conversation.start_time,
            "last_activity": conversation.last_activity,
            "dominant_intent": conversation.dominant_intent,
            "resolution_status": conversation.resolution_status,
            "satisfaction_score": conversation.satisfaction_score,
            "messages": [
                {
                    "message_id": msg.message_id,
                    "sequence_number": msg.sequence_number,
                    "content": msg.content,
                    "sender_type": msg.sender_type,
                    "timestamp": msg.timestamp,
                    "intent_type": msg.intent_type,
                    "intent_confidence": msg.intent_confidence,
                    "sentiment_type": msg.sentiment_type,
                    "response_content": msg.response_content,
                    "response_source": msg.response_source,
                    "needs_human": msg.needs_human,
                    "processing_time": msg.processing_time
                } for msg in messages
            ]
        }
        
        return success_response(
            data=conversation_data,
            message="获取对话详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取对话详情失败: {e}")
        return error_response(
            message="获取对话详情失败",
            details=str(e)
        )


@router.get("/conversations", response_model=dict, summary="获取对话列表")
async def get_conversations(
    user_id: Optional[str] = Query(None, description="用户ID"),
    group_id: Optional[str] = Query(None, description="聊天配置ID"),
    status: Optional[str] = Query(None, description="对话状态"),
    skip: int = Query(0, ge=0, description="跳过数量"),
    limit: int = Query(20, ge=1, le=100, description="返回数量"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:read"))
):
    """
    获取对话列表
    """
    try:
        from models.message_processing import Conversation
        
        query = db.query(Conversation)
        
        # 添加过滤条件
        if user_id:
            query = query.filter(Conversation.user_id == user_id)
        if group_id:
            query = query.filter(Conversation.group_id == group_id)
        if status:
            query = query.filter(Conversation.status == status)
        
        # 获取总数
        total = query.count()
        
        # 分页查询
        conversations = query.order_by(Conversation.last_activity.desc()).offset(skip).limit(limit).all()
        
        # 构建返回数据
        conversation_list = []
        for conv in conversations:
            conversation_list.append({
                "conversation_id": conv.conversation_id,
                "user_id": conv.user_id,
                "user_name": conv.user_name,
                "group_id": conv.group_id,
                "group_name": conv.group_name,
                "status": conv.status,
                "priority": conv.priority,
                "message_count": conv.message_count,
                "start_time": conv.start_time,
                "last_activity": conv.last_activity,
                "dominant_intent": conv.dominant_intent,
                "resolution_status": conv.resolution_status
            })
        
        return success_response(
            data={
                "conversations": conversation_list,
                "total": total,
                "skip": skip,
                "limit": limit
            },
            message="获取对话列表成功"
        )
        
    except Exception as e:
        api_logger.error(f"获取对话列表失败: {e}")
        return error_response(
            message="获取对话列表失败",
            details=str(e)
        )


@router.get("/intents/analyze", response_model=dict, summary="分析意图分布")
async def analyze_intent_distribution(
    days: int = Query(7, ge=1, le=365, description="统计天数"),
    group_id: Optional[str] = Query(None, description="聊天配置ID"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:read"))
):
    """
    分析意图分布情况
    """
    try:
        from models.message_processing import ConversationMessage
        from datetime import datetime, timedelta
        from sqlalchemy import func
        
        since = datetime.now() - timedelta(days=days)
        
        query = db.query(
            ConversationMessage.intent_type,
            func.count(ConversationMessage.id).label('count'),
            func.avg(ConversationMessage.intent_confidence).label('avg_confidence')
        ).filter(
            ConversationMessage.timestamp >= since
        )
        
        if group_id:
            # 需要关联对话表获取群组信息
            from models.message_processing import Conversation
            query = query.join(Conversation).filter(Conversation.group_id == group_id)
        
        results = query.group_by(ConversationMessage.intent_type).all()
        
        intent_analysis = []
        total_messages = sum(r.count for r in results)
        
        for result in results:
            intent_analysis.append({
                "intent_type": result.intent_type,
                "count": result.count,
                "percentage": (result.count / total_messages * 100) if total_messages > 0 else 0,
                "avg_confidence": float(result.avg_confidence or 0)
            })
        
        # 按数量排序
        intent_analysis.sort(key=lambda x: x['count'], reverse=True)
        
        return success_response(
            data={
                "intent_distribution": intent_analysis,
                "total_messages": total_messages,
                "analysis_period_days": days
            },
            message="意图分析完成"
        )
        
    except Exception as e:
        api_logger.error(f"意图分析失败: {e}")
        return error_response(
            message="意图分析失败",
            details=str(e)
        )


@router.get("/performance/modules", response_model=dict, summary="模块性能分析")
async def analyze_module_performance(
    days: int = Query(7, ge=1, le=365, description="统计天数"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:read"))
):
    """
    分析各模块的性能表现
    """
    try:
        from models.message_processing import ProcessingLog
        from datetime import datetime, timedelta
        from sqlalchemy import func
        
        since = datetime.now() - timedelta(days=days)
        
        # 获取处理日志
        logs = db.query(ProcessingLog).filter(
            ProcessingLog.processed_at >= since,
            ProcessingLog.success == True
        ).all()
        
        module_stats = {}
        
        for log in logs:
            if log.selected_response:
                selected_resp = log.selected_response
                source = selected_resp.get('source', 'unknown')
                
                if source not in module_stats:
                    module_stats[source] = {
                        'usage_count': 0,
                        'total_confidence': 0,
                        'total_time': 0,
                        'success_count': 0
                    }
                
                module_stats[source]['usage_count'] += 1
                module_stats[source]['total_confidence'] += selected_resp.get('confidence', 0)
                module_stats[source]['total_time'] += log.processing_time
                module_stats[source]['success_count'] += 1
        
        # 计算平均值
        performance_data = []
        total_usage = sum(stats['usage_count'] for stats in module_stats.values())
        
        for module, stats in module_stats.items():
            if stats['usage_count'] > 0:
                performance_data.append({
                    'module': module,
                    'usage_count': stats['usage_count'],
                    'usage_percentage': (stats['usage_count'] / total_usage * 100) if total_usage > 0 else 0,
                    'avg_confidence': stats['total_confidence'] / stats['usage_count'],
                    'avg_processing_time': stats['total_time'] / stats['usage_count'],
                    'success_rate': (stats['success_count'] / stats['usage_count'] * 100)
                })
        
        # 按使用量排序
        performance_data.sort(key=lambda x: x['usage_count'], reverse=True)
        
        return success_response(
            data={
                "module_performance": performance_data,
                "total_usage": total_usage,
                "analysis_period_days": days
            },
            message="模块性能分析完成"
        )
        
    except Exception as e:
        api_logger.error(f"模块性能分析失败: {e}")
        return error_response(
            message="模块性能分析失败",
            details=str(e)
        )


@router.post("/conversations/{conversation_id}/close", response_model=dict, summary="关闭对话")
async def close_conversation(
    conversation_id: str = Path(..., description="对话ID"),
    resolution_status: Optional[str] = Query("resolved", description="解决状态"),
    satisfaction_score: Optional[float] = Query(None, ge=1, le=5, description="满意度评分"),
    db: Session = Depends(get_db),
    current_user = Depends(require_permission("message:write"))
):
    """
    关闭指定对话
    """
    try:
        from models.message_processing import Conversation
        
        conversation = db.query(Conversation).filter(
            Conversation.conversation_id == conversation_id
        ).first()
        
        if not conversation:
            raise HTTPException(status_code=404, detail="对话不存在")
        
        # 更新对话状态
        conversation.status = "closed"
        conversation.end_time = datetime.now()
        conversation.resolution_status = resolution_status
        
        if satisfaction_score is not None:
            conversation.satisfaction_score = satisfaction_score
        
        db.commit()
        
        return success_response(
            data={
                "conversation_id": conversation_id,
                "status": "closed",
                "resolution_status": resolution_status,
                "satisfaction_score": satisfaction_score
            },
            message="对话已关闭"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"关闭对话失败: {e}")
        db.rollback()
        return error_response(
            message="关闭对话失败",
            details=str(e)
        )