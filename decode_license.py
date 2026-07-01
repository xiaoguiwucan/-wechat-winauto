#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
冰石微信闲鱼智能体 - 激活码解码器
解码 Crockford Base32 编码的激活码，解析 V1 Payload 结构
"""

import sys
import os
from datetime import date, timedelta
from struct import pack, unpack

# Crockford Base32 alphabet
CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CROCKFORD_ALPHABET_MAP = {c: i for i, c in enumerate(CROCKFORD_ALPHABET)}
DECODE_SUBSTITUTIONS = str.maketrans("IiLlOo", "111100")

def normalize(s: str) -> str:
    s = s.replace("-", "").replace(" ", "").upper()
    return s.translate(DECODE_SUBSTITUTIONS)

def crockford_base32_decode(s: str) -> bytes:
    s = normalize(s)
    if not s:
        return b""
    buffer = 0
    bits_in_buffer = 0
    result = []
    for c in s:
        if c not in CROCKFORD_ALPHABET_MAP:
            raise ValueError(f"Invalid character: {c!r}")
        buffer = (buffer << 5) | CROCKFORD_ALPHABET_MAP[c]
        bits_in_buffer += 5
        if bits_in_buffer >= 8:
            bits_in_buffer -= 8
            result.append((buffer >> bits_in_buffer) & 0xFF)
    return bytes(result)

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
    groups = [encoded[i:i+5] for i in range(0, len(encoded), 5)]
    return "-".join(groups)


EPOCH_DATE = date(2024, 1, 1)

LICENSE_TYPES = {0: "试用", 1: "标准", 2: "专业", 3: "企业", 4: "OEM"}

def decode_license(code: str):
    """解码激活码并打印详细信息"""
    print(f"输入激活码: {code}")
    print("=" * 70)

    raw = crockford_base32_decode(code)
    print(f"原始字节 ({len(raw)} bytes): {raw.hex()}")

    if len(raw) < 23:
        print(f"ERROR: Payload 太短 ({len(raw)} < 23)")
        return

    offset = 0
    version = raw[offset]; offset += 1
    print(f"\nVersion: {version}")

    url_len = raw[offset]; offset += 1
    print(f"URL_Len: {url_len}")

    server_url = raw[offset:offset+url_len].decode("utf-8", errors="replace")
    offset += url_len
    print(f"Server_URL: {server_url}")

    (user_id,) = unpack(">I", raw[offset:offset+4]); offset += 4
    print(f"User_ID: {user_id}")

    product_id = raw[offset]; offset += 1
    print(f"Product_ID: {product_id}")

    license_type = raw[offset]; offset += 1
    print(f"License_Type: {license_type} ({LICENSE_TYPES.get(license_type, '未知')})")

    (feature_flags,) = unpack(">H", raw[offset:offset+2]); offset += 2
    print(f"Feature_Flags: 0x{feature_flags:04X}")

    (issue_days,) = unpack(">H", raw[offset:offset+2]); offset += 2
    issue_date = EPOCH_DATE + timedelta(days=issue_days)
    print(f"Issue_Date: {issue_date} (days since 2024-01-01: {issue_days})")

    (expiry_days,) = unpack(">H", raw[offset:offset+2]); offset += 2
    if expiry_days == 0:
        print(f"Expiry_Days: 0 (永久)")
    else:
        expiry_date = EPOCH_DATE + timedelta(days=issue_days + expiry_days)
        print(f"Expiry_Days: {expiry_days} -> {expiry_date}")

    max_devices = raw[offset]; offset += 1
    if max_devices == 0:
        print(f"Max_Devices: 0 (不限)")
    else:
        print(f"Max_Devices: {max_devices}")

    (nonce,) = unpack(">I", raw[offset:offset+4]); offset += 4
    print(f"Nonce: {nonce} (0x{nonce:08X})")

    hmac = raw[offset:offset+4]
    print(f"HMAC: {hmac.hex()}")

    print(f"\n剩余字节: {len(raw) - offset - 4}")
    print(f"总 Payload 大小: {offset + 4} bytes")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="解码冰石激活码")
    parser.add_argument("code", nargs="?", help="激活码字符串")
    parser.add_argument("--decode-all", action="store_true", help="同时输出带0x前缀的字节数组便于直接使用")
    args = parser.parse_args()

    # 默认激活码
    test_code = args.code or "04BPG-X3ME0-X2YBS-H5RWK-8BHJ6-CTJWD-9R78W-30E1H-KCVG8-TG004-00000-00000-2RVVF-VBK3H-A56C"
    
    decode_license(test_code)
    
    if args.decode_all:
        raw = crockford_base32_decode(test_code)
        print(f"\n--- Payload bytes (Python literal) ---")
        print(repr(raw))
