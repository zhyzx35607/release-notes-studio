#!/usr/bin/env python3
"""Smoke-test release-note drafts generated from a real Git tag range."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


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
        details = [f"Command failed with exit code {result.returncode}: {command!r}"]
        if result.stdout:
            details.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"stderr:\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(repo: Path, *arguments: str) -> str:
    result = run_command(["git", "-C", str(repo), *arguments], cwd=ROOT)
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> None:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "版本范围冒烟验证")
    run_git(repo, "config", "user.email", "git-range-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    commit(repo, "README.md", "临时冒烟仓库\n", "chore: 初始化冒烟仓库")
    run_git(repo, "tag", "v1.0")

    commit(repo, "src/export.py", "def export_release_notes(): pass\n", "feat: 新增导出流程")
    commit(repo, "src/paths.py", "def normalize_path(path): return path\n", "fix: 修复含空格路径处理")
    commit(repo, "release-metadata.txt", "版本发布元数据\n", "更新版本发布元数据")
    commit(repo, "docs/internal.md", "内部版本说明\n", "docs: 记录内部版本说明")
    commit(repo, "release-v1.1.txt", "版本 1.1 发布\n", "feat: 完成 1.1 版本发布")
    run_git(repo, "tag", "v1.1")

    commit(repo, "src/next.py", "def next_release(): pass\n", "feat: 新增发布后的变更")
    run_git(repo, "tag", "v1.2")


def require_contains(markdown: str, text: str, context: str) -> None:
    if text not in markdown:
        raise AssertionError(f"{context}: expected {text!r} in exported Markdown")


def require_absent(markdown: str, text: str, context: str) -> None:
    if text in markdown:
        raise AssertionError(f"{context}: did not expect {text!r} in exported Markdown")


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-notes-git-range-smoke-") as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        repo.mkdir()
        output = temporary_directory / "release-notes.md"
        make_repository(repo)

        environment = os.environ.copy()
        existing_pythonpath = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), existing_pythonpath) if part
        )
        run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--title",
                "冒烟验证：1.1 版本说明",
                "--output",
                str(output),
            ],
            cwd=ROOT,
            environment=environment,
        )

        markdown = output.read_text(encoding="utf-8")
        require_contains(markdown, "# 冒烟验证：1.1 版本说明", "版本说明标题")
        require_contains(markdown, "## 新增功能", "新增功能分类")
        require_contains(markdown, "- 新增导出流程", "新增功能提交")
        require_contains(markdown, "- 完成 1.1 版本发布", "包含目标标签提交")
        require_contains(markdown, "## 修复", "修复分类")
        require_contains(markdown, "- 修复含空格路径处理", "修复提交")
        require_contains(markdown, "## 其他变更", "其他变更分类")
        require_contains(markdown, "- 更新版本发布元数据", "无前缀提交")
        require_absent(markdown, "初始化冒烟仓库", "不包含起始标签提交")
        require_absent(markdown, "记录内部版本说明", "隐藏文档提交")
        require_absent(markdown, "新增发布后的变更", "不包含目标标签之后的提交")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Git 标签范围版本说明冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Git 标签范围版本说明冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
