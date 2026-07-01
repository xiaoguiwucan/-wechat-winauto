"""
FTS5同步服务
"""
import sqlite3
import threading
import queue
import time
import jieba
from typing import Optional, List, Dict, Any
from datetime import datetime

from config.logging import api_logger
from database.base import engine, SessionLocal
from models.faq import FAQ
from models.product import Product


class FTS5SyncService:
    """FTS5同步服务"""
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if not hasattr(self, '_initialized'):
            self._initialized = True
            self.sync_queue = queue.Queue()
            self.running = False
            self.worker_thread = None
            self._start_worker()
    
    def _segment_text(self, text: str) -> str:
        """使用jieba对文本进行分词"""
        if not text:
            return ""
        # 使用jieba进行分词，并过滤掉停用词和单字符
        words = jieba.cut(text)
        # 过滤掉单字符和空白字符
        filtered_words = [word.strip() for word in words if len(word.strip()) > 1]
        return " ".join(filtered_words)
    
    def _start_worker(self):
        """启动工作线程"""
        if not self.running:
            self.running = True
            self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
            self.worker_thread.start()
            api_logger.info("FTS5同步服务已启动")
    
    def _worker_loop(self):
        """工作线程循环"""
        while self.running:
            try:
                task = self.sync_queue.get(timeout=1)
                if task is None:
                    break
                
                task_type, task_id = task
                if task_type == "faq":
                    self._sync_faq(task_id)
                elif task_type == "product":
                    self._sync_product(task_id)
                    
            except queue.Empty:
                continue
            except Exception as e:
                api_logger.error(f"FTS5同步任务执行失败: {e}")
    
    def _get_sqlite_connection(self):
        """获取SQLite连接，用于FTS5操作"""
        # 从SQLAlchemy引擎获取数据库URL
        db_url = str(engine.url)
        if db_url.startswith('sqlite:///'):
            # 去掉sqlite:///前缀，获取文件路径
            db_path = db_url.replace("sqlite:///", "")
            return sqlite3.connect(db_path)
        else:
            raise ValueError("FTS5只支持SQLite数据库")
    
    def initialize_fts_tables(self):
        """初始化FTS5表"""
        try:
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            
            # 创建FAQ的FTS5表
            cursor.execute('''
                CREATE VIRTUAL TABLE IF NOT EXISTS faq_fts5 USING fts5(
                    id UNINDEXED,
                    question, 
                    answer, 
                    category UNINDEXED,
                    keywords,
                    prefix='2 3',
                    tokenize='unicode61 remove_diacritics 1'
                )
            ''')
            
            # 创建产品的FTS5表  
            cursor.execute('''
                CREATE VIRTUAL TABLE IF NOT EXISTS product_fts5 USING fts5(
                    id UNINDEXED,
                    name, 
                    description, 
                    category UNINDEXED,
                    brand UNINDEXED,
                    tags,
                    prefix='2 3',
                    tokenize='unicode61 remove_diacritics 1'
                )
            ''')
            
            conn.commit()
            conn.close()
            api_logger.info("FTS5表初始化完成")
            
        except Exception as e:
            api_logger.error(f"FTS5表初始化失败: {e}")
    
    def _sync_faq(self, faq_id: Optional[int]):
        """同步FAQ到FTS5"""
        try:
            # 使用SQLAlchemy会话获取数据
            db = SessionLocal()
            try:
                if faq_id is None:
                    # 全量同步
                    faqs = db.query(FAQ).filter(FAQ.status == "active").all()
                    self._clear_faq_fts5()
                else:
                    # 单个同步
                    faq = db.query(FAQ).filter(FAQ.id == faq_id).first()
                    if not faq:
                        self._delete_faq_from_fts5(faq_id)
                        return
                    faqs = [faq]
                    self._delete_faq_from_fts5(faq_id)
                
                # 插入到FTS5表
                conn = self._get_sqlite_connection()
                cursor = conn.cursor()
                
                for faq in faqs:
                    # 使用jieba对问题和答案进行分词
                    question_segmented = self._segment_text(faq.question or "")
                    answer_segmented = self._segment_text(faq.answer or "")
                    keywords_text = " ".join(faq.keywords or [])
                    
                    cursor.execute('''
                        INSERT INTO faq_fts5 (id, question, answer, category, keywords)
                        VALUES (?, ?, ?, ?, ?)
                    ''', (faq.id, question_segmented, answer_segmented, faq.category, keywords_text))
                
                conn.commit()
                conn.close()
                
                api_logger.info(f"FAQ FTS5同步完成，处理了 {len(faqs)} 条记录")
                
            finally:
                db.close()
            
        except Exception as e:
            api_logger.error(f"FAQ FTS5同步失败: {e}")
    
    def _sync_product(self, product_id: Optional[int]):
        """同步产品到FTS5"""
        try:
            # 使用SQLAlchemy会话获取数据
            db = SessionLocal()
            try:
                if product_id is None:
                    # 全量同步
                    products = db.query(Product).filter(Product.status == "active").all()
                    self._clear_product_fts5()
                else:
                    # 单个同步
                    product = db.query(Product).filter(Product.id == product_id).first()
                    if not product:
                        self._delete_product_from_fts5(product_id)
                        return
                    products = [product]
                    self._delete_product_from_fts5(product_id)
                
                # 插入到FTS5表
                conn = self._get_sqlite_connection()
                cursor = conn.cursor()
                
                for product in products:
                    # 使用jieba对产品名称和描述进行分词
                    name_segmented = self._segment_text(product.name or "")
                    description_segmented = self._segment_text(product.description or "")
                    tags_text = " ".join(product.tags or [])
                    
                    cursor.execute('''
                        INSERT INTO product_fts5 (id, name, description, category, brand, tags)
                        VALUES (?, ?, ?, ?, ?, ?)
                    ''', (product.id, name_segmented, description_segmented, 
                         product.category, product.brand, tags_text))
                
                conn.commit()
                conn.close()
                
                api_logger.info(f"产品 FTS5同步完成，处理了 {len(products)} 条记录")
                
            finally:
                db.close()
            
        except Exception as e:
            api_logger.error(f"产品 FTS5同步失败: {e}")
    
    def _clear_faq_fts5(self):
        """清空FAQ FTS5表"""
        try:
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM faq_fts5")
            conn.commit()
            conn.close()
        except Exception as e:
            api_logger.error(f"清空FAQ FTS5表失败: {e}")
    
    def _clear_product_fts5(self):
        """清空产品 FTS5表"""
        try:
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM product_fts5")
            conn.commit()
            conn.close()
        except Exception as e:
            api_logger.error(f"清空产品 FTS5表失败: {e}")
    
    def _delete_faq_from_fts5(self, faq_id: int):
        """从FTS5表删除FAQ"""
        try:
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM faq_fts5 WHERE id = ?", (faq_id,))
            conn.commit()
            conn.close()
        except Exception as e:
            api_logger.error(f"从FTS5表删除FAQ失败: {e}")
    
    def _delete_product_from_fts5(self, product_id: int):
        """从FTS5表删除产品"""
        try:
            conn = self._get_sqlite_connection()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM product_fts5 WHERE id = ?", (product_id,))
            conn.commit()
            conn.close()
        except Exception as e:
            api_logger.error(f"从FTS5表删除产品失败: {e}")
    
    @classmethod
    def schedule_faq_sync(cls, faq_id: Optional[int] = None):
        """调度FAQ同步任务"""
        instance = cls()
        instance.sync_queue.put(("faq", faq_id))
    
    @classmethod
    def schedule_product_sync(cls, product_id: Optional[int] = None):
        """调度产品同步任务"""
        instance = cls()
        instance.sync_queue.put(("product", product_id))
    
    @classmethod
    def sync_all(cls):
        """同步所有数据"""
        cls.schedule_faq_sync()
        cls.schedule_product_sync()
    
    def stop(self):
        """停止服务"""
        self.running = False
        if self.worker_thread:
            self.sync_queue.put(None)
            self.worker_thread.join(timeout=5)
        api_logger.info("FTS5同步服务已停止")


# 全局实例
fts5_sync_service = FTS5SyncService()