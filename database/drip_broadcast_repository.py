"""
顺序滴灌式定时群发 —— 数据访问层
"""

from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.repository import BaseRepository
from models.drip_broadcast import DripBroadcastConfig, DripBroadcastContact


class DripBroadcastConfigRepository(BaseRepository[DripBroadcastConfig]):
    def __init__(self, db: Session):
        super().__init__(DripBroadcastConfig, db)

    def get_active_configs(self) -> List[DripBroadcastConfig]:
        """返回处于 running / waiting 的配置（用于重启续跑）。"""
        return (
            self.db.query(DripBroadcastConfig)
            .filter(DripBroadcastConfig.status.in_(["running", "waiting"]))
            .all()
        )

    def has_active_config(self) -> bool:
        """是否已有正在运行/等待的任务（单任务并发约束）。"""
        return (
            self.db.query(DripBroadcastConfig.id)
            .filter(DripBroadcastConfig.status.in_(["running", "waiting"]))
            .first()
            is not None
        )


class DripBroadcastContactRepository(BaseRepository[DripBroadcastContact]):
    def __init__(self, db: Session):
        super().__init__(DripBroadcastContact, db)

    def get_next_pending(
        self, config_id: int, round_number: int
    ) -> Optional[DripBroadcastContact]:
        """按 sequence 取本轮第一个未发送的联系人。"""
        return (
            self.db.query(DripBroadcastContact)
            .filter(
                DripBroadcastContact.config_id == config_id,
                DripBroadcastContact.round_number == round_number,
                DripBroadcastContact.status == "pending",
            )
            .order_by(DripBroadcastContact.sequence.asc())
            .first()
        )

    def bulk_create_contacts(
        self, config_id: int, round_number: int, contacts: List[Dict]
    ) -> int:
        """
        批量创建本轮联系人记录。contacts 为
        [{identifier, display_name, message_group_index, sequence}] 列表。
        返回创建数量。
        """
        rows = [
            DripBroadcastContact(
                config_id=config_id,
                round_number=round_number,
                sequence=item.get("sequence", idx),
                identifier=item["identifier"],
                display_name=item.get("display_name"),
                message_group_index=item.get("message_group_index", 0),
                status="pending",
            )
            for idx, item in enumerate(contacts)
        ]
        self.db.bulk_save_objects(rows)
        self.db.commit()
        return len(rows)

    def count_by_status(self, config_id: int, round_number: int) -> Dict[str, int]:
        """统计本轮各状态的数量。"""
        rows = (
            self.db.query(
                DripBroadcastContact.status,
                func.count(DripBroadcastContact.id),
            )
            .filter(
                DripBroadcastContact.config_id == config_id,
                DripBroadcastContact.round_number == round_number,
            )
            .group_by(DripBroadcastContact.status)
            .all()
        )
        counts = {"pending": 0, "sent": 0, "failed": 0, "skipped": 0}
        total = 0
        for status, cnt in rows:
            counts[status] = cnt
            total += cnt
        counts["total"] = total
        return counts

    def list_contacts(
        self,
        config_id: int,
        round_number: Optional[int] = None,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[DripBroadcastContact]:
        query = self.db.query(DripBroadcastContact).filter(
            DripBroadcastContact.config_id == config_id
        )
        if round_number is not None:
            query = query.filter(DripBroadcastContact.round_number == round_number)
        if status:
            query = query.filter(DripBroadcastContact.status == status)
        return (
            query.order_by(DripBroadcastContact.sequence.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )
