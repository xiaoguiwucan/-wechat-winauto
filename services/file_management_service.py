"""
文件管理服务
"""
import os
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
from config.settings import settings
from config.logging import api_logger


class FileManagementService:
    """文件管理服务类"""
    
    def __init__(self):
        """初始化服务"""
        self.upload_dir = Path(settings.upload_dir).resolve()
        # 确保上传目录存在
        self.upload_dir.mkdir(parents=True, exist_ok=True)
    
    def get_file_list(self, search: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        获取文件列表（只获取uploads根目录下的文件，不包括子目录）
        
        Args:
            search: 文件名搜索关键字（可选）
        
        Returns:
            文件信息列表
        """
        try:
            files = []
            
            # 只遍历uploads根目录，不包括子目录
            for item in self.upload_dir.iterdir():
                if item.is_file():
                    # 如果提供了搜索关键字，进行过滤
                    if search and search.lower() not in item.name.lower():
                        continue
                    
                    stat = item.stat()
                    files.append({
                        "filename": item.name,
                        "size": stat.st_size,
                        "modified_time": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                        "path": item.name
                    })
            
            # 按修改时间倒序排序（最新的在前）
            files.sort(key=lambda x: x["modified_time"], reverse=True)
            
            return files
            
        except Exception as e:
            api_logger.error(f"获取文件列表失败: {e}")
            raise
    
    def check_file_exists(self, filename: str) -> bool:
        """
        检查文件是否存在
        
        Args:
            filename: 文件名
        
        Returns:
            是否存在
        """
        file_path = self.upload_dir / filename
        return file_path.exists() and file_path.is_file()
    
    def generate_unique_filename(self, filename: str) -> str:
        """
        生成唯一的文件名（如果文件已存在，自动添加序号）
        
        Args:
            filename: 原始文件名
        
        Returns:
            唯一的文件名
        """
        if not self.check_file_exists(filename):
            return filename
        
        # 分离文件名和扩展名
        name_parts = filename.rsplit('.', 1)
        if len(name_parts) == 2:
            base_name, ext = name_parts
            ext = '.' + ext
        else:
            base_name = filename
            ext = ''
        
        # 生成新文件名
        counter = 1
        while True:
            new_filename = f"{base_name} ({counter}){ext}"
            if not self.check_file_exists(new_filename):
                return new_filename
            counter += 1
    
    def save_file(self, file: Any, filename: str, replace: bool = False) -> Dict[str, Any]:
        """
        保存文件
        
        Args:
            file: 文件对象（UploadFile）
            filename: 文件名
            replace: 如果文件已存在，是否替换
        
        Returns:
            保存结果信息
        """
        try:
            file_path = self.upload_dir / filename
            
            # 检查文件是否已存在
            if file_path.exists() and file_path.is_file():
                if not replace:
                    raise ValueError(f"文件已存在: {filename}")
            
            # 保存文件
            with open(file_path, 'wb') as f:
                content = file.file.read()
                f.write(content)
            
            stat = file_path.stat()
            api_logger.info(f"文件保存成功: {filename}, 大小: {stat.st_size} 字节")
            
            return {
                "filename": filename,
                "size": stat.st_size,
                "modified_time": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "path": filename
            }
            
        except ValueError:
            raise
        except Exception as e:
            api_logger.error(f"保存文件失败: {e}")
            raise ValueError(f"保存文件失败: {str(e)}")
    
    def delete_file(self, filename: str) -> bool:
        """
        删除文件
        
        Args:
            filename: 文件名
        
        Returns:
            是否删除成功
        """
        try:
            file_path = self.upload_dir / filename
            
            # 安全检查：确保文件在uploads目录内
            if not str(file_path).startswith(str(self.upload_dir)):
                raise ValueError("不允许删除uploads目录外的文件")
            
            if not file_path.exists() or not file_path.is_file():
                return False
            
            file_path.unlink()
            api_logger.info(f"文件删除成功: {filename}")
            return True
            
        except Exception as e:
            api_logger.error(f"删除文件失败: {e}")
            raise ValueError(f"删除文件失败: {str(e)}")
    
    def delete_files(self, filenames: List[str]) -> Dict[str, Any]:
        """
        批量删除文件
        
        Args:
            filenames: 文件名列表
        
        Returns:
            删除结果统计
        """
        success_count = 0
        failed_count = 0
        errors = []
        
        for filename in filenames:
            try:
                if self.delete_file(filename):
                    success_count += 1
                else:
                    failed_count += 1
                    errors.append(f"文件不存在: {filename}")
            except Exception as e:
                failed_count += 1
                errors.append(f"删除失败 {filename}: {str(e)}")
        
        return {
            "success_count": success_count,
            "failed_count": failed_count,
            "total": len(filenames),
            "errors": errors
        }

