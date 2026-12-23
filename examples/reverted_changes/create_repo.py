#!/usr/bin/env python3
"""创建包含普通变更和 Git 撤销关系的本地合成仓库。"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


def run_git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        detail = result.stderr.strip() or "Git 命令执行失败。"
        raise RuntimeError(f"Git 操作失败：{detail}")
    return result.stdout.strip()


def commit(repository: Path, filename: str, content: str, subject: str) -> str:
    destination = repository / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repository, "add", "--", filename)
    run_git(repository, "commit", "-q", "-m", subject)
    return run_git(repository, "rev-parse", "HEAD")


def revert(repository: Path, target_hash: str) -> str:
    run_git(repository, "revert", "--no-edit", target_hash)
    return run_git(repository, "rev-parse", "HEAD")


def create_repository(repository: Path) -> None:
    if repository.exists() and any(repository.iterdir()):
        raise ValueError(f"目标目录必须不存在或为空：{repository}")
    repository.mkdir(parents=True, exist_ok=True)
    run_git(repository, "init", "-q")
    run_git(
        repository,
        "remote",
        "add",
        "origin",
        "https://github.com/example/reverted-changes-demo.git",
    )
    for key, value in {
        "user.name": "撤销关系示例",
        "user.email": "reverted-changes@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repository, "config", key, value)

    commit(repository, "说明.md", "本地合成撤销关系示例。\n", "chore: 初始化演示仓库")
    run_git(repository, "tag", "v1.0.0")

    in_range_target = commit(
        repository,
        "功能/批量导出.md",
        "新增批量导出功能。\n",
        "feat: 新增批量导出",
    )
    commit(
        repository,
        "修复/空目录.md",
        "修复导出空目录时的提示。\n",
        "fix: 修复导出空目录提示",
    )
    revert(repository, in_range_target)
    run_git(repository, "tag", "v1.1.0")

    out_of_range_target = commit(
        repository,
        "功能/配置模板.md",
        "新增配置模板导入功能。\n",
        "feat: 新增配置模板导入",
    )
    run_git(repository, "tag", "v1.2.0")
    revert(repository, out_of_range_target)
    run_git(repository, "tag", "v1.3.0")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="创建包含普通变更、范围内已撤销变更和范围外撤销提交的合成示例仓库。"
    )
    parser.add_argument("directory", type=Path, help="要创建的空目录或新目录")
    args = parser.parse_args()
    repository = args.directory.expanduser().resolve()
    try:
        create_repository(repository)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    print(f"演示仓库：{repository}")
    print("范围内演示：普通变更 + 已撤销变更（v1.0.0..v1.1.0）")
    print("范围外演示：撤销提交 + 待人工审阅（v1.2.0..v1.3.0）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
