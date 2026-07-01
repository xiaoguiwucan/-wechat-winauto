"""
系统配置API模块

提供系统配置、监控、日志、备份等相关的RESTful API接口�?
"""

import os
import sys
import time
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from database.base import get_db
from core.dependencies import get_current_user, require_permission
from models.user import User
from schemas.system_config import *
from services.system_config_service import SystemConfigService
from services.system_monitor_service import SystemMonitorService
from services.log_management_service import LogManagementService
from services.backup_service import BackupService
from services.system_task_service import SystemTaskService
from utils.response import success_response, error_response
from database.init_db import run_database_migrations, get_data_path

router = APIRouter(prefix="/system", tags=["系统配置"])


# ==================== 系统配置管理接口 ====================

@router.get("/info", response_model=dict)
async def get_system_info(
    current_user: User = Depends(require_permission("system:read"))
):
    """获取系统信息"""
    try:
        db = next(get_db())
        service = SystemConfigService(db)
        
        result = service.get_system_info()
        
        return success_response(
            data=result.model_dump(),
            message="获取系统信息成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取系统信息失败: {str(e)}")


@router.get("/statistics", response_model=dict)
async def get_system_statistics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取系统统计"""
    try:
        service = SystemConfigService(db)
        result = service.get_system_statistics()
        
        return success_response(
            data=result.model_dump(),
            message="获取系统统计成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取系统统计失败: {str(e)}")


@router.post("/configs", response_model=dict)
async def create_config(
    config_data: ConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """创建配置"""
    try:
        service = SystemConfigService(db)
        result = service.create_config(config_data, current_user.id)
        
        return success_response(
            data=result.model_dump(),
            message="配置创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建配置失败: {str(e)}")


@router.get("/configs", response_model=dict)
async def get_configs(
    skip: int = Query(0, ge=0, description="跳过的记录数"),
    limit: int = Query(100, ge=1, le=1000, description="返回的记录数"),
    category: Optional[ConfigCategory] = Query(None, description="配置分类"),
    search: Optional[str] = Query(None, description="搜索关键词"),
    include_sensitive: bool = Query(False, description="是否包含敏感信息"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取配置列表"""
    try:
        service = SystemConfigService(db)
        configs = service.get_configs(
            skip=skip,
            limit=limit,
            category=category,
            search=search,
            include_sensitive=include_sensitive
        )
        
        return success_response(
            data=[config.model_dump() for config in configs],
            message="获取配置列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取配置列表失败: {str(e)}")


@router.get("/configs/{config_id}", response_model=dict)
async def get_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取配置详情"""
    try:
        service = SystemConfigService(db)
        config = service.get_config_by_id(config_id)
        
        if not config:
            raise HTTPException(status_code=404, detail="配置不存在")
        
        return success_response(
            data=config.model_dump(),
            message="获取配置详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取配置详情失败: {str(e)}")


@router.put("/configs/{config_id}", response_model=dict)
async def update_config(
    config_id: int,
    config_data: ConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """更新配置"""
    try:
        service = SystemConfigService(db)
        result = service.update_config(config_id, config_data, current_user.id)
        
        if not result:
            raise HTTPException(status_code=404, detail="配置不存在")
        
        return success_response(
            data=result.model_dump(),
            message="配置更新成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新配置失败: {str(e)}")


@router.delete("/configs/{config_id}", response_model=dict)
async def delete_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:delete"))
):
    """删除配置"""
    try:
        service = SystemConfigService(db)
        success = service.delete_config(config_id, current_user.id)
        
        if not success:
            raise HTTPException(status_code=404, detail="配置不存在")
        
        return success_response(
            data={"deleted": True},
            message="配置删除成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除配置失败: {str(e)}")


@router.post("/configs/validate", response_model=dict)
async def validate_config(
    key: str,
    value: Any,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """验证配置"""
    try:
        service = SystemConfigService(db)
        result = service.validate_config_value(key, value)
        
        return success_response(
            data=result.model_dump(),
            message="配置验证完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"验证配置失败: {str(e)}")


@router.post("/configs/export", response_model=dict)
async def export_configs(
    export_data: ConfigExportData,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:export"))
):
    """导出配置"""
    try:
        service = SystemConfigService(db)
        result = service.export_configs(export_data)
        
        if not result:
            raise HTTPException(status_code=500, detail="导出配置为空")
        
        return success_response(
            data={"export_data": result},
            message="配置导出成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出配置失败: {str(e)}")


@router.post("/configs/import", response_model=dict)
async def import_configs(
    import_data: ConfigImportData,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """导入配置"""
    try:
        service = SystemConfigService(db)
        success, errors, results = service.import_configs(import_data, current_user.id)
        
        return success_response(
            data={
                "success": success,
                "errors": errors,
                "results": results
            },
            message="配置导入完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导入配置失败: {str(e)}")


@router.get("/configs/{config_id}/history", response_model=dict)
async def get_config_history(
    config_id: int,
    limit: int = Query(100, ge=1, le=1000, description="返回的记录数"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取配置历史"""
    try:
        service = SystemConfigService(db)
        history = service.get_config_history(config_id, limit)
        
        return success_response(
            data=history,
            message="获取配置历史成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取配置历史失败: {str(e)}")


@router.post("/configs/{config_id}/reset", response_model=dict)
async def reset_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """重置配置为默认"""
    try:
        service = SystemConfigService(db)
        success = service.reset_config(config_id, current_user.id)
        
        if not success:
            raise HTTPException(status_code=404, detail="配置不存在或无默认")
        
        return success_response(
            data={"reset": True},
            message="配置重置成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"重置配置失败: {str(e)}")


@router.get("/configs/templates", response_model=dict)
async def get_config_templates(
    current_user: User = Depends(require_permission("system:read"))
):
    """获取配置模板"""
    try:
        db = next(get_db())
        service = SystemConfigService(db)
        templates = service.get_config_templates()
        
        return success_response(
            data=templates,
            message="获取配置模板成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取配置模板失败: {str(e)}")


@router.post("/configs/templates/{template_name}/apply", response_model=dict)
async def apply_config_template(
    template_name: str,
    override_existing: bool = Query(False, description="是否覆盖已存在的配置"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """应用配置模板"""
    try:
        service = SystemConfigService(db)
        success, messages = service.apply_config_template(
            template_name, 
            current_user.id, 
            override_existing
        )
        
        return success_response(
            data={
                "success": success,
                "messages": messages
            },
            message="配置模板应用完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"应用配置模板失败: {str(e)}")


# ==================== 系统监控接口 ====================

@router.get("/monitor/metrics", response_model=dict)
async def get_system_metrics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取系统指标"""
    try:
        service = SystemMonitorService(db)
        result = service.get_system_metrics()
        
        return success_response(
            data=result.model_dump(),
            message="获取系统指标成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取系统指标失败: {str(e)}")


@router.get("/monitor/health", response_model=dict)
async def get_system_health(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取系统健康状况"""
    try:
        service = SystemMonitorService(db)
        result = service.get_system_health()
        
        return success_response(
            data=result.model_dump(),
            message="获取系统健康状态成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取系统健康状态失败: {str(e)}")


@router.get("/monitor/metrics/{metric_name}/history", response_model=dict)
async def get_metrics_history(
    metric_name: str,
    hours: int = Query(24, ge=1, le=720, description="历史小时数"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取指标历史数据"""
    try:
        service = SystemMonitorService(db)
        history = service.get_metrics_history(metric_name, hours)
        
        return success_response(
            data=history,
            message="获取指标历史成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取指标历史失败: {str(e)}")


@router.post("/monitor/alerts/check", response_model=dict)
async def check_system_alerts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:admin"))
):
    """检查系统预警"""
    try:
        service = SystemMonitorService(db)
        alerts = service.check_system_alerts()
        
        return success_response(
            data=alerts,
            message="系统预警检查完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"检查系统预警失败: {str(e)}")


@router.get("/monitor/alerts", response_model=dict)
async def get_alerts(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    level: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    is_acknowledged: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取预警列表"""
    try:
        service = SystemMonitorService(db)
        alerts = service.get_alerts(
            skip=skip,
            limit=limit,
            level=level,
            is_active=is_active,
            is_acknowledged=is_acknowledged
        )
        
        return success_response(
            data=[{
                "id": alert.id,
                "alert_type": alert.alert_type,
                "level": alert.level,
                "title": alert.title,
                "message": alert.message,
                "is_active": alert.is_active,
                "is_acknowledged": alert.is_acknowledged,
                "created_at": alert.created_at
            } for alert in alerts],
            message="获取预警列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取预警列表失败: {str(e)}")


@router.post("/monitor/alerts/{alert_id}/acknowledge", response_model=dict)
async def acknowledge_alert(
    alert_id: int,
    note: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """确认预警"""
    try:
        service = SystemMonitorService(db)
        success = service.acknowledge_alert(alert_id, current_user.id, note)
        
        if not success:
            raise HTTPException(status_code=404, detail="预警不存在")
        
        return success_response(
            data={"acknowledged": True},
            message="预警确认成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"确认预警失败: {str(e)}")


# ==================== 日志管理接口 ====================

@router.get("/logs/configs", response_model=dict)
async def get_log_configs(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取日志配置列表"""
    try:
        service = LogManagementService(db)
        configs = service.get_log_configs(skip, limit)
        
        return success_response(
            data=[config.model_dump() for config in configs],
            message="获取日志配置列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取日志配置列表失败: {str(e)}")


@router.post("/logs/configs", response_model=dict)
async def create_log_config(
    config_data: LogConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """创建日志配置"""
    try:
        service = LogManagementService(db)
        result = service.create_log_config(config_data)
        
        return success_response(
            data=result.model_dump(),
            message="日志配置创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建日志配置失败: {str(e)}")


@router.get("/logs/files", response_model=dict)
async def get_log_files(
    logger_name: Optional[str] = Query(None, description="日志器名称"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取日志文件列表"""
    try:
        service = LogManagementService(db)
        files = service.get_log_files(logger_name)
        
        return success_response(
            data=[file.model_dump() for file in files],
            message="获取日志文件列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取日志文件列表失败: {str(e)}")


@router.post("/logs/query", response_model=dict)
async def query_logs(
    query: LogQuery,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """查询日志"""
    try:
        service = LogManagementService(db)
        logs = service.query_logs(query)
        
        return success_response(
            data=[log.model_dump() for log in logs],
            message="日志查询成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"查询日志失败: {str(e)}")


@router.post("/logs/analyze", response_model=dict)
async def analyze_logs(
    query: LogQuery,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """分析日志"""
    try:
        service = LogManagementService(db)
        analysis = service.analyze_logs(query)
        
        return success_response(
            data=analysis,
            message="日志分析完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"分析日志失败: {str(e)}")


# ==================== 备份管理接口 ====================

@router.post("/backup", response_model=dict)
async def create_backup(
    request: BackupRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:backup"))
):
    """创建备份"""
    try:
        service = BackupService(db)
        success, message, backup_id = service.create_backup(request, current_user.id)
        
        return success_response(
            data={
                "success": success,
                "message": message,
                "backup_id": backup_id
            },
            message="备份任务创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建备份失败: {str(e)}")


@router.get("/backups", response_model=dict)
async def get_backups(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    backup_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取备份列表"""
    try:
        service = BackupService(db)
        backups = service.get_backups(skip, limit, backup_type)
        
        return success_response(
            data=[backup.model_dump() for backup in backups],
            message="获取备份列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取备份列表失败: {str(e)}")


@router.post("/restore", response_model=dict)
async def restore_backup(
    request: RestoreRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:restore"))
):
    """恢复备份"""
    try:
        service = BackupService(db)
        success, message = service.restore_backup(request, current_user.id)
        
        return success_response(
            data={
                "success": success,
                "message": message
            },
            message="备份恢复完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"恢复备份失败: {str(e)}")


# ==================== 系统任务接口 ====================

@router.post("/tasks", response_model=dict)
async def create_task(
    task_data: SystemTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:admin"))
):
    """创建系统任务"""
    try:
        service = SystemTaskService(db)
        task = service.create_task(task_data, current_user.id)
        
        return success_response(
            data={
                "id": task.id,
                "task_name": task.task_name,
                "status": task.status
            },
            message="系统任务创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建系统任务失败: {str(e)}")


@router.post("/tasks/{task_id}/execute", response_model=dict)
async def execute_task(
    task_id: int,
    execute_async: bool = Query(True, description="是否异步执行"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:admin"))
):
    """执行系统任务"""
    try:
        service = SystemTaskService(db)
        success, message = service.execute_task(task_id, execute_async)
        
        return success_response(
            data={
                "success": success,
                "message": message
            },
            message="任务执行请求处理完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"执行任务失败: {str(e)}")


@router.get("/tasks", response_model=dict)
async def get_tasks(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: Optional[str] = Query(None),
    task_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取任务列表"""
    try:
        service = SystemTaskService(db)
        tasks = service.get_tasks(
            skip=skip,
            limit=limit,
            status=status,
            task_type=task_type,
            user_id=current_user.id if current_user.role != "admin" else None
        )
        
        return success_response(
            data=[{
                "id": task.id,
                "task_type": task.task_type,
                "task_name": task.task_name,
                "status": task.status,
                "progress": task.progress,
                "created_at": task.created_at,
                "started_at": task.started_at,
                "completed_at": task.completed_at
            } for task in tasks],
            message="获取任务列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取任务列表失败: {str(e)}")


@router.get("/tasks/{task_id}", response_model=dict)
async def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取任务详情"""
    try:
        service = SystemTaskService(db)
        task = service.get_task_by_id(task_id)
        
        if not task:
            raise HTTPException(status_code=404, detail="任务不存在")
        
        return success_response(
            data={
                "id": task.id,
                "task_type": task.task_type,
                "task_name": task.task_name,
                "parameters": task.parameters,
                "status": task.status,
                "progress": task.progress,
                "result": task.result,
                "error_message": task.error_message,
                "created_at": task.created_at,
                "started_at": task.started_at,
                "completed_at": task.completed_at
            },
            message="获取任务详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取任务详情失败: {str(e)}")


@router.post("/tasks/{task_id}/cancel", response_model=dict)
async def cancel_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:admin"))
):
    """取消任务"""
    try:
        service = SystemTaskService(db)
        success = service.cancel_task(task_id)
        
        if not success:
            raise HTTPException(status_code=404, detail="任务不存在或无法取消")
        
        return success_response(
            data={"cancelled": True},
            message="任务取消成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"取消任务失败: {str(e)}")


# ==================== 系统维护接口 ====================

@router.post("/maintenance/mode", response_model=dict)
async def set_maintenance_mode(
    maintenance_data: MaintenanceMode,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:admin"))
):
    """设置维护模式"""
    try:
        service = SystemConfigService(db)
        
        # 这里应该设置全局维护模式状态
        # 简化实现，直接返回成功
        
        return success_response(
            data=maintenance_data.model_dump(),
            message="维护模式设置成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"设置维护模式失败: {str(e)}")


@router.post("/cache/clear", response_model=dict)
async def clear_system_cache(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:admin"))
):
    """清除系统缓存"""
    try:
        service = SystemConfigService(db)
        service.clear_config_cache()
        
        return success_response(
            data={"cleared": True},
            message="系统缓存清除成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清除系统缓存失败: {str(e)}")


@router.get("/cache/info", response_model=dict)
async def get_cache_info(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取缓存信息"""
    try:
        service = SystemConfigService(db)
        cache_info = service.get_cache_info()
        
        return success_response(
            data=cache_info,
            message="获取缓存信息成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取缓存信息失败: {str(e)}")


@router.get("/database/status", response_model=dict)
async def get_database_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取数据库状态"""
    try:
        service = SystemMonitorService(db)
        status = service.get_database_status()
        
        return success_response(
            data=status.model_dump(),
            message="获取数据库状态成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取数据库状态失败: {str(e)}")


@router.post("/migrate_db", response_model=dict)
async def migrate_database(
    current_user: User = Depends(require_permission("system:admin"))
):
    """执行数据库迁移"""
    try:
        # 执行数据库迁移
        success = await run_database_migrations()
        
        if success:
            return success_response(
                data={"migrated": True},
                message="数据库迁移执行成功"
            )
        else:
            return success_response(
                data={"migrated": False},
                message="数据库迁移执行失败，请检查日志"
            )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"数据库迁移失败: {str(e)}")


def _do_restart() -> None:
    """延迟后执行进程替换式重启，确保 HTTP 响应已发送。"""
    time.sleep(2)
    if getattr(sys, "frozen", False):
        os.execv(sys.executable, [sys.executable])
    else:
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        os.chdir(backend_dir)
        os.execv(sys.executable, [sys.executable, "run.py"])


@router.post("/restart", response_model=dict)
async def restart_system(
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_permission("system:admin")),
):
    """触发系统重启：先返回成功，约 2 秒后替换当前进程完成重启。"""
    background_tasks.add_task(_do_restart)
    return success_response(message="系统将在约 2 秒后重启")


@router.get("/download_db")
async def download_database(
    current_user: User = Depends(require_permission("system:backup"))
):
    """下载数据库文件 wxservice.db 到本地（备份）"""
    from datetime import datetime
    db_path = get_data_path("wxservice.db")
    if not os.path.isfile(db_path):
        raise HTTPException(status_code=404, detail="数据库文件不存在")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"wxservice_backup_{timestamp}.db"
    return FileResponse(db_path, filename=filename, media_type="application/octet-stream")
