"""
数据访问层基类
"""
from typing import Generic, TypeVar, Type, List, Optional, Any, Dict
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from models.base import BaseModel

ModelType = TypeVar("ModelType", bound=BaseModel)


class BaseRepository(Generic[ModelType]):
    """数据访问层基类"""
    
    def __init__(self, model: Type[ModelType], db: Session):
        """
        初始化Repository
        
        Args:
            model: 数据模型类
            db: 数据库会话
        """
        self.model = model
        self.db = db
    
    def get(self, id: Any) -> Optional[ModelType]:
        """根据ID获取单条记录"""
        return self.db.query(self.model).filter(self.model.id == id).first()
    
    def get_multi(
        self, 
        skip: int = 0, 
        limit: int = 100,
        filters: Optional[Dict[str, Any]] = None,
        order_by: Optional[str] = None
    ) -> List[ModelType]:
        """获取多条记录"""
        query = self.db.query(self.model)
        
        # 应用过滤条件
        if filters:
            for key, value in filters.items():
                if hasattr(self.model, key):
                    attr = getattr(self.model, key)
                    if isinstance(value, list):
                        query = query.filter(attr.in_(value))
                    elif isinstance(value, tuple) and len(value) == 2:
                        # 处理比较操作符 (operator, value)
                        operator, op_value = value
                        if operator == ">=":
                            query = query.filter(attr >= op_value)
                        elif operator == "<=":
                            query = query.filter(attr <= op_value)
                        elif operator == ">":
                            query = query.filter(attr > op_value)
                        elif operator == "<":
                            query = query.filter(attr < op_value)
                        elif operator == "!=":
                            query = query.filter(attr != op_value)
                        else:
                            # 默认使用等于
                            query = query.filter(attr == op_value)
                    else:
                        query = query.filter(attr == value)
        
        # 应用排序
        if order_by:
            if order_by.startswith('-'):
                # 降序
                field = order_by[1:]
                if hasattr(self.model, field):
                    query = query.order_by(getattr(self.model, field).desc())
            else:
                # 升序
                if hasattr(self.model, order_by):
                    query = query.order_by(getattr(self.model, order_by))
        
        return query.offset(skip).limit(limit).all()
    
    def count(self, filters: Optional[Dict[str, Any]] = None) -> int:
        """获取记录总数"""
        query = self.db.query(self.model)
        
        # 应用过滤条件
        if filters:
            for key, value in filters.items():
                if hasattr(self.model, key):
                    attr = getattr(self.model, key)
                    if isinstance(value, list):
                        query = query.filter(attr.in_(value))
                    elif isinstance(value, tuple) and len(value) == 2:
                        # 处理比较操作符 (operator, value)
                        operator, op_value = value
                        if operator == ">=":
                            query = query.filter(attr >= op_value)
                        elif operator == "<=":
                            query = query.filter(attr <= op_value)
                        elif operator == ">":
                            query = query.filter(attr > op_value)
                        elif operator == "<":
                            query = query.filter(attr < op_value)
                        elif operator == "!=":
                            query = query.filter(attr != op_value)
                        else:
                            # 默认使用等于
                            query = query.filter(attr == op_value)
                    else:
                        query = query.filter(attr == value)
        
        return query.count()
    
    def create(self, obj_in: Dict[str, Any]) -> ModelType:
        """创建新记录"""
        db_obj = self.model(**obj_in)
        self.db.add(db_obj)
        self.db.commit()
        self.db.refresh(db_obj)
        return db_obj
    
    def update(self, db_obj: ModelType, obj_in: Dict[str, Any]) -> ModelType:
        """更新记录"""
        for field, value in obj_in.items():
            if hasattr(db_obj, field):
                setattr(db_obj, field, value)
        
        self.db.commit()
        self.db.refresh(db_obj)
        return db_obj
    
    def delete(self, id: Any) -> Optional[ModelType]:
        """删除记录"""
        obj = self.get(id)
        if obj:
            self.db.delete(obj)
            self.db.commit()
        return obj
    
    def get_by_field(self, field: str, value: Any) -> Optional[ModelType]:
        """根据字段值获取记录"""
        if hasattr(self.model, field):
            return self.db.query(self.model).filter(
                getattr(self.model, field) == value
            ).first()
        return None
    
    def get_multi_by_field(
        self, 
        field: str, 
        value: Any,
        skip: int = 0,
        limit: int = 100
    ) -> List[ModelType]:
        """根据字段值获取多条记录"""
        if hasattr(self.model, field):
            return self.db.query(self.model).filter(
                getattr(self.model, field) == value
            ).offset(skip).limit(limit).all()
        return []
    
    def search(
        self,
        search_fields: List[str],
        search_term: str,
        skip: int = 0,
        limit: int = 100
    ) -> List[ModelType]:
        """在指定字段中搜索"""
        if not search_term or not search_fields:
            return []
        
        query = self.db.query(self.model)
        
        # 构建搜索条件
        search_conditions = []
        for field in search_fields:
            if hasattr(self.model, field):
                search_conditions.append(
                    getattr(self.model, field).ilike(f"%{search_term}%")
                )
        
        if search_conditions:
            query = query.filter(or_(*search_conditions))
        
        return query.offset(skip).limit(limit).all()
    
    def exists(self, **kwargs) -> bool:
        """检查记录是否存在"""
        query = self.db.query(self.model)
        
        for key, value in kwargs.items():
            if hasattr(self.model, key):
                query = query.filter(getattr(self.model, key) == value)
        
        return query.first() is not None