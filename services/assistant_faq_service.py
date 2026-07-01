"""
Assistant FAQ service. Uses isolated assistant_faqs table.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import json
import re
import sqlite3

import jieba
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from database.base import engine
from models.assistant_faq import AssistantFAQ
from schemas.faq import FAQCreate, FAQSearchRequest, FAQUpdate
from services.faq_service import FAQService
from utils.text_similarity import faq_matcher


class AssistantFAQService:
    """CRUD and seed upsert for assistant-only FAQ data."""

    def __init__(self, db: Session, skip_fts: bool = False):
        self.db = db
        # 迁移中单连接事务内再开 raw sqlite 会与 SQLite 写锁互等；见 skip_fts。
        self._skip_fts = skip_fts
        if not skip_fts:
            self._ensure_assistant_fts_table()

    @staticmethod
    def _normalize_query(text: str) -> str:
        """Normalize colloquial question text for better recall."""
        if not text:
            return ""
        normalized = text.lower().strip()
        normalized = re.sub(r"[？?！!。，“”,,.；;：:（）()【】\\[\\]{}<>《》\"'`~]", " ", normalized)
        fillers = [
            "请问", "一下", "这个", "那个", "这里", "那里", "就是", "的话", "有没有", "怎么弄", "咋样",
            "帮我", "给我", "想问", "我想", "请教", "呢", "啊", "呀", "吧", "吗",
        ]
        for token in fillers:
            normalized = normalized.replace(token, " ")
        normalized = re.sub(r"\s+", " ", normalized).strip()
        return normalized

    @staticmethod
    def _extract_terms(text: str) -> List[str]:
        if not text:
            return []
        terms = [w.strip() for w in jieba.lcut(text) if w and len(w.strip()) >= 2]
        # keep stable order
        dedup = list(dict.fromkeys(terms))
        return dedup[:12]

    @staticmethod
    def _get_sqlite_connection():
        db_url = str(engine.url)
        if db_url.startswith("sqlite:///"):
            db_path = db_url.replace("sqlite:///", "")
            return sqlite3.connect(db_path)
        raise ValueError("AssistantFAQ FTS5 only supports sqlite")

    def _ensure_assistant_fts_table(self) -> None:
        conn = self._get_sqlite_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS assistant_faq_fts5 USING fts5(
                    id UNINDEXED,
                    question,
                    answer,
                    keywords,
                    prefix='2 3',
                    tokenize='unicode61 remove_diacritics 1'
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def _sync_assistant_fts(self) -> None:
        """Rebuild assistant FAQ FTS index from assistant_faqs table."""
        if self._skip_fts:
            return
        records = self.db.query(AssistantFAQ).all()
        conn = self._get_sqlite_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM assistant_faq_fts5")
            for row in records:
                cursor.execute(
                    "INSERT INTO assistant_faq_fts5 (id, question, answer, keywords) VALUES (?, ?, ?, ?)",
                    (
                        row.id,
                        row.question or "",
                        row.answer or "",
                        json.dumps(row.keywords or [], ensure_ascii=False),
                    ),
                )
            conn.commit()
        finally:
            conn.close()

    def _search_fts_ids(self, normalized_query: str, limit: int = 200) -> Dict[int, float]:
        """Search assistant_faq_fts5 with MATCH + bm25 and return score map."""
        if not normalized_query:
            return {}

        terms = self._extract_terms(normalized_query)
        if not terms:
            terms = [normalized_query]

        match_query = " OR ".join(terms)
        conn = self._get_sqlite_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, bm25(assistant_faq_fts5) as score
                FROM assistant_faq_fts5
                WHERE assistant_faq_fts5 MATCH ?
                ORDER BY bm25(assistant_faq_fts5)
                LIMIT ?
                """,
                (match_query, limit),
            )
            rows = cursor.fetchall()
        finally:
            conn.close()

        # bm25 lower is better, convert to positive relevance
        result: Dict[int, float] = {}
        for faq_id, bm25_score in rows:
            relevance = 1.0 / (1.0 + max(float(bm25_score), 0.0))
            result[int(faq_id)] = max(result.get(int(faq_id), 0.0), relevance)
        return result

    def _search_similarity_ids(self, normalized_query: str, limit: int = 200) -> Dict[int, float]:
        if not normalized_query:
            return {}
        faqs = self.db.query(AssistantFAQ).filter(AssistantFAQ.status == "active").all()
        if not faqs:
            return {}
        candidates = [
            {
                "id": f.id,
                "question": f.question,
                "answer": f.answer,
                "keywords": f.keywords or [],
                "priority": f.priority,
                "category": f.category,
            }
            for f in faqs
        ]
        matches = faq_matcher.match_faq(
            query=normalized_query,
            faqs=candidates,
            threshold=0.18,
            top_k=limit,
        )
        return {int(m["faq_id"]): float(m.get("confidence") or m.get("similarity") or 0.0) for m in matches}

    def _fused_keyword_search(
        self,
        keyword: str,
        skip: int,
        limit: int,
        category: Optional[str],
        status: Optional[str],
        priority: Optional[bool],
    ) -> Tuple[List[AssistantFAQ], int]:
        normalized_query = self._normalize_query(keyword)
        fts_scores = self._search_fts_ids(normalized_query, limit=300)
        sim_scores = self._search_similarity_ids(normalized_query, limit=300)

        merged_ids = set(fts_scores.keys()) | set(sim_scores.keys())
        if not merged_ids:
            # fallback to simple token contains search
            terms = self._extract_terms(normalized_query) or [normalized_query]
            query = self.db.query(AssistantFAQ)
            if category:
                query = query.filter(AssistantFAQ.category == category)
            if status:
                query = query.filter(AssistantFAQ.status == status)
            if priority is not None:
                query = query.filter(AssistantFAQ.priority == priority)
            like_conditions = []
            for t in terms:
                like_t = f"%{t}%"
                like_conditions.append(AssistantFAQ.question.ilike(like_t))
                like_conditions.append(AssistantFAQ.answer.ilike(like_t))
            if like_conditions:
                query = query.filter(or_(*like_conditions))
            total = query.count()
            items = (
                query.order_by(AssistantFAQ.priority.desc(), AssistantFAQ.updated_at.desc())
                .offset(skip)
                .limit(limit)
                .all()
            )
            return items, total

        base_query = self.db.query(AssistantFAQ).filter(AssistantFAQ.id.in_(list(merged_ids)))
        filters = []
        if category:
            filters.append(AssistantFAQ.category == category)
        if status:
            filters.append(AssistantFAQ.status == status)
        if priority is not None:
            filters.append(AssistantFAQ.priority == priority)
        if filters:
            base_query = base_query.filter(and_(*filters))
        rows = base_query.all()

        def fused_score(faq: AssistantFAQ) -> float:
            # weighted fusion: FTS > similarity > priority boost
            return (
                0.65 * fts_scores.get(faq.id, 0.0)
                + 0.35 * sim_scores.get(faq.id, 0.0)
                + (0.05 if faq.priority else 0.0)
            )

        ranked = sorted(rows, key=lambda x: (fused_score(x), x.updated_at or datetime.min), reverse=True)
        total = len(ranked)
        return ranked[skip : skip + limit], total

    def get_faqs(
        self,
        skip: int = 0,
        limit: int = 100,
        category: Optional[str] = None,
        status: Optional[str] = None,
        keyword: Optional[str] = None,
        priority: Optional[bool] = None,
    ) -> Tuple[List[AssistantFAQ], int]:
        if keyword:
            return self._fused_keyword_search(
                keyword=keyword,
                skip=skip,
                limit=limit,
                category=category,
                status=status,
                priority=priority,
            )

        query = self.db.query(AssistantFAQ)
        if category:
            query = query.filter(AssistantFAQ.category == category)
        if status:
            query = query.filter(AssistantFAQ.status == status)
        if priority is not None:
            query = query.filter(AssistantFAQ.priority == priority)
        total = query.count()
        items = query.order_by(AssistantFAQ.priority.desc(), AssistantFAQ.updated_at.desc()).offset(skip).limit(limit).all()
        return items, total

    def create_faq(
        self,
        faq_data: FAQCreate,
        source: str = "assistant_manual",
        source_doc: Optional[str] = None,
    ) -> AssistantFAQ:
        record = AssistantFAQ(
            source=source,
            source_doc=source_doc,
            question=faq_data.question,
            answer=faq_data.answer,
            category=faq_data.category,
            keywords=faq_data.keywords or [],
            priority=faq_data.priority,
            status="active",
            groups=faq_data.groups or [],
        )
        self.db.add(record)
        self.db.commit()
        self.db.refresh(record)
        self._sync_assistant_fts()
        return record

    def update_faq(self, faq_id: int, faq_data: FAQUpdate) -> Optional[AssistantFAQ]:
        record = self.db.query(AssistantFAQ).filter(AssistantFAQ.id == faq_id).first()
        if not record:
            return None

        updates = faq_data.dict(exclude_unset=True)
        for key, value in updates.items():
            setattr(record, key, value)
        self.db.commit()
        self.db.refresh(record)
        self._sync_assistant_fts()
        return record

    def delete_faq(self, faq_id: int) -> bool:
        record = self.db.query(AssistantFAQ).filter(AssistantFAQ.id == faq_id).first()
        if not record:
            return False
        self.db.delete(record)
        self.db.commit()
        self._sync_assistant_fts()
        return True

    def get_by_source_and_question(self, source: str, question: str) -> Optional[AssistantFAQ]:
        return (
            self.db.query(AssistantFAQ)
            .filter(AssistantFAQ.source == source, AssistantFAQ.question == question)
            .first()
        )

    def upsert_seed_records(self, items: List[Dict[str, Any]]) -> Dict[str, int]:
        inserted = 0
        updated = 0
        for item in items:
            source = str(item.get("source") or "assistant_seed").strip()
            question = str(item.get("question") or "").strip()
            answer = str(item.get("answer") or "").strip()
            if not question or not answer:
                continue

            existing = self.get_by_source_and_question(source, question)
            payload = {
                "source_doc": item.get("source_doc"),
                "answer": answer,
                "category": item.get("category"),
                "keywords": item.get("keywords") or [],
                "priority": bool(item.get("priority", False)),
                "status": item.get("status") or "active",
                "groups": item.get("groups") or [],
                "updated_at": datetime.utcnow(),
            }
            if existing:
                for key, value in payload.items():
                    setattr(existing, key, value)
                updated += 1
            else:
                self.db.add(
                    AssistantFAQ(
                        source=source,
                        question=question,
                        **payload,
                    )
                )
                inserted += 1

        self.db.commit()
        self._sync_assistant_fts()
        return {"inserted": inserted, "updated": updated}

    async def extract_faq_from_text(
        self, text: str, llm_config_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Reuse existing extraction implementation."""
        return await FAQService(self.db).extract_faq_from_text(text=text, llm_config_id=llm_config_id)

    async def extract_faq_from_chat(
        self,
        config_id: int,
        start_time: datetime,
        end_time: datetime,
        group_ids: Optional[List[str]] = None,
        llm_config_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Reuse existing extraction implementation."""
        return await FAQService(self.db).extract_faq_from_chat(
            config_id=config_id,
            start_time=start_time,
            end_time=end_time,
            group_ids=group_ids,
            llm_config_id=llm_config_id,
        )

    def search_faq(self, query: str, threshold: float = 0.6, limit: int = 5):
        """Compatibility helper for matching style calls."""
        req = FAQSearchRequest(query=query, threshold=threshold, limit=limit)
        return FAQService(self.db).search_faq(req)
