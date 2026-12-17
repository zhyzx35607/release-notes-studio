#!/usr/bin/env python3
"""用真实 Git 提交验证版本范围内的贡献者预览与 Markdown 导出。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run_command(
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
        details = [f"命令执行失败（退出码 {result.returncode}）：{command!r}"]
        if result.stdout:
            details.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"stderr:\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(
    repo: Path,
    *arguments: str,
    environment: dict[str, str],
) -> str:
    result = run_command(
        ["git", "-C", str(repo), *arguments],
        cwd=ROOT,
        environment=environment,
    )
    return result.stdout.strip()


def commit(
    repo: Path,
    filename: str,
    content: str,
    subject: str,
    author: str,
    email: str,
    *,
    environment: dict[str, str],
) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "config", "user.name", author, environment=environment)
    run_git(repo, "config", "user.email", email, environment=environment)
    commit_environment = environment.copy()
    commit_environment.update(
        {
            "GIT_AUTHOR_NAME": author,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": author,
            "GIT_COMMITTER_EMAIL": email,
        }
    )
    run_git(repo, "add", "--", filename, environment=commit_environment)
    run_git(
        repo,
        "commit",
        "-q",
        "-m",
        subject,
        environment=commit_environment,
    )


def create_repository(repo: Path, environment: dict[str, str]) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q", environment=environment)
    run_git(repo, "config", "commit.gpgsign", "false", environment=environment)

    commit(
        repo,
        "start.txt",
        "起始版本内容\n",
        "chore: 建立起始版本",
        "范围起点外作者",
        "range-start@example.invalid",
        environment=environment,
    )
    run_git(repo, "tag", "v1.0", environment=environment)

    commit(
        repo,
        "alice-first.txt",
        "第一项变更\n",
        "feat: 新增第一项变更",
        "Alice Smith",
        "alice@example.invalid",
        environment=environment,
    )
    commit(
        repo,
        "alice-second.txt",
        "第二项变更\n",
        "fix: 修复第二项变更",
        "Alice Smith",
        "alice@example.invalid",
        environment=environment,
    )
    commit(
        repo,
        "bob.txt",
        "第三项变更\n",
        "feat: 新增第三项变更",
        "Bob Lee",
        "bob@example.invalid",
        environment=environment,
    )
    run_git(repo, "tag", "v1.1", environment=environment)

    commit(
        repo,
        "after.txt",
        "后续版本内容\n",
        "feat: 后续版本变更",
        "范围终点外作者",
        "range-after@example.invalid",
        environment=environment,
    )


def require_contributors(markdown: str, context: str) -> None:
    _, separator, remainder = markdown.partition("## 贡献者")
    if not separator:
        raise AssertionError(f"{context}缺少“## 贡献者”章节")

    contributor_section = remainder.split("\n## ", maxsplit=1)[0]
    for author in ("Alice Smith", "Bob Lee"):
        count = contributor_section.count(author)
        if count != 1:
            raise AssertionError(f"{context}应恰好列出一次 {author!r}，实际为 {count} 次")
    for author in ("范围起点外作者", "范围终点外作者"):
        if author in markdown:
            raise AssertionError(f"{context}不应包含范围外作者 {author!r}")


def smoke_test() -> None:
    temporary_root = os.environ.get("TMPDIR") or None
    if temporary_root:
        temporary_root = str(Path(temporary_root).expanduser())
        Path(temporary_root).mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="release-contributors-smoke-",
        dir=temporary_root,
    ) as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        output = temporary_directory / "release-notes.md"
        create_repository(repo, os.environ.copy())

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "draft-range",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
        ]

        preview = run_command(command, cwd=ROOT, environment=environment)
        require_contributors(preview.stdout, "终端预览")

        run_command(
            [*command, "-o", str(output)],
            cwd=ROOT,
            environment=environment,
        )
        require_contributors(output.read_text(encoding="utf-8"), "Markdown 文件导出")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"贡献者版本范围冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("贡献者版本范围冒烟验证通过：预览与 Markdown 导出均包含范围内作者、排除范围外作者，并将重复作者去重。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
