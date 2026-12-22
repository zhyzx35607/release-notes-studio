"""按真实 Git 提交范围生成和渲染发布说明草稿。"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..core import (
    _has_breaking_change,
    classify_commits,
    collect_commits,
    filter_commits_by_paths,
)


_CATEGORIES = ("新增功能", "修复", "性能优化", "维护", "其他变更")
_CONVENTIONAL_PREFIX = re.compile(
    r"^(?:feat(?:ure)?|fix|bugfix|hotfix|docs?|chore|refactor|perf|style|test|build|ci)"
    r"(?:\([^)]+\))?!?\s*[:：]\s*",
    re.IGNORECASE,
)
_HIDDEN_BY_DEFAULT_PREFIX = re.compile(
    r"^(?:docs?|refactor|test|build|ci|style)(?:\([^)]+\))?!?\s*[:：]",
    re.IGNORECASE,
)
_FULL_COMMIT_HASH = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$", re.IGNORECASE)
_REVERT_SUBJECT = re.compile(r"^revert(?:\s|:|$)", re.IGNORECASE)
_REVERT_LINE = re.compile(
    r"(?m)^This reverts commit ((?:[0-9a-f]{40}|[0-9a-f]{64}))\.\r?$",
    re.IGNORECASE,
)
_REVERT_INDICATOR = re.compile(r"(?im)^This reverts commit\b")
_COVERAGE_CONVENTIONAL_PREFIX = re.compile(
    r"^(?:feat(?:ure)?|fix|bugfix|hotfix|docs?|chore|refactor|perf|style|test|build|ci)"
    r"(?:\([^)]+\))?\s*[:：]\s*",
    re.IGNORECASE,
)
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


def entry_covers_commit(entry_body: str, commit: Mapping[str, Any]) -> bool:
    """Return whether release-note text already identifies a commit."""
    full_hash = str(commit.get("hash", ""))
    short_hash = str(commit.get("short_hash") or full_hash[:7])
    for commit_hash in (full_hash, short_hash):
        if commit_hash and re.search(
            rf"(?<![0-9a-fA-F]){re.escape(commit_hash)}(?![0-9a-fA-F])", entry_body
        ):
            return True

    subject = str(commit.get("subject", "")).strip()
    summary = _COVERAGE_CONVENTIONAL_PREFIX.sub("", subject, count=1).strip()
    subjects = {candidate for candidate in (subject, summary) if candidate}
    if not subjects:
        return False
    return any(
        re.sub(r"^\s*[-*+]\s+", "", line).strip() in subjects
        for line in entry_body.splitlines()
    )


def read_unmatched_commits(
    repo: str | Path,
    from_ref: str,
    to_ref: str,
    draft_markdown: str,
    paths: Sequence[str] | str | None = None,
) -> list[dict[str, str]]:
    """Return commits in a Git range that are not identified by release-note text.

    The Markdown is inspected as text and never written. Results retain Git range
    order and contain only the stable identifiers and subject used by review UIs.
    """
    if not isinstance(draft_markdown, str):
        raise ValueError("发布说明草稿必须是 Markdown 文本。")

    selected_paths = _normalize_paths(paths)
    commits = filter_commits_by_paths(
        collect_commits(repo, from_ref, to_ref), selected_paths
    )
    return [
        {
            "hash": str(commit["hash"]),
            "short_hash": str(commit.get("short_hash") or str(commit["hash"])[:7]),
            "subject": str(commit.get("subject", "")),
        }
        for commit in commits
        if not entry_covers_commit(draft_markdown, commit)
    ]


def _normalize_paths(paths: Sequence[str] | str | None) -> tuple[str, ...]:
    if paths is None:
        return ()
    if isinstance(paths, str):
        path_values = (paths,)
    elif isinstance(paths, Sequence) and not isinstance(paths, (bytes, bytearray)):
        path_values = paths
    else:
        raise ValueError("路径筛选必须是文本或文本列表。")

    normalized: list[str] = []
    for path in path_values:
        if not isinstance(path, str):
            raise ValueError("路径筛选中的每项都必须是文本。")
        path = path.strip()
        if not path:
            continue
        if "\x00" in path or "\\" in path or path.startswith("/") or re.match(r"^[a-z]:", path, re.IGNORECASE):
            raise ValueError("路径筛选必须是安全的仓库相对路径。")
        segments = [segment for segment in path.split("/") if segment not in {"", "."}]
        if ".." in segments:
            raise ValueError("路径筛选不能包含“..”路径段。")
        if not segments:
            return ()
        normalized.append("/".join(segments))
    return tuple(normalized)


def _select_entries_by_paths(
    commits: Sequence[Mapping[str, Any]],
    entries: Sequence[Mapping[str, Any]],
    paths: Sequence[str],
) -> list[dict[str, Any]]:
    if not paths:
        return [dict(entry) for entry in entries]
    selected_hashes = {
        str(commit.get("hash", ""))
        for commit in filter_commits_by_paths(commits, paths)
    }
    return [dict(entry) for entry in entries if str(entry.get("hash", "")) in selected_hashes]


def _normalize_entries(
    commits: Sequence[Mapping[str, Any]],
    known_entries: Sequence[Mapping[str, Any]] | None = None,
    locally_resolvable_hashes: set[str] | None = None,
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
                "hidden": bool(_HIDDEN_BY_DEFAULT_PREFIX.match(subject)),
                "author": commit.get("author", ""),
                "date": commit.get("date", ""),
                "breaking_change": (
                    commit.get("breaking_change") is True
                    or _has_breaking_change(subject, str(commit.get("body", "")))
                ),
                "breaking_description": str(commit.get("breaking_description") or "").strip(),
                "migration_steps": str(commit.get("migration_steps") or "").strip(),
            }
        )
        bodies[commit_hash.lower()] = str(commit.get("body", ""))
    return _add_revert_metadata(
        entries,
        known_entries=known_entries,
        bodies=bodies,
        locally_resolvable_hashes=locally_resolvable_hashes,
    )


def _locally_resolvable_revert_targets(
    repo: str | Path,
    commits: Sequence[Mapping[str, Any]],
) -> set[str]:
    targets = {
        target.lower()
        for commit in commits
        for target in _REVERT_LINE.findall(str(commit.get("body", "")))
    }
    if not targets:
        return set()

    result = subprocess.run(
        ["git", "cat-file", "--batch-check"],
        cwd=Path(repo).expanduser().resolve(),
        input="".join(f"{target}\n" for target in sorted(targets)),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="ascii",
    )
    if result.returncode:
        return set()

    resolvable: set[str] = set()
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1] == "commit":
            resolvable.add(fields[0].lower())
    return resolvable


def _normalize_contributors(contributors: Sequence[Any]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for contributor in contributors:
        if not isinstance(contributor, str):
            continue
        name = contributor.strip()
        if name and name not in seen:
            seen.add(name)
            normalized.append(name)
    return normalized


def _add_revert_metadata(
    entries: list[dict[str, Any]],
    known_entries: Sequence[Mapping[str, Any]] | None = None,
    bodies: Mapping[str, str] | None = None,
    locally_resolvable_hashes: set[str] | None = None,
    endpoint_history: Sequence[Mapping[str, Any]] | None = None,
    parent_map: Mapping[str, Sequence[str]] | None = None,
) -> list[dict[str, Any]]:
    """Expose exact revert relationships without changing entry visibility or content."""
    known_entries = known_entries or ()
    bodies = bodies or {}
    locally_resolvable_hashes = {
        commit_hash.lower() for commit_hash in locally_resolvable_hashes or ()
    }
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
            status = (
                "target_out_of_range"
                if target_hash in locally_resolvable_hashes
                else "manual_review"
            )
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
    if endpoint_history is not None:
        _add_endpoint_revert_chains(entries, endpoint_history, parent_map or {})
    return entries


def _add_endpoint_revert_chains(
    entries: list[dict[str, Any]],
    endpoint_history: Sequence[Mapping[str, Any]],
    parent_map: Mapping[str, Sequence[str]],
) -> None:
    history_by_hash: dict[str, Mapping[str, Any]] = {}
    history_order: dict[str, int] = {}
    links: dict[str, tuple[str, bool]] = {}
    uncertain_sources: set[str] = set()

    for index, commit in enumerate(endpoint_history):
        source_hash = str(commit.get("hash", "")).lower()
        if not _FULL_COMMIT_HASH.fullmatch(source_hash):
            continue
        history_by_hash[source_hash] = commit
        history_order[source_hash] = index
        body = str(commit.get("body", ""))
        matches = _REVERT_LINE.findall(body)
        indicators = _REVERT_INDICATOR.findall(body)
        subject_indicates_revert = bool(_REVERT_SUBJECT.match(str(commit.get("subject", ""))))
        if len(matches) == 1 and len(indicators) == 1:
            links[source_hash] = (matches[0].lower(), False)
        elif indicators or subject_indicates_revert:
            uncertain_sources.add(source_hash)

    normalized_parents = {
        str(commit_hash).lower(): tuple(str(parent).lower() for parent in parents)
        for commit_hash, parents in parent_map.items()
    }

    def is_first_parent_ancestor(target_hash: str, source_hash: str) -> bool | None:
        current_hash = source_hash
        visited: set[str] = set()
        while current_hash not in visited:
            visited.add(current_hash)
            parents = normalized_parents.get(current_hash)
            if parents is None:
                return None
            if not parents:
                return False
            current_hash = parents[0]
            if current_hash == target_hash:
                return True
        return False

    for source_hash, (target_hash, _) in list(links.items()):
        if target_hash not in history_by_hash:
            links[source_hash] = (target_hash, True)
            continue
        is_ancestor = is_first_parent_ancestor(target_hash, source_hash)
        if is_ancestor is not True:
            links[source_hash] = (target_hash, True)

    adjacency: dict[str, list[str]] = {}
    reverse_adjacency: dict[str, list[str]] = {}
    for source_hash, (target_hash, _) in links.items():
        adjacency.setdefault(target_hash, []).append(source_hash)
        reverse_adjacency.setdefault(source_hash, []).append(target_hash)

    graph_nodes = set(adjacency) | set(reverse_adjacency) | uncertain_sources
    components: list[set[str]] = []
    unseen = set(graph_nodes)
    while unseen:
        seed = unseen.pop()
        component = {seed}
        pending = [seed]
        while pending:
            current_hash = pending.pop()
            neighbors = (
                *adjacency.get(current_hash, ()),
                *reverse_adjacency.get(current_hash, ()),
            )
            for neighbor_hash in neighbors:
                if neighbor_hash not in component:
                    component.add(neighbor_hash)
                    unseen.discard(neighbor_hash)
                    pending.append(neighbor_hash)
        components.append(component)

    entry_hashes = {str(entry.get("hash", "")).lower() for entry in entries}
    for component in components:
        component_links = [
            (source_hash, target_hash, uncertain)
            for source_hash, (target_hash, uncertain) in links.items()
            if source_hash in component and target_hash in component
        ]
        if not component.intersection(entry_hashes):
            continue

        component_uncertain = bool(component.intersection(uncertain_sources)) or any(
            uncertain for _, _, uncertain in component_links
        )
        successor_counts = {
            node_hash: len([source for source in adjacency.get(node_hash, ()) if source in component])
            for node_hash in component
        }
        predecessor_counts = {
            node_hash: len([target for target in reverse_adjacency.get(node_hash, ()) if target in component])
            for node_hash in component
        }
        if any(count > 1 for count in (*successor_counts.values(), *predecessor_counts.values())):
            component_uncertain = True

        roots = [node_hash for node_hash in component if predecessor_counts[node_hash] == 0]
        if len(roots) != 1:
            component_uncertain = True
        if len(roots) == 1:
            ordered_hashes: list[str] = []
            current_hash = roots[0]
            visited: set[str] = set()
            while current_hash not in visited:
                visited.add(current_hash)
                ordered_hashes.append(current_hash)
                successors = [
                    source_hash
                    for source_hash in adjacency.get(current_hash, ())
                    if source_hash in component
                ]
                if len(successors) != 1:
                    break
                current_hash = successors[0]
            if set(ordered_hashes) != component:
                component_uncertain = True
                ordered_hashes.extend(
                    sorted(
                        component - set(ordered_hashes),
                        key=lambda commit_hash: history_order.get(commit_hash, -1),
                    )
                )
        else:
            ordered_hashes = sorted(
                component,
                key=lambda commit_hash: history_order.get(commit_hash, -1),
            )

        if len(component_links) == 0:
            state = "uncertain"
        elif component_uncertain:
            state = "uncertain"
        else:
            state = "reverted" if len(component_links) % 2 else "restored"

        chain = {
            "hashes": ordered_hashes,
            "state": state,
            "uncertain": component_uncertain,
        }
        chain_id = tuple(ordered_hashes)
        for entry in entries:
            entry_hash = str(entry.get("hash", "")).lower()
            if entry_hash not in component:
                continue
            existing = entry.setdefault("revert_chains", [])
            if not any(tuple(item.get("hashes", ())) == chain_id for item in existing):
                existing.append(chain)


def read_draft(
    repo: str | Path,
    from_ref: str,
    to_ref: str,
    title: str | None = None,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
    paths: Sequence[str] | str | None = None,
) -> dict[str, Any]:
    """读取两个 Git 标签（或兼容 Git 引用）之间的真实提交并构造草稿条目。

    范围不包含起点提交、包含终点提交；每个条目保留完整提交哈希以便追溯。
    """
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError("发布说明标题不能为空。")

    selected_paths = _normalize_paths(paths)
    commits = classify_commits(collect_commits(repo, from_ref, to_ref), rules)
    all_entries = _normalize_entries(
        commits,
        locally_resolvable_hashes=_locally_resolvable_revert_targets(repo, commits),
    )
    entries = _select_entries_by_paths(commits, all_entries, selected_paths)

    return {
        "from_ref": from_ref,
        "to_ref": to_ref,
        "title": (title or f"{to_ref} 发布说明").strip(),
        "entries": entries,
        "contributors": _normalize_contributors([entry.get("author", "") for entry in entries]),
    }


def read_new_commits(
    repo: str | Path,
    anchor_hash: str,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
    known_entries: Sequence[Mapping[str, Any]] | None = None,
    paths: Sequence[str] | str | None = None,
) -> dict[str, Any]:
    """读取固定提交锚点之后、当前 HEAD 及之前新增的草稿条目。"""
    selected_paths = _normalize_paths(paths)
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
    all_entries = _normalize_entries(
        commits,
        known_entries=known_entries,
        locally_resolvable_hashes=_locally_resolvable_revert_targets(repo_path, commits),
    )
    return {
        "anchor_hash": resolved_anchor,
        "head_hash": head_hash,
        "entries": _select_entries_by_paths(commits, all_entries, selected_paths),
    }


def apply_edits(
    original_entries: Sequence[Mapping[str, Any]],
    edited_entries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """将用户编辑应用到当前范围内的提交。"""
    if not isinstance(edited_entries, Sequence) or isinstance(edited_entries, (str, bytes)):
        raise ValueError("草稿条目必须是列表。")

    original_by_hash = {
        str(entry.get("hash", "")): entry
        for entry in original_entries
        if entry.get("hash")
    }
    available_categories = set(_CATEGORIES)
    available_categories.update(
        category.strip()
        for entry in original_entries
        if isinstance((category := entry.get("category")), str)
        and category.strip()
        and "\n" not in category
        and "\r" not in category
    )
    edited_by_hash: dict[str, Mapping[str, Any]] = {}
    for entry in edited_entries:
        if not isinstance(entry, Mapping):
            raise ValueError("每个草稿条目都必须是对象。")
        commit_hash = str(entry.get("hash", "")).strip()
        if commit_hash not in original_by_hash:
            raise ValueError("草稿包含当前 Git 版本范围之外的提交，请重新读取范围。")
        if commit_hash in edited_by_hash:
            raise ValueError("草稿中不能重复包含同一条提交。")
        edited_by_hash[commit_hash] = entry
    if edited_by_hash.keys() != original_by_hash.keys():
        raise ValueError("草稿条目与当前 Git 版本范围不一致，请重新读取范围。")

    updated: list[dict[str, Any]] = []
    for original in original_entries:
        commit_hash = str(original["hash"])
        submitted = edited_by_hash[commit_hash]
        entry = dict(original)
        title = submitted.get("title", entry.get("title", ""))
        category = submitted.get("category", entry.get("category", "其他变更"))
        hidden = submitted.get("hidden", entry.get("hidden", False))
        breaking_change = submitted.get("breaking_change", entry.get("breaking_change", False))
        migration_steps = submitted.get("migration_steps", entry.get("migration_steps", ""))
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
        entry.update(
            title=title.strip(),
            category=category.strip(),
            hidden=hidden,
            breaking_change=breaking_change,
            migration_steps=migration_steps,
        )
        updated.append(entry)
    return updated


def render_markdown(
    title: str,
    entries: Sequence[Mapping[str, Any]],
    merge_duplicates: bool = False,
    contributors: Sequence[str] | None = None,
) -> str:
    """渲染只包含公开条目的 Markdown，可按分类合并重复标题。"""
    if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("发布说明标题必须是非空单行文本。")
    contributor_names = _normalize_contributors(
        contributors if contributors is not None else [entry.get("author", "") for entry in entries]
    )
    visible = [entry for entry in entries if not entry.get("hidden", False)]

    categories = list(_CATEGORIES)
    for entry in visible:
        category = str(entry.get("category") or "其他变更").strip()
        if category not in categories:
            categories.append(category)

    grouped: dict[str, list[dict[str, Any]]] = {category: [] for category in categories}
    seen: dict[str, dict[str, dict[str, Any]]] = {category: {} for category in categories}
    for entry in visible:
        category = str(entry.get("category") or "其他变更").strip()
        item_title = str(entry.get("title") or entry.get("subject") or "").strip()
        if not item_title:
            continue
        identity = " ".join(item_title.casefold().split())
        source_hash = str(entry.get("hash") or entry.get("source_hash") or "").strip()
        breaking_change = entry.get("breaking_change") is True
        breaking_description = str(entry.get("breaking_description") or "").strip()
        migration_steps = str(entry.get("migration_steps") or "").strip()
        metadata = {
            "hash": source_hash,
            "breaking_change": breaking_change,
            "breaking_description": breaking_description,
            "migration_steps": migration_steps,
        }
        metadata_key = (
            source_hash,
            breaking_change,
            breaking_description,
            migration_steps,
        )
        if merge_duplicates and identity in seen[category]:
            merged_entry = seen[category][identity]
            if source_hash and source_hash not in merged_entry["hashes"]:
                merged_entry["hashes"].append(source_hash)
            if (breaking_change or migration_steps) and metadata_key not in merged_entry["metadata_keys"]:
                merged_entry["metadata"].append(metadata)
                merged_entry["metadata_keys"].add(metadata_key)
            continue
        rendered_entry = {
            "title": item_title,
            "hashes": [source_hash] if source_hash else [],
            "metadata": [metadata] if breaking_change or migration_steps else [],
            "metadata_keys": {metadata_key} if breaking_change or migration_steps else set(),
        }
        seen[category][identity] = rendered_entry
        grouped[category].append(rendered_entry)

    lines = [f"# {title.strip()}", ""]
    for category, items in grouped.items():
        if not items:
            continue
        lines.extend((f"## {category}", ""))
        for item in items:
            reference = "、".join(f"`{commit_hash}`" for commit_hash in item["hashes"])
            suffix = f"（提交：{reference}）" if reference else ""
            lines.append(f"- {item['title']}{suffix}")
            for metadata in item["metadata"]:
                source_hash = metadata["hash"]
                source_reference = f"（提交：`{source_hash[:7]}`）" if source_hash else ""
                if metadata["breaking_change"]:
                    lines.append(f"  标记：破坏性变更{source_reference}")
                    description = metadata["breaking_description"]
                    if description:
                        lines.append("  破坏性变更说明：")
                        lines.extend(
                            f"  {line}" if line else "  "
                            for line in description.splitlines()
                        )
                migration_steps = metadata["migration_steps"]
                if migration_steps:
                    label = f"  迁移步骤{source_reference}："
                    lines.append(label)
                    lines.extend(
                        f"  {line}" if line else "  "
                        for line in migration_steps.splitlines()
                    )
                elif metadata["breaking_change"]:
                    lines.append(f"  迁移步骤{source_reference}：待补充迁移步骤")
        lines.append("")
    if len(lines) == 2:
        lines.extend(("（此版本范围内没有可公开的变更。）", ""))
    if contributor_names:
        lines.extend(("## 贡献者", ""))
        lines.extend(f"- {contributor}" for contributor in contributor_names)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
