"""
订单管理API路由
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status as http_status, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from decimal import Decimal
from datetime import datetime
import io

from database.base import get_db
from schemas.order import (
    OrderCreate,
    OrderUpdate,
    OrderResponse,
    OrderListResponse,
    OrderSearchRequest,
    OrderStats,
    OrderLineStatisticsResponse,
    CustomerCreate,
    CustomerUpdate,
    CustomerResponse,
    CustomerListResponse,
    CustomerSearchRequest,
    CustomerStats,
    OrderStatus,
    PaymentStatus,
    PaymentMethod,
    PDDOrderImportResult,
)
from services.order_service import OrderService
from core.dependencies import (
    get_current_active_user, require_order_read, require_order_write, 
    require_order_delete, require_admin
)
from models.user import User
from utils.response import success_response, error_response, pagination_response
from utils.datetime_utc import parse_query_datetime
from utils.csv_handler import CSVHandler
from config.logging import api_logger

router = APIRouter()


# 客户管理接口

@router.get("/customers/list", response_model=dict, summary="获取客户列表")
async def get_customers(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    keyword: Optional[str] = Query(None, description="搜索关键词"),
    status: Optional[str] = Query(None, description="状态过滤"),
    city: Optional[str] = Query(None, description="城市过滤"),
    province: Optional[str] = Query(None, description="省份过滤"),
    company: Optional[str] = Query(None, description="公司过滤"),
    min_orders: Optional[int] = Query(None, ge=0, description="最小订单数"),
    max_orders: Optional[int] = Query(None, ge=0, description="最大订单数"),
    min_amount: Optional[Decimal] = Query(None, ge=0, description="最小消费金额"),
    max_amount: Optional[Decimal] = Query(None, ge=0, description="最大消费金额"),
    sort_by: str = Query("created_at", description="排序字段"),
    sort_order: str = Query("desc", description="排序方向"),
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取客户列表"""
    try:
        service = OrderService(db)
        
        # 构建搜索请求
        search_request = CustomerSearchRequest(
            keyword=keyword,
            status=status,
            city=city,
            province=province,
            company=company,
            min_orders=min_orders,
            max_orders=max_orders,
            min_amount=min_amount,
            max_amount=max_amount
        )
        
        customers, total = service.search_customers(search_request, page, page_size)
        
        return pagination_response(
            list_data=[CustomerResponse.from_orm(customer) for customer in customers],
            total=total,
            page=page,
            page_size=page_size
        )
    except Exception as e:
        api_logger.error(f"获取客户列表失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取客户列表失败")


@router.post("/customers", response_model=dict, summary="创建客户")
async def create_customer(
    customer_data: CustomerCreate,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """创建客户"""
    try:
        service = OrderService(db)
        customer = service.create_customer(customer_data)
        
        api_logger.info(f"用户 {current_user.username} 创建了客户 {customer.name}")
        return success_response(
            data=CustomerResponse.from_orm(customer),
            message="客户创建成功"
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        api_logger.error(f"创建客户失败: {str(e)}")
        raise HTTPException(status_code=500, detail="创建客户失败")


@router.get("/customers/stats", response_model=dict, summary="获取客户统计")
async def get_customer_stats(
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取客户统计信息"""
    try:
        service = OrderService(db)
        stats = service.get_customer_stats()
        
        return success_response(data=stats)
    except Exception as e:
        api_logger.error(f"获取客户统计失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取客户统计失败")


@router.get("/customers/export", summary="导出客户数据")
async def export_customers(
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """导出客户数据到Excel文件"""
    try:
        service = OrderService(db)
        excel_data = service.export_customers_to_excel()
        
        # 创建文件流
        file_stream = io.BytesIO(excel_data)
        
        # 生成文件名
        from datetime import datetime
        import urllib.parse
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"客户数据导出_{timestamp}.xlsx"
        
        # 对文件名进行URL编码以支持中文字符
        encoded_filename = urllib.parse.quote(filename.encode('utf-8'))
        
        api_logger.info(f"用户 {current_user.username} 导出了客户数据")
        
        return StreamingResponse(
            file_stream,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet; charset=utf-8"
            }
        )
    except Exception as e:
        api_logger.error(f"导出客户数据失败: {str(e)}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"导出客户数据失败: {str(e)}"
        )


@router.post("/customers/import", response_model=dict, summary="导入客户数据")
async def import_customers(
    file: UploadFile = File(..., description="Excel文件"),
    overwrite: bool = Form(False, description="是否覆盖已存在的客户"),
    skip_errors: bool = Form(True, description="是否跳过错误行继续导入"),
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """从Excel文件导入客户数据"""
    try:
        # 验证文件类型
        if not file.filename.lower().endswith(('.xlsx', '.xls')):
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="只支持Excel文件格式(.xlsx, .xls)"
            )
        
        service = OrderService(db)
        
        # 读取文件内容
        file_content = await file.read()
        
        # 导入数据
        result = service.import_customers_from_excel(
            excel_data=file_content,
            overwrite=overwrite,
            skip_errors=skip_errors
        )
        
        api_logger.info(f"用户 {current_user.username} 导入了客户数据，成功 {result['success']} 个，更新 {result['updated']} 个，失败 {result['failed']} 个")
        
        return success_response(
            data=result,
            message=f"客户导入完成，成功 {result['success']} 个，更新 {result['updated']} 个，失败 {result['failed']} 个，跳过 {result['skipped']} 个"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"导入客户数据失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"导入客户数据失败: {str(e)}"
        )


@router.get("/customers/{customer_id}", response_model=dict, summary="获取客户详情")
async def get_customer(
    customer_id: int,
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取客户详情"""
    try:
        service = OrderService(db)
        customer = service.get_customer(customer_id)
        
        if not customer:
            raise HTTPException(status_code=404, detail="客户不存在")
        
        return success_response(data=CustomerResponse.from_orm(customer))
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取客户详情失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取客户详情失败")


@router.put("/customers/{customer_id}", response_model=dict, summary="更新客户")
async def update_customer(
    customer_id: int,
    customer_data: CustomerUpdate,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """更新客户信息"""
    try:
        service = OrderService(db)
        customer = service.update_customer(customer_id, customer_data)
        
        if not customer:
            raise HTTPException(status_code=404, detail="客户不存在")
        
        api_logger.info(f"用户 {current_user.username} 更新了客户 {customer.name}")
        return success_response(
            data=CustomerResponse.from_orm(customer),
            message="客户更新成功"
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新客户失败: {str(e)}")
        raise HTTPException(status_code=500, detail="更新客户失败")


@router.delete("/customers/{customer_id}", response_model=dict, summary="删除客户")
async def delete_customer(
    customer_id: int,
    current_user: User = Depends(require_order_delete),
    db: Session = Depends(get_db)
):
    """删除客户"""
    try:
        service = OrderService(db)
        success = service.delete_customer(customer_id)
        
        if not success:
            raise HTTPException(status_code=404, detail="客户不存在")
        
        api_logger.info(f"用户 {current_user.username} 删除了客户 {customer_id}")
        return success_response(message="客户删除成功")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除客户失败: {str(e)}")
        raise HTTPException(status_code=500, detail="删除客户失败")


@router.get("/customers/{customer_id}/orders", response_model=dict, summary="获取客户订单")
async def get_customer_orders(
    customer_id: int,
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取客户订单列表"""
    try:
        service = OrderService(db)
        
        # 检查客户是否存在
        customer = service.get_customer(customer_id)
        if not customer:
            raise HTTPException(status_code=404, detail="客户不存在")
        
        orders, total = service.get_customer_orders(customer_id, page, page_size)
        
        return pagination_response(
            list_data=[OrderResponse.from_orm(order) for order in orders],
            total=total,
            page=page,
            page_size=page_size
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取客户订单失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取客户订单失败")


# 订单管理接口

@router.get("/list", response_model=dict, summary="获取订单列表")
async def get_orders(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小"),
    keyword: Optional[str] = Query(None, description="搜索关键词"),
    customer_id: Optional[int] = Query(None, description="客户ID"),
    status: Optional[str] = Query(None, description="订单状态"),
    payment_status: Optional[str] = Query(None, description="支付状态"),
    payment_method: Optional[str] = Query(None, description="支付方式"),
    start_date: Optional[str] = Query(None, description="开始日期"),
    end_date: Optional[str] = Query(None, description="结束日期"),
    min_amount: Optional[Decimal] = Query(None, ge=0, description="最小金额"),
    max_amount: Optional[Decimal] = Query(None, ge=0, description="最大金额"),
    source: Optional[str] = Query(None, description="订单来源"),
    priority: Optional[int] = Query(None, ge=1, le=10, description="优先级"),
    sort_by: str = Query("created_at", description="排序字段"),
    sort_order: str = Query("desc", description="排序方向"),
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取订单列表"""
    try:
        service = OrderService(db)
        
        # 处理空字符串参数，转换为None
        status_enum = None
        if status and status.strip():
            try:
                status_enum = OrderStatus(status)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的订单状态: {status}")
        
        payment_status_enum = None
        if payment_status and payment_status.strip():
            try:
                payment_status_enum = PaymentStatus(payment_status)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的支付状态: {payment_status}")
        
        payment_method_enum = None
        if payment_method and payment_method.strip():
            try:
                payment_method_enum = PaymentMethod(payment_method)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的支付方式: {payment_method}")
        
        # 处理日期字符串参数
        start_date_parsed = None
        if start_date and start_date.strip():
            try:
                start_date_parsed = datetime.fromisoformat(start_date.replace('Z', '+00:00'))
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的开始日期格式: {start_date}")
        
        end_date_parsed = None
        if end_date and end_date.strip():
            try:
                end_date_parsed = datetime.fromisoformat(end_date.replace('Z', '+00:00'))
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的结束日期格式: {end_date}")

        start_date_parsed = parse_query_datetime(start_date_parsed)
        end_date_parsed = parse_query_datetime(end_date_parsed)
        
        # 构建搜索请求
        search_request = OrderSearchRequest(
            keyword=keyword if keyword and keyword.strip() else None,
            customer_id=customer_id,
            status=status_enum,
            payment_status=payment_status_enum,
            payment_method=payment_method_enum,
            start_date=start_date_parsed,
            end_date=end_date_parsed,
            min_amount=min_amount,
            max_amount=max_amount,
            source=source if source and source.strip() else None,
            priority=priority
        )
        
        orders, total = service.search_orders(search_request, page, page_size)
        
        # 构建响应数据，确保 customer 被正确序列化
        order_list = []
        for order in orders:
            order_data = OrderResponse.from_orm(order)
            # 手动序列化 customer 以确保正确传递
            if order.customer:
                order_data.customer = CustomerResponse.from_orm(order.customer)
            order_list.append(order_data)
        
        return pagination_response(
            list_data=order_list,
            total=total,
            page=page,
            page_size=page_size
        )
    except Exception as e:
        api_logger.error(f"获取订单列表失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取订单列表失败")


@router.post("/", response_model=dict, summary="创建订单")
async def create_order(
    order_data: OrderCreate,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """创建订单"""
    try:
        service = OrderService(db)
        order = service.create_order(order_data)
        
        api_logger.info(f"用户 {current_user.username} 创建了订单 {order.order_number}")
        return success_response(
            data=OrderResponse.from_orm(order),
            message="订单创建成功"
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        api_logger.error(f"创建订单失败: {str(e)}")
        raise HTTPException(status_code=500, detail="创建订单失败")


@router.get("/stats", response_model=dict, summary="获取订单统计")
async def get_order_stats(
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取订单统计信息"""
    try:
        service = OrderService(db)
        stats = service.get_order_stats()
        
        return success_response(data=stats)
    except Exception as e:
        api_logger.error(f"获取订单统计失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取订单统计失败")


@router.get("/statistics/lines", response_model=dict, summary="订单行级统计（商品维度）")
async def get_order_line_statistics(
    start_date: Optional[str] = Query(None, description="开始时间（ISO）"),
    end_date: Optional[str] = Query(None, description="结束时间（ISO）"),
    source: Optional[str] = Query(None, description="订单来源，精确匹配"),
    customer_id: Optional[int] = Query(None, description="客户ID"),
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db),
):
    """按条件汇总商品总数量、总价，并返回每条订单行的明细。"""
    try:
        start_date_parsed = None
        if start_date and start_date.strip():
            try:
                start_date_parsed = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的开始日期格式: {start_date}")
        end_date_parsed = None
        if end_date and end_date.strip():
            try:
                end_date_parsed = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=400, detail=f"无效的结束日期格式: {end_date}")

        start_date_parsed = parse_query_datetime(start_date_parsed)
        end_date_parsed = parse_query_datetime(end_date_parsed)

        service = OrderService(db)
        result: OrderLineStatisticsResponse = service.get_order_line_statistics(
            start_date=start_date_parsed,
            end_date=end_date_parsed,
            source=source if source and source.strip() else None,
            customer_id=customer_id,
        )
        return success_response(data=result.model_dump(mode="json"))
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"订单行级统计失败: {str(e)}")
        raise HTTPException(status_code=500, detail="订单行级统计失败")


@router.get("/sources/distinct", response_model=dict, summary="订单来源去重列表")
async def get_distinct_order_sources(
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db),
):
    """用于筛选、统计等场景下拉展示当前库中所有出现过的订单来源。"""
    try:
        service = OrderService(db)
        sources = service.list_distinct_order_sources()
        return success_response(data={"sources": sources})
    except Exception as e:
        api_logger.error(f"获取订单来源列表失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取订单来源列表失败")


@router.get("/{order_id}", response_model=dict, summary="获取订单详情")
async def get_order(
    order_id: int,
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """获取订单详情"""
    try:
        service = OrderService(db)
        order = service.get_order(order_id)
        
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")
        
        # 构建响应数据，确保 customer 被正确序列化
        order_data = OrderResponse.from_orm(order)
        # 手动序列化 customer 以确保正确传递
        if order.customer:
            order_data.customer = CustomerResponse.from_orm(order.customer)
        
        return success_response(data=order_data)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"获取订单详情失败: {str(e)}")
        raise HTTPException(status_code=500, detail="获取订单详情失败")


@router.get("/number/{order_number}", response_model=dict, summary="根据订单号获取订单")
async def get_order_by_number(
    order_number: str,
    current_user: User = Depends(require_order_read),
    db: Session = Depends(get_db)
):
    """根据订单号获取订单"""
    try:
        service = OrderService(db)
        order = service.get_order_by_number(order_number)
        
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")
        
        # 构建响应数据，确保 customer 被正确序列化
        order_data = OrderResponse.from_orm(order)
        # 手动序列化 customer 以确保正确传递
        if order.customer:
            order_data.customer = CustomerResponse.from_orm(order.customer)
        
        return success_response(data=order_data)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"根据订单号获取订单失败: {str(e)}")
        raise HTTPException(status_code=500, detail="根据订单号获取订单失败")


@router.put("/{order_id}", response_model=dict, summary="更新订单")
async def update_order(
    order_id: int,
    order_data: OrderUpdate,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """更新订单信息"""
    try:
        service = OrderService(db)
        order = service.update_order(order_id, order_data)
        
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")
        
        api_logger.info(f"用户 {current_user.username} 更新了订单 {order.order_number}")
        return success_response(
            data=OrderResponse.from_orm(order),
            message="订单更新成功"
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新订单失败: {str(e)}")
        raise HTTPException(status_code=500, detail="更新订单失败")


@router.delete("/{order_id}", response_model=dict, summary="删除订单")
async def delete_order(
    order_id: int,
    current_user: User = Depends(require_order_delete),
    db: Session = Depends(get_db)
):
    """删除订单"""
    try:
        service = OrderService(db)
        success = service.delete_order(order_id)
        
        if not success:
            raise HTTPException(status_code=404, detail="订单不存在")
        
        api_logger.info(f"用户 {current_user.username} 删除了订单 {order_id}")
        return success_response(message="订单删除成功")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"删除订单失败: {str(e)}")
        raise HTTPException(status_code=500, detail="删除订单失败")




# 订单状态管理接口

@router.put("/{order_id}/status", response_model=dict, summary="更新订单状态")
async def update_order_status(
    order_id: int,
    status: OrderStatus,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """更新订单状态"""
    try:
        service = OrderService(db)
        order_data = OrderUpdate(status=status)
        order = service.update_order(order_id, order_data)
        
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")
        
        api_logger.info(f"用户 {current_user.username} 将订单 {order.order_number} 状态更新为 {status}")
        return success_response(
            data=OrderResponse.from_orm(order),
            message="订单状态更新成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新订单状态失败: {str(e)}")
        raise HTTPException(status_code=500, detail="更新订单状态失败")


@router.put("/{order_id}/payment-status", response_model=dict, summary="更新支付状态")
async def update_payment_status(
    order_id: int,
    payment_status: PaymentStatus,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """更新支付状态"""
    try:
        service = OrderService(db)
        order_data = OrderUpdate(payment_status=payment_status)
        order = service.update_order(order_id, order_data)
        
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")
        
        api_logger.info(f"用户 {current_user.username} 将订单 {order.order_number} 支付状态更新为 {payment_status}")
        return success_response(
            data=OrderResponse.from_orm(order),
            message="支付状态更新成功"
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"更新支付状态失败: {str(e)}")
        raise HTTPException(status_code=500, detail="更新支付状态失败")


# 批量操作接口

@router.post("/batch/status", response_model=dict, summary="批量更新订单状态")
async def batch_update_order_status(
    request: dict,
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """批量更新订单状态"""
    try:
        order_ids = request.get("order_ids", [])
        status = request.get("status")
        
        if not order_ids or not status:
            raise HTTPException(status_code=400, detail="缺少必要参数")
        
        service = OrderService(db)
        updated_orders = []
        
        for order_id in order_ids:
            order_data = OrderUpdate(status=status)
            order = service.update_order(order_id, order_data)
            if order:
                updated_orders.append(order)
        
        api_logger.info(f"用户 {current_user.username} 批量更新了 {len(updated_orders)} 个订单状态为 {status}")
        return success_response(
            data={"updated_count": len(updated_orders)},
            message=f"成功更新 {len(updated_orders)} 个订单状态"
        )
    except Exception as e:
        api_logger.error(f"批量更新订单状态失败: {str(e)}")
        raise HTTPException(status_code=500, detail="批量更新订单状态失败")


@router.post("/batch/delete", response_model=dict, summary="批量删除订单")
async def batch_delete_orders(
    request: dict,
    current_user: User = Depends(require_order_delete),
    db: Session = Depends(get_db)
):
    """批量删除订单"""
    try:
        order_ids = request.get("order_ids", [])
        
        if not order_ids:
            raise HTTPException(status_code=400, detail="缺少必要参数")
        
        service = OrderService(db)
        deleted_count = 0
        
        for order_id in order_ids:
            success = service.delete_order(order_id)
            if success:
                deleted_count += 1
        
        api_logger.info(f"用户 {current_user.username} 批量删除了 {deleted_count} 个订单")
        return success_response(
            data={"deleted_count": deleted_count},
            message=f"成功删除 {deleted_count} 个订单"
        )
    except Exception as e:
        api_logger.error(f"批量删除订单失败: {str(e)}")
        raise HTTPException(status_code=500, detail="批量删除订单失败")


# 订单导入接口

@router.post("/import-pdd", response_model=dict, summary="导入拼多多订单")
async def import_pdd_orders(
    file: UploadFile = File(..., description="拼多多订单CSV文件"),
    current_user: User = Depends(require_order_write),
    db: Session = Depends(get_db)
):
    """
    导入拼多多订单CSV文件(需要订单写入权限)
    只导入"待发货"状态的订单
    """
    # 检查文件类型
    if not file.filename:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="请选择要导入的文件"
        )
    
    if not file.filename.lower().endswith('.csv'):
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="只支持CSV文件格式"
        )
    
    try:
        # 读取CSV文件
        csv_handler = CSVHandler()
        csv_data = await csv_handler.read_csv_file(file)
        
        if not csv_data:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="CSV文件为空或没有数据"
            )
        
        # 导入订单
        service = OrderService(db)
        result = service.import_pdd_orders(csv_data)
        
        # 构建响应
        import_result = PDDOrderImportResult(
            total=result["total"],
            success=result["success"],
            failed=result["failed"],
            skipped=result["skipped"],
            errors=result["errors"]
        )
        
        api_logger.info(f"用户 {current_user.username} 导入了拼多多订单，成功 {result['success']} 个，失败 {result['failed']} 个")
        
        message = f"导入完成：成功 {result['success']} 个，失败 {result['failed']} 个，跳过 {result['skipped']} 个"
        
        return success_response(
            data=import_result.dict(),
            message=message
        )
        
    except HTTPException:
        raise
    except ValueError as e:
        api_logger.error(f"导入拼多多订单失败: {str(e)}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"导入失败: {str(e)}"
        )
    except Exception as e:
        api_logger.error(f"导入拼多多订单失败: {str(e)}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"导入失败: {str(e)}"
        )
