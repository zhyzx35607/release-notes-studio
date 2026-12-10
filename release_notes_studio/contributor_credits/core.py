"""从当前版本范围的 Git 提交汇总贡献者并生成致谢 Markdown。"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from typing import Any


def summarize_contributors(commits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """按 Git 作者身份汇总提交数、提交摘要和涉及文件。

    收到的提交应来自当前 Release 的 Git 范围；网页可直接用返回值展示
    可勾选列表，并把勾选后的条目传给 ``render_acknowledgements``。
    """
    contributors: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for commit in commits:
        name = str(commit.get("author", "")).strip()
        if not name:
            continue
        email = str(commit.get("author_email", "")).strip().casefold()
        identity = f"email:{email}" if email else f"name:{name.casefold()}"
        contributor_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        contributor = contributors.setdefault(
            contributor_id,
            {"id": contributor_id, "name": name, "commit_count": 0, "commits": [], "files": set()},
        )
        commit_hash = str(commit.get("hash", ""))
        contributor["commit_count"] += 1
        contributor["commits"].append(
            {
                "hash": commit_hash,
                "short_hash": str(commit.get("short_hash") or commit_hash[:7]),
                "subject": str(commit.get("subject", "")),
            }
        )
        files = commit.get("files", ())
        if isinstance(files, Sequence) and not isinstance(files, (str, bytes)):
            contributor["files"].update(str(file_path) for file_path in files if file_path)

    return [
        {**contributor, "files": sorted(contributor["files"])}
        for contributor in contributors.values()
    ]


def render_acknowledgements(contributors: Sequence[Mapping[str, Any]]) -> str:
    """生成可直接放入 Release 致谢区的简洁 Markdown 内容。"""
    lines: list[str] = []
    seen: set[str] = set()
    for contributor in contributors:
        if contributor.get("selected") is False:
            continue
        display_name = contributor.get("display_name")
        source_name = contributor.get("name", "") if display_name is None else display_name
        name = re.sub(r"\s+", " ", str(source_name)).strip()
        if not name:
            continue
        contributor_id = str(contributor.get("id", ""))
        key = contributor_id or name.casefold()
        if key in seen:
            continue
        seen.add(key)
        safe_name = re.sub(r"([\\`*_{}\[\]<>])", r"\\\1", name)
        try:
            count = int(contributor.get("commit_count", 0))
        except (TypeError, ValueError):
            count = 0
        suffix = f"（{count} 次提交）" if count > 0 else ""
        lines.append(f"- {safe_name}{suffix}")
    if not lines:
        return ""
    return "感谢以下贡献者对本次版本的贡献：\n\n" + "\n".join(lines)
