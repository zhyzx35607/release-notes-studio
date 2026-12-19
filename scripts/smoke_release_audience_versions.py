#!/usr/bin/env python3
"""验证同一 Git 版本范围的用户版和开发者版生成、预览与导出。"""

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
PROJECT = "受众版本烟测项目"
TITLE = f"{PROJECT} v1.1 发布说明"
RELEASE_DATE = "2026-12-16"
FEATURE_SUBJECT = "feat: 新增状态筛选"
FEATURE_TEXT = "新增状态筛选"
REFACTOR_SUBJECT = "refactor: 拆分内部渲染器"
REFACTOR_TEXT = "内部渲染器"


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
) -> str:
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
        "user.name": "受众版本烟测",
        "user.email": "release-audience-smoke@example.invalid",
        "commit.gpgsign": "false",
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
    with tempfile.TemporaryDirectory(prefix="release-audience-versions-smoke-") as temporary:
        root = Path(temporary)
        repo = root / "sample-project"
        workspace = root / "saved-draft"
        export_dir = root / "exports"
        create_repository(repo, environment)

        # 通过与用户相同的 CLI 命令生成工作区稿件。
        run_audiences(repo, workspace, environment)
        draft_path = workspace / "draft.json"
        source_markdowns = {
            audience: (workspace / f"{audience}.md").read_bytes()
            for audience in ("user", "developer")
        }
        state = json.loads(draft_path.read_text(encoding="utf-8"))
        if set(state.get("markdowns", {})) != {"user", "developer"}:
            raise AssertionError("已保存的草稿未包含用户版和开发者版。")

        # 单次 CLI 调用应同时预览两版并导出两份 Markdown。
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
            audience: (export_dir / f"{audience}.md").read_text(encoding="utf-8")
            for audience in ("user", "developer")
        }
        for audience, markdown in exported.items():
            source_path = workspace / f"{audience}.md"
            if source_path.read_bytes() != source_markdowns[audience]:
                raise AssertionError(f"导出过程修改了工作区中的{audience}版稿件。")
            if markdown.encode("utf-8") != source_markdowns[audience]:
                raise AssertionError(f"导出的{audience}版与工作区稿件不一致。")
            if f"# {TITLE}" not in markdown or FEATURE_TEXT not in markdown:
                raise AssertionError(f"导出的{audience}版缺少标题或用户功能条目。")
            if markdown not in preview:
                raise AssertionError(f"CLI 预览中缺少导出的{audience}版内容。")

        if exported["user"] == exported["developer"]:
            raise AssertionError("用户版和开发者版内容应有所不同。")
        if REFACTOR_TEXT in exported["user"]:
            raise AssertionError("用户版意外包含了内部重构内容。")
        if REFACTOR_TEXT not in exported["developer"]:
            raise AssertionError("开发者版缺少内部重构内容。")
        missing_content_notices = {
            "user": "## 修复与体验优化\n\n（本版本暂无相关变更。）",
            "developer": "## 修复\n\n（本版本暂无相关变更。）",
        }
        for audience, notice in missing_content_notices.items():
            if notice not in exported[audience]:
                raise AssertionError(f"导出的{audience}版缺少空分类提示。")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"受众版本烟测失败：{error}", file=sys.stderr)
        return 1

    print("受众版本烟测通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
