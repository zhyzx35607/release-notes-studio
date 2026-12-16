"""比较两个 Markdown 发布草稿并渲染差异报告。"""

from __future__ import annotations

from difflib import SequenceMatcher


def compare_markdown(before: str, after: str) -> dict[str, list[str]]:
    """按行比较 Markdown，忽略空行并保留各类内容的原有顺序。"""
    before_lines = [line for line in before.splitlines() if line.strip()]
    after_lines = [line for line in after.splitlines() if line.strip()]
    added: list[str] = []
    removed: list[str] = []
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
            removed.extend(before_lines[before_start:before_end])
            added.extend(after_lines[after_start:after_end])

    return {"added": added, "removed": removed, "unchanged": unchanged}


def render_markdown_diff(
    before_label: str,
    after_label: str,
    comparison: dict[str, list[str]],
) -> str:
    """将 Markdown 行比较结果渲染为简体中文报告。"""
    lines = [f"# Markdown 差异：{before_label} → {after_label}", ""]
    for key, title in (("added", "新增"), ("removed", "删除"), ("unchanged", "保持不变")):
        entries = comparison.get(key, [])
        lines.extend((f"## {title}（{len(entries)}）", ""))
        lines.extend(f"- {entry}" for entry in entries)
        if not entries:
            lines.append("- 无")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
