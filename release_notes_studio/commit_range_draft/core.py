"""按真实 Git 提交范围生成和渲染发布说明草稿。"""

from __future__ import annotations

import re
import subprocess
from hashlib import sha256
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..core import classify_commits, collect_commits


_CATEGORIES = ("新增功能", "修复", "其他变更")
_CONVENTIONAL_PREFIX = re.compile(
    r"^(?:feat(?:ure)?|fix|bugfix|hotfix|docs?|chore|refactor|perf|style|test|build|ci)"
    r"(?:\([^)]+\))?!?\s*[:：]\s*",
    re.IGNORECASE,
)
_INTERNAL_PREFIX = re.compile(r"^(?:docs?|chore|refactor|test|build|ci|style)(?:\([^)]+\))?!?\s*[:：]", re.IGNORECASE)
_FULL_COMMIT_HASH = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$", re.IGNORECASE)
_REVERT_SUBJECT = re.compile(r"^revert(?:\s|:|$)", re.IGNORECASE)
_REVERT_LINE = re.compile(
    r"(?m)^This reverts commit ((?:[0-9a-f]{40}|[0-9a-f]{64}))\.\r?$",
    re.IGNORECASE,
)
_REVERT_INDICATOR = re.compile(r"(?im)^This reverts commit\b")
_RESELECT_RANGE_ERROR = "提交历史已变化，请重新选择版本范围。"


def resolve_commit_hash(repo: str | Path, ref: str) -> str:
    """将 Git 引用解析为完整提交哈希。"""
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("请指定有效的 Git 标签或提交。")

    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        cwd=Path(repo).expanduser().resolve(),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode:
        raise ValueError(f"无法在仓库中解析版本“{ref}”，请检查标签或提交是否存在")
    return result.stdout.decode("ascii").strip()


def _normalize_entries(
    commits: Sequence[Mapping[str, Any]],
    known_entries: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    bodies: dict[str, str] = {}
    for commit in commits:
        subject = str(commit.get("subject", "")).strip()
        commit_hash = str(commit["hash"])
        entry_title = _CONVENTIONAL_PREFIX.sub("", subject, count=1).strip() or subject
        entries.append(
            {
                "hash": commit_hash,
                "short_hash": commit.get("short_hash", commit_hash[:7]),
                "subject": subject,
                "title": entry_title,
                "category": commit.get("category", "其他变更"),
                "hidden": bool(_INTERNAL_PREFIX.match(subject)),
                "author": commit.get("author", ""),
                "date": commit.get("date", ""),
                "body": str(commit.get("body", "")),
                "breaking_change": False,
                "migration_steps": "",
            }
        )
        bodies[commit_hash.lower()] = str(commit.get("body", ""))
    return _add_revert_metadata(entries, known_entries=known_entries, bodies=bodies)


def _add_revert_metadata(
    entries: list[dict[str, Any]],
    known_entries: Sequence[Mapping[str, Any]] | None = None,
    bodies: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Expose exact revert relationships without changing entry visibility or content."""
    known_entries = known_entries or ()
    bodies = bodies or {}
    in_range_hashes = {str(entry.get("hash", "")).lower() for entry in entries}
    in_range_hashes.update(str(entry.get("hash", "")).lower() for entry in known_entries)
    parsed_targets: dict[str, str | None] = {}
    ambiguous_sources: set[str] = set()
    known_revert_sources: set[str] = set()
    known_targets: set[str] = set()

    for entry in known_entries:
        source_hash = str(entry.get("hash", "")).lower()
        revert = entry.get("revert")
        if not source_hash or not isinstance(revert, Mapping):
            continue
        if revert.get("status") != "not_revert" and revert.get("source_hash"):
            known_revert_sources.add(source_hash)
        target_hash = revert.get("target_hash")
        if isinstance(target_hash, str) and _FULL_COMMIT_HASH.fullmatch(target_hash):
            known_targets.add(target_hash.lower())

    for entry in entries:
        source_hash = str(entry.get("hash", "")).lower()
        body = bodies.get(source_hash, "")
        matches = _REVERT_LINE.findall(body)
        indicators = _REVERT_INDICATOR.findall(body)
        if len(matches) == 1 and len(indicators) == 1:
            parsed_targets[source_hash] = matches[0].lower()
        elif indicators or _REVERT_SUBJECT.match(str(entry.get("subject", ""))):
            parsed_targets[source_hash] = None
            ambiguous_sources.add(source_hash)

    target_hashes = {target for target in parsed_targets.values() if target is not None}
    target_hashes.update(known_targets)
    revert_sources = set(parsed_targets) | ambiguous_sources | known_revert_sources
    for entry in entries:
        source_hash = str(entry.get("hash", "")).lower()
        if source_hash not in parsed_targets:
            entry["revert"] = {
                "source_hash": None,
                "target_hash": None,
                "status": "not_revert",
                "target_in_range": None,
                "can_confirm_bidirectional": False,
            }
            continue

        target_hash = parsed_targets[source_hash]
        target_in_range = target_hash in in_range_hashes if target_hash is not None else None
        can_confirm_bidirectional = False
        if target_hash is None:
            status = "manual_review"
        elif (
            target_hash in revert_sources
            or source_hash in target_hashes
        ):
            status = "chain_review"
        elif not target_in_range:
            status = "target_out_of_range"
        else:
            status = "exact_in_range"
            can_confirm_bidirectional = True

        entry["revert"] = {
            "source_hash": source_hash,
            "target_hash": target_hash,
            "status": status,
            "target_in_range": target_in_range,
            "can_confirm_bidirectional": can_confirm_bidirectional,
        }
    return entries


def read_draft(
    repo: str | Path,
    from_ref: str,
    to_ref: str,
    title: str | None = None,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """读取起点之后、终点及之前的真实提交并构造草稿条目。"""
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError("发布说明标题不能为空。")

    commits = classify_commits(collect_commits(repo, from_ref, to_ref), rules)
    entries = _normalize_entries(commits)

    return {
        "from_ref": from_ref,
        "to_ref": to_ref,
        "title": (title or f"{to_ref} 发布说明").strip(),
        "entries": entries,
    }


def read_new_commits(
    repo: str | Path,
    anchor_hash: str,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
    known_entries: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """读取固定提交锚点之后、当前 HEAD 及之前新增的草稿条目。"""
    repo_path = Path(repo).expanduser().resolve()
    if not isinstance(anchor_hash, str) or not _FULL_COMMIT_HASH.fullmatch(anchor_hash):
        raise ValueError(_RESELECT_RANGE_ERROR)

    try:
        resolved_anchor = resolve_commit_hash(repo_path, anchor_hash)
    except ValueError:
        raise ValueError(_RESELECT_RANGE_ERROR) from None
    if resolved_anchor.lower() != anchor_hash.lower():
        raise ValueError(_RESELECT_RANGE_ERROR)

    head_hash = resolve_commit_hash(repo_path, "HEAD")
    ancestry = subprocess.run(
        ["git", "merge-base", "--is-ancestor", resolved_anchor, head_hash],
        cwd=repo_path,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if ancestry.returncode:
        raise ValueError(_RESELECT_RANGE_ERROR)

    commits = classify_commits(collect_commits(repo_path, resolved_anchor, head_hash), rules)
    return {
        "anchor_hash": resolved_anchor,
        "head_hash": head_hash,
        "entries": _normalize_entries(commits, known_entries=known_entries),
    }


_MERGE_TEXT_SEPARATOR = "\n\n---\n\n"


def _entry_source_hashes(entry: Mapping[str, Any]) -> list[str]:
    source_hashes = entry.get("source_hashes")
    if isinstance(source_hashes, Sequence) and not isinstance(source_hashes, (str, bytes)):
        hashes = [value for value in source_hashes if isinstance(value, str) and value]
        if hashes and len(hashes) == len(source_hashes):
            return hashes
    commit_hash = entry.get("hash")
    return [commit_hash] if isinstance(commit_hash, str) and commit_hash else []


def _merge_entry_id(source_hashes: Sequence[str]) -> str:
    source_key = "\0".join(source_hashes).encode("utf-8")
    return f"merge:{sha256(source_key).hexdigest()}"


def _join_source_text(source_entries: Sequence[Mapping[str, Any]], field: str) -> str:
    texts = [entry.get(field) for entry in source_entries]
    return _MERGE_TEXT_SEPARATOR.join(text for text in texts if isinstance(text, str) and text)


def merge_entries(
    original_entries: Sequence[Mapping[str, Any]],
    selected_hashes: Sequence[str],
    title: str,
    summary: str | None = None,
    insert_at: int | None = None,
) -> list[dict[str, Any]]:
    """将选中的草稿条目合并为一项，并保留 Git 来源关系。"""
    if not isinstance(original_entries, Sequence) or isinstance(original_entries, (str, bytes)):
        raise ValueError("草稿条目必须是列表。")
    if not isinstance(selected_hashes, Sequence) or isinstance(selected_hashes, (str, bytes)):
        raise ValueError("请选择要合并的草稿条目。")
    if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("合并条目标题必须是非空单行文本。")
    if summary is not None and not isinstance(summary, str):
        raise ValueError("合并条目摘要必须是文本。")

    entries: list[Mapping[str, Any]] = []
    row_hashes: set[str] = set()
    source_hashes_seen: set[str] = set()
    for entry in original_entries:
        if not isinstance(entry, Mapping):
            raise ValueError("每个草稿条目都必须是对象。")
        row_hash = entry.get("hash")
        if not isinstance(row_hash, str) or not row_hash.strip() or row_hash != row_hash.strip():
            raise ValueError("草稿条目缺少有效的提交哈希。")
        if row_hash in row_hashes:
            raise ValueError("草稿中不能重复包含同一条提交。")
        sources = _entry_source_hashes(entry)
        if not sources or any(source_hash in source_hashes_seen for source_hash in sources):
            raise ValueError("草稿条目的来源提交无效或重复。")
        row_hashes.add(row_hash)
        source_hashes_seen.update(sources)
        entries.append(entry)

    selected: list[str] = []
    selected_set: set[str] = set()
    for selected_hash in selected_hashes:
        if not isinstance(selected_hash, str) or not selected_hash or selected_hash not in row_hashes:
            raise ValueError("只能合并当前草稿中的条目。")
        if selected_hash in selected_set:
            raise ValueError("合并条目中不能重复选择同一条提交。")
        selected.append(selected_hash)
        selected_set.add(selected_hash)
    if len(selected) < 2:
        raise ValueError("至少选择两条草稿条目才能合并。")

    selected_entries = [entry for entry in entries if str(entry.get("hash")) in selected_set]
    source_entries: list[Mapping[str, Any]] = []
    merged_source_hashes: list[str] = []
    source_subjects: list[str] = []
    breaking_source_hashes: list[str] = []
    for entry in selected_entries:
        entry_sources = _entry_source_hashes(entry)
        merged_source_hashes.extend(entry_sources)
        existing_breaking_sources = entry.get("breaking_source_hashes")
        if (
            isinstance(existing_breaking_sources, Sequence)
            and not isinstance(existing_breaking_sources, (str, bytes))
            and all(isinstance(source_hash, str) for source_hash in existing_breaking_sources)
        ):
            breaking_source_hashes.extend(existing_breaking_sources)
        elif entry.get("breaking_change") is True:
            breaking_source_hashes.extend(entry_sources)
        existing_subjects = entry.get("source_subjects")
        if (
            isinstance(existing_subjects, Sequence)
            and not isinstance(existing_subjects, (str, bytes))
            and len(existing_subjects) == len(entry_sources)
            and all(isinstance(subject, str) for subject in existing_subjects)
        ):
            source_subjects.extend(existing_subjects)
        else:
            source_subjects.extend(str(entry.get("subject", "")) for _ in entry_sources)
        source_entries.append(entry)

    first_source = selected_entries[0]
    merged = dict(first_source)
    merged.update(
        id=_merge_entry_id(merged_source_hashes),
        hash=merged_source_hashes[0],
        short_hash=first_source.get("short_hash", merged_source_hashes[0][:7]),
        title=title.strip(),
        subject=title.strip(),
        summary=(summary.strip() if summary is not None else _join_source_text(selected_entries, "summary")),
        source_hashes=merged_source_hashes,
        source_subjects=source_subjects,
        body=_join_source_text(source_entries, "body"),
        hidden=all(bool(entry.get("hidden", False)) for entry in selected_entries),
        breaking_change=bool(breaking_source_hashes)
        or any(entry.get("breaking_change") is True for entry in selected_entries),
        breaking_source_hashes=list(dict.fromkeys(breaking_source_hashes)),
        migration_steps=_join_source_text(selected_entries, "migration_steps"),
    )

    remaining = [entry for entry in entries if str(entry.get("hash")) not in selected_set]
    if insert_at is None:
        earliest_index = min(index for index, entry in enumerate(entries) if str(entry.get("hash")) in selected_set)
        insertion_index = sum(
            1 for entry in entries[:earliest_index] if str(entry.get("hash")) not in selected_set
        )
    else:
        if isinstance(insert_at, bool) or not isinstance(insert_at, int):
            raise ValueError("合并条目的插入位置必须是整数。")
        if not 0 <= insert_at <= len(remaining):
            raise ValueError("合并条目的插入位置超出范围。")
        insertion_index = insert_at

    result = [dict(entry) for entry in remaining]
    result.insert(insertion_index, merged)
    return result


def apply_edits(
    original_entries: Sequence[Mapping[str, Any]],
    edited_entries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """将用户编辑应用到当前范围内的提交，并验证合并行覆盖来源提交。"""
    if not isinstance(original_entries, Sequence) or isinstance(original_entries, (str, bytes)):
        raise ValueError("当前草稿条目必须是列表。")
    if not isinstance(edited_entries, Sequence) or isinstance(edited_entries, (str, bytes)):
        raise ValueError("草稿条目必须是列表。")

    original_by_hash: dict[str, Mapping[str, Any]] = {}
    for original in original_entries:
        if not isinstance(original, Mapping):
            raise ValueError("每个草稿条目都必须是对象。")
        commit_hash = str(original.get("hash", "")).strip()
        if not commit_hash or commit_hash in original_by_hash:
            raise ValueError("当前草稿包含无效或重复的提交哈希。")
        original_by_hash[commit_hash] = original

    available_categories = set(_CATEGORIES)
    available_categories.update(
        category.strip()
        for entry in original_entries
        if isinstance((category := entry.get("category")), str)
        and category.strip()
        and "\n" not in category
        and "\r" not in category
    )
    submitted_groups: list[tuple[list[str], Mapping[str, Any]]] = []
    assigned_hashes: set[str] = set()
    for entry in edited_entries:
        if not isinstance(entry, Mapping):
            raise ValueError("每个草稿条目都必须是对象。")
        raw_source_hashes = entry.get("source_hashes")
        if raw_source_hashes is None:
            row_hash = str(entry.get("hash", "")).strip()
            source_hashes = [row_hash] if row_hash else []
        elif not isinstance(raw_source_hashes, Sequence) or isinstance(raw_source_hashes, (str, bytes)):
            raise ValueError("合并条目的来源提交必须是哈希列表。")
        else:
            source_hashes = [value for value in raw_source_hashes if isinstance(value, str) and value.strip()]
            if len(source_hashes) != len(raw_source_hashes) or not source_hashes:
                raise ValueError("条目必须包含有效来源提交。")

        if len(source_hashes) != len(set(source_hashes)):
            raise ValueError("草稿条目不能重复引用同一来源提交。")
        unknown_hashes = set(source_hashes) - original_by_hash.keys()
        if unknown_hashes:
            raise ValueError("草稿包含当前 Git 版本范围之外的提交，请重新读取范围。")
        if assigned_hashes.intersection(source_hashes):
            raise ValueError("草稿中不能重复包含同一条提交。")

        source_set = set(source_hashes)
        canonical_hashes = [commit_hash for commit_hash in original_by_hash if commit_hash in source_set]
        row_hash = str(entry.get("hash", "")).strip()
        if not canonical_hashes or row_hash != canonical_hashes[0]:
            raise ValueError("草稿合并条目的代表哈希与来源顺序不一致。")
        assigned_hashes.update(canonical_hashes)
        submitted_groups.append((canonical_hashes, entry))

    if assigned_hashes != original_by_hash.keys():
        raise ValueError("草稿条目与当前 Git 版本范围不一致，请重新读取范围。")

    original_positions = {commit_hash: index for index, commit_hash in enumerate(original_by_hash)}
    submitted_groups.sort(key=lambda group: original_positions[group[0][0]])

    updated: list[dict[str, Any]] = []
    for source_hashes, submitted in submitted_groups:
        source_entries = [original_by_hash[commit_hash] for commit_hash in source_hashes]
        original = source_entries[0]
        entry = dict(original)
        if len(source_hashes) > 1:
            entry.update(
                id=_merge_entry_id(source_hashes),
                source_hashes=source_hashes,
                source_subjects=[str(source.get("subject", "")) for source in source_entries],
                body=_join_source_text(source_entries, "body"),
            )
            entry.pop("revert", None)
        title = submitted.get("title", entry.get("title", ""))
        category = submitted.get("category", entry.get("category", "其他变更"))
        default_hidden = all(bool(source.get("hidden", False)) for source in source_entries)
        raw_breaking_sources = submitted.get("breaking_source_hashes")
        if raw_breaking_sources is None:
            breaking_source_hashes = [
                source_hash
                for source_hash, source in zip(source_hashes, source_entries)
                if source.get("breaking_change") is True
            ]
            if submitted.get("breaking_change") is True:
                breaking_source_hashes.extend(source_hashes)
        elif (
            not isinstance(raw_breaking_sources, Sequence)
            or isinstance(raw_breaking_sources, (str, bytes))
            or any(not isinstance(source_hash, str) for source_hash in raw_breaking_sources)
        ):
            raise ValueError("破坏性变更来源必须是哈希列表。")
        else:
            breaking_source_hashes = list(dict.fromkeys(raw_breaking_sources))
            if not set(breaking_source_hashes).issubset(source_hashes):
                raise ValueError("破坏性变更来源必须属于当前合并条目。")
        default_breaking = bool(breaking_source_hashes) or any(
            source.get("breaking_change") is True for source in source_entries
        )
        default_migration = _join_source_text(source_entries, "migration_steps")
        hidden = submitted.get("hidden", default_hidden)
        breaking_change = submitted.get("breaking_change", default_breaking) or default_breaking
        migration_steps = submitted.get("migration_steps", default_migration)
        summary = submitted.get("summary", entry.get("summary", ""))
        if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
            raise ValueError("条目标题必须是非空单行文本。")
        if (
            not isinstance(category, str)
            or not category.strip()
            or category.strip() not in available_categories
            or "\n" in category
            or "\r" in category
        ):
            raise ValueError("条目分类必须是当前草稿中的有效单行分类。")
        if not isinstance(hidden, bool):
            raise ValueError("条目隐藏状态必须是布尔值。")
        if not isinstance(breaking_change, bool):
            raise ValueError("条目破坏性变更状态必须是布尔值。")
        if not isinstance(migration_steps, str):
            raise ValueError("条目迁移步骤必须是文本。")
        if not isinstance(summary, str):
            raise ValueError("条目摘要必须是文本。")
        entry.update(
            title=title.strip(),
            category=category.strip(),
            hidden=hidden,
            breaking_change=breaking_change,
            migration_steps=migration_steps,
            summary=summary.strip(),
        )
        if len(source_hashes) > 1:
            entry["breaking_source_hashes"] = list(dict.fromkeys(breaking_source_hashes))
        updated.append(entry)
    return updated


def render_markdown(
    title: str,
    entries: Sequence[Mapping[str, Any]],
    merge_duplicates: bool = False,
) -> str:
    """渲染只包含公开条目的 Markdown，可按分类合并重复标题。"""
    if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("发布说明标题必须是非空单行文本。")
    visible = [entry for entry in entries if not entry.get("hidden", False)]

    categories = list(_CATEGORIES)
    for entry in visible:
        category = str(entry.get("category") or "其他变更").strip()
        if category not in categories:
            categories.append(category)

    grouped: dict[str, list[str]] = {category: [] for category in categories}
    seen: dict[str, set[str]] = {category: set() for category in categories}
    for entry in visible:
        category = str(entry.get("category") or "其他变更").strip()
        item_title = str(entry.get("title") or entry.get("subject") or "").strip()
        if not item_title:
            continue
        identity = " ".join(item_title.casefold().split())
        if merge_duplicates and identity in seen[category]:
            continue
        seen[category].add(identity)
        breaking_change = entry.get("breaking_change") is True
        rendered_title = f"{item_title} (破坏性变更)" if breaking_change else item_title
        item_lines = [f"- {rendered_title}"]
        summary = entry.get("summary")
        if isinstance(summary, str) and summary.strip():
            item_lines.extend(f"  {line}" if line else "  " for line in summary.strip().splitlines())
        migration_steps = entry.get("migration_steps")
        if breaking_change and isinstance(migration_steps, str) and migration_steps.strip():
            item_lines.append("  迁移说明：")
            item_lines.extend(
                f"    - {line.strip()}" if line.strip() else "    -"
                for line in migration_steps.splitlines()
            )
        source_hashes = entry.get("source_hashes")
        if (
            isinstance(source_hashes, Sequence)
            and not isinstance(source_hashes, (str, bytes))
            and len(source_hashes) > 1
            and all(isinstance(source_hash, str) and source_hash for source_hash in source_hashes)
        ):
            visible_hashes = [
                f"{source_hash[:7]} ({source_hash})" for source_hash in source_hashes
            ]
            item_lines.append(f"  来源提交：{', '.join(visible_hashes)}")
        grouped[category].append("\n".join(item_lines))

    lines = [f"# {title.strip()}", ""]
    for category, items in grouped.items():
        if not items:
            continue
        lines.extend((f"## {category}", "", *items, ""))
    if len(lines) == 2:
        lines.extend(("（此版本范围内没有可公开的变更。）", ""))
    return "\n".join(lines).rstrip() + "\n"
