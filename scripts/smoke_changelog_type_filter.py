#!/usr/bin/env python3
"""以隔离的临时 Git 仓库冒烟验证发布说明提交类型筛选。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
GIT_ENVIRONMENT_KEYS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def isolated_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for key in GIT_ENVIRONMENT_KEYS:
        environment.pop(key, None)
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    environment["GIT_TERMINAL_PROMPT"] = "0"
    return environment


def run(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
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
        raise AssertionError(
            f"命令 {command!r} 退出码为 {result.returncode}；"
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
    return result


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def commit(
    repo: Path,
    environment: dict[str, str],
    filename: str,
    subject: str,
    index: int,
) -> None:
    (repo / filename).write_text(f"提交 {index}\n", encoding="utf-8")
    run_git(repo, environment, "add", "--", filename)
    run_git(repo, environment, "commit", "-q", "-m", subject)


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少 {expected!r}：{text}")


def smoke_test() -> None:
    environment = isolated_environment()
    with tempfile.TemporaryDirectory(prefix="release-notes-type-filter-") as temporary:
        repo = Path(temporary) / "repository"
        repo.mkdir()
        run_git(repo, environment, "init", "-q")
        run_git(repo, environment, "config", "user.name", "提交类型筛选冒烟验证")
        run_git(repo, environment, "config", "user.email", "type-filter@example.invalid")
        run_git(repo, environment, "config", "commit.gpgsign", "false")

        commit(repo, environment, "README.md", "初始化临时仓库", 0)
        run_git(repo, environment, "tag", "v1.0")
        commit(repo, environment, "feature.txt", "feat: 新增导出功能", 1)
        commit(repo, environment, "fix.txt", "fix: 修复中文路径解析", 2)
        commit(repo, environment, "maintenance.txt", "chore: 更新依赖清单", 3)
        run_git(repo, environment, "tag", "v1.1")

        cli_environment = environment.copy()
        cli_environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), cli_environment.get("PYTHONPATH", "")) if part
        )
        cli_environment["PYTHONDONTWRITEBYTECODE"] = "1"
        base_command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "generate",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
        ]

        selected = run(
            [*base_command, "--type", "feat", "--type", "maintenance"],
            cwd=ROOT,
            environment=cli_environment,
        )
        markdown = selected.stdout + selected.stderr
        require_contains(markdown, "新增导出功能", "筛选后的发布说明")
        require_contains(markdown, "更新依赖清单", "筛选后的发布说明")
        if "修复中文路径解析" in markdown:
            raise AssertionError(f"筛选结果包含未选择的 fix 类型提交：{markdown}")
        if "筛选类型" not in markdown:
            raise AssertionError(f"发布说明没有标明提交类型筛选范围：{markdown}")
        for selected_type, localized_name in (
            ("feat", "新增功能"),
            ("maintenance", "维护"),
        ):
            if selected_type not in markdown and localized_name not in markdown:
                raise AssertionError(
                    f"筛选范围标签没有体现类型 {selected_type!r}：{markdown}"
                )

        empty = run(
            [*base_command, "--type", "perf"],
            cwd=ROOT,
            environment=cli_environment,
        )
        empty_output = empty.stdout + empty.stderr
        if "没有" not in empty_output or "提交" not in empty_output or "筛选" not in empty_output:
            raise AssertionError(f"无匹配提交时缺少简体中文筛选提示：{empty_output}")
        if "No matching" in empty_output or "No commits" in empty_output:
            raise AssertionError(f"无匹配提交提示不应使用英文：{empty_output}")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"发布说明类型筛选冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("发布说明类型筛选冒烟验证通过：筛选范围、提交过滤及简体中文无匹配提示均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
