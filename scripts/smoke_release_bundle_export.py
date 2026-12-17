#!/usr/bin/env python3
"""验证 Release 草稿可导出完整发布包，并拒绝空草稿。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RELEASE_TITLE = "冒烟验证：1.1 发布说明"
RELEASE_CATEGORY = "新增功能"
RELEASE_ITEM = "新增批量导出功能"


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
        f"命令：{command!r}",
        f"工作目录：{cwd}",
        f"退出码：{result.returncode}",
    ]
    if result.stdout:
        details.append(f"stdout：\n{result.stdout.rstrip()}")
    if result.stderr:
        details.append(f"stderr：\n{result.stderr.rstrip()}")
    return "\n".join(details)


def require_success(
    result: subprocess.CompletedProcess[str],
    command: list[str],
    *,
    cwd: Path,
    context: str,
) -> None:
    if result.returncode:
        raise RuntimeError(f"{context}失败：\n{describe_result(result, command, cwd=cwd)}")


def run_git(repo: Path, *arguments: str) -> str:
    command = ["git", "-C", str(repo), *arguments]
    result = run_command(command, cwd=ROOT)
    require_success(result, command, cwd=ROOT, context="Git 操作")
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)


def make_repository(repo: Path) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "发布包烟测")
    run_git(repo, "config", "user.email", "release-bundle-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    commit(repo, "README.md", "临时发布包烟测仓库\n", "chore: 初始化烟测仓库")
    run_git(repo, "tag", "v1.0")
    commit(repo, "src/export.py", "def export_bundle(): pass\n", f"feat: {RELEASE_ITEM}")
    run_git(repo, "tag", "v1.1")


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    return environment


def run_cli(
    *arguments: str,
    cwd: Path,
    environment: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    command = [sys.executable, "-m", "release_notes_studio", *arguments]
    return run_command(command, cwd=cwd, environment=environment), command


def require_contains(document: str, text: str, context: str) -> None:
    if text not in document:
        raise AssertionError(f"{context}缺少预期内容 {text!r}。实际内容：\n{document}")


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = cli_environment()

    with tempfile.TemporaryDirectory(
        prefix="release-bundle-export-smoke-",
        dir=temp_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "中文示例项目"
        draft_path = workspace / "release-draft.json"
        bundle_path = workspace / "发布包"
        empty_markdown_path = workspace / "empty.md"
        failed_bundle_path = workspace / "空草稿发布包"
        make_repository(repo)

        release_arguments = [
            "release",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
            "--project",
            "中文示例项目",
            "--title",
            RELEASE_TITLE,
            "--date",
            "2026-12-17",
            "--summary",
            "发布包端到端冒烟验证摘要。",
            "--draft-output",
            str(draft_path),
        ]
        result, command = run_cli(*release_arguments, cwd=workspace, environment=environment)
        require_success(result, command, cwd=workspace, context="生成 Release 草稿")
        if not draft_path.is_file():
            raise AssertionError(f"release 命令未生成草稿文件：{draft_path}")

        export_arguments = [
            "release-bundle-export",
            str(draft_path),
            "--output-dir",
            str(bundle_path),
            "--audience",
            "user",
        ]
        result, command = run_cli(*export_arguments, cwd=workspace, environment=environment)
        require_success(result, command, cwd=workspace, context="导出 Release 发布包")

        markdown_path = bundle_path / "release-notes.md"
        metadata_path = bundle_path / "metadata.json"
        if not markdown_path.is_file():
            raise AssertionError(f"发布包缺少 Markdown 产物：{markdown_path}")
        if not metadata_path.is_file():
            raise AssertionError(f"发布包缺少 JSON 元数据产物：{metadata_path}")

        markdown = markdown_path.read_text(encoding="utf-8")
        require_contains(markdown, f"# {RELEASE_TITLE}", "发布包 Markdown 标题")
        require_contains(markdown, RELEASE_CATEGORY, "发布包 Markdown 分类")
        require_contains(markdown, RELEASE_ITEM, "发布包 Markdown 条目")

        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise AssertionError(f"发布包元数据不是有效的 UTF-8 JSON：{metadata_path}: {error}") from error
        if metadata.get("title") != RELEASE_TITLE:
            raise AssertionError(f"发布包 JSON 元数据标题不正确：{metadata.get('title')!r}")
        if metadata.get("version") != "v1.1":
            raise AssertionError(f"发布包 JSON 元数据版本不正确：{metadata.get('version')!r}")
        sections = metadata.get("sections")
        added_items = sections.get("Added", []) if isinstance(sections, dict) else []
        if not any(RELEASE_ITEM in item for item in added_items if isinstance(item, str)):
            raise AssertionError(f"发布包 JSON 元数据缺少 Added 分类条目：{metadata!r}")

        empty_markdown_path.write_text("", encoding="utf-8")
        edit_arguments = [
            "release-edit",
            str(draft_path),
            "--markdown-file",
            str(empty_markdown_path),
            "--audience",
            "user",
        ]
        result, command = run_cli(*edit_arguments, cwd=workspace, environment=environment)
        require_success(result, command, cwd=workspace, context="将草稿正文置空")
        edited_draft = json.loads(draft_path.read_text(encoding="utf-8"))
        if edited_draft.get("markdowns", {}).get("user") != "":
            raise AssertionError("release-edit 未将用户版草稿正文精确保留为空字符串")

        empty_export_arguments = [
            "release-bundle-export",
            str(draft_path),
            "--output-dir",
            str(failed_bundle_path),
            "--audience",
            "user",
        ]
        result, command = run_cli(
            *empty_export_arguments,
            cwd=workspace,
            environment=environment,
        )
        if result.returncode == 0:
            raise AssertionError(
                "空草稿导出意外成功：\n"
                + describe_result(result, command, cwd=workspace)
            )
        failure_output = "\n".join(part for part in (result.stdout, result.stderr) if part)
        if "草稿" not in failure_output or "空" not in failure_output:
            raise AssertionError(
                "空草稿导出失败时未显示清晰中文空草稿提示：\n"
                + describe_result(result, command, cwd=workspace)
            )
        if failed_bundle_path.exists() and any(failed_bundle_path.iterdir()):
            generated_paths = sorted(str(path.relative_to(failed_bundle_path)) for path in failed_bundle_path.rglob("*"))
            raise AssertionError(
                "空草稿导出失败后仍生成了发布包内容："
                f"{generated_paths!r}\n{describe_result(result, command, cwd=workspace)}"
            )


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Release 发布包导出冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 发布包导出及空草稿拒绝冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
