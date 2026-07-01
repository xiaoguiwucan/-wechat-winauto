"""
商品搜索和推荐引擎
"""
import re
import math
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from collections import Counter, defaultdict
import jieba
from decimal import Decimal

from config.logging import api_logger


@dataclass
class ProductSearchResult:
    """商品搜索结果"""
    product_id: int
    relevance_score: float
    match_type: str
    matched_fields: List[str]


@dataclass
class ProductRecommendation:
    """商品推荐结果"""
    product_id: int
    score: float
    reason: str
    strategy: str


class ProductSearchEngine:
    """商品搜索引擎"""
    
    def __init__(self):
        self.stop_words = self._load_stop_words()
        self.field_weights = {
            "name": 1.0,
            "description": 0.6,
            "category": 0.8,
            "brand": 0.7,
            "tags": 0.5,
            "model": 0.6,
            "sku": 0.9
        }
    
    def _load_stop_words(self) -> set:
        """加载停用词"""
        return {
            "的", "了", "是", "在", "我", "你", "他", "她", "它", "们", "这", "那",
            "有", "为", "与", "和", "或", "但", "因", "由", "对", "从", "以", "到",
            "上", "下", "中", "内", "外", "前", "后", "左", "右", "东", "西", "南", "北",
            "大", "小", "多", "少", "高", "低", "长", "短", "好", "坏", "新", "旧",
            "要", "会", "能", "可", "应", "该", "将", "把", "被", "让", "使", "给",
            "说", "看", "听", "想", "知", "道", "来", "去", "回", "过", "出", "入",
            "呢", "吗", "吧", "啊", "呀", "哦", "嗯", "咯", "什么", "怎么", "为什么",
            "商品", "产品", "货物", "物品", "东西", "价格", "多少钱", "怎么样",
        }
    
    def _tokenize(self, text: str) -> List[str]:
        """文本分词"""
        if not text:
            return []
        
        # 转小写并分词
        text = text.lower()
        words = jieba.lcut(text)
        
        # 去除停用词和空词
        tokens = [word.strip() for word in words 
                 if word.strip() and word not in self.stop_words and len(word.strip()) > 1]
        
        return tokens
    
    def _calculate_text_similarity(self, query_tokens: List[str], text: str) -> float:
        """计算文本相似度"""
        if not text or not query_tokens:
            return 0.0
        
        text_tokens = self._tokenize(text)
        if not text_tokens:
            return 0.0
        
        # 计算词汇匹配度
        query_set = set(query_tokens)
        text_set = set(text_tokens)
        
        intersection = query_set & text_set
        union = query_set | text_set
        
        if not union:
            return 0.0
        
        # Jaccard相似度
        jaccard_score = len(intersection) / len(union)
        
        # 考虑词频和位置权重
        position_score = 0.0
        for i, token in enumerate(text_tokens):
            if token in query_set:
                # 位置越靠前权重越高
                position_weight = 1.0 / (i + 1)
                position_score += position_weight
        
        position_score = position_score / len(text_tokens)
        
        # 综合评分
        final_score = jaccard_score * 0.7 + position_score * 0.3
        return min(1.0, final_score)
    
    def _extract_price_from_query(self, query: str) -> Tuple[Optional[float], Optional[float]]:
        """从查询中提取价格信息"""
        # 匹配价格模式
        price_patterns = [
            r'(\d+(?:\.\d+)?)\s*[-到至]\s*(\d+(?:\.\d+)?)\s*元?',  # 100-200元
            r'(\d+(?:\.\d+)?)\s*元?\s*[-到至]\s*(\d+(?:\.\d+)?)\s*元?',  # 100元-200元
            r'低于\s*(\d+(?:\.\d+)?)\s*元?',  # 低于100元
            r'高于\s*(\d+(?:\.\d+)?)\s*元?',  # 高于100元
            r'(\d+(?:\.\d+)?)\s*元以下',  # 100元以下
            r'(\d+(?:\.\d+)?)\s*元以上',  # 100元以上
        ]
        
        min_price = None
        max_price = None
        
        for pattern in price_patterns:
            matches = re.search(pattern, query)
            if matches:
                groups = matches.groups()
                if len(groups) == 2:  # 价格区间
                    min_price = float(groups[0])
                    max_price = float(groups[1])
                elif len(groups) == 1:  # 单个价格
                    price = float(groups[0])
                    if '低于' in pattern or '以下' in pattern:
                        max_price = price
                    elif '高于' in pattern or '以上' in pattern:
                        min_price = price
                break
        
        return min_price, max_price
    
    def search_products(
        self,
        products: List[Dict[str, Any]],
        query: str,
        filters: Optional[Dict[str, Any]] = None,
        limit: int = 20
    ) -> List[ProductSearchResult]:
        """搜索商品"""
        if not query or not products:
            return []
        
        # 提取价格信息
        min_price, max_price = self._extract_price_from_query(query)
        
        # 分词
        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []
        
        results = []
        
        for product in products:
            # 应用过滤器
            if filters and not self._apply_filters(product, filters):
                continue
            
            # 价格过滤
            if min_price is not None and float(product.get('price', 0)) < min_price:
                continue
            if max_price is not None and float(product.get('price', 0)) > max_price:
                continue
            
            # 计算相关性得分
            relevance_score = 0.0
            matched_fields = []
            
            # 搜索各个字段
            for field, weight in self.field_weights.items():
                field_value = product.get(field, "")
                
                if field == "tags" and isinstance(field_value, list):
                    field_value = " ".join(field_value)
                elif field == "specifications" and isinstance(field_value, dict):
                    field_value = " ".join([str(v) for v in field_value.values()])
                elif not isinstance(field_value, str):
                    field_value = str(field_value)
                
                similarity = self._calculate_text_similarity(query_tokens, field_value)
                if similarity > 0:
                    relevance_score += similarity * weight
                    matched_fields.append(field)
            
            # 确定匹配类型
            match_type = self._determine_match_type(relevance_score, matched_fields)
            
            if relevance_score > 0:
                result = ProductSearchResult(
                    product_id=product['id'],
                    relevance_score=relevance_score,
                    match_type=match_type,
                    matched_fields=matched_fields
                )
                results.append(result)
        
        # 按相关性得分排序
        results.sort(key=lambda x: x.relevance_score, reverse=True)
        
        return results[:limit]
    
    def _apply_filters(self, product: Dict[str, Any], filters: Dict[str, Any]) -> bool:
        """应用过滤条件"""
        if not filters:
            return True
        
        # 分类过滤
        if 'category' in filters and filters['category']:
            if product.get('category') != filters['category']:
                return False
        
        # 品牌过滤
        if 'brand' in filters and filters['brand']:
            if product.get('brand') != filters['brand']:
                return False
        
        # 价格范围过滤
        if 'min_price' in filters and filters['min_price'] is not None:
            if float(product.get('price', 0)) < float(filters['min_price']):
                return False
        
        if 'max_price' in filters and filters['max_price'] is not None:
            if float(product.get('price', 0)) > float(filters['max_price']):
                return False
        
        # 标签过滤
        if 'tags' in filters and filters['tags']:
            product_tags = product.get('tags', [])
            if not any(tag in product_tags for tag in filters['tags']):
                return False
        
        # 状态过滤
        if 'status' in filters and filters['status']:
            if product.get('status') != filters['status']:
                return False
        
        # 库存过滤
        if filters.get('in_stock_only', False):
            if product.get('stock_quantity', 0) <= 0:
                return False
        
        return True
    
    def _determine_match_type(self, score: float, matched_fields: List[str]) -> str:
        """确定匹配类型"""
        if 'name' in matched_fields and score > 0.8:
            return "exact_name"
        elif 'sku' in matched_fields:
            return "sku_match"
        elif score > 0.7:
            return "high_relevance"
        elif score > 0.4:
            return "medium_relevance"
        else:
            return "low_relevance"
    
    def get_search_suggestions(self, query: str, products: List[Dict[str, Any]]) -> List[str]:
        """获取搜索建议"""
        suggestions = set()
        query_lower = query.lower()
        
        for product in products:
            # 商品名称建议
            name = product.get('name', '')
            if query_lower in name.lower():
                suggestions.add(name)
            
            # 分类建议
            category = product.get('category', '')
            if category and query_lower in category.lower():
                suggestions.add(category)
            
            # 品牌建议
            brand = product.get('brand', '')
            if brand and query_lower in brand.lower():
                suggestions.add(brand)
            
            # 标签建议
            tags = product.get('tags', [])
            for tag in tags:
                if query_lower in tag.lower():
                    suggestions.add(tag)
        
        return list(suggestions)[:10]  # 返回前10个建议


class ProductRecommendationEngine:
    """商品推荐引擎"""
    
    def __init__(self):
        self.strategies = {
            "similar": self._similar_products,
            "popular": self._popular_products,
            "category_based": self._category_based,
            "price_based": self._price_based,
            "collaborative": self._collaborative_filtering,
            "content_based": self._content_based
        }
    
    def recommend_products(
        self,
        products: List[Dict[str, Any]],
        strategy: str = "similar",
        base_product_id: Optional[int] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        limit: int = 10,
        exclude_ids: Optional[List[int]] = None
    ) -> List[ProductRecommendation]:
        """推荐商品"""
        if strategy not in self.strategies:
            strategy = "similar"
        
        if exclude_ids is None:
            exclude_ids = []
        
        # 过滤排除的商品
        filtered_products = [p for p in products if p['id'] not in exclude_ids]
        
        # 执行推荐策略
        try:
            recommendations = self.strategies[strategy](
                filtered_products, base_product_id, user_preferences, limit
            )
            return recommendations[:limit]
        except Exception as e:
            api_logger.error(f"商品推荐失败: {e}")
            return []
    
    def _similar_products(
        self,
        products: List[Dict[str, Any]],
        base_product_id: Optional[int],
        user_preferences: Optional[Dict[str, Any]],
        limit: int
    ) -> List[ProductRecommendation]:
        """相似商品推荐"""
        if not base_product_id:
            return []
        
        base_product = next((p for p in products if p['id'] == base_product_id), None)
        if not base_product:
            return []
        
        recommendations = []
        
        for product in products:
            if product['id'] == base_product_id:
                continue
            
            similarity = self._calculate_product_similarity(base_product, product)
            if similarity > 0.3:  # 相似度阈值
                rec = ProductRecommendation(
                    product_id=product['id'],
                    score=similarity,
                    reason=f"与 {base_product['name']} 相似",
                    strategy="similar"
                )
                recommendations.append(rec)
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations
    
    def _popular_products(
        self,
        products: List[Dict[str, Any]],
        base_product_id: Optional[int],
        user_preferences: Optional[Dict[str, Any]],
        limit: int
    ) -> List[ProductRecommendation]:
        """热门商品推荐"""
        recommendations = []
        
        for product in products:
            # 计算热门度分数
            view_count = product.get('view_count', 0)
            sales_count = product.get('sales_count', 0)
            rating = product.get('rating', 0)
            
            popularity_score = (
                view_count * 0.3 +
                sales_count * 0.5 +
                rating * 20 * 0.2  # 评分乘以20是为了调整权重
            )
            
            if popularity_score > 0:
                rec = ProductRecommendation(
                    product_id=product['id'],
                    score=popularity_score,
                    reason="热门商品",
                    strategy="popular"
                )
                recommendations.append(rec)
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations
    
    def _category_based(
        self,
        products: List[Dict[str, Any]],
        base_product_id: Optional[int],
        user_preferences: Optional[Dict[str, Any]],
        limit: int
    ) -> List[ProductRecommendation]:
        """基于分类的推荐"""
        target_categories = []
        
        if base_product_id:
            base_product = next((p for p in products if p['id'] == base_product_id), None)
            if base_product:
                target_categories.append(base_product.get('category'))
        
        if user_preferences and 'preferred_categories' in user_preferences:
            target_categories.extend(user_preferences['preferred_categories'])
        
        if not target_categories:
            return []
        
        recommendations = []
        
        for product in products:
            if product.get('category') in target_categories:
                # 基于分类内的热门度排序
                score = (
                    product.get('view_count', 0) * 0.4 +
                    product.get('sales_count', 0) * 0.6
                )
                
                rec = ProductRecommendation(
                    product_id=product['id'],
                    score=score,
                    reason=f"同类商品: {product.get('category')}",
                    strategy="category_based"
                )
                recommendations.append(rec)
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations
    
    def _price_based(
        self,
        products: List[Dict[str, Any]],
        base_product_id: Optional[int],
        user_preferences: Optional[Dict[str, Any]],
        limit: int
    ) -> List[ProductRecommendation]:
        """基于价格的推荐"""
        target_price = None
        price_range = 0.2  # 价格浮动范围20%
        
        if base_product_id:
            base_product = next((p for p in products if p['id'] == base_product_id), None)
            if base_product:
                target_price = float(base_product.get('price', 0))
        
        if user_preferences and 'budget' in user_preferences:
            target_price = float(user_preferences['budget'])
        
        if not target_price:
            return []
        
        min_price = target_price * (1 - price_range)
        max_price = target_price * (1 + price_range)
        
        recommendations = []
        
        for product in products:
            price = float(product.get('price', 0))
            if min_price <= price <= max_price:
                # 价格越接近目标价格，得分越高
                price_diff = abs(price - target_price) / target_price
                score = 1.0 - price_diff
                
                rec = ProductRecommendation(
                    product_id=product['id'],
                    score=score,
                    reason=f"价格合适: ¥{price}",
                    strategy="price_based"
                )
                recommendations.append(rec)
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations
    
    def _collaborative_filtering(
        self,
        products: List[Dict[str, Any]],
        base_product_id: Optional[int],
        user_preferences: Optional[Dict[str, Any]],
        limit: int
    ) -> List[ProductRecommendation]:
        """协同过滤推荐"""
        # 简化的协同过滤实现
        # 在实际应用中，这里需要用户行为数据
        
        recommendations = []
        
        # 基于浏览和销售数据的简单协同过滤
        for product in products:
            # 模拟协同过滤得分
            cf_score = (
                product.get('view_count', 0) * 0.3 +
                product.get('sales_count', 0) * 0.7
            ) / 100  # 归一化
            
            rec = ProductRecommendation(
                product_id=product['id'],
                score=cf_score,
                reason="其他用户也喜欢",
                strategy="collaborative"
            )
            recommendations.append(rec)
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations
    
    def _content_based(
        self,
        products: List[Dict[str, Any]],
        base_product_id: Optional[int],
        user_preferences: Optional[Dict[str, Any]],
        limit: int
    ) -> List[ProductRecommendation]:
        """基于内容的推荐"""
        if not base_product_id:
            return []
        
        base_product = next((p for p in products if p['id'] == base_product_id), None)
        if not base_product:
            return []
        
        recommendations = []
        
        for product in products:
            if product['id'] == base_product_id:
                continue
            
            content_similarity = self._calculate_content_similarity(base_product, product)
            if content_similarity > 0.2:
                rec = ProductRecommendation(
                    product_id=product['id'],
                    score=content_similarity,
                    reason="内容相似",
                    strategy="content_based"
                )
                recommendations.append(rec)
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations
    
    def _calculate_product_similarity(
        self, 
        product1: Dict[str, Any], 
        product2: Dict[str, Any]
    ) -> float:
        """计算商品相似度"""
        similarity = 0.0
        
        # 分类相似度
        if product1.get('category') == product2.get('category'):
            similarity += 0.3
        
        # 品牌相似度
        if product1.get('brand') == product2.get('brand'):
            similarity += 0.2
        
        # 价格相似度
        price1 = float(product1.get('price', 0))
        price2 = float(product2.get('price', 0))
        if price1 > 0 and price2 > 0:
            price_diff = abs(price1 - price2) / max(price1, price2)
            price_similarity = max(0, 1 - price_diff)
            similarity += price_similarity * 0.2
        
        # 标签相似度
        tags1 = set(product1.get('tags', []))
        tags2 = set(product2.get('tags', []))
        if tags1 and tags2:
            tag_similarity = len(tags1 & tags2) / len(tags1 | tags2)
            similarity += tag_similarity * 0.3
        
        return min(1.0, similarity)
    
    def _calculate_content_similarity(
        self,
        product1: Dict[str, Any],
        product2: Dict[str, Any]
    ) -> float:
        """计算内容相似度"""
        # 基于商品描述和规格的相似度
        desc1 = product1.get('description', '')
        desc2 = product2.get('description', '')
        
        if not desc1 or not desc2:
            return 0.0
        
        # 简化的文本相似度计算
        search_engine = ProductSearchEngine()
        tokens1 = search_engine._tokenize(desc1)
        tokens2 = search_engine._tokenize(desc2)
        
        if not tokens1 or not tokens2:
            return 0.0
        
        set1 = set(tokens1)
        set2 = set(tokens2)
        
        intersection = set1 & set2
        union = set1 | set2
        
        return len(intersection) / len(union) if union else 0.0


# 全局实例
product_search_engine = ProductSearchEngine()
product_recommendation_engine = ProductRecommendationEngine()