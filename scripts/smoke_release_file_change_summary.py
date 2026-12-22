#!/usr/bin/env python3
"""以真实 Git 范围验证发布说明中的文件变更概览。"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PATHS = {
    "added": "src/new_api.py",
    "modified": "src/settings.py",
    "deleted": "src/obsolete.py",
    "renamed": "src/current.py",
}
BOUNDARY_PATHS = ("src/start-boundary.py", "src/outside-range.py")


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


def run_git(repo: Path, *arguments: str, environment: dict[str, str]) -> str:
    result = run_command(
        ["git", "-C", str(repo), *arguments],
        cwd=ROOT,
        environment=environment,
    )
    return result.stdout.strip()


def commit_changes(
    repo: Path,
    changes: dict[str, str | None],
    subject: str,
    author: str,
    *,
    environment: dict[str, str],
) -> str:
    for relative_path, content in changes.items():
        destination = repo / relative_path
        if content is None:
            destination.unlink()
            continue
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
    run_git(repo, "add", "-A", environment=commit_environment)
    allow_empty = ("--allow-empty",) if not changes else ()
    run_git(
        repo,
        "commit",
        "-q",
        *allow_empty,
        "-m",
        subject,
        environment=commit_environment,
    )
    return run_git(repo, "rev-parse", "HEAD", environment=commit_environment)


def create_repository(repo: Path, environment: dict[str, str]) -> dict[str, str]:
    repo.mkdir()
    run_git(repo, "init", "-q", environment=environment)
    run_git(repo, "config", "commit.gpgsign", "false", environment=environment)
    run_git(repo, "config", "tag.gpgsign", "false", environment=environment)
    run_git(repo, "config", "user.name", "File Change Smoke", environment=environment)
    run_git(
        repo,
        "config",
        "user.email",
        "file-change-smoke@example.invalid",
        environment=environment,
    )

    hashes = {
        "start": commit_changes(
            repo,
            {
                "src/start-boundary.py": "START_BOUNDARY = True\n",
                "src/settings.py": "MODE = 'legacy'\nTIMEOUT = 5\n",
                "src/obsolete.py": "def obsolete():\n    return 'old'\n",
                "src/legacy.py": (
                    "def legacy_export(items):\n"
                    "    normalized = list(items)\n"
                    "    if not normalized:\n"
                    "        return []\n"
                    "    return normalized\n"
                ),
            },
            "chore: 初始化文件变更范围边界",
            "Boundary Author",
            environment=environment,
        )
    }
    run_git(repo, "tag", "v1.0", environment=environment)
    hashes["added"] = commit_changes(
        repo,
        {EXPECTED_PATHS["added"]: "def export_items(items):\n    return list(items)\n"},
        "feat!: 新增导出接口",
        "Feature Author",
        environment=environment,
    )
    hashes["modified"] = commit_changes(
        repo,
        {EXPECTED_PATHS["modified"]: "MODE = 'stable'\nTIMEOUT = 15\n"},
        "fix: 更新发布设置",
        "Settings Author",
        environment=environment,
    )
    hashes["deleted"] = commit_changes(
        repo,
        {EXPECTED_PATHS["deleted"]: None},
        "refactor: 移除旧接口",
        "Cleanup Author",
        environment=environment,
    )
    hashes["renamed"] = commit_changes(
        repo,
        {
            "src/legacy.py": None,
            EXPECTED_PATHS["renamed"]: (
                "def legacy_export(items):\n"
                "    normalized = list(items)\n"
                "    if not normalized:\n"
                "        return []\n"
                "    return normalized\n"
            ),
        },
        "refactor: 重命名导出模块",
        "Rename Author",
        environment=environment,
    )
    run_git(repo, "tag", "v1.1", environment=environment)
    hashes["empty"] = commit_changes(
        repo,
        {},
        "chore: 仅更新发布元数据",
        "Metadata Author",
        environment=environment,
    )
    run_git(repo, "tag", "v1.2", environment=environment)
    hashes["outside"] = commit_changes(
        repo,
        {"src/outside-range.py": "OUTSIDE_RANGE = True\n"},
        "feat: 添加范围外模块",
        "Outside Author",
        environment=environment,
    )
    return hashes


def require_reference_changes(repo: Path) -> None:
    from release_notes_studio.tag_compare import compare_refs

    comparison = compare_refs(repo, "v1.0", "v1.1")
    files = {item["path"]: item for item in comparison["files"]}
    expected = {
        EXPECTED_PATHS["added"]: "A",
        EXPECTED_PATHS["modified"]: "M",
        EXPECTED_PATHS["deleted"]: "D",
        EXPECTED_PATHS["renamed"]: "R",
    }
    if set(files) != set(expected):
        raise AssertionError(
            f"Git 比较结果包含的文件路径不符；预期 {sorted(expected)!r}，实际 {sorted(files)!r}"
        )
    for path, status_prefix in expected.items():
        status = str(files[path].get("status", ""))
        if not status.startswith(status_prefix):
            raise AssertionError(f"文件 {path!r} 的 Git 状态应以 {status_prefix!r} 开头，实际为 {status!r}")
    rename = files[EXPECTED_PATHS["renamed"]]
    if rename.get("old_path") != "src/legacy.py":
        raise AssertionError(f"重命名记录缺少旧路径：{rename!r}")
    if comparison.get("changed_file_count") != len(expected):
        raise AssertionError("Git 比较结果的变更文件总数与四项净差异不符")


def file_change_signature(text: str) -> tuple[tuple[str, str, str, str], ...]:
    signature: list[tuple[str, str, str, str]] = []
    category: str | None = None
    in_summary = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "文件变更概览":
            in_summary = True
            continue
        if not in_summary:
            continue
        if stripped.startswith("## ") and not stripped.startswith("### "):
            break
        category_match = re.fullmatch(r"(?:### )?(新增|修改|删除)（\d+）：?", stripped)
        if category_match:
            category = category_match.group(1)
            continue
        source_match = re.fullmatch(
            r"- (.+?) — (.+) \((`?[0-9a-f]{7,40}`?)\)",
            stripped,
        )
        if source_match and category:
            path, subject, short_hash = source_match.groups()
            signature.append(
                (
                    category,
                    path.replace("`", ""),
                    subject.replace(r"\!", "!"),
                    short_hash.replace("`", ""),
                )
            )
    return tuple(signature)


def require_summary(text: str, *, context: str, hashes: dict[str, str]) -> tuple[tuple[str, str, str, str], ...]:
    if "文件变更概览" not in text:
        raise AssertionError(f"{context}缺少文件变更概览标题")

    searchable_text = text.replace(r"\!", "!")

    for category, count in (("新增", 1), ("修改", 2), ("删除", 1)):
        heading = re.compile(rf"{category}（{count}）")
        if not heading.search(text):
            raise AssertionError(f"{context}的{category}文件数量应为 {count}")

    expected_sources = (
        (
            "新增",
            (EXPECTED_PATHS["added"],),
            "feat!: 新增导出接口",
            hashes["added"],
        ),
        (
            "修改",
            (EXPECTED_PATHS["modified"],),
            "fix: 更新发布设置",
            hashes["modified"],
        ),
        (
            "删除",
            (EXPECTED_PATHS["deleted"],),
            "refactor: 移除旧接口",
            hashes["deleted"],
        ),
        (
            "修改",
            ("src/legacy.py", EXPECTED_PATHS["renamed"]),
            "refactor: 重命名导出模块",
            hashes["renamed"],
        ),
    )
    for category, paths, subject, commit_hash in expected_sources:
        matching_lines = [
            line
            for line in searchable_text.splitlines()
            if subject in line and commit_hash[:7] in line and all(path in line for path in paths)
        ]
        if not matching_lines:
            details = "、".join(paths)
            raise AssertionError(
                f"{context}缺少{category}文件 {details!r} 及其来源提交 {commit_hash[:7]}"
            )

    for path in BOUNDARY_PATHS:
        if path in text:
            raise AssertionError(f"{context}包含范围外文件 {path!r}")

    return file_change_signature(text)


def require_matching_summaries(
    terminal: str,
    markdown: str,
    *,
    context: str,
    hashes: dict[str, str],
) -> None:
    terminal_signature = require_summary(
        terminal,
        context=f"{context}终端输出",
        hashes=hashes,
    )
    markdown_signature = require_summary(
        markdown,
        context=f"{context} Markdown 文件",
        hashes=hashes,
    )
    if terminal_signature != markdown_signature:
        raise AssertionError(
            f"{context}终端输出与 Markdown 文件中的路径、来源主题或短哈希不一致："
            f"{terminal_signature!r} != {markdown_signature!r}"
        )


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(
        prefix="release-file-change-summary-",
        dir=tempfile.gettempdir(),
    ) as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        hashes = create_repository(repo, environment)
        require_reference_changes(repo)

        generate_markdown = temporary_directory / "generate.md"
        generate = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "generate",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--output",
                str(generate_markdown),
            ],
            cwd=ROOT,
            environment=environment,
        )
        generated_markdown = generate_markdown.read_text(encoding="utf-8")
        require_matching_summaries(
            generate.stdout,
            generated_markdown,
            context="generate",
            hashes=hashes,
        )

        multi_format_markdown = temporary_directory / "multi-format.md"
        multi_format = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "multi-format",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--markdown-output",
                str(multi_format_markdown),
            ],
            cwd=ROOT,
            environment=environment,
        )
        multi_markdown = multi_format_markdown.read_text(encoding="utf-8")
        require_matching_summaries(
            multi_format.stdout,
            multi_markdown,
            context="multi-format",
            hashes=hashes,
        )

        release_markdown = temporary_directory / "release.md"
        release = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "release",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--contributor-credits",
                "--output",
                str(release_markdown),
            ],
            cwd=ROOT,
            environment=environment,
        )
        release_text = release_markdown.read_text(encoding="utf-8")
        require_matching_summaries(
            release.stdout,
            release_text,
            context="release",
            hashes=hashes,
        )

        for category_heading in ("### 新增功能", "### 修复", "### 维护"):
            if category_heading not in release_text:
                raise AssertionError(f"release Markdown 缺少分类标题 {category_heading!r}")
        for breaking_heading in (
            "## ⚠️ 破坏性变更与迁移步骤",
            "### 破坏性变更",
            "### 迁移步骤",
        ):
            if breaking_heading not in release_text:
                raise AssertionError(f"release Markdown 缺少破坏性变更内容 {breaking_heading!r}")
        if "## 致谢" not in release_text:
            raise AssertionError("release Markdown 缺少贡献者致谢标题")
        for contributor in (
            "Feature Author",
            "Settings Author",
            "Cleanup Author",
            "Rename Author",
        ):
            if contributor not in release_text:
                raise AssertionError(f"release Markdown 缺少范围内贡献者 {contributor!r}")
        if "Boundary Author" in release_text or "Outside Author" in release_text:
            raise AssertionError("release Markdown 包含版本范围外的贡献者")

        empty_release_markdown = temporary_directory / "empty-release.md"
        empty_release = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "release",
                "v1.1",
                "v1.2",
                "--repo",
                str(repo),
                "--output",
                str(empty_release_markdown),
            ],
            cwd=ROOT,
            environment=environment,
        )
        empty_release_text = empty_release_markdown.read_text(encoding="utf-8")
        if "文件变更概览：无文件变更。" not in empty_release.stdout:
            raise AssertionError("空文件变更的 release 终端输出未报告无文件变更")
        if "## 文件变更概览\n\n（此版本范围内没有文件变更。）" not in empty_release_text:
            raise AssertionError("空文件变更的 release Markdown 未报告无文件变更")
        if "### 维护" not in empty_release_text or "chore: 仅更新发布元数据" not in empty_release_text:
            raise AssertionError("空文件变更的 release Markdown 缺少范围内的元数据提交")
        if "src/outside-range.py" in empty_release.stdout or "src/outside-range.py" in empty_release_text:
            raise AssertionError("空文件变更的 release 输出包含目标标签之后的文件")
        if "feat: 添加范围外模块" in empty_release_text:
            raise AssertionError("空文件变更的 release Markdown 包含目标标签之后的提交")

        commit_summary = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "commit-summary",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
            ],
            cwd=ROOT,
            environment=environment,
        )
        if "新增导出接口" not in commit_summary.stdout:
            raise AssertionError("新增文件摘要验证时，现有提交摘要功能缺少范围内提交")
        if "添加范围外模块" in commit_summary.stdout:
            raise AssertionError("现有提交摘要功能包含目标标签之后的提交")
        if hashes["start"][:7] in commit_summary.stdout or hashes["outside"][:7] in commit_summary.stdout:
            raise AssertionError("现有提交摘要功能包含范围外提交哈希")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"文件变更摘要冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("文件变更摘要冒烟验证通过：新增、修改、删除、重命名、Git 范围与输出一致性均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
