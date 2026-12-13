"""按真实 Git 提交范围生成和渲染发布说明草稿。"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..core import classify_commits, collect_commits


_CATEGORIES = ("新增功能", "修复", "其他变更")
_CONVENTIONAL_PREFIX = re.compile(
    r"^(?:feat(?:ure)?|fix|bugfix|hotfix|docs?|chore|refactor|perf|style|test|build|ci)"
    r"(?:\([^)]+\))?!?\s*[:：]\s*",
    re.IGNORECASE,
)
_INTERNAL_PREFIX = re.compile(r"^(?:docs?|chore|refactor|test|build|ci|style)(?:\([^)]+\))?!?\s*[:：]", re.IGNORECASE)


def read_draft(
    repo: str | Path,
    from_ref: str,
    to_ref: str,
    title: str | None = None,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """读取起点之后、终点及之前的真实提交并构造草稿条目。"""
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError("发布说明标题不能为空。")

    commits = classify_commits(collect_commits(repo, from_ref, to_ref), rules)
    entries: list[dict[str, Any]] = []
    for commit in commits:
        subject = str(commit.get("subject", "")).strip()
        entry_title = _CONVENTIONAL_PREFIX.sub("", subject, count=1).strip() or subject
        entries.append(
            {
                "hash": commit["hash"],
                "short_hash": commit.get("short_hash", str(commit["hash"])[:7]),
                "subject": subject,
                "title": entry_title,
                "category": commit.get("category", "其他变更"),
                "hidden": bool(_INTERNAL_PREFIX.match(subject)),
                "author": commit.get("author", ""),
                "date": commit.get("date", ""),
            }
        )

    return {
        "from_ref": from_ref,
        "to_ref": to_ref,
        "title": (title or f"{to_ref} 发布说明").strip(),
        "entries": entries,
    }


def apply_edits(
    original_entries: Sequence[Mapping[str, Any]],
    edited_entries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """将用户的标题、类别和隐藏状态应用到当前范围内的提交。"""
    if not isinstance(edited_entries, Sequence) or isinstance(edited_entries, (str, bytes)):
        raise ValueError("草稿条目必须是列表。")

    original_by_hash = {
        str(entry.get("hash", "")): entry
        for entry in original_entries
        if entry.get("hash")
    }
    available_categories = set(_CATEGORIES)
    available_categories.update(
        category.strip()
        for entry in original_entries
        if isinstance((category := entry.get("category")), str)
        and category.strip()
        and "\n" not in category
        and "\r" not in category
    )
    edited_by_hash: dict[str, Mapping[str, Any]] = {}
    for entry in edited_entries:
        if not isinstance(entry, Mapping):
            raise ValueError("每个草稿条目都必须是对象。")
        commit_hash = str(entry.get("hash", "")).strip()
        if commit_hash not in original_by_hash:
            raise ValueError("草稿包含当前 Git 版本范围之外的提交，请重新读取范围。")
        if commit_hash in edited_by_hash:
            raise ValueError("草稿中不能重复包含同一条提交。")
        edited_by_hash[commit_hash] = entry
    if edited_by_hash.keys() != original_by_hash.keys():
        raise ValueError("草稿条目与当前 Git 版本范围不一致，请重新读取范围。")

    updated: list[dict[str, Any]] = []
    for original in original_entries:
        commit_hash = str(original["hash"])
        submitted = edited_by_hash[commit_hash]
        entry = dict(original)
        title = submitted.get("title", entry.get("title", ""))
        category = submitted.get("category", entry.get("category", "其他变更"))
        hidden = submitted.get("hidden", entry.get("hidden", False))
        if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
            raise ValueError("条目标题必须是非空单行文本。")
        if (
            not isinstance(category, str)
            or not category.strip()
            or category.strip() not in available_categories
            or "\n" in category
            or "\r" in category
        ):
            raise ValueError("条目分类必须是当前草稿中的有效单行分类。")
        if not isinstance(hidden, bool):
            raise ValueError("条目隐藏状态必须是布尔值。")
        entry.update(title=title.strip(), category=category.strip(), hidden=hidden)
        updated.append(entry)
    return updated


def render_markdown(
    title: str,
    entries: Sequence[Mapping[str, Any]],
    merge_duplicates: bool = False,
) -> str:
    """渲染只包含公开条目的 Markdown，可按分类合并重复标题。"""
    if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("发布说明标题必须是非空单行文本。")
    visible = [entry for entry in entries if not entry.get("hidden", False)]

    categories = list(_CATEGORIES)
    for entry in visible:
        category = str(entry.get("category") or "其他变更").strip()
        if category not in categories:
            categories.append(category)

    grouped: dict[str, list[str]] = {category: [] for category in categories}
    seen: dict[str, set[str]] = {category: set() for category in categories}
    for entry in visible:
        category = str(entry.get("category") or "其他变更").strip()
        item_title = str(entry.get("title") or entry.get("subject") or "").strip()
        if not item_title:
            continue
        identity = " ".join(item_title.casefold().split())
        if merge_duplicates and identity in seen[category]:
            continue
        seen[category].add(identity)
        grouped[category].append(item_title)

    lines = [f"# {title.strip()}", ""]
    for category, items in grouped.items():
        if not items:
            continue
        lines.extend((f"## {category}", "", *(f"- {item}" for item in items), ""))
    if len(lines) == 2:
        lines.extend(("（此版本范围内没有可公开的变更。）", ""))
    return "\n".join(lines).rstrip() + "\n"
