"""
顺序滴灌式定时群发 —— Excel 联系人导入/模板
两列：联系人（identifier）、备注名（display_name，可选）。
"""

from __future__ import annotations

import io
from typing import Any, Dict, List

import pandas as pd

from config.logging import api_logger

COL_IDENTIFIER = "联系人"
COL_DISPLAY_NAME = "备注名"

DRIP_EXCEL_COLUMNS = [COL_IDENTIFIER, COL_DISPLAY_NAME]
COLUMN_ALIASES = {
    "标识": COL_IDENTIFIER,
    "昵称": COL_IDENTIFIER,
    "userId": COL_IDENTIFIER,
    "userid": COL_IDENTIFIER,
    "名称": COL_DISPLAY_NAME,
    "展示名": COL_DISPLAY_NAME,
}
TEMPLATE_SAMPLE_ROWS = [
    ["张三", "张三备注"],
    ["客户A", ""],
]


def _normalize_cell(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    renamed: Dict[str, str] = {}
    for col in df.columns:
        key = str(col).strip()
        if key in DRIP_EXCEL_COLUMNS:
            renamed[col] = key
        elif key in COLUMN_ALIASES:
            renamed[col] = COLUMN_ALIASES[key]
    if renamed:
        df = df.rename(columns=renamed)
    return df


def create_template_bytes() -> bytes:
    """生成带表头与示例行的 Excel 模板。"""
    df = pd.DataFrame(TEMPLATE_SAMPLE_ROWS, columns=DRIP_EXCEL_COLUMNS)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="群发联系人")
        worksheet = writer.sheets["群发联系人"]
        for column in worksheet.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    max_length = max(max_length, len(str(cell.value or "")))
                except Exception:
                    pass
            worksheet.column_dimensions[column_letter].width = min(max_length + 2, 50)
    output.seek(0)
    return output.getvalue()


def parse_excel_bytes(data: bytes) -> List[Dict[str, str]]:
    """解析 Excel 为 contact 字典列表 [{identifier, display_name}]。"""
    df = pd.read_excel(io.BytesIO(data), engine="openpyxl")
    df.columns = df.columns.astype(str).str.strip()
    df = _normalize_columns(df)

    if COL_IDENTIFIER not in df.columns:
        raise ValueError(f"Excel 缺少必填列: {COL_IDENTIFIER}")

    contacts: List[Dict[str, str]] = []
    for _, row in df.iterrows():
        identifier = _normalize_cell(row.get(COL_IDENTIFIER))
        if not identifier:
            continue
        contacts.append(
            {
                "identifier": identifier,
                "display_name": _normalize_cell(row.get(COL_DISPLAY_NAME, "")),
            }
        )

    api_logger.info(f"解析滴灌群发 Excel，有效行数: {len(contacts)}")
    return contacts
