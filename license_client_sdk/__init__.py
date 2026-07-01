"""客户端 SDK：激活、心跳、解绑、设备列表，对 2xx 响应做 RSA 验签。"""

from .client import LicenseClient
from .signing import InvalidResponseSignature, verify_response_signature

__all__ = [
    "LicenseClient",
    "InvalidResponseSignature",
    "verify_response_signature",
]
