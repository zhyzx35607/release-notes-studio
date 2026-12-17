"""保存和应用 Release Notes 模板。"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Formatter
from typing import Any


DEFAULT_CATEGORY_ORDER = ("新增功能", "修复", "性能优化", "维护", "其他变更")
_TITLE_FIELDS = frozenset({"project", "version", "date"})
_CATEGORY_ALIASES = {
    "added": "新增功能",
    "add": "新增功能",
    "feature": "新增功能",
    "features": "新增功能",
    "new": "新增功能",
    "新增": "新增功能",
    "新功能": "新增功能",
    "新增功能": "新增功能",
    "fixed": "修复",
    "fix": "修复",
    "bugfix": "修复",
    "bug fixes": "修复",
    "bug fix": "修复",
    "问题修复": "修复",
    "修复": "修复",
    "修复与体验优化": "修复",
    "changed": "其他变更",
    "change": "其他变更",
    "changes": "其他变更",
    "other": "其他变更",
    "other changes": "其他变更",
    "变化": "其他变更",
    "变化内容": "其他变更",
    "变更": "其他变更",
    "变更内容": "其他变更",
    "其他变更": "其他变更",
}
_ATX_HEADING = re.compile(r"^ {0,3}(?P<marks>#{1,6})[ \t]+(?P<title>.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})")


def _validate_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("模板名称不能为空")
    cleaned = name.strip()
    if cleaned in {".", ".."} or "/" in cleaned or "\\" in cleaned:
        raise ValueError("模板名称不能包含路径分隔符，也不能是 . 或 ..")
    return cleaned


def _template_directory(repo_path: str | Path) -> Path:
    return Path(repo_path).expanduser() / ".release-notes-studio" / "templates"


def _validate_title_format(title_format: Any) -> str:
    if not isinstance(title_format, str) or not title_format.strip():
        raise ValueError("模板标题格式不能为空")
    formatter = Formatter()
    try:
        parsed = tuple(formatter.parse(title_format))
    except ValueError as error:
        raise ValueError(f"模板标题格式无效：{error}") from error
    fields: set[str] = set()

    def collect_fields(format_parts: Sequence[tuple[str, str | None, str | None, str | None]]) -> None:
        for _, field_name, format_spec, _ in format_parts:
            if field_name is not None:
                fields.add(field_name)
            if format_spec and "{" in format_spec:
                collect_fields(tuple(formatter.parse(format_spec)))

    try:
        collect_fields(parsed)
    except ValueError as error:
        raise ValueError(f"模板标题格式无效：{error}") from error
    unknown = sorted(field_name for field_name in fields if field_name not in _TITLE_FIELDS)
    if unknown:
        raise ValueError(
            "模板标题格式包含未知字段："
            + "、".join(f"{{{field_name}}}" for field_name in unknown)
            + "；可用字段为 {project}、{version}、{date}"
        )
    return title_format


def _normalise_category_name(value: str) -> str:
    normalized = value.strip().casefold()
    normalized = normalized.strip(" \t#：:()（）[]【】")
    normalized = re.sub(r"\s+", " ", normalized)
    return _CATEGORY_ALIASES.get(normalized, normalized)


def _validate_category_order(category_order: Any) -> list[str]:
    if not isinstance(category_order, Sequence) or isinstance(category_order, (str, bytes)):
        raise ValueError("模板类别顺序必须是字符串数组")
    result: list[str] = []
    keys: set[str] = set()
    for category in category_order:
        if not isinstance(category, str) or not category.strip():
            raise ValueError("模板类别顺序中的每项都必须是非空字符串")
        key = _normalise_category_name(category)
        if key in keys:
            raise ValueError(f"模板类别顺序中不能重复类别“{category.strip()}”")
        keys.add(key)
        result.append(category.strip())
    return result


def _validated_template(
    document: Any, expected_name: str | None = None, require_name: bool = True
) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ValueError("模板内容必须是 JSON 对象")
    name = _validate_name(document.get("name")) if require_name or "name" in document else None
    if expected_name is not None and name != expected_name:
        raise ValueError(f"模板文件“{expected_name}”中的名称不匹配")
    validated = {
        "title_format": _validate_title_format(document.get("title_format")),
        "category_order": _validate_category_order(document.get("category_order")),
    }
    if name is not None:
        validated = {"name": name, **validated}
    return validated


def save_template(
    repo_path: str | Path,
    name: str,
    title_format: str,
    category_order: Sequence[str] = DEFAULT_CATEGORY_ORDER,
) -> dict[str, Any]:
    """校验并原子保存一个模板，返回其规范化表示。"""
    template = _validated_template(
        {"name": name, "title_format": title_format, "category_order": category_order}
    )
    target = _template_directory(repo_path) / f"{template['name']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(template, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(payload)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, target)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return template


def load_template(repo_path: str | Path, name: str) -> dict[str, Any]:
    """读取并校验指定模板。"""
    cleaned_name = _validate_name(name)
    path = _template_directory(repo_path) / f"{cleaned_name}.json"
    try:
        document = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError as error:
        raise ValueError(f"找不到模板“{cleaned_name}”") from error
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"模板“{cleaned_name}”不是有效的 UTF-8 JSON") from error
    return _validated_template(document, expected_name=cleaned_name)


def list_templates(repo_path: str | Path) -> list[dict[str, Any]]:
    """按名称顺序列出仓库中保存的模板。"""
    directory = _template_directory(repo_path)
    if not directory.exists():
        return []
    templates = []
    for path in sorted(directory.glob("*.json"), key=lambda item: item.name.casefold()):
        templates.append(load_template(repo_path, path.stem))
    return templates


def _markdown_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    headings: list[tuple[int, int, str]] = []
    fence_character = ""
    fence_length = 0
    for index, line in enumerate(lines):
        fence = _FENCE.match(line.rstrip("\r\n"))
        if fence:
            marker = fence.group("fence")
            if not fence_character:
                fence_character = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_character and len(marker) >= fence_length:
                fence_character = ""
                fence_length = 0
            continue
        if fence_character:
            continue
        heading = _ATX_HEADING.match(line.rstrip("\r\n"))
        if heading:
            title = heading.group("title").strip()
            headings.append((index, len(heading.group("marks")), title))
    return headings


def _reorder_category_sections(body: str, category_order: list[str]) -> str:
    lines = body.splitlines(keepends=True)
    if not lines:
        return body

    order_keys = [_normalise_category_name(category) for category in category_order]
    headings = _markdown_headings(lines)
    recognized: list[tuple[int, int, str]] = []
    for line_index, level, title in headings:
        key = _normalise_category_name(title)
        if key in order_keys or key in _CATEGORY_ALIASES.values():
            recognized.append((line_index, level, key))
    if len(recognized) < 2:
        return body

    category_level = min(level for _, level, _ in recognized)
    sections = [item for item in recognized if item[1] == category_level]
    if len(sections) < 2:
        return body

    heading_levels = [(line_index, level) for line_index, level, _ in headings]
    spans: list[tuple[int, int, str]] = []
    for line_index, level, category in sections:
        end = len(lines)
        for candidate_index, candidate_level in heading_levels:
            if candidate_index > line_index and candidate_level <= category_level:
                end = candidate_index
                break
        spans.append((line_index, end, category))

    ranks = {key: index for index, key in enumerate(order_keys)}
    rank_fallback = len(ranks)
    ordered_blocks = [lines[start:end] for start, end, _ in spans]
    ordered_blocks = [
        block
        for _, block in sorted(
            zip(spans, ordered_blocks),
            key=lambda item: (ranks.get(item[0][2], rank_fallback), item[0][0]),
        )
    ]

    result: list[str] = []
    cursor = 0
    for (start, end, _), block in zip(spans, ordered_blocks):
        result.extend(lines[cursor:start])
        result.extend(block)
        cursor = end
    result.extend(lines[cursor:])
    return "".join(result)


def apply_template(
    draft: Mapping[str, Any],
    template: Mapping[str, Any],
    use_template_title: bool = True,
) -> dict[str, Any]:
    """将标题格式和类别顺序应用到草稿副本，不丢弃任何其他字段。"""
    if not isinstance(draft, Mapping):
        raise ValueError("Release 草稿必须是对象")
    if not isinstance(template, Mapping):
        raise ValueError("模板必须是对象")
    validated = _validated_template(dict(template), require_name=False)
    result = dict(draft)

    if use_template_title:
        values = {field: str(draft.get(field) or "") for field in _TITLE_FIELDS}
        try:
            result["title"] = validated["title_format"].format_map(values)
        except (KeyError, ValueError, IndexError, TypeError) as error:
            raise ValueError(f"无法使用模板标题格式生成标题：{error}") from error

    body = result.get("body")
    if isinstance(body, str):
        result["body"] = _reorder_category_sections(body, validated["category_order"])
    return result
