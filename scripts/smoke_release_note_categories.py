#!/usr/bin/env python3
"""Smoke-test conventional release-note categories through the real range CLI."""

from __future__ import annotations

import os
from pathlib import Path
import re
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
    return run_command(["git", "-C", str(repo), *arguments], cwd=ROOT).stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> dict[str, str]:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "发布说明分类冒烟验证")
    run_git(repo, "config", "user.email", "release-note-categories@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    start_hash = commit(repo, "README.md", "临时冒烟仓库\n", "初始化分类冒烟仓库")
    run_git(repo, "tag", "v1.0")
    feature_hash = commit(repo, "src/export.py", "def export(): pass\n", "feat: 新增导出功能")
    fix_hash = commit(repo, "src/path.py", "def resolve(): pass\n", "fix: 修复路径解析")
    performance_hash = commit(repo, "src/search.py", "def search(): pass\n", "perf: 优化搜索速度")
    maintenance_hash = commit(
        repo,
        "deps.txt",
        "library==1.0\n",
        "chore: 更新依赖清单",
    )
    other_hash = commit(repo, "release/config.txt", "channel=stable\n", "更新配置记录")
    run_git(repo, "tag", "v1.1")
    outside_hash = commit(repo, "src/after.py", "def after(): pass\n", "feat: 新增范围外功能")

    return {
        "start": start_hash,
        "feature": feature_hash,
        "fix": fix_hash,
        "performance": performance_hash,
        "maintenance": maintenance_hash,
        "other": other_hash,
        "outside": outside_hash,
    }


def require_contains(markdown: str, text: str, context: str) -> None:
    if text not in markdown:
        raise AssertionError(f"{context}: expected {text!r}")


def require_absent(markdown: str, text: str, context: str) -> None:
    if text in markdown:
        raise AssertionError(f"{context}: did not expect {text!r}")


def require_section_contains(markdown: str, heading: str, text: str, context: str) -> None:
    section_start = markdown.find(f"## {heading}\n")
    if section_start < 0:
        raise AssertionError(f"{context}: missing category heading {heading!r}")
    next_section = markdown.find("\n## ", section_start + len(heading) + 4)
    section = markdown[section_start:] if next_section < 0 else markdown[section_start:next_section]
    if text not in section:
        raise AssertionError(f"{context}: expected {text!r} under {heading!r}")


def require_full_hash(markdown: str, commit_hash: str, context: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit_hash):
        raise AssertionError(f"{context}: Git did not return a full commit hash: {commit_hash!r}")
    require_contains(markdown, f"`{commit_hash}`", context)


def require_categories(markdown: str, hashes: dict[str, str], context: str) -> None:
    require_contains(markdown, "## 新增功能", f"{context}: feature category")
    require_section_contains(
        markdown,
        "新增功能",
        f"新增导出功能（提交：`{hashes['feature']}`）",
        f"{context}: feat item",
    )
    require_contains(markdown, "## 修复", f"{context}: fix category")
    require_section_contains(
        markdown,
        "修复",
        f"修复路径解析（提交：`{hashes['fix']}`）",
        f"{context}: fix item",
    )
    require_contains(markdown, "## 性能优化", f"{context}: performance category")
    require_section_contains(
        markdown,
        "性能优化",
        f"优化搜索速度（提交：`{hashes['performance']}`）",
        f"{context}: perf item",
    )
    require_contains(markdown, "## 维护", f"{context}: chore category")
    require_section_contains(
        markdown,
        "维护",
        f"更新依赖清单（提交：`{hashes['maintenance']}`）",
        f"{context}: chore item",
    )
    require_contains(markdown, "## 其他变更", f"{context}: default category")
    require_section_contains(
        markdown,
        "其他变更",
        f"更新配置记录（提交：`{hashes['other']}`）",
        f"{context}: unlabeled item defaults to 其他变更",
    )
    require_absent(markdown, "chore: 更新依赖清单", f"{context}: conventional prefix is stripped")
    require_absent(markdown, "初始化分类冒烟仓库", f"{context}: start tag is excluded")
    require_absent(markdown, "新增范围外功能", f"{context}: commit after target tag is excluded")
    require_absent(markdown, hashes["start"], f"{context}: start hash is excluded")
    require_absent(markdown, hashes["outside"], f"{context}: out-of-range hash is excluded")


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-note-categories-smoke-") as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        repo.mkdir()
        hashes = make_repository(repo)

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )

        preview = run_command(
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
                "冒烟验证：分类发布说明",
            ],
            cwd=ROOT,
            environment=environment,
        )
        require_categories(preview.stdout, hashes, "terminal preview")

        for command_name, output_name in (
            ("draft-range", "draft-range.md"),
            ("tag-range", "tag-range.md"),
        ):
            output = temporary_directory / output_name
            result = run_command(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    command_name,
                    "v1.0",
                    "v1.1",
                    "--repo",
                    str(repo),
                    "--title",
                    "冒烟验证：分类发布说明",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                environment=environment,
            )
            require_contains(result.stdout, "发布说明草稿已导出", f"{command_name}: export stdout")
            require_contains(result.stdout, "读取 5 条提交", f"{command_name}: commit count")
            require_absent(result.stdout, "## 新增功能", f"{command_name}: output mode does not preview Markdown")
            require_categories(output.read_text(encoding="utf-8"), hashes, f"{command_name} export")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"发布说明分类冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print(
        "发布说明分类冒烟验证通过："
        "feat→新增功能、fix→修复、perf→性能优化、chore→维护、无前缀提交→其他变更；"
        "draft-range/tag-range 预览与导出、完整提交哈希追溯均正确。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
