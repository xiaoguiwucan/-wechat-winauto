"""好友备注名模板占位符替换（与企微拉群群名模板风格一致）。"""
import re
from datetime import datetime
from typing import Optional

_PENDING_FRIEND_DATETIME_SUFFIX = re.compile(
    r"-\d{2}-\d{2}-\d{2}:\d{2}:\d{2}$"
)

DEFAULT_FRIEND_REMARK_TEMPLATE = "{用户名}-{日期}-{时间}"


def render_friend_remark_template(
    username: str,
    template: Optional[str] = None,
    now: Optional[datetime] = None,
) -> str:
    """将模板中的 {用户名}、{日期}、{时间} 替换为实际值。"""
    tpl = template if template else DEFAULT_FRIEND_REMARK_TEMPLATE
    dt = now or datetime.now()
    date_str = dt.strftime("%m-%d")
    time_str = dt.strftime("%H:%M:%S")
    result = tpl.replace("{用户名}", username or "")
    result = result.replace("{日期}", date_str)
    result = result.replace("{时间}", time_str)
    return result


def parse_pending_friend_username(item_name: str) -> str:
    """从微信 4.x 通讯录列表项 Name 中解析好友显示名（用于备注模板 {用户名}）。"""
    name = (item_name or "").strip()
    for marker in ("等待验证", "已添加"):
        name = name.replace(marker, "")
    if "我是" in name:
        name = name.split("我是", 1)[0]
    name = _PENDING_FRIEND_DATETIME_SUFFIX.sub("", name).strip()
    if not name:
        fallback = (item_name or "").strip()
        return fallback[:20] if fallback else ""
    return name
