"""
统一群发服务 - 整合配置管理和定时发送
"""
import json
import logging
import uuid
from datetime import date, datetime, timedelta
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func, desc, asc

from models.wechat_group import BroadcastConfig, BroadcastMessageQueue, WeChatConfig
from models.wecom_third_party import WeComThirdPartyInstance
from schemas.wechat import (
    BroadcastConfigCreate, BroadcastConfigUpdate, BroadcastConfigInDB,
    BroadcastConfigList, BroadcastMessageSend, BroadcastMessageResult
)
from schemas.broadcast_schedule import (
    BroadcastOffsetBatchCreate,
    BroadcastBatchPlanUpdate,
)
from utils.response import success_response, error_response
from core.wechat_manager import get_wechat_service
from utils.config_manager import get_config_manager
from utils.broadcast_group_filter import broadcast_config_matches_group_name
from utils.broadcast_schedule_time import (
    PointScheduleSpec,
    WindowScheduleSpec,
    next_grid_slot_in_window,
    parse_broadcast_schedule_time,
    window_bounds_on_day,
)

logger = logging.getLogger(__name__)


class UnifiedBroadcastService:
    """统一群发服务类"""
    
    def __init__(self, db: Session, schedule_manager=None):
        self.db = db
        # 使用全局WeChatService实例，避免重复创建
        self.wechat_service = get_wechat_service()
        # 调度管理器引用，用于在配置变化时通知调度器
        self.schedule_manager = schedule_manager
    
    def _sync_pending_queue_from_config(self, config: BroadcastConfig) -> None:
        """将仍为 pending 的队列项与配置表对齐（目标、计划时间、消息）。"""
        try:
            pending = (
                self.db.query(BroadcastMessageQueue)
                .filter(
                    BroadcastMessageQueue.broadcast_config_id == config.id,
                    BroadcastMessageQueue.status == "pending",
                )
                .all()
            )
            for item in pending:
                item.target_groups = config.group_names
                if config.next_run is not None:
                    item.scheduled_time = config.next_run
                item.message_type = config.message_type
                item.message_content = config.message_content
        except Exception as e:
            logger.warning(f"同步 pending 队列项失败 config_id={config.id}: {e}")

    def _notify_scheduler_check(self):
        """通知调度管理器检查并管理调度器状态"""
        if self.schedule_manager:
            try:
                self.schedule_manager.check_and_manage_scheduler()
                logger.debug("已通知调度管理器检查调度器状态")
            except Exception as e:
                logger.error(f"通知调度管理器失败: {str(e)}")
        else:
            logger.debug("调度管理器未设置，跳过调度器状态检查")
    
    def create_config(self, config_data: BroadcastConfigCreate) -> Dict[str, Any]:
        """创建群发配置"""
        try:
            # 验证微信配置是否存在
            wechat_config = self.db.query(WeChatConfig).filter(
                WeChatConfig.id == config_data.config_id
            ).first()
            
            if not wechat_config:
                return error_response(message="微信配置不存在")

            # 定时类型校验：指定日期(once)必须带 start_date，每月(monthly)必须带 month_days
            if config_data.schedule_type == "once" and not config_data.start_date:
                return error_response(message="指定日期类型必须选择发送日期")
            if config_data.schedule_type == "monthly" and (
                not config_data.month_days or len(config_data.month_days) == 0
            ):
                return error_response(message="每月类型必须选择至少一个发送日期(1-31)")
            
            # 计算下次执行时间
            next_run = self._calculate_next_run(
                config_data.schedule_type,
                config_data.schedule_time,
                config_data.weekdays,
                config_data.month_days,
                config_data.start_date
            )
            
            # 创建配置
            config = BroadcastConfig(
                name=config_data.name,
                description=config_data.description,
                group_names=config_data.group_names,
                config_id=config_data.config_id,
                batch_plan_id=getattr(config_data, "batch_plan_id", None),
                message_type=config_data.message_type,
                message_content=config_data.message_content,
                schedule_type=config_data.schedule_type,
                schedule_time=config_data.schedule_time,
                weekdays=config_data.weekdays,
                month_days=config_data.month_days,
                start_date=config_data.start_date,
                end_date=config_data.end_date,
                status=config_data.status,
                enabled=config_data.enabled,
                next_run=next_run,
                retry_count=config_data.retry_count,
                retry_interval=config_data.retry_interval,
                priority=config_data.priority
            )
            
            self.db.add(config)
            self.db.commit()
            self.db.refresh(config)
            
            # 通知调度管理器检查调度器状态
            self._notify_scheduler_check()
            
            logger.info(f"创建群发配置成功: {config.name}")
            return success_response(data=config.to_dict(), message="群发配置创建成功")
            
        except Exception as e:
            logger.error(f"创建群发配置失败: {str(e)}")
            self.db.rollback()
            return error_response(message=f"创建群发配置失败: {str(e)}")

    def create_offset_batch_plan(self, data: BroadcastOffsetBatchCreate) -> Dict[str, Any]:
        """起始日 + 第N天偏移，展开为多条 once 配置，共用 batch_plan_id。"""
        try:
            wechat_config = self.db.query(WeChatConfig).filter(
                WeChatConfig.id == data.config_id
            ).first()
            if not wechat_config:
                return error_response(message="微信配置不存在")

            try:
                base_d = date.fromisoformat(data.base_date.strip()[:10])
            except ValueError:
                return error_response(message="base_date 格式须为 YYYY-MM-DD")

            per_map: Dict[int, Tuple[str, str]] = {}
            if data.per_day_messages:
                for m in data.per_day_messages:
                    per_map[m.day_offset] = (m.message_type, m.message_content)

            batch_plan_id = str(uuid.uuid4())
            items: List[Dict[str, Any]] = []

            for off in data.day_offsets:
                target_d = base_d + timedelta(days=off - 1)
                start_dt = datetime(target_d.year, target_d.month, target_d.day, 0, 0, 0)
                if per_map:
                    mt, mc = per_map[off]
                else:
                    mt, mc = data.message_type, data.message_content

                next_run = self._calculate_next_run(
                    "once",
                    data.schedule_time,
                    None,
                    None,
                    start_dt,
                )

                row = BroadcastConfig(
                    name=f"{data.name} (第{off}天)",
                    description=data.description,
                    group_names=data.group_names,
                    config_id=data.config_id,
                    batch_plan_id=batch_plan_id,
                    message_type=mt,
                    message_content=mc,
                    schedule_type="once",
                    schedule_time=data.schedule_time,
                    weekdays=None,
                    month_days=None,
                    start_date=start_dt,
                    end_date=None,
                    status=data.status,
                    enabled=data.enabled,
                    next_run=next_run,
                    retry_count=data.retry_count,
                    retry_interval=data.retry_interval,
                    priority=data.priority,
                )
                self.db.add(row)
                self.db.flush()
                items.append(
                    {
                        "day_offset": off,
                        "config_id": row.id,
                        "start_date": target_d.isoformat(),
                    }
                )

            self.db.commit()
            self._notify_scheduler_check()
            logger.info(f"创建偏移批量群发成功 batch_plan_id={batch_plan_id} count={len(items)}")
            return success_response(
                data={"batch_plan_id": batch_plan_id, "items": items},
                message="批量群发计划创建成功",
            )
        except Exception as e:
            logger.error(f"创建偏移批量群发失败: {str(e)}", exc_info=True)
            self.db.rollback()
            return error_response(message=f"创建偏移批量群发失败: {str(e)}")

    def get_configs_by_batch_plan_id(self, batch_plan_id: str) -> Dict[str, Any]:
        """按 batch_plan_id 查询同批全部子配置。"""
        try:
            rows = (
                self.db.query(BroadcastConfig)
                .filter(BroadcastConfig.batch_plan_id == batch_plan_id)
                .order_by(BroadcastConfig.start_date.asc(), BroadcastConfig.id.asc())
                .all()
            )
            if not rows:
                return error_response(message="批次不存在或已删除")
            return success_response(
                data=[r.to_dict() for r in rows],
                message="获取批次配置成功",
            )
        except Exception as e:
            logger.error(f"获取批次配置失败: {str(e)}", exc_info=True)
            return error_response(message=f"获取批次配置失败: {str(e)}")

    def update_batch_plan(self, batch_plan_id: str, update: BroadcastBatchPlanUpdate) -> Dict[str, Any]:
        """批量更新同 batch_plan_id 下所有子配置。"""
        try:
            rows = (
                self.db.query(BroadcastConfig)
                .filter(BroadcastConfig.batch_plan_id == batch_plan_id)
                .all()
            )
            if not rows:
                return error_response(message="批次不存在或已删除")

            payload = update.model_dump(exclude_unset=True)
            recalc_next = (
                payload.get("schedule_time") is not None
                or (
                    "date_shift_days" in payload
                    and payload["date_shift_days"] is not None
                )
            )

            for row in rows:
                if payload.get("group_names") is not None:
                    row.group_names = payload["group_names"]
                if payload.get("schedule_time") is not None:
                    row.schedule_time = payload["schedule_time"]
                if payload.get("enabled") is not None:
                    row.enabled = payload["enabled"]

                if "date_shift_days" in payload and payload["date_shift_days"] is not None:
                    shift = int(payload["date_shift_days"])
                    if shift != 0 and row.start_date is not None:
                        row.start_date = row.start_date + timedelta(days=shift)

                if recalc_next:
                    row.next_run = self._calculate_next_run(
                        row.schedule_type,
                        row.schedule_time,
                        row.weekdays,
                        row.month_days,
                        row.start_date,
                    )

                self._sync_pending_queue_from_config(row)
                row.updated_at = datetime.now()

            self.db.commit()
            self._notify_scheduler_check()
            return success_response(
                data={"batch_plan_id": batch_plan_id, "updated_count": len(rows)},
                message="批次更新成功",
            )
        except Exception as e:
            logger.error(f"批次更新失败: {str(e)}", exc_info=True)
            self.db.rollback()
            return error_response(message=f"批次更新失败: {str(e)}")

    def delete_batch_plan(self, batch_plan_id: str) -> Dict[str, Any]:
        """删除同批全部子配置及其队列项。"""
        try:
            rows = (
                self.db.query(BroadcastConfig)
                .filter(BroadcastConfig.batch_plan_id == batch_plan_id)
                .all()
            )
            if not rows:
                return error_response(message="批次不存在或已删除")

            ids = [r.id for r in rows]
            self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.broadcast_config_id.in_(ids)
            ).delete(synchronize_session=False)
            for row in rows:
                self.db.delete(row)
            self.db.commit()
            self._notify_scheduler_check()
            return success_response(
                data={"deleted_count": len(ids)},
                message="批次删除成功",
            )
        except Exception as e:
            logger.error(f"批次删除失败: {str(e)}", exc_info=True)
            self.db.rollback()
            return error_response(message=f"批次删除失败: {str(e)}")
    
    def update_config(self, config_id: int, update_data: BroadcastConfigUpdate) -> Dict[str, Any]:
        """更新群发配置"""
        try:
            config = self.db.query(BroadcastConfig).filter(
                BroadcastConfig.id == config_id
            ).first()
            
            if not config:
                return error_response(message="群发配置不存在")
            
            # 更新字段
            for key, value in update_data.dict(exclude_unset=True).items():
                if hasattr(config, key):
                    setattr(config, key, value)

            # 定时类型校验：指定日期(once)必须带 start_date，每月(monthly)必须带 month_days
            if config.schedule_type == "once" and not config.start_date:
                return error_response(message="指定日期类型必须选择发送日期")
            if config.schedule_type == "monthly" and (
                not config.month_days or len(config.month_days) == 0
            ):
                return error_response(message="每月类型必须选择至少一个发送日期(1-31)")
            
            # 如果时间相关字段有变化，重新计算下次执行时间
            if any(key in update_data.dict(exclude_unset=True) for key in ["schedule_type", "schedule_time", "weekdays", "month_days", "start_date"]):
                config.next_run = self._calculate_next_run(
                    config.schedule_type,
                    config.schedule_time,
                    config.weekdays,
                    config.month_days,
                    config.start_date
                )

            self._sync_pending_queue_from_config(config)
            
            config.updated_at = datetime.now()
            self.db.commit()
            self.db.refresh(config)
            
            # 通知调度管理器检查调度器状态（更新可能涉及启用/禁用状态变化）
            self._notify_scheduler_check()
            
            logger.info(f"更新群发配置成功: {config.name}")
            return success_response(data=config.to_dict(), message="群发配置更新成功")
            
        except Exception as e:
            logger.error(f"更新群发配置失败: {str(e)}")
            self.db.rollback()
            return error_response(message=f"更新群发配置失败: {str(e)}")
    
    def delete_config(self, config_id: int) -> Dict[str, Any]:
        """删除群发配置"""
        try:
            config = self.db.query(BroadcastConfig).filter(
                BroadcastConfig.id == config_id
            ).first()
            
            if not config:
                return error_response(message="群发配置不存在")
            
            # 删除相关的队列项
            self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.broadcast_config_id == config_id
            ).delete()
            
            # 删除配置
            self.db.delete(config)
            self.db.commit()
            
            # 通知调度管理器检查调度器状态（删除配置可能导致无任务需要调度）
            self._notify_scheduler_check()
            
            logger.info(f"删除群发配置成功: {config.name}")
            return success_response(message="群发配置删除成功")
            
        except Exception as e:
            logger.error(f"删除群发配置失败: {str(e)}")
            self.db.rollback()
            return error_response(message=f"删除群发配置失败: {str(e)}")

    def delete_configs(self, config_ids: List[int]) -> Dict[str, Any]:
        """批量删除群发配置（按 id 列表），一次事务删除并只通知调度一次。"""
        try:
            rows = (
                self.db.query(BroadcastConfig)
                .filter(BroadcastConfig.id.in_(config_ids))
                .all()
            )
            if not rows:
                return error_response(message="未找到要删除的配置")

            found_ids = [r.id for r in rows]
            # 删除相关的队列项
            self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.broadcast_config_id.in_(found_ids)
            ).delete(synchronize_session=False)
            # 删除配置
            for row in rows:
                self.db.delete(row)
            self.db.commit()

            # 通知调度管理器检查调度器状态（删除配置可能导致无任务需要调度）
            self._notify_scheduler_check()

            logger.info(f"批量删除群发配置成功，共 {len(found_ids)} 个")
            return success_response(
                data={"deleted_count": len(found_ids)},
                message=f"成功删除 {len(found_ids)} 个群发配置",
            )

        except Exception as e:
            logger.error(f"批量删除群发配置失败: {str(e)}", exc_info=True)
            self.db.rollback()
            return error_response(message=f"批量删除群发配置失败: {str(e)}")

    def get_configs(
        self,
        skip: int = 0,
        limit: Optional[int] = 20,
        filters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """获取群发配置列表

        limit=None 表示不分页、返回全部匹配配置（供 scheduler_service 等内部调用
        遍历所有启用配置时使用）。
        """
        try:
            query = self.db.query(BroadcastConfig)
            group_needle: Optional[str] = None
            if filters and filters.get("group_name") and str(filters["group_name"]).strip():
                group_needle = str(filters["group_name"]).strip()
            
            if filters:
                if filters.get("config_id"):
                    config_id = filters["config_id"]
                    # 支持列表或单个值
                    if isinstance(config_id, list):
                        query = query.filter(BroadcastConfig.config_id.in_(config_id))
                    else:
                        query = query.filter(BroadcastConfig.config_id == config_id)
                if filters.get("enabled") is not None:
                    query = query.filter(BroadcastConfig.enabled == filters["enabled"])
                if filters.get("status"):
                    query = query.filter(BroadcastConfig.status == filters["status"])
                if filters.get("schedule_type"):
                    query = query.filter(BroadcastConfig.schedule_type == filters["schedule_type"])
                if filters.get("name"):
                    # 支持名称模糊搜索
                    query = query.filter(BroadcastConfig.name.ilike(f"%{filters['name']}%"))
                if filters.get("batch_plan_id"):
                    query = query.filter(
                        BroadcastConfig.batch_plan_id == filters["batch_plan_id"]
                    )
                # 目标群组名在 Python 中过滤（见 broadcast_group_filter 模块说明），不在 SQL 里用 JSON 文本比较
            
            if group_needle is not None:
                ordered = query.order_by(desc(BroadcastConfig.created_at)).all()
                ordered = [
                    c
                    for c in ordered
                    if broadcast_config_matches_group_name(group_needle, c.group_names)
                ]
                total = len(ordered)
                page_rows = ordered[skip:] if limit is None else ordered[skip : skip + limit]
            else:
                total = query.count()
                page_query = query.order_by(desc(BroadcastConfig.created_at)).offset(skip)
                if limit is not None:
                    page_query = page_query.limit(limit)
                page_rows = page_query.all()
            
            # 转换为字典格式
            configs_data = [config.to_dict() for config in page_rows]

            # data 保持为扁平列表（为了兼容 scheduler_service，
            # scheduler_service 期望 configs_result.get("data", []) 直接是列表）；
            # 分页信息放在响应顶层，供前端分页使用
            response = success_response(data=configs_data, message="获取群发配置成功")
            response["total"] = total
            response["skip"] = skip
            response["limit"] = limit
            return response
            
        except Exception as e:
            logger.error(f"获取群发配置失败: {str(e)}")
            return error_response(message=f"获取群发配置失败: {str(e)}")
    
    def get_config(self, config_id: int) -> Optional[BroadcastConfig]:
        """获取单个群发配置"""
        return self.db.query(BroadcastConfig).filter(BroadcastConfig.id == config_id).first()
    
    def add_to_queue(self, config_id: int, custom_message_type: str = None, custom_message_content: str = None) -> Dict[str, Any]:
        """将配置添加到发送队列"""
        try:
            # 确保会话处于可用状态，如果之前有错误，先回滚
            try:
                # 尝试回滚以确保会话处于干净状态
                self.db.rollback()
            except Exception:
                # 如果回滚失败（可能会话已关闭或无效），继续尝试
                pass
            
            config = self.get_config(config_id)
            if not config:
                return error_response(message="群发配置不存在")

            prev_next_run = config.next_run
            
            # 使用自定义参数或配置中的默认值
            final_message_type = custom_message_type if custom_message_type is not None else config.message_type
            final_message_content = custom_message_content if custom_message_content is not None else config.message_content
            
            # 创建队列项
            queue_item = BroadcastMessageQueue(
                schedule_id=config.id,  # 使用config.id作为schedule_id
                broadcast_config_id=config.id,
                message_type=final_message_type,
                message_content=final_message_content,
                target_groups=config.group_names,
                scheduled_time=config.next_run,
                priority=config.priority
            )
            
            logger.info("队列项创建完成，开始保存到数据库")
            self.db.add(queue_item)
            
            # 更新下次执行时间（窗口模式用本次触发时刻推进格点）
            config.next_run = self._calculate_next_run(
                config.schedule_type,
                config.schedule_time,
                config.weekdays,
                config.month_days,
                config.start_date,
                last_fired=prev_next_run,
            )
            config.run_count += 1
            config.last_run = datetime.now()
            
            self.db.commit()
            
            logger.info(f"配置 {config.name} 已添加到发送队列")
            return success_response(message="任务已添加到发送队列")
            
        except Exception as e:
            logger.error(f"添加任务到队列失败: {str(e)}", exc_info=True)
            try:
                self.db.rollback()
            except Exception as rollback_error:
                logger.error(f"回滚事务失败: {str(rollback_error)}")
            return error_response(message=f"添加任务到队列失败: {str(e)}")
    
    def get_queue_items(
        self,
        status: Optional[str] = None,
        limit: int = 100
    ) -> Dict[str, Any]:
        """获取队列中的待发送消息"""
        try:
            query = self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.status == "pending"
            ).order_by(
                BroadcastMessageQueue.priority.asc(),
                BroadcastMessageQueue.scheduled_time.asc()
            )
            
            if status:
                query = query.filter(BroadcastMessageQueue.status == status)
            
            if limit:
                query = query.limit(limit)
            
            queue_items = query.all()
            queue_items_data = [item.to_dict() for item in queue_items]
            
            return success_response(data=queue_items_data, message="获取队列消息成功")
            
        except Exception as e:
            logger.error(f"获取队列消息失败: {str(e)}", exc_info=True)
            # 对于只读操作，如果失败，尝试回滚以恢复会话状态
            try:
                self.db.rollback()
            except Exception as rollback_error:
                logger.error(f"回滚事务失败: {str(rollback_error)}")
            return error_response(message=f"获取队列消息失败: {str(e)}")
    
    def _notify_external_api_status(self, queue_item, status: str):
        """通知外部API消息发送状态（非阻塞）"""
        try:
            extra_data = queue_item.extra_data
            if not extra_data or 'external_message_id' not in extra_data:
                return
            
            from models.external_api_config import ExternalApiConfig
            from services.external_api_service import ExternalApiService
            
            config_id = extra_data['external_api_config_id']
            config = self.db.query(ExternalApiConfig).filter(
                ExternalApiConfig.id == config_id
            ).first()
            
            if not config or not config.set_status_url:
                return
            
            api_service = ExternalApiService(self.db)
            api_service.set_message_status(
                set_status_url=config.set_status_url,
                merchant_id=config.merchant_id,
                secret_key=config.secret_key,
                external_message_id=extra_data['external_message_id'],
                status=status
            )
        except Exception as e:
            logger.error(f"通知外部API消息状态失败: {str(e)}", exc_info=True)
    
    def process_queue_item(self, queue_item_id: int) -> Dict[str, Any]:
        """处理队列中的消息"""
        from core.license_guard import require_worker_capability
        if not require_worker_capability(f"unified_broadcast.process_queue_item:{queue_item_id}"):
            return error_response(message="服务器授权不可用")
        try:
            # 确保会话处于可用状态，如果之前有错误，先回滚
            try:
                self.db.rollback()
            except Exception:
                # 如果回滚失败，继续尝试
                pass
            
            queue_item = self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.id == queue_item_id
            ).first()
            
            if not queue_item:
                return error_response(message="队列项不存在")
            
            if queue_item.status != "pending":
                return error_response(message="队列项状态不正确")
            
            # 更新状态为处理中
            try:
                queue_item.status = "processing"
                queue_item.started_at = datetime.now()
                self.db.commit()
            except Exception as e:
                logger.error(f"更新队列项状态失败: {str(e)}", exc_info=True)
                try:
                    self.db.rollback()
                except Exception as rollback_error:
                    logger.error(f"回滚事务失败: {str(rollback_error)}")
                return error_response(message=f"更新队列项状态失败: {str(e)}")
            
            # 调用实际的发送逻辑
            try:
                result = self._send_message(queue_item)
                
                # 根据返回结果判断是否真正发送成功（不只看是否抛异常）
                send_ok = result.get("success") is True and result.get("failed_count", 0) == 0
                
                if send_ok:
                    # 更新状态为完成
                    try:
                        queue_item.status = "completed"
                        queue_item.completed_at = datetime.now()
                        queue_item.result = result
                        
                        # 更新配置的成功计数
                        config = self.get_config(queue_item.broadcast_config_id)
                        if config:
                            config.success_count += 1
                        
                        self.db.commit()
                        
                        self._notify_external_api_status(queue_item, "1")
                        
                        return success_response(data=result, message="消息发送成功")
                    except Exception as commit_error:
                        logger.error(f"提交队列项完成状态失败: {str(commit_error)}", exc_info=True)
                        try:
                            self.db.rollback()
                        except Exception as rollback_error:
                            logger.error(f"回滚事务失败: {str(rollback_error)}")
                        return error_response(message=f"保存发送结果失败: {str(commit_error)}")
                else:
                    # 发送结果有失败，标记为 failed 并通知外部 status=0
                    try:
                        queue_item.status = "failed"
                        queue_item.completed_at = datetime.now()
                        queue_item.result = result
                        errors = result.get("results", [])
                        err_msgs = [r.get("error", str(r)) for r in errors if not r.get("success")]
                        queue_item.error_message = "; ".join(err_msgs) if err_msgs else "发送失败"
                        
                        config = self.get_config(queue_item.broadcast_config_id)
                        if config:
                            config.failure_count += 1
                        
                        self.db.commit()
                        
                        self._notify_external_api_status(queue_item, "0")
                        
                        return error_response(message=f"消息发送失败: {queue_item.error_message}")
                    except Exception as commit_error:
                        logger.error(f"提交队列项失败状态失败: {str(commit_error)}", exc_info=True)
                        try:
                            self.db.rollback()
                        except Exception as rollback_error:
                            logger.error(f"回滚事务失败: {str(rollback_error)}")
                        return error_response(message=f"消息发送失败且无法保存状态: {queue_item.error_message}")
                
            except Exception as e:
                # 发送抛异常，更新状态为 failed
                try:
                    queue_item.status = "failed"
                    queue_item.completed_at = datetime.now()
                    queue_item.error_message = str(e)
                    
                    # 更新配置的失败计数
                    config = self.get_config(queue_item.broadcast_config_id)
                    if config:
                        config.failure_count += 1
                    
                    self.db.commit()
                    
                    self._notify_external_api_status(queue_item, "0")
                    
                    return error_response(message=f"消息发送失败: {str(e)}")
                except Exception as commit_error:
                    logger.error(f"提交队列项失败状态失败: {str(commit_error)}", exc_info=True)
                    try:
                        self.db.rollback()
                    except Exception as rollback_error:
                        logger.error(f"回滚事务失败: {str(rollback_error)}")
                    return error_response(message=f"消息发送失败且无法保存状态: {str(e)}")
                
        except Exception as e:
            logger.error(f"处理队列项失败: {str(e)}", exc_info=True)
            try:
                self.db.rollback()
            except Exception as rollback_error:
                logger.error(f"回滚事务失败: {str(rollback_error)}")
            return error_response(message=f"处理队列项失败: {str(e)}")
    
    @staticmethod
    def _frontend_to_python_weekdays(weekdays: List[int]) -> List[int]:
        """前端 0=周日..6=周六 -> Python weekday() 0=周一..6=周日"""

        def frontend_to_python_weekday(frontend_day: int) -> int:
            if frontend_day == 0:
                return 6
            return frontend_day - 1

        return [frontend_to_python_weekday(day) for day in weekdays]

    def _calculate_next_run_point(
        self,
        schedule_type: str,
        hour: int,
        minute: int,
        weekdays: Optional[List[int]] = None,
        month_days: Optional[List[int]] = None,
        start_date: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """点模式：单日单时刻（原逻辑）。"""
        now = datetime.now()

        if start_date and start_date > now:
            base_date = start_date
        else:
            base_date = now

        base_date = base_date.replace(hour=hour, minute=minute, second=0, microsecond=0)

        if schedule_type == "once":
            if base_date <= now:
                return None
            return base_date

        if schedule_type == "daily":
            if base_date <= now:
                base_date += timedelta(days=1)
            return base_date

        if schedule_type == "weekly":
            if not weekdays:
                return None
            python_weekdays = self._frontend_to_python_weekdays(weekdays)
            current_weekday = base_date.weekday()

            if current_weekday in python_weekdays and base_date > now:
                return base_date

            for weekday in sorted(python_weekdays):
                if weekday > current_weekday:
                    days_ahead = weekday - current_weekday
                    return base_date + timedelta(days=days_ahead)

            days_ahead = 7 - current_weekday + min(python_weekdays)
            return base_date + timedelta(days=days_ahead)

        if schedule_type == "monthly":
            if not month_days:
                return None
            current_day = base_date.day
            for day in sorted(month_days):
                if day > current_day:
                    try:
                        return base_date.replace(day=day)
                    except ValueError:
                        continue

            if base_date.month == 12:
                next_month = base_date.replace(year=base_date.year + 1, month=1)
            else:
                next_month = base_date.replace(month=base_date.month + 1)

            try:
                return next_month.replace(day=min(month_days))
            except ValueError:
                return None

        return None

    @staticmethod
    def _next_weekly_date_after(d: date, python_weekdays: List[int]) -> Optional[date]:
        for delta in range(1, 8):
            nd = d + timedelta(days=delta)
            if nd.weekday() in python_weekdays:
                return nd
        return None

    @staticmethod
    def _next_monthly_date_after(d: date, month_days: List[int]) -> Optional[date]:
        for day in sorted(month_days):
            if day > d.day:
                try:
                    return date(d.year, d.month, day)
                except ValueError:
                    continue
        if d.month == 12:
            y, m = d.year + 1, 1
        else:
            y, m = d.year, d.month + 1
        for day in sorted(month_days):
            try:
                return date(y, m, day)
            except ValueError:
                continue
        return None

    @staticmethod
    def _first_weekly_on_or_after(dmin: date, python_weekdays: List[int]) -> Optional[date]:
        d = dmin
        for _ in range(370):
            if d.weekday() in python_weekdays:
                return d
            d += timedelta(days=1)
        return None

    @staticmethod
    def _first_monthly_on_or_after(dmin: date, month_days: List[int]) -> Optional[date]:
        d = dmin
        for _ in range(370):
            if d.day in month_days:
                return d
            d += timedelta(days=1)
        return None

    def _next_schedule_date_after(
        self,
        schedule_type: str,
        current: date,
        weekdays: Optional[List[int]],
        month_days: Optional[List[int]],
        start_date: Optional[datetime],
    ) -> Optional[date]:
        if schedule_type == "once":
            return None
        if schedule_type == "daily":
            return current + timedelta(days=1)
        if schedule_type == "weekly":
            if not weekdays:
                return None
            pyw = self._frontend_to_python_weekdays(weekdays)
            return self._next_weekly_date_after(current, pyw)
        if schedule_type == "monthly":
            if not month_days:
                return None
            return self._next_monthly_date_after(current, month_days)
        return None

    def _calculate_next_run_window(
        self,
        schedule_type: str,
        spec: WindowScheduleSpec,
        weekdays: Optional[List[int]] = None,
        month_days: Optional[List[int]] = None,
        start_date: Optional[datetime] = None,
        last_fired: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """时段+间隔：在窗口内按格点重复；last_fired 用于入队后推算下一格点。"""
        now = datetime.now()
        if last_fired is not None:
            not_before = last_fired + timedelta(seconds=spec.interval_seconds)
        else:
            not_before = now

        if schedule_type == "once":
            if not start_date:
                return None
            if isinstance(start_date, datetime):
                d0 = start_date.date()
            else:
                d0 = start_date
            w_start, w_end = window_bounds_on_day(d0, spec)
            return next_grid_slot_in_window(
                w_start, w_end, spec.interval_seconds, not_before
            )

        min_d = now.date()
        if start_date:
            sd = start_date.date() if isinstance(start_date, datetime) else start_date
            if sd > min_d:
                min_d = sd

        if schedule_type == "daily":
            d_cur = min_d
        elif schedule_type == "weekly":
            if not weekdays:
                return None
            pyw = self._frontend_to_python_weekdays(weekdays)
            d_cur = self._first_weekly_on_or_after(min_d, pyw)
            if d_cur is None:
                return None
        elif schedule_type == "monthly":
            if not month_days:
                return None
            d_cur = self._first_monthly_on_or_after(min_d, month_days)
            if d_cur is None:
                return None
        else:
            return None

        for _ in range(400):
            w_start, w_end = window_bounds_on_day(d_cur, spec)
            slot = next_grid_slot_in_window(
                w_start, w_end, spec.interval_seconds, not_before
            )
            if slot is not None:
                return slot
            nxt = self._next_schedule_date_after(
                schedule_type, d_cur, weekdays, month_days, start_date
            )
            if nxt is None:
                return None
            d_cur = nxt
        return None

    def _calculate_next_run(
        self,
        schedule_type: str,
        schedule_time: str,
        weekdays: Optional[List[int]] = None,
        month_days: Optional[List[int]] = None,
        start_date: Optional[datetime] = None,
        last_fired: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """计算下次执行时间。点模式忽略 last_fired；窗口模式入队后传入 last_fired。"""
        try:
            spec = parse_broadcast_schedule_time(schedule_time)
            if isinstance(spec, PointScheduleSpec):
                return self._calculate_next_run_point(
                    schedule_type,
                    spec.hour,
                    spec.minute,
                    weekdays,
                    month_days,
                    start_date,
                )
            return self._calculate_next_run_window(
                schedule_type,
                spec,
                weekdays,
                month_days,
                start_date,
                last_fired=last_fired,
            )
        except Exception as e:
            logger.error(f"计算下次执行时间失败: {str(e)}")
            return None

    def _get_wecom_instance_from_config(self, config: BroadcastConfig) -> Optional[Tuple[WeComThirdPartyInstance, str]]:
        """
        通过 BroadcastConfig 获取企业微信实例和 guid
        
        Returns:
            (instance, guid) 元组，如果找不到则返回 None
        """
        try:
            # 获取微信配置
            wechat_config = self.db.query(WeChatConfig).filter(
                WeChatConfig.id == config.config_id
            ).first()
            
            if not wechat_config:
                logger.warning(f"未找到微信配置: config_id={config.config_id}")
                return None
            
            # 检查是否为企业微信配置
            if wechat_config.account_type != 'official':
                return None
            
            # 通过 wxid 匹配 wecom_user_id 查找实例
            instance = self.db.query(WeComThirdPartyInstance).filter(
                WeComThirdPartyInstance.wecom_user_id == wechat_config.wxid,
                WeComThirdPartyInstance.status == 2  # 已登录成功
            ).first()
            
            if instance:
                logger.debug(f"找到企业微信实例: guid={instance.guid}, config_id={config.config_id}")
                return (instance, instance.guid)
            else:
                logger.warning(f"未找到已登录的企业微信实例: wxid={wechat_config.wxid}, config_id={config.config_id}")
                return None
                
        except Exception as e:
            logger.error(f"获取企业微信实例失败: {str(e)}", exc_info=True)
            return None
    
    def _parse_target_id(self, target_name: str) -> Tuple[str, str]:
        """
        解析目标ID，支持格式: "external:userid", "internal:userid", "room:roomid", 或直接是ID
        
        Returns:
            (target_type, target_id) 元组
        """
        if ':' in target_name:
            parts = target_name.split(':', 1)
            return (parts[0], parts[1])
        else:
            # 如果没有前缀，默认作为聊天配置ID处理（向后兼容）
            return ('room', target_name)
    
    def _send_message(self, queue_item: BroadcastMessageQueue) -> Dict[str, Any]:
        """发送消息（实际实现）"""
        try:
            logger.info(f"开始发送消息到群组: {queue_item.target_groups}")
            logger.info(f"消息类型: {queue_item.message_type}")
            logger.info(f"消息内容: {queue_item.message_content}")
            
            # 外部API消息无 broadcast_config_id，直接按个人微信单条发送
            if queue_item.broadcast_config_id is None:
                if queue_item.message_type == 'COMBINED':
                    return self._send_combined_message(queue_item)
                return self._send_single_message(queue_item)
            
            # 获取配置信息
            config = self.get_config(queue_item.broadcast_config_id)
            if not config:
                raise ValueError("群发配置不存在")
            
            # 检查消息过期时间（仅对COMBINED类型）
            if queue_item.message_type == 'COMBINED':
                expire_result = self._check_message_expiration(queue_item)
                if not expire_result['valid']:
                    logger.warning(f"消息已过期，跳过发送: {expire_result['reason']}")
                    return {
                        "success": False,
                        "total_groups": len(queue_item.target_groups),
                        "success_count": 0,
                        "failed_count": len(queue_item.target_groups),
                        "results": [{"group_name": group, "success": False, "error": "消息已过期"} for group in queue_item.target_groups],
                        "timestamp": datetime.now().isoformat(),
                        "expired": True
                    }
            
            # 检查是否为企业微信配置
            wecom_instance_info = self._get_wecom_instance_from_config(config)
            if wecom_instance_info:
                # 企业微信发送
                instance, guid = wecom_instance_info
                if queue_item.message_type == 'COMBINED':
                    return self._send_wecom_combined_message(queue_item, instance, guid)
                else:
                    return self._send_wecom_single_message(queue_item, instance, guid)
            else:
                # 个人微信发送（原有逻辑）
                if queue_item.message_type == 'COMBINED':
                    return self._send_combined_message(queue_item)
                else:
                    return self._send_single_message(queue_item)
            
        except Exception as e:
            logger.error(f"发送消息失败: {str(e)}")
            raise
    
    def _check_message_expiration(self, queue_item: BroadcastMessageQueue) -> Dict[str, Any]:
        """检查消息是否过期"""
        try:
            # 解析组合消息数据
            combined_data = json.loads(queue_item.message_content)
            expire_minutes = combined_data.get('expire_minutes', 60)
            
            # 计算预定发送时间和当前时间的差异
            scheduled_time = queue_item.scheduled_time
            current_time = datetime.now()
            
            # 如果当前时间晚于预定时间超过expire_minutes分钟，则认为过期
            time_diff = (current_time - scheduled_time).total_seconds() / 60
            if time_diff > expire_minutes:
                return {
                    'valid': False,
                    'reason': f'消息预定发送时间已超过{expire_minutes}分钟，当前延迟{time_diff:.1f}分钟'
                }
            
            return {'valid': True, 'reason': '消息未过期'}
            
        except Exception as e:
            logger.error(f"检查消息过期时间失败: {str(e)}")
            # 如果解析失败，默认认为未过期
            return {'valid': True, 'reason': '无法解析过期时间，默认发送'}
    
    def _send_combined_message(self, queue_item: BroadcastMessageQueue) -> Dict[str, Any]:
        """发送组合消息"""
        try:
            # 解析组合消息数据
            combined_data = json.loads(queue_item.message_content)
            messages = combined_data.get('messages', [])
            
            if not messages:
                raise ValueError("组合消息数据为空")
            
            # 发送消息到每个群组
            total_groups = len(queue_item.target_groups)
            success_count = 0
            failed_count = 0
            results = []
            
            for group_name in queue_item.target_groups:
                group_success = True
                group_results = []
                
                try:
                    # 依次发送每个消息
                    for i, msg in enumerate(messages):
                        if not msg.get('content'):
                            continue
                            
                        from schemas.wechat import MessageSend, MessageType
                        message_send = MessageSend(
                            chat_id=group_name,
                            content=msg['content'],
                            message_type=MessageType(msg.get('type', 'text'))
                        )
                        
                        result = self.wechat_service.send_message(message_send)
                        group_results.append({
                            "message_index": i + 1,
                            "message_type": msg.get('type', 'text'),
                            "success": result.success,
                            "message_id": result.message_id if result.success else None,
                            "error": result.error if not result.success else None
                        })
                        
                        if not result.success:
                            group_success = False
                            break
                    
                    if group_success:
                        results.append({
                            "group_name": group_name,
                            "success": True,
                            "message_count": len(messages),
                            "messages": group_results
                        })
                        success_count += 1
                    else:
                        results.append({
                            "group_name": group_name,
                            "success": False,
                            "message_count": len(messages),
                            "messages": group_results
                        })
                        failed_count += 1
                        
                except Exception as e:
                    results.append({
                        "group_name": group_name,
                        "success": False,
                        "error": str(e),
                        "message_count": len(messages)
                    })
                    failed_count += 1
            
            return {
                "success": failed_count == 0,
                "total_groups": total_groups,
                "success_count": success_count,
                "failed_count": failed_count,
                "results": results,
                "timestamp": datetime.now().isoformat(),
                "message_type": "COMBINED"
            }
            
        except Exception as e:
            logger.error(f"发送组合消息失败: {str(e)}")
            raise
    
    def _send_single_message(self, queue_item: BroadcastMessageQueue) -> Dict[str, Any]:
        """发送单个消息"""
        try:
            # 构建消息发送对象
            from schemas.wechat import MessageSend, MessageType
            
            message_send = MessageSend(
                chat_id="",  # 这里需要根据群组/私聊名称查找实际的聊天配置ID
                content=queue_item.message_content,
                message_type=MessageType(queue_item.message_type)
            )
            
            # 发送消息到每个群组
            total_groups = len(queue_item.target_groups)
            success_count = 0
            failed_count = 0
            results = []
            
            for group_name in queue_item.target_groups:
                try:
                    # 发送消息
                    message_send.chat_id = group_name
                    result = self.wechat_service.send_message(message_send)
                    
                    if result.success:
                        results.append({
                            "group_name": group_name,
                            "success": True,
                            "message_id": result.message_id
                        })
                        success_count += 1
                    else:
                        results.append({
                            "group_name": group_name,
                            "success": False,
                            "error": result.error
                        })
                        failed_count += 1
                        
                except Exception as e:
                    results.append({
                        "group_name": group_name,
                        "success": False,
                        "error": str(e)
                    })
                    failed_count += 1
            
            return {
                "success": failed_count == 0,
                "total_groups": total_groups,
                "success_count": success_count,
                "failed_count": failed_count,
                "results": results,
                "timestamp": datetime.now().isoformat(),
                "message_type": queue_item.message_type
            }
            
        except Exception as e:
            logger.error(f"发送单个消息失败: {str(e)}")
            raise
    
    def _send_wecom_single_message(
        self, 
        queue_item: BroadcastMessageQueue, 
        instance: WeComThirdPartyInstance, 
        guid: str
    ) -> Dict[str, Any]:
        """发送企业微信单个消息"""
        try:
            # 获取服务器地址和授权码
            config_manager = get_config_manager(self.db)
            server_url = config_manager.get_config('wecom_third_party.server_url', '')
            if not server_url:
                raise ValueError("企业微信服务器地址未配置")
            
            from services.wecom_third_party_service import WeComThirdPartyService
            wecom_service = WeComThirdPartyService(server_url=server_url, db=self.db)
            
            # 发送消息到每个目标
            total_targets = len(queue_item.target_groups)
            success_count = 0
            failed_count = 0
            results = []
            
            for target_name in queue_item.target_groups:
                try:
                    # 解析目标ID（支持 "external:userid", "internal:userid", "room:roomid" 格式）
                    target_type, target_id = self._parse_target_id(target_name)
                    
                    # 根据消息类型发送
                    if queue_item.message_type == 'text':
                        # 发送文本消息
                        result = wecom_service.send_text_message(
                            guid=guid,
                            content=queue_item.message_content,
                            to_id=target_id,
                            license_code=instance.license_code
                        )
                        
                        # send_text_message 返回的是 data 字典（不包含 code 字段）
                        # 如果正常返回（不抛异常），视为成功
                        if result is not None:
                            # 检查是否包含 pending 标记（超时但已受理的情况）
                            if result.get('pending'):
                                logger.info(f"消息发送已受理但底层超时: target={target_name}")
                            
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": True
                            })
                            success_count += 1
                        else:
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": False,
                                "error": "发送失败：返回结果为空"
                            })
                            failed_count += 1
                    elif queue_item.message_type == 'image':
                        # 发送图片消息（按文件名/路径上传并发送）
                        file_path = queue_item.message_content.strip()
                        if not file_path:
                            raise ValueError("图片消息缺少文件路径")
                        
                        result = wecom_service.send_image_message_by_file_name(
                            guid=guid,
                            filename_or_path=file_path,
                            to_id=target_id,
                            license_code=instance.license_code
                        )
                        
                        # send_image_message_by_file_name 返回的是 data 字典（不包含 code 字段）
                        if result is not None:
                            if result.get('pending'):
                                logger.info(f"图片消息发送已受理但底层超时: target={target_name}")
                            
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": True,
                                "filename": result.get("filename", file_path)
                            })
                            success_count += 1
                        else:
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": False,
                                "error": "发送失败：返回结果为空"
                            })
                            failed_count += 1
                    elif queue_item.message_type == 'file':
                        file_path = queue_item.message_content.strip()
                        if not file_path:
                            raise ValueError("文件消息缺少文件路径")
                        result = wecom_service.send_file_message_by_file_name(
                            guid=guid,
                            filename_or_path=file_path,
                            to_id=target_id,
                            license_code=instance.license_code
                        )
                        if result is not None:
                            if result.get('pending'):
                                logger.info(f"文件消息发送已受理但底层超时: target={target_name}")
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": True,
                                "filename": result.get("filename", file_path)
                            })
                            success_count += 1
                        else:
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": False,
                                "error": "发送失败：返回结果为空"
                            })
                            failed_count += 1
                    elif queue_item.message_type == 'video':
                        file_path = queue_item.message_content.strip()
                        if not file_path:
                            raise ValueError("视频消息缺少文件路径")
                        result = wecom_service.send_video_message_by_file_name(
                            guid=guid,
                            filename_or_path=file_path,
                            to_id=target_id,
                            license_code=instance.license_code
                        )
                        if result is not None:
                            if result.get('pending'):
                                logger.info(f"视频消息发送已受理但底层超时: target={target_name}")
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": True,
                                "filename": result.get("filename", file_path)
                            })
                            success_count += 1
                        else:
                            results.append({
                                "target": target_name,
                                "target_type": target_type,
                                "target_id": target_id,
                                "success": False,
                                "error": "发送失败：返回结果为空"
                            })
                            failed_count += 1
                    else:
                        error_msg = f"不支持的消息类型: {queue_item.message_type}"
                        results.append({
                            "target": target_name,
                            "target_type": target_type,
                            "target_id": target_id,
                            "success": False,
                            "error": error_msg
                        })
                        failed_count += 1
                        
                except Exception as e:
                    logger.error(f"发送消息到目标失败: target={target_name}, error={str(e)}", exc_info=True)
                    results.append({
                        "target": target_name,
                        "target_type": target_type if 'target_type' in locals() else 'unknown',
                        "target_id": target_id if 'target_id' in locals() else target_name,
                        "success": False,
                        "error": str(e)
                    })
                    failed_count += 1
            
            return {
                "success": failed_count == 0,
                "total_targets": total_targets,
                "success_count": success_count,
                "failed_count": failed_count,
                "results": results,
                "timestamp": datetime.now().isoformat(),
                "message_type": queue_item.message_type,
                "platform": "wecom"
            }
            
        except Exception as e:
            logger.error(f"发送企业微信单个消息失败: {str(e)}", exc_info=True)
            raise
    
    def _send_wecom_combined_message(
        self, 
        queue_item: BroadcastMessageQueue, 
        instance: WeComThirdPartyInstance, 
        guid: str
    ) -> Dict[str, Any]:
        """发送企业微信组合消息"""
        try:
            # 解析组合消息数据
            combined_data = json.loads(queue_item.message_content)
            messages = combined_data.get('messages', [])
            
            if not messages:
                raise ValueError("组合消息数据为空")
            
            # 获取服务器地址和授权码
            config_manager = get_config_manager(self.db)
            server_url = config_manager.get_config('wecom_third_party.server_url', '')
            if not server_url:
                raise ValueError("企业微信服务器地址未配置")
            
            from services.wecom_third_party_service import WeComThirdPartyService
            wecom_service = WeComThirdPartyService(server_url=server_url, db=self.db)
            
            # 发送消息到每个目标
            total_targets = len(queue_item.target_groups)
            success_count = 0
            failed_count = 0
            results = []
            
            for target_name in queue_item.target_groups:
                group_success = True
                group_results = []
                target_type, target_id = self._parse_target_id(target_name)
                
                try:
                    # 依次发送每个消息
                    for i, msg in enumerate(messages):
                        if not msg.get('content'):
                            continue
                        
                        msg_type = msg.get('type', 'text')
                        msg_content = msg['content']
                        
                        if msg_type == 'text':
                            try:
                                result = wecom_service.send_text_message(
                                    guid=guid,
                                    content=msg_content,
                                    to_id=target_id,
                                    license_code=instance.license_code
                                )
                                
                                # send_text_message 返回的是 data 字典（不包含 code 字段）
                                # 如果正常返回（不抛异常），视为成功
                                # 如果返回结果包含 pending 标记，也视为成功
                                if result is not None:
                                    # 检查是否包含 pending 标记（超时但已受理的情况）
                                    if result.get('pending'):
                                        logger.info(f"消息发送已受理但底层超时: target={target_name}, message_index={i+1}")
                                    
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": True
                                    })
                                else:
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": False,
                                        "error": "发送失败：返回结果为空"
                                    })
                                    group_success = False
                                    break
                            except Exception as e:
                                error_msg = str(e)
                                logger.error(f"发送文本消息失败: target={target_name}, message_index={i+1}, error={error_msg}", exc_info=True)
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                        elif msg_type == 'image':
                            try:
                                file_path = msg_content.strip()
                                if not file_path:
                                    raise ValueError("图片消息缺少文件路径")
                                
                                result = wecom_service.send_image_message_by_file_name(
                                    guid=guid,
                                    filename_or_path=file_path,
                                    to_id=target_id,
                                    license_code=instance.license_code
                                )
                                
                                if result is not None:
                                    if result.get('pending'):
                                        logger.info(f"图片消息发送已受理但底层超时: target={target_name}, message_index={i+1}")
                                    
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": True,
                                        "filename": result.get("filename", file_path)
                                    })
                                else:
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": False,
                                        "error": "发送失败：返回结果为空"
                                    })
                                    group_success = False
                                    break
                            except FileNotFoundError as e:
                                error_msg = f"图片文件不存在: {str(e)}"
                                logger.error(f"发送图片消息失败: target={target_name}, message_index={i+1}, error={error_msg}")
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                            except Exception as e:
                                error_msg = str(e)
                                logger.error(f"发送图片消息失败: target={target_name}, message_index={i+1}, error={error_msg}", exc_info=True)
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                        elif msg_type == 'file':
                            try:
                                file_path = msg_content.strip()
                                if not file_path:
                                    raise ValueError("文件消息缺少文件路径")
                                result = wecom_service.send_file_message_by_file_name(
                                    guid=guid,
                                    filename_or_path=file_path,
                                    to_id=target_id,
                                    license_code=instance.license_code
                                )
                                if result is not None:
                                    if result.get('pending'):
                                        logger.info(f"文件消息发送已受理但底层超时: target={target_name}, message_index={i+1}")
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": True,
                                        "filename": result.get("filename", file_path)
                                    })
                                else:
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": False,
                                        "error": "发送失败：返回结果为空"
                                    })
                                    group_success = False
                                    break
                            except (FileNotFoundError, ValueError) as e:
                                error_msg = str(e)
                                logger.error(f"发送文件消息失败: target={target_name}, message_index={i+1}, error={error_msg}")
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                            except Exception as e:
                                error_msg = str(e)
                                logger.error(f"发送文件消息失败: target={target_name}, message_index={i+1}, error={error_msg}", exc_info=True)
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                        elif msg_type == 'video':
                            try:
                                file_path = msg_content.strip()
                                if not file_path:
                                    raise ValueError("视频消息缺少文件路径")
                                result = wecom_service.send_video_message_by_file_name(
                                    guid=guid,
                                    filename_or_path=file_path,
                                    to_id=target_id,
                                    license_code=instance.license_code
                                )
                                if result is not None:
                                    if result.get('pending'):
                                        logger.info(f"视频消息发送已受理但底层超时: target={target_name}, message_index={i+1}")
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": True,
                                        "filename": result.get("filename", file_path)
                                    })
                                else:
                                    group_results.append({
                                        "message_index": i + 1,
                                        "message_type": msg_type,
                                        "success": False,
                                        "error": "发送失败：返回结果为空"
                                    })
                                    group_success = False
                                    break
                            except (FileNotFoundError, ValueError) as e:
                                error_msg = str(e)
                                logger.error(f"发送视频消息失败: target={target_name}, message_index={i+1}, error={error_msg}")
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                            except Exception as e:
                                error_msg = str(e)
                                logger.error(f"发送视频消息失败: target={target_name}, message_index={i+1}, error={error_msg}", exc_info=True)
                                group_results.append({
                                    "message_index": i + 1,
                                    "message_type": msg_type,
                                    "success": False,
                                    "error": error_msg
                                })
                                group_success = False
                                break
                        else:
                            group_results.append({
                                "message_index": i + 1,
                                "message_type": msg_type,
                                "success": False,
                                "error": f"不支持的消息类型: {msg_type}"
                            })
                            group_success = False
                            break
                    
                    if group_success:
                        results.append({
                            "target": target_name,
                            "target_type": target_type,
                            "target_id": target_id,
                            "success": True,
                            "message_count": len(messages),
                            "messages": group_results
                        })
                        success_count += 1
                    else:
                        results.append({
                            "target": target_name,
                            "target_type": target_type,
                            "target_id": target_id,
                            "success": False,
                            "message_count": len(messages),
                            "messages": group_results
                        })
                        failed_count += 1
                        
                except Exception as e:
                    logger.error(f"发送组合消息到目标失败: target={target_name}, error={str(e)}", exc_info=True)
                    results.append({
                        "target": target_name,
                        "target_type": target_type,
                        "target_id": target_id,
                        "success": False,
                        "error": str(e),
                        "message_count": len(messages)
                    })
                    failed_count += 1
            
            return {
                "success": failed_count == 0,
                "total_targets": total_targets,
                "success_count": success_count,
                "failed_count": failed_count,
                "results": results,
                "timestamp": datetime.now().isoformat(),
                "message_type": "COMBINED",
                "platform": "wecom"
            }
            
        except Exception as e:
            logger.error(f"发送企业微信组合消息失败: {str(e)}", exc_info=True)
            raise

    def get_queue_status(self) -> Dict[str, Any]:
        """获取队列状态"""
        try:
            # 统计队列中各种状态的消息数量
            total_pending = self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.status == "pending"
            ).count()
            
            total_processing = self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.status == "processing"
            ).count()
            
            total_completed = self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.status == "completed"
            ).count()
            
            total_failed = self.db.query(BroadcastMessageQueue).filter(
                BroadcastMessageQueue.status == "failed"
            ).count()
            
            status_data = {
                "status": "running",
                "thread_alive": True,  # 这里可以根据实际情况判断
                "total_pending": total_pending,
                "total_processing": total_processing,
                "total_completed": total_completed,
                "total_failed": total_failed,
                "last_check": datetime.now().isoformat()
            }
            
            return success_response(data=status_data, message="获取队列状态成功")
            
        except Exception as e:
            logger.error(f"获取队列状态失败: {str(e)}")
            return error_response(message=f"获取队列状态失败: {str(e)}")

    def get_scheduler_status(self) -> Dict[str, Any]:
        """获取调度器状态"""
        try:
            # 统计配置数量
            total_configs = self.db.query(BroadcastConfig).count()
            enabled_configs = self.db.query(BroadcastConfig).filter(
                BroadcastConfig.enabled == True
            ).count()
            active_configs = self.db.query(BroadcastConfig).filter(
                and_(
                    BroadcastConfig.enabled == True,
                    BroadcastConfig.status == "active"
                )
            ).count()
            
            # 找到下一个执行时间
            next_execution = self.db.query(BroadcastConfig).filter(
                and_(
                    BroadcastConfig.enabled == True,
                    BroadcastConfig.next_run.isnot(None)
                )
            ).order_by(BroadcastConfig.next_run.asc()).first()
            
            status_data = {
                "status": "running",
                "thread_alive": True,  # 这里可以根据实际情况判断
                "total_configs": total_configs,
                "enabled_configs": enabled_configs,
                "active_configs": active_configs,
                "next_execution": next_execution.next_run.isoformat() if next_execution and next_execution.next_run else None,
                "last_check": datetime.now().isoformat()
            }
            
            return success_response(data=status_data, message="获取调度器状态成功")
            
        except Exception as e:
            logger.error(f"获取调度器状态失败: {str(e)}")
            return error_response(message=f"获取调度器状态失败: {str(e)}")

    def restart_queue_processor(self) -> Dict[str, Any]:
        """重启队列处理器"""
        try:
            # 这里可以添加重启队列处理器的逻辑
            # 比如重新初始化队列、清理状态等
            
            logger.info("队列处理器重启成功")
            return success_response(message="队列处理器重启成功")
            
        except Exception as e:
            logger.error(f"重启队列处理器失败: {str(e)}")
            return error_response(message=f"重启队列处理器失败: {str(e)}")

    def restart_scheduler(self) -> Dict[str, Any]:
        """重启调度器"""
        try:
            # 这里可以添加重启调度器的逻辑
            # 比如重新加载配置、重新计算执行时间等
            
            logger.info("调度器重启成功")
            return success_response(message="调度器重启成功")
            
        except Exception as e:
            logger.error(f"重启调度器失败: {str(e)}")
            return error_response(message=f"重启调度器失败: {str(e)}")

    def refresh_configs(self) -> Dict[str, Any]:
        """刷新配置"""
        try:
            # 重新计算所有启用配置的下次执行时间
            configs = self.db.query(BroadcastConfig).filter(
                BroadcastConfig.enabled == True
            ).all()
            
            updated_count = 0
            for config in configs:
                if config.schedule_type != "once":  # 一次性任务不需要刷新
                    new_next_run = self._calculate_next_run(
                        config.schedule_type,
                        config.schedule_time,
                        config.weekdays,
                        config.month_days,
                        config.start_date
                    )
                    if new_next_run != config.next_run:
                        config.next_run = new_next_run
                        updated_count += 1
            
            self.db.commit()
            
            logger.info(f"刷新配置成功，更新了 {updated_count} 个配置")
            return success_response(message=f"刷新配置成功，更新了 {updated_count} 个配置")
            
        except Exception as e:
            logger.error(f"刷新配置失败: {str(e)}")
            self.db.rollback()
            return error_response(message=f"刷新配置失败: {str(e)}")