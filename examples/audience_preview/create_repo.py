#!/usr/bin/env python3
"""Create a local, synthetic Git history for audience-preview examples."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"


def run_git(repository: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
    )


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
    for key, value in {
        "user.name": "Audience Preview Example",
        "user.email": "audience-preview@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repository, "config", key, value)

    commit(repository, "README.md", "本地合成受众预览示例。\n", "chore: 初始化示例仓库")
    run_git(repository, "tag", FROM_REF)
    commit(
        repository,
        "src/filter.py",
        "def filter_by_status(items):\n    return items\n",
        "feat: 新增状态筛选",
    )
    commit(
        repository,
        "src/renderer.py",
        "def render_release(items):\n    return items\n",
        "refactor: 拆分内部渲染器",
    )
    run_git(repository, "tag", TO_REF)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="要创建的空目录或新目录")
    args = parser.parse_args()
    try:
        create_repository(args.directory.expanduser().resolve())
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.error(str(error))
    print(f"本地合成仓库已创建：{args.directory.expanduser().resolve()}")
    print(f"版本范围：{FROM_REF}..{TO_REF}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
