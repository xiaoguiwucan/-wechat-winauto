"""RSA 验签：对响应 body 字节与 X-Response-Signature 头做公钥验证。"""

import base64
import os
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.backends import default_backend


class InvalidResponseSignature(Exception):
    """响应缺少 X-Response-Signature 或验签失败，视为非法服务器返回。"""

    pass


def _load_public_key(pem_or_path: str):
    """加载 PEM 字符串或文件路径对应的 RSA 公钥。"""
    raw = pem_or_path.strip()
    if "-----BEGIN" in raw and "-----END" in raw:
        pem_bytes = raw.encode("utf-8")
    elif os.path.isfile(raw) or Path(raw).exists():
        with open(raw, "rb") as f:
            pem_bytes = f.read()
    else:
        pem_bytes = raw.encode("utf-8")
    return serialization.load_pem_public_key(pem_bytes, backend=default_backend())


def verify_response_signature(
    body_bytes: bytes,
    signature_b64: Optional[str],
    public_key_pem_or_path: str,
) -> None:
    """
    使用 RSA 公钥验证响应 body 与 X-Response-Signature。
    验签通过则正常返回；缺少签名或验签失败则抛出 InvalidResponseSignature。
    """
    if not signature_b64 or not signature_b64.strip():
        raise InvalidResponseSignature("响应缺少 X-Response-Signature")
    try:
        signature = base64.standard_b64decode(signature_b64)
    except Exception as e:
        raise InvalidResponseSignature(f"X-Response-Signature Base64 解码失败: {e}") from e
    public_key = _load_public_key(public_key_pem_or_path)
    try:
        public_key.verify(
            signature,
            body_bytes,
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except Exception as e:
        raise InvalidResponseSignature(f"响应验签失败: {e}") from e
