#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
冰石微信闲鱼智能体 - 注册表授权预置工具
在注册表中预置一个永久有效的本地授权，配合 LICENSE_MODE='locale' 使用。
运行一次即可，之后软件启动不再需要激活码。
"""

import hashlib
import json
import base64
import time
import platform
import uuid
import winreg
import os
import sys
import subprocess


def generate_machine_id() -> str:
    """生成机器唯一标识（与 license_manager.py 一致）"""
    try:
        cpu_info = get_cpu_info()
        mb_info = get_motherboard_info()
        bios_info = get_bios_info()
        combined = f"{cpu_info}|{mb_info}|{bios_info}"
        machine_hash = hashlib.sha256(combined.encode()).hexdigest()
        return machine_hash[:16].upper()
    except Exception:
        fallback = f"{platform.system()}{platform.release()}{uuid.getnode()}"
        return hashlib.sha256(fallback.encode()).hexdigest()[:16].upper()


def get_cpu_info() -> str:
    try:
        result = subprocess.run(['wmic', 'cpu', 'get', 'Name,NumberOfCores,MaxClockSpeed'],
                                capture_output=True, text=True, shell=True, timeout=10)
        if result.returncode == 0:
            lines = result.stdout.strip().split('\n')
            if len(lines) >= 2:
                return lines[1].strip()
    except:
        pass
    return platform.processor()


def get_motherboard_info() -> str:
    try:
        result = subprocess.run(['wmic', 'baseboard', 'get', 'Manufacturer,Product,SerialNumber'],
                                capture_output=True, text=True, shell=True, timeout=10)
        if result.returncode == 0:
            lines = result.stdout.strip().split('\n')
            if len(lines) >= 2:
                return lines[1].strip()
    except:
        pass
    return "Motherboard_Unknown"


def get_bios_info() -> str:
    try:
        result = subprocess.run(['wmic', 'bios', 'get', 'Manufacturer,Version,ReleaseDate'],
                                capture_output=True, text=True, shell=True, timeout=10)
        if result.returncode == 0:
            lines = result.stdout.strip().split('\n')
            if len(lines) >= 2:
                return lines[1].strip()
    except:
        pass
    return "BIOS_Unknown"


def get_encryption_key() -> bytes:
    """获取 Fernet 加密密钥"""
    system_info = platform.system() + platform.release()
    machine_guid = str(uuid.getnode())
    machine_id = f"{system_info}_{machine_guid}"
    return hashlib.sha256(machine_id.encode()).digest()[:32]


def setup_registry_license():
    """在注册表中设置永久有效的授权"""
    registry_key = r"SOFTWARE\WXService\License"
    
    machine_id = generate_machine_id()
    print(f"[*] 机器码: {machine_id}")
    
    # 设置到期时间为 2099-12-31 (超远期)
    expiry_time = 4102444800.0  # 2100-01-01 00:00:00 UTC
    
    # 准备数据
    data = {
        'expiry_time': expiry_time,
        'machine_id': machine_id,
        'created_time': time.time(),
        'version': '1.0'
    }
    
    # 加密数据
    key = get_encryption_key()
    try:
        from cryptography.fernet import Fernet
        cipher = Fernet(base64.urlsafe_b64encode(key))
        encrypted_data = cipher.encrypt(json.dumps(data).encode())
    except ImportError:
        print("[!] cryptography 库未安装，使用 base64 编码")
        encrypted_data = base64.b64encode(json.dumps(data).encode())
    
    # 创建或打开注册表键
    try:
        current_key = winreg.HKEY_CURRENT_USER
        key_parts = registry_key.split('\\')
        
        for part in key_parts:
            try:
                current_key = winreg.OpenKey(current_key, part, 0, winreg.KEY_ALL_ACCESS)
            except:
                current_key = winreg.CreateKey(current_key, part)
        
        # 写入授权数据
        winreg.SetValueEx(current_key, "LicenseData", 0, winreg.REG_BINARY, encrypted_data)
        winreg.SetValueEx(current_key, "LastUpdate", 0, winreg.REG_SZ, str(time.time()))
        winreg.SetValueEx(current_key, "MachineID", 0, winreg.REG_SZ, machine_id)
        
        winreg.CloseKey(current_key)
        
        print(f"[+] 授权已写入注册表: HKCU\\{registry_key}")
        print(f"[+] 到期时间: 2099-12-31 (永久)")
        print(f"[+] 机器码: {machine_id}")
        print(f"[+] 授权数据大小: {len(encrypted_data)} bytes")
        
        # 验证
        print(f"\n[*] 验证...")
        verify_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key, 0, winreg.KEY_READ)
        read_data = winreg.QueryValueEx(verify_key, "LicenseData")[0]
        winreg.CloseKey(verify_key)
        
        try:
            from cryptography.fernet import Fernet
            cipher2 = Fernet(base64.urlsafe_b64encode(key))
            decrypted = cipher2.decrypt(read_data).decode()
            print(f"[+] 验证成功: {decrypted}")
        except ImportError:
            print(f"[+] base64 验证: {base64.b64decode(read_data).decode()}")
        
        return True
        
    except Exception as e:
        print(f"[!] 写入注册表失败: {e}")
        return False


def verify_registry_license():
    """验证注册表中是否存在有效授权"""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\WXService\License", 0, winreg.KEY_READ)
        machine_id = winreg.QueryValueEx(key, "MachineID")[0]
        winreg.CloseKey(key)
        
        current_machine_id = generate_machine_id()
        if machine_id == current_machine_id:
            print(f"[+] 注册表授权存在且机器码匹配")
            return True
        else:
            print(f"[!] 机器码不匹配: 注册表={machine_id}, 当前={current_machine_id}")
            print(f"[!] 请重新运行此脚本")
            return False
    except FileNotFoundError:
        print(f"[-] 注册表中无授权信息")
        return False
    except Exception as e:
        print(f"[!] 读取注册表失败: {e}")
        return False


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="冰石微信闲鱼智能体 - 注册表授权预置工具")
    parser.add_argument("--verify", action="store_true", help="仅验证注册表授权状态")
    parser.add_argument("--remove", action="store_true", help="删除注册表授权")
    args = parser.parse_args()
    
    if args.remove:
        try:
            parent_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE", 0, winreg.KEY_ALL_ACCESS)
            winreg.DeleteKey(parent_key, r"WXService\License")
            winreg.DeleteKey(parent_key, r"WXService")
            winreg.CloseKey(parent_key)
            print("[+] 注册表授权已删除")
        except FileNotFoundError:
            print("[-] 注册表中无授权信息")
        except Exception as e:
            print(f"[!] 删除失败: {e} (可能需要管理员权限)")
        sys.exit(0)
    
    if args.verify:
        verify_registry_license()
        sys.exit(0)
    
    # 检查是否已存在
    if verify_registry_license():
        print("[*] 授权已存在，无需重新设置。使用 --remove 清除后重新设置")
        sys.exit(0)
    
    # 设置授权
    setup_registry_license()
