#!/usr/bin/env python3
"""以临时 Git 仓库端到端验证按组件分组的发布说明。"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
REMOTE_URL = "https://github.com/release-notes-smoke/component-groups"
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
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run(
    command: list[str], *, cwd: Path, environment: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
    result = run(["git", *arguments], cwd=repo, environment=environment)
    require_success(result, ["git", *arguments], "Git 操作")
    return result.stdout.strip()


def require_success(
    result: subprocess.CompletedProcess[str], command: list[str], context: str
) -> None:
    if result.returncode:
        raise AssertionError(
            f"{context}失败（退出码 {result.returncode}）：{command!r}\n"
            f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
        )


def commit(
    repo: Path,
    environment: dict[str, str],
    filename: str,
    content: str,
    subject: str,
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, environment, "add", "--", filename)
    run_git(repo, environment, "commit", "-q", "-m", subject)
    return run_git(repo, environment, "rev-parse", "HEAD")


def commit_without_files(
    repo: Path, environment: dict[str, str], subject: str
) -> str:
    run_git(repo, environment, "commit", "--allow-empty", "-q", "-m", subject)
    return run_git(repo, environment, "rev-parse", "HEAD")


def create_repository(repo: Path, environment: dict[str, str]) -> dict[str, str]:
    repo.mkdir()
    run_git(repo, environment, "init", "-q")
    run_git(repo, environment, "config", "user.name", "组件分组冒烟验证")
    run_git(repo, environment, "config", "user.email", "component-groups@example.invalid")
    run_git(repo, environment, "config", "commit.gpgsign", "false")
    run_git(repo, environment, "remote", "add", "origin", f"{REMOTE_URL}.git")
    commit(repo, environment, "README.md", "临时组件分组烟测仓库。\n", "chore: 初始化仓库")
    run_git(repo, environment, "tag", FROM_TAG)

    hashes = {
        "alpha": commit(
            repo,
            environment,
            "alpha/export.py",
            "def export():\n    return True\n",
            "feat: 新增 Alpha 导出接口",
        ),
        "beta": commit(
            repo,
            environment,
            "beta/config.py",
            "def load_config():\n    return {}\n",
            "fix: 修复 Beta 配置读取",
        ),
        "unknown": commit_without_files(
            repo,
            environment,
            "chore: 更新发布辅助工具",
        ),
        "root": commit(
            repo,
            environment,
            "LICENSE",
            "Synthetic smoke-test license text.\n",
            "docs: 更新根目录许可说明",
        ),
    }
    run_git(repo, environment, "tag", TO_TAG)
    hashes["outside"] = commit(
        repo,
        environment,
        "components/alpha/next.py",
        "def next_release():\n    return True\n",
        "feat: 范围外的 Alpha 能力",
    )
    return hashes


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少 {expected!r}：\n{text}")


def require_entry_group(
    markdown: str, title: str, expected_group: str, context: str
) -> str:
    headings: list[tuple[int, str]] = []
    matching_lines = []
    release_items = markdown.split("## 文件变更概览", 1)[0]
    for line in release_items.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            level = len(heading.group(1))
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, heading.group(2)))
        elif title in line:
            matching_lines.append((line, " / ".join(label for _, label in headings)))
    if len(matching_lines) != 1:
        raise AssertionError(
            f"{context}预期恰有一条 {title!r}，实际为 {matching_lines!r}"
        )
    line, group_path = matching_lines[0]
    if expected_group.casefold() not in group_path.casefold():
        raise AssertionError(
            f"{context}未置于 {expected_group!r} 分组；标题路径={group_path!r}，条目={line!r}"
        )
    return line


def require_source_link(
    markdown: str, title: str, group: str, commit_hash: str
) -> None:
    line = require_entry_group(markdown, title, group, f"{title} 分组")
    expected_link = f"[{commit_hash[:7]}]({REMOTE_URL}/commit/{commit_hash})"
    if expected_link not in line:
        raise AssertionError(f"{title} 未链接到对应 GitHub 提交 {expected_link!r}：{line}")


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-component-groups-") as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        environment = isolated_environment()
        hashes = create_repository(repo, environment)
        output = temporary_directory / "component-release-notes.md"
        command = [
            sys.executable,
            "-B",
            "-m",
            "release_notes_studio",
            "generate",
            FROM_TAG,
            TO_TAG,
            "--group-by-component",
            "--output",
            str(output),
        ]
        result = run(command, cwd=repo, environment=environment)
        require_success(result, command, "按组件分组发布说明 CLI")
        if not output.is_file():
            raise AssertionError(f"CLI 未写出 Markdown 文件：{output}")
        markdown = output.read_text(encoding="utf-8")
        if not markdown.strip():
            raise AssertionError("CLI 写出的 Markdown 文件为空。")

        require_contains(
            markdown,
            f"原始 Git 提交范围：{FROM_TAG}..{TO_TAG}",
            "版本范围",
        )
        require_source_link(markdown, "新增 Alpha 导出接口", "alpha", hashes["alpha"])
        require_source_link(markdown, "修复 Beta 配置读取", "beta", hashes["beta"])
        require_source_link(
            markdown, "更新发布辅助工具", "未归类组件", hashes["unknown"]
        )
        require_source_link(
            markdown, "更新根目录许可说明", "仓库根目录", hashes["root"]
        )
        for out_of_range_value in ("范围外的 Alpha 能力", hashes["outside"]):
            if out_of_range_value in markdown:
                raise AssertionError(f"Markdown 意外包含版本范围外内容：{out_of_range_value!r}")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"发布说明组件分组冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("发布说明组件分组冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
