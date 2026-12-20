#!/usr/bin/env python3
"""通过真实 Git 历史验证升级指南中的破坏性变更迁移说明。"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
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
        raise AssertionError(
            f"命令 {command!r} 退出码为 {result.returncode}；"
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
    return result


def run_git(
    repo: Path,
    environment: dict[str, str],
    *arguments: str,
) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def commit(
    repo: Path,
    environment: dict[str, str],
    index: int,
    subject: str,
    body: str | None = None,
) -> None:
    filename = f"改动-{index}.txt"
    (repo / filename).write_text(f"提交 {index} 的中文内容。\n", encoding="utf-8")
    run_git(repo, environment, "add", "--", filename)
    arguments = ["commit", "-q", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    run_git(repo, environment, *arguments)


def upgrade_cli(
    repo: Path,
    output: Path,
    environment: dict[str, str],
    from_ref: str,
    to_ref: str,
) -> subprocess.CompletedProcess[str]:
    return run(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "upgrade",
            from_ref,
            to_ref,
            "--repo",
            str(repo),
            "--output",
            str(output),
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


def section(markdown: str, heading: str) -> str:
    marker = f"### {heading}"
    if marker not in markdown:
        raise AssertionError(f"Markdown 缺少 {marker!r}：{markdown}")
    contents = markdown.split(marker, 1)[1]
    next_heading = re.search(r"\n###+ ", contents)
    return contents[: next_heading.start()] if next_heading else contents


def smoke_test() -> None:
    environment = isolated_environment()
    cli_environment = environment.copy()
    cli_environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), cli_environment.get("PYTHONPATH", "")) if part
    )
    cli_environment["PYTHONDONTWRITEBYTECODE"] = "1"

    with tempfile.TemporaryDirectory(
        prefix="release-notes-breaking-migration-",
        dir=os.environ.get("TMPDIR") or None,
    ) as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "临时仓库"
        repo.mkdir()
        run_git(repo, environment, "init", "-q")
        run_git(repo, environment, "config", "user.name", "迁移指南冒烟验证")
        run_git(repo, environment, "config", "user.email", "migration-guide@example.invalid")
        run_git(repo, environment, "config", "commit.gpgsign", "false")

        commit(repo, environment, 0, "chore: 建立临时仓库")
        run_git(repo, environment, "tag", "v1.0")

        commit(
            repo,
            environment,
            1,
            "feat(config)!: 改名 API 地址配置项",
            "迁移步骤:\n1) 将配置中的 api_url 改为 endpoint。\n"
            "部署前确认新配置仍指向原 API 地址。",
        )
        run_git(repo, environment, "tag", "v1.1")

        commit(
            repo,
            environment,
            2,
            "fix(config): 停止接受旧版入口",
            "BREAKING CHANGE: 旧版入口不再接受客户端请求。",
        )
        run_git(repo, environment, "tag", "v1.2")

        commit(repo, environment, 3, "fix: 修复导出提示文案")
        run_git(repo, environment, "tag", "v1.3")

        explicit_output = temporary_directory / "明确迁移步骤.md"
        upgrade_cli(repo, explicit_output, cli_environment, "v1.0", "v1.1")
        explicit_markdown = explicit_output.read_text(encoding="utf-8")
        require_contains(explicit_markdown, "改名 API 地址配置项", "Conventional Commit 破坏性标记")
        require_contains(explicit_markdown, "不兼容变更", "Conventional Commit 破坏性标记")
        require_contains(explicit_markdown, "1) 将配置中的 api_url 改为 endpoint。", "显式迁移步骤")
        require_contains(explicit_markdown, "2. 部署前确认新配置仍指向原 API 地址。", "显式迁移步骤")
        require_absent(explicit_markdown, "1. 1)", "显式迁移步骤编号")

        audience_workspace = temporary_directory / "受众工作区"
        audience_export = temporary_directory / "受众导出"
        run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "audiences",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--project",
                "迁移冒烟项目",
                "--title",
                "迁移冒烟项目 v1.1 发布说明",
                "--date",
                "2026-01-02",
                "--workspace",
                str(audience_workspace),
                "--export-dir",
                str(audience_export),
            ],
            cwd=ROOT,
            environment=cli_environment,
        )
        user_markdown = (audience_export / "user.md").read_text(encoding="utf-8")
        developer_markdown = (audience_export / "developer.md").read_text(encoding="utf-8")
        require_contains(user_markdown, "改名 API 地址配置项", "正式用户版发布说明")
        require_contains(user_markdown, "迁移步骤", "正式用户版发布说明")
        require_contains(user_markdown, "将配置中的 api_url 改为 endpoint。", "正式用户版发布说明")
        require_contains(developer_markdown, "feat(config)!: 改名 API 地址配置项", "正式开发者版发布说明")
        require_contains(developer_markdown, "迁移步骤", "正式开发者版发布说明")
        require_contains(developer_markdown, "部署前确认新配置仍指向原 API 地址。", "正式开发者版发布说明")

        generated_output = temporary_directory / "普通 Git 发布草稿.md"
        run(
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
                str(generated_output),
            ],
            cwd=ROOT,
            environment=cli_environment,
        )
        generated_markdown = generated_output.read_text(encoding="utf-8")
        require_contains(generated_markdown, "改名 API 地址配置项", "普通 Git 发布草稿")
        require_contains(generated_markdown, "迁移步骤", "普通 Git 发布草稿")
        require_contains(generated_markdown, "将配置中的 api_url 改为 endpoint。", "普通 Git 发布草稿")

        range_draft_output = temporary_directory / "普通 Git 范围草稿.md"
        run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--output",
                str(range_draft_output),
            ],
            cwd=ROOT,
            environment=cli_environment,
        )
        range_draft_markdown = range_draft_output.read_text(encoding="utf-8")
        require_contains(range_draft_markdown, "改名 API 地址配置项", "普通 Git 范围草稿")

        missing_output = temporary_directory / "待补迁移步骤.md"
        upgrade_cli(repo, missing_output, cli_environment, "v1.1", "v1.2")
        missing_markdown = missing_output.read_text(encoding="utf-8")
        require_contains(missing_markdown, "旧版入口不再接受客户端请求。", "正文破坏性标记提取")
        require_contains(missing_markdown, "待补充迁移步骤", "未提供迁移步骤的破坏性变更")
        missing_notes = section(missing_markdown, "升级注意事项")
        if re.search(r"(?m)^\s*(?:\d+[.)、]|[-*]\s+\d+[.)、])\s+\S", missing_notes):
            raise AssertionError(f"未提供迁移步骤时生成了操作清单：{missing_notes}")

        ordinary_output = temporary_directory / "普通变更.md"
        upgrade_cli(repo, ordinary_output, cli_environment, "v1.2", "v1.3")
        ordinary_markdown = ordinary_output.read_text(encoding="utf-8")
        require_contains(ordinary_markdown, "修复导出提示文案", "普通非破坏性变更")
        require_contains(ordinary_markdown, "版本间涉及文件变更", "普通非破坏性变更")
        require_contains(ordinary_markdown, "是否需要部署或升级操作", "文件变更提示")
        require_absent(ordinary_markdown, "待补充迁移步骤", "非破坏性版本范围")
        require_absent(ordinary_markdown, "不兼容变更", "非破坏性版本范围")

        run_git(
            repo,
            environment,
            "commit",
            "--allow-empty",
            "-q",
            "-m",
            "chore: 发布无文件改动版本",
        )
        run_git(repo, environment, "tag", "v1.4")
        unchanged_output = temporary_directory / "无变更版本范围.md"
        upgrade_cli(repo, unchanged_output, cli_environment, "v1.3", "v1.4")
        unchanged_markdown = unchanged_output.read_text(encoding="utf-8")
        require_absent(unchanged_markdown, "版本间涉及文件变更", "无文件变更版本范围")
        require_absent(unchanged_markdown, "待补充迁移步骤", "无破坏性变更版本范围")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"破坏性变更迁移指南冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("破坏性变更迁移指南冒烟验证通过：真实 upgrade CLI 的迁移步骤与缺失步骤场景均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
