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


def update_item(
    items: Sequence[Mapping[str, Any]],
    item_id: str | int,
    *,
    checked: bool | None = None,
    included: bool | None = None,
    summary: str | None = None,
) -> list[dict[str, Any]]:
    """按稳定标识或列表下标更新一条核对记录，返回新的条目列表。"""
    updated = initialize_items(items)
    target = str(item_id)
    match = next(
        (item for index, item in enumerate(updated) if item["id"] == target or index == item_id),
        None,
    )
    if match is None:
        raise KeyError(f"找不到发布条目：{item_id}")
    if checked is not None:
        match["checked"] = bool(checked)
    if included is not None:
        match["included"] = bool(included)
    if summary is not None:
        text = summary.strip()
        if not text:
            raise ValueError("条目摘要不能为空。")
        match["summary"] = text
    return updated


def render_checklist_markdown(title: str, items: Sequence[Mapping[str, Any]]) -> str:
    """导出已核对且纳入发布范围的摘要，不附带内部 Git 元数据。"""
    grouped: dict[str, list[str]] = {}
    for item in preview_items(items):
        category = str(item.get("category") or "其他变更").strip() or "其他变更"
        summary = str(item.get("summary") or item.get("subject") or "").strip()
        if summary:
            grouped.setdefault(category, []).append(summary)

    lines = [f"# {title.strip() or '发布说明'}", ""]
    for category, summaries in grouped.items():
        lines.extend((f"## {category}", ""))
        lines.extend(f"- {summary}" for summary in summaries)
        lines.append("")
    if not grouped:
        lines.append("（没有已确认并纳入发布说明的条目。）")
    return "\n".join(lines).rstrip() + "\n"


def manual_item(summary: str) -> dict[str, Any]:
    """根据非空摘要创建一条待核对的手工条目。"""
    text = summary.strip()
    if not text:
        raise ValueError("手工条目摘要不能为空。")
    return {
        "subject": text,
        "summary": text,
        "body": "",
        "category": "其他变更",
        "checked": False,
        "included": True,
        "manual": True,
    }
