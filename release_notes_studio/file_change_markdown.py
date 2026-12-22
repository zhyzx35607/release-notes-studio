"""Markdown rendering for file-change overview data."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any


_FILE_CHANGE_HEADING = "## 文件变更概览"


def _markdown_code_span(value: str) -> str:
    """Render a path as an inline code span without breaking on backticks."""
    longest_run = max((len(match.group(0)) for match in re.finditer(r"`+", value)), default=0)
    delimiter = "`" * (longest_run + 1)
    content = value
    if content.startswith(("`", " ")) or content.endswith(("`", " ")):
        content = f" {content} "
    return f"{delimiter}{content}{delimiter}"


def _escape_markdown_text(value: str) -> str:
    value = " ".join(value.splitlines())
    return re.sub(r"([\\`*_{}\[\]<>()#+.!|~-])", r"\\\1", value)


def _has_file_change_data(commits: Sequence[Mapping[str, Any]]) -> bool:
    if not commits:
        return True

    for commit in commits:
        if "file_changes" in commit:
            return True
        files = commit.get("files")
        if (
            isinstance(files, Sequence)
            and not isinstance(files, (str, bytes))
            and any(isinstance(path, str) and path for path in files)
        ):
            return True
    return False


def render_file_change_summary_markdown(
    commits: Sequence[Mapping[str, Any]],
    selected_paths: Sequence[str] | str | None = None,
) -> str:
    """Render the shared file-change groups as a Markdown section.

    Commits from older saved drafts can still provide the legacy ``files``
    field. If a nonempty legacy document has no file data at all, no section
    is added so its existing Markdown remains unchanged.
    """
    if not _has_file_change_data(commits):
        return ""

    # Import at call time so core.py can reuse this renderer without an
    # import cycle while defining the shared file-change data helper.
    from .core import file_change_summary

    groups = file_change_summary(commits, selected_paths)
    lines = [_FILE_CHANGE_HEADING, ""]
    populated_groups = [group for group in groups if int(group.get("count", 0)) > 0]
    if not populated_groups:
        lines.extend(("（此版本范围内没有文件变更。）", ""))
        return "\n".join(lines).rstrip() + "\n"

    for group in populated_groups:
        category = str(group.get("category") or "变更")
        count = int(group.get("count", 0))
        lines.extend((f"### {category}（{count}）", ""))
        changes = group.get("changes", ())
        if not isinstance(changes, Sequence) or isinstance(changes, (str, bytes)):
            continue
        for change in changes:
            if not isinstance(change, Mapping):
                continue
            path = str(change.get("path") or "")
            if not path:
                continue
            old_path = change.get("old_path")
            if isinstance(old_path, str) and old_path:
                rendered_path = f"{_markdown_code_span(old_path)} → {_markdown_code_span(path)}"
            else:
                rendered_path = _markdown_code_span(path)

            subject = str(change.get("subject") or "").strip()
            subject_text = f" — {_escape_markdown_text(subject)}" if subject else ""
            short_hash = str(change.get("short_hash") or "").strip()
            if not short_hash:
                source_hash = str(change.get("hash") or "").strip()
                short_hash = source_hash[:7]
            commit_url = str(change.get("commit_url") or "").strip()
            if short_hash and commit_url:
                source_reference = f"[{_escape_markdown_text(short_hash)}](<{commit_url}>)"
            elif short_hash:
                source_reference = f"`{_markdown_code_span(short_hash)[1:-1]}`"
            else:
                source_reference = ""
            provenance = f" ({source_reference})" if source_reference else ""
            lines.append(f"- {rendered_path}{subject_text}{provenance}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
