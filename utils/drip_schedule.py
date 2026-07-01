"""
顺序滴灌式定时群发 —— 调度辅助函数

包含时段判断、发送日判断、随机间隔与随机消息组选择等纯函数，
以及可中断 sleep。供 drip_broadcast_runner 使用，并被 auto_add_friends_runner 复用。
"""

from __future__ import annotations

import random
import time
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional


def _parse_hhmm(value: str) -> Optional[tuple[int, int]]:
    if not value or ":" not in value:
        return None
    parts = value.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _time_to_minutes(hour: int, minute: int) -> int:
    return hour * 60 + minute


def is_in_time_window(now: datetime, windows: List[Dict[str, str]]) -> bool:
    """判断当前时间是否在任一允许时段内。windows 为空表示不限制。"""
    if not windows:
        return True
    current = _time_to_minutes(now.hour, now.minute)
    for window in windows:
        start = _parse_hhmm(window.get("start", ""))
        end = _parse_hhmm(window.get("end", ""))
        if start is None or end is None:
            continue
        start_min = _time_to_minutes(*start)
        end_min = _time_to_minutes(*end)
        if start_min <= end_min:
            if start_min <= current < end_min:
                return True
        else:
            # 跨午夜，如 22:00-02:00
            if current >= start_min or current < end_min:
                return True
    return False


def get_next_window_hint(now: datetime, windows: List[Dict[str, str]]) -> Optional[str]:
    """返回下一允许时段的开始时间提示（HH:mm）。"""
    if not windows:
        return None
    if is_in_time_window(now, windows):
        return None

    candidates: List[datetime] = []
    for window in windows:
        start = _parse_hhmm(window.get("start", ""))
        if start is None:
            continue
        candidate = now.replace(hour=start[0], minute=start[1], second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        candidates.append(candidate)

    if not candidates:
        return None
    return min(candidates).strftime("%H:%M")


def is_send_day(
    now: datetime,
    day_mode: str,
    weekdays: Optional[List[int]] = None,
    month_days: Optional[List[int]] = None,
    dates: Optional[List[str]] = None,
) -> bool:
    """
    判断 now 所在日历日是否为允许发送日。

    day_mode:
      - "daily"      每天都可发
      - "weekdays"   仅 weekdays 中的星期（0=周一 ... 6=周日，与 BroadcastConfig 一致）
      - "month_days" 仅每月的这些天（1-31）
      - "dates"      仅这些指定日期（"YYYY-MM-DD"）
    其他/未知模式按 daily 处理（不限制）。
    """
    if day_mode == "weekdays":
        if not weekdays:
            return False
        return now.weekday() in set(weekdays)
    if day_mode == "month_days":
        if not month_days:
            return False
        return now.day in set(month_days)
    if day_mode == "dates":
        if not dates:
            return False
        return now.strftime("%Y-%m-%d") in set(dates)
    # daily 或未知
    return True


def pick_random_interval(min_seconds: float, max_seconds: float) -> float:
    """在 [min, max] 间取随机间隔（秒）。容错 min>max 时交换。"""
    lo = max(0.0, float(min_seconds))
    hi = max(0.0, float(max_seconds))
    if hi < lo:
        lo, hi = hi, lo
    if hi <= lo:
        return lo
    return random.uniform(lo, hi)


def pick_message_group_index(num_groups: int) -> int:
    """随机选取一组消息的下标。num_groups<=1 时返回 0。"""
    if num_groups <= 1:
        return 0
    return random.randint(0, num_groups - 1)


def sleep_interruptible(seconds: float, should_stop: Callable[[], bool], step: float = 1.0) -> bool:
    """
    可中断 sleep。返回 True 表示被停止请求中断。
    """
    remaining = max(0.0, float(seconds))
    while remaining > 0:
        if should_stop():
            return True
        chunk = min(step, remaining)
        time.sleep(chunk)
        remaining -= chunk
    return should_stop()
