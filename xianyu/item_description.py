"""
从闲鱼 itemDO 生成商品描述文案，以及闲鱼默认大模型提示词常量。
"""
import json
from typing import Any, Dict, List

from database.prompt_presets import XIANYU_DEFAULT_LLM_PROMPT


def _format_price(price: Any) -> float:
    """价格：分转元，保留两位小数。"""
    try:
        return round(float(price or 0) / 100, 2)
    except (ValueError, TypeError):
        return 0.0


def build_item_description(item_info: Dict[str, Any]) -> str:
    """
    从 itemDO 构建给 AI 用的商品描述字符串（JSON），供写入 WeChatGroup.knowledge_base。
    参考 XianyuAutoAgent main.build_item_description。
    """
    raw_sku_list = item_info.get("skuList") or []
    clean_skus: List[Dict[str, Any]] = []

    for sku in raw_sku_list:
        if not isinstance(sku, dict):
            continue
        props = sku.get("propertyList") or []
        specs = [p.get("valueText") for p in props if p.get("valueText")]
        spec_text = " ".join(specs) if specs else "默认规格"
        clean_skus.append({
            "spec": spec_text,
            "price": _format_price(sku.get("price", 0)),
            "stock": sku.get("quantity", 0),
        })

    valid_prices = [s["price"] for s in clean_skus if s["price"] > 0]
    if valid_prices:
        min_p, max_p = min(valid_prices), max(valid_prices)
        price_display = f"¥{min_p}" if min_p == max_p else f"¥{min_p} - ¥{max_p}"
    else:
        main_price = round(float(item_info.get("soldPrice") or 0), 2)
        price_display = f"¥{main_price}"

    summary = {
        "title": item_info.get("title") or "",
        "desc": item_info.get("desc") or "",
        "price_range": price_display,
        "total_stock": item_info.get("quantity", 0),
        "sku_details": clean_skus,
    }
    return json.dumps(summary, ensure_ascii=False)

