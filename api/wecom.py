"""
企业微信API路由

提供企业微信回调接口、消息处理、配置管理等功能。
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session
import logging
import xml.etree.ElementTree as ET

from database.base import get_db
from schemas.wecom import (
    WeComCallbackConfig, WeComCallbackConfigInDB, WeComCallbackConfigUpdate,
    WeComTokenStatus, WeComConnectionTest, WeComMessageResponse,
    WeComSystemConfigInDB, WeComSystemConfigUpdate
)
from services.wecom_service import WeComService, get_wecom_service, ENCODING_AES_KEY
from utils.WXBizMsgCrypt import WXBizMsgCrypt
from utils.response import success_response, error_response
from core.dependencies import get_current_user, require_permission
from models.user import User
from utils.config_manager import get_config_manager

router = APIRouter()
logger = logging.getLogger(__name__)


# ==================== 辅助函数 ====================

def parse_xml_message(xml_str: str) -> dict:
    """
    解析企业微信XML消息
    
    Args:
        xml_str: XML字符串
    
    Returns:
        消息字典
    """
    try:
        root = ET.fromstring(xml_str)
        msg_dict = {}
        
        for child in root:
            msg_dict[child.tag] = child.text
        
        return msg_dict
        
    except Exception as e:
        logger.error(f"解析XML消息失败: {e}", exc_info=True)
        raise ValueError(f"解析XML消息失败: {e}")


# ==================== 回调接口 ====================

@router.get("/callback", response_class=PlainTextResponse, summary="企业微信回调URL验证")
async def wecom_callback_verify(
    msg_signature: str = Query(..., description="消息签名"),
    timestamp: str = Query(..., description="时间戳"),
    nonce: str = Query(..., description="随机数"),
    echostr: str = Query(..., description="加密的随机字符串"),
    db: Session = Depends(get_db)
):
    """
    企业微信回调URL验证接口（GET请求）
    
    当在企业微信后台配置回调URL时，企业微信会发送GET请求验证URL的有效性。
    
    步骤：
    1. 验证msg_signature签名
    2. 解密echostr参数
    3. 返回解密后的明文字符串
    
    Args:
        msg_signature: 企业微信加密签名
        timestamp: 时间戳
        nonce: 随机数
        echostr: 加密的随机字符串
    
    Returns:
        解密后的echostr明文（PlainText格式，不带引号）
    """
    try:
        logger.info(f"[企业微信回调] 收到URL验证请求 - timestamp={timestamp}, nonce={nonce}")
        
        # 从企业微信服务获取配置
        wecom_service = get_wecom_service(db)
        token = wecom_service.get_access_token()
        encoding_aes_key = wecom_service.config_manager.get_config(ENCODING_AES_KEY)
        corp_id = wecom_service._get_corpid()
        
        if not all([token, encoding_aes_key, corp_id]):
            logger.error("[企业微信回调] 回调配置不完整")
            raise HTTPException(status_code=500, detail="回调配置不完整")
        
        # 初始化加解密工具
        crypto = WXBizMsgCrypt(token, encoding_aes_key, corp_id)
        
        # 使用官方的VerifyURL方法验证并解密
        ret, reply_echostr = crypto.VerifyURL(msg_signature, timestamp, nonce, echostr)
        
        if ret != 0:
            logger.error(f"[企业微信回调] URL验证失败，错误码: {ret}")
            raise HTTPException(status_code=403, detail=f"URL验证失败，错误码: {ret}")
        
        # reply_echostr 是字节类型，需要解码
        if isinstance(reply_echostr, bytes):
            decrypted_msg = reply_echostr.decode('utf-8')
        else:
            decrypted_msg = reply_echostr
        
        logger.info(f"[企业微信回调] URL验证成功")
        
        # 返回解密后的明文（不能加引号，不能带BOM头，不能带换行符）
        return PlainTextResponse(content=decrypted_msg, media_type="text/plain")
        
    except HTTPException:
        raise
    except ValueError as e:
        logger.error(f"[企业微信回调] 验证失败: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"[企业微信回调] 验证异常: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="服务器内部错误")


@router.post("/callback", response_class=PlainTextResponse, summary="企业微信消息回调")
async def wecom_callback_message(
    request: Request,
    msg_signature: str = Query(..., description="消息签名"),
    timestamp: str = Query(..., description="时间戳"),
    nonce: str = Query(..., description="随机数"),
    db: Session = Depends(get_db)
):
    """
    企业微信消息回调接口（POST请求）
    
    接收企业微信推送的各类消息和事件，包括：
    - 文本消息
    - 图片消息
    - 语音消息
    - 视频消息
    - 位置消息
    - 链接消息
    - 各类事件（关注、取消关注、点击菜单等）
    
    处理流程：
    1. 验证msg_signature签名
    2. 解密消息体
    3. 解析消息内容
    4. 根据消息类型进行处理
    5. 返回响应（可以是空字符串、"success"或加密的回复消息）
    
    Args:
        request: FastAPI请求对象
        msg_signature: 消息签名
        timestamp: 时间戳
        nonce: 随机数
    
    Returns:
        响应内容（根据不同消息类型返回不同内容）
    """
    try:
        # 检查服务器授权状态（如果是服务器授权模式）
        from core.license_guard import require_inbound_capability
        if not require_inbound_capability(f"wecom.callback:{timestamp}"):
            return PlainTextResponse(content="success", media_type="text/plain")
        
        logger.info(f"[企业微信回调] 收到消息推送 - timestamp={timestamp}, nonce={nonce}")
        
        # 获取POST数据
        post_data = await request.body()
        post_data_str = post_data.decode('utf-8')
        
        logger.debug(f"[企业微信回调] POST数据: {post_data_str[:200]}...")
        
        # 从企业微信服务获取配置
        wecom_service = get_wecom_service(db)
        token = wecom_service.get_access_token()
        encoding_aes_key = wecom_service.config_manager.get_config(ENCODING_AES_KEY)
        corp_id = wecom_service._get_corpid()
        
        if not all([token, encoding_aes_key, corp_id]):
            logger.error("[企业微信回调] 回调配置不完整")
            # 即使配置不完整也要返回success，避免企业微信重试
            return PlainTextResponse(content="success", media_type="text/plain")
        
        # 初始化加解密工具
        crypto = WXBizMsgCrypt(token, encoding_aes_key, corp_id)
        
        # 使用官方的DecryptMsg方法解密并验证消息
        ret, xml_content = crypto.DecryptMsg(post_data_str, msg_signature, timestamp, nonce)
        
        if ret != 0:
            logger.error(f"[企业微信回调] 消息解密失败，错误码: {ret}")
            # 即使解密失败也要返回success，避免企业微信重试
            return PlainTextResponse(content="success", media_type="text/plain")
        
        # xml_content 是字节类型，需要解码
        if isinstance(xml_content, bytes):
            decrypted_msg = xml_content.decode('utf-8')
        else:
            decrypted_msg = xml_content
        
        logger.info(f"[企业微信回调] 消息解密成功")
        logger.debug(f"[企业微信回调] 消息内容: {decrypted_msg[:500]}...")
        
        # 解析XML消息
        msg_dict = parse_xml_message(decrypted_msg)
        
        msg_type = msg_dict.get('MsgType', '')
        logger.info(f"[企业微信回调] 消息类型: {msg_type}")
        
        # 根据消息类型进行处理
        reply_msg = None
        
        if msg_type == 'text':
            # 处理文本消息
            reply_msg = await handle_text_message(msg_dict, db)
        elif msg_type == 'image':
            # 处理图片消息
            reply_msg = await handle_image_message(msg_dict, db)
        elif msg_type == 'voice':
            # 处理语音消息
            reply_msg = await handle_voice_message(msg_dict, db)
        elif msg_type == 'video':
            # 处理视频消息
            reply_msg = await handle_video_message(msg_dict, db)
        elif msg_type == 'location':
            # 处理位置消息
            reply_msg = await handle_location_message(msg_dict, db)
        elif msg_type == 'link':
            # 处理链接消息
            reply_msg = await handle_link_message(msg_dict, db)
        elif msg_type == 'event':
            # 处理事件
            reply_msg = await handle_event(msg_dict, db)
        else:
            logger.warning(f"[企业微信回调] 未知消息类型: {msg_type}")
        
        # 如果有回复消息，则加密并返回
        if reply_msg:
            # 使用官方的EncryptMsg方法加密回复消息
            ret, encrypt_xml = crypto.EncryptMsg(reply_msg, nonce)
            
            if ret != 0:
                logger.error(f"[企业微信回调] 加密回复消息失败，错误码: {ret}")
                return PlainTextResponse(content="success", media_type="text/plain")
            
            logger.info(f"[企业微信回调] 返回加密回复消息")
            return Response(content=encrypt_xml, media_type="application/xml")
        else:
            # 没有回复消息，返回success
            logger.info(f"[企业微信回调] 返回success")
            return PlainTextResponse(content="success", media_type="text/plain")
        
    except Exception as e:
        logger.error(f"[企业微信回调] 处理消息异常: {e}", exc_info=True)
        # 即使处理异常也要返回success，避免企业微信重试
        return PlainTextResponse(content="success", media_type="text/plain")


# ==================== 消息处理函数 ====================

async def handle_text_message(msg_dict: dict, db: Session) -> Optional[str]:
    """
    处理文本消息
    
    Args:
        msg_dict: 消息字典
        db: 数据库会话
    
    Returns:
        回复消息内容（XML格式），如果不需要回复则返回None
    """
    try:
        from_user = msg_dict.get('FromUserName', '')
        content = msg_dict.get('Content', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的文本消息: {content}")
        
        # TODO: 这里可以接入智能回复系统
        # 暂时简单回复
        # reply_content = f"收到您的消息：{content}"
        
        # 构造文本回复消息XML
        # to_user = msg_dict.get('FromUserName', '')
        # from_user = msg_dict.get('ToUserName', '')
        # create_time = int(time.time())
        
        # reply_xml = f"""<xml>
        # <ToUserName><![CDATA[{to_user}]]></ToUserName>
        # <FromUserName><![CDATA[{from_user}]]></FromUserName>
        # <CreateTime>{create_time}</CreateTime>
        # <MsgType><![CDATA[text]]></MsgType>
        # <Content><![CDATA[{reply_content}]]></Content>
        # </xml>"""
        
        # return reply_xml
        
        # 暂时不回复，只记录
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理文本消息失败: {e}", exc_info=True)
        return None


async def handle_image_message(msg_dict: dict, db: Session) -> Optional[str]:
    """处理图片消息"""
    try:
        from_user = msg_dict.get('FromUserName', '')
        pic_url = msg_dict.get('PicUrl', '')
        media_id = msg_dict.get('MediaId', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的图片消息 - PicUrl: {pic_url}, MediaId: {media_id}")
        
        # TODO: 处理图片消息
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理图片消息失败: {e}", exc_info=True)
        return None


async def handle_voice_message(msg_dict: dict, db: Session) -> Optional[str]:
    """处理语音消息"""
    try:
        from_user = msg_dict.get('FromUserName', '')
        media_id = msg_dict.get('MediaId', '')
        format_type = msg_dict.get('Format', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的语音消息 - MediaId: {media_id}, Format: {format_type}")
        
        # TODO: 处理语音消息
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理语音消息失败: {e}", exc_info=True)
        return None


async def handle_video_message(msg_dict: dict, db: Session) -> Optional[str]:
    """处理视频消息"""
    try:
        from_user = msg_dict.get('FromUserName', '')
        media_id = msg_dict.get('MediaId', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的视频消息 - MediaId: {media_id}")
        
        # TODO: 处理视频消息
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理视频消息失败: {e}", exc_info=True)
        return None


async def handle_location_message(msg_dict: dict, db: Session) -> Optional[str]:
    """处理位置消息"""
    try:
        from_user = msg_dict.get('FromUserName', '')
        location_x = msg_dict.get('Location_X', '')
        location_y = msg_dict.get('Location_Y', '')
        label = msg_dict.get('Label', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的位置消息 - X: {location_x}, Y: {location_y}, Label: {label}")
        
        # TODO: 处理位置消息
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理位置消息失败: {e}", exc_info=True)
        return None


async def handle_link_message(msg_dict: dict, db: Session) -> Optional[str]:
    """处理链接消息"""
    try:
        from_user = msg_dict.get('FromUserName', '')
        title = msg_dict.get('Title', '')
        url = msg_dict.get('Url', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的链接消息 - Title: {title}, Url: {url}")
        
        # TODO: 处理链接消息
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理链接消息失败: {e}", exc_info=True)
        return None


async def handle_event(msg_dict: dict, db: Session) -> Optional[str]:
    """处理事件"""
    try:
        from_user = msg_dict.get('FromUserName', '')
        event = msg_dict.get('Event', '')
        event_key = msg_dict.get('EventKey', '')
        
        logger.info(f"[企业微信] 收到用户 {from_user} 的事件 - Event: {event}, EventKey: {event_key}")
        
        if event == 'subscribe':
            # 关注事件
            logger.info(f"[企业微信] 用户 {from_user} 关注了应用")
            # TODO: 处理关注事件
            
        elif event == 'unsubscribe':
            # 取消关注事件
            logger.info(f"[企业微信] 用户 {from_user} 取消关注了应用")
            # TODO: 处理取消关注事件
            
        elif event == 'click':
            # 菜单点击事件
            logger.info(f"[企业微信] 用户 {from_user} 点击了菜单 - EventKey: {event_key}")
            # TODO: 处理菜单点击事件
            
        elif event == 'view':
            # 菜单跳转链接事件
            logger.info(f"[企业微信] 用户 {from_user} 点击了菜单链接 - EventKey: {event_key}")
            # TODO: 处理菜单跳转事件
            
        else:
            logger.warning(f"[企业微信] 未知事件类型: {event}")
        
        return None
        
    except Exception as e:
        logger.error(f"[企业微信] 处理事件失败: {e}", exc_info=True)
        return None


@router.get("/config/system", response_model=dict, summary="获取企业微信系统配置")
async def get_system_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取企业微信系统配置"""
    try:
        service = get_wecom_service(db)
        config = service.get_system_config()
        
        if config:
            return success_response(data=config.dict(), message="获取系统配置成功")
        else:
            return error_response(message="获取系统配置失败")
        
    except Exception as e:
        logger.error(f"获取系统配置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取系统配置失败")


@router.post("/config/system", response_model=dict, summary="更新企业微信系统配置")
async def update_system_config(
    config: WeComSystemConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """更新企业微信系统配置"""
    try:
        service = get_wecom_service(db)
        updated_config = service.update_system_config(config)
        
        if updated_config:
            logger.info(f"用户 {current_user.username} 更新了企业微信系统配置")
            return success_response(data=updated_config.dict(), message="更新系统配置成功")
        else:
            return error_response(message="更新系统配置失败")
        
    except Exception as e:
        logger.error(f"更新系统配置失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="更新系统配置失败")


# ==================== 企业微信服务管理接口 ====================

@router.get("/token/status", response_model=dict, summary="获取访问令牌状态")
async def get_token_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """获取企业微信访问令牌状态"""
    try:
        service = get_wecom_service(db)
        status = service.get_token_status()
        
        return success_response(data=status, message="获取令牌状态成功")
        
    except Exception as e:
        logger.error(f"获取令牌状态失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="获取令牌状态失败")


@router.post("/token/refresh", response_model=dict, summary="刷新访问令牌")
async def refresh_token(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:write"))
):
    """强制刷新企业微信访问令牌"""
    try:
        service = get_wecom_service(db)
        token = service.refresh_access_token()
        
        if token:
            logger.info(f"用户 {current_user.username} 刷新了企业微信访问令牌")
            return success_response(
                data={"access_token": token},
                message="刷新令牌成功"
            )
        else:
            return error_response(message="刷新令牌失败，请检查企业微信配置")
        
    except Exception as e:
        logger.error(f"刷新令牌失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="刷新令牌失败")


@router.post("/test", response_model=dict, summary="测试企业微信连接")
async def test_connection(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system:read"))
):
    """测试企业微信连接"""
    try:
        service = get_wecom_service(db)
        result = service.test_connection()
        
        logger.info(f"用户 {current_user.username} 测试企业微信连接 - 结果: {result['success']}")
        
        if result["success"]:
            return success_response(data=result, message=result["message"])
        else:
            return error_response(data=result, message=result["message"])
        
    except Exception as e:
        logger.error(f"测试连接失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="测试连接失败")


