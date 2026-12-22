#!/usr/bin/env python3
"""创建破坏性变更示例使用的本地合成 Git 仓库。"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


FROM_REF = "v1.0"
TO_REF = "v1.1"
REMOTE_URL = "https://github.com/example/breaking-changes-demo.git"


def run_git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def commit(
    repository: Path,
    files: dict[str, str],
    subject: str,
    body: str | None = None,
) -> None:
    for filename, content in files.items():
        destination = repository / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        run_git(repository, "add", "--", filename)
    arguments = ["commit", "-q", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    run_git(repository, *arguments)


def create_repository(repository: Path) -> None:
    if repository.exists() and any(repository.iterdir()):
        raise ValueError(f"目标目录必须不存在或为空：{repository}")
    repository.mkdir(parents=True, exist_ok=True)
    run_git(repository, "init", "-q")
    run_git(repository, "remote", "add", "origin", REMOTE_URL)
    for key, value in {
        "user.name": "破坏性变更示例",
        "user.email": "breaking-changes@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repository, "config", key, value)

    commit(repository, {"README.md": "本地合成破坏性变更示例。\n"}, "chore: 初始化示例仓库")
    run_git(repository, "tag", FROM_REF)
    commit(
        repository,
        {"api/client.py": "def request(endpoint):\n    return endpoint\n"},
        "feat(api)!: 移除旧版请求参数",
    )
    commit(
        repository,
        {"config/settings.py": "ENDPOINT_KEY = 'endpoint'\n"},
        "fix(config): 将配置字段改为 endpoint",
        "BREAKING CHANGE: 配置字段 `url` 已重命名为 `endpoint`。",
    )
    commit(
        repository,
        {"README.md": "本地合成破坏性变更示例。\n\n已更新接口和配置。\n"},
        "docs: 补充版本说明",
    )
    run_git(repository, "tag", TO_REF)


def main() -> int:
    parser = argparse.ArgumentParser(description="创建破坏性变更演示用的本地合成仓库。")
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
