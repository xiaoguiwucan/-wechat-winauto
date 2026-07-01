"""LicenseClient：激活、心跳、解绑、设备列表，并对 2xx 响应做 RSA 验签。"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, Optional, Tuple

from license_client_sdk.signing import InvalidResponseSignature, verify_response_signature

SIGNATURE_HEADER = "X-Response-Signature"

# 缺省公钥路径（与 license_client_sdk 包同目录）；不传 public_key 时使用
_DEFAULT_PUBLIC_KEY_PATH = os.path.join(os.path.dirname(__file__), "default_public_key.pem")


def _machine_fingerprint_required(machine_fingerprint: Optional[str]) -> str:
    if not machine_fingerprint or not machine_fingerprint.strip():
        raise ValueError("machine_fingerprint 必填")
    return machine_fingerprint.strip()


class LicenseClient:
    """
    客户端 SDK：调用认证服务器 activate/heartbeat/deactivate/devices，
    对 2xx 响应验签 X-Response-Signature，验签通过才返回结果。
    """

    def __init__(
        self,
        base_url: str,
        public_key: Optional[str] = None,
        *,
        session_token: Optional[str] = None,
        machine_fingerprint: Optional[str] = None,
    ):
        self.base_url = base_url.rstrip("/")
        if public_key is None or (isinstance(public_key, str) and not public_key.strip()):
            with open(_DEFAULT_PUBLIC_KEY_PATH, encoding="utf-8") as f:
                public_key = f.read()
        self.public_key = public_key
        self._session_token = session_token
        self._machine_fingerprint = machine_fingerprint

    def _request(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, bytes, Dict[str, Any]]:
        """发起请求，返回 (status_code, body_bytes, response_headers)。"""
        url = f"{self.base_url}{path}"
        req_headers = {}
        if headers:
            req_headers.update(headers)
        if body is not None:
            req_headers["Content-Type"] = "application/json"
            body_bytes = json.dumps(body, separators=(",", ":")).encode("utf-8")
        else:
            body_bytes = None
        req = urllib.request.Request(
            url,
            data=body_bytes,
            headers=req_headers or None,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read() if e.fp else b"", dict(e.headers) if e.headers else {}

    def _verified_json(self, status: int, body_bytes: bytes, resp_headers: Dict[str, Any]) -> dict:
        """2xx 时验签并返回解析后的 JSON；非 2xx 或验签失败抛错。"""
        if status < 200 or status >= 300:
            try:
                detail = json.loads(body_bytes.decode("utf-8")).get("detail", body_bytes.decode("utf-8", errors="replace"))
            except Exception:
                detail = body_bytes.decode("utf-8", errors="replace")
            raise InvalidResponseSignature(f"请求失败 HTTP {status}: {detail}")
        sig = resp_headers.get(SIGNATURE_HEADER) or resp_headers.get("x-response-signature")
        if isinstance(sig, str):
            sig = sig.strip()
        else:
            sig = None
        verify_response_signature(body_bytes, sig, self.public_key)
        return json.loads(body_bytes.decode("utf-8"))

    def activate(
        self,
        license_key: str,
        machine_fingerprint: str,
        *,
        machine_name: Optional[str] = None,
        os_info: Optional[str] = None,
        app_version: Optional[str] = None,
    ) -> dict:
        """
        激活：POST /api/v1/license/activate，验签后保存 session_token 与 machine_fingerprint，返回解析结果。
        """
        fp = _machine_fingerprint_required(machine_fingerprint)
        body = {
            "license_key": license_key.strip(),
            "machine_fingerprint": fp,
            "machine_name": machine_name,
            "os_info": os_info,
            "app_version": app_version,
        }
        status, body_bytes, headers = self._request("POST", "/api/v1/license/activate", body=body)
        data = self._verified_json(status, body_bytes, headers)
        self._session_token = data.get("session_token")
        self._machine_fingerprint = fp
        return data

    def heartbeat(self) -> dict:
        """
        心跳：使用已保存的 session_token 与 machine_fingerprint，POST /api/v1/license/heartbeat，验签后返回结果。
        """
        if not self._session_token or not self._machine_fingerprint:
            raise ValueError("请先调用 activate 或传入 session_token 与 machine_fingerprint")
        body = {
            "machine_fingerprint": self._machine_fingerprint,
            "timestamp": int(time.time()),
            "nonce": uuid.uuid4().hex,
        }
        headers = {"Authorization": f"Bearer {self._session_token}"}
        status, body_bytes, resp_headers = self._request(
            "POST", "/api/v1/license/heartbeat", body=body, headers=headers
        )
        return self._verified_json(status, body_bytes, resp_headers)

    def deactivate(self) -> dict:
        """
        解绑：POST /api/v1/license/deactivate，验签后返回结果。
        """
        if not self._session_token or not self._machine_fingerprint:
            raise ValueError("请先调用 activate 或传入 session_token 与 machine_fingerprint")
        body = {"machine_fingerprint": self._machine_fingerprint}
        headers = {"Authorization": f"Bearer {self._session_token}"}
        status, body_bytes, resp_headers = self._request(
            "POST", "/api/v1/license/deactivate", body=body, headers=headers
        )
        return self._verified_json(status, body_bytes, resp_headers)

    def list_devices(self, license_key: Optional[str] = None) -> dict:
        """
        设备列表：GET /api/v1/license/devices，可选 license_key 查询，验签后返回结果。
        """
        if not self._session_token:
            raise ValueError("请先调用 activate 或传入 session_token")
        path = "/api/v1/license/devices"
        if license_key and license_key.strip():
            path = f"{path}?license_key={urllib.parse.quote(license_key.strip())}"
        headers = {"Authorization": f"Bearer {self._session_token}"}
        status, body_bytes, resp_headers = self._request("GET", path, headers=headers)
        return self._verified_json(status, body_bytes, resp_headers)
