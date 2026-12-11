"""比较两个已保存版本的发布说明条目并导出 Markdown。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from difflib import SequenceMatcher
from typing import Any


_LIST_ITEM = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)(?P<text>.+?)\s*$")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_MARKDOWN = re.compile(r"[`*_~]|</?(?:u|s|strong|em|code)>", re.IGNORECASE)


def _entry_items(body: str) -> list[dict[str, Any]]:
    """提取发布说明中的列表条目，并保留所属标题和行号。"""
    headings: list[tuple[int, str]] = []
    items: list[dict[str, Any]] = []
    for line_number, line in enumerate(body.splitlines(), start=1):
        heading = _HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            if level == 1:
                # Release titles identify the document, not a change section.
                headings.clear()
                continue
            headings = [(current_level, title) for current_level, title in headings if current_level < level]
            headings.append((level, heading.group(2).strip()))
            continue
        item = _LIST_ITEM.match(line)
        if item:
            items.append(
                {
                    "text": item.group("text").strip(),
                    "section": " / ".join(title for _, title in headings),
                    "line": line_number,
                }
            )
    return items


def _normalized(text: str) -> str:
    return " ".join(_MARKDOWN.sub("", text).casefold().split())


def _match_items(old_items: list[dict[str, Any]], new_items: list[dict[str, Any]]) -> tuple[set[int], set[int], list[tuple[int, int]]]:
    """先精确匹配，再将高度相似的剩余条目识别为修改。"""
    matched_old: set[int] = set()
    matched_new: set[int] = set()
    pairs: list[tuple[int, int]] = []
    old_by_text: dict[str, list[int]] = {}
    for index, item in enumerate(old_items):
        old_by_text.setdefault(_normalized(item["text"]), []).append(index)

    for new_index, item in enumerate(new_items):
        candidates = old_by_text.get(_normalized(item["text"]), [])
        old_index = next((index for index in candidates if index not in matched_old), None)
        if old_index is not None:
            matched_old.add(old_index)
            matched_new.add(new_index)
            pairs.append((old_index, new_index))

    candidates: list[tuple[float, int, int]] = []
    for old_index, old_item in enumerate(old_items):
        if old_index in matched_old:
            continue
        old_text = _normalized(old_item["text"])
        for new_index, new_item in enumerate(new_items):
            if new_index in matched_new:
                continue
            new_text = _normalized(new_item["text"])
            matcher = SequenceMatcher(None, old_text, new_text, autojunk=False)
            similarity = matcher.ratio()
            if old_text and new_text:
                common_length = sum(block.size for block in matcher.get_matching_blocks())
                similarity = max(similarity, common_length / min(len(old_text), len(new_text)))
            if old_item["section"] == new_item["section"]:
                similarity += 0.08
            if similarity >= 0.52:
                candidates.append((similarity, old_index, new_index))

    for _, old_index, new_index in sorted(candidates, reverse=True):
        if old_index in matched_old or new_index in matched_new:
            continue
        matched_old.add(old_index)
        matched_new.add(new_index)
        pairs.append((old_index, new_index))

    return matched_old, matched_new, pairs


def compare_saved_versions(
    old_version: Mapping[str, Any],
    new_version: Mapping[str, Any],
) -> dict[str, Any]:
    """比较两个已保存的版本条目。

    参数应为版本时间线条目，正文放在 ``body`` 字段。结果中的 ``version``
    和 ``line`` 字段可供页面链接回对应版本详情和条目位置。
    """
    old_name = str(old_version.get("version") or old_version.get("heading") or "旧版本")
    new_name = str(new_version.get("version") or new_version.get("heading") or "新版本")
    old_items = _entry_items(str(old_version.get("body", "")))
    new_items = _entry_items(str(new_version.get("body", "")))
    matched_old, matched_new, pairs = _match_items(old_items, new_items)

    old_reference = _version_reference(old_version, old_name)
    new_reference = _version_reference(new_version, new_name)
    added = [
        {**item, **new_reference}
        for index, item in enumerate(new_items)
        if index not in matched_new
    ]
    removed = [
        {**item, **old_reference}
        for index, item in enumerate(old_items)
        if index not in matched_old
    ]
    modified = [
        {
            "before": {**old_items[old_index], **old_reference},
            "after": {**new_items[new_index], **new_reference},
        }
        for old_index, new_index in pairs
        if (
            _normalized(old_items[old_index]["text"]) != _normalized(new_items[new_index]["text"])
            or old_items[old_index]["section"] != new_items[new_index]["section"]
        )
    ]
    return {
        "old_version": old_reference,
        "new_version": new_reference,
        "added": added,
        "modified": modified,
        "removed": removed,
        "counts": {"added": len(added), "modified": len(modified), "removed": len(removed)},
    }


def _version_reference(entry: Mapping[str, Any], name: str) -> dict[str, str]:
    return {
        "version": name,
        "heading": str(entry.get("heading") or name),
        "version_id": str(entry.get("release_ref") or entry.get("tag_ref") or name),
        "tag_ref": str(entry.get("tag_ref") or ""),
        "tag_name": str(entry.get("tag_name") or ""),
    }


def render_markdown(comparison: Mapping[str, Any]) -> str:
    """将比较结果渲染为简体中文 Markdown。"""
    old_name = str(comparison.get("old_version", {}).get("version", "旧版本"))
    new_name = str(comparison.get("new_version", {}).get("version", "新版本"))
    lines = [f"# 版本差异：{old_name} → {new_name}", ""]

    added = comparison.get("added", ())
    lines.extend((f"## 新增（{len(added)}）", ""))
    lines.extend(f"- {item['text']}" for item in added)
    if not added:
        lines.append("- 无")

    modified = comparison.get("modified", ())
    lines.extend(("", f"## 修改（{len(modified)}）", ""))
    for item in modified:
        before = item["before"]
        after = item["after"]
        lines.extend((f"- 原内容（{old_name}）：{before['text']}", f"  新内容（{new_name}）：{after['text']}"))
        if before["section"] != after["section"]:
            old_section = before["section"] or "未分类"
            new_section = after["section"] or "未分类"
            lines.append(f"  章节：{old_section} → {new_section}")
    if not modified:
        lines.append("- 无")

    removed = comparison.get("removed", ())
    lines.extend(("", f"## 移除（{len(removed)}）", ""))
    lines.extend(f"- {item['text']}" for item in removed)
    if not removed:
        lines.append("- 无")
    return "\n".join(lines).rstrip() + "\n"
