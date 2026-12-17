"""比较两个 Markdown 发布草稿并渲染差异报告。"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import TypedDict


class ModifiedLine(TypedDict):
    before: str
    after: str


class MarkdownComparison(TypedDict):
    added: list[str]
    removed: list[str]
    modified: list[ModifiedLine]
    unchanged: list[str]


def compare_markdown(before: str, after: str) -> MarkdownComparison:
    """按行比较 Markdown，忽略空行并保留各类内容的原有顺序。"""
    before_lines = [line for line in before.splitlines() if line.strip()]
    after_lines = [line for line in after.splitlines() if line.strip()]
    added: list[str] = []
    removed: list[str] = []
    modified: list[ModifiedLine] = []
    unchanged: list[str] = []

    matcher = SequenceMatcher(None, before_lines, after_lines, autojunk=False)
    for operation, before_start, before_end, after_start, after_end in matcher.get_opcodes():
        if operation == "equal":
            unchanged.extend(before_lines[before_start:before_end])
        elif operation == "delete":
            removed.extend(before_lines[before_start:before_end])
        elif operation == "insert":
            added.extend(after_lines[after_start:after_end])
        else:
            before_changed = before_lines[before_start:before_end]
            after_changed = after_lines[after_start:after_end]
            paired_count = min(len(before_changed), len(after_changed))
            modified.extend(
                {"before": old_line, "after": new_line}
                for old_line, new_line in zip(
                    before_changed[:paired_count], after_changed[:paired_count]
                )
            )
            removed.extend(before_changed[paired_count:])
            added.extend(after_changed[paired_count:])

    return {
        "added": added,
        "removed": removed,
        "modified": modified,
        "unchanged": unchanged,
    }


def render_markdown_diff(
    before_label: str,
    after_label: str,
    comparison: MarkdownComparison,
) -> str:
    """将 Markdown 行比较结果渲染为简体中文报告。"""
    lines = [f"# Markdown 差异：{before_label} → {after_label}", ""]
    modified = comparison.get("modified", [])
    if not comparison["added"] and not comparison["removed"] and not modified:
        lines.extend(("两份草稿正文没有内容差异。", ""))

    for key, title in (
        ("added", "新增"),
        ("removed", "删除"),
        ("modified", "修改"),
        ("unchanged", "保持不变"),
    ):
        entries = modified if key == "modified" else comparison[key]
        lines.extend((f"## {title}（{len(entries)}）", ""))
        if key == "modified":
            lines.extend(
                f"- 旧：{entry['before']} → 新：{entry['after']}"
                for entry in entries
            )
        else:
            lines.extend(f"- {entry}" for entry in entries)
        if not entries:
            lines.append("- 无")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
