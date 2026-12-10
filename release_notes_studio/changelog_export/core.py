"""将版本说明草稿整理为 Keep a Changelog 风格的文档。

版本草稿通常由网页工作台或 ``release`` 命令生成。这个模块只处理草稿
文本和轻量字典数据，因此可以在命令行、网页接口和其他自动化入口复用。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


CATEGORY_ORDER = ("Added", "Changed", "Fixed", "Deprecated", "Removed", "Security")
_VERSION_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])v?(?P<version>\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(r"(?<!\d)(?P<date>\d{4}-\d{2}-\d{2})(?!\d)")
_HEADING_PATTERN = re.compile(r"^(?P<marks>#{1,6})[ \t]+(?P<title>.+?)[ \t]*#?[ \t]*$")
_BULLET_PATTERN = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+(?P<text>.+?)\s*$")

_CATEGORY_ALIASES = {
    "added": "Added",
    "add": "Added",
    "feature": "Added",
    "features": "Added",
    "new": "Added",
    "新增": "Added",
    "新增功能": "Added",
    "新功能": "Added",
    "增加": "Added",
    "添加": "Added",
    "changed": "Changed",
    "change": "Changed",
    "changes": "Changed",
    "other changes": "Changed",
    "other": "Changed",
    "变更": "Changed",
    "变化": "Changed",
    "变化内容": "Changed",
    "其他变更": "Changed",
    "改进": "Changed",
    "优化": "Changed",
    "修订": "Changed",
    "fixed": "Fixed",
    "fix": "Fixed",
    "bug fixes": "Fixed",
    "bugfix": "Fixed",
    "修复": "Fixed",
    "修复与体验优化": "Fixed",
    "问题修复": "Fixed",
    "deprecated": "Deprecated",
    "deprecations": "Deprecated",
    "弃用": "Deprecated",
    "移除": "Removed",
    "removed": "Removed",
    "remove": "Removed",
    "security": "Security",
    "安全": "Security",
    "安全修复": "Security",
}
_IGNORED_HEADINGS = {
    "安装与升级提示",
    "升级注意事项",
    "下载与文档",
    "下载",
    "文档",
    "致谢",
    "摘要",
    "summary",
    "installation",
    "upgrade notes",
    "release notes",
}
_COMMIT_PREFIX = re.compile(
    r"^(?:feat(?:ure)?|fix|bugfix|hotfix|perf|refactor|docs?|chore|test|build|ci|style)"
    r"(?:\([^)]*\))?!?\s*[:：]\s*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VersionDraft:
    """一个可写入 CHANGELOG 的版本草稿。"""

    version: str
    release_date: str
    sections: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def date(self) -> str:
        """为调用方提供简短的日期属性。"""

        return self.release_date


def _clean_version(version: object) -> str:
    value = str(version or "").strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1].strip()
    if value.lower().startswith("v") and len(value) > 1 and value[1].isdigit():
        value = value[1:]
    if value.lower() == "unreleased":
        return "Unreleased"
    if not re.fullmatch(r"\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?", value):
        raise ValueError("版本号必须类似 1.2.3 或 Unreleased")
    return value


def _clean_date(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("版本草稿缺少发布日期（格式应为 YYYY-MM-DD）")
    match = _DATE_PATTERN.search(text)
    if match:
        text = match.group("date")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as error:
        raise ValueError("发布日期必须使用 YYYY-MM-DD 格式") from error


def _category(value: object) -> str | None:
    normalized = re.sub(r"[：:()（）\[\]#]", " ", str(value or "")).strip().casefold()
    normalized = re.sub(r"\s+", " ", normalized)
    return _CATEGORY_ALIASES.get(normalized)


def _extract_version(text: str) -> str | None:
    # 版本标题优先于正文中的版本引用。
    for line in text.splitlines():
        match = _HEADING_PATTERN.match(line.strip())
        if not match:
            continue
        title = match.group("title").strip()
        if title.casefold() in {"changelog", "change log", "更新日志"}:
            continue
        if title.casefold() == "unreleased" or re.search(r"\bunreleased\b", title, re.I):
            return "Unreleased"
        version_match = _VERSION_PATTERN.search(title)
        if version_match:
            return version_match.group("version")
    for match in _VERSION_PATTERN.finditer(text):
        return match.group("version")
    return None


def _extract_date(text: str) -> str | None:
    match = _DATE_PATTERN.search(text)
    return match.group("date") if match else None


def _summary_item(text: str) -> str:
    value = _COMMIT_PREFIX.sub("", text.strip()).strip()
    return value or text.strip()


def _normalise_sections(sections: Mapping[object, Any]) -> dict[str, tuple[str, ...]]:
    result: dict[str, list[str]] = {name: [] for name in CATEGORY_ORDER}
    for raw_name, raw_items in sections.items():
        name = _category(raw_name)
        if name is None:
            # Unknown sections are still useful release changes. Keep them under
            # Changed rather than silently dropping a user's draft.
            name = "Changed"
        if isinstance(raw_items, str):
            items = raw_items.splitlines()
        elif isinstance(raw_items, Sequence):
            items = [str(item) for item in raw_items]
        else:
            items = [str(raw_items)]
        for item in items:
            match = _BULLET_PATTERN.match(item)
            value = match.group("text") if match else item.strip()
            value = _summary_item(value)
            if value and value not in result[name]:
                result[name].append(value)
    return {name: tuple(items) for name, items in result.items() if items}


def _parse_markdown_sections(markdown: str) -> dict[str, tuple[str, ...]]:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    sections: dict[str, list[str]] = {name: [] for name in CATEGORY_ORDER}
    current: str | None = None
    unscoped: list[str] = []
    explicit_category = False

    def add_item(value: str, category: str | None = None) -> None:
        cleaned = _summary_item(value)
        if not cleaned:
            return
        target = category or current or "Changed"
        if cleaned not in sections[target]:
            sections[target].append(cleaned)

    for line in lines:
        heading = _HEADING_PATTERN.match(line.strip())
        if heading:
            title = heading.group("title").strip()
            mapped = _category(title)
            if mapped:
                current = mapped
                explicit_category = True
            elif title.casefold() in _IGNORED_HEADINGS:
                current = None
            elif title.casefold() in {"changelog", "change log", "更新日志"}:
                current = None
            elif len(heading.group("marks")) <= 2:
                # A generic second-level body, such as “变更内容”, is Changed.
                current = "Changed" if title.casefold() in {"变更内容", "changes"} else None
            continue
        bullet = _BULLET_PATTERN.match(line)
        if bullet:
            if current is not None:
                add_item(bullet.group("text"), current)
            else:
                unscoped.append(bullet.group("text"))
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith(">"):
            continue
        # Markdown generated by the release draft command may include
        # indented metadata lines immediately after a bullet, for example
        # ``模块：导入`` or ``文件：src/importer.py``. They are continuation
        # details for the preceding item, not separate changelog entries.
        if line[0].isspace():
            continue
        # Keep prose only inside an explicit category. This skips summaries,
        # metadata, download links and installation instructions in release drafts.
        if current is not None and not _DATE_PATTERN.search(stripped):
            add_item(stripped, current)
        elif current is None and not _DATE_PATTERN.search(stripped):
            unscoped.append(stripped)

    # A generic body is retained as Changed when no explicit category was found.
    # Once a draft contains explicit categories, unscoped text is metadata such
    # as summaries or installation notes and should not leak into the changelog.
    if unscoped and not explicit_category:
        for item in unscoped:
            add_item(item, "Changed")
    return {name: tuple(items) for name, items in sections.items() if items}


def parse_draft(
    source: str | Path | Mapping[str, Any] | VersionDraft,
    *,
    version: str | None = None,
    release_date: str | None = None,
) -> VersionDraft:
    """读取一个 Markdown、JSON 或字典形式的版本草稿。"""

    if isinstance(source, VersionDraft):
        return source
    source_path: Path | None = None
    payload: Mapping[str, Any] | None = None
    markdown: str | None = None
    if isinstance(source, Mapping):
        payload = source
    elif isinstance(source, Path):
        source_path = source
    elif isinstance(source, str):
        # Markdown text can be long enough to exceed the platform's filename
        # limit.  Treat it as text when probing it as a path raises OSError.
        try:
            candidate = Path(source).expanduser()
            if candidate.exists() and candidate.is_file():
                source_path = candidate
            else:
                markdown = source
        except OSError:
            markdown = source
    else:
        raise TypeError("版本草稿必须是 Markdown、文件路径、字典或 VersionDraft")

    if source_path is not None:
        raw = source_path.read_text(encoding="utf-8")
        if source_path.suffix.casefold() == ".json":
            try:
                decoded = json.loads(raw)
            except json.JSONDecodeError as error:
                raise ValueError(f"无法解析草稿 JSON：{source_path}") from error
            if not isinstance(decoded, Mapping):
                raise ValueError("草稿 JSON 须为对象")
            payload = decoded
        else:
            markdown = raw
            if version is None:
                version_match = _VERSION_PATTERN.search(source_path.stem)
                if version_match:
                    version = version_match.group("version")
            if release_date is None:
                release_date = _extract_date(source_path.stem)

    if payload is not None:
        version = version or str(payload.get("version") or payload.get("tag") or payload.get("to_ref") or "")
        release_date = release_date or str(payload.get("release_date") or payload.get("date") or "")
        raw_sections = next(
            (
                payload.get(name)
                for name in ("sections", "changes", "categories")
                if isinstance(payload.get(name), Mapping)
            ),
            None,
        )
        if isinstance(raw_sections, Mapping):
            sections = _normalise_sections(raw_sections)
        else:
            direct_sections = {
                key: value
                for key, value in payload.items()
                if _category(key) is not None
            }
            if direct_sections:
                sections = _normalise_sections(direct_sections)
            else:
                markdown = str(payload.get("markdown") or payload.get("body") or payload.get("notes") or "")
                sections = _parse_markdown_sections(markdown)
        if not version:
            version = _extract_version(str(payload.get("markdown") or payload.get("body") or ""))
        if not release_date:
            release_date = _extract_date(str(payload.get("markdown") or payload.get("body") or ""))
    else:
        assert markdown is not None
        version = version or _extract_version(markdown)
        release_date = release_date or _extract_date(markdown)
        sections = _parse_markdown_sections(markdown)

    if not version:
        raise ValueError("版本草稿缺少版本号，请使用 version 参数补充")
    if not release_date:
        raise ValueError("版本草稿缺少发布日期，请使用 release_date 参数补充")
    cleaned_version = _clean_version(version)
    cleaned_date = _clean_date(release_date)
    if not sections:
        raise ValueError(f"版本 {cleaned_version} 没有可导出的新增、修复或变更条目")
    return VersionDraft(cleaned_version, cleaned_date, sections)


def load_drafts(path: str | Path) -> list[VersionDraft]:
    """从一个 Markdown/JSON 文件或目录加载版本草稿。"""

    root = Path(path).expanduser()
    if root.is_file():
        return [parse_draft(root)]
    if not root.is_dir():
        raise FileNotFoundError(f"找不到版本草稿路径：{root}")
    files = sorted(
        candidate
        for pattern in ("*.md", "*.markdown", "*.json")
        for candidate in root.rglob(pattern)
        if candidate.name.casefold() not in {"changelog.md", "readme.md"}
    )
    if not files:
        raise ValueError(f"目录中没有找到 Markdown 或 JSON 版本草稿：{root}")
    return [parse_draft(candidate) for candidate in files]


def _version_sort_key(draft: VersionDraft) -> tuple[int, tuple[int, ...], str, str]:
    if draft.version.casefold() == "unreleased":
        return (1, (), "", "")
    parts = tuple(int(part) for part in re.match(r"\d+(?:\.\d+)*", draft.version).group(0).split("."))
    return (0, parts, draft.release_date, draft.version.casefold())


def render_changelog(
    drafts: Iterable[VersionDraft | Mapping[str, Any] | str | Path],
    *,
    title: str = "Changelog",
) -> str:
    """按版本和日期倒序渲染标准 CHANGELOG Markdown。"""

    parsed = [draft if isinstance(draft, VersionDraft) else parse_draft(draft) for draft in drafts]
    if not parsed:
        raise ValueError("至少需要一个版本草稿")
    parsed.sort(key=_version_sort_key, reverse=True)
    lines = [f"# {title.strip() or 'Changelog'}", "", "所有重要变更均记录在此文件中。", ""]
    for draft in parsed:
        lines.extend((f"## [{draft.version}] - {draft.release_date}", ""))
        for category in CATEGORY_ORDER:
            items = draft.sections.get(category, ())
            if not items:
                continue
            lines.extend((f"### {category}", ""))
            lines.extend(f"- {item}" for item in items)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def convert_drafts(
    sources: str | Path | Mapping[str, Any] | VersionDraft | Iterable[str | Path | Mapping[str, Any] | VersionDraft],
    *,
    title: str = "Changelog",
) -> str:
    """将一个文件、目录或多个草稿转换为 CHANGELOG 文本。"""

    # CLI 参数始终是路径列表，因此列表中的目录也需要展开。保留单个
    # 路径、字典和 VersionDraft 的调用方式，方便其他入口直接复用。
    if isinstance(sources, (str, Path, Mapping, VersionDraft)):
        source_items = [sources]
    else:
        source_items = list(sources)

    drafts: list[VersionDraft] = []
    for source in source_items:
        if isinstance(source, (str, Path)):
            try:
                is_directory = Path(source).expanduser().is_dir()
            except OSError:
                is_directory = False
            if is_directory:
                drafts.extend(load_drafts(source))
                continue
        drafts.append(parse_draft(source))
    return render_changelog(drafts, title=title)


def write_changelog(path: str | Path, markdown: str) -> Path:
    """写入 CHANGELOG 文件并返回绝对路径。"""

    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(markdown.rstrip() + "\n", encoding="utf-8")
    return target

