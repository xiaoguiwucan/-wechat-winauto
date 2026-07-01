"""
闲鱼 CDN 图片上传器：将本地图片上传到闲鱼 CDN，供聊天发图使用。
使用 httpx 异步上传，可选 Pillow 压缩。
"""
import json
import os
import tempfile
from typing import Optional

import httpx
from config.logging import get_logger

logger = get_logger("wxservice.xianyu.uploader")

UPLOAD_URL = (
    "https://stream-upload.goofish.com/api/upload.api"
    "?floderId=0&appkey=xy_chat&_input_charset=utf-8"
)
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class ImageUploader:
    """上传图片到闲鱼 CDN"""

    def __init__(self, cookies_str: str):
        self.cookies_str = cookies_str

    def _compress_image(
        self, image_path: str, max_size: int = 5 * 1024 * 1024, quality: int = 85
    ) -> Optional[str]:
        """压缩图片（可选，使用 Pillow）。返回临时文件路径，调用方需在用完后删除。"""
        try:
            from PIL import Image

            with Image.open(image_path) as img:
                if img.mode in ("RGBA", "LA", "P"):
                    background = Image.new("RGB", img.size, (255, 255, 255))
                    if img.mode == "P":
                        img = img.convert("RGBA")
                    background.paste(
                        img,
                        mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None,
                    )
                    img = background
                elif img.mode != "RGB":
                    img = img.convert("RGB")

                original_width, original_height = img.size
                max_dimension = 1920
                if original_width > max_dimension or original_height > max_dimension:
                    if original_width > original_height:
                        new_width = max_dimension
                        new_height = int(
                            (original_height * max_dimension) / original_width
                        )
                    else:
                        new_height = max_dimension
                        new_width = int(
                            (original_width * max_dimension) / original_height
                        )
                    img = img.resize(
                        (new_width, new_height), Image.Resampling.LANCZOS
                    )
                    logger.debug(
                        "图片尺寸调整: %sx%s -> %sx%s",
                        original_width,
                        original_height,
                        new_width,
                        new_height,
                    )

                temp_fd, temp_path = tempfile.mkstemp(suffix=".jpg")
                os.close(temp_fd)
                img.save(temp_path, "JPEG", quality=quality, optimize=True)
                file_size = os.path.getsize(temp_path)
                if file_size > max_size:
                    quality = max(30, quality - 20)
                    img.save(temp_path, "JPEG", quality=quality, optimize=True)
                    file_size = os.path.getsize(temp_path)
                    logger.debug("图片质量调整为 %s%%，大小: %sKB", quality, file_size / 1024)
                logger.debug("图片压缩完成: %sKB", file_size / 1024)
                return temp_path
        except Exception as e:
            logger.warning("图片压缩失败，将原图上传: %s", e)
            return None

    def _parse_upload_response(self, response_text: str) -> Optional[str]:
        """从上传响应中解析 CDN 图片 URL。"""
        try:
            if "<!DOCTYPE html>" in response_text or "<html>" in response_text:
                if "闲鱼" in response_text and (
                    "login" in response_text.lower() or "mini-login" in response_text
                ):
                    logger.error(
                        "图片上传失败：Cookie 已失效，返回了登录页面，请重新登录闲鱼"
                    )
                else:
                    logger.error("收到 HTML 而非 JSON，可能 Cookie 失效: %s...", response_text[:300])
                return None

            data = json.loads(response_text)
            if isinstance(data.get("data"), dict) and "url" in data["data"]:
                return data["data"]["url"]
            if isinstance(data.get("object"), dict) and "url" in data["object"]:
                return data["object"]["url"]
            if "url" in data:
                return data["url"]
            if isinstance(data.get("result"), dict) and "url" in data["result"]:
                return data["result"]["url"]
            if isinstance(data.get("data"), dict):
                d = data["data"]
                if d.get("fileUrl"):
                    return d["fileUrl"]
                if d.get("file_url"):
                    return d["file_url"]
            logger.error("无法从响应中提取图片 URL: %s", data)
            return None
        except json.JSONDecodeError:
            logger.error("响应不是有效 JSON: %s...", response_text[:200])
            return None
        except Exception as e:
            logger.error("解析上传响应异常: %s", e)
            return None

    async def upload_image(self, image_path: str) -> Optional[str]:
        """
        上传图片到闲鱼 CDN。
        :param image_path: 本地文件路径（相对或绝对）。
        :return: CDN 图片 URL，失败返回 None。
        """
        temp_path = None
        try:
            if not os.path.isabs(image_path):
                # 常见相对路径：uploads/xxx 或 static/uploads/xxx
                for base in ("", "backend", os.getcwd()):
                    candidate = os.path.join(base, image_path) if base else image_path
                    if os.path.isfile(candidate):
                        image_path = os.path.abspath(candidate)
                        break
            if not os.path.isfile(image_path):
                logger.error("图片文件不存在: %s", image_path)
                return None

            to_upload = image_path
            temp_path = self._compress_image(image_path)
            if temp_path:
                to_upload = temp_path

            with open(to_upload, "rb") as f:
                image_data = f.read()

            filename = os.path.basename(image_path)
            if not filename.lower().endswith((".jpg", ".jpeg", ".png", ".gif")):
                filename = os.path.splitext(filename)[0] + ".jpg"

            headers = {
                "Cookie": self.cookies_str,
                "Referer": "https://www.goofish.com/",
                "User-Agent": DEFAULT_UA,
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            }
            content_type = "image/jpeg"
            if filename.lower().endswith(".png"):
                content_type = "image/png"
            elif filename.lower().endswith(".gif"):
                content_type = "image/gif"

            files = {"file": (filename, image_data, content_type)}
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(UPLOAD_URL, headers=headers, files=files)
                if resp.status_code != 200:
                    logger.error("图片上传失败: HTTP %s", resp.status_code)
                    return None
                url = self._parse_upload_response(resp.text)
                if url:
                    logger.info("图片上传成功: %s", url[:80] + "..." if len(url) > 80 else url)
                return url
        except Exception as e:
            logger.exception("图片上传异常: %s", e)
            return None
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
