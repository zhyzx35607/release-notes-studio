#!/usr/bin/env python3
"""创建用于多格式发布说明演示的本地合成 Git 仓库。"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


FROM_REF = "v1.0"
TO_REF = "v1.1"
REMOTE_URL = "https://github.com/example/multi-format-release-demo.git"


def run_git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def commit(repository: Path, filename: str, content: str, subject: str) -> None:
    destination = repository / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repository, "add", "--", filename)
    run_git(repository, "commit", "-q", "-m", subject)


def create_repository(repository: Path) -> None:
    if repository.exists() and any(repository.iterdir()):
        raise ValueError(f"目标目录必须不存在或为空：{repository}")
    repository.mkdir(parents=True, exist_ok=True)
    run_git(repository, "init", "-q")
    run_git(repository, "remote", "add", "origin", REMOTE_URL)
    for key, value in {
        "user.name": "多格式发布说明示例",
        "user.email": "multi-format-release@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repository, "config", key, value)

    commit(repository, "README.md", "本地合成多格式发布说明示例。\n", "chore: 初始化示例仓库")
    run_git(repository, "tag", FROM_REF)
    commit(
        repository,
        "src/export.py",
        "def export_release(items):\n    return items\n",
        "feat: 新增批量导出",
    )
    commit(
        repository,
        "src/validation.py",
        "def validate_destination(path):\n    return bool(path)\n",
        "fix: 校验导出目标路径",
    )
    run_git(repository, "tag", TO_REF)


def main() -> int:
    parser = argparse.ArgumentParser(description="创建多格式发布说明演示用的本地合成仓库。")
    parser.add_argument("directory", type=Path, help="要创建的空目录或新目录")
    args = parser.parse_args()
    repository = args.directory.expanduser().resolve()
    try:
        create_repository(repository)
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.error(str(error))
    print(f"演示仓库：{repository}")
    print(f"版本范围：{FROM_REF}..{TO_REF}")
    print(f"演示来源：{REMOTE_URL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
