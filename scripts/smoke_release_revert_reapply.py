#!/usr/bin/env python3
"""通过已安装的正式 CLI 验证撤销后重新应用的发布说明。"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
BASELINE_REF = "v1.0"
FEATURE_REF = "v1.1"
REVERT_REF = "v1.2"
MARKER_REF = "v1.2.1"
REAPPLY_REF = "v1.3"
FEATURE_SUBJECT = "feat: 新增可恢复功能"
MARKER_SUBJECT = "chore: 标记撤销恢复范围"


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


def revert(repo: Path, target_hash: str) -> str:
    run_git(repo, "revert", "--no-edit", target_hash)
    return run_git(repo, "rev-parse", "HEAD")


def empty_commit(repo: Path, subject: str) -> str:
    run_git(repo, "commit", "--allow-empty", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> dict[str, str]:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "撤销恢复冒烟验证")
    run_git(repo, "config", "user.email", "revert-reapply@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")
    run_git(repo, "config", "tag.gpgsign", "false")

    commit(repo, "README.md", "临时撤销恢复仓库。\n", "chore: 初始化冒烟仓库")
    run_git(repo, "tag", BASELINE_REF)

    feature_hash = commit(
        repo,
        "src/feature.py",
        "FEATURE_ENABLED = True\n",
        FEATURE_SUBJECT,
    )
    run_git(repo, "tag", FEATURE_REF)

    revert_hash = revert(repo, feature_hash)
    revert_subject = run_git(repo, "show", "-s", "--format=%s", revert_hash)
    run_git(repo, "tag", REVERT_REF)

    marker_hash = empty_commit(repo, MARKER_SUBJECT)
    run_git(repo, "tag", MARKER_REF)

    reapply_hash = revert(repo, revert_hash)
    reapply_subject = run_git(repo, "show", "-s", "--format=%s", reapply_hash)
    run_git(repo, "tag", REAPPLY_REF)
    return {
        "feature": feature_hash,
        "revert": revert_hash,
        "revert_subject": revert_subject,
        "marker": marker_hash,
        "marker_subject": MARKER_SUBJECT,
        "reapply": reapply_hash,
        "reapply_subject": reapply_subject,
    }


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
        cwd=temporary_directory,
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
            f"{to_ref} 撤销恢复冒烟验证",
            "--output",
            str(output_path),
        ],
        cwd=output_path.parent,
    )
    return output_path.read_text(encoding="utf-8")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def require_no_remote_links(markdown: str) -> None:
    require(
        "http://" not in markdown and "https://" not in markdown and "](" not in markdown,
        "没有远程地址的仓库不应生成来源链接。",
    )


def has_commit_entry(markdown: str, subject: str, short_hash: str) -> bool:
    entry_prefix = f"- {subject} (`{short_hash}`)"
    linked_entry_prefix = f"- {subject} ([{short_hash}]"
    return any(
        line.startswith((entry_prefix, linked_entry_prefix))
        for line in markdown.splitlines()
    )


def verify_pre_revert_range(markdown: str, hashes: dict[str, str]) -> None:
    require(FEATURE_SUBJECT in markdown, "撤销前的范围缺少原始功能提交。")
    require(hashes["revert_subject"] not in markdown, "撤销前的范围不应包含撤销提交。")
    require(hashes["reapply_subject"] not in markdown, "撤销前的范围不应包含重新应用提交。")
    require_no_remote_links(markdown)


def verify_post_revert_range(markdown: str, hashes: dict[str, str]) -> None:
    for subject in (FEATURE_SUBJECT, hashes["revert_subject"]):
        require(subject in markdown, f"完整范围缺少提交条目 {subject!r}。")

    require(
        f"对应原始提交：`{hashes['feature'][:7]}`" in markdown,
        "完整范围未将首次撤销关联到原始功能提交。",
    )
    require(
        f"关联的撤销提交：`{hashes['revert'][:7]}`" in markdown,
        "原始功能提交未关联首次撤销提交。",
    )
    require("已恢复" not in markdown, "重新应用提交在范围外时，不应把原始功能标为已恢复。")
    require_no_remote_links(markdown)


def verify_restored_association(markdown: str, hashes: dict[str, str]) -> None:
    restored_lines = [line for line in markdown.splitlines() if "已恢复" in line]
    require(restored_lines, "重新应用提交在范围内时，原始功能应明确标为已恢复。")
    require(
        any(hashes["reapply"] in line for line in restored_lines),
        "已恢复状态未通过重新应用提交的完整哈希建立关联。",
    )
    for name in ("feature", "revert", "reapply"):
        require(
            hashes[name] in markdown,
            f"撤销恢复关系未保留 {name} 提交的完整哈希。",
        )


def verify_reapply_range(markdown: str, hashes: dict[str, str]) -> None:
    for subject in (
        FEATURE_SUBJECT,
        hashes["revert_subject"],
        MARKER_SUBJECT,
        hashes["reapply_subject"],
    ):
        require(subject in markdown, f"完整范围缺少提交条目 {subject!r}。")
    verify_restored_association(markdown, hashes)
    require_no_remote_links(markdown)


def verify_original_out_of_range_reapply(markdown: str, hashes: dict[str, str]) -> None:
    require(
        not has_commit_entry(markdown, FEATURE_SUBJECT, hashes["feature"][:7]),
        "范围外的原始功能提交不应作为发布事实条目。",
    )
    for name, subject in (
        ("revert", hashes["revert_subject"]),
        ("marker", MARKER_SUBJECT),
        ("reapply", hashes["reapply_subject"]),
    ):
        require(
            has_commit_entry(markdown, subject, hashes[name][:7]),
            f"原始功能提交在范围外时，范围内条目 {subject!r} 缺失。",
        )
    verify_restored_association(markdown, hashes)
    require(
        "范围外" in markdown or "不在本次发布范围内" in markdown,
        "范围外的原始提交缺少恢复关系说明。",
    )
    require_no_remote_links(markdown)


def verify_revert_out_of_range_reapply(markdown: str, hashes: dict[str, str]) -> None:
    require(
        not has_commit_entry(markdown, FEATURE_SUBJECT, hashes["feature"][:7]),
        "仅重新应用提交在范围内时，原始功能提交不应作为发布事实条目。",
    )
    require(
        not has_commit_entry(markdown, hashes["revert_subject"], hashes["revert"][:7]),
        "范围外的首次撤销提交不应作为发布事实条目。",
    )
    require(
        has_commit_entry(markdown, hashes["reapply_subject"], hashes["reapply"][:7]),
        "仅重新应用提交在范围内时，重新应用提交条目缺失。",
    )
    require(
        has_commit_entry(markdown, MARKER_SUBJECT, hashes["marker"][:7]),
        "撤销提交范围之外的范围锚点条目缺失。",
    )
    verify_restored_association(markdown, hashes)
    require(
        "范围外" in markdown or "不在本次发布范围内" in markdown,
        "范围外的原始提交和首次撤销缺少恢复关系说明。",
    )
    require_no_remote_links(markdown)


def verify_reapply_only_range(markdown: str, hashes: dict[str, str]) -> None:
    for name, subject in (
        ("feature", FEATURE_SUBJECT),
        ("revert", hashes["revert_subject"]),
        ("marker", MARKER_SUBJECT),
    ):
        require(
            not has_commit_entry(markdown, subject, hashes[name][:7]),
            f"仅重新应用提交在范围内时，范围外条目 {subject!r} 不应出现。",
        )
    require(
        has_commit_entry(markdown, hashes["reapply_subject"], hashes["reapply"][:7]),
        "仅重新应用提交在范围内时，重新应用提交条目缺失。",
    )
    verify_restored_association(markdown, hashes)
    require(
        "范围外" in markdown or "不在本次发布范围内" in markdown,
        "范围外的原始提交及首次撤销缺少恢复关系说明。",
    )
    require_no_remote_links(markdown)


def verify_out_of_range_target(markdown: str, hashes: dict[str, str]) -> None:
    release_entries, _, review_section = markdown.partition("## 撤销提交待人工审阅")
    require(
        f"(`{hashes['feature'][:7]}`)" not in release_entries,
        "范围外的原始功能提交不应变成发布条目。",
    )
    require(
        hashes["revert_subject"] in release_entries,
        "范围内的撤销提交不在发布正文中。",
    )
    require(review_section, "范围外撤销目标缺少人工审阅段落。")
    require(
        hashes["feature"] in review_section
        and "不在本次发布范围内" in review_section
        and "撤回了较早变更" in review_section,
        "人工审阅段落未指出范围外原始提交及其完整哈希。",
    )
    require_no_remote_links(markdown)


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-revert-reapply-smoke-") as temporary:
        directory = Path(temporary)
        repo = directory / "repository"
        repo.mkdir()
        hashes = make_repository(repo)
        executable = install_cli(directory)

        pre_revert_markdown = generate_markdown(
            executable,
            repo,
            directory / "pre-revert-release-notes.md",
            BASELINE_REF,
            FEATURE_REF,
        )
        verify_pre_revert_range(pre_revert_markdown, hashes)

        post_revert_markdown = generate_markdown(
            executable,
            repo,
            directory / "post-revert-release-notes.md",
            BASELINE_REF,
            REVERT_REF,
        )
        verify_post_revert_range(post_revert_markdown, hashes)

        full_range_markdown = generate_markdown(
            executable,
            repo,
            directory / "reapply-release-notes.md",
            BASELINE_REF,
            REAPPLY_REF,
        )
        verify_reapply_range(full_range_markdown, hashes)

        original_out_of_range_markdown = generate_markdown(
            executable,
            repo,
            directory / "original-out-of-range-release-notes.md",
            FEATURE_REF,
            REAPPLY_REF,
        )
        verify_original_out_of_range_reapply(original_out_of_range_markdown, hashes)

        revert_out_of_range_markdown = generate_markdown(
            executable,
            repo,
            directory / "revert-out-of-range-release-notes.md",
            REVERT_REF,
            REAPPLY_REF,
        )
        verify_revert_out_of_range_reapply(revert_out_of_range_markdown, hashes)

        reapply_only_markdown = generate_markdown(
            executable,
            repo,
            directory / "reapply-only-release-notes.md",
            MARKER_REF,
            REAPPLY_REF,
        )
        verify_reapply_only_range(reapply_only_markdown, hashes)

        out_of_range_markdown = generate_markdown(
            executable,
            repo,
            directory / "out-of-range-release-notes.md",
            FEATURE_REF,
            REVERT_REF,
        )
        verify_out_of_range_target(out_of_range_markdown, hashes)


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"发布说明撤销后重新应用冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("发布说明撤销后重新应用冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
