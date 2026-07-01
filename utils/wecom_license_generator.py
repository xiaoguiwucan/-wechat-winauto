"""
企业微信第三方API授权码生成和验证工具

授权码格式：{guid}_{encrypted_password}
- guid: 明文随机生成的UUID（32位十六进制字符串，带连字符）
- encrypted_password: 加密后的密码部分，包含校验信息
"""
import hashlib
import hmac
import json
import secrets
import uuid
from typing import Dict, Optional, Any, Tuple
from datetime import datetime


def generate_license_code(
    app_id: str,
    app_secret: str,
    guid: Optional[str] = None,
    expire_time: Optional[datetime] = None,
    expire_timestamp: Optional[int] = None,
    other_info: Optional[Dict[str, Any]] = None
) -> str:
    """
    生成授权码
    
    格式：{guid}_{encrypted_password}
    
    Args:
        app_id: 租户AppId
        app_secret: 租户AppSecret
        guid: 实例设备ID（UUID），如果为None则自动生成
        expire_time: 过期时间（datetime对象）
        expire_timestamp: 过期时间（时间戳），如果提供了expire_time则忽略此参数
        other_info: 其他校验辅助信息（JSON格式）
    
    Returns:
        授权码字符串，格式：{guid}_{encrypted_password}
    """
    # 生成或使用提供的guid
    if guid is None:
        guid = str(uuid.uuid4())
    
    # 确定过期时间戳
    if expire_timestamp is None:
        if expire_time is None:
            raise ValueError("必须提供expire_time或expire_timestamp")
        expire_timestamp = int(expire_time.timestamp())
    
    # 准备加密数据
    data_dict = {
        'app_id': app_id,
        'app_secret': app_secret,
        'guid': guid,
        'expire_time': expire_timestamp,
        'other_info': other_info or {}
    }
    
    # 将数据转换为JSON字符串
    data_json = json.dumps(data_dict, sort_keys=True, separators=(',', ':'))
    
    # 生成随机数据（8位）
    random_data = ''.join(secrets.choice('0123456789ABCDEF') for _ in range(8))
    
    # 生成时间戳哈希（4位）
    timestamp_hash = hashlib.sha256(str(expire_timestamp).encode()).hexdigest()[:4].upper()
    
    # 生成随机盐值（4位）
    random_salt = ''.join(secrets.choice('0123456789ABCDEF') for _ in range(4))
    
    # 将数据编码为十六进制（确保长度固定）
    data_hex = data_json.encode('utf-8').hex().upper()
    # 如果数据太长，使用哈希
    if len(data_hex) > 1000:
        data_hex = hashlib.sha256(data_json.encode('utf-8')).hexdigest().upper()
    
    # 生成校验码（使用HMAC-SHA256）
    checksum = _generate_secure_checksum({
        'random_data': random_data,
        'timestamp_hash': timestamp_hash,
        'random_salt': random_salt,
        'data_hex': data_hex
    }, random_salt)
    
    # 组合密码部分
    encrypted_password = f"{random_data}{timestamp_hash}{random_salt}{checksum}{data_hex}"
    
    # 组合完整授权码
    license_code = f"{guid}_{encrypted_password}"
    
    return license_code


def _generate_secure_checksum(data: dict, salt: str) -> str:
    """
    生成安全校验码（使用HMAC-SHA256）
    
    Args:
        data: 授权数据字典
        salt: 随机盐值
    
    Returns:
        8位校验码
    """
    # 将数据转换为排序后的字符串
    data_str = json.dumps(data, sort_keys=True, separators=(',', ':'))
    
    # 使用HMAC-SHA256生成校验码
    key = salt.encode('utf-8')
    message = data_str.encode('utf-8')
    
    hmac_obj = hmac.new(key, message, hashlib.sha256)
    hash_result = hmac_obj.hexdigest()
    
    # 确保返回8位校验码
    checksum = hash_result[:8].upper()
    if len(checksum) < 8:
        checksum = checksum.ljust(8, '0')
    
    return checksum


def parse_license_code(license_code: str) -> Dict[str, Any]:
    """
    解析授权码，返回解密后的信息
    
    Args:
        license_code: 授权码字符串
    
    Returns:
        包含app_id, app_secret, guid, expire_time, other_info的字典
    """
    try:
        # 分离guid和密码部分
        if '_' not in license_code:
            raise ValueError("授权码格式错误：缺少分隔符")
        
        parts = license_code.split('_', 1)
        if len(parts) != 2:
            raise ValueError("授权码格式错误：格式应为 guid_encrypted_password")
        
        guid, encrypted_password = parts
        
        # 验证guid格式（UUID格式）
        try:
            uuid.UUID(guid)
        except ValueError:
            raise ValueError("授权码格式错误：guid不是有效的UUID")
        
        # 解析密码部分
        if len(encrypted_password) < 24:
            raise ValueError("授权码格式错误：密码部分长度不足")
        
        # 提取各部分
        random_data = encrypted_password[0:8]
        timestamp_hash = encrypted_password[8:12]
        random_salt = encrypted_password[12:16]
        checksum = encrypted_password[16:24]
        data_hex = encrypted_password[24:]
        
        # 验证校验码
        expected_checksum = _generate_secure_checksum({
            'random_data': random_data,
            'timestamp_hash': timestamp_hash,
            'random_salt': random_salt,
            'data_hex': data_hex
        }, random_salt)
        
        if checksum != expected_checksum:
            raise ValueError("授权码校验失败：数据可能被篡改")
        
        # 解码数据
        try:
            # 尝试直接解码
            data_json = bytes.fromhex(data_hex).decode('utf-8')
        except (ValueError, UnicodeDecodeError):
            # 如果失败，可能是哈希值，无法还原原始数据
            raise ValueError("授权码数据损坏：无法解码数据部分")
        
        # 解析JSON数据
        data_dict = json.loads(data_json)
        
        # 验证guid是否匹配
        if data_dict.get('guid') != guid:
            raise ValueError("授权码验证失败：guid不匹配")
        
        return {
            'app_id': data_dict.get('app_id'),
            'app_secret': data_dict.get('app_secret'),
            'guid': guid,
            'expire_time': data_dict.get('expire_time'),
            'other_info': data_dict.get('other_info', {})
        }
        
    except Exception as e:
        if isinstance(e, ValueError):
            raise
        raise ValueError(f"授权码解析失败: {str(e)}")


def validate_license_code(license_code: str) -> Tuple[bool, Optional[str]]:
    """
    验证授权码有效性（格式、校验码）
    
    Args:
        license_code: 授权码字符串
    
    Returns:
        (是否有效, 错误信息)
    """
    try:
        parse_license_code(license_code)
        return True, None
    except ValueError as e:
        return False, str(e)


def is_license_expired(license_code: str) -> bool:
    """
    检查授权码是否过期
    
    Args:
        license_code: 授权码字符串
    
    Returns:
        True表示已过期，False表示未过期
    """
    try:
        data = parse_license_code(license_code)
        expire_timestamp = data.get('expire_time')
        
        if expire_timestamp is None:
            return True  # 如果没有过期时间，视为已过期
        
        current_timestamp = int(datetime.now().timestamp())
        return current_timestamp >= expire_timestamp
        
    except Exception:
        return True  # 解析失败视为已过期


def get_expire_time(license_code: str) -> Optional[int]:
    """
    获取授权码过期时间（时间戳）
    
    Args:
        license_code: 授权码字符串
    
    Returns:
        过期时间戳，如果解析失败返回None
    """
    try:
        data = parse_license_code(license_code)
        return data.get('expire_time')
    except Exception:
        return None


def extract_guid(license_code: str) -> Optional[str]:
    """
    提取授权码中的明文guid部分
    
    Args:
        license_code: 授权码字符串
    
    Returns:
        guid字符串，如果格式错误返回None
    """
    try:
        if '_' not in license_code:
            return None
        
        parts = license_code.split('_', 1)
        if len(parts) != 2:
            return None
        
        guid = parts[0]
        # 验证guid格式
        try:
            uuid.UUID(guid)
            return guid
        except ValueError:
            return None
            
    except Exception:
        return None

