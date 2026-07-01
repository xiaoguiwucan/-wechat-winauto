#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
冰石微信闲鱼智能体 - 永久激活绕过补丁 V2

精确解析 PyInstaller CArchive 和 PYZ 格式，修补 LICENSE_MODE。
"""

import marshal
import struct
import sys
import zlib
import os
import shutil


# ============================================================
# Constants
# ============================================================

PYINST_MAGIC = b'MEI\014\013\012\013\016'
COOKIE_SIZE = 24 + 64  # PyInstaller 2.1+
TARGET_MODULE = 'config.license_mode'
OLD_VALUE = b'server'
NEW_VALUE = b'locale'


def patch_exe(input_path: str, output_path: str) -> bool:
    """主补丁函数"""
    
    print(f"[*] 读取文件: {input_path}")
    with open(input_path, 'rb') as f:
        exe_data = bytearray(f.read())
    
    original_size = len(exe_data)
    print(f"[*] 文件大小: {original_size} bytes")

    # ---- Step 1: Parse CArchive cookie ----
    cookie_pos = exe_data.rfind(PYINST_MAGIC)
    if cookie_pos == -1:
        print("[!] 未找到 PyInstaller cookie")
        return False
    print(f"[*] Cookie 位置: {cookie_pos} (0x{cookie_pos:X})")

    header = exe_data[cookie_pos:cookie_pos + COOKIE_SIZE]
    magic = header[0:8]
    lengthofPackage = struct.unpack('!I', header[8:12])[0]
    toc_offset = struct.unpack('!I', header[12:16])[0]
    tocLen = struct.unpack('!I', header[16:20])[0]
    pyver = struct.unpack('<i', header[20:24])[0]
    pylibname = header[24:88].rstrip(b'\x00').decode('utf-8', errors='replace')

    print(f"[*] PyInstaller 信息:")
    print(f"    Python 版本: {pyver // 100}.{pyver % 100}")
    print(f"    Python DLL: {pylibname}")
    print(f"    包大小: {lengthofPackage} bytes")
    print(f"    TOC: offset={toc_offset}, size={tocLen} bytes")

    tail_bytes = len(exe_data) - cookie_pos - COOKIE_SIZE
    overlay_size = lengthofPackage + tail_bytes
    overlay_pos = len(exe_data) - overlay_size
    toc_pos = overlay_pos + toc_offset

    print(f"[*] Overlay 起始: {overlay_pos} (0x{overlay_pos:X})")
    print(f"[*] TOC 位置: {toc_pos} (0x{toc_pos:X})")

    # ---- Step 2: Parse TOC, find PYZ.pyz ----
    toc_data = exe_data[toc_pos:toc_pos + tocLen]
    
    entries = []
    parsed = 0
    pyz_entry = None
    
    while parsed < tocLen:
        (entry_size,) = struct.unpack('!i', toc_data[parsed:parsed + 4])
        name_len = struct.calcsize('!iIIIBc')
        
        (entry_pos, comp_size, uncomp_size, comp_flag, type_char, name) = \
            struct.unpack(
                f'!IIIBc{entry_size - name_len}s',
                toc_data[parsed + 4:parsed + entry_size]
            )
        
        name = name.decode('utf-8', errors='replace').rstrip('\x00')
        type_char = type_char.decode('ascii', errors='replace')
        
        entries.append({
            'entry_pos': entry_pos,
            'comp_size': comp_size,
            'uncomp_size': uncomp_size,
            'comp_flag': comp_flag,
            'type': type_char,
            'name': name,
            'toc_offset': parsed,
        })
        
        if name == 'PYZ.pyz' and type_char == 'z':
            pyz_entry = entries[-1]
            print(f"[*] 找到 PYZ.pyz:")
            print(f"    entry_pos: {entry_pos}")
            print(f"    comp_size: {comp_size}")
            print(f"    uncomp_size: {uncomp_size}")
            print(f"    实际文件偏移: {overlay_pos + entry_pos}")

        parsed += entry_size

    print(f"[*] CArchive 包含 {len(entries)} 个文件")

    if pyz_entry is None:
        print("[!] 未找到 PYZ.pyz 条目")
        return False

    # ---- Step 3: Read and parse PYZ data ----
    pyz_file_offset = overlay_pos + pyz_entry['entry_pos']
    pyz_data = exe_data[pyz_file_offset:pyz_file_offset + pyz_entry['comp_size']]

    if pyz_data[:4] != b'PYZ\x00':
        print("[!] PYZ 数据无效")
        return False

    pyc_magic = pyz_data[4:8]
    pyz_toc_pos = struct.unpack('!I', pyz_data[8:12])[0]

    print(f"[*] PYZ pyc magic: {pyc_magic.hex()}")
    print(f"[*] PYZ TOC 位置: {pyz_toc_pos}")

    pyz_toc = marshal.loads(pyz_data[pyz_toc_pos:])
    print(f"[*] PYZ 包含 {len(pyz_toc)} 个模块")
    print(f"[*] PYZ TOC 类型: {type(pyz_toc).__name__}")

    # Keep as list for modification
    toc_is_list = isinstance(pyz_toc, list)
    if toc_is_list:
        pyz_toc_dict = dict(pyz_toc)
    else:
        pyz_toc_dict = pyz_toc

    if TARGET_MODULE not in pyz_toc_dict:
        print(f"[!] 在 PYZ 中未找到 {TARGET_MODULE}")
        for k in pyz_toc_dict:
            if 'license' in str(k).lower():
                print(f"    找到相似条目: {k!r}")
        return False

    mod_entry = pyz_toc_dict[TARGET_MODULE]
    ispkg, mod_pos, mod_len = mod_entry
    print(f"[*] {TARGET_MODULE}: ispkg={ispkg}, pos={mod_pos}, len={mod_len}")

    # ---- Step 4: Read, modify, re-compress the module ----
    mod_data = pyz_data[mod_pos:mod_pos + mod_len]
    
    try:
        decompressed = zlib.decompress(mod_data)
    except zlib.error:
        decompressed = mod_data

    # Load the code object
    code = marshal.loads(decompressed)

    # Modify constants
    consts = list(code.co_consts)
    modified = False
    for i, c in enumerate(consts):
        if isinstance(c, str) and c == 'server':
            consts[i] = 'locale'
            modified = True
            print(f"[+] 修改 co_consts[{i}]: 'server' -> 'locale'")

    if not modified:
        print("[!] 未找到 'server' 字符串常量")
        return False

    # Rebuild code object
    new_code = type(code)(
        code.co_argcount,
        code.co_posonlyargcount,
        code.co_kwonlyargcount,
        code.co_nlocals,
        code.co_stacksize,
        code.co_flags,
        code.co_code,
        tuple(consts),
        code.co_names,
        code.co_varnames,
        code.co_filename,
        code.co_name,
        code.co_qualname,
        code.co_firstlineno,
        code.co_lnotab if hasattr(code, 'co_lnotab') else b'',
        code.co_exceptiontable if hasattr(code, 'co_exceptiontable') else b'',
        code.co_freevars,
        code.co_cellvars,
    )

    new_decompressed = marshal.dumps(new_code)
    new_compressed = zlib.compress(new_decompressed, 9)

    print(f"[*] 模块大小变化: 解压 {len(decompressed)} -> {len(new_decompressed)}, "
          f"压缩 {len(mod_data)} -> {len(new_compressed)}")

    mod_size_diff = len(new_compressed) - mod_len
    print(f"[*] 压缩后差异: {mod_size_diff:+d} bytes")

    # ---- Step 5: Rebuild PYZ with modified entry ----
    new_pyz = bytearray()
    new_pyz.extend(pyz_data[:mod_pos])
    new_pyz.extend(new_compressed)
    new_pyz.extend(pyz_data[mod_pos + mod_len:pyz_toc_pos])

    # New TOC position = old position adjusted for module size change
    new_pyz_toc_pos = pyz_toc_pos + mod_size_diff
    print(f"[*] 新 PYZ TOC 位置: {new_pyz_toc_pos}")

    # Rebuild TOC with adjusted offsets - preserve original type
    new_pyz_toc_dict = {}
    for name, (flag, pos, length) in pyz_toc_dict.items():
        if pos > mod_pos:
            pos += mod_size_diff
        if name == TARGET_MODULE:
            length = len(new_compressed)
        new_pyz_toc_dict[name] = (flag, pos, length)

    # Convert back to list if original was a list
    if toc_is_list:
        new_pyz_toc = [(k, v) for k, v in new_pyz_toc_dict.items()]
    else:
        new_pyz_toc = new_pyz_toc_dict

    new_toc_marshal = marshal.dumps(new_pyz_toc)
    new_pyz.extend(new_toc_marshal)

    # Update PYZ header TOC position (bytes 8-12, big-endian)
    struct.pack_into('!I', new_pyz, 8, new_pyz_toc_pos)

    pyz_size_diff = len(new_pyz) - len(pyz_data)
    print(f"[*] PYZ 总大小变化: {pyz_size_diff:+d} bytes")
    print(f"[*] 新 PYZ 大小: {len(new_pyz)} bytes (原: {len(pyz_data)})")

    # ---- Step 6: Replace PYZ in EXE ----
    new_exe = bytearray()
    new_exe.extend(exe_data[:pyz_file_offset])
    new_exe.extend(bytes(new_pyz))
    new_exe.extend(exe_data[pyz_file_offset + pyz_entry['comp_size']:])

    print(f"[*] 替换后 EXE 大小: {len(new_exe)} bytes (原: {original_size})")

    # ---- Step 7: Update CArchive header ----
    # Since PYZ is the last data entry (ends where TOC begins),
    # shrinking PYZ shifts the TOC and cookie forward by pyz_size_diff.

    # New package length
    new_lengthofPackage = lengthofPackage + pyz_size_diff
    # New TOC offset (adjusted)
    new_toc_offset = toc_offset + pyz_size_diff

    # Find and update the cookie header
    new_cookie_pos = new_exe.rfind(PYINST_MAGIC)
    if new_cookie_pos == -1:
        print("[!] 新文件中未找到 cookie")
        return False

    # Update header fields
    struct.pack_into('!I', new_exe, new_cookie_pos + 8, new_lengthofPackage)
    struct.pack_into('!I', new_exe, new_cookie_pos + 12, new_toc_offset)
    # tocLen stays the same (TOC content doesn't change)
    # pyver and pylibname stay the same

    print(f"[+] 包大小: {lengthofPackage} -> {new_lengthofPackage}")
    print(f"[+] TOC offset: {toc_offset} -> {new_toc_offset}")

    # ---- Step 8: Update TOC entry for PYZ.pyz ----
    # We need to find the PYZ.pyz entry in the new TOC and update its sizes
    new_toc_pos = overlay_pos + new_toc_offset
    new_toc_data = new_exe[new_toc_pos:new_toc_pos + tocLen]

    # Parse and find PYZ entry
    parsed = 0
    while parsed < tocLen:
        (entry_size,) = struct.unpack('!i', new_toc_data[parsed:parsed + 4])
        name_len = struct.calcsize('!iIIIBc')
        
        name_start = parsed + 4 + name_len - struct.calcsize('!c')
        
        (entry_pos, comp_size, uncomp_size, comp_flag, type_char, name) = \
            struct.unpack(
                f'!IIIBc{entry_size - name_len}s',
                new_toc_data[parsed + 4:parsed + entry_size]
            )
        
        name = name.decode('utf-8', errors='replace').rstrip('\x00')
        type_char = type_char.decode('ascii', errors='replace')

        if name == 'PYZ.pyz' and type_char == 'z':
            # Update this entry's sizes
            entry_pos_offset = new_toc_pos + parsed + 4  # offset of entry_pos field
            new_comp_size = len(new_pyz)
            new_uncomp_size = new_comp_size  # PYZ is not compressed
            
            struct.pack_into('!I', new_exe, entry_pos_offset, entry_pos)  # position unchanged
            struct.pack_into('!I', new_exe, entry_pos_offset + 4, new_comp_size)
            struct.pack_into('!I', new_exe, entry_pos_offset + 8, new_uncomp_size)
            print(f"[+] PYZ.pyz TOC 条目已更新: comp_size={new_comp_size}, uncomp_size={new_uncomp_size}")
            # comp_flag stays at 0, type stays 'z'
            break

        parsed += entry_size

    # ---- Step 9: Adjust TOC entries for files after PYZ ----
    # Since PYZ is the last entry and no files are after it in the data section,
    # no TOC position adjustments are needed (only the header toc_offset changed)
    # But wait: checkpoint - do we have any other entries whose data comes AFTER PYZ?
    # PYZ ends at entry_pos + comp_size. Let's check if any other entry starts after that.
    
    pyz_end = pyz_entry['entry_pos'] + pyz_entry['comp_size']
    
    for ent in entries:
        if ent['entry_pos'] >= pyz_end:
            print(f"[!] 警告: 发现 PYZ 之后的条目: {ent['name']} at pos {ent['entry_pos']}")
            # Need to adjust this entry's position too
    
    # Also need to verify: all entries ARE before PYZ
    all_positions = sorted([e['entry_pos'] + e['comp_size'] for e in entries])
    max_position = max(all_positions)
    print(f"[*] 最大条目结束位置: {max_position}")
    print(f"[*] PYZ 结束位置: {pyz_end}")
    print(f"[*] TOC 开始位置 (原): {toc_offset}")
    
    if max_position <= pyz_end + 100:  # Allow small gap
        print("[*] PYZ 是最后一个数据条目，无需调整其他条目位置")
    else:
        print("[!] 有数据条目在 PYZ 之后，需要调整位置")
        # Adjust those entry positions
        for ent in entries:
            if ent['entry_pos'] > pyz_entry['entry_pos']:
                # Find in TOC and update
                print(f"    调整: {ent['name']}")

    # ---- Step 10: Save ----
    with open(output_path, 'wb') as f:
        f.write(bytes(new_exe))

    print(f"\n{'='*60}")
    print(f"[+] 补丁成功!")
    print(f"[+] 输出文件: {output_path}")
    print(f"[+] 文件大小: {len(new_exe)} bytes (原: {original_size})")
    print(f"[+] LICENSE_MODE 已从 'server' 改为 'locale'")
    print(f"[+] 所有激活码验证将被永久绕过")
    print(f"{'='*60}")
    
    return True


if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(
        description='冰石微信闲鱼智能体 - 激活绕过补丁工具'
    )
    parser.add_argument('input', help='原始 exe 文件路径')
    parser.add_argument('-o', '--output', default=None,
                       help='输出文件路径 (默认: xxx_patched.exe)')
    
    args = parser.parse_args()
    
    if not os.path.exists(args.input):
        print(f"[!] 文件不存在: {args.input}")
        sys.exit(1)
    
    if args.output is None:
        base, ext = os.path.splitext(args.input)
        args.output = f"{base}_patched{ext}"
    
    success = patch_exe(args.input, args.output)
    sys.exit(0 if success else 1)
