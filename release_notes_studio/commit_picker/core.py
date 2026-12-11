"""从 Git 版本范围列出候选提交，并按用户选择生成提交子集。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..core import classify_commits, collect_commits
from ..reference_links import normalize_reference_links


def list_candidates(
    repo: str | Path,
    from_ref: str,
    to_ref: str,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """读取版本范围内的候选提交，附带变更文件数和默认分类。"""
    commits = classify_commits(collect_commits(repo, from_ref, to_ref), rules)
    for commit in commits:
        commit["changed_file_count"] = len(commit.get("files", ()))
    return commits


def select_commits(
    commits: Sequence[Mapping[str, Any]], selected_hashes: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """按提交哈希选择候选，保持 Git 历史顺序；None 表示全选，空序列表示全不选。"""
    if selected_hashes is None:
        return [dict(commit) for commit in commits]

    candidate_by_hash = {
        str(commit.get("hash", "")): commit
        for commit in commits
        if commit.get("hash")
    }
    selected = {str(commit_hash) for commit_hash in selected_hashes}
    unknown = selected - candidate_by_hash.keys()
    if unknown:
        raise ValueError("所选提交已不在当前版本范围内，请重新加载候选提交。")
    return [dict(commit) for commit in commits if str(commit.get("hash", "")) in selected]


def resolve_selected_commits(
    candidates: Sequence[Mapping[str, Any]],
    submitted_commits: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """校验网页提交的选择，并接纳条目文案、分类和参考链接编辑。

    哈希、作者、时间和变更文件等信息始终以当前版本范围中的 Git 结果为准，
    避免浏览器提交旧候选或伪造文件清单。标记为 manual 的人工条目会保留在末尾。
    """
    submitted_by_hash: dict[str, Mapping[str, Any]] = {}
    manual_commits: list[dict[str, Any]] = []
    for submitted in submitted_commits:
        if not isinstance(submitted, Mapping):
            raise ValueError("提交列表格式无效。")
        if submitted.get("manual"):
            manual = dict(submitted)
            manual["references"] = normalize_reference_links(manual.get("references"))
            manual_commits.append(manual)
            continue
        commit_hash = str(submitted.get("hash", "")).strip()
        if not commit_hash:
            raise ValueError("提交缺少 Git 哈希，请重新加载候选提交。")
        submitted_by_hash.setdefault(commit_hash, submitted)

    selected = select_commits(candidates, list(submitted_by_hash))
    merged: list[dict[str, Any]] = []
    for candidate in selected:
        submitted = submitted_by_hash[str(candidate["hash"])]
        commit = dict(candidate)
        for field in ("subject", "body", "category"):
            if field in submitted:
                value = submitted[field]
                if not isinstance(value, str):
                    raise ValueError(f"提交的 {field} 字段必须是字符串。")
                commit[field] = value
        if "references" in submitted:
            commit["references"] = normalize_reference_links(submitted["references"])
        merged.append(commit)

    return merged + manual_commits
