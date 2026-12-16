"""检查发布说明中的链接、目标版本和来源追溯信息。"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


_VERSION_LINE = re.compile(r"^\s*\*\*版本标签[：:]\*\*\s*(.*?)\s*$")
_CHANGE_HEADING = re.compile(r"^ {0,3}##\s+变更内容\s*#*\s*$")
_SECTION_END = re.compile(r"^ {0,3}#{1,2}(?:\s|$)")
_TOP_LEVEL_LIST_ITEM = re.compile(r"^ {0,3}(?:[-+*]|\d{1,9}[.)])\s+(.+?)\s*$")
_MARKDOWN_LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(?:<([^>\n]*)>|([^\s)]+))")
_AUTOLINK = re.compile(r"<(https?://[^>\s]+)>", re.IGNORECASE)
_BARE_URL = re.compile(r"https?://[^\s<>`]+", re.IGNORECASE)
_INLINE_CODE = re.compile(r"`+[^`]*`+")
_HASH = re.compile(r"^[0-9a-f]{7,64}$", re.IGNORECASE)
_BACKTICK_CONTENT = re.compile(r"`+([^`]+)`+")
_PLACEHOLDER_VERSIONS = {
    "待填写",
    "待定",
    "未填写",
    "todo",
    "tbd",
    "unknown",
    "...",
    "（待填写）",
}


def check_release_readiness(
    document: dict[str, Any], audience: str = "user", timeout: float = 5.0
) -> list[dict[str, str]]:
    """检查指定受众稿件的链接、目标版本和正文来源对应关系。"""
    issues: list[dict[str, str]] = []
    markdowns = document.get("markdowns")
    markdown = markdowns.get(audience) if isinstance(markdowns, Mapping) else None
    release_data = document.get("release_data")
    release_data = release_data if isinstance(release_data, Mapping) else {}

    if not isinstance(markdown, str):
        issues.append({
            "kind": "文档内容",
            "location": f"markdowns.{audience}",
            "message": "缺少该受众的 Markdown 正文，请生成或补齐对应稿件。",
        })
        markdown = ""

    issues.extend(_check_version(release_data.get("version"), markdown))
    issues.extend(_check_links(markdown, timeout))
    issues.extend(_check_sources(markdown, release_data.get("release_items")))
    return issues


def _check_version(metadata_version: Any, markdown: str) -> list[dict[str, str]]:
    metadata_value = _usable_version(metadata_version)
    markdown_version = None
    markdown_line = None
    for line_number, line in enumerate(markdown.splitlines(), start=1):
        match = _VERSION_LINE.match(line)
        if match:
            markdown_version = _usable_version(match.group(1))
            markdown_line = line_number
            break

    if metadata_value is None and markdown_version is None:
        return [{
            "kind": "版本信息",
            "location": "release_data.version / Markdown 版本标签",
            "message": "未找到有效的目标版本，请填写 release_data.version 或 Markdown 的 **版本标签：**。",
        }]
    if metadata_value and markdown_version and metadata_value != markdown_version:
        return [{
            "kind": "版本信息",
            "location": f"release_data.version / Markdown 第 {markdown_line} 行",
            "message": f"目标版本不一致（元数据为“{metadata_value}”，正文为“{markdown_version}”），请统一版本标签。",
        }]
    return []


def _usable_version(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    version = value.strip()
    if not version or version.casefold() in _PLACEHOLDER_VERSIONS:
        return None
    return version


def _check_links(markdown: str, timeout: float) -> list[dict[str, str]]:
    issues = []
    for line_number, url in _extract_http_links(markdown):
        location = f"Markdown 第 {line_number} 行"
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme.casefold() not in {"http", "https"}
                or not parsed.netloc
                or not parsed.hostname
                or any(character.isspace() for character in parsed.hostname)
            ):
                raise ValueError("地址不是完整的 HTTP(S) URL")
            _ = parsed.port
            request = Request(url, method="GET", headers={"User-Agent": "ReleaseNotesStudio/1.0"})
            with urlopen(request, timeout=timeout) as response:
                status = response.getcode()
            if status is None or not 200 <= status < 300:
                message = f"HTTP GET 返回状态码 {status}，请检查链接或确认目标页面可访问。"
                issues.append(_issue("失效链接", location, message))
        except HTTPError as error:
            issues.append(_issue(
                "失效链接",
                location,
                f"HTTP GET 返回状态码 {error.code}，请检查链接或确认目标页面可访问。",
            ))
        except (OSError, TimeoutError, ValueError) as error:
            detail = str(error).strip() or type(error).__name__
            issues.append(_issue(
                "失效链接",
                location,
                f"无法解析或访问链接（{detail}），请检查地址和网络可达性。",
            ))
    return issues


def _extract_http_links(markdown: str) -> list[tuple[int, str]]:
    links: list[tuple[int, str]] = []
    seen: set[tuple[int, str]] = set()
    fence_character = None
    fence_length = 0

    for line_number, line in enumerate(markdown.splitlines(), start=1):
        fence_match = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match.group(1)
            if fence_character is None:
                fence_character = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_character and len(marker) >= fence_length:
                fence_character = None
                fence_length = 0
            continue
        if fence_character is not None:
            continue

        visible_line = _INLINE_CODE.sub("", line)
        candidates = [
            match.group(1) if match.group(1) is not None else match.group(2)
            for match in _MARKDOWN_LINK.finditer(visible_line)
        ]
        candidates.extend(match.group(1) for match in _AUTOLINK.finditer(visible_line))
        candidates.extend(_trim_bare_url(match.group(0)) for match in _BARE_URL.finditer(visible_line))
        for candidate in candidates:
            if not candidate or not candidate.casefold().startswith(("http://", "https://")):
                continue
            identity = (line_number, candidate)
            if identity not in seen:
                seen.add(identity)
                links.append(identity)
    return links


def _trim_bare_url(url: str) -> str:
    url = url.rstrip(".,;:!?，。；：！？")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1]
    return url


def _check_sources(markdown: str, raw_release_items: Any) -> list[dict[str, str]]:
    release_items = (
        list(raw_release_items)
        if isinstance(raw_release_items, Sequence) and not isinstance(raw_release_items, (str, bytes))
        else []
    )
    markdown_items = _change_list_items(markdown)
    issues = []

    for index, (line_number, content) in enumerate(markdown_items):
        location = f"Markdown 第 {line_number} 行"
        if index >= len(release_items) or not isinstance(release_items[index], Mapping):
            issues.append(_issue(
                "来源追溯",
                location,
                "该正文条目没有对应的 release_data.release_items 来源元数据，请补齐来源记录或移除无来源条目。",
            ))
            continue

        expected_hashes = _source_hashes(release_items[index])
        if not expected_hashes:
            issues.append(_issue(
                "来源追溯",
                location,
                f"对应的 release_data.release_items[{index}] 缺少 hash 或 source_hash，请补齐来源标识。",
            ))
            continue

        markdown_hashes = _item_hashes(content)
        if markdown_hashes and not any(
            _hash_matches(markdown_hash, expected_hash)
            for markdown_hash in markdown_hashes
            for expected_hash in expected_hashes
        ):
            issues.append(_issue(
                "来源追溯",
                location,
                "正文标注的来源哈希与该位置对应的原始来源不一致，请恢复正确来源或调整正文顺序。",
            ))
    return issues


def _change_list_items(markdown: str) -> list[tuple[int, str]]:
    items = []
    in_changes = False
    for line_number, line in enumerate(markdown.splitlines(), start=1):
        if not in_changes:
            if _CHANGE_HEADING.match(line):
                in_changes = True
            continue
        if _SECTION_END.match(line):
            break
        match = _TOP_LEVEL_LIST_ITEM.match(line)
        if match:
            items.append((line_number, match.group(1)))
    return items


def _source_hashes(item: Mapping[str, Any]) -> list[str]:
    hashes = []
    for field_name in ("hash", "source_hash"):
        value = item.get(field_name)
        if isinstance(value, str) and value.strip():
            normalized = value.strip().casefold()
            if normalized not in hashes:
                hashes.append(normalized)
    return hashes


def _item_hashes(content: str) -> list[str]:
    return [
        match.group(1).strip().casefold()
        for match in _BACKTICK_CONTENT.finditer(content)
        if _HASH.fullmatch(match.group(1).strip())
    ]


def _hash_matches(markdown_hash: str, source_hash: str) -> bool:
    return markdown_hash == source_hash or source_hash.startswith(markdown_hash) or markdown_hash.startswith(source_hash)


def _issue(kind: str, location: str, message: str) -> dict[str, str]:
    return {"kind": kind, "location": location, "message": message}
