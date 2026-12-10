"""从本地 Git 标签和 CHANGELOG.md 构建版本时间线。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from ..changelog import parse_changelog, read_changelog


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "无法读取本地 Git 仓库")
    return result.stdout


def _version_key(version: str) -> str:
    normalized = version.strip()
    if normalized.lower().startswith("v"):
        normalized = normalized[1:]
    return normalized.casefold()


def timeline_entries(repo_path: str | Path, changelog_path: str | Path | None = None) -> list[dict[str, str]]:
    """合并本地标签与 CHANGELOG 条目，按发布日期倒序返回。

    标签日期来自 Git 的 ``creatordate``，可同时覆盖轻量和附注标签；
    有匹配 CHANGELOG 标题时优先使用其发布日期和正文。每项包含当前标签、
    前一个较早标签及可直接用于 Git 的 ``from_ref..to_ref`` 范围。
    没有关联标签的 CHANGELOG 版本仍会展示，但 Git 范围字段为空。
    """
    repo = Path(repo_path).expanduser().resolve()
    changelog = Path(changelog_path) if changelog_path is not None else repo / "CHANGELOG.md"
    if not changelog.is_absolute():
        changelog = repo / changelog
    parsed = parse_changelog(read_changelog(changelog))
    by_version = {_version_key(entry["version"]): entry for entry in parsed}

    output = _git(
        repo,
        "for-each-ref",
        "--sort=creatordate",
        "--format=%(refname:short)%00%(creatordate:short)%00%(refname)%00",
        "refs/tags",
    )
    tags: list[dict[str, str]] = []
    for row in output.splitlines():
        fields = row.split("\0")
        if len(fields) < 3 or not fields[0]:
            continue
        name, tag_date, ref = fields[:3]
        commit = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()
        tags.append({"name": name, "date": tag_date, "commit": commit, "ref": ref})

    # Git 中没有发布时间概念，标签创建时间可用于缺少 CHANGELOG 日期的版本；
    # 相同日期时保留 Git 返回的稳定顺序，范围仍按这个顺序连接相邻标签。
    entries: list[dict[str, str]] = []
    matched: set[str] = set()
    for index, tag in enumerate(tags):
        key = _version_key(tag["name"])
        changelog_entry = by_version.get(key)
        if changelog_entry:
            matched.add(key)
        previous = tags[index - 1]["name"] if index else ""
        entries.append(
            {
                "version": changelog_entry["version"] if changelog_entry else tag["name"],
                "heading": changelog_entry["heading"] if changelog_entry else tag["name"],
                "date": (changelog_entry["date"] if changelog_entry else "") or tag["date"],
                "body": changelog_entry["body"] if changelog_entry else "",
                "tag": tag["ref"],
                "tag_name": tag["name"],
                "tag_ref": tag["ref"],
                "commit": tag["commit"],
                "from_ref": f"refs/tags/{previous}" if previous else "",
                "to_ref": tag["ref"],
                "release_ref": tag["ref"],
                "range": f"refs/tags/{previous}..{tag['ref']}" if previous else "",
                "source": "CHANGELOG.md" if changelog_entry else "Git 标签",
            }
        )

    for changelog_entry in parsed:
        key = _version_key(changelog_entry["version"])
        if key.casefold() == "unreleased" or key in matched:
            continue
        entries.append(
            {
                "version": changelog_entry["version"],
                "heading": changelog_entry["heading"],
                "date": changelog_entry["date"],
                "body": changelog_entry["body"],
                "tag": "",
                "tag_name": "",
                "tag_ref": "",
                "commit": "",
                "from_ref": "",
                "to_ref": "",
                "release_ref": "",
                "range": "",
                "source": "CHANGELOG.md",
            }
        )

    entries.sort(key=lambda entry: (entry["date"], entry["version"].casefold()), reverse=True)
    return entries
