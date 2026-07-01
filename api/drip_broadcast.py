"""
顺序滴灌式定时群发 API
"""

import io
from typing import Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status as http_status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from config.logging import api_logger
from core.dependencies import get_db, require_wechat_read, require_wechat_write
from database.drip_broadcast_repository import (
    DripBroadcastConfigRepository,
    DripBroadcastContactRepository,
)
from models.drip_broadcast import DripBroadcastConfig
from schemas.drip_broadcast import (
    DripBroadcastConfigCreate,
    DripBroadcastConfigUpdate,
    DripBroadcastExcelImportResult,
    DripBroadcastStartRequest,
    DripContactItem,
    DripContactRecord,
)
from services.drip_broadcast_runner import get_drip_broadcast_runner
from utils import drip_broadcast_excel
from utils.response import error_response, pagination_response, success_response

router = APIRouter()

ACTIVE_STATUSES = ("running", "waiting")


def _serialize_config(config: DripBroadcastConfig) -> dict:
    return {
        "id": config.id,
        "name": config.name,
        "description": config.description,
        "channel": config.channel,
        "wechat_config_id": config.wechat_config_id,
        "interval_min_seconds": config.interval_min_seconds,
        "interval_max_seconds": config.interval_max_seconds,
        "time_windows": config.time_windows or [],
        "day_mode": config.day_mode,
        "weekdays": config.weekdays or [],
        "month_days": config.month_days or [],
        "dates": config.dates or [],
        "message_groups": config.message_groups or [],
        "tag_on_success": config.tag_on_success,
        "contacts_source": config.contacts_source or [],
        "status": config.status,
        "stop_requested": bool(config.stop_requested),
        "current_round": config.current_round or 0,
        "started_at": config.started_at.isoformat() if config.started_at else None,
        "completed_at": config.completed_at.isoformat() if config.completed_at else None,
        "total_contacts": config.total_contacts or 0,
        "sent_count": config.sent_count or 0,
        "failed_count": config.failed_count or 0,
    }


def _apply_payload(config: DripBroadcastConfig, data: DripBroadcastConfigUpdate) -> None:
    config.name = data.name
    config.description = data.description
    config.channel = data.channel
    config.wechat_config_id = data.wechat_config_id
    config.interval_min_seconds = data.interval_min_minutes * 60
    config.interval_max_seconds = data.interval_max_minutes * 60
    config.time_windows = [w.model_dump() for w in data.time_windows]
    config.day_mode = data.day_mode
    config.weekdays = data.weekdays
    config.month_days = data.month_days
    config.dates = data.dates
    config.message_groups = [
        [item.model_dump() for item in g.messages] for g in data.message_groups
    ]
    config.tag_on_success = data.tag_on_success
    config.contacts_source = [c.model_dump() for c in data.contacts]


@router.post("/configs", response_model=dict, summary="创建滴灌群发配置")
async def create_config(
    data: DripBroadcastConfigCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_wechat_write),
):
    try:
        config = DripBroadcastConfig(status="idle", current_round=0)
        _apply_payload(config, data)
        db.add(config)
        db.commit()
        db.refresh(config)
        return success_response(data=_serialize_config(config), message="创建成功")
    except Exception as e:
        db.rollback()
        api_logger.error(f"创建滴灌群发配置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"创建失败: {str(e)}")


@router.get("/configs", response_model=dict, summary="列出滴灌群发配置")
async def list_configs(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    channel: Optional[Literal["personal", "wecom"]] = Query(None, description="按通道过滤"),
    db: Session = Depends(get_db),
    current_user=Depends(require_wechat_read),
):
    repo = DripBroadcastConfigRepository(db)
    filters = {"channel": channel} if channel else None
    items = repo.get_multi(skip=skip, limit=limit, filters=filters, order_by="-id")
    total = repo.count(filters=filters)
    return pagination_response(
        list_data=[_serialize_config(c) for c in items],
        total=total,
        page=skip // limit + 1,
        page_size=limit,
    )


@router.get("/configs/{config_id}", response_model=dict, summary="获取滴灌群发配置详情")
async def get_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_wechat_read),
):
    config = DripBroadcastConfigRepository(db).get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail="配置不存在")
    return success_response(data=_serialize_config(config))


@router.put("/configs/{config_id}", response_model=dict, summary="更新滴灌群发配置")
async def update_config(
    config_id: int,
    data: DripBroadcastConfigUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(require_wechat_write),
):
    config = DripBroadcastConfigRepository(db).get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail="配置不存在")
    if config.status in ACTIVE_STATUSES:
        raise HTTPException(status_code=409, detail="任务运行中，无法修改配置")
    try:
        _apply_payload(config, data)
        db.commit()
        db.refresh(config)
        return success_response(data=_serialize_config(config), message="更新成功")
    except Exception as e:
        db.rollback()
        api_logger.error(f"更新滴灌群发配置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"更新失败: {str(e)}")


@router.delete("/configs/{config_id}", response_model=dict, summary="删除滴灌群发配置")
async def delete_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_wechat_write),
):
    repo = DripBroadcastConfigRepository(db)
    config = repo.get(config_id)
    if not config:
        raise HTTPException(status_code=404, detail="配置不存在")
    if config.status in ACTIVE_STATUSES:
        raise HTTPException(status_code=409, detail="任务运行中，无法删除配置")
    repo.delete(config_id)
    return success_response(message="删除成功")


@router.post("/start", response_model=dict, summary="启动滴灌群发任务")
async def start_task(
    data: DripBroadcastStartRequest,
    current_user=Depends(require_wechat_write),
):
    try:
        get_drip_broadcast_runner().start(data.config_id)
        return success_response(message="群发任务已启动")
    except ValueError as e:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        api_logger.error(f"启动滴灌群发任务失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"启动失败: {str(e)}")


@router.post("/stop", response_model=dict, summary="停止滴灌群发任务")
async def stop_task(
    data: DripBroadcastStartRequest,
    current_user=Depends(require_wechat_write),
):
    stopped = get_drip_broadcast_runner().stop(data.config_id)
    if not stopped:
        return error_response(message="当前没有正在运行的群发任务")
    return success_response(message="已请求停止群发任务")


@router.post("/start-next-round", response_model=dict, summary="开始下一轮群发")
async def start_next_round(
    data: DripBroadcastStartRequest,
    current_user=Depends(require_wechat_write),
):
    try:
        get_drip_broadcast_runner().start_next_round(data.config_id)
        return success_response(message="下一轮群发已启动")
    except ValueError as e:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        api_logger.error(f"开始下一轮群发失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"启动失败: {str(e)}")


@router.get("/status", response_model=dict, summary="获取滴灌群发任务状态")
async def get_status(
    config_id: int = Query(...),
    current_user=Depends(require_wechat_read),
):
    status_data = get_drip_broadcast_runner().get_status(config_id)
    return success_response(data=status_data)


@router.get(
    "/configs/{config_id}/contacts", response_model=dict, summary="查看逐联系人记录"
)
async def list_contacts(
    config_id: int,
    status: Optional[str] = Query(None),
    round: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user=Depends(require_wechat_read),
):
    repo = DripBroadcastContactRepository(db)
    rows = repo.list_contacts(
        config_id, round_number=round, status=status, skip=skip, limit=limit
    )
    data = [
        DripContactRecord(
            id=r.id,
            round_number=r.round_number,
            sequence=r.sequence,
            identifier=r.identifier,
            display_name=r.display_name,
            status=r.status,
            message_group_index=r.message_group_index,
            messages_sent=r.messages_sent or 0,
            tag_set=bool(r.tag_set),
            tag_error=r.tag_error,
            sent_at=r.sent_at.isoformat() if r.sent_at else None,
            error=r.error,
            attempt_count=r.attempt_count or 0,
        ).model_dump()
        for r in rows
    ]
    return success_response(data=data)


@router.get("/excel-template", summary="下载联系人 Excel 模板")
async def excel_template(current_user=Depends(require_wechat_read)):
    content = drip_broadcast_excel.create_template_bytes()
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=drip_broadcast_template.xlsx"},
    )


@router.post("/excel-import", response_model=dict, summary="导入联系人 Excel")
async def excel_import(
    file: UploadFile = File(...),
    current_user=Depends(require_wechat_write),
):
    try:
        content = await file.read()
        rows = drip_broadcast_excel.parse_excel_bytes(content)
        contacts = [
            DripContactItem(
                identifier=r["identifier"], display_name=r.get("display_name") or None
            )
            for r in rows
        ]
        result = DripBroadcastExcelImportResult(
            total_rows=len(rows),
            valid_rows=len(contacts),
            contacts=contacts,
            errors=[] if contacts else ["Excel 文件为空或没有有效数据行"],
        )
        return success_response(data=result.model_dump(), message="导入成功")
    except ValueError as e:
        return error_response(message=str(e))
    except Exception as e:
        api_logger.error(f"导入滴灌群发 Excel 失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"导入失败: {str(e)}")
