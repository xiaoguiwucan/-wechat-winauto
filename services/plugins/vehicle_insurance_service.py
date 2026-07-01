"""
车辆保险信息收集服务 - 收集身份证、行驶证图片及投保信息，转发到对应保险群
"""
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List, Tuple

from sqlalchemy.orm import Session

from schemas.wechat import MessageSend, MessageType
from schemas.llm import ChatMessage, ChatRequest, MessageRole
from services.llm_service import LLMService
from config.logging import api_logger

IMAGE_DIR = os.path.join("uploads", "images")

# LLM 回退时用户消息中 OCR 最大长度（控制 token）
OCR_LLM_MAX_USER_CHARS = 8000

_OCR_LLM_DOC_LINES: Dict[str, str] = {
    "id_card_front": (
        "图片类型：身份证正面。请提取 insured_name（姓名，2～4 个汉字）、id_number（18 位身份证号，末位可为 X）。"
        "plate_number、vehicle_owner_name 填 null。"
    ),
    "id_card_combined": (
        "图片类型：身份证正反面同图。提取 insured_name、id_number；"
        "plate_number、vehicle_owner_name 填 null。"
    ),
    "vehicle_license_front": (
        "图片类型：行驶证首页。提取 plate_number（中国号牌）、vehicle_owner_name（所有人）。"
        "insured_name、id_number 填 null。"
    ),
    "id_card_and_license": (
        "图片类型：同一张图含身份证与行驶证。提取 insured_name、id_number、plate_number、vehicle_owner_name。"
    ),
}

# 从 message_content 中提取图片 OCR 文本: {text: "..."} 或 {"text": "..."}
TEXT_EXTRACT_PATTERN = re.compile(
    r'\{[\s"]*text[\s"]*:\s*["\']([^"\']*)["\']\s*\}',
    re.DOTALL,
)

# 身份证号码: 18 位，最后一位可能是 X
ID_NUMBER_PATTERN = re.compile(r'[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]')

# 车牌号
PLATE_PATTERN = re.compile(
    r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤川青藏琼宁]'
    r'[A-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]?'
)

# 手机号
PHONE_PATTERN = re.compile(r'1[3-9]\d{9}')

# 保险类型关键词。容错：强=交强，交=交强，三=三责，损=车损，税=车船税，医/外=医保外用药；三者≈三责。
# 单字关键词容错用，可能误判。
INSURANCE_KEYWORDS = [
    '交强', '强险', '车损', '三者', '三责', '医保外',
    '不计免赔', '非车', '司机', '乘客', '车船税',
    '核交强', '单交强', '商业', '座位', '划痕', '玻璃',
    '涉水', '自燃', '盗抢', '找不到第三方',
    # 实战组合/简称
    '全险', '驾乘', '交三', '交商', '单交', '带车损', '较强',
    '税',
    # 单字容错（容错用，单字可能误判）
    '强', '交', '商', '三', '损', '医', '外',
]

# 中文姓名字符
CHINESE_NAME_CHARS = re.compile(r'[\u4e00-\u9fff]{2,4}')

# 行驶证附页特征关键词（无「行驶证」且出现任一时判为附页，放宽识别）
VEHICLE_LICENSE_BACK_KEYWORDS = (
    '整备质量', '总质量', '核定载人数', '核定载质量', '外廓尺寸', '外寸', '检验有效期',
)

# ---------------------------------------------------------------------------
# 全局车牌号 -> 投保人信息映射（供 VehicleInsurancePolicyService 读取）
# ---------------------------------------------------------------------------
_plate_policyholder_map: Dict[str, Dict[str, str]] = {}
_plate_map_lock = threading.Lock()


def update_plate_policyholder_map(
    plate_number: str, id_number: Optional[str], phone_number: Optional[str],
) -> None:
    """保存车牌号对应的投保人身份证和电话信息。"""
    with _plate_map_lock:
        _plate_policyholder_map[plate_number] = {
            "id_number": id_number or "",
            "phone_number": phone_number or "",
        }


def get_plate_policyholder_info(plate_number: str) -> Optional[Dict[str, str]]:
    """根据车牌号获取投保人身份证和电话信息。"""
    with _plate_map_lock:
        return _plate_policyholder_map.get(plate_number)


@dataclass
class InsuranceCollectionState:
    """单个发送者的保险信息收集状态"""
    sender_name: str
    group_name: str

    id_card_front_image: Optional[str] = None
    id_card_back_image: Optional[str] = None
    vehicle_license_front_image: Optional[str] = None
    vehicle_license_back_image: Optional[str] = None

    insured_name: Optional[str] = None
    id_number: Optional[str] = None
    plate_number: Optional[str] = None
    vehicle_owner_name: Optional[str] = None
    insurance_type: Optional[str] = None
    phone_number: Optional[str] = None

    timer: Optional[threading.Timer] = field(default=None, repr=False)
    started: bool = False

    def is_complete(self) -> bool:
        return all([
            self.id_card_front_image,
            self.id_card_back_image,
            self.vehicle_license_front_image,
            self.vehicle_license_back_image,
            self.insured_name,
            self.plate_number,
            self.vehicle_owner_name,
            self.insurance_type,
            self.phone_number,
        ])

    def missing_items(self) -> List[str]:
        items = []
        if not self.id_card_front_image:
            items.append("身份证正面照片")
        if not self.id_card_back_image:
            items.append("身份证反面照片")
        if not self.vehicle_license_front_image:
            items.append("行驶证首页照片")
        if not self.vehicle_license_back_image:
            items.append("行驶证副页照片")
        if not self.insurance_type:
            items.append("投保类型")
        if not self.phone_number:
            items.append("联系电话")
        return items

    def cancel_timer(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def collected_images(self) -> List[str]:
        imgs = []
        for attr in (
            'id_card_front_image', 'id_card_back_image',
            'vehicle_license_front_image', 'vehicle_license_back_image',
        ):
            v = getattr(self, attr)
            if v:
                imgs.append(v)
        return imgs


class VehicleInsuranceService:
    """车辆保险信息收集服务类"""

    REMINDER_TIMEOUT = 120  # 2 minutes

    def __init__(self, db: Session):
        self.db = db
        self._states: Dict[Tuple[str, str], InsuranceCollectionState] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def handleCommand(
        self,
        context: Dict[str, Any],
        InsureGroups: Optional[List[List]] = None,
    ) -> Dict[str, Any]:
        try:
            message_content = (context.get("message_content") or "").strip()
            message_type = (context.get("message_type") or "text").lower()
            group_name = context.get("group_name", "")
            sender_name = context.get("sender_name", "")

            api_logger.info(
                "[VehicleInsurance] handleCommand - group=%s, sender=%s, type=%s, content_len=%d",
                group_name, sender_name, message_type, len(message_content),
            )

            if not group_name or not sender_name:
                return {"success": False, "message": "缺少群组/私聊名称或发送者名称"}

            key = (group_name, sender_name)

            # "取消" resets
            if message_type == "text" and message_content == "取消":
                self._reset_state(key)
                api_logger.info("[VehicleInsurance] 发送者 %s 取消了信息收集", sender_name)
                return {"success": True, "message": "已取消信息收集"}

            state = self._get_or_create_state(key, group_name, sender_name)

            # Start timer on first message of this round
            if not state.started:
                state.started = True
                self._start_reminder_timer(state)

            # Classify and process the message
            if message_type == "image":
                result = self._process_image_message(state, message_content, group_name)
            elif message_type == "text":
                result = self._process_text_message(state, message_content)
            else:
                return {"success": False, "message": f"不支持的消息类型: {message_type}"}

            if not result.get("success"):
                return result

            # Check completeness
            if state.is_complete():
                api_logger.info(
                    "[VehicleInsurance] 信息收集完成 - sender=%s, plate=%s",
                    sender_name, state.plate_number,
                )
                self._on_collection_complete(state, InsureGroups or [])
                self._reset_state(key)
                return {"success": True, "message": "信息收集完成，已转发到保险群"}

            return result

        except Exception as e:
            api_logger.error(f"[VehicleInsurance] handleCommand 异常: {e}")
            import traceback
            api_logger.error(f"[VehicleInsurance] 异常堆栈: {traceback.format_exc()}")
            return {"success": False, "message": f"处理失败: {str(e)}"}

    # ------------------------------------------------------------------
    # Image processing
    # ------------------------------------------------------------------

    def _process_image_message(
        self, state: InsuranceCollectionState, message_content: str, group_name: str,
    ) -> Dict[str, Any]:
        image_filename, ocr_text = self._parse_image_content(message_content)

        if not ocr_text:
            self._send_message(group_name, f"@{state.sender_name} 图片识别失败，请重新发送清晰的照片。")
            return {"success": False, "message": "图片识别失败"}

        img_type = self._classify_image(ocr_text)
        api_logger.info(
            "[VehicleInsurance] 图片分类=%s, filename=%s, ocr_preview=%s",
            img_type, image_filename, ocr_text[:60],
        )

        if img_type == "id_card_front":
            return self._handle_id_card_front(state, image_filename, ocr_text, group_name)
        elif img_type == "id_card_back":
            state.id_card_back_image = image_filename
            return {"success": True, "message": "已收到身份证反面照片"}
        elif img_type == "id_card_combined":
            return self._handle_id_card_combined(state, image_filename, ocr_text, group_name)
        elif img_type == "id_card_and_license":
            return self._handle_id_card_and_license(state, image_filename, ocr_text, group_name)
        elif img_type == "vehicle_license_front":
            return self._handle_vehicle_license_front(state, image_filename, ocr_text, group_name)
        elif img_type == "vehicle_license_back":
            state.vehicle_license_back_image = image_filename
            return {"success": True, "message": "已收到行驶证副页照片"}
        elif img_type == "vehicle_license_combined":
            result = self._handle_vehicle_license_front(state, image_filename, ocr_text, group_name)
            state.vehicle_license_back_image = state.vehicle_license_back_image or image_filename
            if result.get("success"):
                result["message"] = "已收到行驶证首页+副页照片"
            return result
        else:
            self._send_message(group_name, f"@{state.sender_name} 无法识别该图片类型，请发送身份证或行驶证照片。")
            return {"success": False, "message": "无法识别图片类型"}

    def _handle_id_card_front(
        self, state: InsuranceCollectionState, filename: str, ocr_text: str, group_name: str,
    ) -> Dict[str, Any]:
        state.id_card_front_image = filename

        name = self._extract_name_from_id_card(ocr_text)
        id_number = self._extract_id_number(ocr_text)

        if not name:
            merged = self._try_llm_ocr_fallback_merge(
                "id_card_front", ocr_text, name, id_number, None, None,
            )
            if merged:
                name = merged.get("insured_name") or name
                id_number = merged.get("id_number") or id_number
        if not name:
            self._send_message(group_name, f"@{state.sender_name} 身份证正面姓名识别失败，请重新发送清晰照片。")
            state.id_card_front_image = None
            return {"success": False, "message": "身份证姓名识别失败"}

        state.insured_name = name
        state.id_number = id_number
        api_logger.info("[VehicleInsurance] 身份证识别 - 姓名=%s, 身份证号=%s", name, id_number)
        return {"success": True, "message": f"已收到身份证正面照片，姓名: {name}"}

    def _handle_vehicle_license_front(
        self, state: InsuranceCollectionState, filename: str, ocr_text: str, group_name: str,
    ) -> Dict[str, Any]:
        state.vehicle_license_front_image = filename

        plate = self._extract_plate_number(ocr_text)
        owner = self._extract_vehicle_owner(ocr_text)

        if not plate or not owner:
            merged = self._try_llm_ocr_fallback_merge(
                "vehicle_license_front", ocr_text, None, None, plate, owner,
            )
            if merged:
                plate = plate or merged.get("plate_number")
                owner = owner or merged.get("vehicle_owner_name")
        if not plate:
            self._send_message(group_name, f"@{state.sender_name} 行驶证车牌号识别失败，请重新发送清晰照片。")
            state.vehicle_license_front_image = None
            return {"success": False, "message": "行驶证车牌号识别失败"}

        state.plate_number = plate
        state.vehicle_owner_name = owner
        api_logger.info("[VehicleInsurance] 行驶证识别 - 车牌=%s, 车主=%s", plate, owner)

        if not owner:
            self._send_message(group_name, f"@{state.sender_name} 行驶证车主姓名识别失败，请重新发送清晰照片。")
            state.vehicle_license_front_image = None
            state.plate_number = None
            return {"success": False, "message": "行驶证车主姓名识别失败"}

        return {"success": True, "message": f"已收到行驶证首页，车牌: {plate}, 车主: {owner}"}

    def _handle_id_card_combined(
        self, state: InsuranceCollectionState, filename: str, ocr_text: str, group_name: str,
    ) -> Dict[str, Any]:
        """身份证正反在一张图：双槽位同文件，从整段 OCR 提取姓名与身份证号。"""
        state.id_card_front_image = filename
        state.id_card_back_image = filename

        name = self._extract_name_from_id_card(ocr_text)
        id_number = self._extract_id_number(ocr_text)

        if not name:
            merged = self._try_llm_ocr_fallback_merge(
                "id_card_combined", ocr_text, name, id_number, None, None,
            )
            if merged:
                name = merged.get("insured_name") or name
                id_number = merged.get("id_number") or id_number
        if not name:
            self._send_message(group_name, f"@{state.sender_name} 身份证正面姓名识别失败，请重新发送清晰照片。")
            state.id_card_front_image = None
            state.id_card_back_image = None
            return {"success": False, "message": "身份证姓名识别失败"}

        state.insured_name = name
        state.id_number = id_number
        api_logger.info("[VehicleInsurance] 身份证正反一体识别 - 姓名=%s, 身份证号=%s", name, id_number)
        return {"success": True, "message": "已收到身份证正反面照片"}

    def _handle_id_card_and_license(
        self, state: InsuranceCollectionState, filename: str, ocr_text: str, group_name: str,
    ) -> Dict[str, Any]:
        """身份证+行驶证在一张图：四槽位同文件，从整段 OCR 分别提取身份证与行驶证信息。"""
        state.id_card_front_image = filename
        state.id_card_back_image = filename
        state.vehicle_license_front_image = filename
        state.vehicle_license_back_image = filename

        name = self._extract_name_from_id_card(ocr_text)
        id_number = self._extract_id_number(ocr_text)
        plate = self._extract_plate_number(ocr_text)
        owner = self._extract_vehicle_owner(ocr_text)

        if not name or not plate or not owner:
            merged = self._try_llm_ocr_fallback_merge(
                "id_card_and_license", ocr_text, name, id_number, plate, owner,
            )
            if merged:
                name = name or merged.get("insured_name")
                id_number = id_number or merged.get("id_number")
                plate = plate or merged.get("plate_number")
                owner = owner or merged.get("vehicle_owner_name")
        if not name:
            self._send_message(group_name, f"@{state.sender_name} 身份证正面姓名识别失败，请重新发送清晰照片。")
            state.id_card_front_image = None
            state.id_card_back_image = None
            state.vehicle_license_front_image = None
            state.vehicle_license_back_image = None
            return {"success": False, "message": "身份证姓名识别失败"}

        if not plate:
            self._send_message(group_name, f"@{state.sender_name} 行驶证车牌号识别失败，请重新发送清晰照片。")
            state.vehicle_license_front_image = None
            state.vehicle_license_back_image = None
            return {"success": False, "message": "行驶证车牌号识别失败"}
        if not owner:
            self._send_message(group_name, f"@{state.sender_name} 行驶证车主姓名识别失败，请重新发送清晰照片。")
            state.vehicle_license_front_image = None
            state.vehicle_license_back_image = None
            state.plate_number = None
            return {"success": False, "message": "行驶证车主姓名识别失败"}

        state.insured_name = name
        state.id_number = id_number
        state.plate_number = plate
        state.vehicle_owner_name = owner
        api_logger.info(
            "[VehicleInsurance] 身份证+行驶证一体识别 - 姓名=%s, 车牌=%s, 车主=%s",
            name, plate, owner,
        )
        return {"success": True, "message": "已收到身份证与行驶证照片"}

    # ------------------------------------------------------------------
    # Text processing
    # ------------------------------------------------------------------

    def _process_text_message(
        self, state: InsuranceCollectionState, content: str,
    ) -> Dict[str, Any]:
        phone_match = PHONE_PATTERN.search(content)
        if phone_match and len(content) <= 20:
            state.phone_number = phone_match.group(0)
            api_logger.info("[VehicleInsurance] 收到电话号码: %s", state.phone_number)
            return {"success": True, "message": f"已收到电话号码: {state.phone_number}"}

        if self._is_insurance_type(content):
            state.insurance_type = content.strip()
            api_logger.info("[VehicleInsurance] 收到投保类型: %s", state.insurance_type)
            return {"success": True, "message": f"已收到投保类型: {state.insurance_type}"}

        return {"success": False, "message": "未识别的消息内容"}

    # ------------------------------------------------------------------
    # Image classification
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_image(ocr_text: str) -> str:
        # 仅以「行驶证」字样判断含首页；附页可有「档案编号」或附页特征关键词，不含「行驶证」
        has_license_doc = '行驶证' in ocr_text
        has_archive = '档案编号' in ocr_text
        has_back_keywords = any(kw in ocr_text for kw in VEHICLE_LICENSE_BACK_KEYWORDS)
        has_id_number = '公民身份号码' in ocr_text or '身份号码' in ocr_text
        has_sign_authority = '签发机关' in ocr_text or '有效期限' in ocr_text
        # 归一化空格后判断，兼容 OCR 为「姓 名」「性 别」「民 族」等带空格格式
        _ocr_norm = ocr_text.replace(' ', '')
        has_id_card_extra = '姓名' in _ocr_norm and ('性别' in _ocr_norm or '民族' in _ocr_norm)
        has_license_any = has_license_doc or has_archive or has_back_keywords

        # 1. 身份证+行驶证在一张图（最先判断，避免被单证或行驶证组合命中）
        if has_license_any and (has_id_number or has_sign_authority or has_id_card_extra):
            return "id_card_and_license"
        # 2. 身份证正反在一张图
        if has_id_number and has_sign_authority:
            return "id_card_combined"
        # 3. 行驶证首页+附页在一张图
        if has_license_doc and has_archive:
            return "vehicle_license_combined"
        if has_id_number and not has_sign_authority:
            return "id_card_front"
        if has_sign_authority:
            return "id_card_back"
        if has_license_doc and not has_archive:
            return "vehicle_license_front"
        if not has_license_doc and (has_archive or has_back_keywords):
            return "vehicle_license_back"

        # 使用额外特征进行模糊分类
        if has_id_card_extra:
            return "id_card_front"
        if '居民' in ocr_text and '身' in ocr_text and '证' in ocr_text:
            return "id_card_back"

        return "unknown"

    # ------------------------------------------------------------------
    # Extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_name_from_id_card(ocr_text: str) -> Optional[str]:
        """从身份证正面 OCR 文字中提取姓名。

        OCR 结果的格式变化较大，常见模式:
          - "姓名，宋仁魁性男..."           (姓名在前)
          - "牛书伟姓名 性别男..."           (姓名在后)
          - "姓名张英豪 性别男..."           (标准格式)
          - "张宝玉姓 名 性别男..."          (姓 名 分开)
        """
        text = ocr_text.replace(' ', '').replace('，', ',').replace('\n', '')

        # pattern 2: Chinese name followed by "姓名"（先于 1a，避免 "彭邦生姓名民族汉性别男" 被 1a 误取为 "民族汉"）
        m = re.search(r'([\u4e00-\u9fff]{2,4})姓名', text)
        if m:
            return m.group(1)

        # pattern 1a: "姓名" + name, 且名字后紧跟 "性别/性男/性女" 时不把「性」吃进名字（如：姓名，宋仁魁性男）
        m = re.search(r'姓名[,，:：]?([\u4e00-\u9fff]{2,4}?)(?=性[别男女])', text)
        if m:
            return m.group(1)

        # pattern 1b: "姓名" followed by Chinese name（无「性」紧跟时）
        m = re.search(r'姓名[,，:：]?([\u4e00-\u9fff]{2,4})', text)
        if m:
            return m.group(1)

        # pattern 3: name before "性别" or "性男" or "性女"
        m = re.search(r'([\u4e00-\u9fff]{2,4})性[别男女]', text)
        if m:
            candidate = m.group(1)
            # 排除 "中华人民共和国" 等长前缀
            if candidate not in ('中华人民', '公和国居', '共和国居'):
                return candidate

        return None

    @staticmethod
    def _extract_id_number(ocr_text: str) -> Optional[str]:
        text = ocr_text.replace(' ', '')
        m = ID_NUMBER_PATTERN.search(text)
        return m.group(0) if m else None

    @staticmethod
    def _extract_plate_number(ocr_text: str) -> Optional[str]:
        """从 OCR 文字中提取车牌号。优先取「号牌号码」后的车牌（首页），避免附页错误或短号被先匹配。"""
        text = ocr_text.replace(' ', '')
        # 优先：首页通常有「号牌号码」字样，取该处紧跟的车牌（避免附页 OCR 里缺位如 豫N231F 被先匹配）
        key = '号牌号码'
        if key in text:
            idx = text.find(key)
            after = text[idx:]
            m = PLATE_PATTERN.search(after)
            if m:
                return m.group(0)
        m = PLATE_PATTERN.search(text)
        return m.group(0) if m else None

    # 行驶证车主姓名后常见下一字段首字（如「住址」的「住」），OCR 连写时会被吃进姓名，需剔除
    _OWNER_NAME_TRAILING_NOISE = ('住',)
    # 所有人与姓名之间夹英文时，可能误匹配到下一字段（如住址、效期至），需排除
    _OWNER_NAME_EXCLUDE = ('住址', '效期限', '效期至', '期至', '有效期')

    @staticmethod
    def _extract_vehicle_owner(ocr_text: str) -> Optional[str]:
        """从行驶证首页 OCR 文字中提取车主姓名。

        常见模式:
          - "所有人张英豪"  /  "所有张英豪"
          - "所 有张英豪"   /  "所 有 人张英豪"
          - "所有牛书伟"
          - "所有人" 与车主名之间可能有识别的英文字母（如 owner 或其它误识），已通过扩展正则处理
          - "所有人" 同行有非汉字噪声（如 0vna）、姓名在下一行
          - 后面可能跟 "Owne" / "Owner"
        保留换行：姓名正则为 [\u4e00-\u9fff]{2,4}，不会越过换行，下一行「住址」的「住」不会进捕获组；
        无换行 OCR 时仍可能得到「牛书伟住」，由 _trim_owner_trailing_noise 兜底剔除尾部「住」。
        """

        def _trim_owner_trailing_noise(name: str) -> str:
            for ch in VehicleInsuranceService._OWNER_NAME_TRAILING_NOISE:
                if name.endswith(ch):
                    return name[:-1]
            return name

        # 保留换行，作为字段分隔符，避免下一行「住址」等首字被吃进姓名
        text = ocr_text

        # 通用归一化：「有」易被 OCR 误识为南/村/存等或缺失，用「所 + 0或1个任意字 + 人」统一识别
        # 所\s*.?\s*人\s* -> 所有人（覆盖：所有人、所南人、所村人、所人、所 有 人 等）
        normalized = re.sub(r'所\s*.?\s*人\s*', '所有人', text)
        # 所有 + 姓名（中间无「人」）如「所有张英豪」-> 所有人
        normalized = re.sub(r'所\s*有\s*(?!人)', '所有人', normalized)

        m = re.search(r'所有人([\u4e00-\u9fff]{2,4})', normalized)
        if m:
            return _trim_owner_trailing_noise(m.group(1))

        # 所有人与姓名之间允许 0～30 个英文字母/空格（OCR 可能识别出 owner 或其它英文）
        m = re.search(r'所有人\s*[a-zA-Z\s]{0,30}?\s*([\u4e00-\u9fff]{2,4})', normalized)
        if m:
            candidate = _trim_owner_trailing_noise(m.group(1))
            if candidate not in VehicleInsuranceService._OWNER_NAME_EXCLUDE:
                return candidate

        # 兜底：未命中归一化时仍用「所+任意一字+人」直接匹配（如原文含特殊空白）；人与姓名间允许英文/空格
        m = re.search(r'所\s*.?\s*人\s*[a-zA-Z\s]{0,30}?\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            candidate = _trim_owner_trailing_noise(m.group(1))
            if candidate not in VehicleInsuranceService._OWNER_NAME_EXCLUDE:
                return candidate

        # 「所有人」后为非汉字（如 0vna/Owner 等噪声）+ 换行，姓名在下一行
        m = re.search(r'所有人[^\u4e00-\u9fff\n]*\s*\n\s*([\u4e00-\u9fff]{2,4})', normalized)
        if m:
            candidate = _trim_owner_trailing_noise(m.group(1))
            if candidate not in ('效期限', '效期至', '期至', '有效期'):
                return candidate

        # 「所有人」被 OCR 成「所Om」等无「人」字：所 + 英文字母/空格/换行 + 2～4 汉字
        m = re.search(r'所\s*[a-zA-Z\s]+\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            candidate = _trim_owner_trailing_noise(m.group(1))
            if candidate not in VehicleInsuranceService._OWNER_NAME_EXCLUDE:
                return candidate

        # 带 "Owne" 标记（姓名在 Owne 前）
        m = re.search(r'([\u4e00-\u9fff]{2,4})\s*O(?:wne|wner)', text)
        if m:
            return _trim_owner_trailing_noise(m.group(1))

        # Owner/Owne 在姓名前（如「务 Owne 务冲冲」）
        m = re.search(r'O(?:wne|wner)\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            candidate = _trim_owner_trailing_noise(m.group(1))
            if candidate not in VehicleInsuranceService._OWNER_NAME_EXCLUDE:
                return candidate

        # 尝试 "厕有" / "肃有" 等 OCR 误识别 — 取"有"后面的中文名；排除「有效期至」等误匹配
        m = re.search(r'[\u4e00-\u9fff]有\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            candidate = m.group(1)
            if candidate not in ('效期限', '效期至', '期至', '有效期'):
                return _trim_owner_trailing_noise(candidate)

        return None

    @staticmethod
    def _is_insurance_type(content: str) -> bool:
        return any(kw in content for kw in INSURANCE_KEYWORDS)

    # ------------------------------------------------------------------
    # OCR LLM fallback（规则解析失败时）
    # ------------------------------------------------------------------

    @staticmethod
    def _ocr_normalize_for_match(ocr_text: str) -> str:
        t = ocr_text.replace("\n", "").replace("\r", "")
        return re.sub(r"\s+", "", t)

    @staticmethod
    def _parse_llm_ocr_json_response(content: str) -> Optional[Dict[str, Any]]:
        if not content or not content.strip():
            return None
        s = content.strip()
        if s.startswith("```"):
            s = re.sub(r"^```\w*\n?", "", s)
            s = re.sub(r"\n?```\s*$", "", s)
        start, end = s.find("{"), s.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            obj = json.loads(s[start : end + 1])
        except (json.JSONDecodeError, TypeError):
            return None
        return obj if isinstance(obj, dict) else None

    @staticmethod
    def _llm_extracted_name_valid(name: str, ocr_norm: str) -> bool:
        if len(name) < 2 or len(name) > 4:
            return False
        if not re.fullmatch(r"[\u4e00-\u9fff]+", name):
            return False
        return name in ocr_norm

    def _try_llm_ocr_fallback_merge(
        self,
        img_type: str,
        ocr_text: str,
        insured_name: Optional[str],
        id_number: Optional[str],
        plate_number: Optional[str],
        vehicle_owner_name: Optional[str],
    ) -> Optional[Dict[str, Optional[str]]]:
        if img_type not in _OCR_LLM_DOC_LINES:
            return None
        ocr_norm = self._ocr_normalize_for_match(ocr_text)
        doc = _OCR_LLM_DOC_LINES[img_type]
        system = (
            "你是证件信息抽取工具。根据用户给出的 OCR 文本（可能有错字、空格、断行错乱），"
            "只输出一个 JSON 对象，不要使用 markdown 代码块，不要其它说明文字。\n"
            "字段：insured_name, id_number, plate_number, vehicle_owner_name（值为 JSON 字符串或 null）。\n"
            "所有非 null 字符串必须能在 OCR 原文中找到明确依据（连续子串）；不得编造。\n\n"
            f"{doc}"
        )
        user_body = ocr_text[:OCR_LLM_MAX_USER_CHARS]
        user = f"OCR 全文如下：\n---\n{user_body}\n---\n仅输出 JSON。"
        try:
            llm = LLMService(self.db)
            req = ChatRequest(
                messages=[
                    ChatMessage(role=MessageRole.SYSTEM, content=system),
                    ChatMessage(role=MessageRole.USER, content=user),
                ],
                max_tokens=512,
                temperature=0.1,
            )
            resp = llm.sync_chat_request(req)
            llm_raw = self._parse_llm_ocr_json_response(resp.content or "")
        except Exception as e:
            api_logger.warning("[VehicleInsurance] OCR LLM 回退失败: %s", e)
            return None
        if not llm_raw:
            return None

        out: Dict[str, Optional[str]] = {
            "insured_name": insured_name,
            "id_number": id_number,
            "plate_number": plate_number,
            "vehicle_owner_name": vehicle_owner_name,
        }
        for key in ("insured_name", "id_number", "plate_number", "vehicle_owner_name"):
            if out.get(key):
                continue
            val = llm_raw.get(key)
            if val is None or not isinstance(val, str):
                continue
            val = val.strip()
            if not val:
                continue
            if key in ("insured_name", "vehicle_owner_name"):
                if self._llm_extracted_name_valid(val, ocr_norm):
                    out[key] = val
            elif key == "id_number":
                compact = re.sub(r"\s+", "", val)
                m = ID_NUMBER_PATTERN.search(compact)
                if m:
                    cand = m.group(0)
                    if cand in ocr_norm or cand.upper() in ocr_norm.upper():
                        out[key] = cand
            elif key == "plate_number":
                compact = re.sub(r"\s+", "", val)
                m = PLATE_PATTERN.search(compact)
                if m:
                    cand = m.group(0)
                    if cand in ocr_norm:
                        out[key] = cand
        return out

    # ------------------------------------------------------------------
    # Content parsing
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_image_content(message_content: str) -> Tuple[Optional[str], Optional[str]]:
        """从 image 类型的 message_content 中提取图片文件名和 OCR 文字。

        支持两种格式（兼容旧消息）:
          - JSON: "abc.png {\"text\": \"识别文字\"}" 或 "[图片消息] {\"text\": \"...\"}"
          - 旧格式: "abc.png {text: \"识别文字\"}"
        """
        ocr_text = None
        json_start = message_content.rfind("{")
        if json_start >= 0:
            try:
                obj = json.loads(message_content[json_start:])
                if isinstance(obj, dict):
                    ocr_text = obj.get("text")
                    if ocr_text is not None and not isinstance(ocr_text, str):
                        ocr_text = None
            except (json.JSONDecodeError, TypeError):
                pass
        if ocr_text is None or (isinstance(ocr_text, str) and not ocr_text.strip()):
            text_match = TEXT_EXTRACT_PATTERN.search(message_content)
            if text_match:
                ocr_text = text_match.group(1)
                json_start = text_match.start()

        # 文件名是 {...} 之前的部分
        if json_start >= 0:
            filename_part = message_content[:json_start].strip()
        else:
            filename_part = message_content.strip()

        # 排除 "[图片消息]" 等非文件名前缀
        if filename_part.startswith('[') or not filename_part:
            filename_part = None

        return filename_part, (ocr_text if ocr_text else None)

    # ------------------------------------------------------------------
    # Timer
    # ------------------------------------------------------------------

    def _start_reminder_timer(self, state: InsuranceCollectionState):
        state.cancel_timer()
        timer = threading.Timer(
            self.REMINDER_TIMEOUT,
            self._on_reminder_timeout,
            args=(state.group_name, state.sender_name),
        )
        timer.daemon = True
        timer.start()
        state.timer = timer
        api_logger.info(
            "[VehicleInsurance] 启动 %ds 提醒计时器 - sender=%s",
            self.REMINDER_TIMEOUT, state.sender_name,
        )

    def _on_reminder_timeout(self, group_name: str, sender_name: str):
        key = (group_name, sender_name)
        with self._lock:
            state = self._states.get(key)
            if state is None:
                return
            if state.is_complete():
                return

        missing = state.missing_items()
        if missing:
            msg = f"@{sender_name} 您的车辆保险信息还不完整，请补充以下信息：\n" + \
                  "\n".join(f"- {item}" for item in missing)
            self._send_message(group_name, msg)
            api_logger.info("[VehicleInsurance] 已发送补全提醒 - sender=%s, missing=%s", sender_name, missing)

    # ------------------------------------------------------------------
    # Completion & forwarding
    # ------------------------------------------------------------------

    def _on_collection_complete(
        self, state: InsuranceCollectionState, insure_groups: List[List],
    ):
        state.cancel_timer()

        if state.plate_number and (state.id_number or state.phone_number):
            update_plate_policyholder_map(
                state.plate_number, state.id_number, state.phone_number,
            )
            api_logger.info(
                "[VehicleInsurance] 已更新车牌投保人映射 - plate=%s", state.plate_number,
            )

        summary = (
            f"{state.plate_number} {state.vehicle_owner_name}\n"
            f"投被保 {state.insured_name}{state.phone_number}\n"
            f"{state.insurance_type}"
        )

        province_char = state.plate_number[0] if state.plate_number else ""
        target_groups = self._find_target_groups(province_char, insure_groups)

        if not target_groups:
            api_logger.warning(
                "[VehicleInsurance] 未找到匹配的保险群 - plate=%s, province=%s",
                state.plate_number, province_char,
            )
            self._send_message(
                state.group_name,
                f"@{state.sender_name} 未找到能处理 {province_char} 牌照的保险群，请联系管理员。",
            )
            return

        api_logger.info(
            "[VehicleInsurance] 转发到 %d 个保险群: %s", len(target_groups), target_groups,
        )

        # 先在当前群发送汇总
        self._send_message(state.group_name, summary)

        # 同一张图可能占多个槽位（如正反一体、一图多证），按路径去重后每张只转发一次
        images = list(dict.fromkeys(state.collected_images()))
        for target_group in target_groups:
            for img_filename in images:
                # 上游可能是绝对路径或相对路径（如 uploads/images/图片_xxx.png），仅纯文件名时才拼接 IMAGE_DIR
                if os.path.isabs(img_filename) or os.sep in img_filename or "/" in img_filename:
                    img_path = img_filename
                else:
                    img_path = os.path.join(IMAGE_DIR, img_filename)
                self._send_image(target_group, img_path)
                time.sleep(0.5)
            self._send_message(target_group, summary)

    @staticmethod
    def _find_target_groups(
        province_char: str, insure_groups: List[List],
    ) -> List[str]:
        targets = []
        for group_entry in insure_groups:
            if len(group_entry) < 2:
                continue
            group_name = group_entry[0]
            provinces = group_entry[1]
            if province_char in provinces:
                targets.append(group_name)
        return targets

    # ------------------------------------------------------------------
    # State management
    # ------------------------------------------------------------------

    def _get_or_create_state(
        self, key: Tuple[str, str], group_name: str, sender_name: str,
    ) -> InsuranceCollectionState:
        with self._lock:
            if key not in self._states:
                self._states[key] = InsuranceCollectionState(
                    sender_name=sender_name,
                    group_name=group_name,
                )
            return self._states[key]

    def _reset_state(self, key: Tuple[str, str]):
        with self._lock:
            state = self._states.pop(key, None)
            if state:
                state.cancel_timer()

    # ------------------------------------------------------------------
    # Messaging
    # ------------------------------------------------------------------

    def _send_message(
        self, group_name: str, content: str, message_type: MessageType = MessageType.TEXT,
    ) -> Dict[str, Any]:
        try:
            if not group_name:
                return {"success": False, "message": "缺少群组/私聊名称"}

            from core.wechat_manager import get_wechat_service
            wechat_service = get_wechat_service()
            message_send = MessageSend(
                chat_id=group_name,
                content=content,
                message_type=message_type,
            )
            send_result = wechat_service.send_message(message_send)
            if send_result.success:
                return {"success": True, "message": content}
            else:
                api_logger.warning("[VehicleInsurance] 消息发送失败: %s", send_result.error)
                return {"success": False, "message": f"发送消息失败: {send_result.error}"}
        except Exception as e:
            api_logger.error(f"[VehicleInsurance] 发送消息异常: {e}")
            return {"success": False, "message": f"发送消息异常: {str(e)}"}

    def _send_image(self, group_name: str, image_path: str) -> Dict[str, Any]:
        return self._send_message(group_name, image_path, MessageType.IMAGE)
