#!/usr/bin/env python3
"""以临时真实 Git 仓库冒烟验证 generate 的升级注意事项。"""

from __future__ import annotations

import os
from pathlib import Path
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


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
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
    subject: str,
    index: int,
    body: str | None = None,
) -> None:
    filename = f"change-{index}.txt"
    (repo / filename).write_text(f"提交 {index}\n", encoding="utf-8")
    run_git(repo, environment, "add", "--", filename)
    arguments = ["commit", "-q", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    run_git(repo, environment, *arguments)


def generate_cli(
    repo: Path,
    environment: dict[str, str],
    from_ref: str,
    to_ref: str,
    *options: str,
) -> subprocess.CompletedProcess[str]:
    return run(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "generate",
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
    heading = "## 破坏性变更" if "## 破坏性变更" in text else "## 升级注意事项"
    if text.index(heading) > text.index("## ", text.index(heading) + 3):
        raise AssertionError(f"{context}中的升级注意事项没有置顶：{text}")


def smoke_test() -> None:
    environment = isolated_environment()
    cli_environment = environment.copy()
    cli_environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), cli_environment.get("PYTHONPATH", "")) if part
    )
    cli_environment["PYTHONDONTWRITEBYTECODE"] = "1"

    with tempfile.TemporaryDirectory(prefix="release-notes-breaking-changes-") as temporary:
        repo = Path(temporary) / "repository"
        repo.mkdir()
        run_git(repo, environment, "init", "-q")
        run_git(repo, environment, "config", "user.name", "版本说明冒烟验证")
        run_git(repo, environment, "config", "user.email", "release-notes@example.invalid")
        run_git(repo, environment, "config", "commit.gpgsign", "false")

        commit(repo, environment, "初始化临时仓库", 0)
        run_git(repo, environment, "tag", "v1.0")

        commit(repo, environment, "feat(api)!: 移除旧版接口", 1)
        header_hash = run_git(repo, environment, "rev-parse", "HEAD")
        run_git(repo, environment, "tag", "v2.0")

        commit(
            repo,
            environment,
            "fix: 调整配置读取",
            2,
            "BREAKING CHANGE: 旧配置字段不再支持。",
        )
        footer_hash = run_git(repo, environment, "rev-parse", "HEAD")
        run_git(repo, environment, "tag", "v3.0")

        commit(repo, environment, "feat: 增加兼容接口", 3)
        run_git(repo, environment, "tag", "v4.0")

        header = generate_cli(repo, cli_environment, "v1.0", "v2.0").stdout
        require_contains(header, "## 破坏性变更", "主题标记场景")
        require_contains(header, f"feat(api)!: 移除旧版接口 (`{header_hash}`)", "主题标记场景")
        require_contains(header, "请作者补充破坏性变更说明。", "主题标记场景")
        require_notice_before_changes(header, "主题标记场景")

        footer = generate_cli(repo, cli_environment, "v2.0", "v3.0").stdout
        require_contains(footer, "调整配置读取", "正文标记场景")
        require_contains(footer, "旧配置字段不再支持。", "正文标记场景")
        require_contains(footer, "破坏性变更说明：", "正文标记场景")
        require_notice_before_changes(footer, "正文标记场景")
        notice = footer.split("## 破坏性变更", 1)[1].split("\n## ", 1)[0]
        require_contains(notice, "旧配置字段不再支持。", "正文标记破坏性变更")
        if notice.count("旧配置字段不再支持。") != 1:
            raise AssertionError(f"正文标记场景的迁移说明重复输出：{notice}")

        ordinary = generate_cli(repo, cli_environment, "v3.0", "v4.0").stdout
        require_contains(ordinary, "暂无特殊升级注意事项。", "普通提交场景")
        require_contains(ordinary, "增加兼容接口", "普通提交场景")
        require_absent(ordinary, "标记：破坏性变更", "普通提交场景")
        require_notice_before_changes(ordinary, "普通提交场景")

        output_path = Path(temporary) / "发布说明.md"
        exported = generate_cli(
            repo,
            cli_environment,
            "v1.0",
            "v3.0",
            "--type",
            "fix",
            "--exclude-other",
            "--output",
            str(output_path),
        )
        markdown = output_path.read_text(encoding="utf-8")
        require_contains(markdown, f"feat(api)!: 移除旧版接口 (`{header_hash[:7]}`)", "筛选文件导出")
        require_contains(markdown, f"BREAKING CHANGE: 旧配置字段不再支持。", "筛选文件导出")
        require_contains(markdown, "筛选类型：修复", "筛选文件导出")
        require_absent(markdown, "## 新增功能", "筛选文件导出")
        require_contains(exported.stdout, "发布说明已导出", "筛选文件导出")
        require_contains(markdown, footer_hash[:7], "筛选文件导出")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"不兼容变更冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("不兼容变更冒烟验证通过：真实 generate CLI 的主题、正文、无标记、筛选与文件导出场景均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
