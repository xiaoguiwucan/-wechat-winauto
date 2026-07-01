"""
企业微信相关的数据模型
"""

from typing import Optional, Dict, Any
from pydantic import BaseModel, Field


class WeComCallbackVerify(BaseModel):
    """企业微信回调URL验证参数"""
    msg_signature: str = Field(..., description="企业微信加密签名")
    timestamp: str = Field(..., description="时间戳")
    nonce: str = Field(..., description="随机数")
    echostr: str = Field(..., description="加密的随机字符串")


class WeComMessage(BaseModel):
    """企业微信消息基类"""
    ToUserName: str = Field(..., description="企业微信CorpID")
    FromUserName: str = Field(..., description="成员UserID")
    CreateTime: int = Field(..., description="消息创建时间")
    MsgType: str = Field(..., description="消息类型")
    AgentID: Optional[str] = Field(None, description="企业应用的id")


class WeComTextMessage(WeComMessage):
    """企业微信文本消息"""
    Content: str = Field(..., description="文本消息内容")
    MsgId: str = Field(..., description="消息id")


class WeComImageMessage(WeComMessage):
    """企业微信图片消息"""
    PicUrl: str = Field(..., description="图片链接")
    MediaId: str = Field(..., description="图片媒体文件id")
    MsgId: str = Field(..., description="消息id")


class WeComVoiceMessage(WeComMessage):
    """企业微信语音消息"""
    MediaId: str = Field(..., description="语音媒体文件id")
    Format: str = Field(..., description="语音格式")
    MsgId: str = Field(..., description="消息id")


class WeComVideoMessage(WeComMessage):
    """企业微信视频消息"""
    MediaId: str = Field(..., description="视频媒体文件id")
    ThumbMediaId: str = Field(..., description="视频消息缩略图的媒体id")
    MsgId: str = Field(..., description="消息id")


class WeComLocationMessage(WeComMessage):
    """企业微信位置消息"""
    Location_X: float = Field(..., description="地理位置纬度")
    Location_Y: float = Field(..., description="地理位置经度")
    Scale: int = Field(..., description="地图缩放大小")
    Label: str = Field(..., description="地理位置信息")
    MsgId: str = Field(..., description="消息id")


class WeComLinkMessage(WeComMessage):
    """企业微信链接消息"""
    Title: str = Field(..., description="标题")
    Description: str = Field(..., description="描述")
    Url: str = Field(..., description="链接跳转的url")
    PicUrl: str = Field(..., description="封面缩略图的url")
    MsgId: str = Field(..., description="消息id")


class WeComEvent(WeComMessage):
    """企业微信事件基类"""
    Event: str = Field(..., description="事件类型")
    EventKey: Optional[str] = Field(None, description="事件KEY值")


class WeComSubscribeEvent(WeComEvent):
    """企业微信关注事件"""
    pass


class WeComUnsubscribeEvent(WeComEvent):
    """企业微信取消关注事件"""
    pass


class WeComClickEvent(WeComEvent):
    """企业微信菜单点击事件"""
    EventKey: str = Field(..., description="事件KEY值，与自定义菜单接口中KEY值对应")


class WeComViewEvent(WeComEvent):
    """企业微信菜单跳转链接事件"""
    EventKey: str = Field(..., description="事件KEY值，设置的跳转URL")


class WeComCallbackConfig(BaseModel):
    """企业微信回调配置"""
    url: str = Field(..., description="回调URL地址")
    token: str = Field(..., min_length=1, description="Token（用于验证签名）")
    encoding_aes_key: str = Field(..., min_length=43, max_length=43, description="EncodingAESKey（43位）")
    enabled: bool = Field(True, description="是否启用回调")


class WeComCallbackConfigInDB(WeComCallbackConfig):
    """数据库中的企业微信回调配置"""
    id: int
    created_at: str
    updated_at: str
    
    class Config:
        from_attributes = True


class WeComCallbackConfigUpdate(BaseModel):
    """更新企业微信回调配置"""
    url: Optional[str] = Field(None, description="回调URL地址")
    token: Optional[str] = Field(None, min_length=1, description="Token")
    encoding_aes_key: Optional[str] = Field(None, min_length=43, max_length=43, description="EncodingAESKey")
    enabled: Optional[bool] = Field(None, description="是否启用回调")


class WeComTokenStatus(BaseModel):
    """企业微信访问令牌状态"""
    is_valid: bool = Field(..., description="令牌是否有效")
    is_enabled: bool = Field(..., description="企业微信功能是否启用")
    has_corpid: bool = Field(..., description="是否配置了企业ID")
    has_corpsecret: bool = Field(..., description="是否配置了应用密钥")
    expires_at: Optional[str] = Field(None, description="令牌过期时间")
    remaining_seconds: Optional[int] = Field(None, description="剩余有效时间（秒）")


class WeComConnectionTest(BaseModel):
    """企业微信连接测试结果"""
    success: bool = Field(..., description="测试是否成功")
    message: str = Field(..., description="测试结果消息")
    details: Dict[str, Any] = Field(default_factory=dict, description="详细信息")


class WeComMessageResponse(BaseModel):
    """企业微信消息处理响应"""
    success: bool = Field(..., description="处理是否成功")
    message: str = Field(..., description="处理结果消息")
    reply: Optional[str] = Field(None, description="回复内容")


class WeComSystemConfig(BaseModel):
    """企业微信系统配置"""
    corpid: Optional[str] = Field(None, description="企业ID")
    corpsecret: Optional[str] = Field(None, description="应用密钥")
    agentId: Optional[str] = Field(None, description="应用ID")
    encodingAESKey: Optional[str] = Field(None, min_length=43, max_length=43, description="消息加密密钥（43位）")


class WeComSystemConfigInDB(WeComSystemConfig):
    """数据库中的企业微信系统配置"""
    id: int
    created_at: str
    updated_at: str
    
    class Config:
        from_attributes = True


class WeComSystemConfigUpdate(BaseModel):
    """更新企业微信系统配置"""
    corpid: Optional[str] = Field(None, description="企业ID")
    corpsecret: Optional[str] = Field(None, description="应用密钥")
    agentId: Optional[str] = Field(None, description="应用ID")
    encodingAESKey: Optional[str] = Field(None, min_length=43, max_length=43, description="消息加密密钥（43位）")


