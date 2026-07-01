"""
群发 schedule_time 解析：点模式 HH:mm 与窗口模式 HH:mm|HH:mm|interval_seconds
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, date
from typing import Optional, Tuple, Union

BROADCAST_SCHEDULE_INTERVAL_MIN = 60
BROADCAST_SCHEDULE_INTERVAL_MAX = 86400

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


@dataclass(frozen=True)
class PointScheduleSpec:
    hour: int
    minute: int


@dataclass(frozen=True)
class WindowScheduleSpec:
    start_hour: int
    start_minute: int
    end_hour: int
    end_minute: int
    interval_seconds: int


def _parse_hh_mm(part: str, label: str) -> Tuple[int, int]:
    part = part.strip()
    m = _TIME_RE.match(part)
    if not m:
        raise ValueError(f"{label} 须为 HH:mm，实际: {part!r}")
    h, mi = int(m.group(1)), int(m.group(2))
    if h < 0 or h > 23 or mi < 0 or mi > 59:
        raise ValueError(f"{label} 时间超出范围: {part!r}")
    return h, mi


def parse_broadcast_schedule_time(schedule_time: str) -> Union[PointScheduleSpec, WindowScheduleSpec]:
    """解析 schedule_time；点模式一段，窗口模式三段用 | 分隔。"""
    if schedule_time is None:
        raise ValueError("schedule_time 不能为空")
    s = schedule_time.strip()
    if not s:
        raise ValueError("schedule_time 不能为空")

    if "|" not in s:
        h, mi = _parse_hh_mm(s, "发送时间")
        return PointScheduleSpec(hour=h, minute=mi)

    parts = s.split("|")
    if len(parts) != 3:
        raise ValueError(
            "时段模式须为三段：开始HH:mm|结束HH:mm|间隔秒数，例如 09:00|18:00|1800"
        )
    sh, sm = _parse_hh_mm(parts[0], "时段开始")
    eh, em = _parse_hh_mm(parts[1], "时段结束")
    try:
        interval = int(parts[2].strip())
    except ValueError as e:
        raise ValueError("间隔须为整数秒") from e

    if interval < BROADCAST_SCHEDULE_INTERVAL_MIN or interval > BROADCAST_SCHEDULE_INTERVAL_MAX:
        raise ValueError(
            f"间隔须在 {BROADCAST_SCHEDULE_INTERVAL_MIN}-{BROADCAST_SCHEDULE_INTERVAL_MAX} 秒之间"
        )

    start_mins = sh * 60 + sm
    end_mins = eh * 60 + em
    if end_mins <= start_mins:
        raise ValueError("时段结束须晚于开始（不支持跨午夜）")

    return WindowScheduleSpec(
        start_hour=sh,
        start_minute=sm,
        end_hour=eh,
        end_minute=em,
        interval_seconds=interval,
    )


def format_window_schedule_time(spec: WindowScheduleSpec) -> str:
    return (
        f"{spec.start_hour:02d}:{spec.start_minute:02d}|"
        f"{spec.end_hour:02d}:{spec.end_minute:02d}|"
        f"{spec.interval_seconds}"
    )


def window_bounds_on_day(d: date, spec: WindowScheduleSpec) -> Tuple[datetime, datetime]:
    w_start = datetime(d.year, d.month, d.day, spec.start_hour, spec.start_minute, 0, 0)
    w_end = datetime(d.year, d.month, d.day, spec.end_hour, spec.end_minute, 0, 0)
    return w_start, w_end


def next_grid_slot_in_window(
    w_start: datetime,
    w_end: datetime,
    interval_seconds: int,
    not_before: datetime,
) -> Optional[datetime]:
    """窗口 [w_start, w_end] 内按间隔取第一个 >= not_before 的时刻；无则 None。"""
    if not_before > w_end:
        return None
    if not_before <= w_start:
        t = w_start
    else:
        delta_sec = (not_before - w_start).total_seconds()
        k = int((delta_sec + interval_seconds - 1) // interval_seconds)
        t = w_start + timedelta(seconds=k * interval_seconds)
    if t <= w_end:
        return t
    return None
