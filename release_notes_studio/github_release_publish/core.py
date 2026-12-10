"""通过 GitHub REST API 发布已有本地标签的 Release。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_API_URL = "https://api.github.com"


def _git(repo_path: str | Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(Path(repo_path).expanduser().resolve()), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        message = result.stderr.strip() or "Git 命令执行失败"
        raise ValueError(message)
    return result.stdout.strip()


def local_tags(repo_path: str | Path) -> list[str]:
    """返回仓库中的本地标签，按 Git 的引用顺序排列。"""
    return _git(repo_path, "for-each-ref", "--format=%(refname:strip=2)", "refs/tags/").splitlines()


def _parse_repository(value: str) -> str:
    repository = value.strip().removesuffix(".git").strip("/")
    if not _REPOSITORY_PATTERN.fullmatch(repository):
        raise ValueError("GitHub 仓库应使用“所有者/仓库名”格式，例如 octocat/Hello-World。")
    return repository


def repository_from_remote(repo_path: str | Path, repository: str | None = None) -> str:
    """从显式配置、环境变量或 origin 远端解析 GitHub 仓库名。"""
    configured = repository or os.environ.get("GITHUB_REPOSITORY")
    if configured:
        return _parse_repository(configured)

    try:
        remote = _git(repo_path, "remote", "get-url", "origin")
    except ValueError as error:
        raise ValueError("未配置 GitHub 仓库。请设置 GITHUB_REPOSITORY=所有者/仓库名，或配置 origin 远端。") from error

    if "://" in remote:
        parsed = urllib.parse.urlsplit(remote)
        host = (parsed.hostname or "").lower()
        is_github = host == "github.com" or (parsed.scheme == "ssh" and host.startswith("github-"))
        if not is_github:
            raise ValueError("origin 远端不是受支持的 GitHub 仓库，请设置 GITHUB_REPOSITORY=所有者/仓库名。")
        path = parsed.path
    elif ":" in remote:
        # 支持 github.com 与常见的 github-* SSH 主机别名。
        host = remote.rsplit("@", 1)[-1].split(":", 1)[0].lower()
        if host != "github.com" and not host.startswith("github-"):
            raise ValueError("origin 远端不是受支持的 GitHub 仓库，请设置 GITHUB_REPOSITORY=所有者/仓库名。")
        path = remote.split(":", 1)[1]
    else:
        raise ValueError("无法从 origin 远端识别 GitHub 仓库，请设置 GITHUB_REPOSITORY=所有者/仓库名。")
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    pieces = path.split("/")
    if len(pieces) < 2:
        raise ValueError("无法从 origin 远端识别 GitHub 仓库，请设置 GITHUB_REPOSITORY=所有者/仓库名。")
    return _parse_repository("/".join(pieces[-2:]))


def _resolve_local_tag(repo_path: str | Path, tag: str) -> tuple[str, str]:
    normalized_tag = tag.removeprefix("refs/tags/").strip()
    if not normalized_tag or _git(repo_path, "check-ref-format", f"refs/tags/{normalized_tag}"):
        raise ValueError(f"无效的 Git 标签：{tag}")
    commit = _git(repo_path, "rev-parse", "--verify", "--end-of-options", f"refs/tags/{normalized_tag}^{{commit}}")
    return normalized_tag, commit


def _credential(token: str | None) -> str:
    if token and token.strip():
        return token.strip()
    for name in ("RELEASE_NOTES_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_ACCESS_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value

    gh = shutil.which("gh")
    if gh:
        result = subprocess.run(
            [gh, "auth", "token", "--hostname", "github.com"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise ValueError("未找到 GitHub 凭据。请登录 gh，或设置 RELEASE_NOTES_GITHUB_TOKEN、GH_TOKEN、GITHUB_TOKEN 或 GITHUB_ACCESS_TOKEN。")


def _api_request(
    endpoint: str,
    credential: str,
    *,
    method: str = "GET",
    payload: bytes | None = None,
    allow_not_found: bool = False,
) -> dict[str, Any] | None:
    request = urllib.request.Request(
        endpoint,
        data=payload,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {credential}",
            "Content-Type": "application/json; charset=utf-8",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "release-notes-studio",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            try:
                result = json.loads(response.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ValueError("GitHub API 返回了无法识别的响应。") from error
    except urllib.error.HTTPError as error:
        try:
            details = json.loads(error.read().decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            details = {}
        message = str(details.get("message", "GitHub API 请求失败"))
        if error.code == 404 and allow_not_found:
            return None
        if error.code == 401:
            raise ValueError("GitHub 凭据无效或已过期，请更新登录状态或访问令牌。") from error
        if error.code == 403:
            raise ValueError(f"GitHub 拒绝请求：{message}。请确认凭据具有仓库内容写入权限。") from error
        if error.code == 404:
            raise ValueError(f"GitHub 仓库不存在或当前凭据无权访问：{endpoint}。") from error
        if error.code == 422:
            raise ValueError(f"GitHub 无法创建 Release：{message}。请检查标签是否已有 Release。") from error
        raise ValueError(f"GitHub API 请求失败（HTTP {error.code}）：{message}") from error
    except urllib.error.URLError as error:
        raise ValueError(f"无法连接 GitHub API：{error.reason}") from error
    except TimeoutError as error:
        raise ValueError("连接 GitHub API 超时，请稍后重试。") from error

    if not isinstance(result, dict):
        raise ValueError("GitHub API 返回了无法识别的响应。")
    return result


def create_release(
    repo_path: str | Path,
    repository: str,
    tag: str,
    title: str,
    body: str,
    draft: bool = True,
    token: str | None = None,
) -> dict[str, Any]:
    """用已存在的本地标签创建 GitHub 草稿或正式 Release。"""
    repo = _parse_repository(repository)
    local_tag, commit = _resolve_local_tag(repo_path, tag)
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Release 标题不能为空。")
    if not isinstance(body, str):
        raise ValueError("Release 正文必须是 Markdown 文本。")
    if not isinstance(draft, bool):
        raise ValueError("Release 发布方式必须是布尔值。")
    credential = _credential(token)
    owner, name = repo.split("/", 1)
    api_repository = f"{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}"
    tag_ref = urllib.parse.quote(local_tag, safe="")
    remote_commit = _api_request(
        f"{_API_URL}/repos/{api_repository}/commits/{tag_ref}",
        credential,
        allow_not_found=True,
    )
    if remote_commit is not None and remote_commit.get("sha") != commit:
        raise ValueError(f"GitHub 远端标签“{local_tag}”指向的提交与本地标签不同，未创建 Release。")

    endpoint = f"{_API_URL}/repos/{api_repository}/releases"
    payload = json.dumps(
        {
            "tag_name": local_tag,
            "target_commitish": commit,
            "name": title.strip(),
            "body": body,
            "draft": bool(draft),
            "prerelease": False,
        }
    ).encode("utf-8")
    result = _api_request(endpoint, credential, method="POST", payload=payload)
    if result is None or not result.get("html_url"):
        raise ValueError("GitHub 已响应，但返回结果中没有 Release 地址。")
    return result
