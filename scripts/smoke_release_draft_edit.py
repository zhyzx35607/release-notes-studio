#!/usr/bin/env python3
"""验证 Release 草稿编辑后可原样保存并脱离 Git 导出。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
EDITED_TITLE = "# 人工确认的 v1.1 发布说明"
EDITED_SUMMARY = "这是经过人工编辑并确认的中文摘要。"
FEATURE_TITLES = ("新增批量导出", "新增离线预览")


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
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


def run_git(repo: Path, *arguments: str) -> str:
    result = run_command(["git", "-C", str(repo), *arguments], cwd=ROOT)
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
    run_git(repo, "config", "user.name", "发布草稿烟测")
    run_git(repo, "config", "user.email", "release-draft-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    commit(repo, "README.md", "示例项目初始版本\n", "chore: 初始化示例项目")
    run_git(repo, "tag", "v1.0")
    commit(repo, "src/export.py", "def export_items(): pass\n", "feat: 新增批量导出")
    commit(repo, "src/preview.py", "def preview_offline(): pass\n", "feat: 新增离线预览")
    run_git(repo, "tag", "v1.1")


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    return environment


def run_cli(*arguments: str, cwd: Path, environment: dict[str, str]) -> None:
    run_command(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=cwd,
        environment=environment,
    )


def edit_markdown(markdown: str) -> str:
    lines = markdown.splitlines(keepends=True)
    if not lines or not lines[0].startswith("# "):
        raise AssertionError("生成的用户版草稿缺少 Markdown 标题")
    lines[0] = EDITED_TITLE + ("\n" if lines[0].endswith("\n") else "")

    summary_index = next(
        (index for index, line in enumerate(lines) if "自动生成摘要标记" in line),
        None,
    )
    if summary_index is None:
        raise AssertionError("生成的草稿未包含用于编辑验证的摘要")
    lines[summary_index] = EDITED_SUMMARY + ("\n" if lines[summary_index].endswith("\n") else "")

    feature_indexes: list[int] = []
    for title in FEATURE_TITLES:
        index = next((index for index, line in enumerate(lines) if title in line), None)
        if index is None:
            raise AssertionError(f"生成的草稿缺少真实 Git 条目：{title}")
        feature_indexes.append(index)
    if feature_indexes[0] == feature_indexes[1]:
        raise AssertionError("两条真实 Git 变更未生成独立条目")

    first_index, second_index = feature_indexes
    lines[first_index], lines[second_index] = lines[second_index], lines[first_index]
    edited = "".join(lines)
    if edited == markdown:
        raise AssertionError("烟测编辑未改变生成的草稿")
    return edited


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = cli_environment()

    with tempfile.TemporaryDirectory(
        prefix="release-draft-edit-smoke-",
        dir=temp_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "中文示例项目"
        draft_path = workspace / "release-draft.json"
        edited_path = workspace / "edited.md"
        exported_path = workspace / "exported.md"
        make_repository(repo)

        run_cli(
            "release",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
            "--project",
            "中文示例项目",
            "--date",
            "2026-12-15",
            "--summary",
            "自动生成摘要标记",
            "--draft-output",
            str(draft_path),
            cwd=workspace,
            environment=environment,
        )

        initial_state = json.loads(draft_path.read_text(encoding="utf-8"))
        if initial_state.get("schema_version") != 1:
            raise AssertionError("草稿文件未使用 schema_version: 1 schema")
        generated_markdowns = initial_state.get("generated_markdowns")
        markdowns = initial_state.get("markdowns")
        if not isinstance(generated_markdowns, dict) or not isinstance(markdowns, dict):
            raise AssertionError("草稿文件缺少双受众 Markdown 内容")
        generated_user_markdown = generated_markdowns.get("user")
        user_markdown = markdowns.get("user")
        if not isinstance(generated_user_markdown, str) or not isinstance(user_markdown, str):
            raise AssertionError("草稿文件缺少用户版 Markdown")

        edited_markdown = edit_markdown(user_markdown)
        edited_path.write_text(edited_markdown, encoding="utf-8")
        run_cli(
            "release-edit",
            str(draft_path),
            "--markdown-file",
            str(edited_path),
            "--audience",
            "user",
            cwd=workspace,
            environment=environment,
        )

        saved_state = json.loads(draft_path.read_text(encoding="utf-8"))
        if saved_state.get("markdowns", {}).get("user") != edited_markdown:
            raise AssertionError("release-edit 未精确保留人工编辑后的全文")
        if saved_state.get("generated_markdowns", {}).get("user") != generated_user_markdown:
            raise AssertionError("保存人工编辑时意外覆盖了生成版本")

        moved_repo = workspace / "已移走的 Git 仓库"
        repo.rename(moved_repo)
        run_cli(
            "release-export",
            str(draft_path),
            "-o",
            str(exported_path),
            "--audience",
            "user",
            cwd=workspace,
            environment=environment,
        )

        exported_markdown = exported_path.read_text(encoding="utf-8")
        if exported_markdown != edited_markdown:
            raise AssertionError("新进程导出的 Markdown 与已保存的人工编辑全文不一致")
        if EDITED_TITLE not in exported_markdown or EDITED_SUMMARY not in exported_markdown:
            raise AssertionError("导出的 Markdown 未保留人工标题或摘要")
        first_feature_position = exported_markdown.index(FEATURE_TITLES[0])
        second_feature_position = exported_markdown.index(FEATURE_TITLES[1])
        if first_feature_position < second_feature_position:
            raise AssertionError("导出的 Markdown 未保留人工调整的变更条目顺序")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Release 草稿编辑冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 草稿编辑与脱离 Git 导出冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
