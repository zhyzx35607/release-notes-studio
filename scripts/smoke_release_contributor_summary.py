#!/usr/bin/env python3
"""以真实 Git 提交验证贡献者摘要的范围、追溯信息与 Markdown 导出。"""

from __future__ import annotations

import os
from pathlib import Path
import re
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
    *,
    environment: dict[str, str],
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    author_email = author.lower().replace(" ", ".") + "@example.invalid"
    commit_environment = environment.copy()
    commit_environment.update(
        {
            "GIT_AUTHOR_NAME": author,
            "GIT_AUTHOR_EMAIL": author_email,
            "GIT_COMMITTER_NAME": author,
            "GIT_COMMITTER_EMAIL": author_email,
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
    return run_git(repo, "rev-parse", "HEAD", environment=commit_environment)


def create_repository(repo: Path, environment: dict[str, str]) -> dict[str, str]:
    repo.mkdir()
    run_git(repo, "init", "-q", environment=environment)
    run_git(repo, "config", "commit.gpgsign", "false", environment=environment)
    run_git(repo, "config", "user.name", "Smoke Default", environment=environment)
    run_git(
        repo,
        "config",
        "user.email",
        "smoke-default@example.invalid",
        environment=environment,
    )

    hashes = {
        "start": commit(
            repo,
            "start.txt",
            "独占范围起始边界\n",
            "维护：独占范围起始边界",
            "Boundary Author",
            environment=environment,
        )
    }
    run_git(repo, "tag", "v1.0", environment=environment)
    hashes["alice_first"] = commit(
        repo,
        "alice-first.txt",
        "Alice 的第一项变更\n",
        "新增：Alice 的第一项变更",
        "Alice Example",
        environment=environment,
    )
    hashes["alice_second"] = commit(
        repo,
        "alice-second.txt",
        "Alice 的第二项变更\n",
        "修复：Alice 的第二项变更",
        "Alice Example",
        environment=environment,
    )
    hashes["bob_end"] = commit(
        repo,
        "bob-end.txt",
        "Bob 的终点范围内变更\n",
        "新增：Bob 的终点范围内变更",
        "Bob Example",
        environment=environment,
    )
    run_git(repo, "tag", "v1.1", environment=environment)
    hashes["outside"] = commit(
        repo,
        "outside.txt",
        "终点之后的范围外变更\n",
        "维护：终点之后的范围外变更",
        "Outside Author",
        environment=environment,
    )
    return hashes


def require_author_count(text: str, author: str, count: int, context: str) -> None:
    author_lines = [line for line in text.splitlines() if author in line]
    expected_count = re.compile(rf"(?<!\d){count}(?!\d)")
    if not any(expected_count.search(line) for line in author_lines):
        raise AssertionError(
            f"{context}中 {author!r} 的提交数应为 {count}；相关行：{author_lines!r}"
        )


def require_range_records(
    text: str,
    hashes: dict[str, str],
    context: str,
) -> None:
    expected = {
        "alice_first": "新增：Alice 的第一项变更",
        "alice_second": "修复：Alice 的第二项变更",
        "bob_end": "新增：Bob 的终点范围内变更",
    }
    for key, subject in expected.items():
        commit_hash = hashes[key]
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit_hash):
            raise AssertionError(f"Git 未返回完整提交哈希：{commit_hash!r}")
        if commit_hash not in text:
            raise AssertionError(f"{context}缺少完整来源提交哈希 {commit_hash!r}")
        if subject not in text:
            raise AssertionError(f"{context}缺少来源提交说明 {subject!r}")

    for key, subject in (
        ("start", "维护：独占范围起始边界"),
        ("outside", "维护：终点之后的范围外变更"),
    ):
        if hashes[key] in text:
            raise AssertionError(f"{context}包含范围外完整提交哈希 {hashes[key]!r}")
        if subject in text:
            raise AssertionError(f"{context}包含范围外提交说明 {subject!r}")


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(
        prefix="release-contributor-summary-",
        dir=tempfile.gettempdir(),
    ) as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        output = temporary_directory / "contributors.md"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        hashes = create_repository(repo, environment)

        run = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "contributor-summary",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--markdown-output",
                str(output),
            ],
            cwd=ROOT,
            environment=environment,
        )
        if not output.is_file():
            raise AssertionError("CLI 未创建贡献者 Markdown 输出文件")
        markdown = output.read_text(encoding="utf-8")
        if not markdown.strip():
            raise AssertionError("贡献者 Markdown 输出文件为空")

        for context, text in (("终端摘要", run.stdout), ("Markdown 文件", markdown)):
            require_author_count(text, "Alice Example", 2, context)
            require_author_count(text, "Bob Example", 1, context)
            require_range_records(text, hashes, context)
            if "@example.invalid" in text:
                raise AssertionError(f"{context}不应显示作者电子邮件地址")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"贡献者摘要冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("贡献者摘要冒烟验证通过：作者计数、提交范围、来源哈希与 Markdown 导出均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
