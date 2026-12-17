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
_ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_HASH = re.compile(r"^[0-9a-f]{7,64}$", re.IGNORECASE)
_BACKTICK_CONTENT = re.compile(r"`+([^`]+)`+")
_PLACEHOLDER_TEXT = re.compile(
    r"待填写|待补充|待确认|待定|未填写|未补充|尚未填写|尚未补充|"
    r"(?<![\w])(?:TODO|TBD|FIXME|PLACEHOLDER|REPLACE[_ -]?ME|CHANGE[_ -]?ME|XXX)(?![\w])",
    re.IGNORECASE,
)
_NO_CHANGE_TEXT = re.compile(
    r"(?:本版本)?(?:暂无|没有|无)(?:任何|相关)?(?:变更|更新|功能|修复|内容)"
)
_VERSION_TEMPLATE = re.compile(
    r"^(?:v)?x(?:\.y)?(?:\.z)?$|^(?:\d+\.){1,2}x$|"
    r"^(?:<|\[|\{\{?)?(?:version|版本(?:号)?)(?:>|\]|\}\}?)?$",
    re.IGNORECASE,
)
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
_NON_CHANGE_HEADINGS = {
    "安装与升级提示",
    "下载与文档",
    "升级提示",
    "致谢",
    "贡献者",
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
    issues.extend(_check_change_content(markdown))
    issues.extend(_check_placeholders(markdown))
    issues.extend(_check_links(markdown, timeout))
    issues.extend(_check_sources(markdown, release_data.get("release_items")))
    return issues


def _check_version(metadata_version: Any, markdown: str) -> list[dict[str, str]]:
    metadata_value = _usable_version(metadata_version)
    markdown_version = None
    markdown_line = None
    for line_number, line in _markdown_lines(markdown):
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
    if (
        not version
        or version.casefold() in _PLACEHOLDER_VERSIONS
        or _PLACEHOLDER_TEXT.search(version)
        or _VERSION_TEMPLATE.fullmatch(version)
    ):
        return None
    return version


def _check_change_content(markdown: str) -> list[dict[str, str]]:
    lines = list(_markdown_lines(markdown))
    section_start = next(
        (
            index
            for index, (_, line) in enumerate(lines)
            if _CHANGE_HEADING.match(line)
        ),
        None,
    )
    if section_start is None:
        categories = []
        heading_boundaries = []
        for index, (line_number, line) in enumerate(lines):
            heading = _ATX_HEADING.match(line)
            if heading and len(heading.group(1)) == 2:
                heading_boundaries.append(index)
            if (
                heading
                and len(heading.group(1)) == 2
                and heading.group(2).strip().casefold() not in _NON_CHANGE_HEADINGS
            ):
                categories.append((index, heading.group(2).strip(), line_number))
        if categories:
            return _check_category_bodies(
                lines,
                categories,
                len(lines),
                heading_boundaries=heading_boundaries,
            )
        insertion_line = len(markdown.splitlines()) + 1
        return [_issue(
            "变更内容",
            f"Markdown 第 {insertion_line} 行",
            "缺少按类别整理的变更内容，请添加 **## 变更内容** 及分类标题和条目。",
        )]

    section_line = lines[section_start][0]
    section_end = len(lines)
    for index in range(section_start + 1, len(lines)):
        heading = _ATX_HEADING.match(lines[index][1])
        if heading and len(heading.group(1)) <= 2:
            section_end = index
            break

    categories: list[tuple[int, str, int]] = []
    for index in range(section_start + 1, section_end):
        line_number, line = lines[index]
        heading = _ATX_HEADING.match(line)
        if heading and len(heading.group(1)) == 3:
            categories.append((index, heading.group(2).strip(), line_number))

    if not categories:
        return [_issue(
            "变更内容",
            f"Markdown 第 {section_line} 行",
            "**## 变更内容** 下缺少分类标题和有效变更内容，请补充分类（如 ### 新增功能）及条目。",
        )]

    return _check_category_bodies(lines, categories, section_end)


def _check_category_bodies(
    lines: list[tuple[int, str]],
    categories: list[tuple[int, str, int]],
    section_end: int,
    heading_boundaries: list[int] | None = None,
) -> list[dict[str, str]]:
    issues = []
    boundaries = sorted({category[0] for category in categories} | set(heading_boundaries or ()))
    for category_index, (line_index, category, line_number) in enumerate(categories):
        end_index = (
            next((boundary for boundary in boundaries if boundary > line_index), None)
            if category_index + 1 < len(categories) or heading_boundaries
            else None
        )
        if end_index is None:
            end_index = (
                categories[category_index + 1][0]
                if category_index + 1 < len(categories)
                else section_end
            )
        if not any(
            _is_substantive_change_line(line)
            for _, line in lines[line_index + 1 : end_index]
        ):
            issues.append(_issue(
                "变更内容",
                f"Markdown 第 {line_number} 行",
                f"变更分类“{category}”没有有效内容，请补充条目或移除空分类。",
            ))
    return issues


def _is_substantive_change_line(line: str) -> bool:
    visible_line = _INLINE_CODE.sub("", line).strip()
    if not visible_line or _ATX_HEADING.match(visible_line):
        return False
    if re.fullmatch(r"(?:[-*_]\s*){3,}", visible_line):
        return False
    if visible_line.startswith("<!--") and visible_line.endswith("-->"):
        return False
    return (
        _PLACEHOLDER_TEXT.search(visible_line) is None
        and _NO_CHANGE_TEXT.search(visible_line) is None
    )


def _check_placeholders(markdown: str) -> list[dict[str, str]]:
    issues = []
    for line_number, line in _markdown_lines(markdown):
        visible_line = _INLINE_CODE.sub("", line)
        visible_line = _AUTOLINK.sub("", visible_line)
        visible_line = _BARE_URL.sub("", visible_line)
        matches = list(_PLACEHOLDER_TEXT.finditer(visible_line))
        if matches:
            placeholders = ", ".join(dict.fromkeys(match.group(0) for match in matches))
            issues.append(_issue(
                "未处理占位符",
                f"Markdown 第 {line_number} 行",
                f"发现未处理的占位内容（{placeholders}），请替换为可发布的实际内容。",
            ))
    return issues


def _markdown_lines(markdown: str) -> list[tuple[int, str]]:
    lines = []
    fence_character = None
    fence_length = 0
    for line_number, line in enumerate(markdown.splitlines(), start=1):
        fence_match = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match.group(1)
            if fence_character is None:
                fence_character = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_character and len(marker) >= fence_length and not line[len(marker) :].strip():
                fence_character = None
                fence_length = 0
            continue
        if fence_character is None:
            lines.append((line_number, line))
    return lines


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
    for line_number, line in _markdown_lines(markdown):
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
