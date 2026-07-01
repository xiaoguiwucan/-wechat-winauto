#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
授权管理模块
包含授权码验证、处理和管理功能
"""

import winreg
import json
import base64
import hashlib
import time
import os
import platform
import uuid
import subprocess
from typing import Dict, List, Tuple, Optional


def generate_machine_id() -> str:
    """
    生成机器唯一标识（新版本 - 只使用稳定硬件信息）
    
    Returns:
        16位十六进制机器码
    """
    try:
        # 收集相对稳定的硬件信息（排除易变化的信息）
        stable_info_parts = [
            get_cpu_info(),
            get_motherboard_info(),
            # get_mac_address(),
            # get_system_info(),
            get_bios_info()
        ]
        
        # 组合并哈希
        combined = "|".join(stable_info_parts)
        machine_hash = hashlib.sha256(combined.encode()).hexdigest()
        
        return machine_hash[:16].upper()  # 返回16位大写十六进制
        
    except Exception as e:
        # 降级方案：使用基本系统信息
        fallback_info = f"{platform.system()}{platform.release()}{uuid.getnode()}"
        return hashlib.sha256(fallback_info.encode()).hexdigest()[:16].upper()

def get_cpu_info() -> str:
    """获取CPU信息"""
    try:
        # 尝试使用WMI获取详细信息
        try:
            import wmi
            c = wmi.WMI()
            cpu = c.Win32_Processor()[0]
            return f"{cpu.Name}_{cpu.NumberOfCores}_{cpu.MaxClockSpeed}"
        except ImportError:
            pass
        
        # 备选方案：使用platform模块
        return platform.processor()
    except Exception as e:
        return f"CPU_Unknown_{e}"


def get_motherboard_info() -> str:
    """获取主板信息"""
    try:
        # 尝试使用WMI获取详细信息
        try:
            import wmi
            c = wmi.WMI()
            board = c.Win32_BaseBoard()[0]
            return f"{board.Manufacturer}_{board.Product}_{board.SerialNumber}"
        except ImportError:
            pass
        
        # 备选方案：使用系统命令
        if platform.system() == "Windows":
            try:
                result = subprocess.run(['wmic', 'baseboard', 'get', 'Manufacturer,Product,SerialNumber'], 
                                     capture_output=True, text=True, shell=True)
                if result.returncode == 0:
                    lines = result.stdout.strip().split('\n')
                    if len(lines) >= 2:
                        parts = lines[1].strip().split()
                        if len(parts) >= 3:
                            return f"{parts[0]}_{parts[1]}_{parts[2]}"
            except:
                pass
        
        return "Motherboard_Unknown"
    except Exception as e:
        return f"Motherboard_Unknown_{e}"


def get_disk_info() -> str:
    """获取磁盘信息"""
    try:
        # 尝试使用psutil获取详细信息
        try:
            import psutil
            disk = psutil.disk_usage('/')
            return f"{disk.total}_{disk.free}"
        except ImportError:
            pass
        
        # 备选方案：使用系统命令
        if platform.system() == "Windows":
            try:
                result = subprocess.run(['wmic', 'logicaldisk', 'get', 'Size,FreeSpace'], 
                                     capture_output=True, text=True, shell=True)
                if result.returncode == 0:
                    lines = result.stdout.strip().split('\n')
                    if len(lines) >= 2:
                        parts = lines[1].strip().split()
                        if len(parts) >= 2:
                            return f"{parts[0]}_{parts[1]}"
            except:
                pass
        
        return "Disk_Unknown"
    except Exception as e:
        return f"Disk_Unknown_{e}"


def get_mac_address() -> str:
    """获取MAC地址"""
    try:
        # 尝试使用psutil获取详细信息
        try:
            import psutil
            interfaces = psutil.net_if_addrs()
            for interface, addresses in interfaces.items():
                for addr in addresses:
                    if addr.family == psutil.AF_LINK:
                        return addr.address
        except ImportError:
            pass
        
        # 备选方案：使用uuid模块
        return str(uuid.getnode())
    except Exception as e:
        return f"MAC_Unknown_{e}"


def get_system_info() -> str:
    """获取系统信息"""
    try:
        system = platform.system()
        release = platform.release()
        version = platform.version()
        machine = platform.machine()
        processor = platform.processor()
        
        return f"{system}_{release}_{version}_{machine}_{processor}"
    except Exception as e:
        return f"System_Unknown_{e}"


def get_bios_info() -> str:
    """获取BIOS信息"""
    try:
        if platform.system() == "Windows":
            try:
                result = subprocess.run(['wmic', 'bios', 'get', 'Manufacturer,Version,ReleaseDate'], 
                                     capture_output=True, text=True, shell=True)
                if result.returncode == 0:
                    lines = result.stdout.strip().split('\n')
                    if len(lines) >= 2:
                        parts = lines[1].strip().split()
                        if len(parts) >= 3:
                            return f"{parts[0]}_{parts[1]}_{parts[2]}"
            except:
                pass
        
        return "BIOS_Unknown"
    except Exception as e:
        return f"BIOS_Unknown_{e}"


class RegistryLicenseStorage:
    """注册表授权存储类"""
    
    def __init__(self):
        # 使用 HKEY_CURRENT_USER，无需管理员权限
        self.registry_key = r"SOFTWARE\WXService\License"
        self.ensure_registry_key()
    
    def ensure_registry_key(self) -> bool:
        """确保注册表键存在"""
        try:
            current_key = winreg.HKEY_CURRENT_USER
            key_parts = self.registry_key.split('\\')
            
            for part in key_parts:
                try:
                    current_key = winreg.OpenKey(current_key, part, 0, winreg.KEY_ALL_ACCESS)
                except:
                    current_key = winreg.CreateKey(current_key, part)
            
            winreg.CloseKey(current_key)
            return True
        except Exception as e:
            print(f"创建注册表键失败: {e}")
            return False
    
    def save_license(self, expiry_time: float, machine_id: str) -> bool:
        """保存授权信息到注册表"""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_WRITE)
            
            # 准备数据
            data = {
                'expiry_time': expiry_time,
                'machine_id': machine_id,
                'created_time': time.time(),
                'version': '1.0'
            }
            
            # 加密数据
            encrypted_data = self.encrypt_data(json.dumps(data))
            
            # 存储到注册表
            winreg.SetValueEx(key, "LicenseData", 0, winreg.REG_BINARY, encrypted_data)
            winreg.SetValueEx(key, "LastUpdate", 0, winreg.REG_SZ, str(time.time()))
            winreg.SetValueEx(key, "MachineID", 0, winreg.REG_SZ, machine_id)
            
            winreg.CloseKey(key)
            return True
            
        except Exception as e:
            print(f"保存授权信息失败: {e}")
            return False
    
    def read_license(self) -> Optional[Dict]:
        """从注册表读取授权信息"""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_READ)
            
            encrypted_data = winreg.QueryValueEx(key, "LicenseData")[0]
            winreg.CloseKey(key)
            
            decrypted_data = self.decrypt_data(encrypted_data)
            return json.loads(decrypted_data)
            
        except Exception as e:
            print(f"读取授权信息失败: {e}")
            return None
    
    def has_local_license(self) -> bool:
        """检查是否有本地授权"""
        return self.read_license() is not None
    
    def get_current_expiry_time(self) -> float:
        """获取当前到期时间"""
        license_data = self.read_license()
        if license_data:
            return license_data.get('expiry_time', 0)
        return 0
    
    def read_current_expiry(self) -> float:
        """读取当前到期时间"""
        return self.get_current_expiry_time()
    
    def update_license_expiry(self, new_expiry: float, fallback_machine_id: str = None) -> bool:
        """更新授权到期时间"""
        license_data = self.read_license()
        if license_data:
            license_data['expiry_time'] = new_expiry
            license_data['last_update'] = time.time()
            
            # 重新保存
            machine_id = license_data.get('machine_id', '')
            return self.save_license(new_expiry, machine_id)
        else:
            # 如果无法读取原有license数据，且提供了fallback_machine_id，则创建新的license
            if fallback_machine_id:
                return self.save_license(new_expiry, fallback_machine_id)
        return False
    
    def is_license_used(self, license_key: str) -> bool:
        """检查授权码是否已被使用"""
        used_licenses = self.load_used_licenses()
        return license_key in used_licenses
    
    def mark_license_used(self, license_key: str) -> bool:
        """标记授权码为已使用"""
        used_licenses = self.load_used_licenses()
        if license_key not in used_licenses:
            used_licenses.append(license_key)
            return self.save_used_licenses(used_licenses)
        return True
    
    def load_used_licenses(self) -> List[str]:
        """加载已使用的授权码列表"""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_READ)
            
            encrypted_data = winreg.QueryValueEx(key, "UsedLicenses")[0]
            winreg.CloseKey(key)
            
            decrypted_data = self.decrypt_data(encrypted_data)
            return json.loads(decrypted_data)
        except:
            return []
    
    def save_used_licenses(self, used_licenses: List[str]) -> bool:
        """保存已使用的授权码列表"""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_WRITE)
            
            encrypted_data = self.encrypt_data(json.dumps(used_licenses))
            winreg.SetValueEx(key, "UsedLicenses", 0, winreg.REG_BINARY, encrypted_data)
            
            winreg.CloseKey(key)
            return True
        except:
            return False
    
    def encrypt_data(self, data: str) -> bytes:
        """加密数据"""
        try:
            machine_id = self.get_machine_id_for_encryption()
            key = hashlib.sha256(machine_id.encode()).digest()[:32]
            
            from cryptography.fernet import Fernet
            cipher = Fernet(base64.urlsafe_b64encode(key))
            return cipher.encrypt(data.encode())
        except ImportError:
            # 如果没有cryptography库，使用简单编码
            return base64.b64encode(data.encode())
        except Exception:
            # 降级方案：简单编码
            return base64.b64encode(data.encode())
    
    def decrypt_data(self, encrypted_data: bytes) -> str:
        """解密数据"""
        try:
            machine_id = self.get_machine_id_for_encryption()
            key = hashlib.sha256(machine_id.encode()).digest()[:32]
            
            from cryptography.fernet import Fernet
            cipher = Fernet(base64.urlsafe_b64encode(key))
            return cipher.decrypt(encrypted_data).decode()
        except ImportError:
            # 如果没有cryptography库，使用简单解码
            try:
                return base64.b64decode(encrypted_data).decode()
            except:
                return "{}"
        except Exception:
            # 降级方案：简单解码
            try:
                return base64.b64decode(encrypted_data).decode()
            except:
                return "{}"
    
    def get_machine_id_for_encryption(self) -> str:
        """获取用于加密的机器标识"""
        system_info = platform.system() + platform.release()
        machine_guid = str(uuid.getnode())
        return f"{system_info}_{machine_guid}"
    
    def get_license_info(self) -> Optional[Dict]:
        """获取授权信息"""
        license_data = self.read_license()
        if not license_data:
            return None
        
        current_time = time.time()
        expiry_time = license_data.get('expiry_time', 0)
        remaining_time = expiry_time - current_time
        
        return {
            'machine_id': license_data.get('machine_id', ''),
            'created_time': license_data.get('created_time', 0),
            'expiry_time': expiry_time,
            'remaining_days': int(remaining_time / (24 * 3600)),
            'remaining_hours': int((remaining_time % (24 * 3600)) / 3600),
            'is_expired': current_time > expiry_time,
            'last_update': license_data.get('last_update', 0)
        }
    
    def delete_license(self) -> bool:
        """删除授权信息"""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.registry_key, 0, winreg.KEY_WRITE)
            
            # 删除所有授权相关的注册表值
            try:
                winreg.DeleteValue(key, "LicenseData")
            except FileNotFoundError:
                pass  # 值不存在，忽略
            
            try:
                winreg.DeleteValue(key, "LastUpdate")
            except FileNotFoundError:
                pass  # 值不存在，忽略
            
            try:
                winreg.DeleteValue(key, "MachineID")
            except FileNotFoundError:
                pass  # 值不存在，忽略
            
            winreg.CloseKey(key)
            return True
            
        except Exception as e:
            print(f"删除授权信息失败: {e}")
            return False


class LicenseValidator:
    """授权码验证器"""
    
    def __init__(self):
        self.storage = RegistryLicenseStorage()
    
    def verify_license_format(self, license_key: str) -> Tuple[bool, str]:
        """
        验证安全授权码格式（新版本）
        
        Args:
            license_key: 授权码
        
        Returns:
            (是否有效, 错误信息)
        """
        try:
            parts = license_key.split('-')
            if len(parts) != 8:
                return False, "授权码格式错误：应该是8组4位字符"
            
            # 重新组合授权码数据
            license_data = ''.join(parts)
            if len(license_data) != 32:
                return False, "授权码数据长度错误"
            
            # 提取各部分
            random_data = license_data[0:8]
            timestamp_hash = license_data[8:12]
            random_salt = license_data[12:16]
            checksum = license_data[16:24]
            duration_hex = license_data[24:28]
            latest_use_hex = license_data[28:32]
            
            # 验证基本格式
            if not all(c in '0123456789ABCDEF' for c in license_data):
                return False, "授权码包含无效字符"
            
            # 验证HMAC校验码（绑定时长与最晚使用日期，防篡改）
            try:
                import json as _json
                import hmac as _hmac
                data = _json.dumps({
                    'random_data': random_data,
                    'timestamp_hash': timestamp_hash,
                    'random_salt': random_salt,
                    'duration_hex': duration_hex,
                    'latest_use_hex': latest_use_hex
                }, sort_keys=True, separators=(',', ':'))
                key = random_salt.encode('utf-8')
                message = data.encode('utf-8')
                expected = _hmac.new(key, message, hashlib.sha256).hexdigest()[:8].upper()
                if checksum != expected:
                    return False, "授权码校验失败：数据可能被篡改"
            except Exception as e:
                return False, f"授权码校验异常：{e}"
            
            return True, "格式与校验通过（安全授权码）"
            
        except Exception as e:
            return False, f"授权码解析失败：{e}"
    
    def generate_checksum(self, auth_type: int, duration: int, validity_seconds: int, salt: str) -> str:
        """生成校验码（使用原始数值）"""
        data = f"{auth_type}{duration}{validity_seconds}{salt}"
        hash_result = hashlib.md5(data.encode()).hexdigest()
        return hash_result[:4].upper()
    
    def generate_checksum_from_strings(self, auth_type_str: str, duration_str: str, validity_str: str, salt: str) -> str:
        """
        生成安全校验码（使用HMAC-SHA256）
        
        Args:
            auth_type_str: 授权类型字符串
            duration_str: 授权时长字符串
            validity_str: 授权码有效期字符串
            salt: 随机盐值
        
        Returns:
            8位校验码
        """
        import hmac
        
        # 将数据转换为排序后的字符串
        data = f"{auth_type_str}{duration_str}{validity_str}{salt}"
        
        # 使用HMAC-SHA256生成校验码
        key = salt.encode('utf-8')
        message = data.encode('utf-8')
        
        hmac_obj = hmac.new(key, message, hashlib.sha256)
        hash_result = hmac_obj.hexdigest()
        
        # 返回前8位作为校验码
        return hash_result[:8].upper()
    
    def verify_license_timing(self, license_key: str) -> Tuple[bool, str]:
        """
        验证安全授权码时效（新版本）
        
        Args:
            license_key: 授权码
        
        Returns:
            (是否有效, 错误信息)
        """
        try:
            parts = license_key.split('-')
            license_data = ''.join(parts)
            
            if len(license_data) != 32:
                return False, "授权码格式错误"
            
            # 解析“最晚使用日期”（第29-32位，以2020-01-01为基准的天数，0000表示不限制）
            latest_use_hex = license_data[28:32]
            if all(c in '0123456789ABCDEF' for c in latest_use_hex) and latest_use_hex != '0000':
                try:
                    import datetime
                    base_date = datetime.datetime(2020, 1, 1)
                    delta_days = int(latest_use_hex, 16)
                    latest_use_dt = base_date + datetime.timedelta(days=delta_days)
                    # 比较当前日期是否超过最晚使用日期（按天比较）
                    today = datetime.datetime.now().date()
                    if today > latest_use_dt.date():
                        return False, f"授权码已超过最晚使用日期（{latest_use_dt.strftime('%Y-%m-%d')}），无法使用"
                except Exception:
                    # 若解析失败，视为格式错误
                    return False, "授权码最晚使用日期解析失败"
            
            # 其他时效仍需结合本地/数据库信息进行验证
            return True, "时效验证通过"
            
        except Exception as e:
            return False, f"时效验证失败：{e}"
    
    def process_license(self, license_key: str) -> Tuple[bool, str]:
        """
        处理授权码（首次使用或续期）
        
        Args:
            license_key: 授权码
        
        Returns:
            (是否成功, 消息)
        """
        # 1. 检查是否已被使用
        if self.storage.is_license_used(license_key):
            return False, "此授权码已被使用，无法重复使用"
        
        # 2. 验证授权码格式
        format_result = self.verify_license_format(license_key)
        if not format_result[0]:
            return format_result
        
        # 3. 验证授权码时效
        timing_result = self.verify_license_timing(license_key)
        if not timing_result[0]:
            return timing_result
        
        # 4. 处理授权码
        # 检查是否有可读取的本地授权信息
        local_license = self.storage.read_license()
        if local_license and self.storage.has_local_license():
            # 有有效的本地授权，进行续期
            return self.process_renewal_license(license_key)
        else:
            # 没有本地授权或授权信息损坏，按首次使用处理
            print("调试信息: 检测到无本地授权或授权信息损坏，按首次使用处理")
            return self.process_first_time_license(license_key)
    
    def process_renewal_license(self, license_key: str) -> Tuple[bool, str]:
        """
        处理续期授权码（新版本）
        
        Args:
            license_key: 授权码
        
        Returns:
            (是否成功, 消息)
        """
        try:
            # 从授权码中提取授权信息
            parts = license_key.split('-')
            if len(parts) != 8:
                return False, "授权码格式错误"
            
            license_data = ''.join(parts)
            if len(license_data) != 32:
                return False, "授权码长度错误"
            
            # 提取授权时长信息（第25-28位）
            duration_hex = license_data[24:28]
            
            try:
                # 解析授权时长
                duration_int = int(duration_hex, 16)
                auth_type = duration_int // 1000  # 第一位是授权类型
                duration_days = duration_int % 1000  # 后三位是天数
                
                print(f"调试信息: duration_hex={duration_hex}, duration_int={duration_int}, auth_type={auth_type}, duration_days={duration_days}")
                
            except ValueError:
                # 如果解析失败，使用默认值
                auth_type = 1
                duration_days = 30
                print(f"调试信息: 解析失败，使用默认值: auth_type={auth_type}, duration_days={duration_days}")
            
            # 读取当前到期时间（从加密存储中读取）
            current_expiry = self.storage.read_current_expiry()
            current_time = time.time()
            
            # 计算续期时长
            duration_seconds = duration_days * 24 * 3600
            
            # 计算新的到期时间
            if current_expiry == 0 or current_time > current_expiry:
                # 如果无法读取到期时间或已过期：从当前时间开始计算
                new_expiry = current_time + duration_seconds
                print(f"调试信息: 授权信息损坏或已过期，从当前时间开始计算新到期时间")
            else:
                # 未过期：在现有时间基础上叠加
                new_expiry = current_expiry + duration_seconds
                print(f"调试信息: 在现有到期时间基础上叠加")
            
            # 获取当前机器码
            current_machine_id = generate_machine_id()
            
            # 更新本地授权信息（保存到加密存储）
            if self.storage.update_license_expiry(new_expiry, current_machine_id):
                # 标记授权码为已使用
                self.storage.mark_license_used(license_key)
                
                # 计算剩余天数
                remaining_days = int((new_expiry - current_time) / (24 * 3600))
                
                return True, f"续期成功，新到期时间：{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(new_expiry))}，剩余{remaining_days}天"
            else:
                return False, "续期失败：无法更新授权信息"
                
        except Exception as e:
            return False, f"续期处理失败：{e}"
    
    def process_first_time_license(self, license_key: str) -> Tuple[bool, str]:
        """
        处理首次使用授权码（新版本）
        
        Args:
            license_key: 授权码
        
        Returns:
            (是否成功, 消息)
        """
        try:
            # 从授权码中提取授权信息
            parts = license_key.split('-')
            if len(parts) != 8:
                return False, "授权码格式错误"
            
            license_data = ''.join(parts)
            if len(license_data) != 32:
                return False, "授权码长度错误"
            
            # 提取授权时长信息（第25-28位）
            duration_hex = license_data[24:28]
            
            try:
                # 解析授权时长
                duration_int = int(duration_hex, 16)
                auth_type = duration_int // 1000  # 第一位是授权类型
                duration_days = duration_int % 1000  # 后三位是天数
                
                print(f"调试信息: duration_hex={duration_hex}, duration_int={duration_int}, auth_type={auth_type}, duration_days={duration_days}")
                
            except ValueError:
                # 如果解析失败，使用默认值
                auth_type = 1
                duration_days = 30
                print(f"调试信息: 解析失败，使用默认值: auth_type={auth_type}, duration_days={duration_days}")
            
            # 生成机器码
            machine_id = generate_machine_id()
            
            # 计算到期时间
            current_time = time.time()
            expiry_time = current_time + (duration_days * 24 * 3600)
            
            # 保存授权信息到加密存储
            if self.storage.save_license(expiry_time, machine_id):
                # 标记授权码为已使用
                self.storage.mark_license_used(license_key)
                
                # 计算剩余天数
                remaining_days = int((expiry_time - current_time) / (24 * 3600))
                
                return True, f"授权成功，到期时间：{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(expiry_time))}，剩余{remaining_days}天"
            else:
                return False, "授权失败：无法保存授权信息"
                
        except Exception as e:
            return False, f"授权处理失败：{e}"
    
    def verify_license_on_startup(self) -> Tuple[bool, str]:
        """
        软件启动时的完整授权验证
        
        Returns:
            (是否有效, 消息)
        """
        try:
            # 1. 检查本地是否有授权信息
            if not self.storage.has_local_license():
                return False, "未找到授权信息，请输入授权码"
            
            # 2. 读取本地授权信息
            local_license = self.storage.read_license()
            if not local_license:
                return False, "授权信息损坏，请重新输入授权码"
            
            # 3. 验证机器码匹配
            current_machine_id = generate_machine_id()
            stored_machine_id = local_license.get('machine_id', '')
            
            if current_machine_id != stored_machine_id:
                # 机器ID不匹配，清除旧的授权信息，让用户重新输入
                self.storage.delete_license()
                return False, "授权信息无效（机器ID不匹配），已清除旧授权信息，请重新输入授权码"
            
            # 4. 验证软件是否过期
            current_time = time.time()
            expiry_time = local_license.get('expiry_time', 0)
            
            if current_time > expiry_time:
                return False, "软件授权已过期，请输入新的授权码"
            
            # 5. 显示剩余时间
            remaining_time = expiry_time - current_time
            days_remaining = int(remaining_time / (24 * 3600))
            hours_remaining = int((remaining_time % (24 * 3600)) / 3600)
            
            return True, f"授权有效，剩余时间：{days_remaining}天{hours_remaining}小时"
            
        except Exception as e:
            return False, "授权验证失败，请重新输入授权码"
    
    def get_license_status(self) -> str:
        """获取授权状态"""
        if not self.storage.has_local_license():
            return "未授权"
        
        license_data = self.storage.read_license()
        if not license_data:
            return "授权信息损坏"
        
        current_time = time.time()
        expiry_time = license_data.get('expiry_time', 0)
        
        if current_time > expiry_time:
            return "已过期"
        
        remaining_time = expiry_time - current_time
        days_remaining = int(remaining_time / (24 * 3600))
        
        return f"有效，剩余{days_remaining}天"
    
    def get_license_info(self) -> Optional[Dict]:
        """获取授权信息"""
        return self.storage.get_license_info()


class LicenseManager:
    """授权管理器"""
    
    def __init__(self):
        self.validator = LicenseValidator()
        self.storage = self.validator.storage
    
    def verify_license_on_startup(self) -> Tuple[bool, str]:
        """软件启动时的完整授权验证"""
        return self.validator.verify_license_on_startup()
    
    def process_license(self, license_key: str) -> Tuple[bool, str]:
        """处理授权码"""
        return self.validator.process_license(license_key)
    
    def check_license_status(self) -> str:
        """检查授权状态"""
        return self.validator.get_license_status()
    
    def get_license_info(self) -> Optional[Dict]:
        """获取授权信息"""
        return self.validator.get_license_info()
