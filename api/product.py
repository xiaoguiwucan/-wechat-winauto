"""
商品管理API路由
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from fastapi import status as http_status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from decimal import Decimal
import io

from database.base import get_db
from schemas.product import (
    ProductCreate, ProductUpdate, ProductInDB, ProductSearchRequest, ProductSearchResponse,
    ProductRecommendRequest, ProductRecommendResponse, ProductStatus, PriceType,
    ProductCategoryCreate, ProductCategoryUpdate, ProductCategoryInDB,
    ProductInventoryUpdate, ProductPriceUpdate, ProductBatchUpdate,
    ProductImportRequest, ProductImportResult, ProductStats, ProductCompareRequest
)
from services.product_service import ProductService
from core.dependencies import (
    get_current_active_user, require_product_read, require_product_write, 
    require_product_delete, require_admin
)
from models.user import User
from utils.response import success_response, error_response, pagination_response
from utils.excel_handler import ExcelHandler
from config.logging import api_logger

router = APIRouter()


# 商品管理接口

@router.get("/list", response_model=dict, summary="获取商品列表")
async def get_products(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    keyword: Optional[str] = Query(None, description="搜索关键词"),
    category: Optional[str] = Query(None, description="分类过滤"),
    brand: Optional[str] = Query(None, description="品牌过滤"),
    min_price: Optional[Decimal] = Query(None, ge=0, description="最低价格"),
    max_price: Optional[Decimal] = Query(None, ge=0, description="最高价格"),
    status: Optional[str] = Query(None, description="状态过滤"),
    in_stock_only: bool = Query(False, description="仅显示有库存商品"),
    sort_by: str = Query("created_at", description="排序字段"),
    sort_order: str = Query("desc", description="排序方向"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取商品列表(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    # 处理状态过滤
    processed_status = None
    if status and status.strip():
        try:
            processed_status = ProductStatus(status.strip())
        except ValueError:
            # 如果状态无效，忽略该过滤条件
            pass
    
    skip = (page - 1) * page_size
    products, total = product_service.get_products(
        skip=skip,
        limit=page_size,
        keyword=keyword,
        category=category,
        brand=brand,
        min_price=min_price,
        max_price=max_price,
        status=processed_status.value if processed_status else None,
        in_stock_only=in_stock_only,
        sort_by=sort_by,
        sort_order=sort_order
    )
    
    # 转换为响应格式
    product_list = []
    for product in products:
        product_dict = ProductInDB(
            id=product.id,
            name=product.name,
            description=product.description,
            category=product.category,
            brand=product.brand,
            model=product.model,
            price=product.price,
            original_price=product.original_price,
            price_type=product.price_type,
            unit=product.unit,
            stock_quantity=product.stock_quantity,
            min_order_quantity=product.min_order_quantity,
            tags=product.tags or [],
            specifications=product.specifications or {},
            images=product.images or [],
            weight=product.weight,
            dimensions=product.dimensions,
            sku=product.sku,
            barcode=product.barcode,
            status=product.status,
            view_count=product.view_count,
            sales_count=product.sales_count,
            favorite_count=product.favorite_count,
            rating=product.rating,
            review_count=product.review_count,
            created_at=product.created_at.isoformat() if product.created_at else "",
            updated_at=product.updated_at.isoformat() if product.updated_at else ""
        ).dict()
        product_list.append(product_dict)
    
    return pagination_response(
        list_data=product_list,
        total=total,
        page=page,
        page_size=page_size
    )


# 统计和分析 - 放在参数路径之前

@router.get("/stats", response_model=dict, summary="获取商品统计")
async def get_product_stats(
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取商品统计数据(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    try:
        stats_data = product_service.get_product_stats()
        
        stats = ProductStats(
            total_products=stats_data["total_products"],
            active_products=stats_data["active_products"],
            categories_count=stats_data["categories_count"],
            brands_count=stats_data["brands_count"],
            avg_price=stats_data["avg_price"],
            total_inventory_value=stats_data["total_inventory_value"],
            low_stock_products=stats_data["low_stock_products"],
            top_categories=stats_data["top_categories"],
            top_brands=stats_data["top_brands"],
            price_distribution=stats_data["price_distribution"]
        )
        
        return success_response(
            data=stats.dict(),
            message="获取商品统计成功"
        )
        
    except Exception as e:
        api_logger.error(f"获取商品统计失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取统计数据失败"
        )


@router.get("/popular", response_model=dict, summary="获取热门商品")
async def get_popular_products(
    limit: int = Query(20, ge=1, le=100, description="数量限制"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取热门商品(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    popular_products = product_service.get_popular_products(limit)
    
    # 转换为响应格式
    product_list = []
    for product in popular_products:
        product_dict = ProductInDB(
            id=product.id,
            name=product.name,
            description=product.description,
            category=product.category,
            brand=product.brand,
            model=product.model,
            price=product.price,
            original_price=product.original_price,
            price_type=product.price_type,
            unit=product.unit,
            stock_quantity=product.stock_quantity,
            min_order_quantity=product.min_order_quantity,
            tags=product.tags or [],
            specifications=product.specifications or {},
            images=product.images or [],
            weight=product.weight,
            dimensions=product.dimensions,
            sku=product.sku,
            barcode=product.barcode,
            status=product.status,
            view_count=product.view_count,
            sales_count=product.sales_count,
            favorite_count=product.favorite_count,
            rating=product.rating,
            review_count=product.review_count,
            created_at=product.created_at.isoformat() if product.created_at else "",
            updated_at=product.updated_at.isoformat() if product.updated_at else ""
        ).dict()
        product_list.append(product_dict)
    
    return success_response(
        data={"products": product_list, "count": len(product_list)},
        message="获取热门商品成功"
    )


@router.get("/low-stock", response_model=dict, summary="获取低库存商品")
async def get_low_stock_products(
    threshold: int = Query(10, ge=0, description="库存阈值"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取低库存商品(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    low_stock_products = product_service.get_low_stock_products(threshold)
    
    # 转换为响应格式
    product_list = []
    for product in low_stock_products:
        product_dict = ProductInDB(
            id=product.id,
            name=product.name,
            description=product.description,
            category=product.category,
            brand=product.brand,
            model=product.model,
            price=product.price,
            original_price=product.original_price,
            price_type=product.price_type,
            unit=product.unit,
            stock_quantity=product.stock_quantity,
            min_order_quantity=product.min_order_quantity,
            tags=product.tags or [],
            specifications=product.specifications or {},
            images=product.images or [],
            weight=product.weight,
            dimensions=product.dimensions,
            sku=product.sku,
            barcode=product.barcode,
            status=product.status,
            view_count=product.view_count,
            sales_count=product.sales_count,
            favorite_count=product.favorite_count,
            rating=product.rating,
            review_count=product.review_count,
            created_at=product.created_at.isoformat() if product.created_at else "",
            updated_at=product.updated_at.isoformat() if product.updated_at else ""
        ).dict()
        product_list.append(product_dict)
    
    return success_response(
        data={"products": product_list, "count": len(product_list)},
        message="获取低库存商品成功"
    )


# 商品分类管理 - 放在参数路径之前

@router.get("/categories", response_model=dict, summary="获取商品分类列表")
async def get_product_categories(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(50, ge=1, le=100, description="每页大小"),
    parent_id: Optional[int] = Query(None, description="父分类ID"),
    status: Optional[str] = Query(None, description="状态过滤"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取商品分类列表(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    skip = (page - 1) * page_size
    categories, total = product_service.get_categories(
        skip=skip,
        limit=page_size,
        parent_id=parent_id,
        status=status
    )
    
    # 转换为响应格式
    category_list = []
    for category in categories:
        category_dict = ProductCategoryInDB(
            id=category.id,
            name=category.name,
            parent_id=category.parent_id,
            description=category.description,
            sort_order=category.sort_order,
            is_featured=getattr(category, 'is_featured', False),
            status=category.status,
            product_count=getattr(category, 'product_count', 0),
            level=getattr(category, 'level', 1),
            path=getattr(category, 'path', ''),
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


@router.get("/categories/tree", response_model=dict, summary="获取分类树")
async def get_category_tree(
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取分类树结构(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    try:
        category_tree = product_service.get_category_tree()
        
        return success_response(
            data={"tree": category_tree},
            message="获取分类树成功"
        )
        
    except Exception as e:
        api_logger.error(f"获取分类树失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取分类树失败"
        )


@router.post("/categories", response_model=dict, summary="创建商品分类")
async def create_product_category(
    category_data: ProductCategoryCreate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    创建商品分类(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    try:
        new_category = product_service.create_category(category_data)
        
        category_dict = ProductCategoryInDB(
            id=new_category.id,
            name=new_category.name,
            parent_id=new_category.parent_id,
            description=new_category.description,
            sort_order=new_category.sort_order,
            is_featured=getattr(new_category, 'is_featured', False),
            status=new_category.status,
            product_count=0,
            level=getattr(new_category, 'level', 1),
            path=getattr(new_category, 'path', ''),
            created_at=new_category.created_at.isoformat() if new_category.created_at else "",
            updated_at=new_category.updated_at.isoformat() if new_category.updated_at else ""
        ).dict()
        
        return success_response(
            data=category_dict,
            message="商品分类创建成功"
        )
        
    except Exception as e:
        api_logger.error(f"创建商品分类失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"创建分类失败: {str(e)}"
        )


# 商品品牌管理 - 新增

@router.get("/brands", response_model=dict, summary="获取商品品牌列表")
async def get_product_brands(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(50, ge=1, le=100, description="每页大小"),
    status: Optional[str] = Query(None, description="状态过滤"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取商品品牌列表(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    try:
        brands, total = product_service.get_brands(
            skip=(page - 1) * page_size,
            limit=page_size,
            status=status
        )
        
        # 转换为响应格式 - brands已经是字典列表，直接使用
        brand_list = []
        for brand in brands:
            brand_dict = {
                "id": brand["id"],
                "name": brand["name"],
                "description": brand["description"],
                "logo": brand["logo"],
                "website": brand["website"],
                "status": brand["status"],
                "product_count": brand["product_count"],
                "created_at": brand["created_at"],
                "updated_at": brand["updated_at"]
            }
            brand_list.append(brand_dict)
        
        return pagination_response(
            list_data=brand_list,
            total=total,
            page=page,
            page_size=page_size
        )
        
    except Exception as e:
        api_logger.error(f"获取品牌列表失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取品牌列表失败"
        )


# 枚举值接口 - 放在参数路径之前

@router.get("/enums/status", response_model=dict, summary="获取商品状态列表")
async def get_product_status():
    """
    获取商品状态枚举值
    """
    status_options = [
        {"value": "active", "label": "上架"},
        {"value": "inactive", "label": "下架"},
        {"value": "sold_out", "label": "售罄"}
    ]
    
    return success_response(
        data=status_options,
        message="获取商品状态列表成功"
    )


@router.get("/enums/price-types", response_model=dict, summary="获取价格类型列表")
async def get_price_types():
    """
    获取价格类型枚举值
    """
    price_type_options = [
        {"value": "fixed", "label": "固定价格"},
        {"value": "negotiable", "label": "可议价"},
        {"value": "range", "label": "价格区间"}
    ]
    
    return success_response(
        data=price_type_options,
        message="获取价格类型列表成功"
    )


# 导出路由 - 必须在参数路径之前
@router.get("/export-products", summary="导出商品")
async def export_products(
    category: Optional[str] = Query(None, description="分类过滤"),
    brand: Optional[str] = Query(None, description="品牌过滤"),
    status: Optional[str] = Query(None, description="状态过滤"),
    format: str = Query("excel", description="导出格式: excel, json"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    导出商品数据(需要商品读取权限)
    支持Excel和JSON格式
    """
    product_service = ProductService(db)
    excel_handler = ExcelHandler()
    
    # 处理状态过滤
    processed_status = None
    if status and status.strip():
        try:
            processed_status = ProductStatus(status.strip())
        except ValueError:
            # 如果状态无效，忽略该过滤条件
            pass
    
    products, _ = product_service.get_products(
        skip=0,
        limit=10000,  # 导出所有数据
        category=category,
        brand=brand,
        status=processed_status.value if processed_status else None
    )
    
    # 转换为导出格式
    export_data = []
    for product in products:
        export_data.append({
            "name": product.name,
            "description": product.description,
            "category": product.category,
            "brand": product.brand,
            "model": product.model,
            "price": float(product.price),
            "original_price": float(product.original_price) if product.original_price else None,
            "unit": product.unit,
            "stock_quantity": product.stock_quantity,
            "min_order_quantity": product.min_order_quantity,
            "tags": product.tags or [],
            "sku": product.sku,
            "barcode": product.barcode,
            "status": product.status,
            "created_at": product.created_at.isoformat() if product.created_at else ""
        })
    
    if format.lower() == "excel":
        # 生成Excel文件
        try:
            excel_data = excel_handler.create_excel_file(export_data)
            
            # 生成文件名
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"商品导出_{timestamp}.xlsx"
            
            # 返回Excel文件流
            import urllib.parse
            encoded_filename = urllib.parse.quote(filename.encode('utf-8'))
            return StreamingResponse(
                io.BytesIO(excel_data),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"
                }
            )
            
        except Exception as e:
            api_logger.error(f"生成Excel文件失败: {e}")
            raise HTTPException(
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"生成Excel文件失败: {str(e)}"
            )
    
    else:
        # 返回JSON格式
        return success_response(
            data={"products": export_data, "count": len(export_data)},
            message=f"导出完成，共 {len(export_data)} 条数据"
        )


# 参数路径 - 放在具体路径之后

@router.get("/{product_id}", response_model=dict, summary="获取商品详情")
async def get_product(
    product_id: int,
    increment_view: bool = Query(False, description="是否增加浏览次数"),
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    获取商品详情(需要商品读取权限)
    """
    product_service = ProductService(db)
    product = product_service.get_product(product_id, increment_view=increment_view)
    
    if not product:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="商品不存在"
        )
    
    product_dict = ProductInDB(
        id=product.id,
        name=product.name,
        description=product.description,
        category=product.category,
        brand=product.brand,
        model=product.model,
        price=product.price,
        original_price=product.original_price,
        price_type=product.price_type,
        unit=product.unit,
        stock_quantity=product.stock_quantity,
        min_order_quantity=product.min_order_quantity,
        tags=product.tags or [],
        specifications=product.specifications or {},
        images=product.images or [],
        weight=product.weight,
        dimensions=product.dimensions,
        sku=product.sku,
        barcode=product.barcode,
        status=product.status,
        view_count=product.view_count,
        sales_count=product.sales_count,
        favorite_count=product.favorite_count,
        rating=product.rating,
        review_count=product.review_count,
        created_at=product.created_at.isoformat() if product.created_at else "",
        updated_at=product.updated_at.isoformat() if product.updated_at else ""
    ).dict()
    
    return success_response(
        data=product_dict,
        message="获取商品详情成功"
    )


@router.post("/create", response_model=dict, summary="创建商品")
async def create_product(
    product_data: ProductCreate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    创建商品(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    try:
        new_product = product_service.create_product(product_data)
        
        product_dict = ProductInDB(
            id=new_product.id,
            name=new_product.name,
            description=new_product.description,
            category=new_product.category,
            brand=new_product.brand,
            model=new_product.model,
            price=new_product.price,
            original_price=new_product.original_price,
            price_type=new_product.price_type,
            unit=new_product.unit,
            stock_quantity=new_product.stock_quantity,
            min_order_quantity=new_product.min_order_quantity,
            tags=new_product.tags or [],
            specifications=new_product.specifications or {},
            images=new_product.images or [],
            weight=new_product.weight,
            dimensions=new_product.dimensions,
            sku=new_product.sku,
            barcode=new_product.barcode,
            status=new_product.status,
            view_count=new_product.view_count,
            sales_count=new_product.sales_count,
            favorite_count=new_product.favorite_count,
            rating=new_product.rating,
            review_count=new_product.review_count,
            created_at=new_product.created_at.isoformat() if new_product.created_at else "",
            updated_at=new_product.updated_at.isoformat() if new_product.updated_at else ""
        ).dict()
        
        return success_response(
            data=product_dict,
            message="商品创建成功"
        )
        
    except Exception as e:
        api_logger.error(f"创建商品失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"创建商品失败: {str(e)}"
        )


@router.put("/{product_id}", response_model=dict, summary="更新商品")
async def update_product(
    product_id: int,
    product_data: ProductUpdate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    更新商品(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    try:
        updated_product = product_service.update_product(product_id, product_data)
        if not updated_product:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="商品不存在"
            )
        
        product_dict = ProductInDB(
            id=updated_product.id,
            name=updated_product.name,
            description=updated_product.description,
            category=updated_product.category,
            brand=updated_product.brand,
            model=updated_product.model,
            price=updated_product.price,
            original_price=updated_product.original_price,
            price_type=updated_product.price_type,
            unit=updated_product.unit,
            stock_quantity=updated_product.stock_quantity,
            min_order_quantity=updated_product.min_order_quantity,
            tags=updated_product.tags or [],
            specifications=updated_product.specifications or {},
            images=updated_product.images or [],
            weight=updated_product.weight,
            dimensions=updated_product.dimensions,
            sku=updated_product.sku,
            barcode=updated_product.barcode,
            status=updated_product.status,
            view_count=updated_product.view_count,
            sales_count=updated_product.sales_count,
            favorite_count=updated_product.favorite_count,
            rating=updated_product.rating,
            review_count=updated_product.review_count,
            created_at=updated_product.created_at.isoformat() if updated_product.created_at else "",
            updated_at=updated_product.updated_at.isoformat() if updated_product.updated_at else ""
        ).dict()
        
        return success_response(
            data=product_dict,
            message="商品更新成功"
        )
        
    except Exception as e:
        api_logger.error(f"更新商品失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"更新商品失败: {str(e)}"
        )


@router.delete("/{product_id}", response_model=dict, summary="删除商品")
async def delete_product(
    product_id: int,
    current_user: User = Depends(require_product_delete),
    db: Session = Depends(get_db)
):
    """
    删除商品(需要商品删除权限)
    """
    api_logger.info(f"收到删除商品请求 - ID: {product_id}, 用户: {current_user.username}")
    
    product_service = ProductService(db)
    
    success = product_service.delete_product(product_id)
    if not success:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="商品不存在"
        )
    
    return success_response(message="商品删除成功")


@router.post("/batch-delete", response_model=dict, summary="批量删除商品")
async def batch_delete_products(
    product_ids: List[int],
    current_user: User = Depends(require_product_delete),
    db: Session = Depends(get_db)
):
    """
    批量删除商品(需要商品删除权限)
    """
    product_service = ProductService(db)
    
    success_count = 0
    for product_id in product_ids:
        if product_service.delete_product(product_id):
            success_count += 1
    
    return success_response(
        data={"deleted_count": success_count, "total_count": len(product_ids)},
        message=f"批量删除完成，成功删除 {success_count} 个商品"
    )


@router.put("/categories/{category_id}", response_model=dict, summary="更新商品分类")
async def update_product_category(
    category_id: int,
    category_data: ProductCategoryUpdate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    更新商品分类(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    try:
        updated_category = product_service.update_category(category_id, category_data)
        if not updated_category:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="分类不存在"
            )
        
        category_dict = ProductCategoryInDB(
            id=updated_category.id,
            name=updated_category.name,
            parent_id=updated_category.parent_id,
            description=updated_category.description,
            sort_order=updated_category.sort_order,
            is_featured=getattr(updated_category, 'is_featured', False),
            status=updated_category.status,
            product_count=getattr(updated_category, 'product_count', 0),
            level=getattr(updated_category, 'level', 1),
            path=getattr(updated_category, 'path', ''),
            created_at=updated_category.created_at.isoformat() if updated_category.created_at else "",
            updated_at=updated_category.updated_at.isoformat() if updated_category.updated_at else ""
        ).dict()
        
        return success_response(
            data=category_dict,
            message="商品分类更新成功"
        )
        
    except Exception as e:
        api_logger.error(f"更新商品分类失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"更新分类失败: {str(e)}"
        )


@router.delete("/categories/{category_id}", response_model=dict, summary="删除商品分类")
async def delete_product_category(
    category_id: int,
    current_user: User = Depends(require_product_delete),
    db: Session = Depends(get_db)
):
    """
    删除商品分类(需要商品删除权限)
    """
    product_service = ProductService(db)
    
    success = product_service.delete_category(category_id)
    if not success:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="分类不存在"
        )
    
    return success_response(message="商品分类删除成功")


# 商品搜索和推荐

@router.post("/search", response_model=dict, summary="搜索商品")
async def search_products(
    search_request: ProductSearchRequest,
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    搜索商品(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    try:
        search_response = product_service.search_products(search_request)
        
        # 转换商品数据
        product_list = []
        for product in search_response.products:
            product_dict = ProductInDB(
                id=product.id,
                name=product.name,
                description=product.description,
                category=product.category,
                brand=product.brand,
                model=product.model,
                price=product.price,
                original_price=product.original_price,
                price_type=product.price_type,
                unit=product.unit,
                stock_quantity=product.stock_quantity,
                min_order_quantity=product.min_order_quantity,
                tags=product.tags or [],
                specifications=product.specifications or {},
                images=product.images or [],
                weight=product.weight,
                dimensions=product.dimensions,
                sku=product.sku,
                barcode=product.barcode,
                status=product.status,
                view_count=product.view_count,
                sales_count=product.sales_count,
                favorite_count=product.favorite_count,
                rating=product.rating,
                review_count=product.review_count,
                created_at=product.created_at.isoformat() if product.created_at else "",
                updated_at=product.updated_at.isoformat() if product.updated_at else ""
            ).dict()
            product_list.append(product_dict)
        
        response_data = ProductSearchResponse(
            query=search_response.query,
            products=product_list,
            total_count=search_response.total_count,
            categories=search_response.categories,
            brands=search_response.brands,
            price_range=search_response.price_range
        )
        
        return success_response(
            data=response_data.dict(),
            message="商品搜索完成"
        )
        
    except Exception as e:
        api_logger.error(f"商品搜索失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"搜索失败: {str(e)}"
        )


@router.post("/recommend", response_model=dict, summary="商品推荐")
async def recommend_products(
    recommend_request: ProductRecommendRequest,
    current_user: User = Depends(require_product_read),
    db: Session = Depends(get_db)
):
    """
    商品推荐(需要商品读取权限)
    """
    product_service = ProductService(db)
    
    try:
        recommend_response = product_service.recommend_products(recommend_request)
        
        # 转换商品数据
        product_list = []
        for product in recommend_response.recommendations:
            product_dict = ProductInDB(
                id=product.id,
                name=product.name,
                description=product.description,
                category=product.category,
                brand=product.brand,
                model=product.model,
                price=product.price,
                original_price=product.original_price,
                price_type=product.price_type,
                unit=product.unit,
                stock_quantity=product.stock_quantity,
                min_order_quantity=product.min_order_quantity,
                tags=product.tags or [],
                specifications=product.specifications or {},
                images=product.images or [],
                weight=product.weight,
                dimensions=product.dimensions,
                sku=product.sku,
                barcode=product.barcode,
                status=product.status,
                view_count=product.view_count,
                sales_count=product.sales_count,
                favorite_count=product.favorite_count,
                rating=product.rating,
                review_count=product.review_count,
                created_at=product.created_at.isoformat() if product.created_at else "",
                updated_at=product.updated_at.isoformat() if product.updated_at else ""
            ).dict()
            product_list.append(product_dict)
        
        response_data = ProductRecommendResponse(
            recommendations=product_list,
            strategy=recommend_response.strategy,
            confidence=recommend_response.confidence
        )
        
        return success_response(
            data=response_data.dict(),
            message="商品推荐完成"
        )
        
    except Exception as e:
        api_logger.error(f"商品推荐失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"推荐失败: {str(e)}"
        )


# 库存和价格管理

@router.put("/{product_id}/inventory", response_model=dict, summary="更新商品库存")
async def update_product_inventory(
    product_id: int,
    inventory_update: ProductInventoryUpdate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    更新商品库存(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    success = product_service.update_inventory(product_id, inventory_update)
    if not success:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="商品不存在或更新失败"
        )
    
    return success_response(message="库存更新成功")


@router.put("/{product_id}/price", response_model=dict, summary="更新商品价格")
async def update_product_price(
    product_id: int,
    price_update: ProductPriceUpdate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    更新商品价格(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    success = product_service.update_price(product_id, price_update)
    if not success:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="商品不存在或更新失败"
        )
    
    return success_response(message="价格更新成功")


# 批量操作

@router.post("/batch-update", response_model=dict, summary="批量更新商品")
async def batch_update_products(
    batch_update: ProductBatchUpdate,
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    批量更新商品(需要商品写入权限)
    """
    product_service = ProductService(db)
    
    try:
        result = product_service.batch_update_products(batch_update)
        
        return success_response(
            data=result,
            message=f"批量更新完成，成功 {result['success']} 个，失败 {result['failed']} 个"
        )
        
    except Exception as e:
        api_logger.error(f"批量更新商品失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"批量更新失败: {str(e)}"
        )


@router.post("/import", response_model=dict, summary="批量导入商品")
async def import_products(
    file: UploadFile = File(..., description="Excel文件"),
    overwrite: bool = Form(False, description="是否覆盖已存在的商品"),
    current_user: User = Depends(require_product_write),
    db: Session = Depends(get_db)
):
    """
    批量导入商品(需要商品写入权限)
    支持Excel文件格式(.xlsx, .xls)
    """
    # 检查文件类型
    if not file.filename:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="请选择要导入的文件"
        )
    
    if not file.filename.lower().endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="只支持Excel文件格式(.xlsx, .xls)"
        )
    
    product_service = ProductService(db)
    excel_handler = ExcelHandler()
    
    try:
        # 读取Excel文件
        excel_data = excel_handler.read_excel_file(file)
        
        if not excel_data:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="Excel文件为空或没有数据"
            )
        
        # 验证数据
        validation_result = excel_handler.validate_excel_data(
            excel_data, 
            required_fields=['name', 'price']
        )
        
        if not validation_result["valid"]:
            return error_response(
                message="数据验证失败",
                data={
                    "errors": validation_result["errors"],
                    "warnings": validation_result["warnings"],
                    "total_rows": validation_result["total_rows"]
                }
            )
        
        # 映射列名（可以根据实际Excel模板调整）
        column_mapping = {
            '商品名称': 'name',
            '商品描述': 'description', 
            '分类': 'category',
            '品牌': 'brand',
            '型号': 'model',
            '价格': 'price',
            '原价': 'original_price',
            '单位': 'unit',
            '库存数量': 'stock_quantity',
            '最小起订量': 'min_order_quantity',
            '标签': 'tags',
            'SKU': 'sku',
            '条形码': 'barcode',
            '状态': 'status'
        }
        
        mapped_data = excel_handler.map_excel_columns(excel_data, column_mapping)
        
        # 转换为ProductCreate对象
        products_to_import = []
        for row in mapped_data:
            try:
                # 处理标签字段
                if 'tags' in row and row['tags']:
                    if isinstance(row['tags'], str):
                        tags = [tag.strip() for tag in str(row['tags']).split(',') if tag.strip()]
                    else:
                        tags = row['tags'] if isinstance(row['tags'], list) else []
                else:
                    tags = []
                
                # 处理价格字段
                price = float(row.get('price', 0)) if row.get('price') else 0
                original_price = float(row.get('original_price')) if row.get('original_price') else None
                
                # 处理库存数量
                stock_quantity = int(row.get('stock_quantity', 0)) if row.get('stock_quantity') else 0
                min_order_quantity = int(row.get('min_order_quantity', 1)) if row.get('min_order_quantity') else 1
                
                # 处理状态
                status = row.get('status', 'active')
                if status not in ['active', 'inactive', 'out_of_stock', 'discontinued']:
                    status = 'active'
                
                product_data = ProductCreate(
                    name=row.get('name', ''),
                    description=row.get('description', ''),
                    category=row.get('category'),
                    brand=row.get('brand'),
                    model=row.get('model'),
                    price=price,
                    original_price=original_price,
                    unit=row.get('unit', '件'),
                    stock_quantity=stock_quantity,
                    min_order_quantity=min_order_quantity,
                    tags=tags,
                    sku=row.get('sku'),
                    barcode=row.get('barcode')
                )
                
                products_to_import.append(product_data)
                
            except Exception as e:
                api_logger.warning(f"处理商品数据失败: {e}, 数据: {row}")
                continue
        
        if not products_to_import:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="没有有效的商品数据可以导入"
            )
        
        # 执行导入
        import_request = ProductImportRequest(
            products=products_to_import,
            overwrite=overwrite
        )
        
        result = product_service.import_products(import_request)
        
        import_result = ProductImportResult(
            total=result["total"],
            success=result["success"],
            failed=result["failed"],
            updated=result["updated"],
            errors=result["errors"],
            imported_ids=result["imported_ids"]
        )
        
        return success_response(
            data=import_result.dict(),
            message=f"批量导入完成，新增 {result['success']} 个，更新 {result['updated']} 个，失败 {result['failed']} 个"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"批量导入商品失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"导入失败: {str(e)}"
        )

