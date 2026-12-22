#!/usr/bin/env python3
"""以真实 Git 仓库和正式 CLI 验证发布说明提交来源链接。"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REMOTE_URL = "git@github-goal:release-notes-smoke/source-links.git"
EXPECTED_WEB_URL = "https://github.com/release-notes-smoke/source-links"


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        details = [f"命令执行失败（退出码 {result.returncode}）：{command!r}"]
        if result.stdout:
            details.append(f"标准输出：\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"标准错误：\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(repo: Path, *arguments: str) -> str:
    return run_command(["git", *arguments], cwd=repo).stdout.strip()


def initialize_repository(repo: Path, *, remote: bool) -> None:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "来源链接冒烟验证")
    run_git(repo, "config", "user.email", "source-links-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")
    if remote:
        run_git(repo, "remote", "add", "origin", REMOTE_URL)


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_remote_repository(repo: Path) -> dict[str, str]:
    initialize_repository(repo, remote=True)
    commit(repo, "README.md", "临时来源链接仓库\n", "初始化来源链接仓库")
    run_git(repo, "tag", "v1.0")
    hashes = {
        "feature": commit(repo, "src/export.py", "def export(): pass\n", "feat: 新增导出功能"),
        "fix": commit(repo, "src/path.py", "def resolve(): pass\n", "fix: 修复路径解析"),
    }
    run_git(repo, "tag", "v1.1")
    return hashes


def make_local_repository(repo: Path) -> str:
    initialize_repository(repo, remote=False)
    commit(repo, "README.md", "临时无远程仓库\n", "初始化无远程仓库")
    run_git(repo, "tag", "v1.0")
    commit_hash = commit(
        repo,
        "src/local.py",
        "def local_release(): pass\n",
        "feat: 新增本地发布功能",
    )
    run_git(repo, "tag", "v1.1")
    return commit_hash


def find_installed_cli(environment: dict[str, str]) -> str:
    environment_executable = Path(sys.executable).parent / "release-notes-studio"
    if environment_executable.is_file() and os.access(environment_executable, os.X_OK):
        return str(environment_executable)

    executable = shutil.which("release-notes-studio", path=environment.get("PATH"))
    if not executable:
        raise RuntimeError(
            "找不到已安装的 release-notes-studio 命令；请先运行 python -m pip install ."
        )
    return executable


def run_release_cli(
    repo: Path,
    output: Path,
    environment: dict[str, str],
    executable: str,
) -> str:
    run_command(
        [
            executable,
            "generate",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
            "--title",
            "冒烟验证：提交来源链接",
            "--output",
            str(output),
        ],
        cwd=ROOT,
        environment=environment,
    )
    return output.read_text(encoding="utf-8")


def find_entry_line(markdown: str, title: str, context: str) -> str:
    release_items = markdown.split("## 文件变更概览", 1)[0]
    matching_lines = [line for line in release_items.splitlines() if title in line]
    if len(matching_lines) != 1:
        raise AssertionError(
            f"{context}：预期恰好找到一条包含 {title!r} 的条目，实际为 {matching_lines!r}"
        )
    return matching_lines[0]


def require_remote_source(
    markdown: str,
    *,
    title: str,
    commit_hash: str,
    other_hash: str,
) -> None:
    line = find_entry_line(markdown, title, f"{title} 来源")
    short_hash = commit_hash[:7]
    expected_link = f"[{short_hash}]({EXPECTED_WEB_URL}/commit/{commit_hash})"
    if expected_link not in line:
        raise AssertionError(f"{title}：条目未将短哈希链接到对应提交 {expected_link!r}：{line}")
    if other_hash[:7] in line or f"/commit/{other_hash}" in line:
        raise AssertionError(f"{title}：条目错误关联了另一条提交来源：{line}")


def require_local_short_hash(markdown: str, commit_hash: str) -> None:
    line = find_entry_line(markdown, "新增本地发布功能", "无远程仓库来源")
    short_hash = commit_hash[:7]
    if short_hash not in line:
        raise AssertionError(f"无远程仓库条目缺少短哈希 {short_hash!r}：{line}")
    if "http://" in line or "https://" in line or "](" in line:
        raise AssertionError(f"无远程仓库条目不应包含链接：{line}")


def configure_ssh_for_smoke(temporary_directory: Path, environment: dict[str, str]) -> None:
    ssh_executable = shutil.which("ssh")
    if not ssh_executable:
        raise RuntimeError("找不到 OpenSSH 客户端，无法验证 GitHub SSH 远程地址")
    wrapper_directory = temporary_directory / "bin"
    wrapper_directory.mkdir()
    ssh_config = temporary_directory / "home" / ".ssh" / "config"
    wrapper = wrapper_directory / "ssh"
    wrapper.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(ssh_executable)} -F {shlex.quote(str(ssh_config))} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    environment["PATH"] = os.pathsep.join(
        part for part in (str(wrapper_directory), environment.get("PATH", "")) if part
    )


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-source-links-smoke-") as temporary:
        temporary_directory = Path(temporary)
        remote_repo = temporary_directory / "remote-repository"
        local_repo = temporary_directory / "local-repository"
        remote_repo.mkdir()
        local_repo.mkdir()
        remote_hashes = make_remote_repository(remote_repo)
        local_hash = make_local_repository(local_repo)

        ssh_home = temporary_directory / "home"
        ssh_config_directory = ssh_home / ".ssh"
        ssh_config_directory.mkdir(parents=True)
        (ssh_config_directory / "config").write_text(
            "Host github-goal\n    HostName github.com\n    User git\n",
            encoding="utf-8",
        )

        environment = os.environ.copy()
        environment["HOME"] = str(ssh_home)
        environment.pop("PYTHONPATH", None)
        environment["GIT_CEILING_DIRECTORIES"] = str(temporary_directory)
        executable = find_installed_cli(environment)
        configure_ssh_for_smoke(temporary_directory, environment)
        ssh_configuration = run_command(
            ["ssh", "-G", "github-goal"], cwd=ROOT, environment=environment
        ).stdout
        if "hostname github.com" not in ssh_configuration.splitlines():
            raise AssertionError("临时 SSH 配置未将 github-goal 解析到 github.com")

        remote_markdown = run_release_cli(
            remote_repo,
            temporary_directory / "remote-release-notes.md",
            environment,
            executable,
        )
        require_remote_source(
            remote_markdown,
            title="新增导出功能",
            commit_hash=remote_hashes["feature"],
            other_hash=remote_hashes["fix"],
        )
        require_remote_source(
            remote_markdown,
            title="修复路径解析",
            commit_hash=remote_hashes["fix"],
            other_hash=remote_hashes["feature"],
        )

        local_markdown = run_release_cli(
            local_repo,
            temporary_directory / "local-release-notes.md",
            environment,
            executable,
        )
        require_local_short_hash(local_markdown, local_hash)


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"发布说明提交来源链接冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("发布说明提交来源链接冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
