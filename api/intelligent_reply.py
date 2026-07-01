"""
智能回复API接口
"""
from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database.base import get_db
from models.wechat_group import WeChatGroup
from core.wechat_manager import get_wechat_service
from services.fts5_search_service import fts5_search_service
from schemas.wechat import WeChatGroup as WeChatGroupSchema
from core.dependencies import get_current_user

router = APIRouter(tags=["智能回复"])


@router.post("/process-message")
async def process_message(
    group_id: str = Query(..., description="聊天配置ID"),
    message: str = Query(..., description="用户消息"),
    user_id: Optional[str] = Query(None, description="用户ID"),
    user_name: Optional[str] = Query(None, description="用户名称"),
    db: Session = Depends(get_db),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """处理消息并生成智能回复"""
    try:
        # 验证群组是否存在
        group = db.query(WeChatGroup).filter(
            WeChatGroup.group_id == group_id,
            WeChatGroup.status == "active"
        ).first()
        
        if not group:
            raise HTTPException(status_code=404, detail="群组不存在")
        
        # 构建群组配置
        group_config = {
            "group_id": group.group_id,
            "group_name": group.group_name,
            "auto_reply_enabled": group.auto_reply_enabled,
            "keyword_detection_enabled": group.keyword_detection_enabled,
            "faq_enabled": group.faq_enabled,
            "llm_enabled": group.llm_enabled,
            "llm_prompt": group.llm_prompt,
            "knowledge_base": group.knowledge_base,
            "trigger_word": group.trigger_word,
            "context_config": group.context_config or {}
        }
        
        # 使用全局微信服务实例中的智能回复服务
        wechat_service = get_wechat_service()
        intelligent_reply_service = wechat_service.intelligent_reply_service
        
        # 处理消息
        result = await intelligent_reply_service.process_message(
            group_config=group_config,
            user_message=message,
            user_id=user_id,
            user_name=user_name
        )
        
        return {
            "code": 200,
            "message": "success",
            "data": result
        }
        
    except HTTPException:
        raise
    except Exception as e:
        return {
            "code": 500,
            "message": f"处理失败: {str(e)}",
            "data": None
        }


@router.get("/search")
async def search_knowledge(
    query: str = Query(..., description="搜索查询"),
    limit: int = Query(10, ge=1, le=50, description="结果数量限制"),
    db: Session = Depends(get_db),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """搜索知识库"""
    try:
        # 搜索FAQ和产品
        search_results = fts5_search_service.search_with_keywords(query, limit)
        
        return {
            "code": 200,
            "message": "success",
            "data": search_results
        }
        
    except Exception as e:
        return {
            "code": 500,
            "message": f"搜索失败: {str(e)}",
            "data": None
        }


@router.get("/group-config/{group_id}")
async def get_group_config(
    group_id: str,
    db: Session = Depends(get_db),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """获取群组智能回复配置"""
    try:
        group = db.query(WeChatGroup).filter(
            WeChatGroup.group_id == group_id,
            WeChatGroup.status == "active"
        ).first()
        
        if not group:
            raise HTTPException(status_code=404, detail="群组不存在")
        
        config = {
            "group_id": group.group_id,
            "group_name": group.group_name,
            "auto_reply_enabled": group.auto_reply_enabled,
            "keyword_detection_enabled": group.keyword_detection_enabled,
            "faq_enabled": group.faq_enabled,
            "llm_enabled": group.llm_enabled,
            "llm_prompt": group.llm_prompt,
            "knowledge_base": group.knowledge_base,
            "trigger_word": group.trigger_word,
            "context_config": group.context_config
        }
        
        return {
            "code": 200,
            "message": "success",
            "data": config
        }
        
    except HTTPException:
        raise
    except Exception as e:
        return {
            "code": 500,
            "message": f"获取配置失败: {str(e)}",
            "data": None
        }


@router.put("/group-config/{group_id}")
async def update_group_config(
    group_id: str,
    config: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """更新群组智能回复配置"""
    try:
        group = db.query(WeChatGroup).filter(
            WeChatGroup.group_id == group_id,
            WeChatGroup.status == "active"
        ).first()
        
        if not group:
            raise HTTPException(status_code=404, detail="群组不存在")
        
        # 更新配置字段
        updateable_fields = [
            "auto_reply_enabled", "keyword_detection_enabled", "faq_enabled", 
            "llm_enabled", "llm_prompt", "knowledge_base", "trigger_word", "context_config"
        ]
        
        for field in updateable_fields:
            if field in config:
                setattr(group, field, config[field])
        
        db.commit()
        
        return {
            "code": 200,
            "message": "配置更新成功",
            "data": {"group_id": group_id}
        }
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        return {
            "code": 500,
            "message": f"更新配置失败: {str(e)}",
            "data": None
        }


@router.post("/sync-fts5")
async def sync_fts5_data(
    db: Session = Depends(get_db),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """同步FTS5数据"""
    try:
        from services.fts5_sync_service import fts5_sync_service
        
        # 执行全量同步
        fts5_sync_service.sync_all()
        
        return {
            "code": 200,
            "message": "FTS5数据同步已启动",
            "data": {"status": "syncing"}
        }
        
    except Exception as e:
        return {
            "code": 500,
            "message": f"同步失败: {str(e)}",
            "data": None
        }


@router.get("/stats")
async def get_reply_stats(
    group_id: Optional[str] = Query(None, description="聊天配置ID"),
    start_date: Optional[str] = Query(None, description="开始日期"),
    end_date: Optional[str] = Query(None, description="结束日期"),
    db: Session = Depends(get_db),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """获取智能回复统计"""
    try:
        # 这里应该实现统计查询逻辑
        # 暂时返回模拟数据
        stats = {
            "total_replies": 0,
            "faq_replies": 0,
            "llm_replies": 0,
            "keyword_replies": 0,
            "avg_confidence": 0.0,
            "success_rate": 0.0
        }
        
        return {
            "code": 200,
            "message": "success",
            "data": stats
        }
        
    except Exception as e:
        return {
            "code": 500,
            "message": f"获取统计失败: {str(e)}",
            "data": None
        }