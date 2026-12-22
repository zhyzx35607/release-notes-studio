#!/usr/bin/env python3
"""验证正式 audiences CLI 能从同一 Git 范围预览并导出两种受众版本。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"
PROJECT = "受众预览烟测项目"
TITLE = f"{PROJECT} v1.1 发布说明"
RELEASE_DATE = "2026-12-22"
FEATURE_SUBJECT = "feat: 新增状态筛选"
FEATURE_TEXT = "新增状态筛选"
REFACTOR_SUBJECT = "refactor: 拆分内部渲染器"
REFACTOR_TEXT = "内部渲染器"


def run_command(command: list[str], *, cwd: Path, environment: dict[str, str]) -> str:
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
        details = [f"命令执行失败，退出码 {result.returncode}：{command!r}"]
        if result.stdout:
            details.append(f"标准输出：\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"标准错误：\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result.stdout


def run_git(repo: Path, *arguments: str, environment: dict[str, str]) -> str:
    return run_command(
        ["git", "-C", str(repo), *arguments],
        cwd=ROOT,
        environment=environment,
    ).strip()


def commit(
    repo: Path,
    filename: str,
    content: str,
    subject: str,
    *,
    environment: dict[str, str],
) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename, environment=environment)
    run_git(repo, "commit", "-q", "-m", subject, environment=environment)


def create_repository(repo: Path, environment: dict[str, str]) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q", environment=environment)
    for key, value in {
        "user.name": "受众预览烟测",
        "user.email": "audience-preview-smoke@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repo, "config", key, value, environment=environment)

    commit(
        repo,
        "README.md",
        "临时受众版本烟测项目。\n",
        "chore: 初始化烟测项目",
        environment=environment,
    )
    run_git(repo, "tag", FROM_REF, environment=environment)
    commit(
        repo,
        "src/filter.py",
        "def filter_by_status(items):\n    return items\n",
        FEATURE_SUBJECT,
        environment=environment,
    )
    commit(
        repo,
        "src/renderer.py",
        "def render_release(items):\n    return items\n",
        REFACTOR_SUBJECT,
        environment=environment,
    )
    run_git(repo, "tag", TO_REF, environment=environment)


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run_audiences(
    repo: Path,
    workspace: Path,
    environment: dict[str, str],
    *arguments: str,
) -> str:
    return run_command(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "audiences",
            FROM_REF,
            TO_REF,
            "--repo",
            str(repo),
            "--project",
            PROJECT,
            "--title",
            TITLE,
            "--date",
            RELEASE_DATE,
            "--workspace",
            str(workspace),
            *arguments,
        ],
        cwd=ROOT,
        environment=environment,
    )


def smoke_test() -> None:
    environment = cli_environment()
    with tempfile.TemporaryDirectory(prefix="release-audience-preview-smoke-") as temporary:
        root = Path(temporary)
        repo = root / "sample-project"
        workspace = root / "saved-draft"
        export_dir = root / "exports"
        create_repository(repo, environment)

        run_audiences(repo, workspace, environment)
        draft_path = workspace / "draft.json"
        source_markdowns = {
            audience: (workspace / f"{audience}.md").read_bytes()
            for audience in ("user", "developer")
        }
        state = json.loads(draft_path.read_text(encoding="utf-8"))
        if state.get("from_ref") != FROM_REF or state.get("to_ref") != TO_REF:
            raise AssertionError("已保存的草稿没有保留正确的 Git 范围。")
        if set(state.get("markdowns", {})) != {"user", "developer"}:
            raise AssertionError("已保存的草稿未包含用户版和开发者版。")

        preview = run_audiences(
            repo,
            workspace,
            environment,
            "--preview",
            "both",
            "--export-dir",
            str(export_dir),
        )
        for heading in ("## 用户版预览", "## 开发者版预览"):
            if heading not in preview:
                raise AssertionError(f"CLI 预览缺少{heading}部分。")

        exported = {
            audience: (export_dir / f"{audience}.md").read_bytes()
            for audience in ("user", "developer")
        }
        for audience, markdown_bytes in exported.items():
            if markdown_bytes != source_markdowns[audience]:
                raise AssertionError(f"导出的{audience}版与工作区稿件不一致。")
            markdown = markdown_bytes.decode("utf-8")
            if f"# {TITLE}" not in markdown or FEATURE_TEXT not in markdown:
                raise AssertionError(f"导出的{audience}版缺少标题或用户功能条目。")
            if markdown not in preview:
                raise AssertionError(f"CLI 预览中缺少导出的{audience}版内容。")

        user_markdown = exported["user"].decode("utf-8")
        developer_markdown = exported["developer"].decode("utf-8")
        if user_markdown == developer_markdown:
            raise AssertionError("用户版和开发者版内容应有所不同。")
        if REFACTOR_TEXT in user_markdown or REFACTOR_SUBJECT in user_markdown:
            raise AssertionError("用户版意外包含了内部重构内容。")
        if REFACTOR_TEXT not in developer_markdown or REFACTOR_SUBJECT not in developer_markdown:
            raise AssertionError("开发者版缺少内部重构内容。")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"受众预览烟测失败：{error}", file=sys.stderr)
        return 1

    print("受众版本 CLI 预览与 Markdown 导出烟测通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
