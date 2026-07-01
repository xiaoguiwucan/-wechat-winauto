"""
FTS5搜索服务
"""
import sqlite3
import jieba
import re
from typing import List, Dict, Any, Optional
from collections import Counter

from config.logging import api_logger
from database.base import engine
from services.fts5_sync_service import fts5_sync_service


class FTS5SearchService:
    """FTS5搜索服务"""
    
    def __init__(self):
        self._ensure_fts_tables()
    
    def _get_sqlite_connection(self):
        """获取SQLite连接，用于FTS5操作"""
        api_logger.debug("获取SQLite连接")
        
        # 从SQLAlchemy引擎获取数据库URL
        db_url = str(engine.url)
        api_logger.debug(f"数据库URL: {db_url}")
        
        if db_url.startswith('sqlite:///'):
            # 去掉sqlite:///前缀，获取文件路径
            db_path = db_url.replace("sqlite:///", "")
            api_logger.debug(f"SQLite数据库路径: {db_path}")
            return sqlite3.connect(db_path)
        else:
            api_logger.error(f"不支持的数据库类型: {db_url}")
            raise ValueError("FTS5只支持SQLite数据库")
    
    def _ensure_fts_tables(self):
        """确保FTS5表存在"""
        api_logger.debug("确保FTS5表存在")
        fts5_sync_service.initialize_fts_tables()
        api_logger.debug("FTS5表初始化完成")
    
    def _clean_query_for_fts5(self, query: str) -> str:
        """清理查询字符串，使其适合FTS5搜索"""
        api_logger.debug(f"开始清理FTS5查询字符串: '{query}'")
        
        if not query:
            api_logger.debug("查询字符串为空，返回空字符串")
            return ""
        
        # 移除FTS5特殊字符和符号
        # FTS5不支持的特殊字符: @, #, $, %, ^, &, *, (, ), +, =, [, ], {, }, |, \, :, ;, ", ', <, >, ?, /, ~, `
        cleaned_query = re.sub(r'[@#$%^&*()+=\[\]{}|\\:;"\'<>?/~`]', ' ', query)
        api_logger.debug(f"移除特殊字符后: '{cleaned_query}'")
        
        # 移除多余的空白字符
        cleaned_query = re.sub(r'\s+', ' ', cleaned_query).strip()
        api_logger.debug(f"移除多余空白后: '{cleaned_query}'")
        
        # 如果清理后为空，返回原始查询的前几个字符
        if not cleaned_query:
            api_logger.debug("清理后为空，尝试保留字母、数字、中文字符")
            # 只保留字母、数字、中文字符
            cleaned_query = re.sub(r'[^\w\u4e00-\u9fa5]', ' ', query)
            cleaned_query = re.sub(r'\s+', ' ', cleaned_query).strip()
            api_logger.debug(f"最终清理结果: '{cleaned_query}'")
        
        api_logger.debug(f"FTS5查询清理完成: '{query}' -> '{cleaned_query}'")
        return cleaned_query
    
    def search_faqs_fts5(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """使用FTS5搜索FAQ"""
        api_logger.info(f"开始FTS5搜索FAQ，原始查询: '{query}', 限制: {limit}")
        
        try:
            # 清理查询字符串
            cleaned_query = self._clean_query_for_fts5(query)
            api_logger.info(f"FAQ搜索查询清理: '{query}' -> '{cleaned_query}'")
            
            if not cleaned_query:
                api_logger.warning(f"FTS5查询清理后为空，跳过FAQ搜索: '{query}'")
                return []
            
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            
            # 使用FTS5的bm25排序
            sql_query = '''
                SELECT id, question, answer, category,
                       bm25(faq_fts5) as relevance_score
                FROM faq_fts5
                WHERE faq_fts5 MATCH ?
                ORDER BY bm25(faq_fts5)
                LIMIT ?
            '''
            api_logger.info(f"执行FAQ搜索SQL: {sql_query} 参数: {cleaned_query}, {limit}")
            
            cursor.execute(sql_query, (cleaned_query, limit))
            
            results = cursor.fetchall()
            conn.close()
            
            api_logger.info(f"FAQ搜索完成，找到 {len(results)} 条结果")
            
            # 格式化结果
            formatted_results = []
            for row in results:
                formatted_results.append({
                    "id": row[0],
                    "question": row[1],
                    "answer": row[2], 
                    "category": row[3],
                    "relevance_score": abs(row[4])  # bm25是负数，转为正数
                })
                api_logger.debug(f"FAQ结果: ID={row[0]}, 问题='{row[1][:30]}...', 相关度={abs(row[4]):.3f}")
            
            return formatted_results
            
        except Exception as e:
            api_logger.error(f"FTS5搜索FAQ失败: {e}", exc_info=True)
            return []
    
    def search_faq_questions_fts5(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """使用FTS5只搜索FAQ的问题字段"""
        api_logger.info(f"开始FTS5搜索FAQ问题，原始查询: '{query}', 限制: {limit}")
        
        try:
            # 清理查询字符串
            cleaned_query = self._clean_query_for_fts5(query)
            api_logger.debug(f"FAQ问题搜索查询清理: '{query}' -> '{cleaned_query}'")
            
            if not cleaned_query:
                api_logger.warning(f"FTS5查询清理后为空，跳过FAQ问题搜索: '{query}'")
                return []
            
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            
            # 方案1: 正确的列搜索语法
            # 构建正确的FTS5查询格式: "question:搜索词"
            fts5_query = f"question:{cleaned_query}"
            
            sql_query = '''
                SELECT id, question, answer, category,
                    bm25(faq_fts5) as relevance_score
                FROM faq_fts5
                WHERE faq_fts5 MATCH ?
                ORDER BY bm25(faq_fts5)
                LIMIT ?
            '''
            api_logger.debug(f"执行FAQ问题搜索SQL: {sql_query} 参数: {fts5_query}, {limit}")
            
            cursor.execute(sql_query, (fts5_query, limit))
            results = cursor.fetchall()
            
            # 如果列搜索没有结果，尝试不指定列的搜索作为备选
            if not results:
                api_logger.info("列搜索无结果，尝试全文搜索作为备选")
                sql_query_fallback = '''
                    SELECT id, question, answer, category,
                        bm25(faq_fts5) as relevance_score
                    FROM faq_fts5
                    WHERE faq_fts5 MATCH ?
                    ORDER BY bm25(faq_fts5)
                    LIMIT ?
                '''
                cursor.execute(sql_query_fallback, (cleaned_query, limit))
                results = cursor.fetchall()
            
            conn.close()
            
            api_logger.info(f"FAQ问题搜索完成，找到 {len(results)} 条结果")
            
            # 格式化结果
            formatted_results = []
            for row in results:
                formatted_results.append({
                    "id": row[0],
                    "question": row[1],
                    "answer": row[2], 
                    "category": row[3],
                    "relevance_score": abs(row[4])  # bm25是负数，转为正数
                })
                api_logger.debug(f"FAQ问题结果: ID={row[0]}, 问题='{row[1][:30]}...', 相关度={abs(row[4]):.3f}")
            
            return formatted_results
            
        except Exception as e:
            api_logger.error(f"FTS5搜索FAQ问题失败: {e}", exc_info=True)
            return []
    
    def search_faq_questions_like(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """使用LIKE操作符搜索FAQ的问题字段（作为FTS5的备选方案）"""
        api_logger.info(f"开始LIKE搜索FAQ问题，原始查询: '{query}', 限制: {limit}")
        
        try:
            if not query:
                api_logger.warning("查询字符串为空，跳过FAQ问题搜索")
                return []
            
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            
            # 使用LIKE进行模糊搜索
            sql_query = '''
                SELECT id, question, answer, category, 1.0 as relevance_score
                FROM faq_fts5
                WHERE question LIKE ?
                ORDER BY id
                LIMIT ?
            '''
            
            # 构建LIKE查询模式
            like_pattern = f"%{query}%"
            api_logger.debug(f"执行FAQ问题LIKE搜索SQL: {sql_query} 参数: {like_pattern}, {limit}")
            
            cursor.execute(sql_query, (like_pattern, limit))
            
            results = cursor.fetchall()
            conn.close()
            
            api_logger.info(f"FAQ问题LIKE搜索完成，找到 {len(results)} 条结果")
            
            # 格式化结果
            formatted_results = []
            for row in results:
                formatted_results.append({
                    "id": row[0],
                    "question": row[1],
                    "answer": row[2], 
                    "category": row[3],
                    "relevance_score": row[4]  # 固定为1.0
                })
                api_logger.debug(f"FAQ问题LIKE结果: ID={row[0]}, 问题='{row[1][:30]}...'")
            
            return formatted_results
            
        except Exception as e:
            api_logger.error(f"LIKE搜索FAQ问题失败: {e}", exc_info=True)
            return []
    
    def search_faq_questions_simple(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """使用简单策略搜索FAQ问题（解决中文分词问题）"""
        api_logger.info(f"开始简单搜索FAQ问题，原始查询: '{query}', 限制: {limit}")
        
        try:
            if not query:
                api_logger.warning("查询字符串为空，跳过FAQ问题搜索")
                return []
            
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            
            # 使用多种搜索策略
            results = []
            
            # 策略1: 精确匹配
            cursor.execute('''
                SELECT id, question, answer, category, 1.0 as relevance_score
                FROM faq_fts5
                WHERE question = ?
                ORDER BY id
                LIMIT ?
            ''', (query, limit))
            exact_results = cursor.fetchall()
            results.extend(exact_results)
            api_logger.debug(f"精确匹配找到 {len(exact_results)} 条结果")
            
            # 策略2: 包含匹配（如果精确匹配不够）
            if len(results) < limit:
                remaining_limit = limit - len(results)
                cursor.execute('''
                    SELECT id, question, answer, category, 0.8 as relevance_score
                    FROM faq_fts5
                    WHERE question LIKE ? AND question != ?
                    ORDER BY id
                    LIMIT ?
                ''', (f"%{query}%", query, remaining_limit))
                contains_results = cursor.fetchall()
                results.extend(contains_results)
                api_logger.debug(f"包含匹配找到 {len(contains_results)} 条结果")
            
            # 策略3: 关键词匹配（如果还不够）
            if len(results) < limit:
                remaining_limit = limit - len(results)
                # 使用jieba分词
                import jieba
                keywords = jieba.lcut(query)
                keywords = [kw for kw in keywords if len(kw) > 1]
                
                if keywords:
                    # 构建关键词搜索条件
                    keyword_conditions = []
                    keyword_params = []
                    for keyword in keywords:
                        keyword_conditions.append("question LIKE ?")
                        keyword_params.append(f"%{keyword}%")
                    
                    keyword_sql = " OR ".join(keyword_conditions)
                    cursor.execute(f'''
                        SELECT id, question, answer, category, 0.6 as relevance_score
                        FROM faq_fts5
                        WHERE {keyword_sql}
                        ORDER BY id
                        LIMIT ?
                    ''', keyword_params + [remaining_limit])
                    keyword_results = cursor.fetchall()
                    results.extend(keyword_results)
                    api_logger.debug(f"关键词匹配找到 {len(keyword_results)} 条结果")
            
            conn.close()
            
            api_logger.info(f"简单搜索完成，找到 {len(results)} 条结果")
            
            # 格式化结果
            formatted_results = []
            for row in results:
                formatted_results.append({
                    "id": row[0],
                    "question": row[1],
                    "answer": row[2], 
                    "category": row[3],
                    "relevance_score": row[4]
                })
                api_logger.debug(f"简单搜索结果: ID={row[0]}, 问题='{row[1][:30]}...', 相关度={row[4]:.3f}")
            
            return formatted_results
            
        except Exception as e:
            api_logger.error(f"简单搜索FAQ问题失败: {e}", exc_info=True)
            return []
    
    def search_products_fts5(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """使用FTS5搜索产品"""
        api_logger.info(f"开始FTS5搜索产品，原始查询: '{query}', 限制: {limit}")
        
        try:
            # 清理查询字符串
            cleaned_query = self._clean_query_for_fts5(query)
            api_logger.debug(f"产品搜索查询清理: '{query}' -> '{cleaned_query}'")
            
            if not cleaned_query:
                api_logger.warning(f"FTS5查询清理后为空，跳过产品搜索: '{query}'")
                return []
            
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            
            # 使用FTS5的bm25排序
            sql_query = '''
                SELECT id, name, description, category, brand,
                       bm25(product_fts5) as relevance_score
                FROM product_fts5
                WHERE product_fts5 MATCH ?
                ORDER BY bm25(product_fts5)
                LIMIT ?
            '''
            api_logger.debug(f"执行产品搜索SQL: {sql_query} 参数: {cleaned_query}, {limit}")
            
            cursor.execute(sql_query, (cleaned_query, limit))
            
            results = cursor.fetchall()
            conn.close()
            
            api_logger.info(f"产品搜索完成，找到 {len(results)} 条结果")
            
            # 格式化结果
            formatted_results = []
            for row in results:
                formatted_results.append({
                    "id": row[0],
                    "name": row[1],
                    "description": row[2],
                    "category": row[3],
                    "brand": row[4],
                    "relevance_score": abs(row[5])  # bm25是负数，转为正数
                })
                api_logger.debug(f"产品结果: ID={row[0]}, 名称='{row[1]}', 相关度={abs(row[5]):.3f}")
            
            return formatted_results
            
        except Exception as e:
            api_logger.error(f"FTS5搜索产品失败: {e}", exc_info=True)
            return []
    
    def extract_keywords(self, text: str) -> List[str]:
        """提取关键词"""
        api_logger.info(f"开始提取关键词，文本: '{text}'")
        
        if not text:
            api_logger.info("文本为空，返回空关键词列表")
            return []
        
        # 使用jieba分词
        words = jieba.lcut(text)
        api_logger.info(f"jieba分词结果: {words}")
        
        # 过滤停用词和短词
        keywords = []
        for word in words:
            if (len(word) > 1 and 
                not re.match(r'^[^\u4e00-\u9fa5a-zA-Z0-9]+$', word)):
                keywords.append(word)
        
        api_logger.info(f"过滤后的关键词: {keywords}")
        result = keywords[:10]  # 最多取10个关键词
        api_logger.info(f"关键词提取完成，最终关键词: {result}")
        
        return result
    
    def search_with_keywords(self, query: str, limit: int = 10) -> Dict[str, List[Dict[str, Any]]]:
        """使用关键词搜索FAQ和产品"""
        api_logger.info(f"开始关键词搜索，原始查询: '{query}', 限制: {limit}")
        
        # 提取关键词
        keywords = self.extract_keywords(query)
        
        # 构建搜索查询 - 使用OR连接多个关键词
        if keywords and len(keywords) > 1:
            search_query = " OR ".join(keywords)
            api_logger.info(f"多关键词搜索，使用OR连接: '{search_query}'")
        else:
            search_query = " ".join(keywords) if keywords else query
            api_logger.info(f"单关键词或无关键词，使用原始查询: '{search_query}'")
        
        # 搜索FAQ和产品
        api_logger.info(f"开始搜索FAQ，查询: '{search_query}'")
        faq_results = self.search_faqs_fts5(search_query, limit)
        
        api_logger.info(f"开始搜索产品，查询: '{search_query}'")
        product_results = self.search_products_fts5(search_query, limit)
        
        result = {
            "faqs": faq_results,
            "products": product_results,
            "keywords": keywords
        }
        
        api_logger.info(f"关键词搜索完成，FAQ结果: {len(faq_results)}条，产品结果: {len(product_results)}条")
        api_logger.debug(f"搜索统计 - FAQ: {len(faq_results)}条, 产品: {len(product_results)}条, 关键词: {keywords}")
        
        return result


# 全局实例
fts5_search_service = FTS5SearchService()