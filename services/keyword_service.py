"""
关键词业务服务
"""
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func
from datetime import datetime, timedelta
import io
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils.dataframe import dataframe_to_rows

from models.keyword import Keyword
from schemas.keyword import (
    KeywordCreate, KeywordUpdate, KeywordSearchRequest, KeywordMatch,
    KeywordBatchRequest, KeywordTestRequest
)
from database.repository import BaseRepository
from utils.keyword_matcher import keyword_matcher, match_cache
from config.logging import api_logger


class KeywordRepository(BaseRepository[Keyword]):
    """关键词数据访问层"""
    
    def get_by_keyword(self, keyword: str) -> Optional[Keyword]:
        """根据关键词获取记录"""
        return self.db.query(Keyword).filter(Keyword.keyword == keyword).first()
    
    def get_enabled_keywords(self) -> List[Keyword]:
        """获取所有启用的关键词"""
        return self.db.query(Keyword).filter(
            and_(Keyword.enabled == True, Keyword.status == "active")
        ).order_by(Keyword.priority.desc(), Keyword.hit_count.desc()).all()
    
    def get_by_group(self, group_name: str) -> List[Keyword]:
        """根据群组获取关键词"""
        return self.db.query(Keyword).filter(
            and_(
                Keyword.enabled == True,
                Keyword.status == "active",
                or_(
                    Keyword.groups.is_(None),
                    Keyword.groups == "[]",
                    Keyword.groups.ilike(f'%"{group_name}"%')
                )
            )
        ).order_by(Keyword.priority.desc()).all()
    
    def search_keywords(
        self,
        keyword: Optional[str] = None,
        match_type: Optional[str] = None,
        reply_type: Optional[str] = None,
        enabled: Optional[bool] = None,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100
    ) -> List[Keyword]:
        """搜索关键词"""
        query = self.db.query(Keyword)
        
        if keyword:
            query = query.filter(
                or_(
                    Keyword.keyword.ilike(f"%{keyword}%"),
                    Keyword.reply_content.ilike(f"%{keyword}%")
                )
            )
        
        if match_type:
            query = query.filter(Keyword.match_type == match_type)
        
        if reply_type:
            query = query.filter(Keyword.reply_type == reply_type)
        
        if enabled is not None:
            query = query.filter(Keyword.enabled == enabled)
        
        if status is not None:
            query = query.filter(Keyword.status == status)
        
        return query.order_by(
            Keyword.priority.desc(), 
            Keyword.hit_count.desc()
        ).offset(skip).limit(limit).all()
    
    def increment_hit_count(self, keyword_id: int) -> bool:
        """增加命中次数"""
        try:
            keyword = self.get(keyword_id)
            if keyword:
                keyword.hit_count += 1
                keyword.last_hit_time = datetime.utcnow()
                self.db.commit()
                return True
            return False
        except Exception as e:
            api_logger.error(f"增加关键词命中次数失败: {e}")
            self.db.rollback()
            return False
    
    def get_top_keywords(self, limit: int = 10) -> List[Keyword]:
        """获取热门关键词"""
        return self.db.query(Keyword).filter(
            and_(Keyword.enabled == True, Keyword.status == "active")
        ).order_by(Keyword.hit_count.desc()).limit(limit).all()
    
    def get_stats_by_match_type(self) -> List[Dict[str, Any]]:
        """按匹配类型统计"""
        result = self.db.query(
            Keyword.match_type,
            func.count(Keyword.id).label('count'),
            func.sum(Keyword.hit_count).label('total_hits'),
            func.avg(Keyword.hit_count).label('avg_hits')
        ).filter(
            Keyword.status == "active"
        ).group_by(Keyword.match_type).all()
        
        stats = []
        for row in result:
            stats.append({
                "match_type": row.match_type,
                "count": row.count,
                "total_hits": row.total_hits or 0,
                "avg_hits": float(row.avg_hits or 0)
            })
        
        return stats
    
    def get_stats_by_reply_type(self) -> List[Dict[str, Any]]:
        """按回复类型统计"""
        result = self.db.query(
            Keyword.reply_type,
            func.count(Keyword.id).label('count'),
            func.sum(Keyword.hit_count).label('total_hits')
        ).filter(
            Keyword.status == "active"
        ).group_by(Keyword.reply_type).all()
        
        stats = []
        for row in result:
            stats.append({
                "reply_type": row.reply_type,
                "count": row.count,
                "total_hits": row.total_hits or 0
            })
        
        return stats
    
    def is_keyword_exists(self, keyword: str, exclude_id: Optional[int] = None) -> bool:
        """检查关键词是否存在"""
        query = self.db.query(Keyword).filter(Keyword.keyword == keyword)
        if exclude_id:
            query = query.filter(Keyword.id != exclude_id)
        return query.first() is not None


class KeywordService:
    """关键词业务服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.keyword_repo = KeywordRepository(Keyword, db)
        self._matcher_loaded = False
    
    def _ensure_matcher_loaded(self):
        """确保匹配器已加载最新规则"""
        if not self._matcher_loaded:
            self.reload_matcher()
    
    def reload_matcher(self):
        """重新加载匹配器规则"""
        try:
            keywords = self.keyword_repo.get_enabled_keywords()
            
            rules = []
            for keyword in keywords:
                rule_data = {
                    'id': keyword.id,
                    'keyword': keyword.keyword,
                    'match_type': keyword.match_type,
                    'reply_type': keyword.reply_type,
                    'reply_content': keyword.reply_content,
                    'priority': keyword.priority,
                    'is_case_sensitive': keyword.is_case_sensitive,
                    'enabled': keyword.enabled,
                    'groups': keyword.groups or [],
                    'tags': keyword.tags or []
                }
                rules.append(rule_data)
            
            keyword_matcher.load_rules(rules)
            match_cache.clear()  # 清空缓存
            self._matcher_loaded = True
            
            api_logger.info(f"重新加载了 {len(rules)} 个关键词规则")
            
        except Exception as e:
            api_logger.error(f"重新加载匹配器规则失败: {e}")
    
    def create_keyword(self, keyword_data: KeywordCreate) -> Keyword:
        """创建关键词"""
        # 检查关键词是否已存在
        if self.keyword_repo.is_keyword_exists(keyword_data.keyword):
            raise ValueError(f"关键词已存在: {keyword_data.keyword}")
        
        keyword_dict = keyword_data.dict()
        keyword = self.keyword_repo.create(keyword_dict)
        
        # 重新加载匹配器
        self.reload_matcher()
        
        api_logger.info(f"创建关键词: {keyword.keyword}")
        return keyword
    
    def get_keyword(self, keyword_id: int) -> Optional[Keyword]:
        """获取关键词详情"""
        return self.keyword_repo.get(keyword_id)
    
    def update_keyword(self, keyword_id: int, keyword_data: KeywordUpdate) -> Optional[Keyword]:
        """更新关键词"""
        keyword = self.keyword_repo.get(keyword_id)
        if not keyword:
            return None
        
        # 检查关键词名称冲突
        if (keyword_data.keyword and 
            self.keyword_repo.is_keyword_exists(keyword_data.keyword, exclude_id=keyword_id)):
            raise ValueError(f"关键词已存在: {keyword_data.keyword}")
        
        update_data = keyword_data.dict(exclude_unset=True)
        updated_keyword = self.keyword_repo.update(keyword, update_data)
        
        # 重新加载匹配器
        self.reload_matcher()
        
        api_logger.info(f"更新关键词: {updated_keyword.id}")
        return updated_keyword
    
    def delete_keyword(self, keyword_id: int) -> bool:
        """删除关键词(硬删除)"""
        api_logger.info(f"开始硬删除关键词 - ID: {keyword_id}")
        
        # 获取关键词记录
        keyword = self.keyword_repo.get(keyword_id)
        if not keyword:
            api_logger.warning(f"关键词不存在 - ID: {keyword_id}")
            return False
        
        api_logger.info(f"找到关键词记录 - ID: {keyword_id}, 关键词: {keyword.keyword}")
        
        try:
            # 硬删除 - 直接从数据库中删除记录
            self.db.delete(keyword)
            self.db.commit()
            api_logger.info(f"关键词硬删除成功 - ID: {keyword_id}")
            
            # 重新加载匹配器
            self.reload_matcher()

            return True
                
        except Exception as e:
            api_logger.error(f"删除关键词时数据库操作失败 - ID: {keyword_id}, 错误: {e}", exc_info=True)
            self.db.rollback()
            return False
    
    def get_keywords(
        self,
        skip: int = 0,
        limit: int = 100,
        keyword: Optional[str] = None,
        match_type: Optional[str] = None,
        reply_type: Optional[str] = None,
        enabled: Optional[bool] = None,
        priority: Optional[int] = None,
        tag: Optional[str] = None,
        status: Optional[str] = None
    ) -> Tuple[List[Keyword], int]:
        """获取关键词列表"""
        filters = {}
        if match_type:
            filters["match_type"] = match_type
        if reply_type:
            filters["reply_type"] = reply_type
        if enabled is not None:
            filters["enabled"] = enabled
        if priority is not None:
            filters["priority"] = priority
        if status is not None:
            filters["status"] = status
        
        # 使用搜索功能
        keywords = self.keyword_repo.search_keywords(
            keyword=keyword,
            match_type=match_type,
            reply_type=reply_type,
            enabled=enabled,
            status=status,
            skip=skip,
            limit=limit
        )
        
        # 标签过滤
        if tag:
            keywords = [kw for kw in keywords if tag in (kw.tags or [])]
        
        # 计算总数(近似)
        total = self.keyword_repo.count(filters=filters)
        
        return keywords, total
    
    def search_text(self, search_request: KeywordSearchRequest) -> List[KeywordMatch]:
        """搜索匹配的关键词"""
        self._ensure_matcher_loaded()
        
        # 群组维度：优先 group_names，否则退化为单 group_name（缓存 key 需区分）
        group_names = search_request.group_names
        if group_names is None and search_request.group_name:
            group_names = [search_request.group_name]
        cache_group_key = tuple(sorted(group_names)) if group_names else (search_request.group_name or "",)
        
        # 先尝试从缓存获取
        cached_results = match_cache.get(search_request.text, str(cache_group_key))
        
        if cached_results:
            # 转换为KeywordMatch格式
            api_logger.info(f"search_text 缓存结果: {cached_results}")
            matches = []
            for result in cached_results[:search_request.limit]:
                match = KeywordMatch(
                    keyword_id=result.keyword_id,
                    keyword=result.keyword,
                    match_type=result.match_type,
                    reply_type=result.reply_type,  # 默认类型，需要从数据库查询
                    reply_content=result.reply_content,
                    priority=result.priority,
                    matched_text=result.matched_text,
                    confidence=result.confidence
                )
                matches.append(match)
            return matches
        
        # 使用匹配器进行匹配
        results = keyword_matcher.match_text(
            text=search_request.text,
            group_name=search_request.group_name,
            group_names=search_request.group_names,
            limit=search_request.limit
        )
        
        # 缓存结果
        if results:
            match_cache.set(search_request.text, str(cache_group_key), results)
        
        # 转换为响应格式
        matches = []
        for result in results:
            match = KeywordMatch(
                keyword_id=result.keyword_id,
                keyword=result.keyword,
                match_type=result.match_type,
                reply_type=result.reply_type,
                reply_content=result.reply_content,
                priority=result.priority,
                matched_text=result.matched_text,
                confidence=result.confidence
            )
            matches.append(match)
        
        return matches
    
    def get_best_match(
        self, 
        text: str, 
        group_name: Optional[str] = None
    ) -> Optional[KeywordMatch]:
        """获取最佳匹配"""
        search_request = KeywordSearchRequest(
            text=text,
            group_name=group_name,
            limit=1
        )
        
        matches = self.search_text(search_request)
        if matches:
            best_match = matches[0]
            # 记录命中次数
            self.keyword_repo.increment_hit_count(best_match.keyword_id)
            return best_match
        
        return None
    
    def batch_create_keywords(
        self, 
        batch_request: KeywordBatchRequest
    ) -> Dict[str, Any]:
        """批量创建关键词"""
        total = len(batch_request.keywords)
        success = 0
        failed = 0
        errors = []
        created_ids = []
        
        for keyword_data in batch_request.keywords:
            try:
                # 检查是否存在
                existing = self.keyword_repo.get_by_keyword(keyword_data.keyword)
                
                if existing and not batch_request.overwrite:
                    errors.append(f"关键词已存在: {keyword_data.keyword}")
                    failed += 1
                    continue
                
                if existing and batch_request.overwrite:
                    # 更新现有关键词
                    update_data = KeywordUpdate(**keyword_data.dict())
                    updated_keyword = self.update_keyword(existing.id, update_data)
                    if updated_keyword:
                        created_ids.append(updated_keyword.id)
                        success += 1
                    else:
                        failed += 1
                        errors.append(f"更新关键词失败: {keyword_data.keyword}")
                else:
                    # 创建新关键词
                    new_keyword = self.create_keyword(keyword_data)
                    created_ids.append(new_keyword.id)
                    success += 1
                
            except Exception as e:
                errors.append(f"处理关键词 '{keyword_data.keyword}' 失败: {str(e)}")
                failed += 1
        
        api_logger.info(f"批量创建关键词完成: {success}/{total}")
        
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "errors": errors,
            "created_ids": created_ids
        }
    
    def get_keyword_stats(self) -> Dict[str, Any]:
        """获取关键词统计"""
        total_keywords = self.keyword_repo.count(filters={"status": "active"})
        enabled_keywords = self.keyword_repo.count(filters={
            "status": "active",
            "enabled": True
        })
        
        # 获取所有关键词计算总命中数
        all_keywords = self.keyword_repo.get_multi(
            skip=0,
            limit=10000,
            filters={"status": "active"}
        )
        total_hits = sum(kw.hit_count for kw in all_keywords)
        avg_hit_rate = total_hits / total_keywords if total_keywords > 0 else 0
        
        # 热门关键词
        top_keywords = self.keyword_repo.get_top_keywords(limit=10)
        
        # 匹配类型统计
        match_type_stats = self.keyword_repo.get_stats_by_match_type()
        match_type_dict = {stat["match_type"]: stat["count"] for stat in match_type_stats}
        
        # 回复类型统计
        reply_type_stats = self.keyword_repo.get_stats_by_reply_type()
        reply_type_dict = {stat["reply_type"]: stat["count"] for stat in reply_type_stats}
        
        return {
            "total_keywords": total_keywords,
            "enabled_keywords": enabled_keywords,
            "total_hits": total_hits,
            "avg_hit_rate": avg_hit_rate,
            "top_keywords": top_keywords,
            "match_type_stats": match_type_dict,
            "reply_type_stats": reply_type_dict
        }
    
    def test_keyword_matching(
        self, 
        test_request: KeywordTestRequest
    ) -> List[Dict[str, Any]]:
        """测试关键词匹配"""
        self._ensure_matcher_loaded()
        
        results = []
        
        for text in test_request.test_texts:
            search_request = KeywordSearchRequest(
                text=text,
                group_name=test_request.group_name,
                limit=10 if test_request.test_all else 1
            )
            
            matches = self.search_text(search_request)
            best_match = matches[0] if matches else None
            
            result = {
                "text": text,
                "matches": [self._keyword_match_to_dict(match) for match in matches],
                "best_match": self._keyword_match_to_dict(best_match) if best_match else None,
                "match_count": len(matches),
                "has_match": len(matches) > 0
            }
            results.append(result)
        
        return results
    
    def _keyword_match_to_dict(self, match: KeywordMatch) -> Dict[str, Any]:
        """将KeywordMatch转换为字典"""
        return {
            "keyword_id": match.keyword_id,
            "keyword": match.keyword,
            "match_type": match.match_type,
            "reply_type": match.reply_type,
            "reply_content": match.reply_content,
            "priority": match.priority,
            "matched_text": match.matched_text,
            "confidence": match.confidence
        }
    
    def export_keywords(
        self,
        filters: Optional[Dict[str, Any]] = None,
        include_stats: bool = False
    ) -> List[Dict[str, Any]]:
        """导出关键词数据"""
        if filters is None:
            filters = {"status": "active"}
        
        keywords = self.keyword_repo.get_multi(
            skip=0,
            limit=10000,
            filters=filters
        )
        
        export_data = []
        for keyword in keywords:
            data = {
                "id": keyword.id,
                "keyword": keyword.keyword,
                "match_type": keyword.match_type,
                "reply_type": keyword.reply_type,
                "reply_content": keyword.reply_content,
                "priority": keyword.priority,
                "is_case_sensitive": keyword.is_case_sensitive,
                "enabled": keyword.enabled,
                "groups": keyword.groups or [],
                "tags": keyword.tags or [],
                "created_at": keyword.created_at.isoformat() if keyword.created_at else ""
            }
            
            if include_stats:
                data.update({
                    "hit_count": keyword.hit_count,
                    "last_hit_time": keyword.last_hit_time.isoformat() if keyword.last_hit_time else "",
                    "status": keyword.status
                })
            
            export_data.append(data)
        
        return export_data
    
    def export_keywords_to_excel(
        self,
        filters: Optional[Dict[str, Any]] = None,
        include_stats: bool = False
    ) -> bytes:
        """导出关键词数据为Excel格式"""
        if filters is None:
            filters = {"status": "active"}
        
        keywords = self.keyword_repo.get_multi(
            skip=0,
            limit=10000,
            filters=filters
        )
        
        # 准备数据
        data = []
        for keyword in keywords:
            row = {
                "ID": keyword.id,
                "关键词": keyword.keyword,
                "匹配类型": keyword.match_type,
                "回复类型": keyword.reply_type,
                "回复内容": keyword.reply_content,
                "优先级": keyword.priority,
                "区分大小写": "是" if keyword.is_case_sensitive else "否",
                "启用状态": "启用" if keyword.enabled else "禁用",
                "适用群组": ", ".join(keyword.groups) if keyword.groups else "",
                "标签": ", ".join(keyword.tags) if keyword.tags else "",
                "创建时间": keyword.created_at.strftime("%Y-%m-%d %H:%M:%S") if keyword.created_at else ""
            }
            
            if include_stats:
                row.update({
                    "命中次数": keyword.hit_count,
                    "最后命中时间": keyword.last_hit_time.strftime("%Y-%m-%d %H:%M:%S") if keyword.last_hit_time else "",
                    "状态": keyword.status
                })
            
            data.append(row)
        
        # 创建DataFrame
        df = pd.DataFrame(data)
        
        # 创建Excel工作簿
        wb = Workbook()
        ws = wb.active
        ws.title = "关键词数据"
        
        # 添加数据到工作表
        for r in dataframe_to_rows(df, index=False, header=True):
            ws.append(r)
        
        # 设置样式
        self._format_excel_worksheet(ws, include_stats)
        
        # 保存到内存
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        
        return output.getvalue()
    
    def import_keywords_from_excel(
        self,
        excel_data: bytes,
        overwrite: bool = False,
        skip_errors: bool = True
    ) -> Dict[str, Any]:
        """从Excel文件导入关键词数据"""
        try:
            # 读取Excel文件
            df = pd.read_excel(io.BytesIO(excel_data))
            
            # 验证必要的列是否存在
            required_columns = ["关键词", "匹配类型", "回复类型", "回复内容"]
            missing_columns = [col for col in required_columns if col not in df.columns]
            if missing_columns:
                raise ValueError(f"Excel文件缺少必要的列: {', '.join(missing_columns)}")
            
            total = len(df)
            success = 0
            failed = 0
            skipped = 0
            errors = []
            created_ids = []
            updated_ids = []
            
            for index, row in df.iterrows():
                try:
                    # 跳过空行
                    if pd.isna(row.get("关键词")) or str(row.get("关键词")).strip() == "":
                        skipped += 1
                        continue
                    
                    # 解析数据
                    keyword_data = self._parse_excel_row(row)
                    
                    # 检查是否存在
                    existing = self.keyword_repo.get_by_keyword(keyword_data["keyword"])
                    
                    if existing and not overwrite:
                        errors.append(f"第{index+2}行: 关键词已存在: {keyword_data['keyword']}")
                        failed += 1
                        continue
                    
                    if existing and overwrite:
                        # 更新现有关键词
                        update_data = KeywordUpdate(**keyword_data)
                        updated_keyword = self.update_keyword(existing.id, update_data)
                        if updated_keyword:
                            updated_ids.append(updated_keyword.id)
                            success += 1
                        else:
                            failed += 1
                            errors.append(f"第{index+2}行: 更新关键词失败: {keyword_data['keyword']}")
                    else:
                        # 创建新关键词
                        create_data = KeywordCreate(**keyword_data)
                        new_keyword = self.create_keyword(create_data)
                        created_ids.append(new_keyword.id)
                        success += 1
                        
                except Exception as e:
                    error_msg = f"第{index+2}行: 处理失败: {str(e)}"
                    errors.append(error_msg)
                    if skip_errors:
                        failed += 1
                    else:
                        raise Exception(error_msg)
            
            api_logger.info(f"Excel导入完成: 成功{success}, 失败{failed}, 跳过{skipped}")
            
            return {
                "total": total,
                "success": success,
                "failed": failed,
                "skipped": skipped,
                "errors": errors,
                "created_ids": created_ids,
                "updated_ids": updated_ids
            }
            
        except Exception as e:
            api_logger.error(f"Excel导入失败: {str(e)}")
            raise Exception(f"Excel导入失败: {str(e)}")
    
    def _parse_excel_row(self, row: pd.Series) -> Dict[str, Any]:
        """解析Excel行数据"""
        # 基础字段
        keyword_data = {
            "keyword": str(row.get("关键词", "")).strip(),
            "reply_content": str(row.get("回复内容", "")).strip(),
            "priority": int(row.get("优先级", 0)) if not pd.isna(row.get("优先级")) else 0,
            "enabled": self._parse_boolean(row.get("启用状态", "启用")),
            "is_case_sensitive": self._parse_boolean(row.get("区分大小写", "否"))
        }
        
        # 验证必要字段
        if not keyword_data["keyword"]:
            raise ValueError("关键词不能为空")
        
        # 匹配类型
        match_type_str = str(row.get("匹配类型", "contains")).strip().lower()
        match_type_mapping = {
            "精确匹配": "exact",
            "包含匹配": "contains", 
            "开头匹配": "starts_with",
            "结尾匹配": "ends_with",
            "正则匹配": "regex",
            "exact": "exact",
            "contains": "contains",
            "starts_with": "starts_with",
            "ends_with": "ends_with",
            "regex": "regex"
        }
        keyword_data["match_type"] = match_type_mapping.get(match_type_str, "contains")
        
        # 回复类型
        reply_type_str = str(row.get("回复类型", "text")).strip().lower()
        reply_type_mapping = {
            "文本回复": "text",
            "图片回复": "image",
            "链接回复": "link",
            "模板回复": "template",
            "text": "text",
            "image": "image",
            "link": "link",
            "template": "template"
        }
        keyword_data["reply_type"] = reply_type_mapping.get(reply_type_str, "text")
        
        # 群组列表
        groups_str = str(row.get("适用群组", "")).strip()
        if groups_str and groups_str != "nan":
            keyword_data["groups"] = [g.strip() for g in groups_str.split(",") if g.strip()]
        else:
            keyword_data["groups"] = []
        
        # 标签列表
        tags_str = str(row.get("标签", "")).strip()
        if tags_str and tags_str != "nan":
            keyword_data["tags"] = [t.strip() for t in tags_str.split(",") if t.strip()]
        else:
            keyword_data["tags"] = []
        
        return keyword_data
    
    def _parse_boolean(self, value: Any) -> bool:
        """解析布尔值"""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() in ["true", "1", "yes", "on", "是", "启用"]
        if isinstance(value, (int, float)):
            return bool(value)
        return False
    
    def _format_excel_worksheet(self, ws, include_stats: bool):
        """格式化Excel工作表"""
        # 定义样式
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center")
        
        border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        # 设置表头样式
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
            cell.border = border
        
        # 设置列宽
        column_widths = {
            'A': 8,   # ID
            'B': 20,  # 关键词
            'C': 12,  # 匹配类型
            'D': 12,  # 回复类型
            'E': 30,  # 回复内容
            'F': 8,   # 优先级
            'G': 12,  # 区分大小写
            'H': 12,  # 启用状态
            'I': 20,  # 适用群组
            'J': 15,  # 标签
            'K': 20,  # 创建时间
        }
        
        if include_stats:
            column_widths.update({
                'L': 10,  # 命中次数
                'M': 20,  # 最后命中时间
                'N': 10,  # 状态
            })
        
        for col, width in column_widths.items():
            ws.column_dimensions[col].width = width
        
        # 设置所有单元格的边框
        for row in ws.iter_rows():
            for cell in row:
                cell.border = border
                if cell.row > 1:  # 非表头行
                    cell.alignment = Alignment(vertical="center", wrap_text=True)
    
    def get_keyword_suggestions(
        self,
        text: str,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """获取关键词建议"""
        # 基于现有关键词的文本相似度
        keywords = self.keyword_repo.get_enabled_keywords()
        
        suggestions = []
        for keyword in keywords:
            # 简单的包含匹配
            if text.lower() in keyword.keyword.lower() or keyword.keyword.lower() in text.lower():
                confidence = min(len(text), len(keyword.keyword)) / max(len(text), len(keyword.keyword))
                suggestions.append({
                    "keyword": keyword.keyword,
                    "confidence": confidence,
                    "source": "existing",
                    "frequency": keyword.hit_count,
                    "related_keywords": []
                })
        
        # 按置信度排序
        suggestions.sort(key=lambda x: x["confidence"], reverse=True)
        
        return suggestions[:limit]
    
    def toggle_keyword_status(self, keyword_id: int, enabled: bool) -> bool:
        """切换关键词启用状态"""
        keyword = self.keyword_repo.get(keyword_id)
        if not keyword:
            return False
        
        keyword.enabled = enabled
        self.db.commit()
        
        # 重新加载匹配器
        self.reload_matcher()
        
        api_logger.info(f"切换关键词状态: {keyword_id} -> {enabled}")
        return True
    
    def get_matcher_stats(self) -> Dict[str, Any]:
        """获取匹配器统计信息"""
        self._ensure_matcher_loaded()
        
        matcher_stats = keyword_matcher.get_statistics()
        cache_stats = match_cache.get_stats()
        
        return {
            "matcher": matcher_stats,
            "cache": cache_stats,
            "loaded": self._matcher_loaded
        }