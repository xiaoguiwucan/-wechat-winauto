"""
Extensions management API.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from core.dependencies import require_admin
from core.extension_manager import get_extension_manager
from utils.response import success_response


router = APIRouter()


class ExtensionReloadRequest(BaseModel):
    name: str = Field(..., min_length=1, description="扩展子目录名，例如 hello_ext")


@router.get("/list", response_model=dict, summary="列出扩展加载状态")
async def list_extensions(
    _admin=Depends(require_admin),
):
    manager = get_extension_manager()
    return success_response(data={"extensions": manager.list_states()})


@router.post("/reload", response_model=dict, summary="重载指定扩展")
async def reload_extension(
    req: ExtensionReloadRequest,
    _admin=Depends(require_admin),
):
    manager = get_extension_manager()
    try:
        st = manager.reload(req.name)
        return success_response(
            data={
                "name": st.name,
                "loaded": st.loaded,
                "loaded_at": st.loaded_at,
                "last_error": st.last_error,
                "registered_tools": sorted(st.registered_tools),
            },
            message=f"扩展重载成功: {req.name}",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"扩展重载失败: {req.name}: {str(e)}",
        )


@router.post("/reload-all", response_model=dict, summary="重载全部扩展")
async def reload_all_extensions(
    _admin=Depends(require_admin),
):
    manager = get_extension_manager()
    names = [x["name"] for x in manager.list_states()]
    ok = 0
    failed = 0
    errors = {}
    for n in names:
        try:
            manager.reload(n)
            ok += 1
        except Exception as e:
            failed += 1
            errors[n] = str(e)
    return success_response(data={"total": len(names), "success": ok, "failed": failed, "errors": errors})

