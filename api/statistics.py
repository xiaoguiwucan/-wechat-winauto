"""
统计分析API模块

提供统计分析相关的RESTful API接口。
"""

from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy.orm import Session

from database.base import get_db
from core.dependencies import get_current_user, require_permission
from models.user import User
from schemas.statistics import *
from services.statistics_service import StatisticsService
from services.report_service import ReportService
from services.dashboard_service import DashboardService
from services.alert_service import AlertService
from utils.response import success_response

router = APIRouter(prefix="/statistics", tags=["统计分析"])


# ==================== 基础统计接口 ====================

@router.get("/overview", response_model=dict)
async def get_overview_statistics(
    period: StatisticsPeriod = Query(StatisticsPeriod.DAY, description="统计周期"),
    start_date: Optional[str] = Query(None, description="开始日期 (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="结束日期 (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取总览统计"""
    try:
        service = StatisticsService(db)
        
        # 构建查询参数
        query = StatisticsQuery(
            period=period,
            start_date=start_date,
            end_date=end_date
        )
        
        result = service.get_overview_statistics(query)
        
        return success_response(
            data=result.model_dump(),
            message="获取总览统计成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取总览统计失败: {str(e)}")


@router.get("/user-activity", response_model=dict)
async def get_user_activity_statistics(
    period: StatisticsPeriod = Query(StatisticsPeriod.DAY, description="统计周期"),
    start_date: Optional[str] = Query(None, description="开始日期"),
    end_date: Optional[str] = Query(None, description="结束日期"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取用户活跃度统计"""
    try:
        service = StatisticsService(db)
        
        query = StatisticsQuery(
            period=period,
            start_date=start_date,
            end_date=end_date
        )
        
        result = service.get_user_activity_stats(query)
        
        return success_response(
            data=result.model_dump(),
            message="获取用户活跃度统计成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取用户活跃度统计失败: {str(e)}")


@router.get("/messages", response_model=dict)
async def get_message_statistics(
    period: StatisticsPeriod = Query(StatisticsPeriod.DAY, description="统计周期"),
    start_date: Optional[str] = Query(None, description="开始日期"),
    end_date: Optional[str] = Query(None, description="结束日期"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取消息统计"""
    try:
        service = StatisticsService(db)
        
        query = StatisticsQuery(
            period=period,
            start_date=start_date,
            end_date=end_date
        )
        
        result = service.get_message_statistics(query)
        
        return success_response(
            data=result.model_dump(),
            message="获取消息统计成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取消息统计失败: {str(e)}")


@router.get("/faq", response_model=dict)
async def get_faq_statistics(
    period: StatisticsPeriod = Query(StatisticsPeriod.DAY, description="统计周期"),
    start_date: Optional[str] = Query(None, description="开始日期"),
    end_date: Optional[str] = Query(None, description="结束日期"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取FAQ统计"""
    try:
        service = StatisticsService(db)
        
        query = StatisticsQuery(
            period=period,
            start_date=start_date,
            end_date=end_date
        )
        
        result = service.get_faq_statistics(query)
        
        return success_response(
            data=result.model_dump(),
            message="获取FAQ统计成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取FAQ统计失败: {str(e)}")


@router.get("/realtime", response_model=dict)
async def get_realtime_statistics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取实时统计"""
    try:
        service = StatisticsService(db)
        result = service.get_real_time_statistics()
        
        return success_response(
            data=result.model_dump(),
            message="获取实时统计成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取实时统计失败: {str(e)}")


@router.get("/trend/{metric_name}", response_model=dict)
async def get_trend_analysis(
    metric_name: str,
    period: StatisticsPeriod = Query(StatisticsPeriod.DAY, description="统计周期"),
    start_date: Optional[str] = Query(None, description="开始日期"),
    end_date: Optional[str] = Query(None, description="结束日期"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取趋势分析"""
    try:
        service = StatisticsService(db)
        
        query = StatisticsQuery(
            period=period,
            start_date=start_date,
            end_date=end_date
        )
        
        result = service.get_trend_analysis(metric_name, query)
        
        return success_response(
            data=result.model_dump(),
            message="获取趋势分析成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取趋势分析失败: {str(e)}")


# ==================== 报表管理接口 ====================

@router.post("/reports", response_model=dict)
async def create_report(
    report_data: StatisticsReportCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """创建统计报表"""
    try:
        service = ReportService(db)
        result = service.create_report(report_data, current_user.id)
        
        return success_response(
            data=result.model_dump(),
            message="报表创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建报表失败: {str(e)}")


@router.get("/reports", response_model=dict)
async def get_reports(
    skip: int = Query(0, ge=0, description="跳过的记录数"),
    limit: int = Query(100, ge=1, le=1000, description="返回的记录数"),
    report_type: Optional[str] = Query(None, description="报表类型"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取报表列表"""
    try:
        service = ReportService(db)
        
        # 处理报表类型过滤
        processed_report_type = None
        if report_type and report_type.strip():
            try:
                processed_report_type = StatisticsType(report_type.strip())
            except ValueError:
                # 如果报表类型无效，忽略该过滤条件
                pass
        
        reports = service.get_reports(
            skip=skip,
            limit=limit,
            report_type=processed_report_type,
            user_id=current_user.id if current_user.role != "admin" else None
        )
        
        return success_response(
            data=[report.model_dump() for report in reports],
            message="获取报表列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取报表列表失败: {str(e)}")


@router.get("/reports/{report_id}", response_model=dict)
async def get_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取报表详情"""
    try:
        service = ReportService(db)
        report = service.get_report(report_id)
        
        if not report:
            raise HTTPException(status_code=404, detail="报表不存在")
        
        return success_response(
            data=report.model_dump(),
            message="获取报表详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取报表详情失败: {str(e)}")


@router.put("/reports/{report_id}", response_model=dict)
async def update_report(
    report_id: int,
    report_data: StatisticsReportUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """更新报表"""
    try:
        service = ReportService(db)
        result = service.update_report(report_id, report_data)
        
        if not result:
            raise HTTPException(status_code=404, detail="报表不存在")
        
        return success_response(
            data=result.model_dump(),
            message="报表更新成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新报表失败: {str(e)}")


@router.delete("/reports/{report_id}", response_model=dict)
async def delete_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:delete"))
):
    """删除报表"""
    try:
        service = ReportService(db)
        success = service.delete_report(report_id)
        
        if not success:
            raise HTTPException(status_code=404, detail="报表不存在")
        
        return success_response(
            data={"deleted": True},
            message="报表删除成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除报表失败: {str(e)}")


@router.post("/reports/export", response_model=dict)
async def export_report(
    export_request: StatisticsExportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:export"))
):
    """导出统计报表"""
    try:
        service = ReportService(db)
        result = service.export_report(export_request)
        
        return success_response(
            data=result.model_dump(),
            message="报表导出成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出报表失败: {str(e)}")


@router.get("/reports/templates", response_model=dict)
async def get_report_templates(
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取报表模板"""
    try:
        service = ReportService(None)
        templates = service.get_report_templates()
        
        return success_response(
            data=templates,
            message="获取报表模板成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取报表模板失败: {str(e)}")


# ==================== 仪表板管理接口 ====================

@router.post("/dashboards", response_model=dict)
async def create_dashboard(
    dashboard_data: StatisticsDashboardCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """创建仪表板"""
    try:
        service = DashboardService(db)
        result = service.create_dashboard(dashboard_data, current_user.id)
        
        return success_response(
            data=result.model_dump(),
            message="仪表板创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建仪表板失败: {str(e)}")


@router.get("/dashboards", response_model=dict)
async def get_dashboards(
    skip: int = Query(0, ge=0, description="跳过的记录数"),
    limit: int = Query(100, ge=1, le=1000, description="返回的记录数"),
    is_public: Optional[bool] = Query(None, description="是否公开"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取仪表板列表"""
    try:
        service = DashboardService(db)
        dashboards = service.get_dashboards(
            skip=skip,
            limit=limit,
            user_id=current_user.id,
            is_public=is_public
        )
        
        return success_response(
            data=[dashboard.model_dump() for dashboard in dashboards],
            message="获取仪表板列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取仪表板列表失败: {str(e)}")


@router.get("/dashboards/{dashboard_id}", response_model=dict)
async def get_dashboard(
    dashboard_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取仪表板详情"""
    try:
        service = DashboardService(db)
        dashboard = service.get_dashboard(dashboard_id, current_user.id)
        
        if not dashboard:
            raise HTTPException(status_code=404, detail="仪表板不存在或无权访问")
        
        return success_response(
            data=dashboard.model_dump(),
            message="获取仪表板详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取仪表板详情失败: {str(e)}")


@router.get("/dashboards/{dashboard_id}/data", response_model=dict)
async def get_dashboard_data(
    dashboard_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取仪表板数据"""
    try:
        service = DashboardService(db)
        data = service.get_dashboard_data(dashboard_id, current_user.id)
        
        return success_response(
            data=data,
            message="获取仪表板数据成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取仪表板数据失败: {str(e)}")


@router.put("/dashboards/{dashboard_id}", response_model=dict)
async def update_dashboard(
    dashboard_id: int,
    dashboard_data: StatisticsDashboardUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """更新仪表板"""
    try:
        service = DashboardService(db)
        result = service.update_dashboard(dashboard_id, dashboard_data, current_user.id)
        
        if not result:
            raise HTTPException(status_code=404, detail="仪表板不存在或无权访问")
        
        return success_response(
            data=result.model_dump(),
            message="仪表板更新成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新仪表板失败: {str(e)}")


@router.delete("/dashboards/{dashboard_id}", response_model=dict)
async def delete_dashboard(
    dashboard_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:delete"))
):
    """删除仪表板"""
    try:
        service = DashboardService(db)
        success = service.delete_dashboard(dashboard_id, current_user.id)
        
        if not success:
            raise HTTPException(status_code=404, detail="仪表板不存在或无权访问")
        
        return success_response(
            data={"deleted": True},
            message="仪表板删除成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除仪表板失败: {str(e)}")


@router.get("/dashboards/templates/default", response_model=dict)
async def get_default_dashboards(
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取默认仪表板模板"""
    try:
        service = DashboardService(None)
        templates = service.get_default_dashboards()
        
        return success_response(
            data=templates,
            message="获取默认仪表板模板成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取默认仪表板模板失败: {str(e)}")


@router.post("/dashboards/templates/{template_name}", response_model=dict)
async def create_from_template(
    template_name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """从模板创建仪表板"""
    try:
        service = DashboardService(db)
        result = service.create_default_dashboard(current_user.id, template_name)
        
        return success_response(
            data=result.model_dump(),
            message="从模板创建仪表板成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"从模板创建仪表板失败: {str(e)}")


# ==================== 预警管理接口 ====================

@router.post("/alerts", response_model=dict)
async def create_alert(
    alert_data: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """创建预警规则"""
    try:
        service = AlertService(db)
        result = service.create_alert(alert_data, current_user.id)
        
        return success_response(
            data={"id": result.id, "name": result.name},
            message="预警规则创建成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建预警规则失败: {str(e)}")


@router.get("/alerts", response_model=dict)
async def get_alerts(
    skip: int = Query(0, ge=0, description="跳过的记录数"),
    limit: int = Query(100, ge=1, le=1000, description="返回的记录数"),
    is_enabled: Optional[bool] = Query(None, description="是否启用"),
    level: Optional[str] = Query(None, description="预警级别"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取预警规则列表"""
    try:
        service = AlertService(db)
        alerts = service.get_alerts(
            skip=skip,
            limit=limit,
            is_enabled=is_enabled,
            level=level,
            user_id=current_user.id if current_user.role != "admin" else None
        )
        
        return success_response(
            data=[{
                "id": alert.id,
                "name": alert.name,
                "metric": alert.metric,
                "threshold": alert.threshold,
                "operator": alert.operator,
                "level": alert.level,
                "is_enabled": alert.is_enabled,
                "is_triggered": alert.is_triggered,
                "current_value": alert.current_value,
                "last_check_at": alert.last_check_at,
                "created_at": alert.created_at
            } for alert in alerts],
            message="获取预警规则列表成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取预警规则列表失败: {str(e)}")


@router.get("/alerts/{alert_id}", response_model=dict)
async def get_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取预警规则详情"""
    try:
        service = AlertService(db)
        alert = service.get_alert(alert_id)
        
        if not alert:
            raise HTTPException(status_code=404, detail="预警规则不存在")
        
        return success_response(
            data={
                "id": alert.id,
                "name": alert.name,
                "description": alert.description,
                "metric": alert.metric,
                "metric_params": alert.metric_params,
                "threshold": alert.threshold,
                "operator": alert.operator,
                "check_interval": alert.check_interval,
                "level": alert.level,
                "is_enabled": alert.is_enabled,
                "is_triggered": alert.is_triggered,
                "current_value": alert.current_value,
                "notification_channels": alert.notification_channels,
                "created_at": alert.created_at,
                "updated_at": alert.updated_at
            },
            message="获取预警规则详情成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取预警规则详情失败: {str(e)}")


@router.put("/alerts/{alert_id}", response_model=dict)
async def update_alert(
    alert_id: int,
    alert_data: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:write"))
):
    """更新预警规则"""
    try:
        service = AlertService(db)
        result = service.update_alert(alert_id, alert_data)
        
        if not result:
            raise HTTPException(status_code=404, detail="预警规则不存在")
        
        return success_response(
            data={"id": result.id, "name": result.name},
            message="预警规则更新成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新预警规则失败: {str(e)}")


@router.delete("/alerts/{alert_id}", response_model=dict)
async def delete_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:delete"))
):
    """删除预警规则"""
    try:
        service = AlertService(db)
        success = service.delete_alert(alert_id)
        
        if not success:
            raise HTTPException(status_code=404, detail="预警规则不存在")
        
        return success_response(
            data={"deleted": True},
            message="预警规则删除成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除预警规则失败: {str(e)}")


@router.post("/alerts/{alert_id}/trigger", response_model=dict)
async def trigger_alert(
    alert_id: int,
    force: bool = Query(False, description="是否强制触发"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:admin"))
):
    """手动触发预警"""
    try:
        service = AlertService(db)
        result = service.trigger_alert(alert_id, force)
        
        return success_response(
            data=result,
            message="预警触发成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"触发预警失败: {str(e)}")


@router.post("/alerts/{alert_id}/silence", response_model=dict)
async def silence_alert(
    alert_id: int,
    duration_seconds: int = Query(3600, description="静默时长(秒)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:admin"))
):
    """静默预警"""
    try:
        service = AlertService(db)
        success = service.silence_alert(alert_id, duration_seconds)
        
        if not success:
            raise HTTPException(status_code=404, detail="预警规则不存在")
        
        return success_response(
            data={"silenced": True, "duration": duration_seconds},
            message="预警静默成功"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"静默预警失败: {str(e)}")


@router.post("/alerts/check", response_model=dict)
async def check_all_alerts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("statistics:admin"))
):
    """检查所有预警规则"""
    try:
        service = AlertService(db)
        results = service.check_all_alerts()
        
        return success_response(
            data=results,
            message="预警检查完成"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"检查预警失败: {str(e)}")


@router.get("/alerts/templates", response_model=dict)
async def get_alert_templates(
    current_user: User = Depends(require_permission("statistics:read"))
):
    """获取预警模板"""
    try:
        service = AlertService(None)
        templates = service.get_alert_templates()
        
        return success_response(
            data=templates,
            message="获取预警模板成功"
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取预警模板失败: {str(e)}")