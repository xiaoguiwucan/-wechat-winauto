"""
统计报表服务

提供报表生成、导出、管理等功能。
"""

import os
import json
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc

import pandas as pd
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.chart import LineChart, BarChart, PieChart, Reference

from models.statistics import StatisticsReport
from models.user import User
from schemas.statistics import *
from services.statistics_service import StatisticsService
from utils.response import success_response, error_response

logger = logging.getLogger(__name__)


class ReportService:
    """报表服务"""
    
    def __init__(self, db: Session):
        self.db = db
        self.statistics_service = StatisticsService(db)
        self.export_dir = "./exports/reports"
        
        # 确保导出目录存在
        os.makedirs(self.export_dir, exist_ok=True)
    
    def create_report(self, report_data: StatisticsReportCreate, user_id: int) -> StatisticsReportInDB:
        """创建统计报表"""
        try:
            # 生成报表数据
            report_content = self._generate_report_content(report_data.type, report_data.query)
            
            # 创建报表记录
            db_report = StatisticsReport(
                title=report_data.title,
                description=report_data.description,
                type=report_data.type.value,
                period=report_data.query.period.value,
                query_params=report_data.query.model_dump(),
                data=report_content["data"],
                charts=report_content["charts"],
                is_scheduled=report_data.is_scheduled,
                schedule_cron=report_data.schedule_cron,
                status="completed",
                created_by=user_id,
                generated_at=datetime.utcnow()
            )
            
            self.db.add(db_report)
            self.db.commit()
            self.db.refresh(db_report)
            
            logger.info(f"报表创建成功: {db_report.title} (ID: {db_report.id})")
            return StatisticsReportInDB.model_validate(db_report)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建报表失败: {str(e)}")
            raise
    
    def get_report(self, report_id: int) -> Optional[StatisticsReportInDB]:
        """获取报表详情"""
        report = self.db.query(StatisticsReport).filter(
            StatisticsReport.id == report_id
        ).first()
        
        if report:
            return StatisticsReportInDB.model_validate(report)
        return None
    
    def get_reports(self, skip: int = 0, limit: int = 100, 
                   report_type: Optional[StatisticsType] = None,
                   user_id: Optional[int] = None) -> List[StatisticsReportInDB]:
        """获取报表列表"""
        query = self.db.query(StatisticsReport)
        
        if report_type:
            query = query.filter(StatisticsReport.type == report_type.value)
        
        if user_id:
            query = query.filter(StatisticsReport.created_by == user_id)
        
        reports = query.order_by(desc(StatisticsReport.created_at)).offset(skip).limit(limit).all()
        return [StatisticsReportInDB.model_validate(report) for report in reports]
    
    def update_report(self, report_id: int, report_data: StatisticsReportUpdate) -> Optional[StatisticsReportInDB]:
        """更新报表"""
        try:
            report = self.db.query(StatisticsReport).filter(
                StatisticsReport.id == report_id
            ).first()
            
            if not report:
                return None
            
            # 更新字段
            update_data = report_data.model_dump(exclude_unset=True)
            for field, value in update_data.items():
                if hasattr(report, field):
                    setattr(report, field, value)
            
            report.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(report)
            
            logger.info(f"报表更新成功: {report.title} (ID: {report_id})")
            return StatisticsReportInDB.model_validate(report)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新报表失败: {str(e)}")
            raise
    
    def delete_report(self, report_id: int) -> bool:
        """删除报表"""
        try:
            report = self.db.query(StatisticsReport).filter(
                StatisticsReport.id == report_id
            ).first()
            
            if not report:
                return False
            
            # 删除关联文件
            if report.file_path and os.path.exists(report.file_path):
                os.remove(report.file_path)
            
            self.db.delete(report)
            self.db.commit()
            
            logger.info(f"报表删除成功: {report.title} (ID: {report_id})")
            return True
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"删除报表失败: {str(e)}")
            raise
    
    def export_report(self, export_request: StatisticsExportRequest) -> StatisticsExportResult:
        """导出报表"""
        try:
            # 生成报表数据
            report_content = self._generate_report_content(
                export_request.type, 
                export_request.query
            )
            
            # 生成文件名
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{export_request.type.value}_{timestamp}"
            
            if export_request.format == "excel":
                file_path = self._export_to_excel(
                    report_content, 
                    filename, 
                    export_request.include_charts
                )
            elif export_request.format == "csv":
                file_path = self._export_to_csv(report_content, filename)
            elif export_request.format == "json":
                file_path = self._export_to_json(report_content, filename)
            else:
                raise ValueError(f"不支持的导出格式: {export_request.format}")
            
            # 获取文件信息
            file_size = os.path.getsize(file_path)
            file_url = f"/api/exports/{os.path.basename(file_path)}"
            
            return StatisticsExportResult(
                file_url=file_url,
                file_name=os.path.basename(file_path),
                file_size=file_size,
                expires_at=datetime.utcnow() + timedelta(hours=24)
            )
            
        except Exception as e:
            logger.error(f"导出报表失败: {str(e)}")
            raise
    
    def _generate_report_content(self, report_type: StatisticsType, 
                                query: StatisticsQuery) -> Dict[str, Any]:
        """生成报表内容"""
        content = {"data": {}, "charts": []}
        
        if report_type == StatisticsType.OVERVIEW:
            overview = self.statistics_service.get_overview_statistics(query)
            content["data"] = overview.model_dump()
            
        elif report_type == StatisticsType.USER_ACTIVITY:
            user_stats = self.statistics_service.get_user_activity_stats(query)
            content["data"] = user_stats.model_dump()
            content["charts"] = [
                {
                    "type": "line",
                    "title": "日活跃用户趋势",
                    "data": [point.model_dump() for point in user_stats.daily_active_users]
                },
                {
                    "type": "pie",
                    "title": "用户角色分布",
                    "data": [point.model_dump() for point in user_stats.user_distribution]
                }
            ]
            
        elif report_type == StatisticsType.MESSAGE_STATS:
            message_stats = self.statistics_service.get_message_statistics(query)
            content["data"] = message_stats.model_dump()
            content["charts"] = [
                {
                    "type": "line",
                    "title": "消息量趋势",
                    "data": [point.model_dump() for point in message_stats.message_trends]
                },
                {
                    "type": "bar",
                    "title": "高峰时段分析",
                    "data": [point.model_dump() for point in message_stats.peak_hours]
                }
            ]
            
        elif report_type == StatisticsType.FAQ_STATS:
            faq_stats = self.statistics_service.get_faq_statistics(query)
            content["data"] = faq_stats.model_dump()
            content["charts"] = [
                {
                    "type": "pie",
                    "title": "FAQ分类分布",
                    "data": [point.model_dump() for point in faq_stats.category_distribution]
                },
                {
                    "type": "line",
                    "title": "FAQ命中趋势",
                    "data": [point.model_dump() for point in faq_stats.hit_trends]
                }
            ]
        
        return content
    
    def _export_to_excel(self, content: Dict[str, Any], filename: str, 
                        include_charts: bool = True) -> str:
        """导出为Excel文件"""
        file_path = os.path.join(self.export_dir, f"{filename}.xlsx")
        
        # 创建工作簿
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "统计报表"
        
        # 设置标题样式
        title_font = Font(size=16, bold=True)
        header_font = Font(size=12, bold=True)
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        
        # 写入标题
        ws["A1"] = "统计分析报表"
        ws["A1"].font = title_font
        ws["A2"] = f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        # 写入数据
        row = 4
        data = content.get("data", {})
        
        for key, value in data.items():
            if isinstance(value, (int, float, str)):
                ws[f"A{row}"] = key
                ws[f"B{row}"] = value
                ws[f"A{row}"].font = header_font
                row += 1
        
        # 如果包含图表数据，创建新的工作表
        if include_charts and content.get("charts"):
            for i, chart_data in enumerate(content["charts"]):
                chart_ws = wb.create_sheet(title=f"图表{i+1}")
                self._add_chart_to_worksheet(chart_ws, chart_data)
        
        # 保存文件
        wb.save(file_path)
        return file_path
    
    def _export_to_csv(self, content: Dict[str, Any], filename: str) -> str:
        """导出为CSV文件"""
        file_path = os.path.join(self.export_dir, f"{filename}.csv")
        
        # 将数据转换为DataFrame
        data = content.get("data", {})
        df = pd.DataFrame(list(data.items()), columns=["指标", "数值"])
        
        # 保存为CSV
        df.to_csv(file_path, index=False, encoding='utf-8-sig')
        return file_path
    
    def _export_to_json(self, content: Dict[str, Any], filename: str) -> str:
        """导出为JSON文件"""
        file_path = os.path.join(self.export_dir, f"{filename}.json")
        
        # 添加元数据
        export_data = {
            "export_time": datetime.now().isoformat(),
            "format_version": "1.0",
            "data": content
        }
        
        # 保存为JSON
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(export_data, f, ensure_ascii=False, indent=2, default=str)
        
        return file_path
    
    def _add_chart_to_worksheet(self, ws, chart_data: Dict[str, Any]):
        """向工作表添加图表"""
        # 写入图表数据
        ws["A1"] = chart_data.get("title", "图表")
        ws["A1"].font = Font(size=14, bold=True)
        
        # 写入数据表头
        ws["A3"] = "标签"
        ws["B3"] = "数值"
        
        # 写入数据
        data_points = chart_data.get("data", [])
        for i, point in enumerate(data_points):
            row = i + 4
            ws[f"A{row}"] = point.get("label", f"数据{i+1}")
            ws[f"B{row}"] = point.get("value", 0)
        
        # 创建图表（简化版本）
        if len(data_points) > 0:
            chart_type = chart_data.get("type", "bar")
            
            if chart_type == "line":
                chart = LineChart()
            elif chart_type == "pie":
                chart = PieChart()
            else:
                chart = BarChart()
            
            # 设置数据引用
            data_ref = Reference(ws, min_col=2, min_row=4, max_row=3+len(data_points))
            labels_ref = Reference(ws, min_col=1, min_row=4, max_row=3+len(data_points))
            
            chart.add_data(data_ref, titles_from_data=False)
            chart.set_categories(labels_ref)
            chart.title = chart_data.get("title", "图表")
            
            # 添加图表到工作表
            ws.add_chart(chart, "D3")
    
    def regenerate_report(self, report_id: int) -> Optional[StatisticsReportInDB]:
        """重新生成报表"""
        try:
            report = self.db.query(StatisticsReport).filter(
                StatisticsReport.id == report_id
            ).first()
            
            if not report:
                return None
            
            # 重新生成报表数据
            query = StatisticsQuery(**report.query_params)
            report_type = StatisticsType(report.type)
            
            report_content = self._generate_report_content(report_type, query)
            
            # 更新报表
            report.data = report_content["data"]
            report.charts = report_content["charts"]
            report.status = "completed"
            report.last_generated_at = datetime.utcnow()
            report.updated_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(report)
            
            logger.info(f"报表重新生成成功: {report.title} (ID: {report_id})")
            return StatisticsReportInDB.model_validate(report)
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"重新生成报表失败: {str(e)}")
            raise
    
    def get_report_templates(self) -> List[Dict[str, Any]]:
        """获取报表模板"""
        templates = [
            {
                "id": "overview_daily",
                "name": "日常运营总览",
                "description": "包含用户、消息、群组等核心指标的日常总览",
                "type": StatisticsType.OVERVIEW.value,
                "period": StatisticsPeriod.DAY.value,
                "widgets": ["total_users", "messages_today", "active_groups", "response_time"]
            },
            {
                "id": "user_activity_weekly",
                "name": "用户活跃度周报",
                "description": "用户活跃度、留存率等用户相关指标的周度分析",
                "type": StatisticsType.USER_ACTIVITY.value,
                "period": StatisticsPeriod.WEEK.value,
                "widgets": ["daily_active_users", "user_retention", "user_distribution"]
            },
            {
                "id": "message_analysis_hourly",
                "name": "消息处理分析",
                "description": "消息量、处理效率、高峰时段等消息处理相关分析",
                "type": StatisticsType.MESSAGE_STATS.value,
                "period": StatisticsPeriod.HOUR.value,
                "widgets": ["message_trends", "peak_hours", "processing_modules"]
            },
            {
                "id": "faq_performance",
                "name": "FAQ性能报告",
                "description": "FAQ命中率、热门问题、分类分布等FAQ相关分析",
                "type": StatisticsType.FAQ_STATS.value,
                "period": StatisticsPeriod.DAY.value,
                "widgets": ["hit_rate", "top_faqs", "category_distribution"]
            }
        ]
        
        return templates