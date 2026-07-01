"""
车辆保险保单信息提取与转发服务
从保单图片的 OCR 文本中识别保单类型，提取关键信息，转发到指定群。
"""
import json
import os
import re
import time
from typing import Dict, Any, Optional, List, Tuple

from sqlalchemy.orm import Session

from schemas.wechat import MessageSend, MessageType
from config.logging import api_logger

IMAGE_DIR = os.path.join("uploads", "images")

TEXT_EXTRACT_PATTERN = re.compile(
    r'\{[\s"]*text[\s"]*:\s*["\']([^"\']*)["\']\s*\}',
    re.DOTALL,
)

PLATE_PATTERN = re.compile(
    r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤川青藏琼宁]'
    r'[A-HJ-NP-Z]'
    r'[-·.]?'
    r'[A-HJ-NP-Z0-9]{4,5}'
    r'[A-HJ-NP-Z0-9挂学警港澳]?'
)

AMOUNT_PATTERN = re.compile(r'[￥¥]?\s*(\d[\d,]*\.?\d*)')


# =====================================================================
# 保单类型定义 —— (名称, 识别函数, 提取函数名)
# classify 按此顺序逐一尝试，首个命中即返回
# =====================================================================

def _id_guoyuan(t: str) -> bool:
    return 'GUOYUAN' in t or ('承保险种' in t and '号牌号码' in t)


def _id_hengbang(t: str) -> bool:
    return '光博建议折扣率' in t or '恒邦分' in t


def _id_liberty(t: str) -> bool:
    return '利宝保险' in t or 'Liberty' in t


def _id_pingan_private(t: str) -> bool:
    return '报价单(私人)' in t or '报价单（私人）' in t


def _id_picc(t: str) -> bool:
    return '中国人民保险' in t


def _id_taikang(t: str) -> bool:
    return '泰康在线' in t or 'TK.CN' in t or 'tk.cn' in t.lower()


def _id_zhongcheng(t: str) -> bool:
    return '众诚' in t and '报价单' in t


def _id_dajia(t: str) -> bool:
    return '大家保险' in t or '大家财产保险' in t


def _id_zhongmei_chexian(t: str) -> bool:
    return '中煤保险' in t and '车险报价单' in t


def _id_zhongyuan(t: str) -> bool:
    return '中原农业保险' in t


def _id_pingan_chexian(t: str) -> bool:
    return ('中国平安' in t or 'PINGAN' in t) and '车险报价单' in t


def _id_aiche(t: str) -> bool:
    return '爱车的保险方案' in t


def _id_dinghe(t: str) -> bool:
    return '您的机动车辆投保基本信息如下' in t or '您的机动车情投保基本信息如下' in t


def _id_taibao_renwo(t: str) -> bool:
    return '展示保障明细' in t and '非车产品' in t


def _id_standard_quotation(t: str) -> bool:
    """标准报价单：'机动车保险报价单' + '报价时间:' + 有合计行"""
    if '机动车保险报价单' not in t:
        return False
    if '报价时间' not in t:
        return False
    return '保费合计' in t


def _id_external_quotation(t: str) -> bool:
    """XX 财险报价单 / XX 报价单：有 '报价单' + '被保险人:' + '总金额'"""
    return '报价单' in t and '被保险人' in t and '总金额' in t


POLICY_TYPES: List[Tuple[str, Any, str]] = [
    ('国元农险', _id_guoyuan, '_extract_guoyuan'),
    ('恒邦光博', _id_hengbang, '_extract_hengbang'),
    ('利宝保险', _id_liberty, '_extract_liberty'),
    ('平安报价单(私人)', _id_pingan_private, '_extract_pingan_private'),
    ('中国人民保险', _id_picc, '_extract_picc'),
    ('泰康在线', _id_taikang, '_extract_taikang'),
    ('众诚汽车保险', _id_zhongcheng, '_extract_zhongcheng'),
    ('大家保险', _id_dajia, '_extract_dajia'),
    ('中煤保险车险报价单', _id_zhongmei_chexian, '_extract_zhongmei_chexian'),
    ('中原农业保险', _id_zhongyuan, '_extract_zhongyuan'),
    ('平安车险报价单', _id_pingan_chexian, '_extract_pingan_chexian'),
    ('爱车的保险方案', _id_aiche, '_extract_aiche'),
    ('鼎和投保信息', _id_dinghe, '_extract_dinghe'),
    ('太保任我行', _id_taibao_renwo, '_extract_taibao_renwo'),
    ('标准报价单', _id_standard_quotation, '_extract_standard_quotation'),
    ('外部财险报价单', _id_external_quotation, '_extract_external_quotation'),
]


# =====================================================================
# 通用提取工具
# =====================================================================

def _clean(text: str) -> str:
    """去除空白"""
    return re.sub(r'\s+', '', text)


def _find_plate(text: str) -> str:
    """从文本中提取车牌号，去掉连字符/点号"""
    m = PLATE_PATTERN.search(text.replace(' ', ''))
    if m:
        raw = m.group(0)
        return raw.replace('.', '').replace('·', '').replace('-', '')
    return ''


def _find_amount_after(text: str, label: str, search_range: int = 80) -> str:
    """在 label 后的 search_range 个字符内寻找第一个金额数字"""
    idx = text.find(label)
    if idx < 0:
        return ''
    after = text[idx + len(label):idx + len(label) + search_range]
    m = re.search(r'(\d[\d,]*\.?\d*)', after)
    if m:
        return m.group(1).replace(',', '')
    return ''


def _find_amount_after_pattern(text: str, pattern: str, search_range: int = 80) -> str:
    """使用正则 pattern 定位锚点，然后在其后查找金额"""
    m = re.search(pattern, text)
    if not m:
        return ''
    start = m.end()
    after = text[start:start + search_range]
    m2 = re.search(r'(\d[\d,]*\.?\d*)', after)
    if m2:
        return m2.group(1).replace(',', '')
    return ''


def _find_chinese_name_after(text: str, label: str, max_chars: int = 40) -> str:
    """在 label 后寻找中文姓名 (2-4 个汉字)。
    跳过冒号、空白、换行后搜索。
    """
    idx = text.find(label)
    if idx < 0:
        return ''
    after = text[idx + len(label):idx + len(label) + max_chars]
    after = after.lstrip(':： \t,，')
    after = after.lstrip('\n')
    m = re.search(r'([\u4e00-\u9fff]{2,4})', after)
    return m.group(1) if m else ''


def _find_name_before(text: str, label: str, max_chars: int = 20) -> str:
    """在 label 前寻找中文姓名"""
    idx = text.find(label)
    if idx < 0:
        return ''
    before = text[max(0, idx - max_chars):idx]
    matches = re.findall(r'([\u4e00-\u9fff]{2,4})', before)
    return matches[-1] if matches else ''


# =====================================================================
# 服务类
# =====================================================================

class VehicleInsurancePolicyService:
    """车辆保险保单信息提取与转发服务"""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def handleCommand(
        self,
        context: Dict[str, Any],
        target_group: str = "",
    ) -> Dict[str, Any]:
        try:
            message_content = (context.get("message_content") or "").strip()
            message_type = (context.get("message_type") or "text").lower()
            group_name = context.get("group_name", "")
            sender_name = context.get("sender_name", "")

            api_logger.info(
                "[PolicyExtract] handleCommand - group=%s, sender=%s, type=%s, target=%s",
                group_name, sender_name, message_type, target_group,
            )

            if message_type != "image":
                return {"success": False, "message": "仅支持图片消息"}

            image_filename, ocr_text = self._parse_image_content(message_content)
            if not ocr_text:
                return {"success": False, "message": "图片 OCR 识别失败"}

            policy_type, info = self._classify_and_extract(ocr_text)
            if not policy_type:
                api_logger.warning(
                    "[PolicyExtract] 未识别保单类型, ocr_preview=%s", ocr_text[:100],
                )
                return {"success": False, "message": "未识别的保单类型"}

            api_logger.info(
                "[PolicyExtract] 识别类型=%s, info=%s", policy_type, info,
            )

            self._enrich_with_policyholder_info(info)
            formatted = self._format_message(info)

            if target_group:
                if image_filename:
                    img_path = self._resolve_image_path(image_filename)
                    self._send_message(target_group, img_path, MessageType.IMAGE)
                    time.sleep(0.5)
                self._send_message(target_group, formatted)

            return {
                "success": True,
                "message": f"保单识别成功 ({policy_type})",
                "policy_type": policy_type,
                "data": info,
                "formatted": formatted,
            }

        except Exception as e:
            api_logger.error("[PolicyExtract] handleCommand 异常: %s", e)
            import traceback
            api_logger.error("[PolicyExtract] %s", traceback.format_exc())
            return {"success": False, "message": f"处理失败: {e}"}

    # ------------------------------------------------------------------
    # 分类 + 提取
    # ------------------------------------------------------------------

    def _classify_and_extract(self, ocr_text: str) -> Tuple[Optional[str], Dict[str, str]]:
        for name, id_func, extract_method_name in POLICY_TYPES:
            if id_func(ocr_text):
                extractor = getattr(self, extract_method_name)
                info = extractor(ocr_text)
                return name, info
        return None, {}

    @staticmethod
    def classify_policy_type(ocr_text: str) -> Optional[str]:
        """仅分类，返回类型名称（供外部/测试调用）"""
        for name, id_func, _ in POLICY_TYPES:
            if id_func(ocr_text):
                return name
        return None

    # ------------------------------------------------------------------
    # 各格式提取器
    # ------------------------------------------------------------------

    def _extract_guoyuan(self, text: str) -> Dict[str, str]:
        """国元农险 / GUOYUAN AGRICULTURAL
        格式特点：
        1. 投保人：header 后第一个中文名（2-4字），在车牌前或紧随其后
        2. 行驶证车主：紧挨在「自20XX年」行之前的那个中文名
        3. 交强险：从「760元\n交强险\n合计」或「保险费(元)\nXXX」取
        4. 车船税/驾乘险：从「XXX.XX元\nXX.XX元\n0元」取第一、第二个数
        5. 商业险：从「商业险\n合计\nXXX元」取（仅部分样本有）
        """
        plate = _find_plate(text)

        # Owner: 紧挨在「自20XX年」行之前的那个中文名
        owner = ''
        m = re.search(r'([\u4e00-\u9fff]{2,4})\s*\n\s*自20\d{2}年', text)
        if m:
            owner = m.group(1)
        if not owner:
            owner = _find_chinese_name_after(text, '行驶证车主')

        # Policyholder: 投保人对应的值。模式1: 中文名\n豫G...；模式2: 豫G... 之后第一个有效人名（网格布局）
        policyholder = ''
        skip_ph = {'投保人', '号牌号码', '机动车', '机动车种', '机动车保', '保险', '保险期间', '报价单', '种类', '初次', '登记', '日期',
                   '客车', '发动机', '核定', '载客', '载质', '使用', '年限', '排量', '功率', '报价', '厂牌', '型号', '车架',
                   '行驶', '车主', '驾乘', '家财', '被保人', '五菱', '江铃', '红旗'}
        m_ph = re.search(r'([\u4e00-\u9fff]{2,4})\s*\n\s*[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤川青藏琼宁][A-HJ-NP-Z]', text)
        if m_ph:
            candidate = m_ph.group(1)
            if candidate not in skip_ph and candidate != owner:
                policyholder = candidate
        if not policyholder and plate:
            m_plate = re.search(re.escape(plate[:2]) + r'[^\n]*', text)
            if m_plate:
                after_plate = text[m_plate.end():m_plate.end() + 200]
                for nm in re.finditer(r'([\u4e00-\u9fff]{2,4})', after_plate):
                    candidate = nm.group(1)
                    if candidate not in skip_ph and candidate != owner:
                        policyholder = candidate
                        break

        # Compulsory: 「760元\n交强险\n合计」或「保险费(元)\nXXX」
        compulsory = ''
        m = re.search(r'([\d.]+)\s*元\s*\n\s*交强险\s*\n\s*合计', text)
        if m:
            compulsory = m.group(1)
        if not compulsory:
            m = re.search(r'保险费\(元\)\s*\n\s*(\d+)', text)
            if m:
                compulsory = m.group(1)

        # Commercial: 「商业险\n合计\nXXX元」
        commercial = ''
        m = re.search(r'商业险\s*\n\s*合计\s*\n\s*([\d.]+)\s*元', text)
        if m:
            commercial = m.group(1)

        # Vehicle tax & driver insurance: 「300.00元\n50.00元\n0元」或「420.00元\n50.00元\n0元」
        vehicle_tax = ''
        driver_ins = ''
        m = re.search(r'车船税\s*\n\s*合计\s*\n\s*([\d.]+)\s*元', text)
        if m:
            vehicle_tax = m.group(1)
        m = re.search(r'驾乘险\s*\n\s*合计\s*\n\s*([\d.]+)\s*元', text)
        if m:
            driver_ins = m.group(1)
        if not vehicle_tax or not driver_ins:
            m2 = re.search(r'([\d.]+)\s*元\s*\n\s*([\d.]+)\s*元\s*\n\s*\d+\s*元\s*\n\s*壹', text)
            if m2:
                vehicle_tax = vehicle_tax or m2.group(1)
                driver_ins = driver_ins or m2.group(2)
            if not vehicle_tax or not driver_ins:
                m3 = re.search(r'车船税\s*\n\s*合计\s*\n\s*([\d.]+)\s*元\s*\n\s*驾乘险\s*\n\s*合计\s*\n\s*([\d.]+)\s*元', text)
                if m3:
                    vehicle_tax = vehicle_tax or m3.group(1)
                    driver_ins = driver_ins or m3.group(2)
            if not vehicle_tax or not driver_ins:
                m4 = re.search(r'([\d.]+)元\s*\n\s*([\d.]+)元\s*\n\s*0元', text)
                if m4:
                    vehicle_tax = vehicle_tax or m4.group(1)
                    driver_ins = driver_ins or m4.group(2)

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_hengbang(self, text: str) -> Dict[str, str]:
        """恒邦/光博格式"""
        plate = _find_plate(text)

        compulsory = _find_amount_after_pattern(text, r'交强险\s*[￥¥]', 30)
        commercial = _find_amount_after_pattern(text, r'商业险\s*[￥¥]', 30)
        vehicle_tax = _find_amount_after_pattern(text, r'车船税\s*[￥¥]', 30)

        return self._build_info(plate, '', '', compulsory, commercial, vehicle_tax, '')

    def _extract_liberty(self, text: str) -> Dict[str, str]:
        """利宝保险 (Liberty)
        格式：车主: 在一行，值可能在下一行或同一行的后面。
        被保险人:xxx 和 投保人: xxx 类似。
        交强险金额在 '交强险\n950.00' 这种格式中。
        """
        plate = _find_plate(text)

        owner = ''
        lines = text.split('\n')
        plate_line_idx = -1
        for i, line in enumerate(lines):
            if plate and plate[:2] in line.replace(' ', '').replace('.', '').replace('-', ''):
                plate_line_idx = i
                break
        if plate_line_idx >= 0 and plate_line_idx + 1 < len(lines):
            nm = re.search(r'^([\u4e00-\u9fff]{2,4})$', lines[plate_line_idx + 1].strip())
            if nm:
                owner = nm.group(1)

        policyholder = ''
        m = re.search(r'被保险人[:：]\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            policyholder = m.group(1)
        if not policyholder:
            m = re.search(r'投保人[:：]\s*\n?\s*([\u4e00-\u9fff]{2,4})', text)
            if m:
                policyholder = m.group(1)

        compulsory = ''
        m = re.search(r'交强险\n([\d,.]+)', text)
        if m:
            compulsory = m.group(1).replace(',', '')
        if not compulsory:
            compulsory = _find_amount_after(text, '交强险', 60)

        vehicle_tax = ''
        m = re.search(r'车船税\n([\d,.]+)', text)
        if m:
            vehicle_tax = m.group(1).replace(',', '')
        if not vehicle_tax:
            vehicle_tax = _find_amount_after(text, '车船税', 40)

        return self._build_info(plate, owner, policyholder, compulsory, '', vehicle_tax, '')

    def _extract_pingan_private(self, text: str) -> Dict[str, str]:
        """中国平安 报价单(私人)"""
        plate = _find_plate(text)

        owner = ''
        m = re.search(r'行驶证车主[:：]\s*([\u4e00-\u9fff]{2,3})(?=行驶证|[^\u4e00-\u9fff])', text)
        if m:
            owner = m.group(1)
        if not owner:
            m = re.search(r'行驶证车主[:：]\s*([\u4e00-\u9fff]{2,4})', text)
            if m:
                owner = m.group(1)

        policyholder = ''
        m = re.search(r'投保人名称[:：]\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            val = m.group(1)
            if val not in ('商业险',):
                policyholder = val

        compulsory = _find_amount_after(text, '交强险保费合计:') or _find_amount_after(text, '交强险保费合计：')
        commercial = _find_amount_after(text, '商业险保费合计:') or _find_amount_after(text, '商业险保费合计：')
        vehicle_tax = _find_amount_after(text, '车船税税款合计:') or _find_amount_after(text, '车船税税款合计：')

        driver_ins = ''
        m = re.search(r'平安车主尊享保障保费合计[:：]?\s*(\d[\d,.]*)', text)
        if m:
            val = m.group(1).replace(',', '')
            if float(val) > 0:
                driver_ins = val

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_picc(self, text: str) -> Dict[str, str]:
        """中国人民保险
        格式特殊：'投保人姓名/名称' 在一行，值可能在前面或后面的行。
        如 '姚均跃投保人姓名/名称' 或 '车主姓名/名称\n王文霞'
        """
        plate = _find_plate(text)

        owner = ''
        m = re.search(r'([\u4e00-\u9fff]{2,4})\s*车主姓名/名称', text)
        if m:
            owner = m.group(1)
        if not owner:
            m = re.search(r'车主姓名/名称\s*\n?\s*([\u4e00-\u9fff]{2,4})', text)
            if m:
                owner = m.group(1)

        policyholder = ''
        m = re.search(r'([\u4e00-\u9fff]{2,4})\s*投保人姓名/名称', text)
        if m:
            policyholder = m.group(1)
        if not policyholder:
            m = re.search(r'投保人姓名/名称\s*\n?\s*([\u4e00-\u9fff]{2,4})', text)
            if m:
                policyholder = m.group(1)

        compulsory = ''
        m = re.search(r'机动车交通事故责任强制保险\s*\n?\s*([\d,.]+)', text)
        if m:
            compulsory = m.group(1).replace(',', '')
        if not compulsory:
            m = re.search(r'机动车交通事故责任强制险\s*\n?\s*([\d,.]+)', text)
            if m:
                compulsory = m.group(1).replace(',', '')

        vehicle_tax = _find_amount_after(text, '车船税', 40)

        commercial = ''
        m = re.search(r'商业险\s*保费合计\s*([\d,.]+)', text)
        if m:
            commercial = m.group(1).replace(',', '')

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, '')

    def _extract_taikang(self, text: str) -> Dict[str, str]:
        """泰康在线
        格式：标签和值分离。'车主' 是一个标签行，其值在后面的值块中。
        交强险保费合计 后面可能有 (折扣:0.65) 等。
        车船税 = 总计 - 交强险
        """
        plate = _find_plate(text)

        owner = ''
        lines = text.split('\n')
        # 找 '车主' 标签行的索引
        car_owner_idx = -1
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped == '车主':
                car_owner_idx = i
                break

        if car_owner_idx >= 0:
            # 泰康格式为两列：标签列在上，值列在下。
            # '车主' 的值出现在合计数字之后的第一个中文名行。
            # 找 '合计' 行后的第一个中文名
            for j in range(car_owner_idx + 1, len(lines)):
                stripped = lines[j].strip()
                if stripped == '合计':
                    for k in range(j + 1, min(j + 10, len(lines))):
                        nm = re.match(r'^([\u4e00-\u9fff]{2,4})$', lines[k].strip())
                        if nm:
                            candidate = nm.group(1)
                            if candidate not in ('家庭自用', '非营业', '燃油', '客车'):
                                owner = candidate
                                break
                    break

        policyholder = ''

        compulsory = ''
        m = re.search(r'交强险保费合计\s*([\d,.]+)', text)
        if m:
            compulsory = m.group(1).replace(',', '')

        vehicle_tax = ''
        # 车船税的值在合计行后的值块中 (如 line 31: 726.48)
        # 合计 = 交强 + 车船税；只匹配独立一行的「合计」(避免匹配到「交强险保费合计」)
        m_total = re.search(r'\n合计\s*\n\s*([\d,.]+)', text)
        if m_total and compulsory:
            try:
                total = float(m_total.group(1).replace(',', ''))
                comp = float(compulsory)
                tax = total - comp
                if tax > 0:
                    vehicle_tax = f"{tax:.2f}".rstrip('0').rstrip('.')
            except ValueError:
                pass

        return self._build_info(plate, owner, policyholder, compulsory, '', vehicle_tax, '')

    def _extract_zhongcheng(self, text: str) -> Dict[str, str]:
        """众诚汽车保险
        标签和值在不同行。车主标签后面紧跟其他标签，值在后面的行。
        数字行末尾: 商业险合计\n交强险合计\n车船税 对应倒数第三、二、一个数
        """
        plate = _find_plate(text)

        owner = ''
        lines = text.split('\n')
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped == '车主':
                for j in range(i + 1, min(i + 15, len(lines))):
                    nm = re.match(r'^([\u4e00-\u9fff]{2,4})', lines[j].strip())
                    if nm:
                        candidate = nm.group(1)
                        if candidate not in ('交强险起', '使用性质', '初登日期', '非营业', '险别', '车辆损失'):
                            owner = candidate
                            break
                break

        policyholder = ''

        commercial = ''
        compulsory = ''
        vehicle_tax = ''

        m = re.search(r'商业险合计\n交强险合计\n车船税\n', text)
        if m:
            after = text[m.end():]
            end_mark = after.find('尊')
            if end_mark < 0:
                end_mark = after.find('合计:')
            if end_mark < 0:
                end_mark = 80
            nums = re.findall(r'([\d.]+)', after[:end_mark])
            if len(nums) >= 3:
                commercial = nums[-3]
                compulsory = nums[-2]
                vehicle_tax = nums[-1]

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, '')

    def _extract_dajia(self, text: str) -> Dict[str, str]:
        """大家保险
        标签和值分离在不同块:
        标签块: 报价时间\n行驶证车主\n投保人名称\n被保人名称\n...
        值块: 2026年...\n张春主\n张春凤\n张春凤\n...
        金额: ¥1099.31\n¥756.0\n¥343.31 (包含车船税=交强, 交强, 车船税)
        """
        plate = _find_plate(text)

        owner = ''
        policyholder = ''
        lines = text.split('\n')
        # 找包含 '行驶证车主' 的标签块
        for i, line in enumerate(lines):
            if '行驶证车主' in line:
                # 从这行往后找到日期行 (值块开始)
                for j in range(i + 1, min(i + 20, len(lines))):
                    if re.match(r'^20\d{2}年', lines[j].strip()):
                        # 从日期行后面找名字
                        for k in range(j + 1, min(j + 5, len(lines))):
                            nm = re.search(r'([\u4e00-\u9fff]{2,4})', lines[k])
                            if nm:
                                candidate = nm.group(1)
                                if not owner:
                                    owner = candidate
                                elif not policyholder:
                                    policyholder = candidate
                                    break
                        break
                break

        compulsory = ''
        vehicle_tax = ''
        # 标签行: 交强险(包含车船税)\n交强险\n车船税
        # 值行: ¥1099.31\n¥756.0\n¥343.31
        # 第二个 ¥ 是交强险，第三个 ¥ 是车船税
        m = re.search(r'[¥￥]\s*([\d,.]+)\s*\n\s*[¥￥]\s*([\d,.]+)\s*\n\s*[¥￥]\s*([\d,.]+)', text)
        if m:
            total_with_tax = m.group(1).replace(',', '')
            compulsory = m.group(2).replace(',', '')
            vehicle_tax = m.group(3).replace(',', '')
        else:
            m = re.search(r'交强险\s*\n?\s*[¥￥]\s*([\d,.]+)', text)
            if m:
                compulsory = m.group(1).replace(',', '')
            m = re.search(r'车船税\s*\n?\s*[¥￥]\s*([\d,.]+)', text)
            if m:
                vehicle_tax = m.group(1).replace(',', '')

        commercial = ''
        # 商业险金额通常是最大的 ¥ 值或在 '保费(元)' 后
        m = re.search(r'保费\(元\)\s*\n?\s*[¥￥]\s*([\d,.]+)', text)
        if m:
            commercial = m.group(1).replace(',', '')
        if not commercial:
            for amt in amounts:
                try:
                    val = float(amt.replace(',', ''))
                    if val > 1500:
                        commercial = amt.replace(',', '')
                        break
                except ValueError:
                    pass

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, '')

    def _extract_zhongmei_chexian(self, text: str) -> Dict[str, str]:
        """中煤保险 + 车险报价单"""
        plate = _find_plate(text)

        owner = ''
        m = re.search(r'行驶证车主[:：]\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            owner = m.group(1)

        policyholder = ''
        m = re.search(r'投保人名称[:：]\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            policyholder = m.group(1)

        compulsory = _find_amount_after(text, '交强险保费合计', 30)
        commercial = _find_amount_after(text, '商业险保费合计', 30)
        vehicle_tax = _find_amount_after(text, '车船税税款合计', 30)

        driver_ins = ''
        m = re.search(r'驾乘安心.*?保费合计[:：]?\s*(\d[\d,.]*)', text)
        if not m:
            m = re.search(r'驾乘安心.*?\((\d[\d,.]*)\s*元\)', text)
        if m:
            driver_ins = m.group(1).replace(',', '')

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_zhongyuan(self, text: str) -> Dict[str, str]:
        """中原农业保险
        格式：'商业险\n1 297.56\n交强险\n760.00\n车船税\n300.00'
        注意数字中可能有空格如 '1 297.56'。
        """
        plate = _find_plate(text)
        owner = _find_chinese_name_after(text, '车主:') or _find_chinese_name_after(text, '车主：')
        policyholder = _find_chinese_name_after(text, '投保人:') or _find_chinese_name_after(text, '投保人：')

        compulsory = ''
        m = re.search(r'交强险\s*\n\s*([\d\s,.]+)', text)
        if m:
            compulsory = m.group(1).replace(' ', '').replace(',', '').strip()
        if not compulsory:
            compulsory = _find_amount_after(text, '交强险', 30)

        commercial = ''
        m = re.search(r'商业险\s*\n\s*([\d\s,.]+)', text)
        if m:
            commercial = m.group(1).replace(' ', '').replace(',', '').strip()

        vehicle_tax = ''
        m = re.search(r'车船税\s*\n\s*([\d\s,.]+)', text)
        if m:
            vehicle_tax = m.group(1).replace(' ', '').replace(',', '').strip()
        if not vehicle_tax:
            vehicle_tax = _find_amount_after(text, '车船税', 30)

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, '')

    def _extract_pingan_chexian(self, text: str) -> Dict[str, str]:
        """中国平安 车险报价单"""
        plate = _find_plate(text)
        owner = _find_chinese_name_after(text, '行驶证车主:') or _find_chinese_name_after(text, '行驶证车主：')
        policyholder = _find_chinese_name_after(text, '投保人名称:') or _find_chinese_name_after(text, '投保人名称：')

        compulsory = _find_amount_after(text, '交强险保费合计', 30)
        commercial = _find_amount_after(text, '商业险保费合计', 30)
        vehicle_tax = _find_amount_after(text, '车船税税款合计', 30)

        driver_ins = ''
        m = re.search(r'平安车主尊享保障保费合计[:：]?\s*(\d[\d,.]*)', text)
        if m:
            val = m.group(1).replace(',', '')
            if float(val) > 0:
                driver_ins = val

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_aiche(self, text: str) -> Dict[str, str]:
        """爱车的保险方案
        格式：'豫 GK87U5-张娜利\n...\n车险商业险\n产品1\n产品2\n...\n￥总额\n￥分项...'
        产品名在前，金额在后。总商业险金额是第一个 ￥ 值。
        驾乘险 = 最后一个分项金额（对应驾乘人员补充意外伤害保险）。
        """
        plate = _find_plate(text)

        owner = ''
        m = re.search(r'[-—]\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            owner = m.group(1)

        commercial = ''
        driver_ins = ''
        # 在 '车险商业险' (非保险期间行) 后找 ￥ 金额，在 '实付' 前停止
        m = re.search(r'车险商业险\n', text)
        if m:
            after = text[m.end():]
            # 截断到 '实付' 之前
            end_idx = after.find('实付')
            if end_idx > 0:
                after = after[:end_idx]
            amounts = re.findall(r'[￥¥]\s*([\d,.]+)', after)
            if amounts:
                commercial = amounts[0].replace(',', '').strip()
            # 驾乘险对应 '驾乘人员补充意外伤害保险'，它是最后一个产品
            if len(amounts) >= 2:
                driver_ins = amounts[-1].replace(',', '').strip()

        return self._build_info(plate, owner, '', '', commercial, '', driver_ins)

    def _extract_dinghe(self, text: str) -> Dict[str, str]:
        """鼎和 / 投保基本信息
        格式特点：
        - 保费行使用欧式千位分隔（点号），如 '1.100.00' 表示 1100.00
        - '(商业险:￥ 870.35元 )代收车船税:￥300.00'
        - '商业险保费合计\n交强险保费合计\n车船税' 后跟数值
        - 尊敬的\nXX\n先生/女士
        """
        plate = ''
        for label in ['号牌号码', '车牌号']:
            m = re.search(label + r'[:：]?\s*', text)
            if m:
                after = text[m.end():]
                pm = PLATE_PATTERN.search(after.replace(' ', ''))
                if pm:
                    plate = pm.group(0).replace('.', '').replace('·', '').replace('-', '')
                    break
        if not plate:
            plate = _find_plate(text)

        owner = _find_chinese_name_after(text, '车主姓名:') or _find_chinese_name_after(text, '车主姓名：')
        if not owner:
            owner = _find_chinese_name_after(text, '车主姓名')

        policyholder = ''
        m = re.search(r'尊敬的\s*\n?\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            policyholder = m.group(1)

        def _parse_eu_amount(s: str) -> str:
            """解析欧式千位分隔的金额，如 1.100.00 -> 1100.00"""
            s = s.strip()
            parts = s.split('.')
            if len(parts) >= 3:
                integer_part = ''.join(parts[:-1])
                return integer_part + '.' + parts[-1]
            return s

        compulsory = ''
        commercial = ''
        vehicle_tax = ''

        # 模式 1: '(商业险:￥ 870.35元 )代收车船税:￥300.00' (sample 29)
        m = re.search(r'[（(]商业险[:：]?\s*[￥¥]\s*([\d,.]+)', text)
        if m:
            commercial = m.group(1).replace(',', '')

        m = re.search(r'代收车船税[:：]?\s*[￥¥]?\s*([\d,.]+)', text)
        if m:
            vehicle_tax = m.group(1).replace(',', '')

        # 从 (￥XXXX元) 获取保费合计，减去商业险得交强险（仅当结果为正时写入，避免商业险单独报价时误写 0）
        m = re.search(r'[（(][￥¥]\s*([\d,.]+)\s*元\s*[）)]', text)
        if m and commercial:
            total_fee = _parse_eu_amount(m.group(1).replace(',', ''))
            try:
                comp_val = float(total_fee) - float(commercial)
                if comp_val > 0:
                    compulsory = f"{comp_val:.2f}".rstrip('0').rstrip('.')
            except ValueError:
                pass

        # 模式 2: 标签和值分离 (sample 33)
        # '商业险保费合计\n交强险保费合计\n车船税(正常缴税)\n总计\n' 后可能有「保险金额/责任限额」等行及大数，再才是保费 395.48, 770.00, 300.00
        if not compulsory or not commercial:
            m = re.search(r'商业险保费合计\n交强险保费合计\n', text)
            if m:
                after = text[m.end():]
                # 收集所有形如数字的行，解析 EU 格式，只保留合理保费 (<10000)，取前 3 个为 商业/交强/车船税
                reasonable = []
                for line in after.split('\n'):
                    line = line.strip()
                    if not line:
                        continue
                    if re.match(r'^[\d.,]+$', line):
                        val = _parse_eu_amount(line.replace(',', ''))
                        try:
                            f = float(val)
                            if 0 < f < 10000:
                                reasonable.append(val)
                                if len(reasonable) >= 3:
                                    break
                        except ValueError:
                            pass
                if len(reasonable) >= 3:
                    commercial = commercial or reasonable[0]
                    compulsory = compulsory or reasonable[1]
                    vehicle_tax = vehicle_tax or reasonable[2]

        # 模式 3: 保费(元) 行后跟 EU 格式数字
        if not compulsory:
            m = re.search(r'保费\(元\)\s*\n\s*([\d.\s]+)\n', text)
            if m:
                val = m.group(1).strip()
                compulsory = _parse_eu_amount(val.replace(' ', ''))

        if not vehicle_tax:
            m = re.search(r'车船税\(正常缴税\)', text)
            if m:
                # 值在后面的值块中
                pass
            if not vehicle_tax:
                m = re.search(r'车船税\s*\n?\s*([\d,.]+)', text)
                if m:
                    vehicle_tax = m.group(1).replace(',', '')

        driver_ins = ''
        m = re.search(r'总保险费[:：]?\s*(\d[\d,.]*)\s*元', text)
        if m:
            driver_ins = m.group(1).replace(',', '')

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_taibao_renwo(self, text: str) -> Dict[str, str]:
        """太保/任我行/展示保障明细
        格式特点：'保单号投保人名称\n被保人名称\n张明鳌'
        """
        plate = _find_plate(text)

        policyholder = ''
        m = re.search(r'保单号投保人名称\s*\n\s*被保人名称\s*\n\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            policyholder = m.group(1)
        if not policyholder:
            m = re.search(r'投保人名称\s*\n?\s*([\u4e00-\u9fff]{2,4})', text)
            if m and m.group(1) not in ('被保人名',):
                policyholder = m.group(1)

        compulsory = _find_amount_after(text, '交强险保费合计', 30)
        commercial = _find_amount_after(text, '商业险保费合计', 30)

        vehicle_tax = ''
        m = re.search(r'车船税\s*(\d[\d,.]*)', text)
        if m:
            vehicle_tax = m.group(1).replace(',', '')

        driver_ins = ''
        m = re.search(r'非车产品保费\s*(\d[\d,.]*)', text)
        if m:
            driver_ins = m.group(1).replace(',', '')
        if not driver_ins:
            m = re.search(r'非车产品保费\s*([\d.]+)', text)
            if m:
                driver_ins = m.group(1)

        return self._build_info(plate, '', policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_standard_quotation(self, text: str) -> Dict[str, str]:
        """标准机动车保险报价单 (国任/国寿财/华海/华农/申能/永诚/渤海/长安 等)
        格式：'车主:\nXX主\n...\n投保人: XX\n' 或 'XX主 被保人:XX 投保人:XX'
        """
        plate = ''
        m = re.search(r'车牌号[:：]?\s*', text)
        if m:
            after = text[m.end():]
            pm = PLATE_PATTERN.search(after.replace(' ', ''))
            if pm:
                plate = pm.group(0).replace('.', '').replace('·', '').replace('-', '')
        if not plate:
            plate = _find_plate(text)

        owner = ''
        m = re.search(r'车主[:：]\s*\n\s*([\u4e00-\u9fff]{2,4})', text)
        if m:
            owner = m.group(1)
        if not owner:
            m = re.search(r'车主[:：]\s*([\u4e00-\u9fff]{2,4})', text)
            if m:
                owner = m.group(1)
        if not owner:
            m = re.search(r'([\u4e00-\u9fff]{2,3}主)\s', text)
            if m:
                owner = m.group(1)

        policyholder = ''
        m = re.search(r'([\u4e00-\u9fff]{2,4})\s*投保人[:：]', text)
        if m:
            policyholder = m.group(1)
            if policyholder in ('被保人', '车牌号', '使用性质'):
                policyholder = ''
        if not policyholder:
            m = re.search(r'投保人[:：]\s*([\u4e00-\u9fff]{2,4})', text)
            if m:
                policyholder = m.group(1)
        if not policyholder:
            m = re.search(r'投保人\s*\n?\s*([\u4e00-\u9fff]{2,4})', text)
            if m and m.group(1) not in ('车牌号', '车架号', '使用性质'):
                policyholder = m.group(1)

        compulsory = _find_amount_after(text, '交强险保费合计', 30)
        commercial = _find_amount_after(text, '商业险保费合计', 30)
        vehicle_tax = _find_amount_after(text, '车船税税款合计', 30)

        driver_ins = self._extract_driver_insurance_standard(text)

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    def _extract_driver_insurance_standard(self, text: str) -> str:
        """从标准报价单中提取驾乘险费用。
        几种模式：
        1. '其它随车产品保费合计:XXX元' — 直接取值
        2. 总计 - 交强 - 商业 - 车船税 = 驾乘险差额
        3. 文本中有驾乘产品名称 + 金额
        """
        DRIVER_KEYWORDS = ['驾乘', '司乘', '意外伤害', '意外险', '交通工具', '非营运客']
        NON_DRIVER_KEYWORDS = ['用药无忧家庭']

        m = re.search(r'其它随车产品保费合计[:：]?\s*(\d[\d,.]*)', text)
        if m:
            amount = m.group(1).replace(',', '')
            # 若「其它随车产品」对应的是用药无忧等非驾乘产品，不视为驾乘险
            start = max(0, m.start() - 300)
            ctx = text[start:m.end() + 80]
            if any(kw in ctx for kw in NON_DRIVER_KEYWORDS):
                pass  # 用药无忧等，不当作驾乘险
            else:
                try:
                    if float(amount) > 0:
                        return amount
                except ValueError:
                    pass

        comp = self._safe_float(_find_amount_after(text, '交强险保费合计', 30))
        comm = self._safe_float(_find_amount_after(text, '商业险保费合计', 30))
        tax = self._safe_float(_find_amount_after(text, '车船税税款合计', 30))

        m = re.search(r'支付的保费及税款合计[:：]?\s*(\d[\d,.]*)', text)
        if m:
            total = float(m.group(1).replace(',', ''))
            remainder = total - comp - comm - tax
            if remainder > 0.5:
                has_non_driver = any(kw in text for kw in NON_DRIVER_KEYWORDS)
                if has_non_driver:
                    return ''  # 用药无忧等随车产品不算驾乘险
                return f"{remainder:.2f}".rstrip('0').rstrip('.')

        return ''

    def _extract_external_quotation(self, text: str) -> Dict[str, str]:
        """XX 财险报价单 / XX 报价单格式
        格式特点：标签和值在不同行，如：
        '被保险人:\n车牌号:\n车主:\n使用性质:\n...\n胡増翠\n豫GB825V\n胡増翠\n...'
        投保人:\n车架号:\n...\n胡增主\n...'
        """
        plate = ''
        m = re.search(r'车牌号[:：]?\s*', text)
        if m:
            after = text[m.end():]
            pm = PLATE_PATTERN.search(after.replace(' ', ''))
            if pm:
                plate = pm.group(0).replace('.', '').replace('·', '').replace('-', '')
        if not plate:
            plate = _find_plate(text)

        owner = ''
        policyholder = ''

        lines = text.split('\n')

        # 外部报价单格式：标签块后跟值块
        # 策略：找 '被保险人' 行，然后找后面第一个含车牌的行，车牌后一行是车主

        beibao_idx = -1
        toubao_idx = -1
        for i, line in enumerate(lines):
            stripped = line.strip()
            if '被保险人' in stripped and beibao_idx < 0:
                beibao_idx = i
            if '投保人' in stripped and toubao_idx < 0 and i != beibao_idx:
                toubao_idx = i

        # 找车主：从 被保险人 块往后找车牌行，车牌行后一行就是车主
        if beibao_idx >= 0:
            for i in range(beibao_idx + 1, min(beibao_idx + 20, len(lines))):
                stripped = lines[i].strip().replace(' ', '')
                if PLATE_PATTERN.search(stripped):
                    if i + 1 < len(lines):
                        nm = re.search(r'([\u4e00-\u9fff]{2,4})', lines[i + 1])
                        if nm:
                            owner = nm.group(1)
                    break

        # 找投保人：投保人标签后面，跳过其他标签行，找第一个中文名值
        if toubao_idx >= 0:
            label_lines_count = 0
            for i in range(toubao_idx, min(toubao_idx + 12, len(lines))):
                stripped = lines[i].strip()
                if any(kw in stripped for kw in ('投保人', '车架号', '座位', '吨位', '初登日期', '能源类型')):
                    label_lines_count += 1
                else:
                    break
            values_start = toubao_idx + label_lines_count
            for i in range(values_start, min(values_start + 5, len(lines))):
                nm = re.search(r'^([\u4e00-\u9fff]{2,4})$', lines[i].strip())
                if nm:
                    policyholder = nm.group(1)
                    break
                nm2 = re.search(r'^([\u4e00-\u9fff]{2,4})\n', lines[i].strip())
                if nm2:
                    policyholder = nm2.group(1)
                    break
            if not policyholder:
                for i in range(values_start, min(values_start + 5, len(lines))):
                    nm = re.search(r'([\u4e00-\u9fff]{2,4})', lines[i])
                    if nm:
                        policyholder = nm.group(1)
                        break

        compulsory = ''
        m = re.search(r'交强险\s*\n?\s*([\d,.]+)', text)
        if m:
            val = m.group(1).replace(',', '')
            try:
                if float(val) >= 100:
                    compulsory = val
            except ValueError:
                pass

        commercial = ''
        m = re.search(r'商业险\s*\n?\s*([\d,.]+)', text)
        if m:
            val = m.group(1).replace(',', '')
            try:
                if float(val) >= 10:
                    commercial = val
            except ValueError:
                pass

        vehicle_tax = ''
        m = re.search(r'车船税\s*\n?\s*([\d,.]+)', text)
        if m:
            vehicle_tax = m.group(1).replace(',', '')

        driver_ins = ''
        m = re.search(r'交叉销售\s*\n?\s*([\d,.]+)', text)
        if m:
            val = m.group(1).replace(',', '')
            try:
                if float(val) > 0:
                    driver_ins = val
            except ValueError:
                pass

        return self._build_info(plate, owner, policyholder, compulsory, commercial, vehicle_tax, driver_ins)

    # ------------------------------------------------------------------
    # 格式化 & 发送
    # ------------------------------------------------------------------

    @staticmethod
    def _build_info(
        plate: str, owner: str, policyholder: str,
        compulsory: str, commercial: str, vehicle_tax: str, driver_ins: str,
    ) -> Dict[str, str]:
        return {
            'plate_number': plate.strip(),
            'owner_name': owner.strip(),
            'policyholder': policyholder.strip(),
            'compulsory': compulsory.strip(),
            'commercial': commercial.strip(),
            'vehicle_tax': vehicle_tax.strip(),
            'driver_insurance': driver_ins.strip(),
        }

    @staticmethod
    def _format_message(info: Dict[str, str]) -> str:
        id_number = info.get('id_number', '')
        phone = info.get('phone_number', '')
        return (
            f"车       牌: {info.get('plate_number', '')}\n"
            f"车主姓名: {info.get('owner_name', '')}\n"
            f"投  保 人: {info.get('policyholder', '')}\n"
            f"身份证号: {id_number}\n"
            f"电       话: {phone}\n"
            f"交       强: {info.get('compulsory', '')}\n"
            f"商       业: {info.get('commercial', '')}\n"
            f"车 船 税: {info.get('vehicle_tax', '')}\n"
            f"驾 乘 险: {info.get('driver_insurance', '')}"
        )

    def _enrich_with_policyholder_info(self, info: Dict[str, str]) -> None:
        """从全局映射中补充身份证号和电话"""
        plate = info.get('plate_number', '')
        if not plate:
            return
        from services.plugins.vehicle_insurance_service import get_plate_policyholder_info
        mapping = get_plate_policyholder_info(plate)
        if mapping:
            info['id_number'] = mapping.get('id_number', '')
            info['phone_number'] = mapping.get('phone_number', '')
            api_logger.info(
                "[PolicyExtract] 从映射获取投保人信息 - plate=%s, has_id=%s, has_phone=%s",
                plate, bool(info['id_number']), bool(info['phone_number']),
            )

    # ------------------------------------------------------------------
    # 图片解析 & 消息发送
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_image_content(message_content: str) -> Tuple[Optional[str], Optional[str]]:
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

        if json_start >= 0:
            filename_part = message_content[:json_start].strip()
        else:
            filename_part = message_content.strip()

        if filename_part.startswith('[') or not filename_part:
            filename_part = None

        return filename_part, (ocr_text if ocr_text else None)

    @staticmethod
    def _resolve_image_path(image_filename: str) -> str:
        if os.path.isabs(image_filename) or os.sep in image_filename or "/" in image_filename:
            return image_filename
        return os.path.join(IMAGE_DIR, image_filename)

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
                api_logger.warning("[PolicyExtract] 消息发送失败: %s", send_result.error)
                return {"success": False, "message": f"发送消息失败: {send_result.error}"}
        except Exception as e:
            api_logger.error("[PolicyExtract] 发送消息异常: %s", e)
            return {"success": False, "message": f"发送消息异常: {e}"}

    @staticmethod
    def _safe_float(s: str) -> float:
        try:
            return float(s.replace(',', '')) if s else 0.0
        except (ValueError, TypeError):
            return 0.0
