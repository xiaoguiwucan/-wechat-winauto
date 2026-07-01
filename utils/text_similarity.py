"""
文本相似度计算工具
"""
import re
import jieba
from typing import List, Tuple, Set
from difflib import SequenceMatcher
from collections import Counter
import math


class TextSimilarity:
    """文本相似度计算器"""
    
    def __init__(self):
        """初始化"""
        self.stop_words = self._load_stop_words()
    
    def _load_stop_words(self) -> Set[str]:
        """加载停用词"""
        # 常见中文停用词
        stop_words = {
            "的", "了", "是", "在", "我", "你", "他", "她", "它", "们", "这", "那",
            "有", "为", "与", "和", "或", "但", "因", "由", "对", "从", "以", "到",
            "上", "下", "中", "内", "外", "前", "后", "左", "右", "东", "西", "南", "北",
            "大", "小", "多", "少", "高", "低", "长", "短", "好", "坏", "新", "旧",
            "要", "会", "能", "可", "应", "该", "将", "把", "被", "让", "使", "给",
            "说", "看", "听", "想", "知", "道", "来", "去", "回", "过", "出", "入",
            "呢", "吗", "吧", "啊", "呀", "哦", "嗯", "咯", "什么", "怎么", "为什么",
            "？", "！", "。", "，", "；", "：", """, """, "'", "'", "（", "）", 
            "【", "】", "《", "》", "、", "—", "…", " ", "\t", "\n", "\r"
        }
        return stop_words
    
    def preprocess_text(self, text: str) -> List[str]:
        """预处理文本"""
        if not text:
            return []
        
        # 转小写
        text = text.lower()
        
        # 去除标点符号和特殊字符
        text = re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9]', ' ', text)
        
        # 分词
        words = jieba.lcut(text)
        
        # 去除停用词和空词
        words = [word.strip() for word in words if word.strip() and word not in self.stop_words]
        
        return words
    
    def cosine_similarity(self, text1: str, text2: str) -> float:
        """余弦相似度"""
        words1 = self.preprocess_text(text1)
        words2 = self.preprocess_text(text2)
        
        if not words1 or not words2:
            return 0.0
        
        # 构建词频向量
        counter1 = Counter(words1)
        counter2 = Counter(words2)
        
        # 获取所有词汇
        all_words = set(counter1.keys()) | set(counter2.keys())
        
        # 构建向量
        vector1 = [counter1.get(word, 0) for word in all_words]
        vector2 = [counter2.get(word, 0) for word in all_words]
        
        # 计算余弦相似度
        dot_product = sum(a * b for a, b in zip(vector1, vector2))
        magnitude1 = math.sqrt(sum(a * a for a in vector1))
        magnitude2 = math.sqrt(sum(a * a for a in vector2))
        
        if magnitude1 == 0 or magnitude2 == 0:
            return 0.0
        
        return dot_product / (magnitude1 * magnitude2)
    
    def jaccard_similarity(self, text1: str, text2: str) -> float:
        """Jaccard相似度"""
        words1 = set(self.preprocess_text(text1))
        words2 = set(self.preprocess_text(text2))
        
        if not words1 or not words2:
            return 0.0
        
        intersection = words1 & words2
        union = words1 | words2
        
        return len(intersection) / len(union) if union else 0.0
    
    def edit_distance_similarity(self, text1: str, text2: str) -> float:
        """编辑距离相似度"""
        if not text1 or not text2:
            return 0.0
        
        # 使用SequenceMatcher计算相似度
        return SequenceMatcher(None, text1, text2).ratio()
    
    def keyword_match_score(self, text: str, keywords: List[str]) -> float:
        """关键词匹配得分"""
        if not keywords:
            return 0.0
        
        words = self.preprocess_text(text)
        if not words:
            return 0.0
        
        # 预处理关键词
        processed_keywords = []
        for keyword in keywords:
            processed_keywords.extend(self.preprocess_text(keyword))
        
        if not processed_keywords:
            return 0.0
        
        # 计算匹配的关键词数量
        matched_count = sum(1 for word in words if word in processed_keywords)
        
        # 返回匹配比例
        return matched_count / len(processed_keywords)
    
    def comprehensive_similarity(
        self, 
        query: str, 
        question: str, 
        keywords: List[str] = None,
        weights: dict = None
    ) -> float:
        """综合相似度计算"""
        from config.logging import api_logger
        
        if weights is None:
            weights = {
                "cosine": 0.4,
                "jaccard": 0.3,
                "edit_distance": 0.2,
                "keyword": 0.1
            }
        
        api_logger.debug(f"计算综合相似度 - 查询: '{query[:30]}{'...' if len(query) > 30 else ''}', 问题: '{question[:30]}{'...' if len(question) > 30 else ''}'")
        
        # 计算各种相似度
        cosine_sim = self.cosine_similarity(query, question)
        jaccard_sim = self.jaccard_similarity(query, question)
        edit_sim = self.edit_distance_similarity(query, question)
        
        # 关键词匹配得分
        keyword_score = 0.0
        if keywords:
            keyword_score = self.keyword_match_score(query, keywords)
        
        api_logger.debug(f"相似度分解 - 余弦: {cosine_sim:.3f}, Jaccard: {jaccard_sim:.3f}, 编辑距离: {edit_sim:.3f}, 关键词: {keyword_score:.3f}")
        
        # 加权平均
        total_weight = sum(weights.values())
        if total_weight == 0:
            api_logger.warning("权重总和为0，返回相似度0")
            return 0.0
        
        similarity = (
            cosine_sim * weights.get("cosine", 0) +
            jaccard_sim * weights.get("jaccard", 0) +
            edit_sim * weights.get("edit_distance", 0) +
            keyword_score * weights.get("keyword", 0)
        ) / total_weight
        
        final_similarity = min(1.0, max(0.0, similarity))
        api_logger.debug(f"综合相似度: {final_similarity:.3f}")
        
        return final_similarity
    
    def find_best_matches(
        self,
        query: str,
        candidates: List[Tuple[str, List[str]]],  # (question, keywords)
        top_k: int = 5,
        threshold: float = 0.6
    ) -> List[Tuple[int, float]]:
        """找到最佳匹配"""
        from config.logging import api_logger
        
        api_logger.info(f"开始计算相似度 - 查询: '{query}', 候选数量: {len(candidates)}, 阈值: {threshold}")
        
        similarities = []
        
        for i, (question, keywords) in enumerate(candidates):
            api_logger.debug(f"计算候选 {i+1} 相似度: '{question[:30]}{'...' if len(question) > 30 else ''}'")
            
            similarity = self.comprehensive_similarity(query, question, keywords)
            
            api_logger.debug(f"候选 {i+1} 相似度: {similarity:.3f} {'✓' if similarity >= threshold else '✗'}")
            
            if similarity >= threshold:
                similarities.append((i, similarity))
                api_logger.info(f"候选 {i+1} 通过阈值检查 - 相似度: {similarity:.3f}")
        
        api_logger.info(f"相似度计算完成 - 通过阈值: {len(similarities)}/{len(candidates)}")
        
        # 按相似度降序排序
        similarities.sort(key=lambda x: x[1], reverse=True)
        
        result = similarities[:top_k]
        api_logger.info(f"返回前 {len(result)} 个最佳匹配")
        
        return result


class FAQMatcher:
    """FAQ匹配器"""
    
    def __init__(self):
        self.similarity_calculator = TextSimilarity()
    
    def match_faq(
        self,
        query: str,
        faqs: List[dict],
        threshold: float = 0.6,
        top_k: int = 5
    ) -> List[dict]:
        """匹配FAQ"""
        from config.logging import api_logger
        
        api_logger.info(f"FAQ匹配器开始工作 - 查询: '{query}', 阈值: {threshold}, 候选数量: {len(faqs)}")
        
        if not query or not faqs:
            api_logger.warning("FAQ匹配器: 查询或候选FAQ为空")
            return []
        
        # 准备候选数据
        candidates = []
        for i, faq in enumerate(faqs):
            question = faq.get("question", "")
            keywords = faq.get("keywords", [])
            candidates.append((question, keywords))
            api_logger.debug(f"候选FAQ {i+1}: '{question[:50]}{'...' if len(question) > 50 else ''}', 关键词: {keywords}")
        
        api_logger.info(f"准备完成 {len(candidates)} 个候选FAQ")
        
        # 找到最佳匹配
        api_logger.info("开始计算相似度...")
        matches = self.similarity_calculator.find_best_matches(
            query, candidates, top_k, threshold
        )
        
        api_logger.info(f"相似度计算完成 - 找到 {len(matches)} 个超过阈值的匹配")
        
        # 构建结果
        results = []
        for i, (idx, similarity) in enumerate(matches):
            faq = faqs[idx]
            
            # 计算置信度
            confidence = self._calculate_confidence(similarity, faq.get("priority", False))
            
            result = {
                "faq_id": faq.get("id"),
                "question": faq.get("question"),
                "answer": faq.get("answer"),
                "similarity": similarity,
                "confidence": confidence,
                "match_type": self._determine_match_type(similarity),
                "category": faq.get("category"),
                "keywords": faq.get("keywords", [])
            }
            results.append(result)
            
            api_logger.info(f"匹配结果 {i+1}: FAQ ID={faq.get('id')}, 相似度={similarity:.3f}, 置信度={confidence:.3f}, 类型={result['match_type']}")
            api_logger.debug(f"问题: '{faq.get('question')}'")
            api_logger.debug(f"关键词: {faq.get('keywords', [])}")
        
        return results
    
    def _calculate_confidence(self, similarity: float, is_priority: bool = False) -> float:
        """计算置信度"""
        confidence = similarity
        
        # 优先级FAQ提升置信度
        if is_priority:
            confidence = min(1.0, confidence * 1.1)
        
        return confidence
    
    def _determine_match_type(self, similarity: float) -> str:
        """确定匹配类型"""
        if similarity >= 0.9:
            return "exact"
        elif similarity >= 0.7:
            return "high"
        elif similarity >= 0.5:
            return "medium"
        else:
            return "low"
    
    def explain_match(self, query: str, faq: dict) -> dict:
        """解释匹配结果"""
        question = faq.get("question", "")
        keywords = faq.get("keywords", [])
        
        # 计算各种相似度
        cosine_sim = self.similarity_calculator.cosine_similarity(query, question)
        jaccard_sim = self.similarity_calculator.jaccard_similarity(query, question)
        edit_sim = self.similarity_calculator.edit_distance_similarity(query, question)
        keyword_score = self.similarity_calculator.keyword_match_score(query, keywords)
        
        return {
            "query": query,
            "question": question,
            "cosine_similarity": cosine_sim,
            "jaccard_similarity": jaccard_sim,
            "edit_distance_similarity": edit_sim,
            "keyword_match_score": keyword_score,
            "matched_keywords": self._find_matched_keywords(query, keywords)
        }
    
    def _find_matched_keywords(self, query: str, keywords: List[str]) -> List[str]:
        """找到匹配的关键词"""
        query_words = set(self.similarity_calculator.preprocess_text(query))
        matched = []
        
        for keyword in keywords:
            keyword_words = set(self.similarity_calculator.preprocess_text(keyword))
            if query_words & keyword_words:  # 有交集
                matched.append(keyword)
        
        return matched


# 全局实例
text_similarity = TextSimilarity()
faq_matcher = FAQMatcher()