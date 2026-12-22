#!/usr/bin/env python3
"""用临时 Git 仓库验证发布说明中的破坏性变更提醒。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REMOTE_URL = "https://github.com/example/release-breaking-changes-smoke.git"
REMOTE_WEB_URL = "https://github.com/example/release-breaking-changes-smoke"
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
    return environment


def run(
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
        details = [f"命令 {command!r} 退出码为 {result.returncode}"]
        if result.stdout:
            details.append(f"stdout={result.stdout.rstrip()!r}")
        if result.stderr:
            details.append(f"stderr={result.stderr.rstrip()!r}")
        raise AssertionError("；".join(details))
    return result


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
    return run(["git", *arguments], cwd=repo, environment=environment).stdout.strip()


def commit(
    repo: Path,
    environment: dict[str, str],
    *,
    subject: str,
    filename: str,
    author: str,
    body: str | None = None,
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(f"{subject}\n", encoding="utf-8")
    run_git(repo, environment, "add", "--", filename)
    commit_environment = environment.copy()
    commit_environment["GIT_AUTHOR_NAME"] = author
    commit_environment["GIT_AUTHOR_EMAIL"] = "breaking-changes@example.invalid"
    commit_environment["GIT_COMMITTER_NAME"] = author
    commit_environment["GIT_COMMITTER_EMAIL"] = "breaking-changes@example.invalid"
    arguments = ["git", "commit", "-q", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    run(arguments, cwd=repo, environment=commit_environment)
    return run_git(repo, environment, "rev-parse", "HEAD")


def cli(
    repo: Path,
    environment: dict[str, str],
    command: str,
    from_ref: str,
    to_ref: str,
    *options: str,
) -> subprocess.CompletedProcess[str]:
    return run(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            command,
            from_ref,
            to_ref,
            "--repo",
            str(repo),
            *options,
        ],
        cwd=ROOT,
        environment=environment,
    )


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少 {expected!r}：{text}")


def require_absent(text: str, unexpected: str, context: str) -> None:
    if unexpected in text:
        raise AssertionError(f"{context}不应包含 {unexpected!r}：{text}")


def require_notice_before_changes(text: str, context: str) -> None:
    notice_index = text.find("## 升级注意事项")
    following_heading_index = text.find("\n## ", notice_index + len("## 升级注意事项"))
    if notice_index < 0 or following_heading_index < 0 or notice_index > following_heading_index:
        raise AssertionError(f"{context}中升级注意事项没有置顶：{text}")


def smoke_test() -> None:
    environment = isolated_environment()
    cli_environment = environment.copy()
    cli_environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), cli_environment.get("PYTHONPATH", "")) if part
    )
    cli_environment["PYTHONDONTWRITEBYTECODE"] = "1"

    with tempfile.TemporaryDirectory(prefix="release-breaking-changes-") as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        repo.mkdir()
        run_git(repo, environment, "init", "-q")
        run_git(repo, environment, "config", "user.name", "发布变更冒烟验证")
        run_git(repo, environment, "config", "user.email", "breaking-changes@example.invalid")
        run_git(repo, environment, "config", "commit.gpgsign", "false")
        run_git(repo, environment, "remote", "add", "origin", REMOTE_URL)

        commit(
            repo,
            environment,
            subject="初始化临时仓库",
            filename="README.md",
            author="基线作者",
        )
        run_git(repo, environment, "tag", "v1.0")

        footer_subject = "feat(api): 移除旧版凭证字段"
        footer_prompt = "BREAKING CHANGE: 旧版凭证字段不再受支持，请迁移到 token。"
        footer_hash = commit(
            repo,
            environment,
            subject=footer_subject,
            filename="src/credentials.py",
            author="正文标记作者",
            body=footer_prompt,
        )
        run_git(repo, environment, "tag", "v1.1")

        bang_subject = "feat(api)!: 更换默认凭证格式"
        bang_hash = commit(
            repo,
            environment,
            subject=bang_subject,
            filename="src/token.py",
            author="主题标记作者",
        )
        run_git(repo, environment, "tag", "v1.2")

        out_of_range_subject = "feat!: 范围外破坏性变更"
        out_of_range_hash = commit(
            repo,
            environment,
            subject=out_of_range_subject,
            filename="src/outside.py",
            author="范围外作者",
        )
        run_git(repo, environment, "tag", "v1.3")

        ordinary_subject = "feat: 增加兼容读取接口"
        commit(
            repo,
            environment,
            subject=ordinary_subject,
            filename="src/compatible.py",
            author="普通提交作者",
        )
        run_git(repo, environment, "tag", "v1.4")

        generated = cli(repo, cli_environment, "generate", "v1.0", "v1.2", "--title", "兼容性发布提醒")
        preview = generated.stdout
        output_path = temporary_directory / "release-notes.md"
        exported = cli(
            repo,
            cli_environment,
            "generate",
            "v1.0",
            "v1.2",
            "--title",
            "兼容性发布提醒",
            "--output",
            str(output_path),
        )
        markdown = output_path.read_text(encoding="utf-8")
        expected_footer_url = f"{REMOTE_WEB_URL}/commit/{footer_hash}"
        expected_bang_url = f"{REMOTE_WEB_URL}/commit/{bang_hash}"

        for context, text in (("终端摘要", exported.stdout), ("Markdown 导出", markdown)):
            require_contains(text, "兼容性发布提醒", context)
            require_contains(text, footer_subject, context)
            require_contains(text, footer_hash[:7], context)
            require_contains(text, footer_prompt, context)
            require_contains(text, expected_footer_url, context)
            require_contains(text, bang_subject, context)
            require_contains(text, bang_hash[:7], context)
            require_contains(text, f"提交主题使用 `!` 标记：{bang_subject}", context)
            require_contains(text, expected_bang_url, context)
            require_absent(text, out_of_range_subject, context)
            require_absent(text, out_of_range_hash, context)
        require_contains(preview, "# 兼容性发布提醒", "终端预览")
        require_contains(preview, "## 升级注意事项", "终端预览")
        require_notice_before_changes(markdown, "Markdown 导出")

        require_contains(exported.stdout, "作者：正文标记作者", "终端升级提醒")
        require_contains(exported.stdout, "作者：主题标记作者", "终端升级提醒")
        require_contains(markdown, "作者：正文标记作者", "Markdown 升级提醒")
        require_contains(markdown, "作者：主题标记作者", "Markdown 升级提醒")
        require_contains(
            exported.stdout,
            f"来源 URL：{expected_footer_url}",
            "终端升级提醒",
        )
        require_contains(
            markdown,
            f"来源 URL：[{expected_footer_url}]({expected_footer_url})",
            "Markdown 升级提醒",
        )
        require_contains(exported.stdout, "发布说明已导出", "Markdown 导出命令")

        compared = cli(repo, cli_environment, "compare", "v1.0", "v1.2").stdout
        require_contains(compared, f"{footer_subject}（{footer_hash[:7]}；作者：正文标记作者", "compare 提交作者")
        require_contains(compared, f"{bang_subject}（{bang_hash[:7]}；作者：主题标记作者", "compare 提交作者")
        require_absent(compared, out_of_range_subject, "compare 范围筛选")

        ordinary_preview = cli(repo, cli_environment, "generate", "v1.3", "v1.4").stdout
        ordinary_output_path = temporary_directory / "ordinary-release-notes.md"
        ordinary_export = cli(
            repo,
            cli_environment,
            "generate",
            "v1.3",
            "v1.4",
            "--output",
            str(ordinary_output_path),
        )
        ordinary_markdown = ordinary_output_path.read_text(encoding="utf-8")
        for context, text in (
            ("无破坏性变更终端摘要", ordinary_export.stdout),
            ("无破坏性变更 Markdown 导出", ordinary_markdown),
        ):
            require_contains(text, "未发现 BREAKING CHANGE 标记。", context)
            require_absent(text, "范围外破坏性变更", context)
        require_contains(ordinary_markdown, ordinary_subject, "普通提交 Markdown 导出")
        require_contains(ordinary_preview, "暂无特殊升级注意事项。", "普通提交终端预览")
        require_contains(ordinary_preview, ordinary_subject, "普通提交终端预览")
        require_absent(ordinary_preview, "标记：破坏性变更", "普通提交终端预览")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"发布说明破坏性变更提醒冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("发布说明破坏性变更提醒冒烟验证通过：终端、Markdown、作者、来源链接、范围筛选和普通发布场景均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
