"""从现有 Git 版本说明整理可直接发布的 Release 草稿。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Sequence

from ..core import classify_commits, collect_commits, render_markdown as render_change_markdown
from ..file_change_markdown import render_file_change_summary_markdown
from ..prerelease_labels import format_prerelease_version
from ..reference_links import render_reference_links
from ..upgrade_guide import (
    generate_upgrade_guide,
    normalize_manual_guide,
    render_manual_guide,
)


def _validate_draft_document(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ValueError("草稿内容必须是 JSON 对象")
    schema_version = document.get("schema_version")
    if type(schema_version) is not int or schema_version != 1:
        raise ValueError("草稿 schema_version 必须是整数 1")
    for field_name in ("from_ref", "to_ref"):
        if not isinstance(document.get(field_name), str):
            raise ValueError(f"草稿 {field_name} 必须是字符串")
    if document.get("audience") not in ("user", "developer"):
        raise ValueError("草稿 audience 必须是 user 或 developer")
    for field_name in ("markdowns", "generated_markdowns"):
        markdowns = document.get(field_name)
        if not isinstance(markdowns, dict):
            raise ValueError(f"草稿 {field_name} 必须是 JSON 对象")
        for audience in ("user", "developer"):
            if not isinstance(markdowns.get(audience), str):
                raise ValueError(f"草稿 {field_name}.{audience} 必须是字符串")
    fields = document.get("fields", {})
    if not isinstance(fields, dict) or any(
        not isinstance(field_name, str) or not isinstance(value, str)
        for field_name, value in fields.items()
    ):
        raise ValueError("草稿 fields 必须是字符串键值组成的 JSON 对象")
    return document


def save_draft(path: str | Path, document: dict[str, Any]) -> None:
    """校验草稿文档并原子保存为 UTF-8 JSON，不改动 Markdown 内容。"""
    validated = _validate_draft_document(document)
    try:
        payload = (json.dumps(validated, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("草稿内容无法编码为有效的 UTF-8 JSON") from error

    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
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


def load_draft(path: str | Path) -> dict[str, Any]:
    """读取并校验草稿 JSON，保留原始 Markdown 和可选字段。"""
    try:
        document = json.loads(Path(path).expanduser().read_bytes().decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise ValueError("草稿文件不是有效的 UTF-8 JSON") from error
    return _validate_draft_document(document)


_RELEASE_VERSION_LINE = re.compile(r"^[ \t]*\*\*版本标签[：:]\*\*[ \t]*(.*?)[ \t]*$", re.MULTILINE)
_MARKDOWN_TITLE_LINE = re.compile(r"^ {0,3}#[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


def _release_document_nodes(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a JSON document and any supported nested ``draft`` objects."""
    nodes = [document]
    while isinstance(nodes[-1].get("draft"), dict):
        nodes.append(nodes[-1]["draft"])
    return nodes


def _release_version_identity(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    version = value.strip()
    while version.startswith("refs/tags/"):
        version = version.removeprefix("refs/tags/")
    if len(version) > 1 and version[0] in "vV" and version[1].isdigit():
        version = version[1:]
    return version or None


def _release_document_version(nodes: Sequence[dict[str, Any]]) -> str | None:
    # The generated release version can include a prerelease suffix while
    # to_ref still names the base Git tag, so prefer release_data.version.
    for node in reversed(nodes):
        release_data = node.get("release_data")
        if isinstance(release_data, dict):
            version = release_data.get("version")
            if isinstance(version, str) and version.strip():
                return version.strip()
    for key in ("version", "tag", "tag_name", "to_ref"):
        for node in reversed(nodes):
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _release_document_title(nodes: Sequence[dict[str, Any]]) -> str | None:
    for node in reversed(nodes):
        title = node.get("title")
        if isinstance(title, str) and title.strip():
            return title.strip()
        fields = node.get("fields")
        if isinstance(fields, dict):
            title = fields.get("title")
            if isinstance(title, str) and title.strip():
                return title.strip()
        release_data = node.get("release_data")
        if isinstance(release_data, dict):
            title = release_data.get("title")
            if isinstance(title, str) and title.strip():
                return title.strip()
    return None


def _release_markdown(document: dict[str, Any], audience: str | None) -> str | None:
    nodes = _release_document_nodes(document)
    selected_audience = audience
    if selected_audience is None:
        selected_audience = next(
            (
                node["audience"]
                for node in reversed(nodes)
                if node.get("audience") in ("user", "developer")
            ),
            "user",
        )

    # Saved Release drafts keep edited text in markdowns. Their generated
    # baselines are intentionally not used for exports.
    for node in reversed(nodes):
        markdowns = node.get("markdowns")
        if isinstance(markdowns, dict) and isinstance(markdowns.get(selected_audience), str):
            return markdowns[selected_audience]
    for node in reversed(nodes):
        for key in ("markdown", "body", "notes"):
            markdown = node.get(key)
            if isinstance(markdown, str):
                return markdown
    return None


def _markdown_release_body(path: Path) -> dict[str, Any]:
    try:
        markdown = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"Markdown 文件不是有效的 UTF-8：{path}") from error
    version_match = _RELEASE_VERSION_LINE.search(markdown)
    version = version_match.group(1).strip() if version_match else path.stem
    title_match = _MARKDOWN_TITLE_LINE.search(markdown)
    title = title_match.group(1).strip() if title_match else ""
    return {
        "source": path.resolve(),
        "tag": version.removeprefix("refs/tags/"),
        "title": title,
        "body": markdown,
        "_version": version,
    }


def _json_release_body(path: Path, audience: str | None) -> dict[str, Any] | None:
    try:
        document = json.loads(path.read_bytes().decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise ValueError(f"JSON 文件不是有效的 UTF-8 JSON：{path}") from error
    if not isinstance(document, dict):
        return None

    nodes = _release_document_nodes(document)
    version = _release_document_version(nodes)
    markdown = _release_markdown(document, audience)
    if version is None or markdown is None:
        return None
    title = _release_document_title(nodes)
    if title is None:
        title_match = _MARKDOWN_TITLE_LINE.search(markdown)
        title = title_match.group(1).strip() if title_match else ""
    return {
        "source": path.resolve(),
        "tag": version.removeprefix("refs/tags/"),
        "title": title,
        "body": markdown,
        "_version": version,
    }


def load_release_body(
    source: str | Path,
    version: str,
    audience: str | None = None,
) -> dict[str, Any]:
    """Load the exact saved Markdown body for a versioned Release document.

    JSON Release drafts use their edited ``markdowns`` variants. A Markdown
    source is returned byte-for-byte after UTF-8 decoding, including line
    endings and trailing whitespace.
    """
    if audience not in (None, "user", "developer"):
        raise ValueError("受众必须是 user 或 developer")
    requested_version = _release_version_identity(version)
    if requested_version is None:
        raise ValueError("版本号不能为空")

    source_path = Path(source).expanduser()
    if source_path.is_dir():
        candidate_paths = sorted(
            path
            for path in source_path.rglob("*")
            if path.is_file() and path.suffix.casefold() in {".json", ".md", ".markdown"}
        )
    else:
        candidate_paths = [source_path]

    matches = []
    for path in candidate_paths:
        suffix = path.suffix.casefold()
        try:
            if suffix == ".json":
                candidate = _json_release_body(path, audience)
            elif suffix in {".md", ".markdown"}:
                candidate = _markdown_release_body(path)
            else:
                candidate = None
        except (ValueError, RecursionError):
            if source_path.is_dir():
                continue
            raise
        if candidate is None:
            continue
        candidate_version = _release_version_identity(candidate.pop("_version"))
        if candidate_version == requested_version:
            matches.append(candidate)

    if not matches:
        raise ValueError(f"未找到版本“{version}”的已保存发布草稿")
    if len(matches) > 1:
        paths = "、".join(str(match["source"]) for match in matches)
        raise ValueError(f"版本“{version}”匹配到多个已保存发布草稿：{paths}")
    return matches[0]


def _resolve_commit(repo_path: Path, ref: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_path), "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise ValueError(f"无法在仓库中解析版本“{ref}”：{result.stderr.strip() or 'Git 命令执行失败'}")
    return result.stdout.strip()


def _display_ref(ref: str) -> str:
    return ref.removeprefix("refs/tags/").removeprefix("refs/heads/")


def _display_subject(subject: str) -> str:
    match = re.match(
        r"^(?:feat|feature|fix|bugfix|hotfix|perf|refactor|docs|chore|test|build|ci|style)(?:\([^)]*\))?!?:\s*",
        subject,
        re.IGNORECASE,
    )
    return subject[match.end() :].strip() if match else subject.strip()


def generate_release_draft(
    repo_path: str | Path,
    from_ref: str,
    to_ref: str,
    project_name: str | None = None,
    release_date: str | None = None,
    title: str | None = None,
    summary: str | None = None,
    body: str | None = None,
    installation: str | None = None,
    download_url: str | None = None,
    docs_url: str | None = None,
    acknowledgements: str | None = None,
    selected_commits: Sequence[dict[str, Any]] | None = None,
    upgrade_guide: dict[str, Any] | None = None,
    prerelease_stage: str | None = None,
    prerelease_number: int = 1,
) -> dict[str, Any]:
    """基于两个真实 Git 版本生成包含正文与升级提示的发布草稿。"""
    path = Path(repo_path).expanduser().resolve()
    from_commit = _resolve_commit(path, from_ref)
    to_commit = _resolve_commit(path, to_ref)
    if from_commit == to_commit:
        raise ValueError("起始版本和目标版本指向同一个提交，无法生成 Release 草稿")

    range_commits = classify_commits(collect_commits(path, from_commit, to_commit))
    if not range_commits:
        raise ValueError(f"Git 提交范围“{_display_ref(from_ref)}..{_display_ref(to_ref)}”内没有提交，无法生成 Release 草稿")

    project = project_name.strip() if project_name and project_name.strip() else path.name
    target_ref = _display_ref(to_ref)
    version = format_prerelease_version(target_ref, prerelease_stage, prerelease_number)
    commits = (
        list(selected_commits)
        if selected_commits is not None
        else range_commits
    )
    guide = generate_upgrade_guide(
        path,
        from_commit,
        to_commit,
        project_name=project,
        selected_commits=commits if selected_commits is not None else None,
    )

    generated_notes = render_change_markdown(
        f"{project} {version}",
        commits,
        include_file_change_summary=False,
    )
    generated_notes = generated_notes.split("\n", 2)[2] if "\n" in generated_notes else ""
    # Release 正文自身已有“变更内容”二级标题，分类标题降一级以保持 Markdown 层级。
    generated_notes = re.sub(r"(?m)^## (?=\S)", "### ", generated_notes)
    final_summary = (summary or "").strip()
    if not final_summary:
        notable = [_display_subject(str(item.get("subject", ""))) for item in commits]
        notable = [item for item in notable if item]
        if notable:
            lead = "、".join(notable[:2])
            final_summary = f"本次版本包含 {len(commits)} 项变更，重点包括：{lead}。"
        elif selected_commits is not None:
            final_summary = "本次发布草稿未纳入变更提交。"
        else:
            final_summary = f"{project} 从 {_display_ref(from_ref)} 更新至 {version}。"

    final_title = (title or "").strip() or f"{project} {version} 发布说明"
    sections = guide["sections"]
    return {
        "project": project,
        "from_ref": _display_ref(from_ref),
        "to_ref": target_ref,
        "version": version,
        "title": final_title,
        "date": (release_date or "").strip() or date.today().isoformat(),
        "summary": final_summary,
        "sections": sections,
        "release_items": [dict(commit) for commit in commits],
        "installation": (installation or "").strip(),
        "body": body.strip() if body and body.strip() else generated_notes.rstrip(),
        "download_url": (download_url or "").strip(),
        "docs_url": (docs_url or "").strip(),
        "acknowledgements": (acknowledgements or "").strip(),
        "upgrade_guide": normalize_manual_guide(upgrade_guide),
    }


def render_github_release_markdown(
    version_title: str,
    changes: str | None = None,
    upgrade_hint: str | None = None,
) -> str:
    """Render the concise Markdown body for a GitHub Release page."""
    if not isinstance(version_title, str) or not version_title.strip():
        raise ValueError("Release 版本标题不能为空。")
    if changes is not None and not isinstance(changes, str):
        raise ValueError("Release 变更内容必须是 Markdown 文本。")
    if upgrade_hint is not None and not isinstance(upgrade_hint, str):
        raise ValueError("Release 升级提示必须是 Markdown 文本。")

    change_text = changes.strip() if changes else ""
    upgrade_text = upgrade_hint.strip() if upgrade_hint else ""
    lines = [
        f"# {version_title.strip()}",
        "",
        "## 变更内容",
        "",
        change_text or "- 此版本范围内没有变更。",
        "",
        "## 升级提示",
        "",
        upgrade_text or "- 暂无特别升级提示。",
    ]
    return "\n".join(lines) + "\n"


def _breaking_change_summaries(draft: dict[str, Any]) -> list[str]:
    sections = draft.get("sections")
    if not isinstance(sections, dict):
        return []
    notes = sections.get("升级注意事项", ())
    if isinstance(notes, str):
        notes = (notes,)
    if not isinstance(notes, Sequence):
        return []

    prefix = "检测到不兼容变更："
    suffix = "。请维护者确认影响并补充经验证的迁移步骤。"
    summaries = []
    for note in notes:
        if not isinstance(note, str) or not note.startswith(prefix):
            continue
        summary = note.removeprefix(prefix)
        if summary.endswith(suffix):
            summary = summary[: -len(suffix)]
        summary = summary.strip().rstrip("。")
        if summary:
            summaries.append(summary)
    return summaries


def _release_items(draft: dict[str, Any]) -> list[dict[str, Any]]:
    items = draft.get("release_items")
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        return []
    return [item for item in items if isinstance(item, dict)]


def _reverted_release_item_hashes(items: Sequence[dict[str, Any]]) -> set[str]:
    """Return hashes of changes explicitly reverted within the selected items."""
    reverted_targets = [
        str(revert.get("target_hash", "")).strip().lower()
        for item in items
        if isinstance((revert := item.get("revert")), dict)
        and revert.get("status") == "exact_in_range"
        and revert.get("target_in_range") is True
        and str(revert.get("target_hash", "")).strip()
    ]
    if not reverted_targets:
        return set()

    item_hashes = [str(item.get("hash", "")).strip().lower() for item in items]
    reverted_hashes = set()
    for target_hash in reverted_targets:
        matches = {
            item_hash
            for item_hash in item_hashes
            if item_hash
            and (item_hash == target_hash or item_hash.startswith(target_hash) or target_hash.startswith(item_hash))
        }
        if len(matches) == 1:
            reverted_hashes.update(matches)
    return reverted_hashes


def _active_release_items(draft: dict[str, Any]) -> list[dict[str, Any]]:
    items = _release_items(draft)
    reverted_hashes = _reverted_release_item_hashes(items)
    return [
        item
        for item in items
        if str(item.get("hash", "")).strip().lower() not in reverted_hashes
    ]


def _release_item_title(item: dict[str, Any]) -> str:
    title = str(item.get("title") or item.get("subject") or "").strip()
    return _display_subject(title) if title else "（无提交说明）"


def render_markdown(draft: dict[str, Any]) -> str:
    """渲染完整 Release Markdown，未填写的链接保留醒目的编辑占位。"""
    lines = [
        f"# {draft['title']}",
        "",
    ]
    version = str(draft.get("version") or draft.get("to_ref") or "").strip()
    if version:
        lines.extend((f"**版本标签：** {version}", ""))
    lines.extend((
        f"**发布日期：** {draft['date']}",
        "",
        str(draft["summary"]).strip(),
        "",
        "## 安装与升级提示",
        "",
    ))
    installation = str(draft.get("installation", "")).strip()
    if installation:
        lines.extend(installation.splitlines())
    else:
        lines.append("- 发布前请在预发布环境完成关键流程验证。")

    lines.extend(("", "## 变更内容", ""))
    body = str(draft.get("body", "")).strip()
    lines.append(body or "（此版本范围内没有已选变更。）")

    active_items = _active_release_items(draft)
    release_items_value = draft.get("release_items")
    has_release_items = isinstance(release_items_value, Sequence) and not isinstance(
        release_items_value,
        (str, bytes),
    )
    if has_release_items and not re.search(
        r"(?m)^#{2,3} 文件变更概览(?:\s|$)",
        body,
    ):
        file_change_markdown = render_file_change_summary_markdown(active_items)
        if file_change_markdown:
            lines.extend(("", *file_change_markdown.rstrip().splitlines()))

    breaking_changes = _breaking_change_summaries(draft)
    marked_items = [item for item in active_items if item.get("breaking_change") is True]
    explicit_summaries = [_release_item_title(item) for item in marked_items]
    existing_summaries = {summary.casefold().rstrip("。") for summary in breaking_changes}
    for summary in explicit_summaries:
        normalized = summary.casefold().rstrip("。")
        if normalized not in existing_summaries:
            breaking_changes.append(summary)
            existing_summaries.add(normalized)

    item_migrations = []
    for item in active_items:
        migration_steps = item.get("migration_steps")
        if not isinstance(migration_steps, str):
            continue
        steps = [line.strip() for line in migration_steps.splitlines() if line.strip()]
        if steps:
            item_migrations.append((_release_item_title(item), steps))

    manual_guide = normalize_manual_guide(draft.get("upgrade_guide"))
    migration_steps = manual_guide["steps"]
    if breaking_changes or migration_steps or item_migrations:
        lines.extend(("", "## ⚠️ 破坏性变更与迁移步骤", ""))
        if breaking_changes:
            lines.extend(("### 破坏性变更", ""))
            lines.extend(f"- {item}" for item in breaking_changes)
            for item in marked_items:
                rendered_references = render_reference_links(item.get("references"))
                if rendered_references:
                    lines.extend(
                        f"  {line}"
                        for line in rendered_references.splitlines()
                        if line.startswith("- ")
                    )
            lines.append("")
        if migration_steps or item_migrations:
            lines.extend(("### 迁移步骤", ""))
            for index, step in enumerate(migration_steps, start=1):
                title = step["title"] or f"第 {index} 步"
                lines.append(f"{index}. **{title}**")
                if step["description"]:
                    lines.append(f"   {step['description']}")
            for title, steps in item_migrations:
                if migration_steps or len(item_migrations) > 1:
                    lines.extend((f"**{title}**", ""))
                lines.extend(f"{index}. {step}" for index, step in enumerate(steps, start=1))
                lines.append("")
        elif breaking_changes:
            lines.extend(("### 迁移步骤", "", "- 尚未填写经维护者确认的迁移步骤。"))

    download = str(draft.get("download_url", "")).strip()
    docs = str(draft.get("docs_url", "")).strip()
    lines.extend(("", "## 下载与文档", ""))
    lines.append(f"- 下载地址：{f'[下载版本]({download})' if download else '待填写'}")
    lines.append(f"- 文档地址：{f'[查看文档]({docs})' if docs else '待填写'}")

    acknowledgements = str(draft.get("acknowledgements", "")).strip()
    if acknowledgements:
        lines.extend(("", "## 致谢", "", acknowledgements))
    manual_guide = render_manual_guide(manual_guide)
    if manual_guide:
        lines.extend(("", manual_guide.rstrip()))
    return "\n".join(lines).rstrip() + "\n"
