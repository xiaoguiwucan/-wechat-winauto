"""
文件管理API路由
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, File, UploadFile, Form, Body
from sqlalchemy.orm import Session

from services.file_management_service import FileManagementService
from core.dependencies import get_current_user, require_permission
from database.base import get_db
from models.user import User
from utils.response import success_response, error_response
from config.logging import api_logger

router = APIRouter()


@router.get("/files", summary="获取文件列表")
async def get_files(
    search: Optional[str] = Query(None, description="文件名搜索关键字"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:read"))
):
    """获取uploads根目录下的文件列表"""
    try:
        service = FileManagementService()
        files = service.get_file_list(search=search)
        
        api_logger.info(f"用户 {current_user.username} 获取文件列表，搜索关键字: {search}, 文件数量: {len(files)}")
        
        return success_response(
            data=files,
            message="获取文件列表成功"
        )
    except Exception as e:
        api_logger.error(f"获取文件列表失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"获取文件列表失败: {str(e)}"
        )


@router.post("/upload", summary="上传文件")
async def upload_file(
    file: UploadFile = File(..., description="上传的文件"),
    replace_if_exists: bool = Form(False, description="如果文件已存在，是否替换"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:write"))
):
    """上传单个文件"""
    try:
        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="文件名不能为空"
            )
        
        service = FileManagementService()
        
        # 确定最终的文件名
        final_filename = file.filename
        if service.check_file_exists(file.filename) and not replace_if_exists:
            # 如果文件已存在且不替换，自动生成新文件名
            final_filename = service.generate_unique_filename(file.filename)
        
        # 保存文件
        result = service.save_file(file, final_filename, replace=True)
        
        log_message = f"用户 {current_user.username} 上传文件: {file.filename}"
        if final_filename != file.filename:
            log_message += f" (保存为: {final_filename})"
        log_message += f", 大小: {result['size']} 字节"
        api_logger.info(log_message)
        
        return success_response(
            data=result,
            message="文件上传成功"
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"上传文件失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"上传文件失败: {str(e)}"
        )


@router.post("/upload-multiple", summary="批量上传文件")
async def upload_files(
    files: List[UploadFile] = File(..., description="上传的文件列表"),
    replace_if_exists: bool = Form(False, description="如果文件已存在，是否替换"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:write"))
):
    """批量上传文件"""
    try:
        if not files:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请选择要上传的文件"
            )
        
        service = FileManagementService()
        results = []
        success_count = 0
        failed_count = 0
        errors = []
        
        for file in files:
            if not file.filename:
                failed_count += 1
                errors.append("文件名不能为空")
                continue
            
            try:
                # 确定最终的文件名
                final_filename = file.filename
                if service.check_file_exists(file.filename) and not replace_if_exists:
                    # 如果文件已存在且不替换，自动生成新文件名
                    final_filename = service.generate_unique_filename(file.filename)
                
                # 保存文件
                result = service.save_file(file, final_filename, replace=True)
                results.append(result)
                success_count += 1
                
            except Exception as e:
                failed_count += 1
                errors.append(f"上传失败 {file.filename}: {str(e)}")
        
        api_logger.info(f"用户 {current_user.username} 批量上传文件，成功: {success_count}, 失败: {failed_count}")
        
        return success_response(
            data={
                "results": results,
                "success_count": success_count,
                "failed_count": failed_count,
                "total": len(files),
                "errors": errors
            },
            message=f"批量上传完成，成功 {success_count} 个，失败 {failed_count} 个"
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"批量上传文件失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"批量上传文件失败: {str(e)}"
        )


@router.delete("/files/{filename:path}", summary="删除单个文件")
async def delete_file(
    filename: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:write"))
):
    """删除单个文件"""
    try:
        service = FileManagementService()
        success = service.delete_file(filename)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"文件不存在: {filename}"
            )
        
        api_logger.info(f"用户 {current_user.username} 删除文件: {filename}")
        
        return success_response(message="文件删除成功")
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        api_logger.error(f"删除文件失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"删除文件失败: {str(e)}"
        )


@router.delete("/files", summary="批量删除文件")
async def delete_files(
    request: dict = Body(..., description="包含文件列表的请求体"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wechat:write"))
):
    """批量删除文件"""
    try:
        filenames = request.get("filenames", [])
        
        if not filenames:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请选择要删除的文件"
            )
        
        service = FileManagementService()
        result = service.delete_files(filenames)
        
        api_logger.info(f"用户 {current_user.username} 批量删除文件，成功: {result['success_count']}, 失败: {result['failed_count']}")
        
        return success_response(
            data=result,
            message=f"批量删除完成，成功 {result['success_count']} 个，失败 {result['failed_count']} 个"
        )
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"批量删除文件失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"批量删除文件失败: {str(e)}"
        )

