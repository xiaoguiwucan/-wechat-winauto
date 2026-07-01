"""
顺序滴灌式定时群发 —— 发送通道抽象

把「发送一条消息 / 打标签」统一为通道接口，runner 不再内联判断个人微信 vs 企业微信。
- PersonalWeChatChannel: 复用 wxauto/wxauto4（wechat_wrapper），wxauto4 暂不支持打标签。
- WeComChannel: 复用企业微信第三方服务（WeComThirdPartyService），发送与按名打标签均已实现。
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# 发送结果：(是否成功, 错误信息)
SendResult = Tuple[bool, Optional[str]]


class DripChannel:
    """通道接口基类。"""

    channel_name: str = "base"

    def is_ready(self) -> bool:  # pragma: no cover - 抽象
        raise NotImplementedError

    def send(self, identifier: str, item: dict) -> SendResult:  # pragma: no cover
        """item: {"type": "text"|"image"|"file", "content": str}"""
        raise NotImplementedError

    def set_tag(self, identifier: str, tag: str) -> SendResult:  # pragma: no cover
        raise NotImplementedError

    def tag_supported(self) -> bool:  # pragma: no cover
        raise NotImplementedError


class PersonalWeChatChannel(DripChannel):
    """个人微信通道（wxauto / wxauto4）。"""

    channel_name = "personal"

    def __init__(self):
        # 全局已连接的微信封装单例
        from utils.wxauto_wrapper import wechat_wrapper

        self._wrapper = wechat_wrapper

    def is_ready(self) -> bool:
        return getattr(self._wrapper, "wx", None) is not None

    def tag_supported(self) -> bool:
        try:
            return not self._wrapper._is_wxauto4()
        except Exception:
            return False

    def send(self, identifier: str, item: dict) -> SendResult:
        from schemas.wechat import MessageSend, MessageType

        type_map = {
            "text": MessageType.TEXT,
            "image": MessageType.IMAGE,
            "file": MessageType.FILE,
        }
        msg_type = type_map.get((item.get("type") or "text").lower(), MessageType.TEXT)
        content = item.get("content") or ""
        try:
            result = self._wrapper.send_message(
                MessageSend(chat_id=identifier, content=content, message_type=msg_type)
            )
            if result.success:
                return True, None
            return False, result.error or "发送失败"
        except Exception as e:
            logger.error(f"[drip] 个人微信发送失败 identifier={identifier}: {e}")
            return False, str(e)

    def set_tag(self, identifier: str, tag: str) -> SendResult:
        if not self.tag_supported():
            return False, "wxauto4 暂不支持设置标签"
        try:
            res = self._wrapper.set_friend_remark_and_tags(recipient=identifier, tags=tag)
            return bool(res.get("success")), res.get("message")
        except Exception as e:
            logger.error(f"[drip] 个人微信打标签失败 identifier={identifier}: {e}")
            return False, str(e)


class WeComChannel(DripChannel):
    """企业微信第三方通道。"""

    channel_name = "wecom"

    def __init__(self, db: Session, wechat_config_id: Optional[int]):
        self.db = db
        self._service = None
        self._guid = None
        self._license_code = None
        self._owner_id = None
        self._resolve(wechat_config_id)

    def _resolve(self, wechat_config_id: Optional[int]) -> None:
        from models.wechat_group import WeChatConfig
        from models.wecom_third_party import WeComThirdPartyInstance
        from services.wecom_third_party_service import WeComThirdPartyService
        from utils.config_manager import get_config_manager

        if not wechat_config_id:
            return
        config = (
            self.db.query(WeChatConfig)
            .filter(WeChatConfig.id == wechat_config_id)
            .first()
        )
        if not config or getattr(config, "account_type", None) != "official":
            return
        if not config.wxid:
            return
        instance = (
            self.db.query(WeComThirdPartyInstance)
            .filter(
                WeComThirdPartyInstance.wecom_user_id == config.wxid,
                WeComThirdPartyInstance.status == 2,
            )
            .first()
        )
        if not instance:
            return
        server_url = get_config_manager(self.db).get_config(
            "wecom_third_party.server_url", ""
        ) or ""
        self._service = WeComThirdPartyService(server_url=server_url, db=self.db)
        self._guid = instance.guid
        self._license_code = instance.license_code
        self._owner_id = (instance.wecom_user_id or "").strip()

    def is_ready(self) -> bool:
        return bool(self._service and self._guid and self._license_code)

    def tag_supported(self) -> bool:
        return True

    def send(self, identifier: str, item: dict) -> SendResult:
        if not self.is_ready():
            return False, "企业微信实例不存在或未登录"
        msg_type = (item.get("type") or "text").lower()
        content = item.get("content") or ""
        try:
            if msg_type == "image":
                self._service.send_image_message_by_file_name(
                    guid=self._guid,
                    filename_or_path=content,
                    to_id=identifier,
                    license_code=self._license_code,
                )
            elif msg_type == "file":
                self._service.send_file_message_by_file_name(
                    guid=self._guid,
                    filename_or_path=content,
                    to_id=identifier,
                    license_code=self._license_code,
                )
            else:
                self._service.send_text_message(
                    guid=self._guid,
                    content=content,
                    to_id=identifier,
                    license_code=self._license_code,
                )
            return True, None
        except Exception as e:
            logger.error(f"[drip] 企业微信发送失败 to_id={identifier}: {e}")
            return False, str(e)

    def set_tag(self, identifier: str, tag: str) -> SendResult:
        if not self.is_ready():
            return False, "企业微信实例不存在或未登录"
        if not self._owner_id:
            return False, "实例缺少 wecom_user_id，无法设置个人标签归属"
        try:
            res = self._service.add_personal_label_by_name(
                guid=self._guid,
                license_code=self._license_code,
                owner_id=self._owner_id,
                user_id=identifier,
                tag_name=tag,
            )
            return bool(res.get("success")), res.get("message")
        except Exception as e:
            logger.error(f"[drip] 企业微信打标签失败 to_id={identifier}: {e}")
            return False, str(e)


def get_drip_channel(
    channel: str, db: Session, wechat_config_id: Optional[int] = None
) -> DripChannel:
    """通道工厂。"""
    if channel == "wecom":
        return WeComChannel(db, wechat_config_id)
    return PersonalWeChatChannel()
