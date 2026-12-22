#!/usr/bin/env python3
"""创建用于贡献者摘要演示的本地合成 Git 仓库。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess


FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"


def run_git(repository: Path, *arguments: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return result.stdout.strip()


def commit(repository: Path, filename: str, content: str, subject: str, author: str, index: int) -> None:
    destination = repository / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repository, "add", "--", filename)

    timestamp = f"2024-01-01T00:{index:02d}:00+0000"
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": author,
            "GIT_AUTHOR_EMAIL": f"{author}@example.invalid",
            "GIT_AUTHOR_DATE": timestamp,
            "GIT_COMMITTER_DATE": timestamp,
        }
    )
    run_git(repository, "commit", "-q", "-m", subject, env=env)


def create_repository(repository: Path) -> None:
    if repository.exists() and any(repository.iterdir()):
        raise ValueError(f"目标目录必须不存在或为空：{repository}")
    repository.mkdir(parents=True, exist_ok=True)
    run_git(repository, "init", "-q")
    for key, value in {
        "user.name": "示例维护者",
        "user.email": "maintainer@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repository, "config", key, value)

    commit(repository, "README.md", "本地合成贡献者摘要示例。\n", "建立项目初始版本", "基线作者", 0)
    run_git(repository, "tag", FROM_REF)
    commit(repository, "src/export.py", "def export_users(users):\n    return list(users)\n", "新增用户导出功能", "王明", 1)
    commit(
        repository,
        "src/export.py",
        "def export_users(users, filename):\n    if not filename.endswith('.csv'):\n        raise ValueError('仅支持 CSV 文件')\n    return list(users)\n",
        "修复导出文件名检查",
        "陈青",
        2,
    )
    commit(repository, "docs/使用说明.md", "运行导出命令后检查生成文件。\n", "补充导出操作说明", "王明", 3)
    commit(repository, "src/提示.py", "下载完成后显示结果。\n", "优化下载提示信息", "李白", 4)
    run_git(repository, "tag", TO_REF)
    commit(repository, "src/import.py", "def import_users(rows):\n    return list(rows)\n", "新增用户导入功能", "范围外作者", 5)


def main() -> int:
    parser = argparse.ArgumentParser(description="创建贡献者摘要演示用的本地合成仓库。")
    parser.add_argument("directory", type=Path, help="要创建的空目录或新目录")
    args = parser.parse_args()
    repository = args.directory.expanduser().resolve()
    try:
        create_repository(repository)
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.error(str(error))
    print(f"演示仓库：{repository}")
    print(f"版本范围：{FROM_REF}..{TO_REF}")
    print("范围内作者：王明（2 条）、陈青（1 条）、李白（1 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
