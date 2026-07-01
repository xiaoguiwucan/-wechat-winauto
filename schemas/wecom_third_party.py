"""
企业微信第三方API相关Schema定义
"""
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field, validator
from datetime import datetime
from enum import IntEnum


class InstanceStatus(IntEnum):
    """实例状态枚举"""
    LOGIN_EXPIRED = -1  # 登录状态失效，需要重新扫码登陆
    NOT_LOGGED_IN = 0  # 未登陆，可免扫码登陆
    SCANNED_PENDING = 1  # 已扫码，待确认
    LOGIN_SUCCESS = 2  # 登陆成功
    LOGIN_FAILED = 3  # 登陆失败
    USER_CANCELLED = 4  # 用户取消登陆
    NEED_VERIFY_CODE = 10  # 已扫码确认，待检测6位验证码


class DeviceType(IntEnum):
    """设备类型枚举"""
    IPAD = 1
    WINDOWS = 2
    MACOS = 3
    ANDROID = 4
    IOS = 5


# 实例相关Schema
class WeComThirdPartyInstanceBase(BaseModel):
    """实例基础信息"""
    guid: Optional[str] = Field(None, description="实例设备ID（UUID），如果不提供则从授权码中提取")
    device_name: str = Field(..., description="设备名称")
    device_type: int = Field(default=1, description="设备类型：1-ipad, 2-windows, 3-macOS, 4-android, 5-iOS")
    license_code: str = Field(..., description="运行实例授权码")
    expire_time: Optional[datetime] = Field(None, description="过期时间，如果不提供则从授权码中提取")


class WeComThirdPartyInstanceCreate(WeComThirdPartyInstanceBase):
    """创建实例"""
    instance_data: Optional[Dict[str, Any]] = Field(default=None, description="实例数据（JSON）")


class WeComThirdPartyInstanceUpdate(BaseModel):
    """更新实例"""
    device_name: Optional[str] = Field(None, description="设备名称")
    device_type: Optional[int] = Field(None, description="设备类型")
    status: Optional[int] = Field(None, description="状态")
    wecom_user_id: Optional[str] = Field(None, description="企业微信用户ID")
    wecom_user_info: Optional[Dict[str, Any]] = Field(None, description="企业微信用户信息")
    instance_data: Optional[Dict[str, Any]] = Field(None, description="实例数据")


class WeComThirdPartyInstanceInDB(WeComThirdPartyInstanceBase):
    """数据库中的实例信息"""
    id: int
    status: int = Field(default=0, description="状态")
    wecom_user_id: Optional[str] = Field(None, description="企业微信用户ID")
    wecom_user_info: Optional[Dict[str, Any]] = Field(None, description="企业微信用户信息")
    instance_data: Optional[Dict[str, Any]] = Field(None, description="实例数据")
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class WeComThirdPartyInstanceList(BaseModel):
    """实例列表响应"""
    items: List[WeComThirdPartyInstanceInDB]
    total: int
    page: int
    page_size: int


# 登录相关Schema
class LoginQrcodeResponse(BaseModel):
    """获取二维码响应"""
    qrcode_base64: Optional[str] = Field(None, description="二维码图片Base64数据")
    qrcode_key: str = Field(..., description="二维码key")
    guid: str = Field(..., description="实例ID")


class QrcodeStatusResponse(BaseModel):
    """二维码状态响应"""
    guid: str = Field(..., description="实例ID")
    status: int = Field(..., description="登录状态码")
    qrcode_key: str = Field(..., description="二维码key")
    nickname: Optional[str] = Field(None, description="昵称")
    userId: Optional[str] = Field(None, description="用户ID")
    avatar: Optional[str] = Field(None, description="头像")
    corpId: Optional[str] = Field(None, description="公司ID")
    corpName: Optional[str] = Field(None, description="公司名称")
    corpLogo: Optional[str] = Field(None, description="公司Logo")


class VerifyCodeRequest(BaseModel):
    """验证码请求"""
    code: str = Field(..., description="6位验证码", min_length=6, max_length=6)


# 授权码相关Schema
class LicenseCodeInfo(BaseModel):
    """授权码信息"""
    app_id: str = Field(..., description="租户AppId")
    app_secret: str = Field(..., description="租户AppSecret")
    guid: str = Field(..., description="实例设备ID")
    expire_time: int = Field(..., description="过期时间（时间戳）")
    other_info: Optional[Dict[str, Any]] = Field(None, description="其他校验辅助信息")


class UpdateLicenseRequest(BaseModel):
    """更新授权码请求"""
    license_code: str = Field(..., description="新的授权码")


# 实例操作相关Schema
class RestoreInstanceRequest(BaseModel):
    """恢复实例请求"""
    license_code: Optional[str] = Field(None, description="授权码（可选，如果不提供则使用实例中的授权码）")
    log_user_id: Optional[str] = Field(None, description="用户ID（可选）")
    proxy_url: Optional[str] = Field(None, description="代理地址（可选）")


class InstanceListQuery(BaseModel):
    """实例列表查询参数"""
    page: int = Field(default=1, ge=1, description="页码")
    page_size: int = Field(default=20, ge=1, le=100, description="每页数量")
    status: Optional[int] = Field(None, description="状态过滤")
    device_type: Optional[int] = Field(None, description="设备类型过滤")


# 系统配置相关Schema
class FriendAutoReplyConfig(BaseModel):
    """好友自动回复配置"""
    auto_agree_enabled: bool = Field(default=False, description="是否启用自动通过好友申请")
    enabled: bool = Field(default=False, description="是否启用好友自动回复")
    friend_message1: str = Field(default="", description="第一条好友消息内容")
    friend_message2: str = Field(default="", description="第二条好友消息内容")
    friend_message3: str = Field(default="", description="第三条好友消息内容")
    friend_message1_type: str = Field(default="text", description="第一条好友消息类型: text/image/video")
    friend_message2_type: str = Field(default="text", description="第二条好友消息类型: text/image/video")
    friend_message3_type: str = Field(default="text", description="第三条好友消息类型: text/image/video")


class AutoGroupConfig(BaseModel):
    """自动拉群配置"""
    enabled: bool = Field(default=False, description="是否启用自动拉群")
    group_name_template: str = Field(default="{用户名}-{日期}", description="群名称模板，支持占位符：{用户名}、{日期}(MM-DD格式)")
    internal_contact_ids: List[str] = Field(default_factory=list, description="内部联系人ID列表")
    external_contact_ids: List[str] = Field(default_factory=list, description="外部联系人ID列表")
    group_message1: str = Field(default="", description="第一条群消息内容")
    group_message2: str = Field(default="", description="第二条群消息内容")
    group_message3: str = Field(default="", description="第三条群消息内容")
    group_message1_type: str = Field(default="text", description="第一条群消息类型: text/image/video")
    group_message2_type: str = Field(default="text", description="第二条群消息类型: text/image/video")
    group_message3_type: str = Field(default="text", description="第三条群消息类型: text/image/video")


class AutoJoinGroupConfig(BaseModel):
    """自动加群配置（通过好友申请后把好友拉进选中的现有群）"""
    enabled: bool = Field(default=False, description="是否启用自动加群")
    room_ids: List[str] = Field(default_factory=list, description="选中的现有群ID列表")
    is_outer_room: int = Field(default=1, description="是否外部群：1-外部群，0-内部群")
    group_message1: str = Field(default="", description="第一条群消息内容")
    group_message2: str = Field(default="", description="第二条群消息内容")
    group_message3: str = Field(default="", description="第三条群消息内容")
    group_message1_type: str = Field(default="text", description="第一条群消息类型: text/image/video")
    group_message2_type: str = Field(default="text", description="第二条群消息类型: text/image/video")
    group_message3_type: str = Field(default="text", description="第三条群消息类型: text/image/video")


class WeComThirdPartySystemConfigBase(BaseModel):
    """企业微信第三方API系统配置基础模型"""
    enable_tools_calling: bool = Field(default=False, description="启用工具调用功能")
    selected_tools_calling: Optional[List[str]] = Field(
        default=None,
        description="选择启用的工具名称列表；null/None 表示全选"
    )
    manual_takeover_command: str = Field(default="", description="人工接管命令，发送此命令可切换自动回复状态")
    manual_takeover_close_message: str = Field(default="人工已接管，机器人自动回复关闭！", description="自动回复关闭的提示信息")
    manual_takeover_open_message: str = Field(default="机器人自动回复继续为您服务！", description="自动回复开启的提示信息")
    server_url: str = Field(default="", description="服务器地址")
    callback_url: str = Field(default="", description="回调地址URL")
    proxy_url: str = Field(default="", description="代理地址，格式 socks5://user:pass@ip:port")
    save_images: bool = Field(default=False, description="是否保存图片")
    image_recognition_enabled: bool = Field(
        default=False,
        description="是否对保存的图片做 LLM 识别（需同时开启保存图片）",
    )
    image_recognition_llm_config_id: Optional[int] = Field(
        default=None,
        description="图片识别专用大模型配置 ID；为空则跟随群组 context_config.llm_config_id 及全局默认",
    )
    save_files: bool = Field(default=False, description="是否保存文件")
    image_save_path: str = Field(default="./uploads/images", description="图片保存路径")
    file_save_path: str = Field(default="./uploads/files", description="文件保存路径")
    api_call_min_interval: float = Field(default=3.0, description="API调用最低间隔（秒），两次调用之间的最小时间间隔")
    api_call_delay_range_min: float = Field(default=1.0, description="API调用延时范围最小值（秒），当调用间隔不足时的最小延时")
    api_call_delay_range_max: float = Field(default=5.0, description="API调用延时范围最大值（秒），当调用间隔不足时的最大延时")
    outbound_callback_url: str = Field(default="", description="出站事件回调URL")
    outbound_callback_group_member_change: bool = Field(default=False, description="群里成员变化回调")
    outbound_callback_normal_message: bool = Field(default=False, description="普通消息回调（群聊与私聊）")


class WeComThirdPartySystemConfigUpdate(BaseModel):
    """更新企业微信第三方API系统配置"""
    enable_tools_calling: Optional[bool] = Field(None, description="启用工具调用功能")
    selected_tools_calling: Optional[List[str]] = Field(
        default=None,
        description="选择启用的工具名称列表；null 表示全选"
    )
    manual_takeover_command: Optional[str] = Field(None, description="人工接管命令，发送此命令可切换自动回复状态")
    manual_takeover_close_message: Optional[str] = Field(None, description="自动回复关闭的提示信息")
    manual_takeover_open_message: Optional[str] = Field(None, description="自动回复开启的提示信息")
    server_url: Optional[str] = Field(None, description="服务器地址")
    callback_url: Optional[str] = Field(None, description="回调地址URL")
    proxy_url: Optional[str] = Field(None, description="代理地址，格式 socks5://user:pass@ip:port")
    save_images: Optional[bool] = Field(None, description="是否保存图片")
    image_recognition_enabled: Optional[bool] = Field(
        None, description="是否对保存的图片做 LLM 识别（需同时开启保存图片）"
    )
    image_recognition_llm_config_id: Optional[int] = Field(
        None,
        description="图片识别专用大模型配置 ID；null 清除系统级指定",
    )
    save_files: Optional[bool] = Field(None, description="是否保存文件")
    image_save_path: Optional[str] = Field(None, description="图片保存路径")
    file_save_path: Optional[str] = Field(None, description="文件保存路径")
    api_call_min_interval: Optional[float] = Field(None, description="API调用最低间隔（秒），两次调用之间的最小时间间隔")
    api_call_delay_range_min: Optional[float] = Field(None, description="API调用延时范围最小值（秒），当调用间隔不足时的最小延时")
    api_call_delay_range_max: Optional[float] = Field(None, description="API调用延时范围最大值（秒），当调用间隔不足时的最大延时")
    outbound_callback_url: Optional[str] = Field(None, description="出站事件回调URL")
    outbound_callback_group_member_change: Optional[bool] = Field(None, description="群里成员变化回调")
    outbound_callback_normal_message: Optional[bool] = Field(None, description="普通消息回调（群聊与私聊）")


class WeComThirdPartySystemConfigInDB(WeComThirdPartySystemConfigBase):
    """数据库中的企业微信第三方API系统配置"""
    id: int
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


# 群管理相关 Schema
class WeComRoomGuidRequest(BaseModel):
    """群操作公共 guid 字段"""
    guid: str = Field(..., description="实例设备ID")


class WeComCreateRoomRequest(WeComRoomGuidRequest):
    """创建群"""
    member_list: List[str] = Field(..., description="群成员ID列表")
    is_outer_room: int = Field(..., description="是否外部群：1-外部群，0-内部群")


class WeComModifyRoomRemarkRequest(WeComRoomGuidRequest):
    """修改群备注（仅自己可见）"""
    room_id: str = Field(..., description="群ID")
    remark_name: str = Field(..., description="备注名称")


class WeComModifyRoomNameRequest(WeComRoomGuidRequest):
    """修改群名称"""
    room_id: str = Field(..., description="群ID")
    name: str = Field(..., description="群名称")


class WeComRoomIdRequest(WeComRoomGuidRequest):
    """群ID操作（二维码、解散等）"""
    room_id: str = Field(..., description="群ID")


class WeComChangeRoomMasterRequest(WeComRoomGuidRequest):
    """转让群主"""
    room_id: str = Field(..., description="群ID")
    new_owner_id: str = Field(..., description="新群主ID")


class WeComBatchGetRoomDetailRequest(WeComRoomGuidRequest):
    """批量获取群详情（含群成员）"""
    room_id_list: List[str] = Field(..., min_length=1, description="群ID列表")


class WeComProhibitChangeRoomNameRequest(WeComRoomGuidRequest):
    """禁止/允许群改名"""
    room_id: str = Field(..., description="群ID")
    disable: bool = Field(..., description="是否禁止改名：true-禁止，false-允许")
    new_flag: int = Field(..., description="群控制 newFlag（取群详情中的 roomNewFlag）")