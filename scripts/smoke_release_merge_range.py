#!/usr/bin/env python3
"""在临时环境安装当前源码后，通过正式 CLI 验证含合并提交的 Git 版本范围。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"
MERGE_BODY = "来源：feature/report 分支\n此合并提交包含报表导出和中文标题修复。"


def run_command(
    command: list[str],
    *,
    cwd: Path,
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != expected_returncode:
        details = [
            f"命令执行失败（预期退出码 {expected_returncode}，实际 {result.returncode}）：{command!r}"
        ]
        if result.stdout:
            details.append(f"标准输出：\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"标准错误：\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(repo: Path, *arguments: str) -> str:
    return run_command(["git", *arguments], cwd=repo).stdout.strip()


def commit(
    repo: Path,
    filename: str,
    content: str,
    subject: str,
    body: str = "",
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    command = ["commit", "-q", "-m", subject]
    if body:
        command.extend(("-m", body))
    run_git(repo, *command)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> dict[str, str]:
    run_git(repo, "init", "-q")
    run_git(repo, "branch", "-M", "main")
    run_git(repo, "config", "user.name", "合并范围冒烟验证")
    run_git(repo, "config", "user.email", "merge-range-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")
    run_git(repo, "config", "tag.gpgsign", "false")

    start_hash = commit(
        repo,
        "README.md",
        "合并范围示例。\n",
        "初始化合并历史示例",
    )
    run_git(repo, "tag", FROM_REF)

    main_hash = commit(
        repo,
        "src/preview.py",
        "def preview_range():\n    return []\n",
        "feat: 新增范围预览",
    )
    run_git(repo, "switch", "-q", "-c", "feature/report")
    feature_hash = commit(
        repo,
        "src/report.py",
        "def export_report():\n    return \"report.md\"\n",
        "feat: 增加报表导出",
    )
    fix_hash = commit(
        repo,
        "src/report.py",
        "def normalize_title(title):\n    return title.strip()\n",
        "fix: 修复中文标题处理",
    )

    run_git(repo, "switch", "-q", "main")
    main_fix_hash = commit(
        repo,
        "src/compatibility.py",
        "COMPATIBLE = True\n",
        "fix: 保持主线兼容",
    )
    run_git(
        repo,
        "merge",
        "--no-ff",
        "-m",
        "feat: 合并并行报表能力",
        "-m",
        MERGE_BODY,
        "feature/report",
    )
    merge_hash = run_git(repo, "rev-parse", "HEAD")
    run_git(repo, "tag", TO_REF)

    outside_hash = commit(
        repo,
        "src/next.py",
        "NEXT_VERSION = \"v1.2.0\"\n",
        "feat: v1.2 范围外更新",
    )
    run_git(repo, "tag", "v1.2.0")
    return {
        "start": start_hash,
        "main": main_hash,
        "feature": feature_hash,
        "fix": fix_hash,
        "main_fix": main_fix_hash,
        "merge": merge_hash,
        "outside": outside_hash,
    }


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def install_cli(temporary_directory: Path) -> Path:
    """在临时虚拟环境中安装当前检出并返回生成的正式 CLI。"""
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
    run_command(
        [
            sys.executable,
            "-m",
            "pip",
            "--python",
            str(virtual_environment_python),
            "install",
            "--no-deps",
            "--no-build-isolation",
            str(ROOT),
        ],
        cwd=ROOT,
    )
    executable = virtual_environment / scripts_directory_name / (
        "release-notes-studio.exe" if os.name == "nt" else "release-notes-studio"
    )
    if not executable.is_file():
        raise RuntimeError(f"临时虚拟环境未生成 release-notes-studio：{executable}")
    return executable


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-notes-merge-range-smoke-") as temporary:
        temporary_directory = Path(temporary)
        executable = install_cli(temporary_directory)
        repo = temporary_directory / "repository"
        repo.mkdir()
        markdown_path = temporary_directory / "发布说明-v1.1.0.md"
        hashes = make_repository(repo)

        preview_result = run_command(
            [
                executable,
                "draft-range",
                FROM_REF,
                TO_REF,
                "--repo",
                str(repo),
                "--preview",
            ],
            cwd=ROOT,
        )
        preview = json.loads(preview_result.stdout)
        commits = preview["commits"]
        preview_hashes = [commit_entry["hash"] for commit_entry in commits]
        require(preview["from_hash"] == hashes["start"], "预览起始引用解析结果不正确")
        require(preview["to_hash"] == hashes["merge"], "预览目标引用解析结果不正确")
        require(len(preview_hashes) == len(set(preview_hashes)), "预览中同一提交出现多次")

        expected_hashes = {
            hashes["main"],
            hashes["feature"],
            hashes["fix"],
            hashes["main_fix"],
            hashes["merge"],
        }
        require(
            set(preview_hashes) == expected_hashes,
            "预览提交范围不正确，未完整覆盖主线、分支和合并提交，或包含了边界外提交",
        )
        require(hashes["start"] not in preview_hashes, "预览包含了起始标签提交")
        require(hashes["outside"] not in preview_hashes, "预览包含了目标标签之后的提交")

        merge_entries = [entry for entry in commits if entry["hash"] == hashes["merge"]]
        require(len(merge_entries) == 1, "预览缺少唯一的目标合并提交")
        merge_entry = merge_entries[0]
        require(merge_entry["is_merge"] is True, "预览未将目标提交标记为合并提交")
        require(merge_entry["body"] == MERGE_BODY, "预览未保留合并提交原始正文")

        run_command(
            [
                executable,
                "draft-range",
                FROM_REF,
                TO_REF,
                "--repo",
                str(repo),
                "--output",
                str(markdown_path),
            ],
            cwd=ROOT,
        )
        markdown = markdown_path.read_text(encoding="utf-8")
        for commit_hash in expected_hashes:
            require(
                markdown.count(commit_hash) == 1,
                f"Markdown 中范围内提交 {commit_hash} 未恰好出现一次",
            )
        require(hashes["start"] not in markdown, "Markdown 包含起始标签提交")
        require(hashes["outside"] not in markdown, "Markdown 包含目标标签之后的提交")
        require("合并并行报表能力" in markdown, "Markdown 未生成目标合并提交条目")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"合并历史版本范围冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("合并历史版本范围冒烟验证通过：预览提交唯一，范围边界和 Markdown 均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
