"""按作者汇总版本范围内的提交并渲染可审阅摘要。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote


def summarize_contributors(commits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """按作者汇总提交，保留每条来源提交的可审计信息。"""
    contributors: dict[str, dict[str, Any]] = {}
    for commit in commits:
        author = str(commit.get("author") or "").strip()
        if not author:
            continue

        commit_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
        short_hash = str(commit.get("short_hash") or commit_hash[:7]).strip()
        source: dict[str, str] = {
            "hash": commit_hash,
            "short_hash": short_hash,
            "subject": str(commit.get("subject") or "").strip(),
        }
        commit_url = str(commit.get("commit_url") or "").strip()
        if commit_url:
            source["commit_url"] = commit_url

        contributor = contributors.setdefault(
            author,
            {"author": author, "commit_count": 0, "commits": []},
        )
        contributor["commit_count"] += 1
        contributor["commits"].append(source)

    return sorted(
        contributors.values(),
        key=lambda contributor: (
            -contributor["commit_count"],
            contributor["author"].casefold(),
            contributor["author"],
        ),
    )


def render_terminal_summary(
    contributors: Sequence[Mapping[str, Any]], from_ref: str, to_ref: str
) -> str:
    """渲染含作者计数和提交来源的中文终端摘要。"""
    total_commits = sum(_commit_count(contributor) for contributor in contributors)
    lines = [
        f"贡献者提交汇总：{from_ref} → {to_ref}",
        f"提交总数：{total_commits}；贡献者：{len(contributors)}",
    ]
    if not contributors:
        lines.append("未找到有作者信息的提交。")
        return "\n".join(lines)

    for contributor in contributors:
        author = str(contributor.get("author") or "").strip()
        commits = _commits(contributor)
        lines.append(f"\n{author}（{_commit_count(contributor)} 次提交）")
        for commit in commits:
            short_hash = str(commit.get("short_hash") or "").strip()
            commit_hash = str(commit.get("hash") or "").strip()
            subject = str(commit.get("subject") or "").strip()
            source = f"{short_hash} / {commit_hash}" if short_hash else commit_hash
            lines.append(f"  - {source}  {subject}".rstrip())
    return "\n".join(lines)


def render_markdown_summary(
    contributors: Sequence[Mapping[str, Any]], from_ref: str, to_ref: str
) -> str:
    """渲染含作者计数和完整提交哈希来源的中文 Markdown 摘要。"""
    total_commits = sum(_commit_count(contributor) for contributor in contributors)
    lines = [
        "# 贡献者提交汇总",
        "",
        f"版本范围：`{_markdown_code(from_ref)}` → `{_markdown_code(to_ref)}`",
        f"提交总数：**{total_commits}**；贡献者：**{len(contributors)}**",
    ]
    if not contributors:
        lines.extend(("", "未找到有作者信息的提交。"))
        return "\n".join(lines)

    for contributor in contributors:
        author = str(contributor.get("author") or "").strip()
        commits = _commits(contributor)
        lines.extend(("", f"## {_markdown_text(author)}（{_commit_count(contributor)} 次提交）"))
        for commit in commits:
            short_hash = str(commit.get("short_hash") or "").strip()
            commit_hash = str(commit.get("hash") or "").strip()
            subject = _markdown_text(str(commit.get("subject") or "").strip())
            commit_url = str(commit.get("commit_url") or "").strip()
            source = _markdown_code(commit_hash) if commit_hash else "未知提交"
            if short_hash:
                short_source = _markdown_code(short_hash)
                if commit_url:
                    destination = quote(commit_url, safe=":/?&=%#@+,-._~")
                    short_source = f"[{short_source}]({destination})"
                source = f"{short_source}（完整哈希：{source}）"
            lines.append(f"- {source}：{subject}")
    return "\n".join(lines)


def _commit_count(contributor: Mapping[str, Any]) -> int:
    try:
        return int(contributor.get("commit_count", len(_commits(contributor))))
    except (TypeError, ValueError):
        return len(_commits(contributor))


def _commits(contributor: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    commits = contributor.get("commits", ())
    if isinstance(commits, Sequence) and not isinstance(commits, (str, bytes)):
        return [commit for commit in commits if isinstance(commit, Mapping)]
    return []


def _markdown_code(value: str) -> str:
    return value.replace("`", "\\`")


def _markdown_text(value: str) -> str:
    escaped = value.replace("\\", "\\\\")
    for character in "`*_{}[]<>#+-.!|":
        escaped = escaped.replace(character, f"\\{character}")
    return escaped
