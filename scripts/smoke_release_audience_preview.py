#!/usr/bin/env python3
"""验证 release 正式入口的用户版、开发者版预览和 Markdown 导出。"""

from __future__ import annotations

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


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run_release(
    repo: Path,
    audience: str,
    output: Path,
    environment: dict[str, str],
) -> str:
    return run_command(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "release",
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
            "--audience",
            audience,
            "--output",
            str(output),
            "--preview",
        ],
        cwd=ROOT,
        environment=environment,
    )


def smoke_test() -> None:
    environment = cli_environment()
    with tempfile.TemporaryDirectory(prefix="release-audience-preview-smoke-") as temporary:
        root = Path(temporary)
        repo = root / "sample-project"
        export_dir = root / "exports"
        export_dir.mkdir()
        run_command(
            [sys.executable, str(ROOT / "examples/audience_preview/create_repo.py"), str(repo)],
            cwd=ROOT,
            environment=environment,
        )

        exported: dict[str, str] = {}
        previews: dict[str, str] = {}
        for audience in ("user", "developer"):
            output = export_dir / f"{audience}.md"
            previews[audience] = run_release(repo, audience, output, environment)
            exported[audience] = output.read_text(encoding="utf-8")
            if f"# {TITLE}" not in exported[audience] or FEATURE_TEXT not in exported[audience]:
                raise AssertionError(f"{audience} 版导出缺少标题或用户功能条目。")
            if exported[audience] not in previews[audience]:
                raise AssertionError(f"{audience} 版 CLI 预览与 Markdown 导出不一致。")

        user_markdown = exported["user"]
        developer_markdown = exported["developer"]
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

    print("release 正式入口的双受众预览与 Markdown 导出烟测通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
