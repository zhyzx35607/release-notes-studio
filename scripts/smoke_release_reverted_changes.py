#!/usr/bin/env python3
"""通过已安装的正式 CLI 验证撤销关系发布说明。"""

from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
BASELINE_REF = "v1.0"
IN_RANGE_REF = "v1.1"
OUTSIDE_TARGET_REF = "v1.2"
OUTSIDE_REVERT_REF = "v1.3"
NORMAL_SUBJECT = "功能：新增普通功能"
IN_RANGE_TARGET_SUBJECT = "功能：新增可撤销功能"
IN_RANGE_REVERT_SUBJECT = "修复：撤销可撤销功能"
OUTSIDE_TARGET_SUBJECT = "功能：新增范围外功能"
OUTSIDE_REVERT_SUBJECT = "修复：撤销范围外功能"
REMOTE_URL = "https://github.com/example/reverted-changes-smoke"


def run_command(command: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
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


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def revert(repo: Path, target_hash: str, subject: str) -> str:
    run_git(repo, "revert", "--no-commit", target_hash)
    run_git(
        repo,
        "commit",
        "-q",
        "-m",
        subject,
        "-m",
        f"This reverts commit {target_hash}.",
    )
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path, *, remote_url: str | None = REMOTE_URL) -> dict[str, str]:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "撤销变更冒烟验证")
    run_git(repo, "config", "user.email", "reverted-changes@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")
    run_git(repo, "config", "tag.gpgsign", "false")
    if remote_url:
        run_git(repo, "remote", "add", "origin", f"{remote_url}.git")
    commit(repo, "README.md", "临时撤销变更仓库。\n", "维护：初始化冒烟仓库")
    run_git(repo, "tag", BASELINE_REF)

    in_range_target_hash = commit(
        repo,
        "src/reversible.py",
        "VALUE = 'reversible'\n",
        IN_RANGE_TARGET_SUBJECT,
    )
    normal_hash = commit(
        repo,
        "src/ordinary.py",
        "VALUE = 'ordinary'\n",
        NORMAL_SUBJECT,
    )
    in_range_revert_hash = revert(repo, in_range_target_hash, IN_RANGE_REVERT_SUBJECT)
    run_git(repo, "tag", IN_RANGE_REF)

    outside_target_hash = commit(
        repo,
        "src/outside.py",
        "VALUE = 'outside'\n",
        OUTSIDE_TARGET_SUBJECT,
    )
    run_git(repo, "tag", OUTSIDE_TARGET_REF)
    outside_revert_hash = revert(repo, outside_target_hash, OUTSIDE_REVERT_SUBJECT)
    run_git(repo, "tag", OUTSIDE_REVERT_REF)

    return {
        "normal": normal_hash,
        "in_range_target": in_range_target_hash,
        "in_range_revert": in_range_revert_hash,
        "outside_target": outside_target_hash,
        "outside_revert": outside_revert_hash,
    }


def tree_snapshot(
    root: Path, *, exclude_git_metadata: bool = False
) -> tuple[tuple[str, str], ...]:
    snapshot: list[tuple[str, str]] = []
    for path in root.rglob("*"):
        relative_path = path.relative_to(root)
        if exclude_git_metadata and relative_path.parts[0] == ".git":
            continue
        if path.is_symlink():
            fingerprint = f"symlink:{os.readlink(path)}"
        elif path.is_file():
            fingerprint = f"file:{hashlib.sha256(path.read_bytes()).hexdigest()}"
        else:
            continue
        snapshot.append((relative_path.as_posix(), fingerprint))
    return tuple(sorted(snapshot))


def repository_snapshot(repo: Path) -> tuple[object, ...]:
    return (
        run_git(repo, "rev-parse", "HEAD"),
        run_git(repo, "for-each-ref", "--format=%(refname)%09%(objectname)"),
        run_git(repo, "config", "--local", "--null", "--list"),
        run_git(repo, "status", "--porcelain=v1", "--untracked-files=all"),
        tree_snapshot(repo, exclude_git_metadata=True),
    )


def require_repository_unchanged(
    repo: Path, expected_snapshot: tuple[object, ...]
) -> None:
    require(
        repository_snapshot(repo) == expected_snapshot,
        "正式 generate 改写了仓库引用、远程配置、工作区状态或工作树。",
    )


def install_cli(temporary_directory: Path) -> Path:
    virtual_environment = temporary_directory / "venv"
    run_command(
        [
            sys.executable,
            "-m",
            "venv",
            "--system-site-packages",
            "--without-pip",
            str(virtual_environment),
        ],
        cwd=ROOT,
    )

    python_name = "python.exe" if os.name == "nt" else "python"
    scripts_directory_name = "Scripts" if os.name == "nt" else "bin"
    virtual_environment_python = virtual_environment / scripts_directory_name / python_name
    if importlib.util.find_spec("pip") is not None:
        install_command = [
            sys.executable,
            "-m",
            "pip",
            "--python",
            str(virtual_environment_python),
            "install",
            "--no-deps",
            str(ROOT),
        ]
    else:
        uv_executable = shutil.which("uv")
        if uv_executable is None:
            raise RuntimeError("找不到 pip 或 uv，无法安装冒烟验证所需的正式 CLI。")
        install_command = [
            uv_executable,
            "pip",
            "install",
            "--python",
            str(virtual_environment_python),
            "--no-deps",
            str(ROOT),
        ]
    run_command(install_command, cwd=ROOT)

    executable_name = "release-notes-studio.exe" if os.name == "nt" else "release-notes-studio"
    executable = virtual_environment / scripts_directory_name / executable_name
    if not executable.is_file():
        raise RuntimeError(f"临时环境未创建正式命令 {executable_name}。")
    return executable


def generate_markdown(
    executable: Path,
    repo: Path,
    output_path: Path,
    from_ref: str,
    to_ref: str,
    title: str,
) -> str:
    run_command(
        [
            str(executable),
            "generate",
            from_ref,
            to_ref,
            "--repo",
            str(repo),
            "--title",
            title,
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
    )
    return output_path.read_text(encoding="utf-8")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def release_items(markdown: str) -> str:
    return markdown.split("## 文件变更概览", 1)[0]


def require_entry(markdown: str, subject: str, commit_hash: str) -> None:
    matching_lines = [line for line in release_items(markdown).splitlines() if subject in line]
    require(len(matching_lines) == 1, f"预期为 {subject!r} 生成一条 Markdown 条目。")
    short_hash = commit_hash[:7]
    require(
        f"`{short_hash}`" in matching_lines[0],
        f"{subject!r} 条目未显示来源短哈希 {short_hash}。",
    )


def require_source_link(markdown: str, subject: str, commit_hash: str) -> None:
    matching_lines = [line for line in release_items(markdown).splitlines() if subject in line]
    require(len(matching_lines) == 1, f"预期为 {subject!r} 生成一条 Markdown 条目。")
    expected_link = f"[{commit_hash[:7]}]({REMOTE_URL}/commit/{commit_hash})"
    require(expected_link in matching_lines[0], f"{subject!r} 条目未关联来源提交链接。")


def require_no_remote_links(markdown: str) -> None:
    require(
        "http://" not in markdown and "https://" not in markdown and "](" not in markdown,
        "没有远程地址的仓库不应生成来源链接。",
    )


def verify_in_range(markdown: str, hashes: dict[str, str]) -> None:
    require_source_link(markdown, IN_RANGE_TARGET_SUBJECT, hashes["in_range_target"])
    require_source_link(markdown, NORMAL_SUBJECT, hashes["normal"])
    require_source_link(markdown, IN_RANGE_REVERT_SUBJECT, hashes["in_range_revert"])
    release_section = release_items(markdown)
    require(
        f"对应原始提交：[{hashes['in_range_target'][:7]}]"
        f"({REMOTE_URL}/commit/{hashes['in_range_target']})" in markdown,
        "范围内的撤销条目未关联原始提交及其来源链接。",
    )
    require(
        f"关联的撤销提交：[{hashes['in_range_revert'][:7]}]"
        f"({REMOTE_URL}/commit/{hashes['in_range_revert']})" in markdown,
        "范围内的原始条目未关联撤销提交及其来源链接。",
    )
    chain_lines = [line for line in release_section.splitlines() if "撤销链：已撤销" in line]
    require(chain_lines, "范围内撤销关系未显示“已撤销”状态。")
    require(
        any(
            hashes["in_range_target"] in line and hashes["in_range_revert"] in line
            for line in chain_lines
        ),
        "已撤销关系未在撤销链中关联原始提交和撤销提交。",
    )


def verify_out_of_range(markdown: str, hashes: dict[str, str]) -> None:
    require(OUTSIDE_TARGET_SUBJECT not in markdown, "范围外原始提交不应变成发布条目。")
    release_entries, _, review_section = markdown.partition("## 撤销提交待人工审阅")
    require_source_link(release_entries, OUTSIDE_REVERT_SUBJECT, hashes["outside_revert"])
    require(
        not any(
            line.startswith("- ") and OUTSIDE_TARGET_SUBJECT in line
            for line in release_items(release_entries).splitlines()
        ),
        "范围外原始提交不应被折叠成发布正文条目。",
    )
    require(
        "对应原始提交：" not in release_entries
        and "关联的撤销提交：" not in release_entries,
        "范围外撤销关系不应生成范围内双向关联注释。",
    )
    require(review_section, "范围外撤销提交缺少人工审阅段落。")
    require(
        hashes["outside_target"] in review_section
        and "不在本次发布范围内" in review_section
        and "撤回了较早变更" in review_section,
        "人工审阅段落未标明较早变更、范围外状态和原始提交完整哈希。",
    )
    require(
        f"[{hashes['outside_revert'][:7]}]({REMOTE_URL}/commit/{hashes['outside_revert']})"
        in review_section,
        "人工审阅段落未关联撤销提交的来源链接。",
    )


def verify_no_remote_in_range(markdown: str, hashes: dict[str, str]) -> None:
    require_entry(markdown, IN_RANGE_TARGET_SUBJECT, hashes["in_range_target"])
    require_entry(markdown, NORMAL_SUBJECT, hashes["normal"])
    require_entry(markdown, IN_RANGE_REVERT_SUBJECT, hashes["in_range_revert"])
    require_no_remote_links(markdown)


def verify_no_remote_out_of_range(markdown: str, hashes: dict[str, str]) -> None:
    release_entries, _, review_section = markdown.partition("## 撤销提交待人工审阅")
    require_entry(release_entries, OUTSIDE_REVERT_SUBJECT, hashes["outside_revert"])
    require(review_section, "没有远程地址时仍应生成范围外人工审阅段落。")
    require(
        hashes["outside_target"] in review_section
        and "不在本次发布范围内" in review_section
        and "撤回了较早变更" in review_section,
        "没有远程地址时仍应保留范围外原始提交的完整哈希和提示。",
    )
    require_no_remote_links(markdown)


def smoke_test() -> None:
    configured_tmpdir = os.environ.get("TMPDIR")
    temporary_root = Path(configured_tmpdir) if configured_tmpdir else Path(tempfile.gettempdir())
    if not temporary_root.is_dir():
        temporary_root = Path(tempfile.gettempdir())
    with tempfile.TemporaryDirectory(
        prefix="release-reverted-changes-smoke-", dir=temporary_root
    ) as temporary:
        directory = Path(temporary)
        repo = directory / "repository"
        repo.mkdir()
        hashes = make_repository(repo)
        executable = install_cli(directory)
        snapshot = repository_snapshot(repo)

        in_range_markdown = generate_markdown(
            executable,
            repo,
            directory / "in-range-release-notes.md",
            BASELINE_REF,
            IN_RANGE_REF,
            "范围内撤销变更冒烟验证",
        )
        require_repository_unchanged(repo, snapshot)
        verify_in_range(in_range_markdown, hashes)

        out_of_range_markdown = generate_markdown(
            executable,
            repo,
            directory / "out-of-range-release-notes.md",
            OUTSIDE_TARGET_REF,
            OUTSIDE_REVERT_REF,
            "范围外撤销变更冒烟验证",
        )
        require_repository_unchanged(repo, snapshot)
        verify_out_of_range(out_of_range_markdown, hashes)

        no_remote_repo = directory / "repository-without-remote"
        no_remote_repo.mkdir()
        no_remote_hashes = make_repository(no_remote_repo, remote_url=None)
        no_remote_snapshot = repository_snapshot(no_remote_repo)
        local_in_range_markdown = generate_markdown(
            executable,
            no_remote_repo,
            directory / "local-in-range-release-notes.md",
            BASELINE_REF,
            IN_RANGE_REF,
            "无远程地址的范围内撤销变更冒烟验证",
        )
        require_repository_unchanged(no_remote_repo, no_remote_snapshot)
        verify_no_remote_in_range(local_in_range_markdown, no_remote_hashes)

        local_out_of_range_markdown = generate_markdown(
            executable,
            no_remote_repo,
            directory / "local-out-of-range-release-notes.md",
            OUTSIDE_TARGET_REF,
            OUTSIDE_REVERT_REF,
            "无远程地址的范围外撤销变更冒烟验证",
        )
        require_repository_unchanged(no_remote_repo, no_remote_snapshot)
        verify_no_remote_out_of_range(local_out_of_range_markdown, no_remote_hashes)


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"发布说明撤销变更冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("发布说明撤销变更冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
