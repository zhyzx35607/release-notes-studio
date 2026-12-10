"""CHANGELOG 文件的版本定位、预览与写入。"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path


_HEADING = re.compile(r"(?m)^##[ \t]+(?P<title>[^\r\n]+)[ \t]*\r?$")
_VERSION_TITLE = re.compile(
    r"^(?:"
    r"\[?(?P<version>Unreleased|v?\d+(?:\.\d+)*(?:[-+][A-Za-z0-9.-]+)?)\]?"
    r"(?:[ \t]*(?:[-–—]|\()[ \t]*(?P<date>\d{4}-\d{2}-\d{2})\)?)?"
    r"|\[(?P<reference>[A-Za-z0-9][A-Za-z0-9._/+~-]*)\]"
    r"[ \t]*[-–—][ \t]*(?P<reference_date>\d{4}-\d{2}-\d{2})"
    r")[ \t]*$",
    re.IGNORECASE,
)


def read_changelog(path: str | Path) -> str:
    """读取仓库中的 CHANGELOG.md；文件尚不存在时返回空文本。"""
    changelog_path = Path(path)
    if not changelog_path.exists():
        return ""
    return changelog_path.read_text(encoding="utf-8")


def _version_headings(markdown: str) -> list[tuple[re.Match[str], str, str]]:
    headings = []
    for match in _HEADING.finditer(markdown):
        title_match = _VERSION_TITLE.fullmatch(match.group("title").strip())
        if title_match:
            version = title_match.group("version") or title_match.group("reference")
            release_date = title_match.group("date") or title_match.group("reference_date") or ""
            headings.append((match, version, release_date))
    return headings


def parse_changelog(markdown: str) -> list[dict[str, str]]:
    """提取常见版本标题及正文，正文保留 Markdown 格式。"""
    headings = _version_headings(markdown)
    entries = []
    for index, (match, version, release_date) in enumerate(headings):
        end = headings[index + 1][0].start() if index + 1 < len(headings) else len(markdown)
        entries.append(
            {
                "heading": match.group("title").strip(),
                "version": version,
                "date": release_date,
                "body": markdown[match.end() : end].strip(),
            }
        )
    return entries


def _version_key(version: str) -> str:
    normalized = version.strip()
    if normalized.lower().startswith("v"):
        normalized = normalized[1:]
    return normalized.casefold()


def update_changelog(markdown: str, version: str, release_date: str, body: str) -> str:
    """生成完整 CHANGELOG 预览，替换同版本内容或在历史版本前插入新版本。"""
    version = version.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/+~-]*", version):
        raise ValueError("版本名只能包含字母、数字、点、斜线、加号、波浪线、下划线和连字符")
    release_date = release_date.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", release_date):
        raise ValueError("发布日期必须使用 YYYY-MM-DD 格式")
    try:
        normalized_date = date.fromisoformat(release_date).isoformat()
    except ValueError as error:
        raise ValueError("发布日期必须使用 YYYY-MM-DD 格式") from error
    body = body.strip()
    if not body:
        raise ValueError("版本说明正文不能为空")

    newline = "\r\n" if "\r\n" in markdown else "\n"
    body = body.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)
    new_section = f"## [{version}] - {normalized_date}{newline}{newline}{body}"
    headings = _version_headings(markdown)
    target_key = _version_key(version)
    for index, (match, existing_version, _) in enumerate(headings):
        if _version_key(existing_version) != target_key:
            continue
        end = headings[index + 1][0].start() if index + 1 < len(headings) else len(markdown)
        suffix = markdown[end:].lstrip("\r\n")
        separator = newline * (2 if suffix else 1)
        return markdown[: match.start()] + new_section + separator + suffix

    if headings:
        insertion_point = headings[0][0].start()
    else:
        insertion_point = len(markdown)
    prefix = markdown[:insertion_point]
    suffix = markdown[insertion_point:]
    if prefix:
        prefix = prefix.rstrip("\r\n") + newline * 2
    suffix = suffix.lstrip("\r\n")
    separator = newline * (2 if suffix else 1)
    return prefix + new_section + separator + suffix


def write_changelog(path: str | Path, markdown: str) -> None:
    """将已合并的完整 Markdown 写入指定 CHANGELOG 文件。"""
    Path(path).write_text(markdown, encoding="utf-8")
