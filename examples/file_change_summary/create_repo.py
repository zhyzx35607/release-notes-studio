#!/usr/bin/env python3
"""创建文件变更概览示例使用的本地合成 Git 仓库。"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess


FROM_REF = "v1.0"
TO_REF = "v1.1"
REMOTE_URL = "https://github.com/example/file-change-summary-demo.git"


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


def commit(
    repository: Path,
    changes: dict[str, str | None],
    subject: str,
    timestamp: str,
) -> None:
    for filename, content in changes.items():
        destination = repository / filename
        if content is None:
            destination.unlink()
            run_git(repository, "add", "-u", "--", filename)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        run_git(repository, "add", "--", filename)

    date = datetime.fromisoformat(timestamp).replace(tzinfo=timezone.utc).isoformat()
    commit_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "文件变更概览示例",
        "GIT_AUTHOR_EMAIL": "file-change-summary@example.invalid",
        "GIT_COMMITTER_NAME": "文件变更概览示例",
        "GIT_COMMITTER_EMAIL": "file-change-summary@example.invalid",
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
    }
    run_git(repository, "commit", "-q", "-m", subject, env=commit_env)


def create_repository(repository: Path) -> None:
    if repository.exists() and any(repository.iterdir()):
        raise ValueError(f"目标目录必须不存在或为空：{repository}")
    repository.mkdir(parents=True, exist_ok=True)
    run_git(repository, "init", "-q")
    run_git(repository, "remote", "add", "origin", REMOTE_URL)
    for key, value in {
        "user.name": "文件变更概览示例",
        "user.email": "file-change-summary@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repository, "config", key, value)

    commit(
        repository,
        {
            "README.md": "本地合成文件变更概览示例。\n",
            "src/legacy.py": "def legacy_value():\n    return 'old'\n",
            "docs/usage.md": "初始使用说明。\n",
        },
        "chore: 初始化示例仓库",
        "2025-01-01T09:00:00",
    )
    run_git(repository, "tag", FROM_REF)

    commit(
        repository,
        {
            "src/export.py": "def export_release(items):\n    return items\n",
            "docs/usage.md": "初始使用说明。\n\n新增导出说明。\n",
        },
        "feat: 新增批量导出说明",
        "2025-01-02T09:00:00",
    )
    commit(
        repository,
        {
            "docs/usage.md": "初始使用说明。\n\n新增 Markdown 导出说明。\n",
            "src/legacy.py": None,
        },
        "fix: 更新导出说明并移除旧接口",
        "2025-01-03T09:00:00",
    )
    commit(
        repository,
        {"src/validation.py": "def validate_destination(path):\n    return bool(path)\n"},
        "fix: 新增导出目标校验",
        "2025-01-04T09:00:00",
    )
    run_git(repository, "tag", TO_REF)


def main() -> int:
    parser = argparse.ArgumentParser(description="创建文件变更概览演示用的本地合成仓库。")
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
