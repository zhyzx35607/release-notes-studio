from __future__ import annotations

import re
from typing import Any

from ..changelog_export.core import _parse_markdown_sections


_TITLE_PATTERN = re.compile(r"^ {0,3}#[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


def build_release_bundle(
    document: dict[str, Any], audience: str | None = None
) -> tuple[str, dict[str, Any]]:
    selected_audience = audience or document.get("audience", "user")
    if selected_audience not in ("user", "developer"):
        raise ValueError("受众必须是 user 或 developer")

    markdown = document.get("markdowns", {}).get(selected_audience, "")
    if not isinstance(markdown, str) or not markdown.strip():
        raise ValueError("所选受众的 Markdown 内容不能为空")

    title_match = _TITLE_PATTERN.search(markdown)
    fields = document.get("fields", {})
    release_data = document.get("release_data", {})
    if not isinstance(release_data, dict):
        release_data = {}
    title = (
        title_match.group(1).strip()
        if title_match
        else document.get("title") or fields.get("title", "") or release_data.get("title", "")
    )
    version = document.get("version") or release_data.get("version") or document.get("to_ref", "")
    metadata = {
        "schema_version": document.get("schema_version", 1),
        "title": title,
        "version": version,
        "from_ref": document.get("from_ref", ""),
        "to_ref": document.get("to_ref", ""),
        "audience": selected_audience,
        "sections": {
            name: list(items) for name, items in _parse_markdown_sections(markdown).items()
        },
    }
    return markdown, metadata
