#!/usr/bin/env python3
"""以临时 Git 仓库冒烟验证提交摘要分类。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
    expected: int | None = 0,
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
    if expected is not None and result.returncode != expected:
        raise AssertionError(
            f"命令 {command!r} 预期退出码 {expected}，实际为 {result.returncode}；"
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
    return result


def run_git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def commit(repo: Path, subject: str, index: int) -> str:
    filename = repo / f"记录-{index}.txt"
    filename.write_text(f"提交 {index}\n", encoding="utf-8")
    run_git(repo, "add", filename.name)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-commit-categories-") as temporary:
        repo = Path(temporary) / "repository"
        repo.mkdir()
        run_git(repo, "init", "-q")
        run_git(repo, "config", "user.name", "提交分类冒烟验证")
        run_git(repo, "config", "user.email", "commit-categories@example.invalid")
        run_git(repo, "config", "commit.gpgsign", "false")

        commit(repo, "初始化临时仓库", 0)
        run_git(repo, "tag", "v1.0")
        hashes = {
            "feature": commit(repo, "feat: 新增导出功能", 1),
            "fix": commit(repo, "fix: 修复中文路径解析", 2),
            "maintenance": commit(repo, "chore: 更新依赖清单", 3),
        }
        run_git(repo, "tag", "v1.1")
        outside_hash = commit(repo, "feat: 新增范围外功能", 4)

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part
            for part in (str(ROOT), environment.get("PYTHONPATH", ""))
            if part
        )
        command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "commit-summary",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
        ]
        result = run(command, cwd=ROOT, environment=environment)
        output = result.stdout + result.stderr

        for category, summary, key in (
            ("新增功能", "新增导出功能", "feature"),
            ("修复", "修复中文路径解析", "fix"),
            ("维护变更", "更新依赖清单", "maintenance"),
        ):
            if f"## {category}" not in output:
                raise AssertionError(f"提交摘要缺少分类 {category!r}：{output}")
            expected_line = f"- {summary} (`{hashes[key][:7]}`)"
            if expected_line not in output:
                raise AssertionError(f"提交摘要缺少说明或 7 位短哈希 {expected_line!r}：{output}")
        for conventional_prefix in ("feat:", "fix:", "chore:"):
            if conventional_prefix in output:
                raise AssertionError(f"提交摘要未剥离前缀 {conventional_prefix!r}：{output}")
        if "初始化临时仓库" in output or "新增范围外功能" in output:
            raise AssertionError(f"提交摘要包含目标范围之外的提交：{output}")
        if outside_hash[:7] in output:
            raise AssertionError(f"提交摘要包含范围外哈希 {outside_hash[:7]!r}：{output}")

        empty = run(
            [*command[:3], "commit-summary", "v1.1", "v1.1", *command[6:]],
            cwd=ROOT,
            environment=environment,
        )
        if "没有提交" not in empty.stdout + empty.stderr:
            raise AssertionError(f"相同引用空范围缺少友好提示：{empty.stdout}{empty.stderr}")

        invalid = run(
            [*command[:3], "commit-summary", "不存在的版本", "v1.1", *command[6:]],
            cwd=ROOT,
            environment=environment,
            expected=None,
        )
        invalid_output = invalid.stdout + invalid.stderr
        if invalid.returncode == 0:
            raise AssertionError(f"无效引用不应成功：{invalid_output}")
        if "不存在的版本" not in invalid_output or "无法" not in invalid_output:
            raise AssertionError(f"无效引用缺少清晰中文错误：{invalid_output}")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"提交摘要分类冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("提交摘要分类冒烟验证通过：分类、可读说明、7 位哈希及引用范围均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
