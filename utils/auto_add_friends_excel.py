"""Excel 批量自动添加好友：模板生成与解析。"""
from __future__ import annotations

import io
from typing import Any, Dict, List, Optional

import pandas as pd

from config.logging import api_logger

COL_IDENTIFIER = "手机/微信/QQ"
COL_REMARK = "备注"
COL_TAGS = "标签"
COL_GREETING = "申请文字"

AUTO_ADD_FRIENDS_EXCEL_COLUMNS = [
    COL_IDENTIFIER,
    COL_REMARK,
    COL_TAGS,
    COL_GREETING,
]

COLUMN_ALIASES: Dict[str, str] = {
    "手机号": COL_IDENTIFIER,
    "手机": COL_IDENTIFIER,
    "微信号": COL_IDENTIFIER,
    "QQ号": COL_IDENTIFIER,
    "QQ": COL_IDENTIFIER,
    "identifier": COL_IDENTIFIER,
    "remark": COL_REMARK,
    "tags": COL_TAGS,
    "tag": COL_TAGS,
    "greeting": COL_GREETING,
    "greeting_message": COL_GREETING,
    "打招呼": COL_GREETING,
    "申请内容": COL_GREETING,
}

TEMPLATE_SAMPLE_ROWS = [
    {
        COL_IDENTIFIER: "13800138000",
        COL_REMARK: "张三-客户",
        COL_TAGS: "VIP,潜客",
        COL_GREETING: "您好，我想加您为好友",
    },
    {
        COL_IDENTIFIER: "wxid_example",
        COL_REMARK: "李四",
        COL_TAGS: "老客户",
        COL_GREETING: "您好，通过朋友介绍认识您",
    },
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
        if key in AUTO_ADD_FRIENDS_EXCEL_COLUMNS:
            renamed[col] = key
        elif key in COLUMN_ALIASES:
            renamed[col] = COLUMN_ALIASES[key]
    if renamed:
        df = df.rename(columns=renamed)
    return df


def create_template_bytes() -> bytes:
    """生成带表头与示例行的 Excel 模板。"""
    df = pd.DataFrame(TEMPLATE_SAMPLE_ROWS, columns=AUTO_ADD_FRIENDS_EXCEL_COLUMNS)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="添加好友")
        worksheet = writer.sheets["添加好友"]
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
    """解析 Excel 为标准化 contact 字典列表。"""
    df = pd.read_excel(io.BytesIO(data), engine="openpyxl")
    df.columns = df.columns.astype(str).str.strip()
    df = _normalize_columns(df)

    missing = [c for c in [COL_IDENTIFIER] if c not in df.columns]
    if missing:
        raise ValueError(f"Excel 缺少必填列: {', '.join(missing)}")

    contacts: List[Dict[str, str]] = []
    for _, row in df.iterrows():
        identifier = _normalize_cell(row.get(COL_IDENTIFIER))
        if not identifier:
            continue
        contacts.append(
            {
                "identifier": identifier,
                "remark": _normalize_cell(row.get(COL_REMARK, "")),
                "tags": _normalize_cell(row.get(COL_TAGS, "")),
                "greeting_message": _normalize_cell(row.get(COL_GREETING, "")),
            }
        )

    api_logger.info(f"解析自动添加好友 Excel，有效行数: {len(contacts)}")
    return contacts


def validate_contacts(
    contacts: List[Dict[str, str]],
) -> Dict[str, Any]:
    """校验 contact 列表，返回 valid/errors/warnings。"""
    if not contacts:
        return {
            "valid": False,
            "errors": ["Excel 文件为空或没有有效数据行"],
            "warnings": [],
            "total_rows": 0,
            "valid_rows": 0,
        }

    errors: List[str] = []
    warnings: List[str] = []
    seen: set[str] = set()

    for i, contact in enumerate(contacts, start=1):
        identifier = (contact.get("identifier") or "").strip()
        if not identifier:
            errors.append(f"第{i}行缺少{COL_IDENTIFIER}")
            continue
        if identifier in seen:
            warnings.append(f"第{i}行 {COL_IDENTIFIER} 重复: {identifier}")
        seen.add(identifier)

    return {
        "valid": len(errors) == 0 and len(contacts) > 0,
        "errors": errors,
        "warnings": warnings,
        "total_rows": len(contacts),
        "valid_rows": len(contacts) - len(errors),
    }


def parse_tags(tags_str: Optional[str]) -> List[str]:
    """将逗号分隔标签字符串转为列表。"""
    if not tags_str:
        return []
    return [t.strip() for t in str(tags_str).split(",") if t.strip()]
