#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
服务器授权管理模块
包含服务器授权码验证、激活和管理功能。
支持两种激活码：新格式（Crockford Base32，需新 SDK 激活/心跳）与旧格式（GET 接口）。
"""

import platform
import requests
import logging
from typing import Dict, Tuple, Optional

from core.license_manager import generate_machine_id

logger = logging.getLogger(__name__)

# 服务器API地址（旧激活码）
SERVER_ACTIVATE_URL = "http://101.200.3.94:8081/rpc/activateUsage"
SERVER_VERIFY_URL = "http://101.200.3.94:8081/rpc/judgeAbnormality"


def _try_decode_new_license(activate_code: str) -> Tuple[bool, Optional[str]]:
    """
    尝试将激活码解码为新格式（Crockford Base32）。成功则返回 (True, server_url)，失败返回 (False, None)。
    """
    if not activate_code or not activate_code.strip():
        return False, None
    try:
        from core.license_codec import decode_license_string, parse_license_payload
        payload_bytes = decode_license_string(activate_code.strip())
        payload = parse_license_payload(payload_bytes)
        url = (payload.server_url or "").strip()
        return (True, url) if url else (False, None)
    except Exception:
        return False, None


def extract_expires_from_activate_response(response_data: Optional[Dict]) -> Optional[str]:
    """
    从新 SDK 激活结果或旧接口 object 字典中解析到期时间字符串（多为 ISO 8601）。
    """
    if not response_data or not isinstance(response_data, dict):
        return None
    lic = response_data.get("license")
    if isinstance(lic, dict):
        v = lic.get("expires_at")
        if v is not None and str(v).strip():
            return str(v).strip()
    for key in ("expireTime", "expire_time", "expiresAt", "expires_at"):
        v = response_data.get(key)
        if v is not None and str(v).strip():
            return str(v).strip()
    return None


def extract_expires_from_heartbeat_response(result: Optional[Dict]) -> Optional[str]:
    """从新 SDK 心跳 JSON 中解析 license_expires_at（或嵌套 license.expires_at）。"""
    if not result or not isinstance(result, dict):
        return None
    v = result.get("license_expires_at")
    if v is not None and str(v).strip():
        return str(v).strip()
    nested = result.get("license")
    if isinstance(nested, dict):
        v = nested.get("expires_at")
        if v is not None and str(v).strip():
            return str(v).strip()
    return None


def is_heartbeat_401_session_invalid(message: str, used_new_sdk: bool) -> bool:
    """
    是否为新码心跳且服务器返回了 HTTP 401（会话/Token 无效或过期，可尝试重新激活）。
    与验证服务器 licenseserver 的 401 语义一致；SDK 异常格式为 "请求失败 HTTP 401: {detail}"。
    """
    return bool(used_new_sdk and message and "HTTP 401" in message)


class ServerLicenseManager:
    """服务器授权管理器"""
    
    def __init__(self):
        self.activate_url = SERVER_ACTIVATE_URL
        self.verify_url = SERVER_VERIFY_URL
        self.timeout = 10  # 请求超时时间（秒）
    
    def get_machine_id(self) -> str:
        """
        获取机器码
        
        Returns:
            16位十六进制机器码
        """
        return generate_machine_id()
    
    def activate_license(self, device_id: str, activate_code: str) -> Tuple[bool, str, Optional[Dict]]:
        """
        激活授权码。先尝试解码为新格式，成功则用新 SDK 激活；否则走旧接口。
        新格式激活成功时返回的响应数据中含 session_token，供上层持久化。

        Args:
            device_id: 设备ID（机器码）
            activate_code: 激活码

        Returns:
            (是否成功, 消息, 响应数据；新码成功时含 session_token)
        """
        is_new, server_url = _try_decode_new_license(activate_code)
        if is_new and server_url:
            try:
                from license_client_sdk import LicenseClient, InvalidResponseSignature
            except ImportError:
                error_msg = "新激活码依赖 license_client_sdk 未找到，请检查程序是否完整或重新安装"
                logger.error(f"[服务器授权] {error_msg}")
                return False, error_msg, None
            try:
                logger.info(f"[服务器授权] 使用新激活码，服务器: {server_url}")
                client = LicenseClient(base_url=server_url)
                result = client.activate(
                    license_key=activate_code,
                    machine_fingerprint=device_id,
                    machine_name=platform.node() or "wxservice",
                    os_info=platform.platform(),
                    app_version="1.0.0",
                )
                message = result.get("status") == "activated" and "激活成功" or str(result.get("status", ""))
                exp = extract_expires_from_activate_response(result)
                logger.info(f"[服务器授权] 新激活码激活成功: {message}。有效期截止：{exp or 'N/A'}")
                return True, message, result
            except InvalidResponseSignature as e:
                error_msg = f"激活失败（验签未通过）: {e}"
                logger.error(f"[服务器授权] {error_msg}")
                return False, error_msg, None
            except Exception as e:
                error_msg = f"激活授权码时发生错误: {str(e)}"
                logger.error(f"[服务器授权] {error_msg}", exc_info=True)
                return False, error_msg, None

        # 旧激活码：GET 接口
        try:
            logger.info(f"[服务器授权] 开始激活授权码（旧），设备ID: {device_id}")
            params = {"deviceId": device_id, "activateCode": activate_code}
            response = requests.get(
                self.activate_url,
                params=params,
                timeout=self.timeout,
            )
            if response.status_code != 200:
                error_msg = f"服务器返回错误状态码: {response.status_code}"
                logger.error(f"[服务器授权] {error_msg}")
                return False, error_msg, None
            try:
                data = response.json()
            except ValueError as e:
                error_msg = f"解析服务器响应失败: {e}"
                logger.error(f"[服务器授权] {error_msg}")
                return False, error_msg, None
            if not isinstance(data, dict):
                error_msg = "服务器响应格式错误"
                logger.error(f"[服务器授权] {error_msg}")
                return False, error_msg, None
            success = data.get("success", False)
            status = data.get("status", "")
            message = data.get("message", "")
            if success and status == "200":
                object_data = data.get("object", {})
                logger.info(f"[服务器授权] 激活成功: {message}")
                logger.info(f"[服务器授权] 用户代码: {object_data.get('userCode', 'N/A')}")
                return True, message, object_data
            error_msg = f"激活失败: {message} (状态: {status})"
            logger.error(f"[服务器授权] {error_msg}")
            return False, error_msg, None
        except requests.exceptions.Timeout:
            error_msg = "请求超时，请检查网络连接"
            logger.error(f"[服务器授权] {error_msg}")
            return False, error_msg, None
        except requests.exceptions.ConnectionError:
            error_msg = "无法连接到授权服务器，请检查网络连接"
            logger.error(f"[服务器授权] {error_msg}")
            return False, error_msg, None
        except Exception as e:
            error_msg = f"激活授权码时发生错误: {str(e)}"
            logger.error(f"[服务器授权] {error_msg}", exc_info=True)
            return False, error_msg, None
    
    def verify_license_status(
        self,
        device_id: Optional[str] = None,
        activate_code: Optional[str] = None,
        session_token: Optional[str] = None,
    ) -> Tuple[bool, Optional[str], str, bool, Optional[str]]:
        """
        校验授权状态。先尝试解码为新格式，成功则用新 SDK 心跳（需 session_token）；否则走旧接口。

        Args:
            device_id: 设备ID（机器码），可选
            activate_code: 激活码，可选
            session_token: 新码心跳用的会话令牌，从配置读取后传入；仅新码时需要

        Returns:
            (是否有效, 状态码, 消息, 是否使用了新 SDK, 到期时间 ISO 或 None)
            状态码: 'SC'=正常, 'E1'=激活码不存在, 'E2'=已被其他机器绑定, 'E3'=已过期, 'E4'=被回收；新码成功也为 'SC'
        """
        if not device_id and not activate_code:
            error_msg = "设备ID和激活码至少需要提供一个"
            logger.error(f"[服务器授权] {error_msg}")
            return False, None, error_msg, False, None

        is_new, server_url = _try_decode_new_license(activate_code or "")
        if is_new and server_url:
            if not session_token or not session_token.strip():
                error_msg = "请重新登录并激活"
                logger.warning(f"[服务器授权] 新激活码校验需要 session_token: {error_msg}")
                return False, None, error_msg, True, None
            if not device_id:
                error_msg = "设备ID必填（新码心跳需要）"
                logger.error(f"[服务器授权] {error_msg}")
                return False, None, error_msg, True, None
            try:
                from license_client_sdk import LicenseClient, InvalidResponseSignature
            except ImportError:
                error_msg = "新激活码依赖 license_client_sdk 未找到，请检查程序是否完整或重新安装"
                logger.error(f"[服务器授权] {error_msg}")
                return False, None, error_msg, True, None
            try:
                logger.debug(f"[服务器授权] 使用新激活码心跳，服务器: {server_url}")
                client = LicenseClient(
                    base_url=server_url,
                    session_token=session_token.strip(),
                    machine_fingerprint=device_id,
                )
                result = client.heartbeat()
                if result.get("status") == "valid":
                    msg = result.get("server_time") or "心跳有效"
                    hb_exp = extract_expires_from_heartbeat_response(result)
                    logger.info(f"[服务器授权] 新激活码心跳成功: {msg}")
                    return True, "SC", msg, True, hb_exp
                detail = result.get("detail") or str(result)
                logger.warning(f"[服务器授权] 新激活码心跳状态异常: {detail}")
                return False, None, detail, True, None
            except InvalidResponseSignature as e:
                error_msg = f"心跳验签未通过: {e}"
                logger.error(f"[服务器授权] {error_msg}")
                return False, None, error_msg, True, None
            except Exception as e:
                error_msg = f"校验授权状态时发生错误: {str(e)}"
                logger.error(f"[服务器授权] {error_msg}", exc_info=True)
                return False, None, error_msg, True, None

        # 旧激活码：GET 接口
        try:
            logger.debug(f"[服务器授权] 开始校验授权状态（旧），设备ID: {device_id}")
            params = {}
            if device_id:
                params["deviceId"] = device_id
            if activate_code:
                params["activateCode"] = activate_code
            response = requests.get(
                self.verify_url,
                params=params,
                timeout=self.timeout,
            )
            if response.status_code != 200:
                error_msg = f"服务器返回错误状态码: {response.status_code}"
                logger.error(f"[服务器授权] {error_msg}")
                return False, None, error_msg, False, None
            try:
                data = response.json()
            except ValueError as e:
                error_msg = f"解析服务器响应失败: {e}"
                logger.error(f"[服务器授权] {error_msg}")
                return False, None, error_msg, False, None
            if not isinstance(data, dict):
                error_msg = "服务器响应格式错误"
                logger.error(f"[服务器授权] {error_msg}")
                return False, None, error_msg, False, None
            success = data.get("success", False)
            status = data.get("status", "")
            message = data.get("message", "")
            object_data = data.get("object", "")
            if success and status == "200":
                status_code = str(object_data) if object_data else ""
                if status_code == "SC":
                    logger.info(f"[服务器授权] 授权状态正常: {message}")
                    return True, "SC", message, False, None
                elif status_code == "E1":
                    return False, "E1", "激活码不存在", False, None
                elif status_code == "E2":
                    return False, "E2", "激活码已被其他机器绑定", False, None
                elif status_code == "E3":
                    return False, "E3", "激活码已过期", False, None
                elif status_code == "E4":
                    return False, "E4", "激活码被回收", False, None
                else:
                    return False, status_code, f"未知的授权状态码: {status_code}", False, None
            error_msg = f"校验失败: {message} (状态: {status})"
            logger.error(f"[服务器授权] {error_msg}")
            return False, None, error_msg, False, None
        except requests.exceptions.Timeout:
            error_msg = "请求超时，请检查网络连接"
            logger.error(f"[服务器授权] {error_msg}")
            return False, None, error_msg, False, None
        except requests.exceptions.ConnectionError:
            error_msg = "无法连接到授权服务器，请检查网络连接"
            logger.error(f"[服务器授权] {error_msg}")
            return False, None, error_msg, False, None
        except Exception as e:
            error_msg = f"校验授权状态时发生错误: {str(e)}"
            logger.error(f"[服务器授权] {error_msg}", exc_info=True)
            return False, None, error_msg, False, None



