"""
定时推送API模块

提供定时任务管理的RESTful API接口。
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database.base import get_db
from core.dependencies import get_current_user, require_permission
from models.user import User
from schemas.scheduled_task import (
    ScheduledTaskCreate,
    ScheduledTaskUpdate,
    ScheduledTaskInDB,
    TaskStatus,
    TaskType,
    TaskExecutionInDB
)
from services.scheduled_task_service import scheduled_task_service
from utils.response import success_response, error_response

router = APIRouter(prefix="/scheduled-tasks", tags=["定时推送"])


@router.post("/", response_model=dict)
async def create_scheduled_task(
    task_data: ScheduledTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:write"))
):
    """创建定时任务"""
    try:
        # 设置创建者
        task_data.created_by = current_user.id
        
        # 创建任务
        task = scheduled_task_service.create_task(db, task_data)
        
        return success_response(
            data=task,
            message="定时任务创建成功"
        )
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建定时任务失败: {str(e)}")


@router.get("/", response_model=dict)
async def get_scheduled_tasks(
    skip: int = Query(0, ge=0, description="跳过的记录数"),
    limit: int = Query(100, ge=1, le=1000, description="返回的记录数"),
    task_type: Optional[str] = Query(None, description="任务类型过滤"),
    status: Optional[str] = Query(None, description="任务状态过滤"),
    is_active: Optional[str] = Query(None, description="是否激活过滤"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:read"))
):
    """获取定时任务列表"""
    try:
        # 处理查询参数
        processed_task_type = None
        if task_type and task_type.strip():
            try:
                processed_task_type = TaskType(task_type.strip())
            except ValueError:
                # 如果任务类型无效，忽略该过滤条件
                pass
        
        processed_status = None
        if status and status.strip():
            try:
                processed_status = TaskStatus(status.strip())
            except ValueError:
                # 如果状态无效，忽略该过滤条件
                pass
        
        processed_is_active = None
        if is_active is not None and is_active.strip():
            if is_active.strip().lower() in ['true', '1', 'yes', 'on']:
                processed_is_active = True
            elif is_active.strip().lower() in ['false', '0', 'no', 'off']:
                processed_is_active = False
        
        tasks = scheduled_task_service.get_tasks(
            db=db,
            skip=skip,
            limit=limit,
            task_type=processed_task_type,
            status=processed_status,
            is_active=processed_is_active
        )
        
        return success_response(
            data=tasks,
            message="获取定时任务列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取定时任务列表失败: {str(e)}")


@router.get("/{task_id}", response_model=dict)
async def get_scheduled_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:read"))
):
    """根据ID获取定时任务详情"""
    try:
        task = scheduled_task_service.get_task(db, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="定时任务不存在")
        
        return success_response(
            data=task,
            message="获取定时任务详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取定时任务详情失败: {str(e)}")


@router.put("/{task_id}", response_model=dict)
async def update_scheduled_task(
    task_id: int,
    task_data: ScheduledTaskUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:write"))
):
    """更新定时任务"""
    try:
        task = scheduled_task_service.update_task(db, task_id, task_data)
        if not task:
            raise HTTPException(status_code=404, detail="定时任务不存在")
        
        return success_response(
            data=task,
            message="定时任务更新成功"
        )
        
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新定时任务失败: {str(e)}")


@router.delete("/{task_id}", response_model=dict)
async def delete_scheduled_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:delete"))
):
    """删除定时任务"""
    try:
        success = scheduled_task_service.delete_task(db, task_id)
        if not success:
            raise HTTPException(status_code=404, detail="定时任务不存在")
        
        return success_response(
            data={"deleted": True},
            message="定时任务删除成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除定时任务失败: {str(e)}")


@router.post("/{task_id}/activate", response_model=dict)
async def activate_scheduled_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:write"))
):
    """激活定时任务"""
    try:
        success = scheduled_task_service.activate_task(db, task_id)
        if not success:
            raise HTTPException(status_code=404, detail="定时任务不存在")
        
        return success_response(
            data={"activated": True},
            message="定时任务激活成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"激活定时任务失败: {str(e)}")


@router.post("/{task_id}/deactivate", response_model=dict)
async def deactivate_scheduled_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:write"))
):
    """停用定时任务"""
    try:
        success = scheduled_task_service.deactivate_task(db, task_id)
        if not success:
            raise HTTPException(status_code=404, detail="定时任务不存在")
        
        return success_response(
            data={"deactivated": True},
            message="定时任务停用成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"停用定时任务失败: {str(e)}")


@router.post("/{task_id}/execute", response_model=dict)
async def execute_scheduled_task_immediately(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:execute"))
):
    """立即执行定时任务"""
    try:
        result = scheduled_task_service.execute_task_immediately(db, task_id)
        
        return success_response(
            data=result,
            message="任务执行完成" if result["success"] else "任务执行失败"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"执行定时任务失败: {str(e)}")


@router.get("/{task_id}/history", response_model=dict)
async def get_task_execution_history(
    task_id: int,
    limit: int = Query(50, ge=1, le=500, description="返回的历史记录数"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("scheduled_task:read"))
):
    """获取任务执行历史"""
    try:
        history = scheduled_task_service.get_task_execution_history(db, task_id, limit)
        
        return success_response(
            data=history,
            message="获取执行历史成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取执行历史失败: {str(e)}")


@router.get("/types/", response_model=dict)
async def get_task_types(
    current_user: User = Depends(require_permission("scheduled_task:read"))
):
    """获取支持的任务类型列表"""
    try:
        task_types = [
            {
                "value": TaskType.MESSAGE_PUSH.value,
                "label": "消息推送",
                "description": "向指定群组推送消息"
            },
            {
                "value": TaskType.GROUP_NOTIFICATION.value,
                "label": "群组通知",
                "description": "发送群组通知消息"
            },
            {
                "value": TaskType.DATA_BACKUP.value,
                "label": "数据备份",
                "description": "执行系统数据备份"
            },
            {
                "value": TaskType.SYSTEM_MAINTENANCE.value,
                "label": "系统维护",
                "description": "执行系统维护任务"
            }
        ]
        
        return success_response(
            data=task_types,
            message="获取任务类型成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取任务类型失败: {str(e)}")


@router.get("/scheduler/status", response_model=dict)
async def get_scheduler_status(
    current_user: User = Depends(require_permission("scheduled_task:read"))
):
    """获取调度器状态"""
    try:
        scheduler = scheduled_task_service.scheduler
        
        status_info = {
            "running": scheduler.running,
            "job_count": len(scheduler.get_jobs()),
            "next_jobs": []
        }
        
        # 获取即将执行的任务
        jobs = scheduler.get_jobs()
        for job in sorted(jobs, key=lambda x: x.next_run_time or datetime.max)[:5]:
            if job.next_run_time:
                status_info["next_jobs"].append({
                    "id": job.id,
                    "name": job.name,
                    "next_run_time": job.next_run_time.isoformat()
                })
        
        return success_response(
            data=status_info,
            message="获取调度器状态成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取调度器状态失败: {str(e)}")


@router.post("/scheduler/pause", response_model=dict)
async def pause_scheduler(
    current_user: User = Depends(require_permission("scheduled_task:admin"))
):
    """暂停调度器"""
    try:
        scheduled_task_service.scheduler.pause()
        
        return success_response(
            data={"paused": True},
            message="调度器暂停成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"暂停调度器失败: {str(e)}")


@router.post("/scheduler/resume", response_model=dict)
async def resume_scheduler(
    current_user: User = Depends(require_permission("scheduled_task:admin"))
):
    """恢复调度器"""
    try:
        scheduled_task_service.scheduler.resume()
        
        return success_response(
            data={"resumed": True},
            message="调度器恢复成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"恢复调度器失败: {str(e)}")


@router.get("/templates/message", response_model=dict)
async def get_message_templates(
    current_user: User = Depends(require_permission("scheduled_task:read"))
):
    """获取消息模板示例"""
    try:
        templates = [
            {
                "name": "日常问候",
                "template": "大家好！今天是{current_date}，祝大家工作愉快！",
                "description": "日常问候消息模板"
            },
            {
                "name": "提醒通知",
                "template": "【重要提醒】请注意，现在时间是{current_time}，请及时处理相关事务。",
                "description": "提醒通知消息模板"
            },
            {
                "name": "定时播报",
                "template": "现在是{current_hour}点整，为您播报最新信息...",
                "description": "定时播报消息模板"
            }
        ]
        
        variables = [
            {
                "name": "{current_time}",
                "description": "当前时间（年-月-日 时:分:秒）"
            },
            {
                "name": "{current_date}",
                "description": "当前日期（年-月-日）"
            },
            {
                "name": "{current_hour}",
                "description": "当前小时"
            }
        ]
        
        return success_response(
            data={
                "templates": templates,
                "variables": variables
            },
            message="获取消息模板成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取消息模板失败: {str(e)}")


# 在应用关闭时清理调度器
def cleanup_scheduler():
    """清理调度器资源"""
    scheduled_task_service.shutdown()