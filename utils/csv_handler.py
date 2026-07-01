"""
CSV文件处理工具
"""
import io
import csv
import chardet
from typing import List, Dict, Any
from fastapi import UploadFile
from config.logging import api_logger


class CSVHandler:
    """CSV文件处理器"""
    
    @staticmethod
    def detect_encoding(content: bytes) -> str:
        """
        检测文件编码
        
        Args:
            content: 文件内容字节
            
        Returns:
            str: 检测到的编码格式
        """
        try:
            result = chardet.detect(content)
            encoding = result.get('encoding', 'utf-8')
            confidence = result.get('confidence', 0)
            
            # 如果置信度较低，尝试常见编码
            if confidence < 0.7:
                # 尝试UTF-8
                try:
                    content.decode('utf-8')
                    return 'utf-8'
                except UnicodeDecodeError:
                    pass
                
                # 尝试GBK（中文常用）
                try:
                    content.decode('gbk')
                    return 'gbk'
                except UnicodeDecodeError:
                    pass
            
            api_logger.info(f"检测到文件编码: {encoding}, 置信度: {confidence:.2f}")
            return encoding
        except Exception as e:
            api_logger.warning(f"编码检测失败，使用UTF-8: {e}")
            return 'utf-8'
    
    @staticmethod
    async def read_csv_file(file: UploadFile) -> List[Dict[str, Any]]:
        """
        读取CSV文件并转换为字典列表
        
        Args:
            file: 上传的CSV文件
            
        Returns:
            List[Dict[str, Any]]: 解析后的数据列表
        """
        try:
            # 读取文件内容
            content = await file.read()
            
            # 检测编码
            encoding = CSVHandler.detect_encoding(content)
            
            # 尝试使用检测到的编码读取
            try:
                text_content = content.decode(encoding)
            except UnicodeDecodeError:
                # 如果失败，尝试其他编码
                for fallback_encoding in ['utf-8', 'gbk', 'gb2312', 'gb18030']:
                    try:
                        text_content = content.decode(fallback_encoding)
                        encoding = fallback_encoding
                        api_logger.info(f"使用备用编码: {fallback_encoding}")
                        break
                    except UnicodeDecodeError:
                        continue
                else:
                    raise ValueError("无法解码CSV文件，请检查文件编码")
            
            # 使用csv模块解析
            csv_reader = csv.DictReader(io.StringIO(text_content))
            
            # 清理列名，去除空格和特殊字符
            fieldnames = [field.strip() for field in csv_reader.fieldnames or []]
            csv_reader.fieldnames = fieldnames
            
            # 转换为字典列表
            data = []
            for row in csv_reader:
                cleaned_row = {}
                for key, value in row.items():
                    # 清理键名
                    clean_key = key.strip() if key else key
                    # 清理值，去除制表符和多余空格
                    if value is not None:
                        clean_value = str(value).strip().replace('\t', ' ')
                        # 空字符串转为None
                        if clean_value == '':
                            clean_value = None
                    else:
                        clean_value = None
                    cleaned_row[clean_key] = clean_value
                data.append(cleaned_row)
            
            api_logger.info(f"成功读取CSV文件，共 {len(data)} 行数据，编码: {encoding}")
            return data
            
        except Exception as e:
            api_logger.error(f"读取CSV文件失败: {e}")
            raise ValueError(f"CSV文件格式错误或无法读取: {str(e)}")
    
    @staticmethod
    def validate_csv_data(data: List[Dict[str, Any]], required_fields: List[str] = None) -> Dict[str, Any]:
        """
        验证CSV数据
        
        Args:
            data: 要验证的数据列表
            required_fields: 必填字段列表
            
        Returns:
            Dict[str, Any]: 验证结果
        """
        if not data:
            return {
                "valid": False,
                "errors": ["CSV文件为空或没有数据行"]
            }
        
        errors = []
        warnings = []
        
        if required_fields:
            for i, row in enumerate(data, 1):
                for field in required_fields:
                    if field not in row or not row[field] or str(row[field]).strip() == '':
                        errors.append(f"第{i+1}行缺少必填字段: {field}")
        
        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "total_rows": len(data)
        }
    
    @staticmethod
    def map_csv_columns(data: List[Dict[str, Any]], column_mapping: Dict[str, str]) -> List[Dict[str, Any]]:
        """
        映射CSV列名到标准字段名
        
        Args:
            data: 原始数据
            column_mapping: 列名映射字典 {csv_column: standard_field}
            
        Returns:
            List[Dict[str, Any]]: 映射后的数据
        """
        mapped_data = []
        
        for row in data:
            mapped_row = {}
            for csv_col, standard_field in column_mapping.items():
                if csv_col in row:
                    mapped_row[standard_field] = row[csv_col]
                else:
                    # 如果映射的列不存在，尝试直接使用标准字段名
                    if standard_field in row:
                        mapped_row[standard_field] = row[standard_field]
            
            mapped_data.append(mapped_row)
        
        return mapped_data

