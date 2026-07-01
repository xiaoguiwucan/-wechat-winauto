"""
订单业务服务
"""
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, or_, func, desc, asc
from decimal import Decimal
from datetime import datetime, timedelta, timezone

from models.order import Order, Customer, OrderItem, OrderStatus, PaymentStatus, PaymentMethod
from schemas.order import (
    OrderCreate,
    OrderUpdate,
    OrderSearchRequest,
    OrderStats,
    CustomerCreate,
    CustomerUpdate,
    CustomerSearchRequest,
    CustomerStats,
    OrderItemCreate,
    OrderItemUpdate,
    OrderLineStatisticsResponse,
    OrderLineStatisticsRow,
)
from database.repository import BaseRepository
from config.logging import api_logger
from utils.datetime_utc import utc_now


class CustomerRepository(BaseRepository[Customer]):
    """客户数据访问层"""
    
    def get_by_phone(self, phone: str) -> Optional[Customer]:
        """根据手机号获取客户"""
        return self.db.query(Customer).filter(Customer.phone == phone).first()
    
    def get_by_email(self, email: str) -> Optional[Customer]:
        """根据邮箱获取客户"""
        return self.db.query(Customer).filter(Customer.email == email).first()
    
    def get_by_wechat_id(self, wechat_id: str) -> Optional[Customer]:
        """根据微信号获取客户"""
        return self.db.query(Customer).filter(Customer.wechat_id == wechat_id).first()
    
    def get_by_qq_id(self, qq_id: str) -> Optional[Customer]:
        """根据QQ号获取客户"""
        return self.db.query(Customer).filter(Customer.qq_id == qq_id).first()
    
    def find_customer_by_identifiers(
        self, 
        name: Optional[str] = None, 
        wechat_id: Optional[str] = None, 
        qq_id: Optional[str] = None,
        phone: Optional[str] = None
    ) -> Optional[Customer]:
        """根据多个标识符查找客户，按优先级查找"""
        if not any([name, wechat_id, qq_id, phone]):
            return None
        
        # 优先级查找：手机号 > 微信号 > QQ号 > 姓名
        # 1. 优先查找手机号（最唯一）
        if phone:
            customer = self.get_by_phone(phone)
            if customer:
                return customer
        
        # 2. 查找微信号
        if wechat_id:
            customer = self.get_by_wechat_id(wechat_id)
            if customer:
                return customer
        
        # 3. 查找QQ号
        if qq_id:
            customer = self.get_by_qq_id(qq_id)
            if customer:
                return customer
        
        # 4. 最后查找姓名（可能重复，但作为最后的匹配条件）
        if name:
            customer = self.db.query(Customer).filter(Customer.name == name).first()
            if customer:
                return customer
        
        return None
    
    def search_customers(
        self,
        keyword: Optional[str] = None,
        status: Optional[str] = None,
        city: Optional[str] = None,
        province: Optional[str] = None,
        company: Optional[str] = None,
        tags: Optional[List[str]] = None,
        min_orders: Optional[int] = None,
        max_orders: Optional[int] = None,
        min_amount: Optional[Decimal] = None,
        max_amount: Optional[Decimal] = None,
        skip: int = 0,
        limit: int = 100
    ) -> List[Customer]:
        """搜索客户"""
        query = self.db.query(Customer)
        
        # 关键词搜索
        if keyword:
            query = query.filter(
                or_(
                    Customer.name.contains(keyword),
                    Customer.phone.contains(keyword),
                    Customer.email.contains(keyword),
                    Customer.company.contains(keyword),
                    Customer.wechat_id.contains(keyword),
                    Customer.qq_id.contains(keyword)
                )
            )
        
        # 状态过滤
        if status:
            query = query.filter(Customer.status == status)
        
        # 地区过滤
        if city:
            query = query.filter(Customer.city == city)
        if province:
            query = query.filter(Customer.province == province)
        
        # 公司过滤
        if company:
            query = query.filter(Customer.company.contains(company))
        
        # 标签过滤
        if tags:
            for tag in tags:
                query = query.filter(Customer.tags.contains([tag]))
        
        # 订单数量过滤
        if min_orders is not None:
            query = query.filter(Customer.total_orders >= min_orders)
        if max_orders is not None:
            query = query.filter(Customer.total_orders <= max_orders)
        
        # 消费金额过滤
        if min_amount is not None:
            query = query.filter(Customer.total_amount >= min_amount)
        if max_amount is not None:
            query = query.filter(Customer.total_amount <= max_amount)
        
        return query.offset(skip).limit(limit).all()
    
    def get_customer_stats(self) -> CustomerStats:
        """获取客户统计信息"""
        total_customers = self.db.query(Customer).count()
        active_customers = self.db.query(Customer).filter(Customer.status == "active").count()
        
        # 本月新客户（按 UTC 月首）
        start_of_month = datetime.now(timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        new_customers_this_month = self.db.query(Customer).filter(
            Customer.created_at >= start_of_month
        ).count()
        
        # 平均订单价值
        avg_order_value = self.db.query(func.avg(Customer.total_amount)).scalar() or Decimal('0.00')
        
        # 按城市统计
        customers_by_city = dict(
            self.db.query(Customer.city, func.count(Customer.id))
            .filter(Customer.city.isnot(None))
            .group_by(Customer.city)
            .all()
        )
        
        # 按省份统计
        customers_by_province = dict(
            self.db.query(Customer.province, func.count(Customer.id))
            .filter(Customer.province.isnot(None))
            .group_by(Customer.province)
            .all()
        )
        
        # 顶级客户（按消费金额排序）
        top_customers = self.db.query(Customer).order_by(desc(Customer.total_amount)).limit(10).all()
        
        return CustomerStats(
            total_customers=total_customers,
            active_customers=active_customers,
            new_customers_this_month=new_customers_this_month,
            average_order_value=avg_order_value,
            customers_by_city=customers_by_city,
            customers_by_province=customers_by_province,
            top_customers=top_customers
        )


class OrderRepository(BaseRepository[Order]):
    """订单数据访问层"""
    
    def get_with_relations(self, order_id: int) -> Optional[Order]:
        """根据ID获取订单并加载关联关系"""
        return self.db.query(Order).options(
            joinedload(Order.customer),
            joinedload(Order.order_items)
        ).filter(Order.id == order_id).first()
    
    def get_by_order_number_with_relations(self, order_number: str) -> Optional[Order]:
        """根据订单号获取订单并加载关联关系"""
        return self.db.query(Order).options(
            joinedload(Order.customer),
            joinedload(Order.order_items)
        ).filter(Order.order_number == order_number).first()
    
    def get_by_order_number(self, order_number: str) -> Optional[Order]:
        """根据订单号获取订单"""
        return self.db.query(Order).filter(Order.order_number == order_number).first()
    
    def get_by_customer(self, customer_id: int, skip: int = 0, limit: int = 100) -> List[Order]:
        """根据客户ID获取订单"""
        return self.db.query(Order).filter(
            Order.customer_id == customer_id
        ).order_by(desc(Order.created_at)).offset(skip).limit(limit).all()
    
    def search_orders(
        self,
        keyword: Optional[str] = None,
        customer_id: Optional[int] = None,
        status: Optional[OrderStatus] = None,
        payment_status: Optional[PaymentStatus] = None,
        payment_method: Optional[PaymentMethod] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        min_amount: Optional[Decimal] = None,
        max_amount: Optional[Decimal] = None,
        source: Optional[str] = None,
        priority: Optional[int] = None,
        skip: int = 0,
        limit: int = 100
    ) -> List[Order]:
        """搜索订单"""
        query = self.db.query(Order)
        
        # 关键词搜索
        if keyword:
            query = query.filter(
                or_(
                    Order.order_number.contains(keyword),
                    Order.shipping_name.contains(keyword),
                    Order.shipping_phone.contains(keyword),
                    Order.notes.contains(keyword)
                )
            )
        
        # 客户过滤
        if customer_id:
            query = query.filter(Order.customer_id == customer_id)
        
        # 状态过滤
        if status:
            query = query.filter(Order.status == status)
        if payment_status:
            query = query.filter(Order.payment_status == payment_status)
        if payment_method:
            query = query.filter(Order.payment_method == payment_method)
        
        # 日期过滤
        if start_date:
            query = query.filter(Order.order_date >= start_date)
        if end_date:
            query = query.filter(Order.order_date <= end_date)
        
        # 金额过滤
        if min_amount is not None:
            query = query.filter(Order.total_amount >= min_amount)
        if max_amount is not None:
            query = query.filter(Order.total_amount <= max_amount)
        
        # 其他过滤
        if source:
            query = query.filter(Order.source == source)
        if priority:
            query = query.filter(Order.priority == priority)
        
        return query.order_by(desc(Order.created_at)).offset(skip).limit(limit).all()
    
    def search_orders_with_relations(
        self,
        keyword: Optional[str] = None,
        customer_id: Optional[int] = None,
        status: Optional[OrderStatus] = None,
        payment_status: Optional[PaymentStatus] = None,
        payment_method: Optional[PaymentMethod] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        min_amount: Optional[Decimal] = None,
        max_amount: Optional[Decimal] = None,
        source: Optional[str] = None,
        priority: Optional[int] = None,
        skip: int = 0,
        limit: int = 100
    ) -> List[Order]:
        """搜索订单（包含关联关系）"""
        query = self.db.query(Order).options(
            joinedload(Order.customer),
            joinedload(Order.order_items)
        )
        
        # 关键词搜索
        if keyword:
            query = query.filter(
                or_(
                    Order.order_number.contains(keyword),
                    Order.shipping_name.contains(keyword),
                    Order.shipping_phone.contains(keyword),
                    Order.notes.contains(keyword)
                )
            )
        
        # 客户过滤
        if customer_id:
            query = query.filter(Order.customer_id == customer_id)
        
        # 状态过滤
        if status:
            query = query.filter(Order.status == status)
        if payment_status:
            query = query.filter(Order.payment_status == payment_status)
        if payment_method:
            query = query.filter(Order.payment_method == payment_method)
        
        # 日期过滤
        if start_date:
            query = query.filter(Order.order_date >= start_date)
        if end_date:
            query = query.filter(Order.order_date <= end_date)
        
        # 金额过滤
        if min_amount is not None:
            query = query.filter(Order.total_amount >= min_amount)
        if max_amount is not None:
            query = query.filter(Order.total_amount <= max_amount)
        
        # 其他过滤
        if source:
            query = query.filter(Order.source == source)
        if priority:
            query = query.filter(Order.priority == priority)
        
        return query.order_by(desc(Order.created_at)).offset(skip).limit(limit).all()
    


class OrderService:
    """订单业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.customer_repo = CustomerRepository(Customer, db)
        self.order_repo = OrderRepository(Order, db)
    
    # Customer相关方法
    def create_customer(self, customer_data: CustomerCreate) -> Customer:
        """创建客户"""
        # 检查手机号是否已存在
        existing_customer = None
        if customer_data.phone:
            existing_customer = self.customer_repo.get_by_phone(customer_data.phone)
        if existing_customer:
            raise ValueError("手机号已存在")
        
        # 检查邮箱是否已存在
        if customer_data.email:
            existing_email = self.customer_repo.get_by_email(customer_data.email)
            if existing_email:
                raise ValueError("邮箱已存在")
        
        customer_dict = customer_data.dict()
        return self.customer_repo.create(customer_dict)
    
    def get_customer(self, customer_id: int) -> Optional[Customer]:
        """获取客户详情"""
        return self.customer_repo.get(customer_id)
    
    def get_customer_by_phone(self, phone: str) -> Optional[Customer]:
        """根据手机号获取客户"""
        return self.customer_repo.get_by_phone(phone)
    
    def update_customer(self, customer_id: int, customer_data: CustomerUpdate) -> Optional[Customer]:
        """更新客户信息"""
        customer = self.customer_repo.get(customer_id)
        if not customer:
            return None
        
        # 检查手机号是否被其他客户使用
        if customer_data.phone and customer_data.phone != customer.phone:
            existing_customer = self.customer_repo.get_by_phone(customer_data.phone)
            if existing_customer and existing_customer.id != customer_id:
                raise ValueError("手机号已被其他客户使用")
        
        # 检查邮箱是否被其他客户使用
        if customer_data.email and customer_data.email != customer.email:
            existing_email = self.customer_repo.get_by_email(customer_data.email)
            if existing_email and existing_email.id != customer_id:
                raise ValueError("邮箱已被其他客户使用")
        
        update_data = customer_data.dict(exclude_unset=True)
        return self.customer_repo.update(customer, update_data)
    
    def delete_customer(self, customer_id: int) -> bool:
        """删除客户"""
        customer = self.customer_repo.get(customer_id)
        if not customer:
            return False
        
        # 检查是否有订单
        orders = self.order_repo.get_by_customer(customer_id, limit=1)
        if orders:
            raise ValueError("客户存在订单，无法删除")
        
        return self.customer_repo.delete(customer_id)
    
    def find_or_create_customer(
        self, 
        customer_info: Dict[str, Any], 
        user_id: Optional[str] = None
    ) -> Customer:
        """查找或创建客户"""
        name = customer_info.get("name")
        wechat_id = customer_info.get("wechat_id")
        qq_id = customer_info.get("qq_id")
        phone = customer_info.get("phone")
        
        # 如果wechat_id为空，将user_id设置为wechat
        if not wechat_id and user_id:
            wechat_id = user_id
        
        # 首先尝试根据多个标识符查找客户
        customer = self.customer_repo.find_customer_by_identifiers(
            name=name,
            wechat_id=wechat_id,
            qq_id=qq_id,
            phone=phone
        )
        
        if customer:
            api_logger.info(f"[find_or_create_customer] 找到现有客户: {customer.name} (ID: {customer.id})")
            return customer
        
        # 如果没有找到，创建新客户
        api_logger.info(f"[find_or_create_customer] 未找到客户，创建新客户: {name}")
        
        # 构建客户创建数据
        # 将空字符串转换为None，因为phone字段是可选的
        phone_value = phone if phone and phone.strip() else None
        customer_data = CustomerCreate(
            name=name or "未知客户",
            phone=phone_value,
            email=customer_info.get("email"),
            company=customer_info.get("company"),
            title=customer_info.get("title"),
            address=customer_info.get("address"),
            city=customer_info.get("city"),
            province=customer_info.get("province"),
            postal_code=customer_info.get("postal_code"),
            country=customer_info.get("country", "中国"),
            wechat_id=wechat_id,
            qq_id=qq_id,
            notes=customer_info.get("notes"),
            tags=customer_info.get("tags", []),
            status="active"
        )
        
        # 创建客户
        try:
            customer = self.create_customer(customer_data)
            api_logger.info(f"[find_or_create_customer] 新客户创建成功: {customer.name} (ID: {customer.id})")
            return customer
        except ValueError as e:
            # 如果创建失败（比如手机号重复），尝试再次查找
            if "手机号已存在" in str(e) and phone:
                customer = self.customer_repo.get_by_phone(phone)
                if customer:
                    api_logger.info(f"[find_or_create_customer] 通过手机号找到客户: {customer.name} (ID: {customer.id})")
                    return customer
            
            # 如果邮箱重复，尝试再次查找
            if "邮箱已存在" in str(e) and customer_info.get("email"):
                customer = self.customer_repo.get_by_email(customer_info.get("email"))
                if customer:
                    api_logger.info(f"[find_or_create_customer] 通过邮箱找到客户: {customer.name} (ID: {customer.id})")
                    return customer
            
            # 如果仍然失败，抛出异常
            api_logger.error(f"[find_or_create_customer] 客户创建失败: {str(e)}")
            raise e

    def search_customers(self, search_request: CustomerSearchRequest, page: int = 1, page_size: int = 20) -> Tuple[List[Customer], int]:
        """搜索客户"""
        skip = (page - 1) * page_size
        customers = self.customer_repo.search_customers(
            keyword=search_request.keyword,
            status=search_request.status,
            city=search_request.city,
            province=search_request.province,
            company=search_request.company,
            tags=search_request.tags,
            min_orders=search_request.min_orders,
            max_orders=search_request.max_orders,
            min_amount=search_request.min_amount,
            max_amount=search_request.max_amount,
            skip=skip,
            limit=page_size
        )
        
        # 获取总数
        total = self.customer_repo.db.query(Customer).count()
        
        return customers, total
    
    def get_customer_stats(self) -> CustomerStats:
        """获取客户统计信息"""
        return self.customer_repo.get_customer_stats()
    
    # Order相关方法
    def create_order(self, order_data: OrderCreate) -> Order:
        """创建订单"""
        # 验证客户是否存在
        customer = self.customer_repo.get(order_data.customer_id)
        if not customer:
            raise ValueError("客户不存在")
        
        # 生成订单号
        order_number = self._generate_order_number()
        
        # 创建订单
        order_dict = order_data.dict(exclude={'order_items'})
        order_dict['order_number'] = order_number
        order = Order(**order_dict)
        
        # 保存订单
        self.db.add(order)
        self.db.flush()  # 获取订单ID
        
        # 创建订单条目
        for item_data in order_data.order_items:
            item_dict = item_data.dict()
            item_dict['order_id'] = order.id
            # 确保 total_price 被正确计算
            if 'quantity' in item_dict and 'unit_price' in item_dict:
                item_dict['total_price'] = item_dict['quantity'] * item_dict['unit_price']
            item = OrderItem(**item_dict)
            self.db.add(item)
        
        # 更新客户统计信息
        self._update_customer_stats(order_data.customer_id)
        
        self.db.commit()
        return order
    
    def get_order(self, order_id: int) -> Optional[Order]:
        """获取订单详情（包含关联关系）"""
        return self.order_repo.get_with_relations(order_id)
    
    def get_order_by_number(self, order_number: str) -> Optional[Order]:
        """根据订单号获取订单（包含关联关系）"""
        return self.order_repo.get_by_order_number_with_relations(order_number)
    
    def update_order(self, order_id: int, order_data: OrderUpdate) -> Optional[Order]:
        """更新订单"""
        order = self.order_repo.get(order_id)
        if not order:
            return None
        
        update_data = order_data.dict(exclude_unset=True)
        
        # 如果更新了状态，记录时间
        if 'status' in update_data:
            if update_data['status'] == OrderStatus.SHIPPED and not order.shipped_date:
                update_data['shipped_date'] = utc_now()
            elif update_data['status'] == OrderStatus.DELIVERED and not order.delivered_date:
                update_data['delivered_date'] = utc_now()
        
        if 'payment_status' in update_data:
            if update_data['payment_status'] == PaymentStatus.PAID and not order.payment_date:
                update_data['payment_date'] = utc_now()
        
        order = self.order_repo.get(order_id)
        if not order:
            return None
        return self.order_repo.update(order, update_data)
    
    def delete_order(self, order_id: int) -> bool:
        """删除订单"""
        order = self.order_repo.get(order_id)
        if not order:
            return False
        
        # 只有待处理状态的订单才能删除
        # if order.status != OrderStatus.PENDING:
        #    raise ValueError("只有待处理状态的订单才能删除")
        
        return self.order_repo.delete(order_id)
    
    def search_orders(self, search_request: OrderSearchRequest, page: int = 1, page_size: int = 20) -> Tuple[List[Order], int]:
        """搜索订单（包含关联关系）"""
        skip = (page - 1) * page_size
        orders = self.order_repo.search_orders_with_relations(
            keyword=search_request.keyword,
            customer_id=search_request.customer_id,
            status=search_request.status,
            payment_status=search_request.payment_status,
            payment_method=search_request.payment_method,
            start_date=search_request.start_date,
            end_date=search_request.end_date,
            min_amount=search_request.min_amount,
            max_amount=search_request.max_amount,
            source=search_request.source,
            priority=search_request.priority,
            skip=skip,
            limit=page_size
        )
        
        # 获取总数
        total = self.order_repo.db.query(Order).count()
        
        return orders, total
    
    def get_order_stats(self) -> OrderStats:
        """获取订单统计信息"""
        # 获取订单统计
        total_orders = self.db.query(Order).count()
        pending_orders = self.db.query(Order).filter(Order.status == OrderStatus.PENDING).count()
        completed_orders = self.db.query(Order).filter(Order.status == OrderStatus.COMPLETED).count()
        cancelled_orders = self.db.query(Order).filter(Order.status == OrderStatus.CANCELLED).count()
        
        # 计算总金额
        total_amount = self.db.query(Order).with_entities(
            func.sum(Order.total_amount)
        ).scalar() or 0
        
        # 计算平均订单金额
        avg_order_amount = total_amount / total_orders if total_orders > 0 else 0
        
        # 今日 / 本月订单数（按 UTC 日历日与月首）
        now_utc = datetime.now(timezone.utc)
        today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)
        today_orders = self.db.query(Order).filter(
            Order.order_date >= today_start,
            Order.order_date < today_end,
        ).count()

        month_start = now_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_orders = self.db.query(Order).filter(
            Order.order_date >= month_start
        ).count()
        
        return OrderStats(
            total_orders=total_orders,
            pending_orders=pending_orders,
            completed_orders=completed_orders,
            cancelled_orders=cancelled_orders,
            total_amount=total_amount,
            avg_order_amount=avg_order_amount,
            today_orders=today_orders,
            month_orders=month_orders
        )

    def get_order_line_statistics(
        self,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        source: Optional[str] = None,
        customer_id: Optional[int] = None,
    ) -> OrderLineStatisticsResponse:
        """按订单时间等条件统计订单行（商品）数量与金额，并返回明细行。"""
        filters = []
        if start_date is not None:
            filters.append(Order.order_date >= start_date)
        if end_date is not None:
            filters.append(Order.order_date <= end_date)
        if source:
            filters.append(Order.source == source)
        if customer_id is not None:
            filters.append(Order.customer_id == customer_id)

        sum_query = (
            self.db.query(
                func.coalesce(func.sum(OrderItem.quantity), 0),
                func.coalesce(func.sum(OrderItem.total_price), 0),
            )
            .select_from(OrderItem)
            .join(Order, OrderItem.order_id == Order.id)
        )
        for f in filters:
            sum_query = sum_query.filter(f)
        agg = sum_query.first()
        total_qty = int(agg[0] or 0)
        raw_price = agg[1]
        if raw_price is None:
            total_price = Decimal("0")
        elif isinstance(raw_price, Decimal):
            total_price = raw_price
        else:
            total_price = Decimal(str(raw_price))

        detail_query = (
            self.db.query(OrderItem, Order, Customer)
            .join(Order, OrderItem.order_id == Order.id)
            .outerjoin(Customer, Order.customer_id == Customer.id)
        )
        for f in filters:
            detail_query = detail_query.filter(f)
        detail_query = detail_query.order_by(desc(Order.order_date), OrderItem.id)

        rows: List[OrderLineStatisticsRow] = []
        for item, order, customer in detail_query.all():
            rows.append(
                OrderLineStatisticsRow(
                    order_date=order.order_date,
                    customer_name=customer.name if customer else None,
                    source=order.source,
                    order_notes=order.notes,
                    product_name=item.product_name,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    product_notes=item.notes,
                )
            )

        return OrderLineStatisticsResponse(
            total_quantity=total_qty,
            total_price=total_price,
            rows=rows,
        )

    def list_distinct_order_sources(self) -> List[str]:
        """订单表中出现过的不重复来源（非空），按字母序。"""
        rows = (
            self.db.query(Order.source)
            .filter(Order.source.isnot(None))
            .filter(Order.source != "")
            .distinct()
            .order_by(asc(Order.source))
            .all()
        )
        return [r[0] for r in rows if r and str(r[0]).strip()]

    def get_customer_orders(self, customer_id: int, page: int = 1, page_size: int = 20) -> Tuple[List[Order], int]:
        """获取客户订单"""
        skip = (page - 1) * page_size
        orders = self.order_repo.get_by_customer(customer_id, skip, page_size)
        
        # 获取总数
        total = self.order_repo.db.query(Order).filter(Order.customer_id == customer_id).count()
        
        return orders, total
    
    def _generate_order_number(self) -> str:
        """生成订单号"""
        import time
        timestamp = int(time.time())
        return f"ORD{timestamp}"
    
    def _update_customer_stats(self, customer_id: int):
        """更新客户统计信息"""
        customer = self.customer_repo.get(customer_id)
        if not customer:
            return
        
        # 计算总订单数和总金额
        orders = self.order_repo.db.query(Order).filter(Order.customer_id == customer_id).all()
        total_orders = len(orders)
        total_amount = sum(order.total_amount for order in orders)
        
        # 获取最后订单日期
        last_order_date = None
        if orders:
            last_order_date = max(order.order_date for order in orders)
        
        # 更新客户统计
        customer = self.customer_repo.get(customer_id)
        if customer:
            self.customer_repo.update(customer, {
                'total_orders': total_orders,
                'total_amount': total_amount,
                'last_order_date': last_order_date
            })
    
    def get_or_create_default_customer(self) -> Customer:
        """获取或创建默认客户"""
        default_name = "__default_pdd_customer__"
        default_phone = "00000000000"  # 默认电话号码
        customer = self.customer_repo.db.query(Customer).filter(Customer.name == default_name).first()
        
        if not customer:
            # 创建默认客户
            customer_data = CustomerCreate(
                name=default_name,
                phone=default_phone,
                email=None,
                status="active"
            )
            customer = self.create_customer(customer_data)
            api_logger.info(f"创建默认客户: {default_name}")
        
        return customer
    
    def import_pdd_orders(self, csv_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        导入拼多多订单
        
        Args:
            csv_data: CSV解析后的数据列表
            
        Returns:
            Dict[str, Any]: 导入结果统计
        """
        from decimal import Decimal, InvalidOperation
        from datetime import datetime
        
        # 获取或创建默认客户
        default_customer = self.get_or_create_default_customer()
        
        # 统计信息
        total = len(csv_data)
        success = 0
        failed = 0
        skipped = 0
        errors = []
        
        # 字段映射
        field_mapping = {
            '订单号': 'order_number',
            '订单状态': 'status',
            '商家实收金额(元)': 'total_amount',
            '商品规格': 'product_spec',
            '商品数量(件)': 'quantity',
            '商品总价(元)': 'product_total_price',
            '商家备注': 'notes',
            '订单成交时间': 'order_time'
        }
        
        # 处理每一行数据
        for idx, row in enumerate(csv_data, start=2):  # 从第2行开始（第1行是表头）
            try:
                # 只处理"待发货"状态的订单
                order_status = (row.get('订单状态') or '').strip()
                if order_status != '待发货':
                    skipped += 1
                    continue
                
                # 获取订单号
                order_number = (row.get('订单号') or '').strip()
                if not order_number:
                    failed += 1
                    errors.append(f"第{idx}行: 订单号为空")
                    continue
                
                # 检查订单号是否已存在
                existing_order = self.order_repo.get_by_order_number(order_number)
                if existing_order:
                    skipped += 1
                    errors.append(f"第{idx}行: 订单号 {order_number} 已存在，跳过")
                    continue
                
                # 解析商家实收金额
                try:
                    total_amount_str = str(row.get('商家实收金额(元)') or '0').strip().replace('\t', '').replace(' ', '')
                    total_amount = Decimal(total_amount_str)
                except (ValueError, InvalidOperation) as e:
                    failed += 1
                    errors.append(f"第{idx}行: 商家实收金额格式错误: {row.get('商家实收金额(元)') or ''}")
                    continue
                
                # 解析商品数量
                try:
                    quantity_str = str(row.get('商品数量(件)') or '1').strip().replace('\t', '').replace(' ', '')
                    quantity = int(float(quantity_str))  # 先转float再转int，处理可能的"1.0"格式
                except (ValueError, TypeError):
                    quantity = 1
                
                # 解析商品总价
                try:
                    product_total_price_str = str(row.get('商品总价(元)') or '0').strip().replace('\t', '').replace(' ', '')
                    product_total_price = Decimal(product_total_price_str)
                except (ValueError, InvalidOperation):
                    # 如果商品总价解析失败，使用商家实收金额
                    product_total_price = total_amount
                
                # 计算单价
                if quantity > 0:
                    unit_price = product_total_price / quantity
                else:
                    unit_price = product_total_price
                
                # 获取商品规格（作为product_name）
                product_name = (row.get('商品规格') or '').strip()
                if not product_name:
                    product_name = (row.get('商品') or '').strip()  # 如果没有商品规格，尝试使用商品字段
                if not product_name:
                    product_name = f"拼多多订单商品-{order_number}"
                
                # 获取充值号码（映射到OrderItem的notes）
                recharge_number = (row.get('充值号码') or '').strip()
                
                # 获取商家备注
                notes = (row.get('商家备注') or '').strip()
                
                # 解析订单成交时间（拼多多表多为北京时间墙上时间，按 UTC 存储时视为 UTC 数值）
                order_date = utc_now()
                order_time_str = (row.get('订单成交时间') or '').strip()
                if order_time_str:
                    try:
                        # 尝试解析时间格式: 2025-11-27 21:44:13
                        order_date = datetime.strptime(
                            order_time_str, "%Y-%m-%d %H:%M:%S"
                        ).replace(tzinfo=timezone.utc)
                    except ValueError:
                        try:
                            # 尝试其他格式
                            order_date = datetime.strptime(
                                order_time_str, "%Y-%m-%d"
                            ).replace(tzinfo=timezone.utc)
                        except ValueError:
                            pass  # 使用默认时间
                
                # 创建订单项
                order_item = OrderItemCreate(
                    product_name=product_name,
                    quantity=quantity,
                    unit_price=unit_price,
                    total_price=product_total_price,
                    notes=recharge_number if recharge_number else None  # 将充值号码映射到OrderItem的notes
                )
                
                # 创建订单
                order_data = OrderCreate(
                    customer_id=default_customer.id,
                    status=OrderStatus.PENDING,  # "待发货"映射为"pending"
                    payment_status=PaymentStatus.PAID,  # 拼多多订单通常已支付
                    subtotal=product_total_price,
                    tax_amount=Decimal('0'),
                    discount_amount=Decimal('0'),
                    shipping_cost=Decimal('0'),
                    total_amount=total_amount,
                    paid_amount=total_amount,
                    notes=notes,
                    source="pdd_import",
                    order_items=[order_item]
                )
                
                # 使用指定的订单号，而不是自动生成
                order_dict = order_data.dict(exclude={'order_items'})
                order_dict['order_number'] = order_number
                order_dict['order_date'] = order_date
                order = Order(**order_dict)
                
                # 保存订单
                self.db.add(order)
                self.db.flush()  # 获取订单ID
                
                # 创建订单条目
                item_dict = order_item.dict()
                item_dict['order_id'] = order.id
                item_dict['total_price'] = product_total_price
                item = OrderItem(**item_dict)
                self.db.add(item)
                
                # 提交事务
                self.db.commit()
                
                success += 1
                api_logger.info(f"成功导入订单: {order_number}")
                
            except Exception as e:
                self.db.rollback()
                failed += 1
                error_msg = f"第{idx}行: {str(e)}"
                errors.append(error_msg)
                api_logger.error(f"导入订单失败 {error_msg}")
        
        # 更新默认客户统计信息
        self._update_customer_stats(default_customer.id)
        
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "skipped": skipped,
            "errors": errors[:50]  # 最多返回50个错误
        }
    
    def export_customers_to_excel(self) -> bytes:
        """导出客户数据到Excel文件"""
        try:
            import io
            import json
            from utils.excel_handler import ExcelHandler
            
            # 获取所有客户数据
            customers = self.customer_repo.db.query(Customer).order_by(desc(Customer.created_at)).all()
            
            # 准备导出数据
            export_data = []
            for customer in customers:
                # 处理标签字段
                tags_str = ','.join(customer.tags) if customer.tags else ''
                
                export_data.append({
                    '客户ID': customer.id,
                    '客户姓名': self._safe_str(customer.name),
                    '手机号': self._safe_str(customer.phone) if customer.phone else '',
                    '邮箱': self._safe_str(customer.email) if customer.email else '',
                    '公司': self._safe_str(customer.company) if customer.company else '',
                    '职位': self._safe_str(customer.title) if customer.title else '',
                    '详细地址': self._safe_str(customer.address) if customer.address else '',
                    '城市': self._safe_str(customer.city) if customer.city else '',
                    '省份': self._safe_str(customer.province) if customer.province else '',
                    '邮政编码': self._safe_str(customer.postal_code) if customer.postal_code else '',
                    '国家': self._safe_str(customer.country) if customer.country else '中国',
                    '微信号': self._safe_str(customer.wechat_id) if customer.wechat_id else '',
                    'QQ号': self._safe_str(customer.qq_id) if customer.qq_id else '',
                    '备注': self._safe_str(customer.notes) if customer.notes else '',
                    '标签': self._safe_str(tags_str),
                    '状态': self._safe_str(customer.status) if customer.status else 'active',
                    '总订单数': customer.total_orders or 0,
                    '总消费金额': float(customer.total_amount) if customer.total_amount else 0.0,
                    '最后订单日期': customer.last_order_date.strftime('%Y-%m-%d %H:%M:%S') if customer.last_order_date else '',
                    '创建时间': customer.created_at.strftime('%Y-%m-%d %H:%M:%S') if customer.created_at else '',
                    '更新时间': customer.updated_at.strftime('%Y-%m-%d %H:%M:%S') if customer.updated_at else ''
                })
            
            # 创建Excel文件
            excel_handler = ExcelHandler()
            excel_data = excel_handler.create_excel_file(export_data, "客户数据导出.xlsx")
            
            api_logger.info(f"成功导出 {len(export_data)} 个客户数据")
            return excel_data
            
        except Exception as e:
            api_logger.error(f"导出客户数据失败: {e}")
            raise
    
    def import_customers_from_excel(self, excel_data: bytes, overwrite: bool = False, skip_errors: bool = True) -> Dict[str, Any]:
        """从Excel文件导入客户数据"""
        try:
            import io
            import pandas as pd
            
            # 读取Excel文件
            df = pd.read_excel(io.BytesIO(excel_data), engine='openpyxl')
            
            # 清理列名
            df.columns = df.columns.str.strip()
            
            # 转换为字典列表
            data = df.to_dict('records')
            
            # 清理数据，处理NaN值
            cleaned_data = []
            for row in data:
                cleaned_row = {}
                for key, value in row.items():
                    if pd.isna(value):
                        cleaned_row[key] = None
                    else:
                        cleaned_row[key] = value
                cleaned_data.append(cleaned_row)
            
            # 列名映射
            column_mapping = {
                '客户ID': 'id',
                '客户姓名': 'name',
                '手机号': 'phone',
                '邮箱': 'email',
                '公司': 'company',
                '职位': 'title',
                '详细地址': 'address',
                '城市': 'city',
                '省份': 'province',
                '邮政编码': 'postal_code',
                '国家': 'country',
                '微信号': 'wechat_id',
                'QQ号': 'qq_id',
                '备注': 'notes',
                '标签': 'tags',
                '状态': 'status'
            }
            
            # 映射列名
            mapped_data = []
            for row in cleaned_data:
                mapped_row = {}
                for excel_col, standard_field in column_mapping.items():
                    if excel_col in row and row[excel_col] is not None:
                        mapped_row[standard_field] = row[excel_col]
                mapped_data.append(mapped_row)
            
            # 处理导入数据
            success_count = 0
            failed_count = 0
            skipped_count = 0
            updated_count = 0
            errors = []
            created_ids = []
            updated_ids = []
            
            for i, row_data in enumerate(mapped_data, 1):
                try:
                    # 验证必填字段
                    name = row_data.get('name')
                    
                    if not name:
                        errors.append(f"第{i}行: 客户姓名不能为空")
                        if skip_errors:
                            skipped_count += 1
                            continue
                        else:
                            failed_count += 1
                            continue
                    
                    # 处理字符串字段
                    string_fields = ['name', 'phone', 'email', 'company', 'title', 'address', 
                                   'city', 'province', 'postal_code', 'country', 'wechat_id', 
                                   'qq_id', 'notes', 'status']
                    for field in string_fields:
                        if field in row_data and row_data[field] is not None:
                            row_data[field] = str(row_data[field]).strip()
                            if row_data[field] == '':
                                row_data[field] = None
                    
                    # 处理标签字段
                    if 'tags' in row_data and row_data['tags']:
                        if isinstance(row_data['tags'], str):
                            row_data['tags'] = [tag.strip() for tag in row_data['tags'].split(',') if tag.strip()]
                        else:
                            row_data['tags'] = []
                    else:
                        row_data['tags'] = []
                    
                    # 设置默认值
                    row_data.setdefault('country', '中国')
                    row_data.setdefault('status', 'active')
                    
                    # 检查客户是否已存在（优先通过手机号、邮箱、微信号查找）
                    existing_customer = None
                    customer_id = row_data.get('id')
                    
                    if customer_id:
                        existing_customer = self.customer_repo.get(customer_id)
                    
                    if not existing_customer and row_data.get('phone'):
                        existing_customer = self.customer_repo.get_by_phone(row_data['phone'])
                    
                    if not existing_customer and row_data.get('email'):
                        existing_customer = self.customer_repo.get_by_email(row_data['email'])
                    
                    if not existing_customer and row_data.get('wechat_id'):
                        existing_customer = self.customer_repo.get_by_wechat_id(row_data['wechat_id'])
                    
                    if existing_customer:
                        if overwrite:
                            # 更新现有客户
                            update_data = CustomerUpdate(**{k: v for k, v in row_data.items() if k != 'id' and v is not None})
                            updated_customer = self.update_customer(existing_customer.id, update_data)
                            if updated_customer:
                                updated_ids.append(updated_customer.id)
                                updated_count += 1
                                success_count += 1
                            else:
                                errors.append(f"第{i}行: 更新客户失败")
                                failed_count += 1
                        else:
                            skipped_count += 1
                            errors.append(f"第{i}行: 客户已存在（手机号: {existing_customer.phone or 'N/A'}），跳过")
                    else:
                        # 创建新客户
                        customer_data = CustomerCreate(**{k: v for k, v in row_data.items() if k != 'id' and v is not None})
                        try:
                            new_customer = self.create_customer(customer_data)
                            created_ids.append(new_customer.id)
                            success_count += 1
                        except ValueError as e:
                            errors.append(f"第{i}行: {str(e)}")
                            if skip_errors:
                                skipped_count += 1
                            else:
                                failed_count += 1
                
                except Exception as e:
                    error_msg = f"第{i}行: {str(e)}"
                    errors.append(error_msg)
                    api_logger.error(f"导入客户失败 {error_msg}")
                    if skip_errors:
                        skipped_count += 1
                    else:
                        failed_count += 1
            
            api_logger.info(f"客户导入完成：成功 {success_count} 个，更新 {updated_count} 个，失败 {failed_count} 个，跳过 {skipped_count} 个")
            
            return {
                "total": len(mapped_data),
                "success": success_count,
                "updated": updated_count,
                "failed": failed_count,
                "skipped": skipped_count,
                "errors": errors[:50],  # 最多返回50个错误
                "created_ids": created_ids,
                "updated_ids": updated_ids
            }
            
        except Exception as e:
            api_logger.error(f"导入客户数据失败: {e}")
            raise
    
    def _safe_str(self, value) -> str:
        """安全地转换值为字符串，处理编码问题"""
        if value is None:
            return ''
        try:
            return str(value)
        except UnicodeEncodeError:
            return str(value).encode('utf-8', errors='ignore').decode('utf-8')
        except Exception:
            return ''