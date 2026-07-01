"""
商品业务服务
"""
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func, desc, asc
from decimal import Decimal

from models.product import Product, ProductCategory
from schemas.product import (
    ProductCreate, ProductUpdate, ProductSearchRequest, ProductSearchResponse,
    ProductRecommendRequest, ProductRecommendResponse,
    ProductCategoryCreate, ProductCategoryUpdate,
    ProductInventoryUpdate, ProductPriceUpdate,
    ProductImportRequest, ProductBatchUpdate
)
from database.repository import BaseRepository
from utils.product_search import product_search_engine, product_recommendation_engine
from config.logging import api_logger


class ProductRepository(BaseRepository[Product]):
    """商品数据访问层"""
    
    def get_by_sku(self, sku: str) -> Optional[Product]:
        """根据SKU获取商品"""
        return self.db.query(Product).filter(Product.sku == sku).first()
    
    def get_by_barcode(self, barcode: str) -> Optional[Product]:
        """根据条形码获取商品"""
        return self.db.query(Product).filter(Product.barcode == barcode).first()
    
    def get_by_category(self, category: str, skip: int = 0, limit: int = 100) -> List[Product]:
        """根据分类获取商品"""
        return self.db.query(Product).filter(
            and_(Product.category == category, Product.status == "active")
        ).offset(skip).limit(limit).all()
    
    def get_by_brand(self, brand: str, skip: int = 0, limit: int = 100) -> List[Product]:
        """根据品牌获取商品"""
        return self.db.query(Product).filter(
            and_(Product.brand == brand, Product.status == "active")
        ).offset(skip).limit(limit).all()
    
    def get_by_price_range(
        self, 
        min_price: Optional[Decimal] = None,
        max_price: Optional[Decimal] = None,
        skip: int = 0,
        limit: int = 100
    ) -> List[Product]:
        """根据价格范围获取商品"""
        query = self.db.query(Product).filter(Product.status == "active")
        
        if min_price is not None:
            query = query.filter(Product.price >= min_price)
        if max_price is not None:
            query = query.filter(Product.price <= max_price)
        
        return query.offset(skip).limit(limit).all()
    
    def search_products(
        self,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        brand: Optional[str] = None,
        min_price: Optional[Decimal] = None,
        max_price: Optional[Decimal] = None,
        tags: Optional[List[str]] = None,
        status: Optional[str] = None,
        in_stock_only: bool = False,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        skip: int = 0,
        limit: int = 100
    ) -> List[Product]:
        """搜索商品"""
        query = self.db.query(Product)
        
        # 状态过滤
        if status:
            query = query.filter(Product.status == status)
        else:
            query = query.filter(Product.status == "active")
        
        # 关键词搜索
        if keyword:
            search_conditions = [
                Product.name.ilike(f"%{keyword}%"),
                Product.description.ilike(f"%{keyword}%"),
                Product.sku.ilike(f"%{keyword}%"),
                Product.barcode.ilike(f"%{keyword}%")
            ]
            query = query.filter(or_(*search_conditions))
        
        # 分类过滤
        if category:
            query = query.filter(Product.category == category)
        
        # 品牌过滤
        if brand:
            query = query.filter(Product.brand == brand)
        
        # 价格范围过滤
        if min_price is not None:
            query = query.filter(Product.price >= min_price)
        if max_price is not None:
            query = query.filter(Product.price <= max_price)
        
        # 库存过滤
        if in_stock_only:
            query = query.filter(Product.stock_quantity > 0)
        
        # 标签过滤（如果数据库支持JSON查询）
        # 这里简化处理，实际实现需要根据数据库类型调整
        
        # 排序
        if sort_order == "desc":
            if hasattr(Product, sort_by):
                query = query.order_by(desc(getattr(Product, sort_by)))
        else:
            if hasattr(Product, sort_by):
                query = query.order_by(asc(getattr(Product, sort_by)))
        
        return query.offset(skip).limit(limit).all()
    
    def get_popular_products(self, limit: int = 20) -> List[Product]:
        """获取热门商品"""
        return self.db.query(Product).filter(
            Product.status == "active"
        ).order_by(
            desc(Product.view_count + Product.sales_count * 2)
        ).limit(limit).all()
    
    def get_low_stock_products(self, threshold: int = 10) -> List[Product]:
        """获取低库存商品"""
        return self.db.query(Product).filter(
            and_(
                Product.status == "active",
                Product.stock_quantity <= threshold,
                Product.stock_quantity > 0
            )
        ).all()
    
    def get_categories_stats(self) -> List[Dict[str, Any]]:
        """获取分类统计"""
        result = self.db.query(
            Product.category,
            func.count(Product.id).label('count'),
            func.avg(Product.price).label('avg_price'),
            func.sum(Product.stock_quantity).label('total_stock'),
            func.sum(Product.view_count).label('total_views')
        ).filter(
            Product.status == "active"
        ).group_by(Product.category).all()
        
        stats = []
        for row in result:
            stats.append({
                "category": row.category or "未分类",
                "count": row.count,
                "avg_price": float(row.avg_price or 0),
                "total_stock": row.total_stock or 0,
                "total_views": row.total_views or 0
            })
        
        return stats
    
    def get_brands_stats(self) -> List[Dict[str, Any]]:
        """获取品牌统计"""
        result = self.db.query(
            Product.brand,
            func.count(Product.id).label('count'),
            func.avg(Product.price).label('avg_price'),
            func.sum(Product.sales_count).label('total_sales')
        ).filter(
            Product.status == "active"
        ).group_by(Product.brand).all()
        
        stats = []
        for row in result:
            stats.append({
                "brand": row.brand or "未知品牌",
                "count": row.count,
                "avg_price": float(row.avg_price or 0),
                "total_sales": row.total_sales or 0
            })
        
        return stats
    
    def increment_view_count(self, product_id: int) -> bool:
        """增加浏览次数"""
        try:
            self.db.query(Product).filter(Product.id == product_id).update({
                Product.view_count: Product.view_count + 1
            })
            self.db.commit()
            return True
        except Exception as e:
            api_logger.error(f"增加商品浏览次数失败: {e}")
            self.db.rollback()
            return False
    
    def update_inventory(
        self,
        product_id: int,
        quantity: int,
        operation: str = "set"
    ) -> bool:
        """更新库存"""
        try:
            product = self.get(product_id)
            if not product:
                return False
            
            if operation == "set":
                product.stock_quantity = quantity
            elif operation == "add":
                product.stock_quantity += quantity
            elif operation == "subtract":
                product.stock_quantity = max(0, product.stock_quantity - quantity)
            
            self.db.commit()
            return True
        except Exception as e:
            api_logger.error(f"更新商品库存失败: {e}")
            self.db.rollback()
            return False


class ProductCategoryRepository(BaseRepository[ProductCategory]):
    """商品分类数据访问层"""
    
    def get_by_name(self, name: str) -> Optional[ProductCategory]:
        """根据名称获取分类"""
        return self.db.query(ProductCategory).filter(ProductCategory.name == name).first()
    
    def get_root_categories(self) -> List[ProductCategory]:
        """获取根分类"""
        return self.db.query(ProductCategory).filter(
            and_(
                ProductCategory.parent_id.is_(None),
                ProductCategory.status == "active"
            )
        ).order_by(ProductCategory.sort_order, ProductCategory.name).all()
    
    def get_children_categories(self, parent_id: int) -> List[ProductCategory]:
        """获取子分类"""
        return self.db.query(ProductCategory).filter(
            and_(
                ProductCategory.parent_id == parent_id,
                ProductCategory.status == "active"
            )
        ).order_by(ProductCategory.sort_order, ProductCategory.name).all()
    
    def get_category_tree(self) -> List[Dict[str, Any]]:
        """获取分类树"""
        def build_tree(parent_id: Optional[int] = None) -> List[Dict[str, Any]]:
            if parent_id is None:
                categories = self.get_root_categories()
            else:
                categories = self.get_children_categories(parent_id)
            
            tree = []
            for category in categories:
                node = {
                    "id": category.id,
                    "name": category.name,
                    "description": category.description,
                    "icon": category.icon,
                    "level": category.level,
                    "children": build_tree(category.id)
                }
                tree.append(node)
            
            return tree
        
        return build_tree()


class ProductService:
    """商品业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.product_repo = ProductRepository(Product, db)
        self.category_repo = ProductCategoryRepository(ProductCategory, db)
    
    def create_product(self, product_data: ProductCreate) -> Product:
        """创建商品"""
        # 检查SKU是否重复
        if product_data.sku and self.product_repo.get_by_sku(product_data.sku):
            raise ValueError(f"SKU已存在: {product_data.sku}")
        
        # 检查条形码是否重复
        if product_data.barcode and self.product_repo.get_by_barcode(product_data.barcode):
            raise ValueError(f"条形码已存在: {product_data.barcode}")
        
        product_dict = product_data.dict()
        product = self.product_repo.create(product_dict)
        
        api_logger.info(f"创建商品: {product.name}")
        return product
    
    def get_product(self, product_id: int, increment_view: bool = False) -> Optional[Product]:
        """获取商品详情"""
        product = self.product_repo.get(product_id)
        
        # 增加浏览次数
        if product and increment_view:
            self.product_repo.increment_view_count(product_id)
        
        return product
    
    def update_product(self, product_id: int, product_data: ProductUpdate) -> Optional[Product]:
        """更新商品"""
        product = self.product_repo.get(product_id)
        if not product:
            return None
        
        # 检查SKU冲突
        if (product_data.sku and product_data.sku != product.sku and
            self.product_repo.get_by_sku(product_data.sku)):
            raise ValueError(f"SKU已存在: {product_data.sku}")
        
        # 检查条形码冲突
        if (product_data.barcode and product_data.barcode != product.barcode and
            self.product_repo.get_by_barcode(product_data.barcode)):
            raise ValueError(f"条形码已存在: {product_data.barcode}")
        
        update_data = product_data.dict(exclude_unset=True)
        updated_product = self.product_repo.update(product, update_data)
        
        api_logger.info(f"更新商品: {updated_product.id}")
        return updated_product
    
    def delete_product(self, product_id: int) -> bool:
        """删除商品(硬删除)"""
        api_logger.info(f"开始硬删除商品 - ID: {product_id}")
        
        # 获取商品记录
        product = self.product_repo.get(product_id)
        if not product:
            api_logger.warning(f"商品不存在 - ID: {product_id}")
            return False
        
        api_logger.info(f"找到商品记录 - ID: {product_id}, 商品名称: {product.name}")
        
        try:
            # 硬删除 - 直接从数据库中删除记录
            self.db.delete(product)
            self.db.commit()
            api_logger.info(f"商品硬删除成功 - ID: {product_id}")
            
            return True
                
        except Exception as e:
            api_logger.error(f"删除商品时数据库操作失败 - ID: {product_id}, 错误: {e}", exc_info=True)
            self.db.rollback()
            return False
    
    def get_products(
        self,
        skip: int = 0,
        limit: int = 100,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        brand: Optional[str] = None,
        min_price: Optional[Decimal] = None,
        max_price: Optional[Decimal] = None,
        status: Optional[str] = None,
        in_stock_only: bool = False,
        sort_by: str = "created_at",
        sort_order: str = "desc"
    ) -> Tuple[List[Product], int]:
        """获取商品列表"""
        products = self.product_repo.search_products(
            keyword=keyword,
            category=category,
            brand=brand,
            min_price=min_price,
            max_price=max_price,
            status=status,
            in_stock_only=in_stock_only,
            sort_by=sort_by,
            sort_order=sort_order,
            skip=skip,
            limit=limit
        )
        
        # 计算总数(简化实现)
        filters = {}
        if status:
            filters["status"] = status
        if category:
            filters["category"] = category
        if brand:
            filters["brand"] = brand
        
        total = self.product_repo.count(filters=filters)
        
        return products, total
    
    def search_products(self, search_request: ProductSearchRequest) -> ProductSearchResponse:
        """搜索商品"""
        # 获取所有活跃商品用于搜索
        all_products = self.product_repo.get_multi(
            skip=0,
            limit=10000,
            filters={"status": "active"}
        )
        
        # 转换为搜索引擎需要的格式
        product_data = []
        for product in all_products:
            product_dict = {
                "id": product.id,
                "name": product.name,
                "description": product.description or "",
                "category": product.category,
                "brand": product.brand,
                "price": float(product.price),
                "tags": product.tags or [],
                "sku": product.sku,
                "barcode": product.barcode,
                "stock_quantity": product.stock_quantity,
                "status": product.status,
                "specifications": product.specifications or {}
            }
            product_data.append(product_dict)
        
        # 构建过滤器
        filters = {}
        if search_request.category:
            filters["category"] = search_request.category
        if search_request.brand:
            filters["brand"] = search_request.brand
        if search_request.min_price:
            filters["min_price"] = search_request.min_price
        if search_request.max_price:
            filters["max_price"] = search_request.max_price
        if search_request.tags:
            filters["tags"] = search_request.tags
        if search_request.status:
            filters["status"] = search_request.status.value
        filters["in_stock_only"] = search_request.in_stock_only
        
        # 执行搜索
        if search_request.query:
            search_results = product_search_engine.search_products(
                products=product_data,
                query=search_request.query,
                filters=filters,
                limit=search_request.limit
            )
            
            # 获取匹配的商品
            matched_product_ids = [result.product_id for result in search_results]
            matched_products = [p for p in all_products if p.id in matched_product_ids]
            
            # 按搜索结果顺序排序
            sorted_products = []
            for result in search_results:
                product = next(p for p in matched_products if p.id == result.product_id)
                sorted_products.append(product)
        else:
            # 无搜索词时按过滤条件返回
            sorted_products = self.product_repo.search_products(
                category=search_request.category,
                brand=search_request.brand,
                min_price=search_request.min_price,
                max_price=search_request.max_price,
                status=search_request.status.value if search_request.status else None,
                in_stock_only=search_request.in_stock_only,
                sort_by=search_request.sort_by,
                sort_order=search_request.sort_order,
                limit=search_request.limit
            )
        
        # 收集相关分类和品牌
        categories = list(set(p.category for p in sorted_products if p.category))
        brands = list(set(p.brand for p in sorted_products if p.brand))
        
        # 计算价格范围
        prices = [float(p.price) for p in sorted_products]
        price_range = {
            "min": min(prices) if prices else 0,
            "max": max(prices) if prices else 0
        }
        
        return ProductSearchResponse(
            query=search_request.query,
            products=sorted_products,
            total_count=len(sorted_products),
            categories=categories,
            brands=brands,
            price_range=price_range
        )
    
    def recommend_products(self, recommend_request: ProductRecommendRequest) -> ProductRecommendResponse:
        """推荐商品"""
        # 获取所有活跃商品
        all_products = self.product_repo.get_multi(
            skip=0,
            limit=10000,
            filters={"status": "active"}
        )
        
        # 转换为推荐引擎需要的格式
        product_data = []
        for product in all_products:
            product_dict = {
                "id": product.id,
                "name": product.name,
                "description": product.description or "",
                "category": product.category,
                "brand": product.brand,
                "price": float(product.price),
                "tags": product.tags or [],
                "view_count": product.view_count,
                "sales_count": product.sales_count,
                "rating": float(product.rating) if product.rating else 0
            }
            product_data.append(product_dict)
        
        # 执行推荐
        recommendations = product_recommendation_engine.recommend_products(
            products=product_data,
            strategy=recommend_request.strategy,
            base_product_id=recommend_request.product_id,
            user_preferences=recommend_request.user_preferences,
            limit=recommend_request.limit,
            exclude_ids=recommend_request.exclude_ids
        )
        
        # 获取推荐的商品详情
        recommended_product_ids = [rec.product_id for rec in recommendations]
        recommended_products = [p for p in all_products if p.id in recommended_product_ids]
        
        # 按推荐顺序排序
        sorted_products = []
        for rec in recommendations:
            product = next(p for p in recommended_products if p.id == rec.product_id)
            sorted_products.append(product)
        
        # 计算平均置信度
        avg_confidence = sum(rec.score for rec in recommendations) / len(recommendations) if recommendations else 0
        
        return ProductRecommendResponse(
            recommendations=sorted_products,
            strategy=recommend_request.strategy,
            confidence=min(1.0, avg_confidence)
        )
    
    def update_inventory(self, product_id: int, inventory_update: ProductInventoryUpdate) -> bool:
        """更新库存"""
        success = self.product_repo.update_inventory(
            product_id=product_id,
            quantity=inventory_update.stock_quantity,
            operation=inventory_update.operation
        )
        
        if success:
            api_logger.info(f"更新商品 {product_id} 库存: {inventory_update.operation} {inventory_update.stock_quantity}")
        
        return success
    
    def update_price(self, product_id: int, price_update: ProductPriceUpdate) -> bool:
        """更新价格"""
        product = self.product_repo.get(product_id)
        if not product:
            return False
        
        try:
            product.price = price_update.price
            if price_update.original_price:
                product.original_price = price_update.original_price
            
            self.db.commit()
            api_logger.info(f"更新商品 {product_id} 价格: {price_update.price}")
            return True
        except Exception as e:
            api_logger.error(f"更新商品价格失败: {e}")
            self.db.rollback()
            return False
    
    def batch_update_products(self, batch_update: ProductBatchUpdate) -> Dict[str, Any]:
        """批量更新商品"""
        total = len(batch_update.product_ids)
        success = 0
        failed = 0
        errors = []
        
        for product_id in batch_update.product_ids:
            try:
                updated_product = self.update_product(product_id, batch_update.updates)
                if updated_product:
                    success += 1
                else:
                    failed += 1
                    errors.append(f"商品不存在: {product_id}")
            except Exception as e:
                failed += 1
                errors.append(f"更新商品 {product_id} 失败: {str(e)}")
        
        api_logger.info(f"批量更新商品完成: {success}/{total}")
        
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "errors": errors
        }
    
    def import_products(self, import_request: ProductImportRequest) -> Dict[str, Any]:
        """导入商品"""
        total = len(import_request.products)
        success = 0
        failed = 0
        updated = 0
        errors = []
        imported_ids = []
        
        for product_data in import_request.products:
            try:
                # 检查是否存在相同SKU或名称的商品
                existing = None
                if product_data.sku:
                    existing = self.product_repo.get_by_sku(product_data.sku)
                
                if not existing:
                    # 检查相同名称
                    existing_products = self.product_repo.search_products(
                        keyword=product_data.name,
                        limit=1
                    )
                    if existing_products:
                        for p in existing_products:
                            if p.name.lower() == product_data.name.lower():
                                existing = p
                                break
                
                if existing and not import_request.overwrite:
                    errors.append(f"商品已存在: {product_data.name}")
                    failed += 1
                    continue
                
                if existing and import_request.overwrite:
                    # 更新现有商品
                    update_data = ProductUpdate(**product_data.dict())
                    updated_product = self.update_product(existing.id, update_data)
                    if updated_product:
                        imported_ids.append(updated_product.id)
                        updated += 1
                    else:
                        failed += 1
                        errors.append(f"更新商品失败: {product_data.name}")
                else:
                    # 创建新商品
                    new_product = self.create_product(product_data)
                    imported_ids.append(new_product.id)
                    success += 1
                
            except Exception as e:
                errors.append(f"处理商品 '{product_data.name}' 失败: {str(e)}")
                failed += 1
        
        api_logger.info(f"批量导入商品完成: 新增{success}, 更新{updated}, 失败{failed}")
        
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "updated": updated,
            "errors": errors,
            "imported_ids": imported_ids
        }
    
    def get_product_stats(self) -> Dict[str, Any]:
        """获取商品统计"""
        total_products = self.product_repo.count(filters={"status": "active"})
        active_products = self.product_repo.count(filters={"status": "active"})
        
        # 获取所有商品计算统计
        all_products = self.product_repo.get_multi(
            skip=0,
            limit=10000,
            filters={"status": "active"}
        )
        
        if not all_products:
            return {
                "total_products": 0,
                "active_products": 0,
                "categories_count": 0,
                "brands_count": 0,
                "avg_price": 0,
                "total_inventory_value": 0,
                "low_stock_products": 0,
                "top_categories": [],
                "top_brands": [],
                "price_distribution": {}
            }
        
        # 计算统计数据
        categories = set(p.category for p in all_products if p.category)
        brands = set(p.brand for p in all_products if p.brand)
        prices = [float(p.price) for p in all_products]
        avg_price = sum(prices) / len(prices) if prices else 0
        
        # 计算库存总价值
        total_inventory_value = sum(
            float(p.price) * p.stock_quantity for p in all_products
        )
        
        # 低库存商品数量
        low_stock_products = len([p for p in all_products if p.stock_quantity <= 10])
        
        # 分类统计
        category_stats = self.product_repo.get_categories_stats()
        top_categories = sorted(category_stats, key=lambda x: x["count"], reverse=True)[:10]
        
        # 品牌统计
        brand_stats = self.product_repo.get_brands_stats()
        top_brands = sorted(brand_stats, key=lambda x: x["count"], reverse=True)[:10]
        
        # 价格分布
        price_ranges = [
            ("0-100", 0, 100),
            ("100-500", 100, 500),
            ("500-1000", 500, 1000),
            ("1000-5000", 1000, 5000),
            ("5000+", 5000, float('inf'))
        ]
        
        price_distribution = {}
        for range_name, min_price, max_price in price_ranges:
            count = len([
                p for p in all_products 
                if min_price <= float(p.price) < max_price
            ])
            price_distribution[range_name] = count
        
        return {
            "total_products": total_products,
            "active_products": active_products,
            "categories_count": len(categories),
            "brands_count": len(brands),
            "avg_price": avg_price,
            "total_inventory_value": total_inventory_value,
            "low_stock_products": low_stock_products,
            "top_categories": top_categories,
            "top_brands": top_brands,
            "price_distribution": price_distribution
        }
    
    def get_popular_products(self, limit: int = 20) -> List[Product]:
        """获取热门商品"""
        return self.product_repo.get_popular_products(limit)
    
    def get_low_stock_products(self, threshold: int = 10) -> List[Product]:
        """获取低库存商品"""
        return self.product_repo.get_low_stock_products(threshold)
    
    # 分类管理
    
    def create_category(self, category_data: ProductCategoryCreate) -> ProductCategory:
        """创建商品分类"""
        # 检查名称是否重复
        if self.category_repo.get_by_name(category_data.name):
            raise ValueError(f"分类名称已存在: {category_data.name}")
        
        category_dict = category_data.dict()
        
        # 设置分类层级和路径
        if category_data.parent_id:
            parent = self.category_repo.get(category_data.parent_id)
            if parent:
                category_dict["level"] = parent.level + 1
                category_dict["path"] = f"{parent.path}/{category_data.name}"
            else:
                raise ValueError("父分类不存在")
        else:
            category_dict["level"] = 1
            category_dict["path"] = category_data.name
        
        category = self.category_repo.create(category_dict)
        
        api_logger.info(f"创建商品分类: {category.name}")
        return category
    
    def get_category(self, category_id: int) -> Optional[ProductCategory]:
        """获取分类详情"""
        return self.category_repo.get(category_id)
    
    def update_category(
        self, 
        category_id: int, 
        category_data: ProductCategoryUpdate
    ) -> Optional[ProductCategory]:
        """更新分类"""
        category = self.category_repo.get(category_id)
        if not category:
            return None
        
        # 检查名称冲突
        if (category_data.name and category_data.name != category.name and
            self.category_repo.get_by_name(category_data.name)):
            raise ValueError(f"分类名称已存在: {category_data.name}")
        
        update_data = category_data.dict(exclude_unset=True)
        updated_category = self.category_repo.update(category, update_data)
        
        api_logger.info(f"更新商品分类: {updated_category.id}")
        return updated_category
    
    def delete_category(self, category_id: int) -> bool:
        """删除分类"""
        category = self.category_repo.get(category_id)
        if not category:
            return False
        
        # 检查是否有商品使用此分类
        product_count = self.product_repo.count(filters={"category": category.name})
        if product_count > 0:
            raise ValueError(f"分类下还有 {product_count} 个商品，无法删除")
        
        # 检查是否有子分类
        children = self.category_repo.get_children_categories(category_id)
        if children:
            raise ValueError(f"分类下还有 {len(children)} 个子分类，无法删除")
        
        # 软删除
        category.status = "inactive"
        self.db.commit()
        
        api_logger.info(f"删除商品分类: {category_id}")
        return True
    
    def get_categories(
        self,
        skip: int = 0,
        limit: int = 100,
        parent_id: Optional[int] = None,
        status: Optional[str] = None
    ) -> Tuple[List[ProductCategory], int]:
        """获取分类列表"""
        filters = {}
        if status:
            filters["status"] = status
        if parent_id is not None:
            filters["parent_id"] = parent_id
        
        categories = self.category_repo.get_multi(
            skip=skip,
            limit=limit,
            filters=filters,
            order_by="sort_order"
        )
        total = self.category_repo.count(filters=filters)
        
        # 添加商品数量统计
        for category in categories:
            product_count = self.product_repo.count(filters={
                "category": category.name,
                "status": "active"
            })
            category.product_count = product_count
        
        return categories, total
    
    def get_category_tree(self) -> List[Dict[str, Any]]:
        """获取分类树"""
        return self.category_repo.get_category_tree()
    
    def get_brands(
        self,
        skip: int = 0,
        limit: int = 100,
        status: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], int]:
        """获取品牌列表"""
        # 从商品表中获取所有品牌
        query = self.db.query(Product.brand).filter(Product.brand.isnot(None))
        
        if status:
            query = query.filter(Product.status == status)
        else:
            query = query.filter(Product.status == "active")
        
        # 去重并获取总数
        total_query = query.distinct()
        total = total_query.count()
        
        # 获取分页数据
        brands_query = query.distinct().offset(skip).limit(limit)
        brand_names = [row.brand for row in brands_query.all()]
        
        # 构建品牌详情
        brands = []
        for brand_name in brand_names:
            # 统计该品牌的商品数量
            product_count = self.product_repo.count(filters={
                "brand": brand_name,
                "status": "active"
            })
            
            # 获取该品牌的第一个商品作为示例
            sample_product = self.product_repo.get_by_brand(brand_name, skip=0, limit=1)
            
            brand_info = {
                "id": len(brands) + 1,  # 临时ID
                "name": brand_name,
                "description": f"{brand_name}品牌商品",
                "logo": None,
                "website": None,
                "status": "active",
                "product_count": product_count,
                "created_at": sample_product[0].created_at.isoformat() if sample_product else "",
                "updated_at": sample_product[0].updated_at.isoformat() if sample_product else ""
            }
            brands.append(brand_info)
        
        return brands, total