"""发布说明核对条目的轻量纯逻辑。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def initialize_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """复制提交条目，并为缺少状态的条目设置默认值。"""
    return [
        {**item, "checked": item.get("checked", False), "included": item.get("included", True)}
        for item in items
    ]


def pending_count(items: Sequence[Mapping[str, Any]]) -> int:
    """返回尚未核对的条目数。"""
    return sum(not item.get("checked", False) for item in items)


def preview_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """筛出已核对且纳入发布说明的条目。"""
    return [dict(item) for item in items if item.get("checked", False) and item.get("included", True)]


def manual_item(summary: str) -> dict[str, Any]:
    """根据非空摘要创建一条待核对的手工条目。"""
    text = summary.strip()
    if not text:
        raise ValueError("手工条目摘要不能为空。")
    return {
        "subject": text,
        "body": "",
        "category": "其他变更",
        "checked": False,
        "included": True,
        "manual": True,
    }
