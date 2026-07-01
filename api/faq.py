"""
FAQ管理API路由
"""
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy.orm import Session

from database.base import get_db
from schemas.faq import (
    FAQCreate, FAQUpdate, FAQInDB, FAQSearchRequest, FAQSearchResponse,
    FAQCategoryCreate, FAQCategoryUpdate, FAQCategoryInDB,
    FAQBatchImport, FAQBatchImportResult, FAQAnalytics,
    FAQTestRequest, FAQTestResult,
    FAQExtractFromChatRequest, FAQExtractFromChatResponse,
    FAQExtractFromTextRequest,
)
from services.faq_service import FAQService
from core.dependencies import (
    get_current_active_user, require_faq_read, require_faq_write, 
    require_faq_delete, require_admin
)
from models.user import User
from utils.response import success_response, error_response, pagination_response
from config.logging import api_logger

router = APIRouter()


# FAQ管理接口

@router.get("/list", response_model=dict, summary="获取FAQ列表")
async def get_faqs(
    page: int = 1,
    page_size: int = 10,
    category: str = None,
    status: str = None,
    keyword: str = None,
    priority: bool = None,
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    获取FAQ列表(需要FAQ读取权限)
    
    - **page**: 页码
    - **page_size**: 每页大小
    - **category**: 分类过滤
    - **status**: 状态过滤
    - **keyword**: 关键词搜索
    - **priority**: 优先级过滤
    """
    faq_service = FAQService(db)
    
    skip = (page - 1) * page_size
    faqs, total = faq_service.get_faqs(
        skip=skip,
        limit=page_size,
        category=category,
        status=status,
        keyword=keyword,
        priority=priority
    )
    
    # 转换为响应格式
    faq_list = []
    for faq in faqs:
        faq_dict = FAQInDB(
            id=faq.id,
            question=faq.question,
            answer=faq.answer,
            category=faq.category,
            keywords=faq.keywords or [],
            priority=faq.priority,
            groups=faq.groups or [],
            status=faq.status,
            hit_count=faq.hit_count,
            created_at=faq.created_at.isoformat() if faq.created_at else "",
            updated_at=faq.updated_at.isoformat() if faq.updated_at else ""
        ).dict()
        faq_list.append(faq_dict)
    
    return pagination_response(
        list_data=faq_list,
        total=total,
        page=page,
        page_size=page_size
    )


@router.post("/create", response_model=dict, summary="创建FAQ")
async def create_faq(
    faq_data: FAQCreate,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    创建FAQ(需要FAQ写入权限)
    """
    faq_service = FAQService(db)
    
    try:
        new_faq = faq_service.create_faq(faq_data)
        
        faq_dict = FAQInDB(
            id=new_faq.id,
            question=new_faq.question,
            answer=new_faq.answer,
            category=new_faq.category,
            keywords=new_faq.keywords or [],
            priority=new_faq.priority,
            groups=new_faq.groups or [],
            status=new_faq.status,
            hit_count=new_faq.hit_count,
            created_at=new_faq.created_at.isoformat() if new_faq.created_at else "",
            updated_at=new_faq.updated_at.isoformat() if new_faq.updated_at else ""
        ).dict()
        
        return success_response(
            data=faq_dict,
            message="FAQ创建成功"
        )
        
    except Exception as e:
        api_logger.error(f"创建FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"创建FAQ失败: {str(e)}"
        )


@router.post("/search", response_model=dict, summary="搜索FAQ")
async def search_faqs(
    search_request: FAQSearchRequest,
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    搜索FAQ(需要FAQ读取权限)
    """
    faq_service = FAQService(db)
    
    try:
        matches = faq_service.search_faq(search_request)
        
        # 转换为响应格式
        match_list = []
        for match in matches:
            match_dict = {
                "faq": FAQInDB(
                    id=match.faq.id,
                    question=match.faq.question,
                    answer=match.faq.answer,
                    category=match.faq.category,
                    keywords=match.faq.keywords or [],
                    priority=match.faq.priority,
                    status=match.faq.status,
                    hit_count=match.faq.hit_count,
                    created_at=match.faq.created_at.isoformat() if match.faq.created_at else "",
                    updated_at=match.faq.updated_at.isoformat() if match.faq.updated_at else ""
                ).dict(),
                "similarity": match.similarity,
                "matched_keywords": match.matched_keywords
            }
            match_list.append(match_dict)
        
        return success_response(
            data=match_list,
            message="搜索完成"
        )
        
    except Exception as e:
        api_logger.error(f"搜索FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"搜索FAQ失败: {str(e)}"
        )


@router.post("/match", response_model=dict, summary="获取最佳匹配")
async def get_best_match(
    query: str,
    threshold: float = 0.6,
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    获取最佳匹配的FAQ(需要FAQ读取权限)
    """
    faq_service = FAQService(db)
    
    try:
        match = faq_service.get_best_match(query, threshold)
        
        if not match:
            return success_response(
                data=None,
                message="未找到匹配的FAQ"
            )
        
        match_dict = {
            "faq": FAQInDB(
                id=match.faq.id,
                question=match.faq.question,
                answer=match.faq.answer,
                category=match.faq.category,
                keywords=match.faq.keywords or [],
                priority=match.faq.priority,
                status=match.faq.status,
                hit_count=match.faq.hit_count,
                created_at=match.faq.created_at.isoformat() if match.faq.created_at else "",
                updated_at=match.faq.updated_at.isoformat() if match.faq.updated_at else ""
            ).dict(),
            "similarity": match.similarity,
            "matched_keywords": match.matched_keywords
        }
        
        return success_response(
            data=match_dict,
            message="找到匹配的FAQ"
        )
        
    except Exception as e:
        api_logger.error(f"获取最佳匹配失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"获取最佳匹配失败: {str(e)}"
        )


@router.post("/test", response_model=dict, summary="测试FAQ匹配")
async def test_faq_matching(
    test_request: FAQTestRequest,
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    测试FAQ匹配效果(需要FAQ读取权限)
    """
    faq_service = FAQService(db)
    
    try:
        results = faq_service.test_faq_matching(
            test_request.questions,
            test_request.threshold
        )
        
        return success_response(
            data=results,
            message="测试完成"
        )
        
    except Exception as e:
        api_logger.error(f"测试FAQ匹配失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"测试FAQ匹配失败: {str(e)}"
        )


@router.post("/import", response_model=dict, summary="批量导入FAQ")
async def import_faqs(
    import_request: FAQBatchImport,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    批量导入FAQ(需要FAQ写入权限)
    """
    faq_service = FAQService(db)
    
    try:
        result = faq_service.batch_import_faqs(
            import_request.faqs,
            import_request.overwrite
        )
        
        return success_response(
            data=result,
            message="批量导入完成"
        )
        
    except Exception as e:
        api_logger.error(f"批量导入FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"批量导入FAQ失败: {str(e)}"
        )


@router.post("/extract-from-chat", response_model=dict, summary="从聊天记录抽取FAQ")
async def extract_faq_from_chat(
    request: FAQExtractFromChatRequest,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    从聊天记录抽取常见问题与回答。需选择时间范围、账号配置，可选群组与大模型配置。
    需要FAQ写入权限。
    """
    faq_service = FAQService(db)
    try:
        result = await faq_service.extract_faq_from_chat(
            config_id=request.config_id,
            start_time=request.start_time,
            end_time=request.end_time,
            group_ids=request.group_ids,
            llm_config_id=request.llm_config_id,
        )
        return success_response(
            data=result,
            message="抽取完成"
        )
    except Exception as e:
        api_logger.error(f"从聊天记录抽取FAQ失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"抽取失败: {str(e)}"
        )


@router.post("/extract-from-text", response_model=dict, summary="从文本抽取FAQ")
async def extract_faq_from_text(
    request: FAQExtractFromTextRequest,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    从文本抽取常见问题与回答。用户提供文本内容，可选大模型配置；长文本将自动分批调用LLM。
    需要FAQ写入权限。
    """
    faq_service = FAQService(db)
    try:
        result = await faq_service.extract_faq_from_text(
            text=request.text,
            llm_config_id=request.llm_config_id,
        )
        return success_response(
            data=result,
            message="抽取完成"
        )
    except Exception as e:
        api_logger.error(f"从文本抽取FAQ失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"抽取失败: {str(e)}"
        )


@router.post("/import-excel", response_model=dict, summary="Excel导入FAQ")
async def import_faqs_excel(
    file: UploadFile = File(...),
    overwrite: bool = False,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    Excel导入FAQ(需要FAQ写入权限)
    """
    faq_service = FAQService(db)
    
    try:
        # 检查文件格式
        if not file.filename.endswith(('.xlsx', '.xls')):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只支持Excel格式文件(.xlsx, .xls)"
            )
        
        # 读取Excel文件
        content = await file.read()
        result = faq_service.import_from_excel(content, overwrite)
        
        return success_response(
            data=result,
            message="Excel导入完成"
        )
        
    except Exception as e:
        api_logger.error(f"Excel导入FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Excel导入失败: {str(e)}"
        )


@router.get("/export", summary="导出FAQ")
async def export_faqs(
    category: str = None,
    status: str = None,
    format: str = "json",  # 支持 json 和 excel 格式
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    导出FAQ(需要FAQ读取权限)
    - **format**: 导出格式，支持 json 和 excel
    """
    faq_service = FAQService(db)
    
    try:
        faqs, _ = faq_service.get_faqs(
            skip=0,
            limit=10000,  # 导出所有
            category=category,
            status=status
        )
        
        if format == "excel":
            # 导出Excel格式，直接返回文件流
            return faq_service.export_to_excel(faqs)
        else:
            # 转换为JSON导出格式
            export_list = []
            for faq in faqs:
                export_dict = {
                    "question": faq.question,
                    "answer": faq.answer,
                    "category": faq.category,
                    "keywords": faq.keywords or [],
                    "priority": faq.priority,
                    "status": faq.status
                }
                export_list.append(export_dict)
            
            return success_response(
                data=export_list,
                message="导出完成"
            )
        
    except Exception as e:
        api_logger.error(f"导出FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"导出FAQ失败: {str(e)}"
        )


@router.get("/analytics", response_model=dict, summary="获取FAQ分析数据")
async def get_faq_analytics(
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    获取FAQ分析数据(需要FAQ读取权限)
    """
    faq_service = FAQService(db)
    
    try:
        analytics = faq_service.get_faq_analytics()
        
        return success_response(
            data=analytics,
            message="获取分析数据成功"
        )
        
    except Exception as e:
        api_logger.error(f"获取FAQ分析数据失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="获取分析数据失败"
        )


# FAQ分类管理

@router.get("/categories", response_model=dict, summary="获取FAQ分类列表")
async def get_faq_categories(
    page: int = 1,
    page_size: int = 50,
    status: str = None,
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    获取FAQ分类列表(需要FAQ读取权限)
    """
    faq_service = FAQService(db)
    
    skip = (page - 1) * page_size
    categories, total = faq_service.get_categories(
        skip=skip,
        limit=page_size,
        status=status
    )
    
    # 转换为响应格式
    category_list = []
    for category in categories:
        category_dict = FAQCategoryInDB(
            id=category.id,
            name=category.name,
            description=category.description,
            sort_order=category.sort_order,
            status=category.status,
            faq_count=getattr(category, 'faq_count', 0),
            created_at=category.created_at.isoformat() if category.created_at else "",
            updated_at=category.updated_at.isoformat() if category.updated_at else ""
        ).dict()
        category_list.append(category_dict)
    
    return pagination_response(
        list_data=category_list,
        total=total,
        page=page,
        page_size=page_size
    )


@router.post("/categories", response_model=dict, summary="创建FAQ分类")
async def create_faq_category(
    category_data: FAQCategoryCreate,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    创建FAQ分类(需要FAQ写入权限)
    """
    faq_service = FAQService(db)
    
    try:
        new_category = faq_service.create_category(category_data)
        
        category_dict = FAQCategoryInDB(
            id=new_category.id,
            name=new_category.name,
            description=new_category.description,
            sort_order=new_category.sort_order,
            status=new_category.status,
            faq_count=0,
            created_at=new_category.created_at.isoformat() if new_category.created_at else "",
            updated_at=new_category.updated_at.isoformat() if new_category.updated_at else ""
        ).dict()
        
        return success_response(
            data=category_dict,
            message="FAQ分类创建成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.put("/categories/{category_id}", response_model=dict, summary="更新FAQ分类")
async def update_faq_category(
    category_id: int,
    category_data: FAQCategoryUpdate,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    更新FAQ分类(需要FAQ写入权限)
    """
    faq_service = FAQService(db)
    
    try:
        updated_category = faq_service.update_category(category_id, category_data)
        if not updated_category:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="FAQ分类不存在"
            )
        
        category_dict = FAQCategoryInDB(
            id=updated_category.id,
            name=updated_category.name,
            description=updated_category.description,
            sort_order=updated_category.sort_order,
            status=updated_category.status,
            faq_count=getattr(updated_category, 'faq_count', 0),
            created_at=updated_category.created_at.isoformat() if updated_category.created_at else "",
            updated_at=updated_category.updated_at.isoformat() if updated_category.updated_at else ""
        ).dict()
        
        return success_response(
            data=category_dict,
            message="FAQ分类更新成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.delete("/categories/{category_id}", response_model=dict, summary="删除FAQ分类")
async def delete_faq_category(
    category_id: int,
    current_user: User = Depends(require_faq_delete),
    db: Session = Depends(get_db)
):
    """
    删除FAQ分类(需要FAQ删除权限)
    """
    faq_service = FAQService(db)
    
    try:
        success = faq_service.delete_category(category_id)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="FAQ分类不存在"
            )
        
        return success_response(
            data=None,
            message="FAQ分类删除成功"
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


# 动态路由 - 必须放在具体路径之后

@router.get("/{faq_id}", response_model=dict, summary="获取FAQ详情")
async def get_faq(
    faq_id: int,
    current_user: User = Depends(require_faq_read),
    db: Session = Depends(get_db)
):
    """
    获取FAQ详情(需要FAQ读取权限)
    """
    faq_service = FAQService(db)
    faq = faq_service.get_faq(faq_id)
    
    if not faq:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="FAQ不存在"
        )
    
    faq_dict = FAQInDB(
        id=faq.id,
        question=faq.question,
        answer=faq.answer,
        category=faq.category,
        keywords=faq.keywords or [],
        priority=faq.priority,
        groups=faq.groups or [],
        status=faq.status,
        hit_count=faq.hit_count,
        created_at=faq.created_at.isoformat() if faq.created_at else "",
        updated_at=faq.updated_at.isoformat() if faq.updated_at else ""
    ).dict()
    
    return success_response(
        data=faq_dict,
        message="获取FAQ详情成功"
    )


@router.put("/{faq_id}", response_model=dict, summary="更新FAQ")
async def update_faq(
    faq_id: int,
    faq_data: FAQUpdate,
    current_user: User = Depends(require_faq_write),
    db: Session = Depends(get_db)
):
    """
    更新FAQ(需要FAQ写入权限)
    """
    faq_service = FAQService(db)
    
    try:
        updated_faq = faq_service.update_faq(faq_id, faq_data)
        if not updated_faq:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="FAQ不存在"
            )
        
        faq_dict = FAQInDB(
            id=updated_faq.id,
            question=updated_faq.question,
            answer=updated_faq.answer,
            category=updated_faq.category,
            keywords=updated_faq.keywords or [],
            priority=updated_faq.priority,
            groups=updated_faq.groups or [],
            status=updated_faq.status,
            hit_count=updated_faq.hit_count,
            created_at=updated_faq.created_at.isoformat() if updated_faq.created_at else "",
            updated_at=updated_faq.updated_at.isoformat() if updated_faq.updated_at else ""
        ).dict()
        
        return success_response(
            data=faq_dict,
            message="FAQ更新成功"
        )
        
    except Exception as e:
        api_logger.error(f"更新FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"更新FAQ失败: {str(e)}"
        )


@router.delete("/{faq_id}", response_model=dict, summary="删除FAQ")
async def delete_faq(
    faq_id: int,
    current_user: User = Depends(require_faq_delete),
    db: Session = Depends(get_db)
):
    """
    删除FAQ(需要FAQ删除权限)
    """
    api_logger.info(f"收到删除FAQ请求 - ID: {faq_id}, 用户: {current_user.username}")
    
    faq_service = FAQService(db)
    
    try:
        success = faq_service.delete_faq(faq_id)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="FAQ不存在"
            )
        
        return success_response(
            data=None,
            message="FAQ删除成功"
        )
        
    except Exception as e:
        api_logger.error(f"删除FAQ失败 - ID: {faq_id}, 错误: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"删除FAQ失败: {str(e)}"
        )


@router.post("/batch-delete", response_model=dict, summary="批量删除FAQ")
async def batch_delete_faqs(
    faq_ids: List[int],
    current_user: User = Depends(require_faq_delete),
    db: Session = Depends(get_db)
):
    """
    批量删除FAQ(需要FAQ删除权限)
    """
    faq_service = FAQService(db)
    
    try:
        deleted_count = 0
        for faq_id in faq_ids:
            if faq_service.delete_faq(faq_id):
                deleted_count += 1
        
        return success_response(
            data={"deleted_count": deleted_count, "total_count": len(faq_ids)},
            message=f"批量删除完成，成功删除 {deleted_count} 个FAQ"
        )
        
    except Exception as e:
        api_logger.error(f"批量删除FAQ失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"批量删除FAQ失败: {str(e)}"
        )