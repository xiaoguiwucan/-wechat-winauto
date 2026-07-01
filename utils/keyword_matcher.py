"""
关键词匹配引擎
"""
import re
import time
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
import jieba

from config.logging import api_logger


class MatchType(str, Enum):
    """匹配类型"""
    EXACT = "exact"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    REGEX = "regex"


@dataclass
class KeywordRule:
    """关键词规则"""
    id: int
    keyword: str
    match_type: MatchType
    reply_type: str
    reply_content: str
    priority: int
    is_case_sensitive: bool
    enabled: bool
    groups: List[str]
    tags: List[str]


@dataclass
class MatchResult:
    """匹配结果"""
    keyword_id: int
    keyword: str
    match_type: str
    reply_type: str
    reply_content: str
    priority: int
    matched_text: str
    confidence: float
    match_start: int = 0
    match_end: int = 0


class KeywordMatcher:
    """关键词匹配器"""
    
    def __init__(self):
        self.rules: List[KeywordRule] = []
        self.compiled_patterns: Dict[int, re.Pattern] = {}
        self.case_sensitive_cache: Dict[str, bool] = {}
        
    def load_rules(self, rules: List[Dict[str, Any]]):
        """加载关键词规则"""
        self.rules = []
        self.compiled_patterns = {}
        
        for rule_data in rules:
            if not rule_data.get('enabled', True):
                continue
                
            try:
                rule = KeywordRule(
                    id=rule_data['id'],
                    keyword=rule_data['keyword'],
                    match_type=MatchType(rule_data.get('match_type', 'contains')),
                    reply_type=rule_data.get('reply_type', 'text'),
                    reply_content=rule_data['reply_content'],
                    priority=rule_data.get('priority', 0),
                    is_case_sensitive=rule_data.get('is_case_sensitive', False),
                    enabled=rule_data.get('enabled', True),
                    groups=rule_data.get('groups', []),
                    tags=rule_data.get('tags', [])
                )
                
                self.rules.append(rule)
                
                # 预编译正则表达式
                if rule.match_type == MatchType.REGEX:
                    try:
                        flags = 0 if rule.is_case_sensitive else re.IGNORECASE
                        pattern = re.compile(rule.keyword, flags)
                        self.compiled_patterns[rule.id] = pattern
                    except re.error as e:
                        api_logger.warning(f"关键词规则 {rule.id} 正则表达式编译失败: {e}")
                        continue
                        
            except Exception as e:
                api_logger.error(f"加载关键词规则失败: {e}")
                continue
        
        # 按优先级排序
        self.rules.sort(key=lambda x: x.priority, reverse=True)
        
        api_logger.info(f"加载了 {len(self.rules)} 个关键词规则")
    
    def match_text(
        self,
        text: str,
        group_name: Optional[str] = None,
        group_names: Optional[List[str]] = None,
        limit: int = 5
    ) -> List[MatchResult]:
        """匹配文本。群组：若传 group_names，规则通过当「无 rule.groups」或「任一名在 rule.groups」；否则沿用单 group_name 逻辑。"""
        if not text or not self.rules:
            return []
        
        matches = []
        effective_names: Optional[List[str]] = group_names if group_names else ([group_name] if group_name else None)
        
        for rule in self.rules:
            # 检查群组限制：有有效群组名且规则限定了群组时，任一名在 rule.groups 即通过
            if effective_names and rule.groups and not any(g in rule.groups for g in effective_names):
                continue
            
            # 执行匹配
            match_result = self._match_single_rule(text, rule)
            if match_result:
                matches.append(match_result)
                
                # 达到限制数量就退出
                if len(matches) >= limit:
                    break
        
        return matches
    
    def _match_single_rule(self, text: str, rule: KeywordRule) -> Optional[MatchResult]:
        """匹配单个规则"""
        try:
            # 处理大小写
            search_text = text if rule.is_case_sensitive else text.lower()
            search_keyword = rule.keyword if rule.is_case_sensitive else rule.keyword.lower()
            
            matched_text = ""
            confidence = 0.0
            match_start = 0
            match_end = 0
            
            if rule.match_type == MatchType.EXACT:
                if search_text == search_keyword:
                    matched_text = text
                    confidence = 1.0
                    match_start = 0
                    match_end = len(text)
                else:
                    return None
                    
            elif rule.match_type == MatchType.CONTAINS:
                if search_keyword in search_text:
                    # 找到匹配位置
                    start_pos = search_text.find(search_keyword)
                    if start_pos >= 0:
                        match_start = start_pos
                        match_end = start_pos + len(search_keyword)
                        matched_text = text[match_start:match_end]
                        confidence = len(search_keyword) / len(search_text)
                    else:
                        return None
                else:
                    return None
                    
            elif rule.match_type == MatchType.STARTS_WITH:
                if search_text.startswith(search_keyword):
                    matched_text = text[:len(search_keyword)]
                    confidence = len(search_keyword) / len(search_text)
                    match_start = 0
                    match_end = len(search_keyword)
                else:
                    return None
                    
            elif rule.match_type == MatchType.ENDS_WITH:
                if search_text.endswith(search_keyword):
                    start_pos = len(text) - len(search_keyword)
                    matched_text = text[start_pos:]
                    confidence = len(search_keyword) / len(search_text)
                    match_start = start_pos
                    match_end = len(text)
                else:
                    return None
                    
            elif rule.match_type == MatchType.REGEX:
                pattern = self.compiled_patterns.get(rule.id)
                if not pattern:
                    return None
                
                match = pattern.search(text)
                if match:
                    matched_text = match.group()
                    confidence = len(matched_text) / len(text)
                    match_start = match.start()
                    match_end = match.end()
                else:
                    return None
            
            else:
                return None
            
            # 创建匹配结果
            return MatchResult(
                keyword_id=rule.id,
                keyword=rule.keyword,
                match_type=rule.match_type.value,
                reply_type=rule.reply_type,
                reply_content=rule.reply_content,
                priority=rule.priority,
                matched_text=matched_text,
                confidence=confidence,
                match_start=match_start,
                match_end=match_end
            )
            
        except Exception as e:
            api_logger.error(f"匹配关键词规则 {rule.id} 时发生错误: {e}")
            return None
    
    def get_best_match(
        self,
        text: str,
        group_name: Optional[str] = None
    ) -> Optional[MatchResult]:
        """获取最佳匹配"""
        matches = self.match_text(text, group_name, limit=1)
        return matches[0] if matches else None
    
    def explain_match(self, text: str, rule_id: int) -> Dict[str, Any]:
        """解释匹配结果"""
        rule = next((r for r in self.rules if r.id == rule_id), None)
        if not rule:
            return {"error": "规则不存在"}
        
        result = self._match_single_rule(text, rule)
        
        explanation = {
            "text": text,
            "rule_id": rule_id,
            "keyword": rule.keyword,
            "match_type": rule.match_type.value,
            "is_case_sensitive": rule.is_case_sensitive,
            "priority": rule.priority,
            "matched": result is not None
        }
        
        if result:
            explanation.update({
                "matched_text": result.matched_text,
                "confidence": result.confidence,
                "match_position": f"{result.match_start}-{result.match_end}"
            })
        
        return explanation
    
    def batch_match(
        self,
        texts: List[str],
        group_name: Optional[str] = None,
        limit_per_text: int = 5
    ) -> List[Dict[str, Any]]:
        """批量匹配"""
        results = []
        
        for text in texts:
            matches = self.match_text(text, group_name, limit_per_text)
            results.append({
                "text": text,
                "matches": [self._match_result_to_dict(m) for m in matches],
                "match_count": len(matches),
                "best_match": self._match_result_to_dict(matches[0]) if matches else None
            })
        
        return results
    
    def _match_result_to_dict(self, match_result: MatchResult) -> Dict[str, Any]:
        """将匹配结果转换为字典"""
        return {
            "keyword_id": match_result.keyword_id,
            "keyword": match_result.keyword,
            "match_type": match_result.match_type,
            "reply_type": match_result.reply_type,
            "reply_content": match_result.reply_content,
            "priority": match_result.priority,
            "matched_text": match_result.matched_text,
            "confidence": match_result.confidence,
            "match_start": match_result.match_start,
            "match_end": match_result.match_end
        }
    
    def get_statistics(self) -> Dict[str, Any]:
        """获取匹配器统计信息"""
        if not self.rules:
            return {
                "total_rules": 0,
                "enabled_rules": 0,
                "match_type_distribution": {},
                "priority_distribution": {},
                "groups_count": 0
            }
        
        enabled_rules = [r for r in self.rules if r.enabled]
        
        match_type_dist = {}
        priority_dist = {}
        all_groups = set()
        
        for rule in enabled_rules:
            # 匹配类型分布
            match_type = rule.match_type.value
            match_type_dist[match_type] = match_type_dist.get(match_type, 0) + 1
            
            # 优先级分布
            priority = rule.priority
            priority_dist[priority] = priority_dist.get(priority, 0) + 1
            
            # 群组统计
            all_groups.update(rule.groups)
        
        return {
            "total_rules": len(self.rules),
            "enabled_rules": len(enabled_rules),
            "match_type_distribution": match_type_dist,
            "priority_distribution": priority_dist,
            "groups_count": len(all_groups),
            "compiled_patterns": len(self.compiled_patterns)
        }


class AdvancedKeywordMatcher(KeywordMatcher):
    """高级关键词匹配器"""
    
    def __init__(self):
        super().__init__()
        self.word_segmentation_enabled = True
        self.fuzzy_match_enabled = False
        self.fuzzy_threshold = 0.8
    
    def enable_word_segmentation(self, enabled: bool = True):
        """启用/禁用分词匹配"""
        self.word_segmentation_enabled = enabled
    
    def enable_fuzzy_match(self, enabled: bool = True, threshold: float = 0.8):
        """启用/禁用模糊匹配"""
        self.fuzzy_match_enabled = enabled
        self.fuzzy_threshold = threshold
    
    def _segment_text(self, text: str) -> List[str]:
        """文本分词"""
        if not self.word_segmentation_enabled:
            return [text]
        
        try:
            words = jieba.lcut(text)
            return [word.strip() for word in words if word.strip()]
        except Exception as e:
            api_logger.warning(f"文本分词失败: {e}")
            return [text]
    
    def _fuzzy_match(self, text: str, keyword: str, threshold: float) -> Optional[float]:
        """模糊匹配"""
        if not self.fuzzy_match_enabled:
            return None
        
        try:
            # 简单的编辑距离相似度
            from difflib import SequenceMatcher
            similarity = SequenceMatcher(None, text, keyword).ratio()
            return similarity if similarity >= threshold else None
        except Exception as e:
            api_logger.warning(f"模糊匹配失败: {e}")
            return None
    
    def _match_single_rule(self, text: str, rule: KeywordRule) -> Optional[MatchResult]:
        """重写匹配逻辑，支持分词和模糊匹配"""
        # 先尝试基础匹配
        basic_match = super()._match_single_rule(text, rule)
        if basic_match:
            return basic_match
        
        # 如果基础匹配失败，尝试高级匹配
        if rule.match_type == MatchType.CONTAINS and self.word_segmentation_enabled:
            return self._word_based_match(text, rule)
        
        if self.fuzzy_match_enabled:
            return self._fuzzy_based_match(text, rule)
        
        return None
    
    def _word_based_match(self, text: str, rule: KeywordRule) -> Optional[MatchResult]:
        """基于分词的匹配"""
        words = self._segment_text(text)
        search_keyword = rule.keyword if rule.is_case_sensitive else rule.keyword.lower()
        
        for word in words:
            search_word = word if rule.is_case_sensitive else word.lower()
            
            if search_keyword in search_word:
                return MatchResult(
                    keyword_id=rule.id,
                    keyword=rule.keyword,
                    match_type=f"{rule.match_type.value}_word",
                    reply_type=rule.reply_type,
                    reply_content=rule.reply_content,
                    priority=rule.priority,
                    matched_text=word,
                    confidence=len(search_keyword) / len(search_word)
                )
        
        return None
    
    def _fuzzy_based_match(self, text: str, rule: KeywordRule) -> Optional[MatchResult]:
        """基于模糊匹配的匹配"""
        search_text = text if rule.is_case_sensitive else text.lower()
        search_keyword = rule.keyword if rule.is_case_sensitive else rule.keyword.lower()
        
        similarity = self._fuzzy_match(search_text, search_keyword, self.fuzzy_threshold)
        if similarity:
            return MatchResult(
                keyword_id=rule.id,
                keyword=rule.keyword,
                match_type=f"{rule.match_type.value}_fuzzy",
                reply_type=rule.reply_type,
                reply_content=rule.reply_content,
                priority=rule.priority,
                matched_text=text,
                confidence=similarity
            )
        
        return None


# 全局匹配器实例
keyword_matcher = KeywordMatcher()
advanced_keyword_matcher = AdvancedKeywordMatcher()


class KeywordMatchCache:
    """关键词匹配缓存"""
    
    def __init__(self, max_size: int = 1000, expire_seconds: int = 300):
        self.cache: Dict[str, Tuple[List[MatchResult], float]] = {}
        self.max_size = max_size
        self.expire_seconds = expire_seconds
    
    def get(self, text: str, group_name: str = "") -> Optional[List[MatchResult]]:
        """获取缓存"""
        cache_key = f"{text}:{group_name}"
        if cache_key in self.cache:
            results, timestamp = self.cache[cache_key]
            if time.time() - timestamp < self.expire_seconds:
                return results
            else:
                del self.cache[cache_key]
        return None
    
    def set(self, text: str, group_name: str, results: List[MatchResult]):
        """设置缓存"""
        if len(self.cache) >= self.max_size:
            # 删除最旧的缓存
            oldest_key = min(self.cache.keys(), key=lambda k: self.cache[k][1])
            del self.cache[oldest_key]
        
        cache_key = f"{text}:{group_name}"
        self.cache[cache_key] = (results, time.time())
    
    def clear(self):
        """清空缓存"""
        self.cache.clear()
    
    def get_stats(self) -> Dict[str, Any]:
        """获取缓存统计"""
        return {
            "cache_size": len(self.cache),
            "max_size": self.max_size,
            "expire_seconds": self.expire_seconds
        }


# 全局缓存实例
match_cache = KeywordMatchCache()