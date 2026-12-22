"""将多个组件的版本草稿整理为一份版本总览。

组件总览只读取草稿，不会写回来源文件。输入可以是网页保存的 JSON、Markdown
草稿，也可以是已加载的字典，便于网页接口和命令行共享同一套渲染逻辑。
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)|(https?://[^\s)>]+)")
_VERSION_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])v?(?P<version>\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(r"(?<!\d)(?P<date>\d{4}-\d{2}-\d{2})(?!\d)")
_CATEGORY_NAMES = {
    "Added": "新增功能",
    "Feature": "新增功能",
    "Features": "新增功能",
    "New": "新增功能",
    "新功能": "新增功能",
    "Changed": "变化内容",
    "Change": "变化内容",
    "Changes": "变化内容",
    "Other": "变化内容",
    "Other Changes": "变化内容",
    "Other Change": "变化内容",
    "其他变更": "变化内容",
    "Fixed": "问题修复",
    "Fix": "问题修复",
    "Bug Fix": "问题修复",
    "Bug Fixes": "问题修复",
    "Bugfix": "问题修复",
    "修复与体验优化": "问题修复",
    "Deprecated": "弃用提示",
    "Removed": "移除内容",
    "Security": "安全修复",
    "新增": "新增功能",
    "新增功能": "新增功能",
    "变化": "变化内容",
    "变化内容": "变化内容",
    "修复": "问题修复",
    "问题修复": "问题修复",
    "弃用": "弃用提示",
    "弃用提示": "弃用提示",
    "移除": "移除内容",
    "移除内容": "移除内容",
    "安全": "安全修复",
    "安全修复": "安全修复",
}
_CATEGORY_ORDER = ("新增功能", "变化内容", "问题修复", "弃用提示", "移除内容", "安全修复")


def _as_text(value: Any) -> str:
    return str(value or "").strip()


def _source_text(source: Any) -> tuple[Mapping[str, Any] | None, str | None, str | None]:
    """返回 (JSON 字典, 原始 Markdown, 来源路径)。"""
    if isinstance(source, Mapping):
        # 网页选择器常用 {draft: {...}, component: ...} 包装格式。
        wrapped = source.get("draft")
        if isinstance(wrapped, Mapping):
            payload = dict(wrapped)
            for key in ("component", "component_name", "name", "source"):
                if key in source and key not in payload:
                    payload[key] = source[key]
            return payload, _as_text(payload.get("markdown")) or None, _as_text(source.get("source")) or None
        referenced = _as_text(source.get("source") or source.get("path"))
        if referenced and Path(referenced).expanduser().is_file():
            payload, raw, path = _source_text(Path(referenced))
            merged = dict(payload or {})
            for key in ("component", "component_name", "name"):
                if key in source:
                    merged[key] = source[key]
            return merged, raw, path
        return source, _as_text(source.get("markdown")) or None, referenced or None
    path = Path(source).expanduser()
    raw = path.read_text(encoding="utf-8")
    if path.suffix.casefold() == ".json":
        decoded = json.loads(raw)
        if not isinstance(decoded, Mapping):
            raise ValueError(f"版本草稿 JSON 须为对象：{path}")
        return decoded, _as_text(decoded.get("markdown")) or None, str(path)
    return None, raw, str(path)


def _extract_links(payload: Mapping[str, Any] | None, raw: str) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(title: str, url: str) -> None:
        url = url.strip().rstrip(".,，。；;")
        if not url or url in seen:
            return
        seen.add(url)
        links.append({"title": title.strip() or "相关链接", "url": url})

    for match in _LINK_PATTERN.finditer(raw):
        add(match.group(1) or "相关链接", match.group(2) or match.group(3) or "")
    if payload:
        for key, title in (("download_url", "下载版本"), ("download", "下载版本"), ("docs_url", "查看文档"), ("docs", "查看文档")):
            value = _as_text(payload.get(key))
            if value:
                add(title, value)
        references = payload.get("references")
        if isinstance(references, Sequence) and not isinstance(references, (str, bytes)):
            for item in references:
                if isinstance(item, Mapping):
                    add(_as_text(item.get("title")) or "相关链接", _as_text(item.get("url")))
    return links


def _category_name(value: str) -> str | None:
    normalized = re.sub(r"[：:()（）\[\]#]", " ", value).strip().casefold()
    normalized = re.sub(r"\s+", " ", normalized)
    for source, target in _CATEGORY_NAMES.items():
        if source.casefold() == normalized:
            return target
    return None


def _parse_original_sections(markdown: str) -> dict[str, list[str]]:
    """读取 Markdown 条目时保留原始文字及列表格式。"""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    skipped_heading_level: int | None = None
    # 条目下面常有两格缩进的模块、文件或嵌套列表说明。它们属于上一条
    # 发布条目，不能被误算成新的条目；同时保留原文字，方便总览核对来源。
    last_section: str | None = None
    last_index: int | None = None
    ignored = {
        "安装与升级提示", "安装提示", "下载与文档", "致谢", "related links",
        "相关链接", "下载", "文档", "summary", "摘要", "文件变更概览",
    }
    for line in markdown.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        heading = re.match(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            heading_level = len(heading.group(1))
            if skipped_heading_level is not None:
                if heading_level > skipped_heading_level:
                    continue
                skipped_heading_level = None
            label = heading.group(2).strip()
            category = _category_name(label)
            if category:
                current = category
            elif label.casefold() in ignored:
                current = None
                if label.casefold() == "文件变更概览":
                    skipped_heading_level = heading_level
            elif label.casefold() in {"变更内容", "changes"}:
                current = "变化内容"
            else:
                # 自定义栏目也是用户原始条目的一部分，保留栏目名并在
                # 标准栏目之后渲染，避免未知分类被悄悄丢弃。
                current = label
            last_section = None
            last_index = None
            continue
        item = re.match(r"^(?P<indent>\s*)(?:[-+*]|\d+[.)])\s+(?P<text>.+?)\s*$", line)
        if item:
            if current is None:
                continue
            value = item.group("text").strip()
            if value:
                indent = len(item.group("indent").replace("\t", "    "))
                # 缩进列表是当前条目的补充内容。用换行保留其原始层级，
                # 但只计入一条，避免“条目数量”被嵌套列表放大。
                if indent and last_section == current and last_index is not None:
                    sections[current][last_index] += "\n" + line.strip()
                else:
                    sections.setdefault(current, []).append(value)
                    last_section = current
                    last_index = len(sections[current]) - 1
            continue
        if current is not None and last_section == current and last_index is not None and line.strip() and line[:1].isspace():
            # 条目后的缩进行也是原始条目的一部分（例如生成草稿中的“模块：”）。
            sections[current][last_index] += "\n" + line.strip()
    return sections


def _without_link_sections(markdown: str) -> str:
    """从正文回退内容中移除将单独渲染的链接栏目。"""

    lines: list[str] = []
    skipping = False
    for line in markdown.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        heading = re.match(r"^\s*#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            label = heading.group(1).strip().casefold()
            skipping = label in {"安装与升级提示", "下载与文档", "下载", "文档", "致谢", "related links", "相关链接"}
        if not skipping:
            lines.append(line)
    return "\n".join(lines).strip()


def _normalise_sections(raw_sections: Any) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    if not isinstance(raw_sections, Mapping):
        return result
    for raw_name, raw_items in raw_sections.items():
        raw_name = _as_text(raw_name)
        name = _category_name(raw_name) or raw_name or "变化内容"
        if isinstance(raw_items, str):
            values = raw_items.splitlines()
        elif isinstance(raw_items, Sequence) and not isinstance(raw_items, (str, bytes)):
            values = [str(item) for item in raw_items]
        else:
            values = [str(raw_items)]
        clean: list[str] = []
        for item in values:
            value = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+", "", item).strip()
            if value and value not in clean:
                clean.append(value)
        if clean:
            result.setdefault(name, []).extend(value for value in clean if value not in result.get(name, []))
    return result


def _markdown_version(markdown: str) -> str:
    """从标题优先读取版本号；总览允许来源草稿不带发布日期。"""
    for line in markdown.splitlines():
        heading = re.match(r"^\s*#{1,6}\s+(.+?)\s*#*\s*$", line)
        if not heading:
            continue
        title = heading.group(1).strip()
        match = _VERSION_PATTERN.search(title)
        if match:
            return match.group("version")
        if re.search(r"\bunreleased\b", title, re.IGNORECASE):
            return "Unreleased"
    match = _VERSION_PATTERN.search(markdown)
    return match.group("version") if match else ""


def _component_from_source(source: Any, component_name: str | None = None) -> dict[str, Any]:
    payload, raw, source_path = _source_text(source)
    payload = dict(payload or {})
    if raw is None:
        raw = _as_text(payload.get("markdown") or payload.get("body") or payload.get("notes"))
    # Release 草稿 JSON 同时保存升级指南摘要（sections）和真正发布的
    # changelog 条目（body）。发布文档以 body 为准；只有它没有可读栏目时
    # 才回退到显式 sections。总览也接受没有日期的草稿，因此不调用要求
    # 版本与日期都齐全的 CHANGELOG 导出解析器。
    body = _as_text(payload.get("body") or payload.get("markdown") or payload.get("notes")) or raw
    sections = _parse_original_sections(body) if body else {}
    if not sections:
        sections = _normalise_sections(payload.get("sections") or payload.get("changes") or payload.get("categories"))
    component = (
        component_name
        or _as_text(payload.get("component") or payload.get("component_name") or payload.get("project") or payload.get("name"))
        or (Path(source_path).stem if source_path else "未命名组件")
    )
    version = _as_text(payload.get("version") or payload.get("tag") or payload.get("to_ref")) or _markdown_version(body)
    release_date = _as_text(payload.get("release_date") or payload.get("date"))
    if not release_date and body:
        match = _DATE_PATTERN.search(body)
        release_date = match.group("date") if match else ""
    item_count = sum(len(items) for items in sections.values())
    links = _extract_links(payload, body)
    return {
        "component": component,
        "version": version,
        "date": release_date,
        "release_date": release_date,
        "summary": _as_text(payload.get("summary")),
        "sections": sections,
        "item_count": item_count,
        "entry_count": item_count,
        "count": item_count,
        "links": links,
        "body": body,
        "source": source_path or _as_text(payload.get("source")),
    }


def load_component_draft(source: Any, *, component: str | None = None) -> dict[str, Any]:
    """加载一份草稿并附加组件名称、条目数量及链接信息。"""

    return _component_from_source(source, component)


def load_component_drafts(sources: str | Path | Mapping[str, Any] | Iterable[Any]) -> list[dict[str, Any]]:
    """批量读取组件草稿；目录会递归读取 Markdown/JSON 文件。"""

    if isinstance(sources, (str, Path, Mapping)):
        source_items: list[Any] = [sources]
    else:
        source_items = list(sources)
    expanded: list[Any] = []
    for source in source_items:
        if isinstance(source, (str, Path)):
            path = Path(source).expanduser()
            if path.is_dir():
                expanded.extend(sorted(p for p in path.rglob("*") if p.suffix.casefold() in {".md", ".markdown", ".json"} and p.name.casefold() not in {"readme.md", "changelog.md"}))
                continue
        expanded.append(source)
    return [load_component_draft(source) for source in expanded]


def _ordered_components(components: list[dict[str, Any]], order: Sequence[Any] | None) -> list[dict[str, Any]]:
    if not order:
        return components
    by_name = {str(item.get("component")): item for item in components}
    selected: list[dict[str, Any]] = []
    used: set[int] = set()
    for key in order:
        item: dict[str, Any] | None = None
        if isinstance(key, int) and 0 <= key < len(components):
            item = components[key]
        elif str(key) in by_name:
            item = by_name[str(key)]
        if item is not None and id(item) not in used:
            selected.append(item)
            used.add(id(item))
    selected.extend(item for item in components if id(item) not in used)
    return selected


def build_overview(
    sources: Iterable[Any] | Any,
    *,
    components: Sequence[str] | None = None,
    title: str = "版本总览",
    release_date: str | None = None,
    summary: str | None = None,
    order: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """从多份现有草稿构建总览数据，不修改任何来源草稿。"""

    entries = load_component_drafts(sources)
    if components:
        entries = [dict(entry, component=str(components[index]).strip() or entry["component"]) if index < len(components) else entry for index, entry in enumerate(entries)]
    entries = _ordered_components(entries, order)
    if not entries:
        raise ValueError("至少需要选择一份组件发布草稿")
    final_title = _as_text(title) or "版本总览"
    final_date = _as_text(release_date) or date.today().isoformat()
    final_summary = _as_text(summary) or f"本次总览汇集 {len(entries)} 个组件的发布更新。"
    overview = {
        "title": final_title,
        "release_date": final_date,
        "date": final_date,
        "summary": final_summary,
        "components": deepcopy(entries),
    }
    overview["markdown"] = render_markdown(overview)
    return overview


def render_markdown(overview: Mapping[str, Any]) -> str:
    """渲染标题、日期、组件顺序、版本、条目和原始链接。"""

    title = _as_text(overview.get("title")) or "版本总览"
    release_date = _as_text(overview.get("release_date") or overview.get("date"))
    summary = _as_text(overview.get("summary"))
    lines = [f"# {title}", ""]
    if release_date:
        lines.extend((f"**发布日期：** {release_date}", ""))
    if summary:
        lines.extend((summary, ""))
    components = overview.get("components") or []
    for entry in components:
        if not isinstance(entry, Mapping):
            continue
        component_start = len(lines)
        name = _as_text(entry.get("component") or entry.get("name")) or "未命名组件"
        version = _as_text(entry.get("version"))
        item_count = entry.get("item_count", entry.get("entry_count", entry.get("count")))
        if item_count is None:
            item_count = sum(len(values) for values in (_normalise_sections(entry.get("sections"))).values())
        lines.extend((f"## {name}", ""))
        if version:
            lines.append(f"**组件版本：** {version}")
        lines.append(f"**条目数量：** {item_count}")
        entry_date = _as_text(entry.get("date") or entry.get("release_date"))
        if entry_date:
            lines.append(f"**组件发布日期：** {entry_date}")
        entry_summary = _as_text(entry.get("summary"))
        if entry_summary:
            lines.extend(("", entry_summary))
        sections = _normalise_sections(entry.get("sections"))
        if sections:
            categories = [*_CATEGORY_ORDER, *(name for name in sections if name not in _CATEGORY_ORDER)]
            for category in categories:
                items = sections.get(category, [])
                if not items:
                    continue
                lines.extend(("", f"### {category}", ""))
                lines.extend(f"- {item}" for item in items)
        else:
            body = _without_link_sections(_as_text(entry.get("body")))
            if body:
                lines.extend(("", body.rstrip()))
        links = entry.get("links") or []
        if links:
            rendered_component = "\n".join(lines[component_start:])
            rendered_links: list[str] = []
            for link in links:
                if isinstance(link, Mapping):
                    url = _as_text(link.get("url"))
                    label = _as_text(link.get("title")) or "相关链接"
                    # 正文条目可能已包含同一 Markdown 链接，避免在“相关链接”中重复列出。
                    if url and url not in rendered_component:
                        rendered_links.append(f"- [{label}]({url})")
            if rendered_links:
                lines.extend(("", "### 相关链接", "", *rendered_links))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# 语义化别名供 CLI、网页和第三方调用。
compose_overview = build_overview
render_overview_markdown = render_markdown

__all__ = [
    "build_overview",
    "compose_overview",
    "load_component_draft",
    "load_component_drafts",
    "render_markdown",
    "render_overview_markdown",
]
