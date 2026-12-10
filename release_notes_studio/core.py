"""Git 提交读取、分类与 Markdown 发布说明渲染。"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


_FEATURE_PATTERN = re.compile(r"^(?:feat|feature)(?:\([^)]+\))?\s*[:：]", re.IGNORECASE)
_FIX_PATTERN = re.compile(r"^(?:fix|bugfix|hotfix)(?:\([^)]+\))?\s*[:：]", re.IGNORECASE)
_FEATURE_WORDS = ("新增", "增加", "添加", "支持", "实现")
_FIX_WORDS = ("修复", "纠正", "解决", "修正")


def collect_commits(repo: str | Path, from_tag: str, to_tag: str) -> list[dict[str, str]]:
    """按 Git 标签范围从旧到新读取提交。"""
    repo_path = Path(repo).expanduser().resolve()
    range_spec = f"{from_tag}..{to_tag}"
    result = subprocess.run(
        [
            "git",
            "log",
            "-z",
            "--reverse",
            "--no-show-signature",
            "--format=%H%x00%an%x00%aI%x00%s%x00%b",
            range_spec,
        ],
        cwd=repo_path,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    fields = result.stdout.decode("utf-8", errors="replace").split("\0")
    commits: list[dict[str, str]] = []
    for index in range(0, len(fields) - 1, 5):
        commit_hash, author, date, subject, body = fields[index : index + 5]
        if not commit_hash:
            continue
        commits.append(
            {
                "hash": commit_hash,
                "short_hash": commit_hash[:7],
                "author": author,
                "date": date,
                "subject": subject,
                "body": body.strip(),
            }
        )
    return commits


def classify_commit(
    commit: Mapping[str, Any],
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """按首条匹配的自定义正则规则或默认提交前缀确定分类。"""
    classified = dict(commit)
    subject = str(classified.get("subject", "")).strip()
    message = "\n".join((subject, str(classified.get("body", ""))))

    if isinstance(rules, Mapping):
        rule_items = ({"pattern": pattern, "category": category} for pattern, category in rules.items())
    else:
        rule_items = rules or ()
    for rule in rule_items:
        if not isinstance(rule, Mapping):
            raise ValueError("分类规则数组中的每项都必须是包含 pattern 和 category 的对象")
        pattern = rule.get("pattern", "")
        category = rule.get("category", "")
        if not isinstance(pattern, str) or not isinstance(category, str):
            raise ValueError("分类规则的 pattern 和 category 必须是字符串")
        try:
            matches = bool(pattern and category and re.search(pattern, message, re.IGNORECASE))
        except re.error as error:
            raise ValueError(f"无效的分类正则表达式 {pattern!r}：{error}") from error
        if matches:
            classified["category"] = category
            return classified

    if _FEATURE_PATTERN.match(subject) or any(word in subject for word in _FEATURE_WORDS):
        classified["category"] = "新增功能"
    elif _FIX_PATTERN.match(subject) or any(word in subject for word in _FIX_WORDS):
        classified["category"] = "修复"
    else:
        classified["category"] = "其他变更"
    return classified


def classify_commits(
    commits: Sequence[Mapping[str, Any]],
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """分类一组提交，并保留原始字段以供页面筛选与编辑。"""
    return [classify_commit(commit, rules) for commit in commits]


def render_markdown(title: str, commits: Sequence[Mapping[str, Any]], include_other: bool = True) -> str:
    """按分类将已选提交渲染为可编辑的 Markdown 草稿。"""
    categories = ["新增功能", "修复", "其他变更"]
    grouped: dict[str, list[Mapping[str, Any]]] = {category: [] for category in categories}
    for commit in commits:
        category = str(commit.get("category") or "其他变更")
        if category == "其他变更" and not include_other:
            continue
        grouped.setdefault(category, []).append(commit)

    lines = [f"# {title}", ""]
    for category, items in grouped.items():
        if not items:
            continue
        lines.extend((f"## {category}", ""))
        for commit in items:
            subject = str(commit.get("subject", "")).strip() or "（无提交说明）"
            short_hash = str(commit.get("short_hash") or str(commit.get("hash", ""))[:7])
            suffix = f" (`{short_hash}`)" if short_hash else ""
            lines.append(f"- {subject}{suffix}")
            body = str(commit.get("body", "")).strip()
            if body:
                lines.extend(f"  {line}" if line else "  " for line in body.splitlines())
        lines.append("")

    if len(lines) == 2:
        lines.extend(("（此版本范围内没有已选变更。）", ""))
    return "\n".join(lines).rstrip() + "\n"
