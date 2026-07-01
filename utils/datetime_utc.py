"""
全站 UTC 时间：写入、读出与查询参数统一为 timezone-aware UTC。

SQLite 等可能仍返回 naive datetime（历史数据），在 process_result_value 中视为 UTC。
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Optional, Tuple

from sqlalchemy import DateTime
from sqlalchemy.types import TypeDecorator


def utc_now() -> datetime:
    """当前时刻（UTC，带 tzinfo）。"""
    return datetime.now(timezone.utc)


def parse_query_datetime(value: Optional[datetime]) -> Optional[datetime]:
    """
    将 API 查询参数中的 datetime 规范为 UTC aware。
    - 已带时区：转为 UTC
    - naive：视为 UTC（兼容旧客户端未带 Z 的 ISO）
    """
    if value is None:
        return None
    if not isinstance(value, datetime):
        return value
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ensure_utc_aware(value: Optional[datetime]) -> Optional[datetime]:
    """将 datetime 规范为 UTC aware；None 原样返回。"""
    if value is None:
        return None
    if not isinstance(value, datetime):
        return value
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def timestamp_to_utc(ts: int | float) -> datetime:
    """Unix 时间戳（秒或毫秒）转为 UTC aware datetime。"""
    if ts > 1e12:
        ts = ts / 1000.0
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def format_local_datetime(
    value: Optional[datetime], fmt: str = "%Y-%m-%d %H:%M:%S"
) -> str:
    """将 UTC（或 naive 视为 UTC）格式化为本机本地时区的可读字符串。"""
    if not value:
        return ""
    return ensure_utc_aware(value).astimezone().strftime(fmt)


def format_local_now(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """当前时刻的本机本地时区可读字符串。"""
    return datetime.now().astimezone().strftime(fmt)


def parse_iso_string_to_utc(s: Optional[str]) -> Optional[datetime]:
    """解析 ISO 字符串为 UTC aware；无法解析则返回 None。"""
    if not s or not str(s).strip():
        return None
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_stats_query_datetime(value: Optional[str]) -> Optional[datetime]:
    """解析统计 API 的日期参数（ISO 或毫秒/秒时间戳字符串）。"""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if s.isdigit():
        return timestamp_to_utc(int(s))
    try:
        as_num = float(s)
        if as_num > 1e10:
            return timestamp_to_utc(as_num)
    except ValueError:
        pass
    return parse_iso_string_to_utc(s)


def utc_day_start(value: Optional[datetime] = None) -> datetime:
    ref = ensure_utc_aware(value) or utc_now()
    return ref.replace(hour=0, minute=0, second=0, microsecond=0)


def utc_day_range(value: Optional[datetime] = None) -> Tuple[datetime, datetime]:
    start = utc_day_start(value)
    return start, start + timedelta(days=1)


def local_day_start(value: Optional[datetime] = None) -> datetime:
    """本地日历日 00:00，返回 UTC aware。"""
    ref = ensure_utc_aware(value) or utc_now()
    local = ref.astimezone()
    local_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_start.astimezone(timezone.utc)


def local_day_range(value: Optional[datetime] = None) -> Tuple[datetime, datetime]:
    start = local_day_start(value)
    return start, start + timedelta(days=1)


def local_date_key(value: Optional[datetime]) -> str:
    """按本地日历日格式化为 YYYY-MM-DD。"""
    if not value:
        return ""
    ref = ensure_utc_aware(value)
    if ref is None:
        return ""
    return ref.astimezone().strftime("%Y-%m-%d")


def _stats_param_is_date_only(value: Optional[str]) -> bool:
    if value is None:
        return False
    s = str(value).strip()
    if not s or s.isdigit():
        return False
    try:
        float(s)
        return False
    except ValueError:
        pass
    return len(s) == 10 and s[4] == "-" and s[7] == "-" and "T" not in s and " " not in s


def _stats_exclusive_end(end_parsed: datetime) -> datetime:
    """将含毫秒的前端结束时刻转为查询用的开区间上界。"""
    return end_parsed + timedelta(milliseconds=1)


def resolve_stats_date_range(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Tuple[datetime, datetime]:
    """解析统计区间；未传则默认本地当天。end 为开区间上界。

    - 纯日期 YYYY-MM-DD：按 UTC 自然日（兼容旧客户端）
    - 带时间的 ISO / 时间戳：保留客户端精确时刻（前端本地日边界转 UTC）
    """
    if start_date is None and end_date is None:
        return local_day_range()

    start = parse_stats_query_datetime(start_date)
    end = parse_stats_query_datetime(end_date)

    start_is_date_only = _stats_param_is_date_only(start_date)
    end_is_date_only = _stats_param_is_date_only(end_date)
    use_utc_calendar_days = (
        (start_date is None or start_is_date_only)
        and (end_date is None or end_is_date_only)
    )

    if start is None and end is not None:
        start = utc_day_start(end) if use_utc_calendar_days else local_day_start(end)
    if end is None and start is not None:
        day_start = utc_day_start if use_utc_calendar_days else local_day_start
        end = day_start(start) + timedelta(days=1)
    if start is None:
        return local_day_range()

    start = ensure_utc_aware(start)
    end_parsed = ensure_utc_aware(end)

    if use_utc_calendar_days:
        start = utc_day_start(start)
        if end_parsed is not None:
            end = utc_day_start(end_parsed) + timedelta(days=1)
        else:
            end = start + timedelta(days=1)
    else:
        if end_parsed is not None:
            end = _stats_exclusive_end(end_parsed)
        else:
            end = start + timedelta(days=1)

    if end <= start:
        end = start + timedelta(days=1)
    return start, end


class UtcDateTime(TypeDecorator):
    """
    存库/取库均按 UTC；bind 时 naive 视为 UTC；result naive 也视为 UTC。
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        return value

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
