"""
车子商品信息查询服务 - 根据车架号查询车辆商品信息并转发到群
"""
import json
import re
import time
import hashlib
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

import requests

from schemas.wechat import MessageSend, MessageType
from config.logging import api_logger

# 标准 VIN 字符集（17 位，不含 I/O/Q）
VIN_PATTERN = re.compile(r"[A-HJ-NPR-Z0-9]{17}")

# 从 message_content 中提取图片 OCR 文本的格式: {text: "..."} 或 {"text": "..."}
TEXT_EXTRACT_PATTERN = re.compile(
    r'\{[\s"]*text[\s"]*:\s*["\']([^"\']*)["\']\s*\}',
    re.DOTALL,
)

DEFAULT_KEY = "XS1298fcxsQW"
DEFAULT_URL = "https://hy.eget.site/api/hy_bot/index.html"
REQUEST_TIMEOUT = 20


class VehicleProductService:
    """车子商品信息查询服务类"""

    def __init__(self, db: Session):
        self.db = db

    def handleCommand(
        self,
        context: Dict[str, Any],
        url: Optional[str] = None,
        key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        处理车架号查询命令：从 context 解析车架号，请求外部 API，将返回的 data 发到群。

        Args:
            context: 包含 message_content, message_type, group_name, sender_name 等
            url: 请求的 API 地址
            key: 签名用密钥，为空时使用默认 key

        Returns:
            包含 success, message 等的结果 Dict
        """
        try:
            api_logger.info(
                "[VehicleProductService] handleCommand 入参 - url=%s, key=%s, context_keys=%s",
                repr(url),
                "***" if key else None,
                list(context.keys()) if context else [],
            )
            message_content = (context.get("message_content") or "").strip()
            message_type = (context.get("message_type") or "text").lower()
            group_name = context.get("group_name", "")
            sender_name = context.get("sender_name", "")

            effective_url = (url or "").strip() or DEFAULT_URL
            api_logger.info(
                "[VehicleProductService] effective_url=%s, group_name=%s, sender_name=%s, message_type=%s, message_content_len=%s",
                effective_url,
                group_name,
                sender_name,
                message_type,
                len(message_content),
            )

            if not group_name:
                api_logger.warning("[VehicleProductService] 缺少群组/私聊名称，直接返回")
                return {"success": False, "message": "缺少群组/私聊名称"}

            vin = self._parse_vin_from_context(message_content, message_type)
            api_logger.info(
                "[VehicleProductService] _parse_vin_from_context 结果: vin=%s",
                repr(vin),
            )
            if not vin:
                error_msg = "未解析到车架号。请直接发送 17 位车架号文本，或发送包含车架号的图片。"
                if message_type == "image":
                    self._send_message(group_name, "从图片中识别车架号失败，请直接发送 17 位车架号文本，或发送包含车架号的图片！")
                return {
                    "success": False,
                    "message": error_msg,
                }

            api_logger.info(
                f"[VehicleProductService] 解析到车架号 - 群: {group_name}, 发送者: {sender_name}, VIN: {vin}"
            )

            effective_key = (key or "").strip() or DEFAULT_KEY
            timestamp_str = str(int(time.time()))
            sign = hashlib.md5((effective_key + timestamp_str).encode("utf-8")).hexdigest()

            body = {
                "sign": sign,
                "timestamp": timestamp_str,
                "sender": sender_name,
                "wechat_group": group_name,
                "content": vin,
            }
            api_logger.info(
                "[VehicleProductService] 请求 body: timestamp=%s, sign=%s, content(VIN)=%s",
                timestamp_str,
                sign[:8] + "...",
                vin,
            )

            try:
                api_logger.info("[VehicleProductService] 开始 POST 请求: %s", effective_url)
                resp = requests.post(
                    effective_url,
                    json=body,
                    timeout=REQUEST_TIMEOUT,
                    headers={"Content-Type": "application/json"},
                )
                resp.raise_for_status()
                api_logger.info(
                    "[VehicleProductService] 请求成功 status=%s, body_len=%s",
                    resp.status_code,
                    len(resp.text),
                )
            except requests.exceptions.RequestException as e:
                api_logger.error(f"[VehicleProductService] 请求失败: {e}")
                return {
                    "success": False,
                    "message": f"请求车辆信息接口失败: {str(e)}",
                }

            try:
                data = resp.json()
            except Exception as e:
                api_logger.error(f"[VehicleProductService] 响应非 JSON: {e}, raw=%s", resp.text[:200])
                return {"success": False, "message": "接口返回格式异常"}

            code = data.get("code")
            msg = data.get("msg", "")
            content_data = data.get("data")
            api_logger.info(
                "[VehicleProductService] 响应 JSON: code=%s, msg=%s, data_type=%s",
                code,
                msg,
                type(content_data).__name__,
            )

            if content_data is None:
                content_data = ""

            if isinstance(content_data, str):
                text_to_send = content_data.strip()
            else:
                text_to_send = str(content_data).strip() if content_data else ""

            if not text_to_send:
                api_logger.warning(
                    "[VehicleProductService] 接口返回 data 为空, code=%s, msg=%s",
                    code,
                    msg,
                )
                return {
                    "success": False,
                    "message": msg or "接口未返回有效内容",
                }

            api_logger.info(
                "[VehicleProductService] 准备发群消息, group_name=%s, text_to_send_len=%s",
                group_name,
                len(text_to_send),
            )
            result = self._send_message(group_name, text_to_send)
            api_logger.info(
                "[VehicleProductService] handleCommand 结束: success=%s",
                result.get("success"),
            )
            return result

        except Exception as e:
            api_logger.error(f"[VehicleProductService] handleCommand 异常: {e}")
            import traceback

            api_logger.error(
                f"[VehicleProductService] 异常堆栈: {traceback.format_exc()}"
            )
            return {
                "success": False,
                "message": f"处理失败: {str(e)}",
            }

    @staticmethod
    def _extract_ocr_text_from_image_content(message_content: str) -> Optional[str]:
        """从图片消息的 message_content 中提取 OCR 文本。优先 JSON 解析，失败则用旧格式正则。"""
        json_start = message_content.rfind("{")
        if json_start >= 0:
            try:
                obj = json.loads(message_content[json_start:])
                if isinstance(obj, dict):
                    text = obj.get("text")
                    if isinstance(text, str) and text.strip():
                        return text
            except (json.JSONDecodeError, TypeError):
                pass
        text_match = TEXT_EXTRACT_PATTERN.search(message_content)
        if text_match:
            return text_match.group(1) or None
        return None

    def _parse_vin_from_context(
        self, message_content: str, message_type: str
    ) -> Optional[str]:
        """
        从 message_content 中解析出 17 位车架号。
        - text: 整段内容中匹配第一个 VIN。
        - image: 先提取 {\"text\": \"...\"} 或 {text: \"...\"} 中的字符串，再从中匹配 VIN。
        """
        api_logger.debug(
            "[VehicleProductService] _parse_vin_from_context 入参: message_type=%s, message_content_preview=%s",
            message_type,
            (message_content[:80] + "..." if len(message_content) > 80 else message_content) or "(空)",
        )
        if not message_content:
            api_logger.debug("[VehicleProductService] _parse_vin_from_context message_content 为空，返回 None")
            return None

        if message_type == "image":
            search_text = VehicleProductService._extract_ocr_text_from_image_content(message_content)
            if not search_text:
                api_logger.debug(
                    "[VehicleProductService] _parse_vin_from_context 图片消息中未匹配到 {text: ...}，返回 None"
                )
                return None
            api_logger.debug(
                "[VehicleProductService] _parse_vin_from_context 从图片提取文本长度=%s",
                len(search_text),
            )
        else:
            search_text = message_content

        vin_match = VIN_PATTERN.search(search_text)
        if vin_match:
            api_logger.debug("[VehicleProductService] _parse_vin_from_context 正则匹配到 VIN=%s", vin_match.group(0))
            return vin_match.group(0)

        stripped = "".join(search_text.split())
        if len(stripped) == 17 and VIN_PATTERN.fullmatch(stripped):
            api_logger.debug("[VehicleProductService] _parse_vin_from_context 去空格后匹配到 VIN=%s", stripped)
            return stripped

        api_logger.debug("[VehicleProductService] _parse_vin_from_context 未解析到车架号，返回 None")
        return None

    def _send_message(
        self,
        group_name: Optional[str],
        content: str,
        message_type: MessageType = MessageType.TEXT,
    ) -> Dict[str, Any]:
        """发送消息到群"""
        try:
            api_logger.info(
                "[VehicleProductService] _send_message 入参: group_name=%s, content_len=%s, message_type=%s",
                group_name,
                len(content) if content else 0,
                message_type,
            )
            if not group_name:
                api_logger.warning("[VehicleProductService] _send_message 缺少群组/私聊名称")
                return {"success": False, "message": "缺少群组/私聊名称"}

            from core.wechat_manager import get_wechat_service

            wechat_service = get_wechat_service()
            message_send = MessageSend(
                chat_id=group_name,
                content=content,
                message_type=message_type,
            )
            send_result = wechat_service.send_message(message_send)
            api_logger.info(
                "[VehicleProductService] _send_message 结果: success=%s, error=%s",
                send_result.success,
                getattr(send_result, "error", None),
            )
            if send_result.success:
                api_logger.info(
                    "[VehicleProductService] 消息发送成功到: %s", group_name
                )
                return {"success": True, "message": content}
            else:
                api_logger.warning(
                    "[VehicleProductService] 消息发送失败: %s", send_result.error
                )
                return {
                    "success": False,
                    "message": f"发送消息失败: {send_result.error}",
                }
        except Exception as e:
            api_logger.error(f"[VehicleProductService] 发送消息异常: {e}")
            return {
                "success": False,
                "message": f"发送消息异常: {str(e)}",
            }
