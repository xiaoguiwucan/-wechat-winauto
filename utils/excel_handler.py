"""
Excel文件处理工具
"""
import io
import pandas as pd
from typing import List, Dict, Any, Optional, Union
from fastapi import UploadFile
from config.logging import api_logger


class ExcelHandler:
    """Excel文件处理器"""
    
    @staticmethod
    def read_excel_file(file: UploadFile) -> List[Dict[str, Any]]:
        """
        读取Excel文件并转换为字典列表
        
        Args:
            file: 上传的Excel文件
            
        Returns:
            List[Dict[str, Any]]: 解析后的数据列表
        """
        try:
            # 读取文件内容
            content = file.file.read()
            
            # 使用pandas读取Excel文件
            df = pd.read_excel(io.BytesIO(content), engine='openpyxl')
            
            # 清理列名，去除空格和特殊字符
            df.columns = df.columns.str.strip()
            
            # 转换为字典列表
            data = df.to_dict('records')
            
            # 清理数据，处理NaN值
            cleaned_data = []
            for row in data:
                cleaned_row = {}
                for key, value in row.items():
                    if pd.isna(value):
                        cleaned_row[key] = None
                    elif isinstance(value, (int, float)) and pd.isna(value):
                        cleaned_row[key] = None
                    else:
                        cleaned_row[key] = value
                cleaned_data.append(cleaned_row)
            
            api_logger.info(f"成功读取Excel文件，共 {len(cleaned_data)} 行数据")
            return cleaned_data
            
        except Exception as e:
            api_logger.error(f"读取Excel文件失败: {e}")
            raise ValueError(f"Excel文件格式错误或无法读取: {str(e)}")
    
    @staticmethod
    def create_excel_file(data: List[Dict[str, Any]], filename: str = "export.xlsx") -> bytes:
        """
        创建Excel文件
        
        Args:
            data: 要导出的数据列表
            filename: 文件名
            
        Returns:
            bytes: Excel文件的二进制数据
        """
        try:
            if not data:
                # 创建空DataFrame
                df = pd.DataFrame()
            else:
                # 创建DataFrame
                df = pd.DataFrame(data)
                
                # 处理NaN值
                df = df.fillna('')
                
                # 根据数据类型确定列顺序
                if '消息ID' in df.columns:
                    # 聊天消息数据的列顺序
                    columns_order = [
                        '消息ID', '时间', '聊天类型', '聊天配置ID', '聊天名称', '配置ID',
                        '发送者ID', '发送者名称', '接收者ID', '接收者名称',
                        '消息类型', '方向', '状态', '已处理', '消息内容',
                        '创建时间', '更新时间'
                    ]
                elif '聊天配置ID' in df.columns:
                    # 群组数据的列顺序
                    columns_order = [
                        '聊天配置ID', '群组/私聊名称', '群主', '最大成员数', '当前成员数', '群公告', '状态',
                        '标签', '黑名单', '自动回复', '关键词检测', 'FAQ回复', 'LLM回复',
                        'LLM提示词', '群知识库', '触发词', '欢迎消息1', '欢迎消息1类型',
                        '欢迎消息2', '欢迎消息2类型', '欢迎消息3', '欢迎消息3类型',
                        '消息保存启用', '消息保存类型', '消息保存范围', '消息保存文件名',
                        '消息保存缓存大小', '消息保存缓存超时', '消息转发启用', '消息转发范围',
                        '消息转发发送人', '消息转发目标', '上下文配置', '消息总数',
                        '最后消息时间', '创建时间', '更新时间'
                    ]
                elif '客户ID' in df.columns:
                    # 客户数据的列顺序
                    columns_order = [
                        '客户ID', '客户姓名', '手机号', '邮箱', '公司', '职位', '详细地址',
                        '城市', '省份', '邮政编码', '国家', '微信号', 'QQ号', '备注',
                        '标签', '状态', '总订单数', '总消费金额', '最后订单日期',
                        '创建时间', '更新时间'
                    ]
                else:
                    # 商品数据的列顺序
                    columns_order = [
                        'name', 'description', 'category', 'brand', 'model',
                        'price', 'original_price', 'unit', 'stock_quantity',
                        'min_order_quantity', 'tags', 'sku', 'barcode', 'status',
                        'created_at'
                    ]
                
                # 重新排列列的顺序，只包含存在的列
                existing_columns = [col for col in columns_order if col in df.columns]
                if existing_columns:
                    df = df[existing_columns]
            
            # 创建Excel文件
            output = io.BytesIO()
            if '消息ID' in df.columns:
                sheet_name = '消息数据'
            elif '聊天配置ID' in df.columns:
                sheet_name = '群组数据'
            elif '客户ID' in df.columns:
                sheet_name = '客户数据'
            else:
                sheet_name = '商品数据'
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                df.to_excel(writer, index=False, sheet_name=sheet_name)
                
                # 获取工作表对象
                worksheet = writer.sheets[sheet_name]
                
                # 自动调整列宽
                for column in worksheet.columns:
                    max_length = 0
                    column_letter = column[0].column_letter
                    
                    for cell in column:
                        try:
                            if len(str(cell.value)) > max_length:
                                max_length = len(str(cell.value))
                        except:
                            pass
                    
                    adjusted_width = min(max_length + 2, 50)  # 最大宽度50
                    worksheet.column_dimensions[column_letter].width = adjusted_width
            
            output.seek(0)
            excel_data = output.getvalue()
            
            api_logger.info(f"成功创建Excel文件，共 {len(data)} 行数据")
            return excel_data
            
        except Exception as e:
            api_logger.error(f"创建Excel文件失败: {e}")
            raise ValueError(f"创建Excel文件失败: {str(e)}")
    
    @staticmethod
    def validate_excel_data(data: List[Dict[str, Any]], required_fields: List[str] = None) -> Dict[str, Any]:
        """
        验证Excel数据
        
        Args:
            data: 要验证的数据列表
            required_fields: 必填字段列表
            
        Returns:
            Dict[str, Any]: 验证结果
        """
        if not data:
            return {
                "valid": False,
                "errors": ["Excel文件为空或没有数据行"]
            }
        
        errors = []
        warnings = []
        
        if required_fields:
            for i, row in enumerate(data, 1):
                for field in required_fields:
                    if field not in row or not row[field] or str(row[field]).strip() == '':
                        errors.append(f"第{i}行缺少必填字段: {field}")
        
        # 检查数据类型
        for i, row in enumerate(data, 1):
            # 检查价格字段
            if 'price' in row and row['price'] is not None:
                try:
                    float(row['price'])
                except (ValueError, TypeError):
                    errors.append(f"第{i}行价格格式错误: {row['price']}")
            
            # 检查库存数量
            if 'stock_quantity' in row and row['stock_quantity'] is not None:
                try:
                    int(row['stock_quantity'])
                except (ValueError, TypeError):
                    errors.append(f"第{i}行库存数量格式错误: {row['stock_quantity']}")
        
        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "total_rows": len(data)
        }
    
    @staticmethod
    def map_excel_columns(data: List[Dict[str, Any]], column_mapping: Dict[str, str]) -> List[Dict[str, Any]]:
        """
        映射Excel列名到标准字段名
        
        Args:
            data: 原始数据
            column_mapping: 列名映射字典
            
        Returns:
            List[Dict[str, Any]]: 映射后的数据
        """
        mapped_data = []
        
        for row in data:
            mapped_row = {}
            for excel_col, standard_field in column_mapping.items():
                if excel_col in row:
                    mapped_row[standard_field] = row[excel_col]
                else:
                    # 如果映射的列不存在，尝试直接使用标准字段名
                    if standard_field in row:
                        mapped_row[standard_field] = row[standard_field]
            
            mapped_data.append(mapped_row)
        
        return mapped_data
