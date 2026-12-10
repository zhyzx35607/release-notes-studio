"""从 Git 版本范围汇总贡献者并生成简洁致谢。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..core import collect_commits


def summarize_contributors(commits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """按 Git 作者汇总提交数量和本次范围内涉及的文件。"""
    contributors: dict[str, dict[str, Any]] = {}
    for commit in commits:
        author = str(commit.get("author", "")).strip()
        if not author:
            continue
        contributor = contributors.setdefault(
            author,
            {"author": author, "display_name": author, "commit_count": 0, "files": set()},
        )
        contributor["commit_count"] += 1
        files = commit.get("files", ())
        if isinstance(files, Sequence) and not isinstance(files, (str, bytes)):
            contributor["files"].update(file_path for file_path in files if isinstance(file_path, str) and file_path)

    return [
        {**item, "files": sorted(item["files"])}
        for item in contributors.values()
    ]


def list_contributors(repo: str | Path, from_ref: str, to_ref: str) -> list[dict[str, Any]]:
    """读取真实 Git 提交范围并汇总其中的提交作者。"""
    return summarize_contributors(collect_commits(repo, from_ref, to_ref))


def resolve_selected_contributors(
    candidates: Sequence[Mapping[str, Any]], submitted: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """校验网页提交的贡献者，只接受当前 Git 作者及其展示名称和选择状态。"""
    by_author = {str(item.get("author", "")): item for item in candidates}
    resolved: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in submitted:
        if not isinstance(item, Mapping):
            raise ValueError("贡献者列表格式无效。")
        author = str(item.get("author", ""))
        if author not in by_author:
            raise ValueError("所选贡献者已不在当前版本范围内，请重新加载贡献者列表。")
        if author in seen:
            continue
        seen.add(author)
        if item.get("selected", True) is False:
            continue
        contributor = dict(by_author[author])
        if "display_name" in item:
            display_name = item["display_name"]
            if not isinstance(display_name, str):
                raise ValueError("贡献者展示名称必须是字符串。")
            display_name = " ".join(display_name.split())
            contributor["display_name"] = display_name or author
        resolved.append(contributor)
    return resolved


def render_markdown(contributors: Sequence[Mapping[str, Any]]) -> str:
    """生成单行简洁致谢 Markdown；没有选择贡献者时返回空字符串。"""
    names = []
    for item in contributors:
        name = " ".join(str(item.get("display_name") or item.get("author", "")).split())
        if name and name not in names:
            names.append(name)
    if not names:
        return ""
    return f"感谢{'、'.join(names)}对本次版本的贡献。"
