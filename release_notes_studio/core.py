"""Git 提交读取、分类与 Markdown 发布说明渲染。"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from .file_change_markdown import render_file_change_summary_markdown
from .reference_links import normalize_reference_links, render_reference_links


COMMIT_TYPE_CATEGORIES = {
    "feat": "新增功能",
    "fix": "修复",
    "perf": "性能优化",
    "maintenance": "维护",
    "other": "其他变更",
}

_FEATURE_PATTERN = re.compile(r"^(?:feat|feature)(?:\([^)]+\))?!?\s*[:：]", re.IGNORECASE)
_FIX_PATTERN = re.compile(r"^(?:fix|bugfix|hotfix)(?:\([^)]+\))?!?\s*[:：]", re.IGNORECASE)
_PERFORMANCE_PATTERN = re.compile(r"^perf(?:\([^)]+\))?!?\s*[:：]", re.IGNORECASE)
_MAINTENANCE_PATTERN = re.compile(
    r"^(?:docs?|chore|refactor|style|test|build|ci)(?:\([^)]+\))?!?\s*[:：]",
    re.IGNORECASE,
)
_FEATURE_WORDS = ("新增", "增加", "添加", "支持", "实现")
_FIX_WORDS = ("修复", "纠正", "解决", "修正")
_COMMIT_PREFIX = re.compile(
    r"^(?:feat(?:ure)?|fix|bugfix|hotfix|docs?|chore|refactor|perf|style|test|build|ci)"
    r"(?:\([^)]+\))?!?\s*[:：]\s*",
    re.IGNORECASE,
)
_BREAKING_HEADER_PATTERN = re.compile(
    r"^[A-Za-z][A-Za-z0-9-]*(?:\([^)]*\))?!\s*[:：]",
    re.IGNORECASE,
)
_BREAKING_FOOTER_PATTERN = re.compile(
    r"(?im)^[ \t]*BREAKING(?:[ \t]+|-)CHANGE[ \t]*[:：]",
)
_MIGRATION_LABEL_PATTERN = re.compile(
    r"(?im)^[ \t]*(?:迁移步骤|迁移说明|migration[ \t]+steps?|migration)[ \t]*[:：][ \t]*"
)
_FOOTER_LABEL_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9-]*(?:[ \t]+[A-Za-z][A-Za-z0-9-]*)*[ \t]*[:：]")
_INTERNAL_COMMIT_PREFIX = re.compile(
    r"^(?:docs?|chore|refactor|test|build|ci|style)(?:\([^)]+\))?!?\s*[:：]\s*",
    re.IGNORECASE,
)
_UPGRADE_NOTE_PATTERN = re.compile(
    r"兼容|不兼容|破坏性|breaking(?:\s+change)?|迁移|migration|升级|upgrade",
    re.IGNORECASE,
)


def _commit_type_from_subject(subject: str) -> str:
    if _FEATURE_PATTERN.match(subject):
        return "feat"
    if _FIX_PATTERN.match(subject):
        return "fix"
    if _PERFORMANCE_PATTERN.match(subject):
        return "perf"
    if _MAINTENANCE_PATTERN.match(subject):
        return "maintenance"
    if _COMMIT_PREFIX.match(subject):
        return "other"
    if any(word in subject for word in _FIX_WORDS):
        return "fix"
    if any(word in subject for word in _FEATURE_WORDS):
        return "feat"
    return "other"


def _has_breaking_change(subject: str, body: str) -> bool:
    """Return whether a commit uses a Conventional Commits breaking marker."""
    return bool(
        _BREAKING_HEADER_PATTERN.match(subject.strip())
        or _BREAKING_FOOTER_PATTERN.search(body)
    )


def _extract_labeled_text(body: str, pattern: re.Pattern[str]) -> str:
    """Return the first explicitly labeled body section and its continuations."""
    match = pattern.search(body)
    if not match:
        return ""

    remainder_lines = body[match.end() :].splitlines()
    if remainder_lines:
        section_lines = [remainder_lines[0].strip()]
        continuation_lines = remainder_lines[1:]
    else:
        section_lines = [""]
        continuation_lines = []

    for line in continuation_lines:
        if _BREAKING_FOOTER_PATTERN.match(line) or _MIGRATION_LABEL_PATTERN.match(line):
            break
        if _FOOTER_LABEL_PATTERN.match(line):
            break
        section_lines.append(line.rstrip())
    return "\n".join(section_lines).strip()


def _extract_breaking_description(body: str) -> str:
    """Return the text following an explicit Conventional Commits footer."""
    match = _BREAKING_FOOTER_PATTERN.search(body)
    if not match:
        return ""

    remainder = body[match.end() :]
    lines = remainder.splitlines()
    if not lines:
        return ""
    description_lines = [lines[0].strip()]
    for line in lines[1:]:
        if _MIGRATION_LABEL_PATTERN.match(line) or _BREAKING_FOOTER_PATTERN.match(line):
            break
        if _FOOTER_LABEL_PATTERN.match(line):
            break
        description_lines.append(line.rstrip())
    return "\n".join(description_lines).strip()


def _migration_steps_from_commit(commit: Mapping[str, Any], body: str) -> str:
    migration_steps = commit.get("migration_steps")
    if isinstance(migration_steps, str) and migration_steps.strip():
        return migration_steps.strip()
    return _extract_labeled_text(body, _MIGRATION_LABEL_PATTERN)


def _unstructured_breaking_body(
    body: str,
    breaking_description: str,
    migration_steps: str,
) -> str:
    unstructured_body = body
    represented_sections = (
        breaking_description,
        _extract_breaking_description(body),
        migration_steps,
        _extract_labeled_text(body, _MIGRATION_LABEL_PATTERN),
    )
    for section in represented_sections:
        if section:
            unstructured_body = unstructured_body.replace(section, "")
    unstructured_body = _BREAKING_FOOTER_PATTERN.sub("", unstructured_body)
    unstructured_body = _MIGRATION_LABEL_PATTERN.sub("", unstructured_body)
    return "\n".join(line for line in unstructured_body.splitlines() if line.strip()).strip()


def _render_migration_steps(migration_steps: str) -> list[str]:
    steps = [line.strip() for line in migration_steps.splitlines() if line.strip()]
    return [
        step if re.match(r"^\d+[.)、]\s+", step) else f"{index}. {step}"
        for index, step in enumerate(steps, start=1)
    ]


def _short_commit_hash(commit: Mapping[str, Any]) -> str:
    short_hash = str(commit.get("short_hash") or "").strip()
    if short_hash:
        return short_hash
    source_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
    return source_hash[:7]


def _github_ssh_hostname(hostname: str) -> str | None:
    hostname = hostname.strip().lower()
    if hostname == "github.com":
        return hostname
    if not hostname or not re.fullmatch(r"[a-z0-9._-]+", hostname):
        return None
    try:
        result = subprocess.run(
            ["ssh", "-G", hostname],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError:
        return None
    if result.returncode:
        return None
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        key, _, value = line.partition(" ")
        if key == "hostname" and value.strip().lower() == "github.com":
            return "github.com"
    return None


def _remote_web_base_url(remote_url: str) -> str | None:
    remote_url = remote_url.strip()
    if not remote_url or "\n" in remote_url or "\r" in remote_url:
        return None

    is_ssh_remote = False
    if "://" in remote_url:
        try:
            parsed = urlsplit(remote_url)
            hostname = parsed.hostname
        except ValueError:
            return None
        if (
            parsed.scheme.lower() not in {"http", "https", "ssh", "git"}
            or not hostname
            or not parsed.path
            or parsed.query
            or parsed.fragment
        ):
            return None
        is_ssh_remote = parsed.scheme.lower() == "ssh"
        path = parsed.path
    else:
        match = re.fullmatch(r"(?:[^@/:]+@)?([^/:]+):(.+)", remote_url)
        if not match:
            return None
        hostname, path = match.groups()
        is_ssh_remote = True

    if is_ssh_remote:
        hostname = _github_ssh_hostname(hostname)
    elif hostname.lower() != "github.com":
        return None
    if not hostname:
        return None
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    path = path.strip("/")
    if not path:
        return None
    return f"https://github.com/{quote(path, safe='/')}"


def _origin_web_base_url(repo_path: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "config", "--get", "remote.origin.url"],
            cwd=repo_path,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError:
        return None
    if result.returncode:
        return None
    remote_url = result.stdout.decode("utf-8", errors="replace").strip()
    return _remote_web_base_url(remote_url)


def collect_commits(repo: str | Path, from_tag: str, to_tag: str) -> list[dict[str, Any]]:
    """从旧到新读取 Git 版本范围：不包含起点，包含终点。"""
    repo_path = Path(repo).expanduser().resolve()
    if not repo_path.is_dir():
        raise ValueError(f"无法读取 Git 仓库“{repo_path}”：路径不存在或不是目录")
    try:
        repository_result = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            cwd=repo_path,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as error:
        raise ValueError(
            "无法读取 Git 仓库：未找到 Git 命令，请安装 Git 并确保 git 在 PATH 中可用"
        ) from error
    except OSError as error:
        raise ValueError(f"无法读取 Git 仓库“{repo_path}”：路径不可访问") from error
    if repository_result.returncode:
        raise ValueError(f"无法读取 Git 仓库“{repo_path}”：请确认目录是有效的 Git 仓库")
    remote_base_url = _origin_web_base_url(repo_path)
    if not to_tag:
        raise ValueError("请指定目标 Git 标签或版本")
    resolved: dict[str, str] = {}
    for ref in (from_tag, to_tag):
        if not ref or ref in resolved:
            continue
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
            cwd=repo_path,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if result.returncode:
            raise ValueError(f"无法在仓库中解析版本“{ref}”，请检查标签或提交是否存在")
        resolved[ref] = result.stdout.decode("ascii").strip()
    range_spec = f"{resolved[from_tag]}..{resolved[to_tag]}" if from_tag else resolved[to_tag]
    result = subprocess.run(
        [
            "git",
            "log",
            "-z",
            "--reverse",
            "--no-show-signature",
            "--encoding=UTF-8",
            "--format=%H%x00%an%x00%ae%x00%aI%x00%s%x00%b",
            range_spec,
            "--",
        ],
        cwd=repo_path,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    fields = result.stdout.decode("utf-8", errors="replace").split("\0")
    commits: list[dict[str, Any]] = []
    for index in range(0, len(fields) - 1, 6):
        commit_hash, author, author_email, date, subject, body = fields[index : index + 6]
        if not commit_hash:
            continue
        changed_files_result = subprocess.run(
            [
                "git",
                "diff-tree",
                "--no-commit-id",
                "--name-only",
                "--root",
                "-r",
                "-m",
                "-z",
                commit_hash,
            ],
            cwd=repo_path,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        changed_files = sorted(
            set(changed_files_result.stdout.decode("utf-8", errors="replace").split("\0")) - {""}
        )
        file_changes_result = subprocess.run(
            [
                "git",
                "diff-tree",
                "--no-commit-id",
                "--name-status",
                "--find-renames",
                "--find-copies",
                "--root",
                "-r",
                "-m",
                "-z",
                commit_hash,
            ],
            cwd=repo_path,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        file_changes = _parse_file_change_status(file_changes_result.stdout)
        modules = sorted({file_path.split("/", 1)[0] if "/" in file_path else "根目录" for file_path in changed_files})
        commit = {
            "hash": commit_hash,
            "short_hash": commit_hash[:7],
            "author": author,
            "author_email": author_email,
            "date": date,
            "subject": subject,
            "body": body.strip(),
            "breaking_change": _has_breaking_change(subject, body),
            "breaking_description": _extract_breaking_description(body),
            "migration_steps": _extract_labeled_text(body, _MIGRATION_LABEL_PATTERN),
            "files": changed_files,
            "file_changes": file_changes,
            "module": "、".join(modules),
        }
        if remote_base_url:
            commit["commit_url"] = f"{remote_base_url}/commit/{commit_hash}"
        commits.append(commit)
    return commits


def _decode_git_path(value: bytes) -> str:
    """Decode a NUL-delimited Git path without failing on unusual filenames."""
    return value.decode("utf-8", errors="replace")


def _parse_file_change_status(output: bytes) -> list[dict[str, Any]]:
    """Parse NUL-delimited ``git diff-tree --name-status`` records."""
    records = output.split(b"\0")
    changes: list[dict[str, Any]] = []
    index = 0
    while index < len(records):
        status_bytes = records[index]
        index += 1
        if not status_bytes:
            continue
        status = status_bytes.decode("ascii", errors="replace")
        if not status:
            continue

        path_count = 2 if status[0] in {"R", "C"} else 1
        if index + path_count > len(records):
            break
        paths = records[index : index + path_count]
        index += path_count
        if any(not path for path in paths):
            continue

        if path_count == 2:
            old_path, path = (_decode_git_path(value) for value in paths)
        else:
            old_path = None
            path = _decode_git_path(paths[0])
        changes.append({"status": status, "path": path, "old_path": old_path})
    return changes


def _worktree_change_kind(status_code: str, path: str) -> str:
    """Return a stable change kind for a porcelain status code."""
    if status_code == "??":
        return "untracked"
    if "U" in status_code:
        return "conflicted"
    if "R" in status_code:
        return "renamed"
    if "C" in status_code:
        return "copied"
    if "D" in status_code:
        return "deleted"
    if "A" in status_code:
        return "added"
    if "M" in status_code:
        return "modified"
    # Git can expose an otherwise unknown porcelain code for a future status
    # kind. Keeping that code available lets callers still render the entry.
    return "changed" if path else "unknown"


def _worktree_change_state(status_code: str) -> str:
    if status_code == "??":
        return "untracked"
    if "U" in status_code:
        return "conflicted"
    staged = len(status_code) > 0 and status_code[0] != " "
    unstaged = len(status_code) > 1 and status_code[1] != " "
    if staged and unstaged:
        return "staged_and_unstaged"
    if staged:
        return "staged"
    if unstaged:
        return "unstaged"
    return "unchanged"


def _parse_worktree_status(output: bytes) -> list[dict[str, Any]]:
    """Parse ``git status --porcelain=v1 -z`` records.

    With ``-z``, Git emits the new path followed by the old path for rename
    and copy records. The parser keeps both paths so callers can explain the
    complete change while using the new path as the primary entry path.
    """
    records = output.split(b"\0")
    parsed: list[dict[str, Any]] = []
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        if len(record) < 3 or record[2:3] != b" ":
            # Porcelain v1 reserves the first two bytes for X/Y and one byte
            # for the separator. Ignore malformed records rather than turning
            # a valid status response into an unusable release draft.
            continue
        status_code = record[:2].decode("ascii", errors="replace")
        path = _decode_git_path(record[3:])
        old_path = None
        if "R" in status_code or "C" in status_code:
            if index < len(records) and records[index]:
                old_path = _decode_git_path(records[index])
                index += 1
        parsed.append(
            {
                "status_code": status_code,
                "path": path,
                "old_path": old_path,
            }
        )
    return parsed


def _worktree_head_metadata(repo_path: Path, head_hash: str) -> dict[str, str]:
    """Read optional metadata from HEAD while keeping the HEAD hash required."""
    result = subprocess.run(
        [
            "git",
            "show",
            "-s",
            "--format=%an%x00%ae%x00%aI%x00%s%x00%b",
            head_hash,
        ],
        cwd=repo_path,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode:
        return {}
    fields = result.stdout.decode("utf-8", errors="replace").split("\0")
    values = fields + [""] * (5 - len(fields))
    return {
        "author": values[0],
        "author_email": values[1],
        "date": values[2],
        "head_subject": values[3],
        "head_body": values[4].strip(),
    }


def collect_worktree_changes(repo: str | Path) -> list[dict[str, Any]]:
    """读取当前 Git 工作树相对于 ``HEAD`` 的未提交变更。

    返回的每个条目对应一个受影响路径，包含暂存、未暂存和未跟踪状态，
    并保留 ``HEAD`` 的完整哈希。条目字段与 :func:`collect_commits` 兼容，
    因此可以直接交给 ``classify_commits``、路径筛选和 Markdown 渲染函数。
    干净工作树返回空列表。
    """
    repo_path = Path(repo).expanduser().resolve()
    if not repo_path.is_dir():
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：路径不存在或不是目录")

    try:
        repository_result = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            cwd=repo_path,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as error:
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：路径不可访问") from error
    if repository_result.returncode:
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：请确认目录是有效的 Git 仓库")

    # Status paths are relative to the current directory. Use the repository
    # root so nested ``repo`` arguments still produce repository-relative paths.
    root_result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=repo_path,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if root_result.returncode:
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：无法确定仓库根目录")
    # ``rev-parse`` terminates the path with a newline. Remove only that
    # record terminator so a repository directory whose name starts or ends
    # with whitespace remains addressable.
    root_text = root_result.stdout.decode("utf-8", errors="replace").rstrip("\r\n")
    root_path = Path(root_text).expanduser().resolve() if root_text else repo_path

    head_result = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", "HEAD^{commit}"],
        cwd=root_path,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if head_result.returncode:
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：当前仓库没有 HEAD 提交")
    head_hash = head_result.stdout.decode("ascii", errors="replace").strip()
    if not head_hash:
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：无法解析 HEAD 提交")

    try:
        status_result = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all", "-z"],
            cwd=root_path,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as error:
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”：Git 命令不可用") from error
    except subprocess.CalledProcessError as error:
        details = error.stderr.decode("utf-8", errors="replace").strip()
        suffix = f"：{details}" if details else ""
        raise ValueError(f"无法读取 Git 工作树“{repo_path}”{suffix}") from error

    statuses = _parse_worktree_status(status_result.stdout)
    if not statuses:
        return []

    head_metadata = _worktree_head_metadata(root_path, head_hash)
    entries: list[dict[str, Any]] = []
    for status in statuses:
        status_code = str(status["status_code"])
        path = str(status["path"])
        old_path = status.get("old_path")
        old_path = str(old_path) if isinstance(old_path, str) and old_path else None
        state = _worktree_change_state(status_code)
        kind = _worktree_change_kind(status_code, path)
        files = [path]
        if old_path and old_path not in files:
            files.append(old_path)
        identity_path = f"{old_path}\0{path}" if old_path else path
        worktree_hash = f"worktree:{head_hash}:{status_code}:{identity_path}"
        module_names = sorted(
            {
                file_path.split("/", 1)[0] if "/" in file_path else "根目录"
                for file_path in files
                if file_path
            }
        )
        if state == "staged":
            state_label = "已暂存"
        elif state == "unstaged":
            state_label = "未暂存"
        elif state == "untracked":
            state_label = "未跟踪"
        elif state == "staged_and_unstaged":
            state_label = "已暂存且有未暂存修改"
        elif state == "conflicted":
            state_label = "冲突"
        else:
            state_label = state
        subject = f"工作树变更：{path}"
        body_lines = [
            f"状态：{state_label}",
            f"变更类型：{kind}",
            f"HEAD：{head_hash}",
        ]
        if old_path:
            body_lines.insert(1, f"原路径：{old_path}")
        entry = {
            "hash": worktree_hash,
            "source_hash": head_hash,
            "short_hash": "工作树",
            "source": "worktree",
            "source_type": "worktree",
            "source_ref": "HEAD",
            "head": head_hash,
            "head_hash": head_hash,
            "head_short_hash": head_hash[:7],
            "status": state,
            "status_code": status_code,
            "index_status": status_code[0],
            "worktree_status": status_code[1],
            "staged": status_code[0] != " " and status_code != "??",
            "unstaged": status_code[1] != " " and status_code != "??",
            "untracked": status_code == "??",
            "change_type": kind,
            "path": path,
            "old_path": old_path,
            "files": sorted(set(files)),
            "module": "、".join(module_names),
            "subject": subject,
            "body": "\n".join(body_lines),
            "breaking_change": False,
            **head_metadata,
        }
        entries.append(entry)
    return entries


def group_changed_files(commits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """按文件所在目录归组，并保留修改该文件的提交。"""
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for commit in commits:
        files = commit.get("files", ())
        if not isinstance(files, Sequence) or isinstance(files, (str, bytes)):
            continue
        commit_data = dict(commit)
        for file_path in files:
            if not isinstance(file_path, str) or not file_path:
                continue
            directory = file_path.rpartition("/")[0] or "根目录"
            file_commits = grouped.setdefault(directory, {}).setdefault(file_path, [])
            commit_hash = str(commit_data.get("hash", ""))
            if not commit_hash or all(str(item.get("hash", "")) != commit_hash for item in file_commits):
                file_commits.append(commit_data)

    return [
        {
            "directory": directory,
            "files": [
                {"path": file_path, "commits": grouped[directory][file_path]}
                for file_path in sorted(grouped[directory])
            ],
        }
        for directory in sorted(grouped)
    ]


def classify_commit(
    commit: Mapping[str, Any],
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """按首条匹配的自定义正则规则或默认提交前缀确定分类。"""
    classified = dict(commit)
    subject = str(classified.get("subject", "")).strip()
    body = str(classified.get("body", ""))
    message = "\n".join((subject, body))
    classified["type"] = _commit_type_from_subject(subject)
    classified["breaking_change"] = (
        _has_breaking_change(subject, body)
        or classified.get("breaking_change") is True
    )
    if not str(classified.get("breaking_description") or "").strip():
        classified["breaking_description"] = _extract_breaking_description(body)
    classified["migration_steps"] = _migration_steps_from_commit(classified, body)

    if isinstance(rules, Mapping):
        rule_items = ({"pattern": pattern, "category": category} for pattern, category in rules.items())
    else:
        rule_items = rules or ()
    for rule in rule_items:
        if not isinstance(rule, Mapping):
            raise ValueError("分类规则数组中的每项都必须是包含 pattern 和 category 的对象")
        pattern = rule.get("pattern", "")
        category = rule.get("category", "")
        if not isinstance(pattern, str) or not isinstance(category, str):
            raise ValueError("分类规则的 pattern 和 category 必须是字符串")
        try:
            matches = bool(pattern and category and re.search(pattern, message, re.IGNORECASE))
        except re.error as error:
            raise ValueError(f"无效的分类正则表达式 {pattern!r}：{error}") from error
        if matches:
            classified["category"] = category
            return classified

    classified["category"] = COMMIT_TYPE_CATEGORIES[classified["type"]]
    return classified


def classify_commits(
    commits: Sequence[Mapping[str, Any]],
    rules: Sequence[Mapping[str, str]] | Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """分类一组提交，并保留原始字段以供页面筛选与编辑。"""
    return [classify_commit(commit, rules) for commit in commits]


def filter_commits_by_type(
    commits: Sequence[Mapping[str, Any]],
    types: Iterable[str],
) -> list[Mapping[str, Any]]:
    """按规范类型键筛选已分类提交，并保留提交原有顺序。"""
    try:
        selected_types = set(types)
        categories = {COMMIT_TYPE_CATEGORIES[type_key] for type_key in selected_types}
    except KeyError as error:
        raise ValueError(f"未知提交类型“{error.args[0]}”") from error
    return [
        commit
        for commit in commits
        if (
            commit.get("type") in selected_types
            if "type" in commit
            else commit.get("category") in categories
        )
    ]


def _normalize_commit_paths(paths: Iterable[str] | str | None) -> tuple[str, ...]:
    if paths is None:
        return ()
    if isinstance(paths, str):
        path_values = (paths,)
    elif isinstance(paths, Iterable):
        path_values = paths
    else:
        raise ValueError("路径筛选必须是文本或文本列表。")

    normalized: list[str] = []
    root_scope = False
    for path in path_values:
        if not isinstance(path, str):
            raise ValueError("路径筛选中的每项都必须是文本。")
        path = path.strip()
        if not path:
            raise ValueError("目录筛选路径不能为空。")
        if (
            "\x00" in path
            or "\\" in path
            or path.startswith("/")
            or re.match(r"^[a-z]:", path, re.IGNORECASE)
        ):
            raise ValueError("路径筛选必须是安全的仓库相对路径。")

        segments = [segment for segment in path.split("/") if segment not in {"", "."}]
        if ".." in segments:
            raise ValueError("路径筛选不能包含“..”路径段。")
        if not segments:
            root_scope = True
            continue
        normalized_path = "/".join(segments)
        if normalized_path not in normalized:
            normalized.append(normalized_path)

    if root_scope:
        return ()
    return tuple(normalized)


def filter_commits_by_paths(
    commits: Sequence[Mapping[str, Any]],
    paths: Iterable[str] | str | None,
) -> list[Mapping[str, Any]]:
    """按仓库相对目录筛选提交；匹配任一路径时仅保留该提交一次。"""
    selected_paths = _normalize_commit_paths(paths)
    if not selected_paths:
        return list(commits)

    filtered: list[Mapping[str, Any]] = []
    for commit in commits:
        file_changes = commit.get("file_changes")
        if isinstance(file_changes, Sequence) and not isinstance(file_changes, (str, bytes)):
            file_paths = []
            for change in file_changes:
                if not isinstance(change, Mapping):
                    continue
                file_paths.extend(
                    path
                    for path in (change.get("old_path"), change.get("path"))
                    if isinstance(path, str)
                )
        else:
            files = commit.get("files", ())
            if not isinstance(files, Sequence) or isinstance(files, (str, bytes)):
                continue
            file_paths = [file_path for file_path in files if isinstance(file_path, str)]
        if any(
            any(
                file_path == selected_path
                or file_path.startswith(f"{selected_path}/")
                for selected_path in selected_paths
            )
            for file_path in file_paths
        ):
            filtered.append(commit)
    return filtered


def file_change_summary(
    commits: Sequence[Mapping[str, Any]],
    selected_paths: Iterable[str] | str | None = None,
) -> list[dict[str, Any]]:
    """Group commit-aware file-change events into added, modified, and deleted paths.

    New commit records use ``file_changes`` with Git name-status events. Older
    records that contain only ``files`` are kept usable by treating those paths
    as modifications.
    """
    groups: dict[str, list[dict[str, Any]]] = {
        "新增": [],
        "修改": [],
        "删除": [],
    }
    path_scopes = _normalize_commit_paths(selected_paths)

    for commit in commits:
        file_changes = commit.get("file_changes")
        if isinstance(file_changes, Sequence) and not isinstance(file_changes, (str, bytes)):
            source_changes = file_changes
        else:
            files = commit.get("files", ())
            source_changes = (
                [{"status": "M", "path": path, "old_path": None} for path in files]
                if isinstance(files, Sequence) and not isinstance(files, (str, bytes))
                else ()
            )

        source_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
        short_hash = _short_commit_hash(commit)
        commit_url = str(commit.get("commit_url") or "").strip()
        subject = str(commit.get("subject") or "").strip()
        seen_paths: set[str] = set()

        for source_change in source_changes:
            if not isinstance(source_change, Mapping):
                continue
            status = str(source_change.get("status") or "").strip()
            path = source_change.get("path")
            if not status or not isinstance(path, str) or not path or path in seen_paths:
                continue
            old_path = source_change.get("old_path")
            if not isinstance(old_path, str) or not old_path:
                old_path = None
            if path_scopes and not any(
                candidate == selected_path or candidate.startswith(f"{selected_path}/")
                for candidate in (path, old_path)
                if candidate
                for selected_path in path_scopes
            ):
                continue

            seen_paths.add(path)
            category = (
                "新增"
                if status.startswith(("A", "C"))
                else "删除"
                if status.startswith("D")
                else "修改"
            )
            change = {
                "status": status,
                "path": path,
                "old_path": old_path,
                "hash": source_hash,
                "short_hash": short_hash,
                "subject": subject,
            }
            if commit_url:
                change["commit_url"] = commit_url
            groups[category].append(change)

    return [
        {"category": category, "count": len(changes), "changes": changes}
        for category, changes in groups.items()
    ]


def _components_for_commit(commit: Mapping[str, Any]) -> tuple[str, ...]:
    files = commit.get("files", ())
    if not isinstance(files, Sequence) or isinstance(files, (str, bytes)):
        return ("未归类组件",)

    components: set[str] = set()
    for file_path in files:
        if not isinstance(file_path, str) or not file_path.strip():
            continue
        segments = [
            segment
            for segment in file_path.strip().replace("\\", "/").split("/")
            if segment not in {"", "."}
        ]
        if not segments:
            continue
        components.add(segments[0] if len(segments) > 1 else "仓库根目录")
    return tuple(sorted(components)) or ("未归类组件",)


def _group_commits_by_component(
    commits: Sequence[Mapping[str, Any]],
) -> dict[str, list[Mapping[str, Any]]]:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for commit in commits:
        for component in _components_for_commit(commit):
            grouped.setdefault(component, []).append(commit)
    return {component: grouped[component] for component in sorted(grouped)}


def render_commit_summary(
    commits: Sequence[Mapping[str, Any]],
    *,
    link_sources: bool = False,
    group_by_component: bool = False,
) -> str:
    """按固定分类顺序渲染简洁的提交摘要，不修改原始提交字段。"""
    categories = ("新增功能", "修复", "性能优化", "维护变更", "其他变更")
    component_groups = (
        _group_commits_by_component(commits)
        if group_by_component
        else {"": list(commits)}
    )

    lines: list[str] = []
    for component, component_commits in component_groups.items():
        if group_by_component:
            lines.extend((f"## {component}", ""))
        grouped: dict[str, list[Mapping[str, Any]]] = {category: [] for category in categories}
        for commit in component_commits:
            category = str(commit.get("category") or "其他变更")
            if category == "维护":
                category = "维护变更"
            if category not in grouped:
                category = "其他变更"
            grouped[category].append(commit)

        for category in categories:
            items = grouped[category]
            if not items:
                continue
            heading = "###" if group_by_component else "##"
            lines.extend((f"{heading} {category}", ""))
            for commit in items:
                raw_subject = str(commit.get("subject", "")).strip()
                subject = _COMMIT_PREFIX.sub("", raw_subject).strip() or raw_subject or "（无提交说明）"
                short_hash = str(commit.get("short_hash") or "").strip()
                if not short_hash:
                    source_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
                    short_hash = source_hash[:7]
                commit_url = str(commit.get("commit_url") or "").strip()
                source_reference = (
                    f"[{short_hash}]({commit_url})"
                    if link_sources and short_hash and commit_url
                    else f"`{short_hash}`"
                )
                suffix = f" ({source_reference})" if short_hash else ""
                lines.append(f"- {subject}{suffix}")
            lines.append("")

    if not lines:
        return "（没有提交。）\n"
    return "\n".join(lines).rstrip() + "\n"


def render_markdown(
    title: str,
    commits: Sequence[Mapping[str, Any]],
    include_other: bool = True,
    include_empty_categories: bool = False,
    endpoint_history: Sequence[Mapping[str, Any]] = (),
    group_by_component: bool = False,
    selected_paths: Iterable[str] | str | None = None,
    include_file_change_summary: bool = True,
) -> str:
    """按分类将已选提交渲染为可编辑的 Markdown 草稿。"""
    if group_by_component:
        lines = [f"# {title}", ""]
        for component, component_commits in _group_commits_by_component(commits).items():
            section = render_markdown(
                title,
                component_commits,
                include_other=include_other,
                include_empty_categories=include_empty_categories,
                endpoint_history=endpoint_history,
                include_file_change_summary=False,
            )
            section_lines = section.splitlines()
            overview_index = next(
                (
                    index
                    for index, line in enumerate(section_lines[2:], start=2)
                    if line == "## 文件变更概览"
                ),
                len(section_lines),
            )
            category_lines = section_lines[2:overview_index]
            lines.extend((f"## {component}", ""))
            lines.extend(
                f"### {line[3:]}" if line.startswith("## ") else line
                for line in category_lines
            )
            lines.append("")
        if include_file_change_summary:
            file_change_commits = [
                commit
                for commit in commits
                if include_other or str(commit.get("category") or "其他变更") != "其他变更"
            ]
            file_change_markdown = render_file_change_summary_markdown(
                file_change_commits,
                selected_paths,
            )
            if file_change_markdown:
                lines.extend(file_change_markdown.rstrip().splitlines())
        return "\n".join(lines).rstrip() + "\n"

    categories = ["新增功能", "修复", "性能优化", "维护", "其他变更"]
    grouped: dict[str, list[Mapping[str, Any]]] = {category: [] for category in categories}
    for commit in commits:
        category = str(commit.get("category") or "其他变更")
        if category == "其他变更" and not include_other:
            continue
        grouped.setdefault(category, []).append(commit)

    visible_commits = [commit for items in grouped.values() for commit in items]
    visible_by_hash = {
        str(commit.get("hash") or commit.get("source_hash") or "").lower(): commit
        for commit in visible_commits
        if str(commit.get("hash") or commit.get("source_hash") or "").strip()
    }
    history_by_hash = {
        str(commit.get("hash") or commit.get("source_hash") or "").lower(): commit
        for commit in endpoint_history
        if str(commit.get("hash") or commit.get("source_hash") or "").strip()
    }
    exact_reverts_by_target: dict[str, list[Mapping[str, Any]]] = {}
    for commit in visible_commits:
        entry_hash = str(commit.get("hash") or commit.get("source_hash") or "").lower()
        revert = commit.get("revert")
        if not isinstance(revert, Mapping):
            continue
        source_hash = str(revert.get("source_hash") or "").lower()
        target_hash = str(revert.get("target_hash") or "").lower()
        if (
            revert.get("status") == "exact_in_range"
            and revert.get("target_in_range") is True
            and revert.get("can_confirm_bidirectional") is True
            and source_hash == entry_hash
            and target_hash in visible_by_hash
            and commit.get("is_merge") is not True
            and visible_by_hash[target_hash].get("is_merge") is not True
        ):
            exact_reverts_by_target.setdefault(target_hash, []).append(commit)

    revoked_hashes = {
        target_hash
        for target_hash in exact_reverts_by_target
    }
    revoked_hashes.update(
        str(revert_commit.get("hash") or revert_commit.get("source_hash") or "").lower()
        for revert_commits in exact_reverts_by_target.values()
        for revert_commit in revert_commits
    )
    revoked_commits = [
        commit
        for commit in visible_commits
        if str(commit.get("hash") or commit.get("source_hash") or "").lower()
        in revoked_hashes
    ]
    if revoked_commits:
        for category, items in grouped.items():
            grouped[category] = [
                commit
                for commit in items
                if str(commit.get("hash") or commit.get("source_hash") or "").lower()
                not in revoked_hashes
            ]
        grouped["已撤销变更"] = revoked_commits

    def render_commit_reference(commit: Mapping[str, Any]) -> str:
        source_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
        short_hash = str(commit.get("short_hash") or source_hash[:7]).strip()
        commit_url = str(commit.get("commit_url") or "").strip()
        if short_hash and commit_url:
            return f"[{short_hash}]({commit_url})"
        return f"`{short_hash}`" if short_hash else "（未知提交）"

    def render_chain_reference(commit_hash: str) -> str:
        commit = history_by_hash.get(commit_hash.lower()) or visible_by_hash.get(commit_hash.lower())
        short_hash = str(commit.get("short_hash") or commit_hash[:7]).strip() if commit else commit_hash[:7]
        commit_url = str(commit.get("commit_url") or "").strip() if commit else ""
        short_reference = (
            f"[{short_hash}]({commit_url})" if short_hash and commit_url else f"`{short_hash}`"
        )
        range_note = (
            "（范围外）"
            if commit_hash.lower() in history_by_hash
            and commit_hash.lower() not in visible_by_hash
            else ""
        )
        return f"{short_reference} (`{commit_hash}`){range_note}"

    lines = [f"# {title}", ""]
    for category, items in grouped.items():
        if not items:
            if (
                include_empty_categories
                and category in categories
                and (include_other or category != "其他变更")
            ):
                lines.extend((f"## {category}", "", "（本版本暂无相关变更。）", ""))
            continue
        lines.extend((f"## {category}", ""))
        for commit in items:
            subject = str(commit.get("subject", "")).strip() or "（无提交说明）"
            source_hash = str(commit.get("hash") or commit.get("source_hash", ""))
            short_hash = str(commit.get("short_hash") or source_hash[:7])
            commit_url = str(commit.get("commit_url") or "").strip()
            source_reference = (
                f"[{short_hash}]({commit_url})"
                if short_hash and commit_url
                else f"`{short_hash}`"
            )
            suffix = f" ({source_reference})" if short_hash else ""
            lines.append(f"- {subject}{suffix}")
            entry_hash = str(commit.get("hash") or commit.get("source_hash") or "").lower()
            revert = commit.get("revert")
            if isinstance(revert, Mapping):
                source_hash = str(revert.get("source_hash") or "").lower()
                target_hash = str(revert.get("target_hash") or "").lower()
                if (
                    revert.get("status") == "exact_in_range"
                    and revert.get("target_in_range") is True
                    and revert.get("can_confirm_bidirectional") is True
                    and source_hash == entry_hash
                    and target_hash in visible_by_hash
                    and commit.get("is_merge") is not True
                    and visible_by_hash[target_hash].get("is_merge") is not True
                ):
                    lines.append(
                        f"  对应原始提交：{render_commit_reference(visible_by_hash[target_hash])}"
                    )
            for revert_commit in exact_reverts_by_target.get(entry_hash, ()):
                lines.append(
                    f"  关联的撤销提交：{render_commit_reference(revert_commit)}"
                )
            revert_chains = commit.get("revert_chains", ())
            if isinstance(revert_chains, Sequence) and not isinstance(
                revert_chains, (str, bytes)
            ):
                for chain in revert_chains:
                    if not isinstance(chain, Mapping):
                        continue
                    hashes = [
                        str(commit_hash).lower()
                        for commit_hash in chain.get("hashes", ())
                        if isinstance(commit_hash, str) and commit_hash.strip()
                    ]
                    if not hashes:
                        continue
                    state = str(chain.get("state") or "uncertain")
                    uncertain = chain.get("uncertain") is True or state not in {
                        "restored",
                        "reverted",
                    }
                    if uncertain:
                        chain_status = "撤销链关系不确定；相关提交："
                        chain_references = "、".join(
                            render_chain_reference(commit_hash) for commit_hash in hashes
                        )
                    else:
                        chain_status = (
                            "已恢复；提交关系表示后续撤销了此前的撤销"
                            if state == "restored"
                            else "已撤销；提交关系表示原始提交被撤销"
                        )
                        roles = ["原始提交"] + [
                            "撤销提交" if index % 2 else "恢复提交"
                            for index in range(1, len(hashes))
                        ]
                        chain_references = " → ".join(
                            f"{role} {render_chain_reference(commit_hash)}"
                            for role, commit_hash in zip(roles, hashes)
                        )
                    lines.append(
                        f"  撤销链：{chain_status}{chain_references}；"
                        "此状态仅描述 Git 提交关系，不验证最终文件内容。"
                    )
            body = str(commit.get("body", "")).strip()
            if commit.get("breaking_change") is True:
                lines.append("  标记：破坏性变更")
                breaking_description = str(commit.get("breaking_description") or "").strip()
                if breaking_description and breaking_description not in body:
                    lines.append("  破坏性变更说明：")
                    lines.extend(f"  {line}" if line else "  " for line in breaking_description.splitlines())
            module = str(commit.get("module", "")).strip()
            if module:
                lines.append(f"  模块：{module}")
            files = commit.get("files", ())
            if isinstance(files, Sequence) and not isinstance(files, (str, bytes)):
                lines.extend(f"  文件：`{file_path}`" for file_path in files if file_path)
            if body:
                lines.extend(f"  {line}" if line else "  " for line in body.splitlines())
            migration_steps = _migration_steps_from_commit(commit, body)
            steps = _render_migration_steps(migration_steps)
            if steps and migration_steps not in body:
                lines.append("  迁移步骤：")
                lines.extend(f"  {step}" for step in steps)
            references = render_reference_links(commit.get("references"))
            if references:
                lines.extend(f"  {line}" if line else "  " for line in references.splitlines())
        lines.append("")

    if len(lines) == 2:
        lines.extend(("（此版本范围内没有已选变更。）", ""))
    markdown = "\n".join(lines).rstrip() + "\n"
    if include_file_change_summary:
        file_change_commits = [
            commit
            for commit in commits
            if include_other or str(commit.get("category") or "其他变更") != "其他变更"
        ]
        file_change_markdown = render_file_change_summary_markdown(
            file_change_commits,
            selected_paths,
        )
        if file_change_markdown:
            markdown = f"{markdown.rstrip()}\n\n{file_change_markdown}"
    return markdown


def render_audience_views(
    title: str,
    commits: Sequence[Mapping[str, Any]],
    release_date: str | None = None,
    include_other: bool = True,
    user_included_item_ids: Sequence[str] | None = None,
) -> dict[str, str]:
    """为同一批已分类提交生成用户版与开发者版 Markdown 草稿。"""
    date = (release_date or "").strip()
    if not date:
        date = next(
            (str(commit.get("date", ""))[:10] for commit in reversed(commits) if commit.get("date")),
            "待填写",
        )

    developer_markdown = render_markdown(
        title,
        commits,
        include_other=include_other,
        include_empty_categories=True,
    )
    developer_lines = developer_markdown.splitlines()
    if developer_lines and developer_lines[0].startswith("# "):
        insert_at = 2 if len(developer_lines) > 1 and developer_lines[1] == "" else 1
        developer_lines[insert_at:insert_at] = [f"发布日期：{date}", ""]
        developer_markdown = "\n".join(developer_lines).rstrip() + "\n"

    grouped: dict[str, list[tuple[str, list[dict[str, str]]]]] = {
        "新功能": [],
        "修复与体验优化": [],
        "其他变更": [],
    }
    included_item_ids = (
        None
        if user_included_item_ids is None
        else {str(item_id).strip().casefold() for item_id in user_included_item_ids if str(item_id).strip()}
    )
    upgrade_notes: list[str] = []
    structured_upgrade_notes: list[str] = []
    user_file_change_commits: list[Mapping[str, Any]] = []
    category_map = {
        "新增功能": "新功能",
        "修复": "修复与体验优化",
        "性能优化": "修复与体验优化",
        "维护": "其他变更",
        "其他变更": "其他变更",
    }
    for commit in commits:
        category = str(commit.get("category") or "其他变更")
        subject = str(commit.get("subject", "")).strip() or "（无提交说明）"
        summary = _COMMIT_PREFIX.sub("", subject).strip() or subject
        body = str(commit.get("body", "")).strip()
        is_breaking_change = commit.get("breaking_change") is True
        breaking_description = str(commit.get("breaking_description") or "").strip()
        steps_text = _migration_steps_from_commit(commit, body)
        steps = _render_migration_steps(steps_text)
        if is_breaking_change:
            upgrade_body = _unstructured_breaking_body(body, breaking_description, steps_text)
            if _UPGRADE_NOTE_PATTERN.search(upgrade_body):
                upgrade_notes.append(f"{summary}：{upgrade_body}")
        elif _UPGRADE_NOTE_PATTERN.search(f"{subject}\n{body}"):
            upgrade_notes.append(f"{summary}：{body}" if body else summary)
        if is_breaking_change:
            short_hash = _short_commit_hash(commit)
            trace_suffix = f" (`{short_hash}`)" if short_hash else ""
            breaking_note = f"破坏性变更：{summary}{trace_suffix}"
            if breaking_description:
                breaking_note += f"——{breaking_description}"
            structured_upgrade_notes.append(breaking_note)
            if not steps:
                structured_upgrade_notes.append(f"  待补充迁移步骤（来源提交：`{short_hash}`）。" if short_hash else "  待补充迁移步骤。")
        if steps:
            short_hash = _short_commit_hash(commit)
            trace_suffix = f" (`{short_hash}`)" if short_hash else ""
            structured_upgrade_notes.append(f"迁移步骤（{summary}{trace_suffix}）：")
            structured_upgrade_notes.extend(f"  {step}" for step in steps)
        if category == "其他变更" and not include_other and not is_breaking_change and not steps:
            continue
        if not _INTERNAL_COMMIT_PREFIX.match(subject) or is_breaking_change or steps:
            item_id = str(commit.get("hash") or commit.get("source_hash") or "").strip().casefold()
            requires_user_inclusion = is_breaking_change or bool(steps)
            explicitly_included = (
                commit.get("user_included") is not False
                if included_item_ids is None
                else item_id in included_item_ids
            )
            if (
                explicitly_included
                or requires_user_inclusion
            ):
                target = category_map.get(category, "其他变更")
                grouped[target].append((summary, normalize_reference_links(commit.get("references"))))
                user_file_change_commits.append(commit)

    user_lines = [f"# {title}", "", f"发布日期：{date}", ""]
    for category, items in grouped.items():
        user_lines.extend((f"## {category}", ""))
        if items:
            for summary, references in items:
                user_lines.append(f"- {summary}")
                rendered_references = render_reference_links(references)
                if rendered_references:
                    user_lines.extend(
                        f"  {line}" if line else "  " for line in rendered_references.splitlines()
                    )
        else:
            user_lines.append("（本版本暂无相关变更。）")
        user_lines.append("")

    user_lines.extend(("## 升级注意事项", ""))
    if upgrade_notes:
        user_lines.extend(f"- {item}" for item in upgrade_notes)
    user_lines.extend(structured_upgrade_notes)
    if not upgrade_notes and not structured_upgrade_notes:
        user_lines.append("暂无特殊升级注意事项。")
    user_markdown = "\n".join(user_lines).rstrip() + "\n"
    file_change_markdown = render_file_change_summary_markdown(user_file_change_commits)
    if file_change_markdown:
        user_markdown = f"{user_markdown.rstrip()}\n\n{file_change_markdown}"
    return {"user": user_markdown, "developer": developer_markdown}
