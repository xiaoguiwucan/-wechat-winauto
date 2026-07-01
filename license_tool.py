#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
冰石微信闲鱼智能体 - 激活码生成器 & 解码器

全面的激活码工具集：
1. 解码 Crockford Base32 激活码 (V1 格式)
2. 生成 V1 激活码 (Crockford Base32)
3. 生成旧格式激活码 (32字符十六进制)
4. 解码旧格式激活码
"""

import json
import hashlib
import hmac
import os
import sys
from datetime import date, timedelta
from struct import pack, unpack
from typing import Optional, Tuple

# ============================================================
# Crockford Base32 Codec
# ============================================================

CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CROCKFORD_ALPHABET_MAP = {c: i for i, c in enumerate(CROCKFORD_ALPHABET)}
DECODE_SUBSTITUTIONS = str.maketrans("IiLlOo", "111100")
EPOCH_DATE = date(2024, 1, 1)
OLD_EPOCH_DATE = date(2020, 1, 1)


def _normalize(s: str) -> str:
    s = s.replace("-", "").replace(" ", "").upper()
    return s.translate(DECODE_SUBSTITUTIONS)


def crockford_base32_encode(data: bytes) -> str:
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
    if bits_in_buffer > 0:
        idx = ((buffer << (5 - bits_in_buffer)) & 0x1F)
        result.append(CROCKFORD_ALPHABET[idx])
    encoded = "".join(result)
    groups = [encoded[i : i + 5] for i in range(0, len(encoded), 5)]
    return "-".join(groups)


def crockford_base32_decode(s: str) -> bytes:
    s = _normalize(s)
    if not s:
        return b""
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


# ============================================================
# V1 Activation Code (Crockford Base32) - Generation & Decoding
# ============================================================

LICENSE_TYPES = {0: "试用", 1: "标准", 2: "专业", 3: "企业", 4: "OEM"}
LICENSE_TYPES_REV = {v: k for k, v in LICENSE_TYPES.items()}


def decode_v1_license(license_str: str) -> dict:
    """解码 V1 格式激活码，返回解析后的字段字典"""
    raw = crockford_base32_decode(license_str)

    if len(raw) < 23:
        raise ValueError(f"Payload too short: {len(raw)} bytes (min 23)")

    offset = 0
    version = raw[offset]; offset += 1

    url_len = raw[offset]; offset += 1
    if len(raw) < 23 + url_len:
        raise ValueError(f"Payload truncated: need {23 + url_len} bytes, got {len(raw)}")

    server_url = raw[offset:offset + url_len].decode("utf-8", errors="replace")
    offset += url_len

    (user_id,) = unpack(">I", raw[offset:offset + 4]); offset += 4
    product_id = raw[offset]; offset += 1
    license_type = raw[offset]; offset += 1
    (feature_flags,) = unpack(">H", raw[offset:offset + 2]); offset += 2
    (issue_days,) = unpack(">H", raw[offset:offset + 2]); offset += 2
    issue_date = EPOCH_DATE + timedelta(days=issue_days)
    (expiry_days,) = unpack(">H", raw[offset:offset + 2]); offset += 2
    max_devices = raw[offset]; offset += 1
    (nonce,) = unpack(">I", raw[offset:offset + 4]); offset += 4
    hmac_val = raw[offset:offset + 4]

    return {
        "version": version,
        "server_url": server_url,
        "user_id": user_id,
        "product_id": product_id,
        "license_type": license_type,
        "license_type_name": LICENSE_TYPES.get(license_type, "未知"),
        "feature_flags": feature_flags,
        "issue_date": issue_date.isoformat(),
        "issue_days": issue_days,
        "expiry_days": expiry_days,
        "expiry_date": (issue_date + timedelta(days=expiry_days)).isoformat() if expiry_days > 0 else "永久",
        "max_devices": max_devices if max_devices > 0 else "不限",
        "nonce": nonce,
        "hmac": hmac_val.hex(),
        "raw_hex": raw.hex(),
        "raw_size": len(raw),
    }


def generate_v1_license(
    server_url: str,
    user_id: int = 1,
    product_id: int = 0,
    license_type: int = 3,
    feature_flags: int = 0xFFFF,
    issue_date: Optional[date] = None,
    expiry_days: int = 0,
    max_devices: int = 0,
    nonce: int = 0,
    hmac_bytes: Optional[bytes] = None,
) -> str:
    """
    生成 V1 格式激活码 (Crockford Base32)

    参数:
        server_url: 授权服务器地址 (例如 http://127.0.0.1:8081)
        user_id: 用户ID (uint32)
        product_id: 产品ID (uint8)
        license_type: 授权类型 (0=试用,1=标准,2=专业,3=企业,4=OEM)
        feature_flags: 功能标志位 (uint16)
        issue_date: 签发日期，默认 2024-01-01
        expiry_days: 有效期天数 (0=永久)
        max_devices: 最大设备数 (0=不限)
        nonce: 随机数 (uint32)
        hmac_bytes: HMAC 签名 (4 bytes)，默认 0xFFFFFFFF
    """
    url_bytes = server_url.encode("utf-8")
    url_len = len(url_bytes)
    if url_len > 255:
        raise ValueError("Server URL too long (max 255 bytes)")

    issue = issue_date or EPOCH_DATE
    issue_days = (issue - EPOCH_DATE).days
    if issue_days < 0 or issue_days > 0xFFFF:
        raise ValueError("Issue date out of range")

    if hmac_bytes is None:
        hmac_bytes = b"\xFF\xFF\xFF\xFF"
    hmac_bytes = hmac_bytes[:4].ljust(4, b"\x00")

    payload = (
        bytes([0x01, url_len])
        + url_bytes
        + pack(">I", user_id & 0xFFFFFFFF)
        + bytes([product_id & 0xFF, license_type & 0xFF])
        + pack(">H", feature_flags & 0xFFFF)
        + pack(">H", issue_days)
        + pack(">H", expiry_days & 0xFFFF)
        + bytes([max_devices & 0xFF])
        + pack(">I", nonce & 0xFFFFFFFF)
        + hmac_bytes
    )

    return crockford_base32_encode(payload)


# ============================================================
# Old Format Activation Code (32-char Hex) - Generation & Decoding
# ============================================================

def generate_old_license(
    auth_type: int = 3,
    duration_days: int = 999,
    validity_days: int = 9999,
    random_data: Optional[str] = None,
) -> str:
    """
    生成旧格式 32 位十六进制激活码

    格式: 8组4位 = 32个十六进制字符
    - random_data: 8位随机十六进制
    - timestamp_hash: 4位时间戳哈希
    - random_salt: 4位随机盐值
    - checksum: 8位 HMAC-SHA256 校验码
    - duration_hex: 4位 (auth_type * 1000 + duration_days 的十六进制)
    - latest_use_hex: 4位 (从2020-01-01起的天数，hex, FFFF=不限)

    参数:
        auth_type: 授权类型 (0-9)
        duration_days: 授权天数 (0-999)
        validity_days: 激活码有效期天数 (hex)
        random_data: 8位十六进制随机数据 (可选，自动生成)
    """
    import random as _random

    if random_data is None:
        random_data = "".join(_random.choice("0123456789ABCDEF") for _ in range(8))

    # 时间戳哈希 (4位)
    import time as _time
    ts = str(int(_time.time() * 1000))
    timestamp_hash = hashlib.sha256(ts.encode()).hexdigest()[:4].upper()

    # 随机盐值 (4位)
    random_salt = "".join(_random.choice("0123456789ABCDEF") for _ in range(4))

    # 授权时长编码 (4位十六进制)
    # 格式: auth_type (1位十进制) * 1000 + duration_days (3位十进制)
    duration_int = auth_type * 1000 + min(duration_days, 999)
    duration_hex = f"{duration_int:04X}"

    # 最晚使用日期 (4位十六进制，从2020-01-01起的天数)
    if validity_days >= 0xFFFF:
        latest_use_hex = "FFFF"
    else:
        latest_use_hex = f"{validity_days:04X}"

    # 计算 HMAC-SHA256 校验码
    data_obj = {
        "random_data": random_data,
        "timestamp_hash": timestamp_hash,
        "random_salt": random_salt,
        "duration_hex": duration_hex,
        "latest_use_hex": latest_use_hex,
    }
    data_json = json.dumps(data_obj, sort_keys=True, separators=(",", ":"))
    key = random_salt.encode("utf-8")
    message = data_json.encode("utf-8")
    checksum = hmac.new(key, message, hashlib.sha256).hexdigest()[:8].upper()

    # 组装激活码: 8+4+4+8+4+4 = 32
    license_data = random_data + timestamp_hash + random_salt + checksum + duration_hex + latest_use_hex
    return "-".join(license_data[i:i+4] for i in range(0, 32, 4))


def decode_old_license(license_str: str) -> dict:
    """解码旧格式激活码"""
    parts = license_str.split("-")
    if len(parts) != 8:
        raise ValueError("旧格式应为8组4位字符")

    license_data = "".join(parts)
    if len(license_data) != 32:
        raise ValueError("激活码数据长度错误")

    random_data = license_data[0:8]
    timestamp_hash = license_data[8:12]
    random_salt = license_data[12:16]
    checksum = license_data[16:24]
    duration_hex = license_data[24:28]
    latest_use_hex = license_data[28:32]

    # 解析时长
    duration_int = int(duration_hex, 16)
    auth_type = duration_int // 1000
    duration_days = duration_int % 1000

    # 解析最晚使用日期
    if latest_use_hex == "FFFF":
        latest_use = "不限"
    elif latest_use_hex == "0000":
        latest_use = "不限"
    else:
        try:
            delta_days = int(latest_use_hex, 16)
            latest_use_dt = OLD_EPOCH_DATE + timedelta(days=delta_days)
            latest_use = latest_use_dt.isoformat()
        except Exception:
            latest_use = f"解析失败 (hex: {latest_use_hex})"

    # 验证校验码
    data_obj = {
        "random_data": random_data,
        "timestamp_hash": timestamp_hash,
        "random_salt": random_salt,
        "duration_hex": duration_hex,
        "latest_use_hex": latest_use_hex,
    }
    data_json = json.dumps(data_obj, sort_keys=True, separators=(",", ":"))
    key = random_salt.encode("utf-8")
    message = data_json.encode("utf-8")
    expected_checksum = hmac.new(key, message, hashlib.sha256).hexdigest()[:8].upper()

    return {
        "random_data": random_data,
        "timestamp_hash": timestamp_hash,
        "random_salt": random_salt,
        "checksum": checksum,
        "checksum_valid": checksum == expected_checksum,
        "expected_checksum": expected_checksum,
        "duration_hex": duration_hex,
        "auth_type": auth_type,
        "duration_days": duration_days,
        "latest_use_hex": latest_use_hex,
        "latest_use": latest_use,
        "formatted": "-".join(license_data[i:i+4] for i in range(0, 32, 4)),
    }


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="冰石微信闲鱼智能体 - 激活码工具集",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python license_tool.py decode "04BPG-X3ME0-X2YBS-H5RWK-8BHJ6-CTJWD-..."
  python license_tool.py decode-old "1234-5678-9ABC-DEF0-1234-5678-9ABC-DEF0"
  python license_tool.py gen-v1 --url "http://127.0.0.1:8081" --type enterprise
  python license_tool.py gen-old --type 3 --days 999
""",
    )

    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # decode
    p_decode = subparsers.add_parser("decode", help="解码 V1 格式激活码 (Crockford Base32)")
    p_decode.add_argument("code", help="激活码字符串")
    p_decode.add_argument("--raw", action="store_true", help="输出原始字节")

    # decode-old
    p_dold = subparsers.add_parser("decode-old", help="解码旧格式激活码 (32字符hex)")
    p_dold.add_argument("code", help="激活码字符串")

    # gen-v1
    p_gv1 = subparsers.add_parser("gen-v1", help="生成 V1 格式激活码")
    p_gv1.add_argument("--url", required=True, help="授权服务器地址")
    p_gv1.add_argument("--user", type=int, default=1, help="用户ID (默认: 1)")
    p_gv1.add_argument("--product", type=int, default=0, help="产品ID (默认: 0)")
    p_gv1.add_argument("--type", choices=["trial", "standard", "pro", "enterprise", "oem"],
                       default="enterprise", help="授权类型 (默认: enterprise)")
    p_gv1.add_argument("--flags", type=lambda x: int(x, 0), default=0xFFFF, help="功能标志 (默认: 0xFFFF)")
    p_gv1.add_argument("--days", type=int, default=0, help="有效期天数 (0=永久, 默认: 0)")
    p_gv1.add_argument("--devices", type=int, default=0, help="最大设备数 (0=不限, 默认: 0)")
    p_gv1.add_argument("--nonce", type=int, default=0, help="随机数 (默认: 0)")
    p_gv1.add_argument("--date", help="签发日期 (YYYY-MM-DD, 默认: 2024-01-01)")

    # gen-old
    p_gold = subparsers.add_parser("gen-old", help="生成旧格式激活码 (32字符hex)")
    p_gold.add_argument("--type", type=int, default=3, choices=range(0, 10),
                        help="授权类型 (0-9, 默认: 3)")
    p_gold.add_argument("--days", type=int, default=999, help="授权天数 (0-999, 默认: 999)")
    p_gold.add_argument("--validity", type=int, default=0xFFFF, help="激活码有效天数 (默认: 65535=不限)")
    p_gold.add_argument("--count", type=int, default=1, help="生成数量 (默认: 1)")

    args = parser.parse_args()

    if args.command == "decode":
        result = decode_v1_license(args.code)
        print("=" * 70)
        print("V1 激活码解码结果")
        print("=" * 70)
        for k, v in result.items():
            print(f"  {k:20s}: {v}")
        if args.raw:
            raw = crockford_base32_decode(args.code)
            print(f"\n  Raw bytes ({len(raw)}): {repr(raw)}")

    elif args.command == "decode-old":
        result = decode_old_license(args.code)
        print("=" * 70)
        print("旧格式激活码解码结果")
        print("=" * 70)
        for k, v in result.items():
            print(f"  {k:20s}: {v}")

    elif args.command == "gen-v1":
        lt_map = {"trial": 0, "standard": 1, "pro": 2, "enterprise": 3, "oem": 4}
        lt = lt_map[args.type]
        dt = date.fromisoformat(args.date) if args.date else None
        code = generate_v1_license(
            server_url=args.url,
            user_id=args.user,
            product_id=args.product,
            license_type=lt,
            feature_flags=args.flags,
            issue_date=dt,
            expiry_days=args.days,
            max_devices=args.devices,
            nonce=args.nonce,
        )
        print(f"生成的 V1 激活码:")
        print(f"  {code}")
        print(f"\n解码验证:")
        decoded = decode_v1_license(code)
        for k, v in decoded.items():
            print(f"  {k:20s}: {v}")

    elif args.command == "gen-old":
        for i in range(args.count):
            code = generate_old_license(
                auth_type=args.type,
                duration_days=args.days,
                validity_days=args.validity,
            )
            print(f"[{i+1}] {code}")

    else:
        # no command - show default decode
        test_code = "04BPG-X3ME0-X2YBS-H5RWK-8BHJ6-CTJWD-9R78W-30E1H-KCVG8-TG004-00000-00000-2RVVF-VBK3H-A56C"
        print(f"默认解码示例激活码:\n")
        result = decode_v1_license(test_code)
        for k, v in result.items():
            print(f"  {k:20s}: {v}")

        print(f"\n使用 --help 查看更多命令")
