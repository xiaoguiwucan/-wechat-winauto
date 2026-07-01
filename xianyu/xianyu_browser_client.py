"""
闲鱼 LWP 消息构建与解析：供独立 WebSocket 客户端使用。
"""
import base64
import json
import time

from loguru import logger

from .utils.xianyu_utils import generate_mid, generate_uuid, decrypt


def _log_recv(user_name: str, user_id: str, chat_id: str, item_id: str, content: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    logger.info(f"[收] {ts} | 用户 {user_name} (ID: {user_id}) | 会话 {chat_id} | 商品 {item_id} | 消息: {content}")


def _log_send(to_id: str, content: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    logger.info(f"[发] {ts} | 发送给 {to_id} | 消息: {content}")


def _log_send_image(to_id: str, image_url: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    preview = image_url[:60] + "..." if len(image_url) > 60 else image_url
    logger.info(f"[发图] {ts} | 发送给 {to_id} | 图片: {preview}")


def build_lwp_image_message(
    cid: str, toid: str, myid: str, image_url: str, width: int = 800, height: int = 600
) -> dict:
    """构建 LWP 图片消息报文（/r/MessageSend/sendByReceiverScope），供独立 WS 发送。"""
    payload = {
        "contentType": 2,
        "image": {
            "pics": [
                {
                    "height": height,
                    "type": 0,
                    "url": image_url,
                    "width": width,
                }
            ]
        },
    }
    data_b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")
    return {
        "lwp": "/r/MessageSend/sendByReceiverScope",
        "headers": {"mid": generate_mid()},
        "body": [
            {
                "uuid": generate_uuid(),
                "cid": f"{cid}@goofish",
                "conversationType": 1,
                "content": {
                    "contentType": 101,
                    "custom": {"type": 1, "data": data_b64},
                },
                "redPointPolicy": 0,
                "extension": {"extJson": "{}"},
                "ctx": {"appVersion": "1.0", "platform": "web"},
                "mtags": {},
                "msgReadStatusSetting": 1,
            },
            {
                "actualReceivers": [
                    f"{toid}@goofish",
                    f"{myid}@goofish",
                ]
            },
        ],
    }


def build_lwp_message(cid: str, toid: str, myid: str, text: str) -> dict:
    """构建 LWP 发送报文（/r/MessageSend/sendByReceiverScope），供独立 WS 发送。"""
    payload = {
        "contentType": 1,
        "text": {"text": text},
    }
    text_b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")
    return {
        "lwp": "/r/MessageSend/sendByReceiverScope",
        "headers": {"mid": generate_mid()},
        "body": [
            {
                "uuid": generate_uuid(),
                "cid": f"{cid}@goofish",
                "conversationType": 1,
                "content": {
                    "contentType": 101,
                    "custom": {"type": 1, "data": text_b64},
                },
                "redPointPolicy": 0,
                "extension": {"extJson": "{}"},
                "ctx": {"appVersion": "1.0", "platform": "web"},
                "mtags": {},
                "msgReadStatusSetting": 1,
            },
            {
                "actualReceivers": [
                    f"{toid}@goofish",
                    f"{myid}@goofish",
                ]
            },
        ],
    }


def _is_sync_package(data: dict) -> bool:
    try:
        return (
            isinstance(data, dict)
            and "body" in data
            and "syncPushPackage" in data["body"]
            and "data" in data["body"]["syncPushPackage"]
            and len(data["body"]["syncPushPackage"]["data"]) > 0
        )
    except Exception:
        return False


def _is_chat_message(msg: dict) -> bool:
    try:
        return (
            isinstance(msg, dict)
            and "1" in msg
            and isinstance(msg.get("1"), dict)
            and "10" in msg["1"]
            and isinstance(msg["1"].get("10"), dict)
            and "reminderContent" in msg["1"]["10"]
        )
    except Exception:
        return False


def _is_typing_status(msg: dict) -> bool:
    try:
        return (
            isinstance(msg, dict)
            and "1" in msg
            and isinstance(msg["1"], list)
            and len(msg["1"]) > 0
            and isinstance(msg["1"][0], dict)
            and "1" in msg["1"][0]
            and "@goofish" in str(msg["1"][0].get("1", ""))
        )
    except Exception:
        return False
