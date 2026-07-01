"""
激活码 V1 编解码模块 (M1)

实现：
- Crockford Base32 编码/解码（5 字符一组、连字符分隔）
- 激活码 Payload 二进制布局编解码
"""

from dataclasses import dataclass
from datetime import date, timedelta
from struct import pack, unpack
from typing import Optional

# Crockford Base32 字母表（不含 I, L, O, U）
CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CROCKFORD_ALPHABET_MAP = {c: i for i, c in enumerate(CROCKFORD_ALPHABET)}

# 解码时字符映射：I/L -> 1, O -> 0
DECODE_SUBSTITUTIONS = str.maketrans("IiLlOo", "111100")

# Payload 常量
VERSION = 0x01
EPOCH_DATE = date(2024, 1, 1)  # Issue_Date 自该日起天数
GROUP_SIZE = 5  # 输出时每 5 字符一组


def _normalize_for_decode(s: str) -> str:
    """解码前规范化：去除连字符、大小写不敏感、I/L->1, O->0"""
    s = s.replace("-", "").replace(" ", "").upper()
    return s.translate(DECODE_SUBSTITUTIONS)


def crockford_base32_encode(data: bytes) -> str:
    """
    Crockford Base32 编码。

    将字节流按 5 位一组编码为字母表字符，输出时每 5 字符一组用连字符分隔。
    编码输出使用大写字母。比特数非 5 倍数时零扩展。
    """
    if not data:
        return ""

    result = []
    buffer = 0
    bits_in_buffer = 0

    for byte in data:
        buffer = (buffer << 8) | byte
        bits_in_buffer += 8
        while bits_in_buffer >= 5:
            bits_in_buffer -= 5
            idx = (buffer >> bits_in_buffer) & 0x1F
            result.append(CROCKFORD_ALPHABET[idx])

    # 剩余 1-4 位时零扩展为 5 位并输出
    if bits_in_buffer > 0:
        idx = ((buffer << (5 - bits_in_buffer)) & 0x1F)
        result.append(CROCKFORD_ALPHABET[idx])

    # 每 5 字符一组用连字符分隔
    encoded = "".join(result)
    groups = [encoded[i : i + GROUP_SIZE] for i in range(0, len(encoded), GROUP_SIZE)]
    return "-".join(groups)


def crockford_base32_decode(s: str) -> bytes:
    """
    Crockford Base32 解码。

    解码时：连字符忽略，大小写不敏感，I/L->1、O->0。
    """
    s = _normalize_for_decode(s)
    if not s:
        return b""

    # 5 位一组还原为字节
    buffer = 0
    bits_in_buffer = 0
    result = []

    for c in s:
        if c not in CROCKFORD_ALPHABET_MAP:
            raise ValueError(f"Invalid Crockford Base32 character: {c!r}")
        buffer = (buffer << 5) | CROCKFORD_ALPHABET_MAP[c]
        bits_in_buffer += 5
        if bits_in_buffer >= 8:
            bits_in_buffer -= 8
            result.append((buffer >> bits_in_buffer) & 0xFF)

    return bytes(result)


def encode_license_payload(payload: bytes) -> str:
    """
    将 Payload 字节编码为激活码字符串。

    Args:
        payload: 完整的 V1 Payload 字节（含 Version 至 HMAC）

    Returns:
        Crockford Base32 编码的激活码字符串
    """
    return crockford_base32_encode(payload)


def decode_license_string(license_str: str) -> bytes:
    """
    将激活码字符串解码为 Payload 字节。

    Args:
        license_str: Crockford Base32 编码的激活码

    Returns:
        原始 Payload 字节
    """
    return crockford_base32_decode(license_str)


@dataclass
class LicensePayload:
    """解析后的 Payload 结构"""

    version: int
    server_url: str
    user_id: int
    product_id: int
    license_type: int
    feature_flags: int
    issue_date: date
    expiry_days: int
    max_devices: int
    nonce: int
    hmac: bytes


def parse_license_payload(data: bytes) -> LicensePayload:
    """
    解析 Payload 字节为结构化数据。

    Payload 布局（V1）：
    - Version: 1 byte
    - URL_Len: 1 byte
    - Server_URL: N bytes UTF-8
    - User_ID: 4 bytes uint32 BE
    - Product_ID: 1 byte uint8
    - License_Type: 1 byte
    - Feature_Flags: 2 bytes uint16 BE
    - Issue_Date: 2 bytes (days since 2024-01-01)
    - Expiry_Days: 2 bytes (0=永久)
    - Max_Devices: 1 byte (0=不限)
    - Nonce: 4 bytes uint32 BE
    - HMAC: 4 bytes
    """
    if len(data) < 23:
        raise ValueError(f"Payload too short: {len(data)} bytes, need at least 23")

    offset = 0
    version = data[offset]
    offset += 1

    url_len = data[offset]
    offset += 1

    if len(data) < 23 + url_len:
        raise ValueError(f"Payload truncated: need {23 + url_len} bytes, got {len(data)}")

    server_url = data[offset : offset + url_len].decode("utf-8")
    offset += url_len

    (user_id,) = unpack(">I", data[offset : offset + 4])
    offset += 4

    product_id = data[offset]
    offset += 1

    license_type = data[offset]
    offset += 1

    (feature_flags,) = unpack(">H", data[offset : offset + 2])
    offset += 2

    (issue_days,) = unpack(">H", data[offset : offset + 2])
    offset += 2
    issue_date = EPOCH_DATE + timedelta(days=issue_days)

    (expiry_days,) = unpack(">H", data[offset : offset + 2])
    offset += 2

    max_devices = data[offset]
    offset += 1

    (nonce,) = unpack(">I", data[offset : offset + 4])
    offset += 4

    hmac = data[offset : offset + 4]

    return LicensePayload(
        version=version,
        server_url=server_url,
        user_id=user_id,
        product_id=product_id,
        license_type=license_type,
        feature_flags=feature_flags,
        issue_date=issue_date,
        expiry_days=expiry_days,
        max_devices=max_devices,
        nonce=nonce,
        hmac=hmac,
    )


def build_license_payload(
    server_url: str,
    user_id: int,
    product_id: int,
    license_type: int,
    feature_flags: int = 0,
    issue_date: Optional[date] = None,
    expiry_days: int = 0,
    max_devices: int = 0,
    nonce: int = 0,
    hmac: bytes = b"\x00\x00\x00\x00",
) -> bytes:
    """
    构建 V1 Payload 字节（用于测试或后续 HMAC 签名）。

    License_Type: 0=试用 1=标准 2=专业 3=企业 4=OEM
    """
    url_bytes = server_url.encode("utf-8")
    url_len = len(url_bytes)
    if url_len > 255:
        raise ValueError("Server URL too long")

    issue = issue_date or EPOCH_DATE
    issue_days = (issue - EPOCH_DATE).days
    if issue_days < 0 or issue_days > 0xFFFF:
        raise ValueError("Issue date out of range")

    return (
        bytes([VERSION, url_len])
        + url_bytes
        + pack(">I", user_id & 0xFFFFFFFF)
        + bytes([product_id & 0xFF, license_type & 0xFF])
        + pack(">H", feature_flags & 0xFFFF)
        + pack(">H", issue_days)
        + pack(">H", expiry_days & 0xFFFF)
        + bytes([max_devices & 0xFF])
        + pack(">I", nonce & 0xFFFFFFFF)
        + (hmac[:4] if len(hmac) >= 4 else hmac + b"\x00" * (4 - len(hmac)))
    )
