"""Git 标签或任意引用之间的差异比较。

该模块只调用本地 Git，不缓存仓库状态。比较结果同时提供提交、作者和
变更文件三个维度，网页和命令行入口可以直接把结果交给版本说明草稿流程。
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
import subprocess

from ..core import classify_commits, collect_commits


class RefCompareError(ValueError):
    """Git 引用无法解析或差异范围无效。"""


def _repo_path(repo: str | Path) -> Path:
    path = Path(repo).expanduser().resolve()
    if not path.is_dir():
        raise RefCompareError(f"Git 仓库路径不存在：{path}")
    return path


def _run_git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode:
        message = result.stderr.strip() or "Git 命令执行失败"
        raise RefCompareError(message)
    return result.stdout


def resolve_ref(repo: str | Path, ref: str) -> str:
    """解析标签、分支或提交为完整提交哈希。"""
    path = _repo_path(repo)
    value = str(ref or "").strip()
    if not value:
        raise RefCompareError("请选择有效的 Git 标签、分支或提交")
    result = subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "rev-parse",
            "--verify",
            "--end-of-options",
            f"{value}^{{commit}}",
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="ascii",
        errors="replace",
    )
    if result.returncode:
        detail = result.stderr.strip() or "Git 引用不存在"
        raise RefCompareError(f"无法在仓库中解析版本“{value}”：{detail}")
    return result.stdout.strip()


def _ref_kind(ref_name: str) -> str:
    if ref_name.startswith("refs/tags/"):
        return "tag"
    if ref_name.startswith("refs/heads/"):
        return "branch"
    return "ref"


def list_refs(repo: str | Path, include_commits: bool = True, recent_limit: int = 30) -> list[dict[str, Any]]:
    """列出本地标签、分支和近期提交，供选择器填充选项。

    返回项中的 ``ref`` 可直接传给 :func:`compare_refs`；标签和分支使用完整
    ``refs/...`` 名称，近期提交使用完整提交哈希。为兼容现有版本选择器，
    每项同时提供 ``kind`` 和 ``type`` 字段。
    """
    path = _repo_path(repo)
    output = _run_git(
        path,
        "for-each-ref",
        "--sort=-creatordate",
        "--format=%(refname)%00%(refname:short)%00%(creatordate:iso-strict)%00%(subject)",
        "refs/tags",
        "refs/heads",
    )
    refs: list[dict[str, Any]] = []
    seen_commit_refs: set[str] = set()
    for row in output.splitlines():
        fields = row.split("\0", 3)
        if len(fields) < 4 or not fields[0]:
            continue
        full_ref, short_name, date, subject = fields
        subject = subject.strip()
        try:
            commit = resolve_ref(path, full_ref)
        except RefCompareError:
            # 删除中的引用可能在 for-each-ref 和解析之间消失，忽略该条即可。
            continue
        kind = _ref_kind(full_ref)
        item = {
            "ref": full_ref,
            "name": short_name or full_ref,
            "label": short_name or full_ref,
            "kind": kind,
            "type": kind,
            "commit": commit,
            "short_hash": commit[:7],
            "date": date,
            "subject": subject,
        }
        refs.append(item)
        seen_commit_refs.add(commit)

    if include_commits and recent_limit > 0:
        recent = _run_git(
            path,
            "log",
            f"-n{int(recent_limit)}",
            "--format=%H%x00%h%x00%aI%x00%s",
        )
        for row in recent.splitlines():
            fields = row.split("\0", 3)
            if len(fields) < 4:
                continue
            commit, short_hash, date, subject = fields
            if not commit or commit in seen_commit_refs:
                continue
            refs.append(
                {
                    "ref": commit,
                    "name": f"{short_hash} · {subject.strip()}",
                    "label": f"{short_hash} · {subject.strip()}",
                    "kind": "commit",
                    "type": "commit",
                    "commit": commit,
                    "short_hash": short_hash,
                    "date": date,
                    "subject": subject.strip(),
                }
            )
            seen_commit_refs.add(commit)
    return refs


def list_tags(repo: str | Path) -> list[dict[str, Any]]:
    """仅列出本地 Git 标签。"""
    return [item for item in list_refs(repo, include_commits=False) if item["kind"] == "tag"]


def _range_files(repo: Path, from_commit: str, to_commit: str) -> OrderedDict[str, dict[str, Any]]:
    """读取两个提交之间的文件状态；结果按路径排序时再输出。"""
    output = _run_git(
        repo,
        "diff",
        "--find-renames",
        "--find-copies",
        "--name-status",
        "-z",
        from_commit,
        to_commit,
        "--",
    )
    fields = output.split("\0")
    files: OrderedDict[str, dict[str, Any]] = OrderedDict()
    index = 0
    while index < len(fields):
        status = fields[index]
        index += 1
        if not status:
            continue
        # 重命名/复制的记录带旧路径和新路径；对外以新路径为准。
        path_count = 2 if status[:1] in {"R", "C"} else 1
        paths = [item for item in fields[index : index + path_count] if item]
        index += path_count
        if not paths:
            continue
        current = paths[-1]
        entry: dict[str, Any] = {"path": current, "status": status}
        if len(paths) == 2:
            entry["old_path"] = paths[0]
        files[current] = entry
    return files


def _authors(commits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for commit in commits:
        author = str(commit.get("author", "")).strip()
        if not author:
            continue
        item = grouped.setdefault(author, {"author": author, "name": author, "commit_count": 0, "files": set()})
        item["commit_count"] += 1
        files = commit.get("files", ())
        if isinstance(files, Sequence) and not isinstance(files, (str, bytes)):
            item["files"].update(str(path) for path in files if path)
    return [
        {**item, "files": sorted(item["files"])}
        for item in sorted(grouped.values(), key=lambda value: (-int(value["commit_count"]), str(value["author"]).casefold()))
    ]


def compare_refs(
    repo: str | Path,
    from_ref: str,
    to_ref: str,
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """比较任意两个 Git 标签、分支或提交，返回可直接序列化的差异概览。

    差异范围遵循 Git ``from_ref..to_ref`` 语义：不包含起点、包含目标。提交
    顺序从旧到新；变更文件按目标路径排序，并保留关联提交、作者与文件状态。
    相同提交是合法的空范围，便于界面显示“没有变更”，交给草稿生成时再由
    ``generate_release_draft`` 提示无法发布空范围。
    """
    path = _repo_path(repo)
    start = str(from_ref or "").strip()
    end = str(to_ref or "").strip()
    if not start or not end:
        raise RefCompareError("请选择起始和目标 Git 标签或引用")
    from_commit = resolve_ref(path, start)
    to_commit = resolve_ref(path, end)
    commits = classify_commits(collect_commits(path, from_commit, to_commit), rules)
    for commit in commits:
        commit.pop("author_email", None)
        commit["changed_file_count"] = len(commit.get("files", ()))

    indexed_files = _range_files(path, from_commit, to_commit)
    # 文件概览只展示两端的净差异；期间改动后又回退的文件仍可在提交详情中查看。
    for entry in indexed_files.values():
        paths = {entry["path"], entry.get("old_path", entry["path"])}
        linked = [commit for commit in commits if paths.intersection(commit.get("files", ()))]
        entry["commits"] = linked
        entry["commit_hashes"] = [str(commit.get("hash", "")) for commit in linked if commit.get("hash")]
        entry["authors"] = sorted({str(commit.get("author", "")) for commit in linked if commit.get("author")})
        entry["commit_count"] = len(linked)

    files = [indexed_files[key] for key in sorted(indexed_files)]
    authors = _authors(commits)
    result = {
        "from_ref": start,
        "to_ref": end,
        "from_commit": from_commit,
        "to_commit": to_commit,
        "commits": commits,
        "files": files,
        "authors": authors,
        "author_names": [str(item["author"]) for item in authors],
        "commit_count": len(commits),
        "changed_file_count": len(files),
        "author_count": len(authors),
        "summary": {
            "from_ref": start,
            "to_ref": end,
            "commit_count": len(commits),
            "changed_file_count": len(files),
            "author_count": len(authors),
        },
    }
    return result


__all__ = [
    "RefCompareError",
    "resolve_ref",
    "list_refs",
    "list_tags",
    "compare_refs",
]
