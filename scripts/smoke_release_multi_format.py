#!/usr/bin/env python3
"""Smoke-test matching summary and Markdown exports from a real Git tag range."""

from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


REMOTE_WEB_URL = "https://github.com/release-notes-smoke/multi-format"
SOURCE_LINK_PATTERN = re.compile(
    r"\[([0-9a-f]{7})\]\((https://[^)]+/commit/([0-9a-f]{40}))\)"
)
EXPECTED_TITLES = (
    "增加多格式导出接口",
    "修复摘要中的来源链接",
    "优化范围内提交分类",
)
OUT_OF_RANGE_TITLES = ("初始化多格式冒烟仓库", "范围之后的提交")


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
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


def describe_result(
    result: subprocess.CompletedProcess[str],
    command: list[str],
    *,
    cwd: Path,
) -> str:
    details = [
        f"Command: {shlex.join(command)}",
        f"Working directory: {cwd}",
        f"Exit code: {result.returncode}",
    ]
    if result.stdout:
        details.append(f"stdout:\n{result.stdout.rstrip()}")
    if result.stderr:
        details.append(f"stderr:\n{result.stderr.rstrip()}")
    return "\n".join(details)


def require_success(
    result: subprocess.CompletedProcess[str],
    command: list[str],
    *,
    cwd: Path,
    context: str,
) -> None:
    if result.returncode:
        raise RuntimeError(f"{context} failed:\n{describe_result(result, command, cwd=cwd)}")


def run_git(repo: Path, *arguments: str) -> str:
    command = ["git", "-C", str(repo), *arguments]
    result = run_command(command, cwd=repo.parent)
    require_success(result, command, cwd=repo.parent, context="Git operation")
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> dict[str, str]:
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "Multi-format smoke test")
    run_git(repo, "config", "user.email", "multi-format-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")
    run_git(
        repo,
        "remote",
        "add",
        "origin",
        f"{REMOTE_WEB_URL}.git",
    )

    commit(repo, "README.md", "Temporary multi-format smoke repository\n", "chore: 初始化多格式冒烟仓库")
    run_git(repo, "tag", "v1.0")
    expected_commits = {
        "feature": commit(
            repo,
            "src/export.py",
            "def export_notes(): pass\n",
            "feat: 增加多格式导出接口",
        ),
        "fix": commit(
            repo,
            "src/summary.py",
            "def render_summary(): pass\n",
            "fix: 修复摘要中的来源链接",
        ),
        "performance": commit(
            repo,
            "src/classify.py",
            "def classify_changes(): pass\n",
            "perf: 优化范围内提交分类",
        ),
    }
    run_git(repo, "tag", "v1.1")
    commit(repo, "src/next.py", "def next_release(): pass\n", "feat: 范围之后的提交")
    return expected_commits


def find_installed_cli(environment: dict[str, str]) -> str:
    environment_executable = Path(sys.executable).resolve().parent / "release-notes-studio"
    if environment_executable.is_file() and os.access(environment_executable, os.X_OK):
        return str(environment_executable)

    executable = shutil.which("release-notes-studio", path=environment.get("PATH"))
    if executable:
        return executable
    raise RuntimeError(
        "Cannot find the installed release-notes-studio executable in the active Python "
        "environment or PATH; install the project before running this smoke test."
    )


def extract_source_links(document: str, context: str) -> list[tuple[str, str, str]]:
    links = SOURCE_LINK_PATTERN.findall(document)
    if not links:
        raise AssertionError(f"{context} contains no GitHub commit source links")
    return links


def expected_source_links(expected_commits: dict[str, str]) -> list[tuple[str, str, str]]:
    return [
        (
            commit_hash[:7],
            f"{REMOTE_WEB_URL}/commit/{commit_hash}",
            commit_hash,
        )
        for commit_hash in expected_commits.values()
    ]


def require_exact_commits_and_links(
    document: str,
    *,
    context: str,
    expected_commits: dict[str, str],
) -> list[tuple[str, str, str]]:
    links = extract_source_links(document, context)
    expected_links = expected_source_links(expected_commits)
    if Counter(links) != Counter(expected_links):
        raise AssertionError(
            f"{context} source links do not exactly match the expected Git range.\n"
            f"Expected: {expected_links!r}\nActual: {links!r}"
        )

    linked_entry_lines = [
        line for line in document.splitlines() if SOURCE_LINK_PATTERN.search(line)
    ]
    for title in EXPECTED_TITLES:
        occurrences = sum(line.count(title) for line in linked_entry_lines)
        if occurrences != 1:
            raise AssertionError(
                f"{context} should include expected commit title {title!r} exactly once; "
                f"found {occurrences} occurrences"
            )
    for title in OUT_OF_RANGE_TITLES:
        if title in document:
            raise AssertionError(f"{context} unexpectedly includes out-of-range commit {title!r}")
    return links


def smoke_test() -> None:
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    executable = find_installed_cli(environment)

    with tempfile.TemporaryDirectory(
        prefix="release-multi-format-smoke-",
        dir=os.environ.get("TMPDIR") or None,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "repository"
        markdown_output = workspace / "release-notes.md"
        expected_commits = make_repository(repo)

        command = [
            executable,
            "multi-format",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
            "--markdown-output",
            str(markdown_output),
        ]
        result = run_command(command, cwd=workspace, environment=environment)
        require_success(result, command, cwd=workspace, context="multi-format command")

        summary = result.stdout
        markdown = markdown_output.read_text(encoding="utf-8")
        summary_links = require_exact_commits_and_links(
            summary,
            context="Summary output",
            expected_commits=expected_commits,
        )
        markdown_links = require_exact_commits_and_links(
            markdown,
            context="Markdown output",
            expected_commits=expected_commits,
        )
        if Counter(summary_links) != Counter(markdown_links):
            raise AssertionError(
                "Summary and Markdown outputs contain different source links.\n"
                f"Summary: {summary_links!r}\nMarkdown: {markdown_links!r}"
            )

        print(f"Command: {shlex.join(command)}")
        print(
            "Validated 3 expected range commits, excluded both boundary commits, "
            "and confirmed identical source links in both outputs."
        )


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Multi-format release-notes smoke test failed: {error}", file=sys.stderr)
        return 1

    print("Multi-format release-notes smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
