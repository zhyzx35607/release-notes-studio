"""Git 升级指南生成逻辑。仅依赖 Git 和 Python 标准库。"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
import subprocess
from pathlib import Path
from typing import Any

from ..core import (
    _MIGRATION_LABEL_PATTERN,
    _extract_breaking_description,
    _extract_labeled_text,
    _has_breaking_change,
    _render_migration_steps,
)


FEATURE = "新增功能"
CHANGES = "变化内容"
NOTES = "升级注意事项"


def _git(repo_path: str | Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_path), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        message = result.stderr.strip() or "Git 命令执行失败"
        raise ValueError(message)
    return result.stdout


def _resolve(repo_path: str | Path, ref: str) -> str:
    if not ref or not ref.strip():
        raise ValueError("请选择有效的 Git 版本")
    try:
        return _git(repo_path, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()
    except ValueError as error:
        raise ValueError(f"无法在仓库中解析版本“{ref}”：{error}") from error


def list_versions(repo_path: str | Path) -> list[dict[str, str]]:
    """列出本地标签、分支和近期提交，供网页版本选择器直接使用。"""
    output = _git(
        repo_path,
        "for-each-ref",
        "--sort=-creatordate",
        "--format=%(refname)%00%(refname:short)%00%(objectname:short)%00",
        "refs/tags",
        "refs/heads",
    )
    versions: list[dict[str, str]] = []
    for row in output.splitlines():
        fields = row.split("\0")
        if len(fields) < 3 or not fields[0]:
            continue
        ref, name, commit = fields[:3]
        kind = "tag" if ref.startswith("refs/tags/") else "branch"
        versions.append({"ref": ref, "name": name, "type": kind, "commit": commit})

    recent = _git(repo_path, "log", "-n", "30", "--format=%H%x00%h%x00%s").splitlines()
    for row in recent:
        fields = row.split("\0", 2)
        if len(fields) == 3:
            commit, short, subject = fields
            versions.append({
                "ref": commit,
                "name": f"{short} · {subject.strip()}",
                "type": "commit",
                "commit": short,
            })
    return versions


def _read_commits(repo_path: str | Path, revision_range: str) -> list[dict[str, Any]]:
    output = _git(repo_path, "log", "--reverse", "--format=%H%x00%s%x00%b%x1e", revision_range)
    commits = []
    for record in output.split("\x1e"):
        record = record.strip("\r\n")
        if not record:
            continue
        fields = record.split("\0", 2)
        if len(fields) == 3:
            subject = fields[1].strip()
            body = fields[2].strip()
            commits.append(
                {
                    "hash": fields[0],
                    "short_hash": fields[0][:7],
                    "subject": subject,
                    "body": body,
                    "breaking_change": bool(
                        _has_breaking_change(subject, body)
                        or re.search(r"不兼容|破坏性变更", body, re.I)
                    ),
                    "breaking_description": _extract_breaking_description(body),
                    "migration_steps": _extract_labeled_text(body, _MIGRATION_LABEL_PATTERN),
                }
            )
    return commits


def _read_changes(repo_path: str | Path, from_ref: str, to_ref: str) -> list[tuple[str, str]]:
    output = _git(repo_path, "diff", "--find-renames", "--name-status", "-z", from_ref, to_ref)
    fields = output.split("\0")
    changes: list[tuple[str, str]] = []
    index = 0
    while index < len(fields):
        status = fields[index]
        index += 1
        if not status:
            continue
        count = 2 if status.startswith(("R", "C")) else 1
        paths = fields[index : index + count]
        index += count
        if paths:
            changes.append((status, paths[-1]))
    return changes


def _subject(commit: dict[str, str]) -> str:
    """去掉常见提交前缀，避免把内部提交格式原样当成指南标题。"""
    subject = commit["subject"].strip()
    match = re.match(r"^(?:feat|feature|fix|bugfix|perf|refactor|docs|chore|test|build|ci|style)(?:\([^)]*\))?(!)?:\s*", subject, re.I)
    if match:
        subject = subject[match.end() :]
    return subject.strip() or commit["subject"]


def _is_feature(commit: dict[str, str]) -> bool:
    subject = commit["subject"].strip()
    return bool(
        re.match(r"^(?:feat|feature)(?:\([^)]*\))?!?:", subject, re.I)
        or re.search(r"\b(add(?:s|ed)?|introduc(?:e|es|ed)|support(?:s|ed)?|implement(?:s|ed)?|new)\b", subject, re.I)
        or re.search(r"新增|添加|支持|引入|实现", subject)
    )


def _is_breaking(commit: Mapping[str, Any]) -> bool:
    subject = commit["subject"]
    body = commit["body"]
    return bool(
        commit.get("breaking_change") is True
        or _has_breaking_change(subject, body)
        or re.search(r"BREAKING CHANGE|不兼容|破坏性变更", body, re.I)
    )


def _is_change(commit: dict[str, str]) -> bool:
    return bool(
        re.match(r"^(?:fix|bugfix|perf|refactor|docs|chore|test|build|ci|style)(?:\([^)]*\))?!?:", commit["subject"], re.I)
        or re.search(r"\b(fix(?:es|ed)?|change(?:s|d)?|update(?:s|d)?|improv(?:e|es|ed)|refactor(?:s|ed)?|remove(?:s|d)?|deprecat(?:e|es|ed))\b", commit["subject"], re.I)
        or re.search(r"修复|调整|优化|更新|移除|弃用|重构|改进", commit["subject"])
    )


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result = []
    for value in values:
        value = value.strip().rstrip("。")
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _path_group(path: str) -> str:
    parts = Path(path).parts
    return parts[0] if len(parts) > 1 else path


def _upgrade_notes(changes: list[tuple[str, str]], commits: list[dict[str, Any]]) -> list[str]:
    """逐项列出不兼容提交及其显式迁移步骤，并保留文件变更提示。"""
    notes: list[str] = []
    for commit in commits:
        if not _is_breaking(commit):
            continue

        commit_hash = str(
            commit.get("short_hash") or commit.get("hash") or commit.get("source_hash") or ""
        ).strip()
        trace = f"（`{commit_hash[:7]}`）" if commit_hash else ""
        description = str(commit.get("breaking_description") or "").strip()
        subject = _subject(commit)
        note = f"不兼容变更{trace}：{subject}" if subject else f"不兼容变更{trace}"
        if description and description != subject:
            note += f"。具体说明：{description}"
        note_lines = [note]

        migration_steps = commit.get("migration_steps")
        steps = _render_migration_steps(migration_steps) if isinstance(migration_steps, str) else []
        if steps:
            note_lines.append("  迁移步骤：")
            note_lines.extend(f"  {step}" for step in steps)
        else:
            note_lines.append("  迁移步骤：待补充迁移步骤")
        notes.append("\n".join(note_lines))

    paths = list(dict.fromkeys(path for _, path in changes))
    if paths:
        shown_paths = "、".join(paths[:5])
        if len(paths) > 5:
            shown_paths += f"等共 {len(paths)} 个文件"
        notes.append(
            f"版本间涉及文件变更：{shown_paths}。请维护者确认这些变更是否需要部署或升级操作。"
        )
    return notes


def _display_ref(ref: str) -> str:
    for prefix in ("refs/tags/", "refs/heads/"):
        ref = ref.removeprefix(prefix)
    return ref


def _version_edges(
    repo_path: str | Path,
    from_ref: str,
    to_ref: str,
    from_commit: str,
    to_commit: str,
) -> list[tuple[str, str]]:
    """按目标版本的 first-parent 路径找出范围内的发布标签。"""
    range_commits = set(
        _git(repo_path, "rev-list", "--ancestry-path", f"{from_commit}..{to_commit}").splitlines()
    )
    history = _git(repo_path, "rev-list", "--first-parent", to_commit).splitlines()
    path_commits = [commit for commit in reversed(history) if commit in range_commits]
    positions = {commit: index for index, commit in enumerate(path_commits)}
    tag_output = _git(
        repo_path,
        "for-each-ref",
        "--format=%(refname)%00%(refname:short)%00%(*objectname)%00%(objectname)",
        "refs/tags",
    )
    tagged_commits: list[tuple[int, str, str, str]] = []
    for row in tag_output.splitlines():
        fields = row.rstrip("\r\n").split("\0")
        if len(fields) < 4 or not fields[0]:
            continue
        ref, name, peeled_commit, object_id = fields[:4]
        commit = peeled_commit or object_id
        position = positions.get(commit)
        if position is not None:
            tagged_commits.append((position, ref, name, commit))

    tagged_commits.sort(key=lambda item: (item[0], item[2]))
    edges = [(from_ref, from_commit)]
    previous_commit = from_commit
    for _, ref, _, commit in tagged_commits:
        if commit != previous_commit and commit != to_commit:
            edges.append((ref, commit))
            previous_commit = commit
    if previous_commit != to_commit:
        edges.append((to_ref, to_commit))
    else:
        edges[-1] = (to_ref, to_commit)
    return edges


def _build_sections(changes: list[tuple[str, str]], commits: list[dict[str, Any]]) -> dict[str, list[str]]:
    features: list[str] = []
    updates: list[str] = []
    for commit in commits:
        description = _subject(commit)
        if _is_feature(commit):
            if re.match(r"^(?:新增|添加|引入)\s*", description):
                features.append(f"{description.rstrip('。')}。")
            else:
                features.append(f"新增能力：{description.rstrip('。')}。")
        elif _is_change(commit):
            updates.append(f"本次调整：{description}。")

    if not updates and changes:
        counts = Counter(_path_group(path) for _, path in changes)
        areas = "、".join(name for name, _ in counts.most_common(4))
        updates.append(f"版本间共有 {len(changes)} 个文件发生变化，主要涉及 {areas}。")
    elif changes:
        added = sum(status.startswith("A") for status, _ in changes)
        removed = sum(status.startswith("D") for status, _ in changes)
        if added or removed:
            updates.append(f"文件范围：新增 {added} 个、删除 {removed} 个（共涉及 {len(changes)} 个文件）。")

    if not features:
        features.append("提交说明中未识别到明确标注的新功能；可结合本次代码差异补充对用户可见的能力。")
    if not updates:
        updates.append("未发现可归纳的行为调整；请按本次发布范围复核具体改动。")

    return {
        FEATURE: _unique(features),
        CHANGES: _unique(updates),
        NOTES: _upgrade_notes(changes, commits),
    }


def generate_upgrade_guide(
    repo_path: str | Path,
    from_ref: str,
    to_ref: str,
    project_name: str | None = None,
    selected_commits: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """读取 Git 版本范围或指定提交集，整理三段式中文升级指南。"""
    from_commit = _resolve(repo_path, from_ref)
    to_commit = _resolve(repo_path, to_ref)
    if from_commit == to_commit:
        raise ValueError("起始版本和目标版本指向同一个提交，无法生成升级指南")
    is_ancestor = True
    try:
        _git(repo_path, "merge-base", "--is-ancestor", from_commit, to_commit)
    except ValueError as error:
        if selected_commits is None:
            raise ValueError("起始版本必须早于目标版本，且目标版本必须包含起始版本的历史") from error
        is_ancestor = False

    if selected_commits is None:
        commits = _read_commits(repo_path, f"{from_commit}..{to_commit}")
        changes = _read_changes(repo_path, from_commit, to_commit)
    else:
        commits = [
            {
                "hash": str(commit.get("hash") or commit.get("source_hash") or "").strip(),
                "short_hash": str(commit.get("short_hash") or "").strip(),
                "subject": str(commit.get("subject", "")).strip(),
                "body": str(commit.get("body", "")).strip(),
                "breaking_change": commit.get("breaking_change") is True,
                "breaking_description": (
                    str(commit.get("breaking_description") or "").strip()
                    or _extract_breaking_description(str(commit.get("body", "")))
                ),
                "migration_steps": (
                    str(commit.get("migration_steps") or "").strip()
                    or _extract_labeled_text(
                        str(commit.get("body", "")), _MIGRATION_LABEL_PATTERN
                    )
                ),
            }
            for commit in selected_commits
        ]
        if is_ancestor:
            # 在线性范围内，沿用所选提交的文件，避免排除提交后仍把其文件带入说明。
            selected_paths: set[str] = set()
            for commit in selected_commits:
                files = commit.get("files", ())
                if not isinstance(files, Sequence) or isinstance(files, (str, bytes)):
                    continue
                selected_paths.update(
                    str(file_path) for file_path in files if isinstance(file_path, str) and file_path
                )
            changes = [("M", path) for path in sorted(selected_paths)]
        else:
            # 分叉范围无法构造线性版本链，文件概览采用两端树的实际净差异。
            changes = _read_changes(repo_path, from_commit, to_commit)
    edges = _version_edges(repo_path, from_ref, to_ref, from_commit, to_commit) if is_ancestor else []
    versions: list[dict[str, Any]] = []
    selected_hashes = {
        str(commit.get("hash") or commit.get("short_hash") or "").strip()
        for commit in selected_commits or ()
    }
    for (previous_ref, previous_commit), (version_ref, version_commit) in zip(edges, edges[1:]):
        if selected_commits is None:
            version_commits = _read_commits(repo_path, f"{previous_commit}..{version_commit}")
            version_changes = _read_changes(repo_path, previous_commit, version_commit)
        else:
            all_version_commits = _read_commits(repo_path, f"{previous_commit}..{version_commit}")
            version_hashes = {commit["hash"] for commit in all_version_commits}
            chosen_hashes = {
                full_hash
                for full_hash in version_hashes
                if any(full_hash.startswith(selected_hash) for selected_hash in selected_hashes if selected_hash)
            }
            version_commits = [
                commit
                for commit in commits
                if any(full_hash.startswith(commit["hash"]) for full_hash in chosen_hashes)
            ]
            chosen_paths: set[str] = set()
            for commit in selected_commits:
                selected_hash = str(commit.get("hash") or commit.get("short_hash") or "").strip()
                if not selected_hash or not any(full_hash.startswith(selected_hash) for full_hash in chosen_hashes):
                    continue
                files = commit.get("files", ())
                if isinstance(files, Sequence) and not isinstance(files, (str, bytes)):
                    chosen_paths.update(path for path in files if isinstance(path, str) and path)
            version_changes = [("M", path) for path in sorted(chosen_paths)]

        versions.append(
            {
                "name": _display_ref(version_ref),
                "from_ref": previous_ref,
                "to_ref": version_ref,
                "sections": _build_sections(version_changes, version_commits),
            }
        )

    project = project_name.strip() if project_name and project_name.strip() else Path(repo_path).resolve().name
    return {
        "project": project,
        "from_ref": from_ref,
        "to_ref": to_ref,
        "sections": _build_sections(changes, commits),
        "versions": versions,
    }


def render_markdown(guide: dict[str, Any]) -> str:
    """将指南渲染成便于发布和复制的 Markdown。"""
    from_ref = _display_ref(guide["from_ref"])
    to_ref = _display_ref(guide["to_ref"])
    lines = [f"# {guide['project']} 升级指南：{from_ref} → {to_ref}", ""]
    versions = guide.get("versions") or []
    if versions:
        for version in versions:
            if lines[-1] != "":
                lines.append("")
            lines.extend((f"## {version['name']}", "", f"升级路径：`{_display_ref(version['from_ref'])}` → `{_display_ref(version['to_ref'])}`"))
            for title in (FEATURE, CHANGES, NOTES):
                lines.extend(("", f"### {title}", ""))
                lines.extend(f"- {item}" for item in version["sections"][title])
    else:
        lines.append(f"对比版本：`{from_ref}` → `{to_ref}`")
        for title in (FEATURE, CHANGES, NOTES):
            lines.extend(["", f"## {title}", ""])
            lines.extend(f"- {item}" for item in guide["sections"][title])
    return "\n".join(lines).rstrip() + "\n"


_MANUAL_GUIDE_FIELDS = (
    "applicable_versions",
    "preparation",
    "config_before",
    "config_after",
    "recovery",
)


def normalize_manual_guide(guide: Mapping[str, Any] | None) -> dict[str, Any]:
    """整理草稿中手写的升级指南字段，保持步骤顺序且不补写内容。"""
    source = guide if isinstance(guide, Mapping) else {}

    def text_field(value: Any) -> str:
        return value.strip() if isinstance(value, str) else ""

    normalized: dict[str, Any] = {
        field: text_field(source.get(field)) for field in _MANUAL_GUIDE_FIELDS
    }
    raw_steps = source.get("steps", ())
    steps: list[dict[str, str]] = []
    if isinstance(raw_steps, Sequence) and not isinstance(raw_steps, (str, bytes)):
        for raw_step in raw_steps:
            if not isinstance(raw_step, Mapping):
                continue
            step = {
                field: text_field(raw_step.get(field))
                for field in ("title", "description", "command")
            }
            if any(step.values()):
                steps.append(step)
    normalized["steps"] = steps
    return normalized


def _markdown_fence(content: str) -> str:
    """选择长于正文中反引号序列的代码围栏。"""
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", content)), default=0)
    return "`" * max(3, longest + 1)


def render_manual_guide(guide: Mapping[str, Any] | None) -> str:
    """将维护者填写的升级指南渲染为独立 Markdown 章节。"""
    normalized = normalize_manual_guide(guide)
    applicable = normalized["applicable_versions"]
    preparation = normalized["preparation"]
    config_before = normalized["config_before"]
    config_after = normalized["config_after"]
    steps = normalized["steps"]
    recovery = normalized["recovery"]
    if not any((applicable, preparation, config_before, config_after, steps, recovery)):
        return ""

    lines = ["## 升级指南", ""]
    if applicable:
        lines.extend(("### 适用版本", "", applicable, ""))
    if preparation:
        lines.extend(("### 前置准备", "", preparation, ""))
    if config_before or config_after:
        lines.extend(("### 配置变更示例", ""))
        for title, content in (("修改前", config_before), ("修改后", config_after)):
            if content:
                fence = _markdown_fence(content)
                lines.extend((f"#### {title}", "", f"{fence}text", content, fence, ""))
    if steps:
        lines.extend(("### 升级步骤", ""))
        for index, step in enumerate(steps, start=1):
            title = step["title"] or f"第 {index} 步"
            lines.extend((f"#### {index}. {title}", ""))
            if step["description"]:
                lines.extend((step["description"], ""))
            if step["command"]:
                fence = _markdown_fence(step["command"])
                lines.extend((f"{fence}bash", step["command"], fence, ""))
    if recovery:
        lines.extend(("### 恢复方法", "", recovery, ""))
    return "\n".join(lines).rstrip() + "\n"
