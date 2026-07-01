"""
关键词管理API路由
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, Response, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import io

from database.base import get_db
from schemas.keyword import (
    KeywordCreate, KeywordUpdate, KeywordInDB, KeywordSearchRequest, KeywordSearchResponse,
    KeywordBatchRequest, KeywordBatchResult, KeywordStats,
    KeywordTestRequest, KeywordTestResult, KeywordExcelImportRequest, KeywordExcelImportResult,
    MatchType, ReplyType
)
from services.keyword_service import KeywordService
from core.dependencies import (
    get_current_active_user, require_keyword_read, require_keyword_write, 
    require_keyword_delete, require_admin
)
from models.user import User
from utils.response import success_response, error_response, pagination_response
from config.logging import api_logger

router = APIRouter()


# 关键词管理接口

@router.get("/list", response_model=dict, summary="获取关键词列表")
async def get_keywords(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(10, ge=1, le=100, description="每页大小"),
    keyword: Optional[str] = Query(None, description="关键词搜索"),
    match_type: Optional[str] = Query(None, description="匹配类型"),
    reply_type: Optional[str] = Query(None, description="回复类型"),
    enabled: Optional[str] = Query(None, description="是否启用"),
    priority: Optional[int] = Query(None, description="优先级"),
    tag: Optional[str] = Query(None, description="标签"),
    status: Optional[str] = Query(None, description="状态过滤: active|inactive"),
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    获取关键词列表(需要关键词读取权限)
    
    - **page**: 页码
    - **page_size**: 每页大小
    - **keyword**: 关键词搜索
    - **match_type**: 匹配类型过滤
    - **reply_type**: 回复类型过滤
    - **enabled**: 启用状态过滤
    - **priority**: 优先级过滤
    - **tag**: 标签过滤
    - **status**: 状态过滤 (active|inactive)，不传则显示所有状态
    """
    keyword_service = KeywordService(db)
    
    # 处理查询参数
    processed_match_type = None
    if match_type and match_type.strip():
        try:
            processed_match_type = MatchType(match_type.strip())
        except ValueError:
            # 如果匹配类型无效，忽略该过滤条件
            pass
    
    processed_reply_type = None
    if reply_type and reply_type.strip():
        try:
            processed_reply_type = ReplyType(reply_type.strip())
        except ValueError:
            # 如果回复类型无效，忽略该过滤条件
            pass
    
    processed_enabled = None
    if enabled is not None and enabled.strip():
        if enabled.strip().lower() in ['true', '1', 'yes', 'on']:
            processed_enabled = True
        elif enabled.strip().lower() in ['false', '0', 'no', 'off']:
            processed_enabled = False
    
    processed_status = None
    if status and status.strip():
        status_value = status.strip().lower()
        if status_value in ['active', 'inactive']:
            processed_status = status_value
    
    skip = (page - 1) * page_size
    keywords, total = keyword_service.get_keywords(
        skip=skip,
        limit=page_size,
        keyword=keyword,
        match_type=processed_match_type.value if processed_match_type else None,
        reply_type=processed_reply_type.value if processed_reply_type else None,
        enabled=processed_enabled,
        priority=priority,
        tag=tag,
        status=processed_status
    )
    
    # 转换为响应格式
    keyword_list = []
    for kw in keywords:
        keyword_dict = KeywordInDB(
            id=kw.id,
            keyword=kw.keyword,
            match_type=kw.match_type,
            reply_type=kw.reply_type,
            reply_content=kw.reply_content,
            priority=kw.priority,
            is_case_sensitive=kw.is_case_sensitive,
            enabled=kw.enabled,
            groups=kw.groups or [],
            tags=kw.tags or [],
            status=kw.status,
            hit_count=kw.hit_count,
            last_hit_time=kw.last_hit_time.isoformat() if kw.last_hit_time else None,
            created_at=kw.created_at.isoformat() if kw.created_at else "",
            updated_at=kw.updated_at.isoformat() if kw.updated_at else ""
        ).dict()
        keyword_list.append(keyword_dict)
    
    return pagination_response(
        list_data=keyword_list,
        total=total,
        page=page,
        page_size=page_size
    )


@router.get("/stats", response_model=dict, summary="获取关键词统计")
async def get_keyword_stats(
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    获取关键词统计数据(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        stats_data = keyword_service.get_keyword_stats()
        
        # 转换热门关键词为字典格式
        top_keywords = []
        for kw in stats_data["top_keywords"]:
            keyword_dict = KeywordInDB(
                id=kw.id,
                keyword=kw.keyword,
                match_type=kw.match_type,
                reply_type=kw.reply_type,
                reply_content=kw.reply_content,
                priority=kw.priority,
                is_case_sensitive=kw.is_case_sensitive,
                enabled=kw.enabled,
                groups=kw.groups or [],
                tags=kw.tags or [],
                status=kw.status,
                hit_count=kw.hit_count,
                last_hit_time=kw.last_hit_time.isoformat() if kw.last_hit_time else None,
                created_at=kw.created_at.isoformat() if kw.created_at else "",
                updated_at=kw.updated_at.isoformat() if kw.updated_at else ""
            ).dict()
            top_keywords.append(keyword_dict)
        
        stats = KeywordStats(
            total_keywords=stats_data["total_keywords"],
            enabled_keywords=stats_data["enabled_keywords"],
            total_hits=stats_data["total_hits"],
            avg_hit_rate=stats_data["avg_hit_rate"],
            top_keywords=top_keywords,
            match_type_stats=stats_data["match_type_stats"],
            reply_type_stats=stats_data["reply_type_stats"]
        )
        
        return success_response(
            data=stats.dict(),
            message="获取关键词统计成功"
        )
        
    except Exception as e:
        api_logger.error(f"获取关键词统计失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取统计数据失败"
        )


@router.get("/export", summary="导出关键词")
async def export_keywords(
    format: str = Query("json", description="导出格式，支持json和excel"),
    include_stats: bool = Query(False, description="是否包含统计信息"),
    match_type: Optional[str] = Query(None, description="匹配类型过滤"),
    reply_type: Optional[str] = Query(None, description="回复类型过滤"),
    enabled: Optional[str] = Query(None, description="启用状态过滤"),
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    导出关键词数据(需要关键词读取权限)
    支持JSON和Excel格式导出
    """
    keyword_service = KeywordService(db)
    
    # 构建过滤条件
    filters = {"status": "active"}
    
    # 处理匹配类型过滤
    if match_type and match_type.strip():
        try:
            processed_match_type = MatchType(match_type.strip())
            filters["match_type"] = processed_match_type.value
        except ValueError:
            # 如果匹配类型无效，忽略该过滤条件
            pass
    
    # 处理回复类型过滤
    if reply_type and reply_type.strip():
        try:
            processed_reply_type = ReplyType(reply_type.strip())
            filters["reply_type"] = processed_reply_type.value
        except ValueError:
            # 如果回复类型无效，忽略该过滤条件
            pass
    
    # 处理启用状态过滤
    if enabled is not None and enabled.strip():
        if enabled.strip().lower() in ['true', '1', 'yes', 'on']:
            filters["enabled"] = True
        elif enabled.strip().lower() in ['false', '0', 'no', 'off']:
            filters["enabled"] = False
    
    # 根据格式选择导出方式
    if format.lower() == "excel":
        try:
            excel_data = keyword_service.export_keywords_to_excel(
                filters=filters,
                include_stats=include_stats
            )
            
            # 生成文件名
            from datetime import datetime
            import urllib.parse
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"关键词数据_{timestamp}.xlsx"
            
            # 对文件名进行URL编码以支持中文
            encoded_filename = urllib.parse.quote(filename.encode('utf-8'))
            
            # 返回Excel文件流
            return StreamingResponse(
                io.BytesIO(excel_data),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
                    "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                }
            )
        except Exception as e:
            api_logger.error(f"Excel导出失败: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Excel导出失败: {str(e)}"
            )
    else:
        # 默认JSON格式
        export_data = keyword_service.export_keywords(
            filters=filters,
            include_stats=include_stats
        )
        
        return success_response(
            data={"keywords": export_data, "count": len(export_data), "format": format},
            message=f"导出完成，共 {len(export_data)} 条数据"
        )


@router.get("/suggestions", response_model=dict, summary="获取关键词建议")
async def get_keyword_suggestions(
    text: str = Query(..., description="文本内容"),
    limit: int = Query(5, ge=1, le=20, description="建议数量"),
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    获取关键词建议(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        suggestions = keyword_service.get_keyword_suggestions(text, limit)
        return success_response(
            data={"suggestions": suggestions},
            message="获取关键词建议成功"
        )
    except Exception as e:
        api_logger.error(f"获取关键词建议失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取关键词建议失败"
        )


@router.get("/enums/match-types", response_model=dict, summary="获取匹配类型列表")
async def get_match_types():
    """
    获取所有匹配类型
    """
    match_types = [
        {"value": "exact", "label": "精确匹配", "description": "文本完全相同"},
        {"value": "fuzzy", "label": "包含匹配", "description": "文本包含关键词"},
        {"value": "starts_with", "label": "开头匹配", "description": "文本以关键词开头"},
        {"value": "ends_with", "label": "结尾匹配", "description": "文本以关键词结尾"},
        {"value": "regex", "label": "正则匹配", "description": "使用正则表达式匹配"}
    ]
    
    return success_response(
        data=match_types,
        message="获取匹配类型成功"
    )


@router.get("/enums/reply-types", response_model=dict, summary="获取回复类型列表")
async def get_reply_types():
    """
    获取所有回复类型
    """
    reply_types = [
        {"value": "text", "label": "文本回复", "description": "纯文本消息"},
        {"value": "image", "label": "图片回复", "description": "图片消息"},
        {"value": "link", "label": "链接回复", "description": "链接消息"},
        {"value": "template", "label": "模板回复", "description": "模板消息"}
    ]
    
    return success_response(
        data=reply_types,
        message="获取回复类型成功"
    )


@router.get("/matcher/stats", response_model=dict, summary="获取匹配器统计")
async def get_matcher_stats(
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    获取匹配器运行统计(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        stats = keyword_service.get_matcher_stats()
        return success_response(
            data=stats,
            message="获取匹配器统计成功"
        )
    except Exception as e:
        api_logger.error(f"获取匹配器统计失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取匹配器统计失败"
        )


# 现在放置通用路由，避免与具体路由冲突
@router.get("/{keyword_id}", response_model=dict, summary="获取关键词详情")
async def get_keyword(
    keyword_id: int,
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    获取关键词详情(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    keyword = keyword_service.get_keyword(keyword_id)
    
    if not keyword:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关键词不存在"
        )
    
    keyword_dict = KeywordInDB(
        id=keyword.id,
        keyword=keyword.keyword,
        match_type=keyword.match_type,
        reply_type=keyword.reply_type,
        reply_content=keyword.reply_content,
        priority=keyword.priority,
        is_case_sensitive=keyword.is_case_sensitive,
        enabled=keyword.enabled,
        groups=keyword.groups or [],
        tags=keyword.tags or [],
        status=keyword.status,
        hit_count=keyword.hit_count,
        last_hit_time=keyword.last_hit_time.isoformat() if keyword.last_hit_time else None,
        created_at=keyword.created_at.isoformat() if keyword.created_at else "",
        updated_at=keyword.updated_at.isoformat() if keyword.updated_at else ""
    ).dict()
    
    return success_response(
        data=keyword_dict,
        message="获取关键词详情成功"
    )


@router.post("/create", response_model=dict, summary="创建关键词")
async def create_keyword(
    keyword_data: KeywordCreate,
    current_user: User = Depends(require_keyword_write),
    db: Session = Depends(get_db)
):
    """
    创建关键词(需要关键词写入权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        new_keyword = keyword_service.create_keyword(keyword_data)
        
        keyword_dict = KeywordInDB(
            id=new_keyword.id,
            keyword=new_keyword.keyword,
            match_type=new_keyword.match_type,
            reply_type=new_keyword.reply_type,
            reply_content=new_keyword.reply_content,
            priority=new_keyword.priority,
            is_case_sensitive=new_keyword.is_case_sensitive,
            enabled=new_keyword.enabled,
            groups=new_keyword.groups or [],
            tags=new_keyword.tags or [],
            status=new_keyword.status,
            hit_count=new_keyword.hit_count,
            last_hit_time=new_keyword.last_hit_time.isoformat() if new_keyword.last_hit_time else None,
            created_at=new_keyword.created_at.isoformat() if new_keyword.created_at else "",
            updated_at=new_keyword.updated_at.isoformat() if new_keyword.updated_at else ""
        ).dict()
        
        return success_response(
            data=keyword_dict,
            message="关键词创建成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"创建关键词失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"创建关键词失败: {str(e)}"
        )


@router.put("/{keyword_id}", response_model=dict, summary="更新关键词")
async def update_keyword(
    keyword_id: int,
    keyword_data: KeywordUpdate,
    current_user: User = Depends(require_keyword_write),
    db: Session = Depends(get_db)
):
    """
    更新关键词(需要关键词写入权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        updated_keyword = keyword_service.update_keyword(keyword_id, keyword_data)
        if not updated_keyword:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="关键词不存在"
            )
        
        keyword_dict = KeywordInDB(
            id=updated_keyword.id,
            keyword=updated_keyword.keyword,
            match_type=updated_keyword.match_type,
            reply_type=updated_keyword.reply_type,
            reply_content=updated_keyword.reply_content,
            priority=updated_keyword.priority,
            is_case_sensitive=updated_keyword.is_case_sensitive,
            enabled=updated_keyword.enabled,
            groups=updated_keyword.groups or [],
            tags=updated_keyword.tags or [],
            status=updated_keyword.status,
            hit_count=updated_keyword.hit_count,
            last_hit_time=updated_keyword.last_hit_time.isoformat() if updated_keyword.last_hit_time else None,
            created_at=updated_keyword.created_at.isoformat() if updated_keyword.created_at else "",
            updated_at=updated_keyword.updated_at.isoformat() if updated_keyword.updated_at else ""
        ).dict()
        
        return success_response(
            data=keyword_dict,
            message="关键词更新成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.delete("/{keyword_id}", response_model=dict, summary="删除关键词")
async def delete_keyword(
    keyword_id: int,
    current_user: User = Depends(require_keyword_delete),
    db: Session = Depends(get_db)
):
    """
    删除关键词(需要关键词删除权限)
    """
    api_logger.info(f"收到删除关键词请求 - ID: {keyword_id}, 用户: {current_user.username}")
    
    keyword_service = KeywordService(db)
    
    success = keyword_service.delete_keyword(keyword_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关键词不存在"
        )
    
    return success_response(message="关键词删除成功")


@router.post("/batch-delete", response_model=dict, summary="批量删除关键词")
async def batch_delete_keywords(
    keyword_ids: List[int],
    current_user: User = Depends(require_keyword_delete),
    db: Session = Depends(get_db)
):
    """
    批量删除关键词(需要关键词删除权限)
    """
    keyword_service = KeywordService(db)
    
    success_count = 0
    for keyword_id in keyword_ids:
        if keyword_service.delete_keyword(keyword_id):
            success_count += 1
    
    return success_response(
        data={"deleted_count": success_count, "total_count": len(keyword_ids)},
        message=f"批量删除完成，成功删除 {success_count} 个关键词"
    )


# 关键词搜索和匹配

@router.post("/search", response_model=dict, summary="搜索关键词匹配")
async def search_keywords(
    search_request: KeywordSearchRequest,
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    搜索匹配的关键词(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        matches = keyword_service.search_text(search_request)
        
        search_response = KeywordSearchResponse(
            text=search_request.text,
            matches=matches,
            total_count=len(matches),
            best_match=matches[0] if matches else None
        )
        
        return success_response(
            data=search_response.dict(),
            message="关键词搜索完成"
        )
        
    except Exception as e:
        api_logger.error(f"关键词搜索失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"搜索失败: {str(e)}"
        )


@router.post("/match", response_model=dict, summary="获取最佳匹配")
async def get_best_match(
    search_request: KeywordSearchRequest,
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    获取文本的最佳关键词匹配(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    
    best_match = keyword_service.get_best_match(search_request.text, search_request.group_name)
    
    if not best_match:
        return success_response(
            data=None,
            message="未找到匹配的关键词"
        )
    
    return success_response(
        data=best_match.dict(),
        message="找到最佳匹配"
    )


@router.post("/test", response_model=dict, summary="测试关键词匹配")
async def test_keyword_matching(
    test_request: KeywordTestRequest,
    current_user: User = Depends(require_keyword_read),
    db: Session = Depends(get_db)
):
    """
    测试关键词匹配效果(需要关键词读取权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        results = keyword_service.test_keyword_matching(test_request)
        
        # 转换为响应格式
        test_results = []
        for result in results:
            test_result = KeywordTestResult(
                text=result["text"],
                matches=[],  # 这里需要转换matches
                best_match=result["best_match"],
                match_count=result["match_count"],
                has_match=result["has_match"]
            )
            test_results.append(test_result.dict())
        
        return success_response(
            data={"results": test_results},
            message="关键词匹配测试完成"
        )
        
    except Exception as e:
        api_logger.error(f"关键词匹配测试失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"测试失败: {str(e)}"
        )


# 批量操作

@router.post("/batch-import", response_model=dict, summary="批量导入关键词")
async def batch_import_keywords(
    batch_request: KeywordBatchRequest,
    current_user: User = Depends(require_keyword_write),
    db: Session = Depends(get_db)
):
    """
    批量导入关键词(需要关键词写入权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        result = keyword_service.batch_create_keywords(batch_request)
        
        batch_result = KeywordBatchResult(
            total=result["total"],
            success=result["success"],
            failed=result["failed"],
            errors=result["errors"],
            created_ids=result["created_ids"]
        )
        
        return success_response(
            data=batch_result.dict(),
            message=f"批量导入完成，成功 {result['success']} 个，失败 {result['failed']} 个"
        )
        
    except Exception as e:
        api_logger.error(f"批量导入关键词失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"导入失败: {str(e)}"
        )


@router.post("/excel-import", response_model=dict, summary="Excel文件导入关键词")
async def excel_import_keywords(
    file: UploadFile = File(..., description="Excel文件"),
    overwrite: bool = Form(False, description="是否覆盖同名关键词"),
    skip_errors: bool = Form(True, description="是否跳过错误行继续导入"),
    current_user: User = Depends(require_keyword_write),
    db: Session = Depends(get_db)
):
    """
    从Excel文件导入关键词数据(需要关键词写入权限)
    支持.xlsx和.xls格式
    """
    # 验证文件类型
    if not file.filename.lower().endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只支持Excel文件格式(.xlsx, .xls)"
        )
    
    keyword_service = KeywordService(db)
    
    try:
        # 读取文件内容
        file_content = await file.read()
        
        # 导入数据
        result = keyword_service.import_keywords_from_excel(
            excel_data=file_content,
            overwrite=overwrite,
            skip_errors=skip_errors
        )
        
        import_result = KeywordExcelImportResult(
            total=result["total"],
            success=result["success"],
            failed=result["failed"],
            skipped=result["skipped"],
            errors=result["errors"],
            created_ids=result["created_ids"],
            updated_ids=result["updated_ids"]
        )
        
        return success_response(
            data=import_result.dict(),
            message=f"Excel导入完成，成功 {result['success']} 个，失败 {result['failed']} 个，跳过 {result['skipped']} 个"
        )
        
    except Exception as e:
        api_logger.error(f"Excel导入关键词失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Excel导入失败: {str(e)}"
        )


# 高级功能

@router.post("/{keyword_id}/toggle", response_model=dict, summary="切换关键词状态")
async def toggle_keyword_status(
    keyword_id: int,
    enabled: bool,
    current_user: User = Depends(require_keyword_write),
    db: Session = Depends(get_db)
):
    """
    切换关键词启用状态(需要关键词写入权限)
    """
    keyword_service = KeywordService(db)
    
    success = keyword_service.toggle_keyword_status(keyword_id, enabled)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关键词不存在"
        )
    
    status_text = "启用" if enabled else "禁用"
    return success_response(message=f"关键词{status_text}成功")


@router.post("/reload-matcher", response_model=dict, summary="重新加载匹配器")
async def reload_matcher(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    重新加载关键词匹配器(需要管理员权限)
    """
    keyword_service = KeywordService(db)
    
    try:
        keyword_service.reload_matcher()
        return success_response(message="匹配器重新加载成功")
    except Exception as e:
        api_logger.error(f"重新加载匹配器失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="重新加载匹配器失败"
        )