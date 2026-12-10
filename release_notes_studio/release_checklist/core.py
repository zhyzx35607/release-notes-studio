"""发布说明核对条目的轻量纯逻辑。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def initialize_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """复制提交条目，并补齐核对状态、可编辑摘要和稳定标识。"""
    initialized = []
    for index, item in enumerate(items):
        copied = dict(item)
        copied["id"] = str(copied.get("id") or copied.get("hash") or index)
        copied.setdefault("summary", str(copied.get("subject", "")).strip())
        copied.setdefault("checked", False)
        copied.setdefault("included", True)
        initialized.append(copied)
    return initialized


def pending_count(items: Sequence[Mapping[str, Any]]) -> int:
    """返回仍纳入发布范围且尚未核对的条目数。"""
    return sum(item.get("included", True) and not item.get("checked", False) for item in items)


def preview_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """筛出已核对且纳入发布说明的条目。"""
    return [dict(item) for item in items if item.get("checked", False) and item.get("included", True)]
