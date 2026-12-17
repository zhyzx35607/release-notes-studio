#!/usr/bin/env python3
"""验证 Release Notes 模板的保存、列出和真实 CLI 应用流程。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"
PROJECT = "模板烟测项目"
TEMPLATE_NAME = "团队模板"
TITLE_FORMAT = "{project} {version} 发布说明"
CATEGORY_ORDER = ("修复", "新增功能", "其他变更")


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
        "user.name": "Release 模板烟测",
        "user.email": "release-note-template-smoke@example.invalid",
        "commit.gpgsign": "false",
    }.items():
        run_git(repo, "config", key, value, environment=environment)

    commit(
        repo,
        "README.md",
        "临时模板烟测项目。\n",
        "chore: 初始化烟测项目",
        environment=environment,
    )
    run_git(repo, "tag", FROM_REF, environment=environment)
    commit(
        repo,
        "src/export.py",
        "def export_items():\n    return []\n",
        "feat: 新增批量导出",
        environment=environment,
    )
    commit(
        repo,
        "src/parser.py",
        "def parse_export():\n    return []\n",
        "fix: 修复导出乱码",
        environment=environment,
    )
    commit(
        repo,
        "docs/deploy.md",
        "更新部署说明。\n",
        "docs: 更新部署说明",
        environment=environment,
    )
    run_git(repo, "tag", TO_REF, environment=environment)


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run_cli(
    environment: dict[str, str],
    *arguments: str,
) -> subprocess.CompletedProcess[str]:
    return run_command(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=ROOT,
        environment=environment,
    )


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = cli_environment()

    with tempfile.TemporaryDirectory(
        prefix="release-note-templates-smoke-",
        dir=temp_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "sample-project"
        draft_path = workspace / "release-draft.json"
        markdown_path = workspace / "github-release.md"
        exported_path = workspace / "github-release-export.md"
        create_repository(repo, environment)

        run_cli(
            environment,
            "template",
            "save",
            TEMPLATE_NAME,
            "--repo",
            str(repo),
            "--title-format",
            TITLE_FORMAT,
            "--category-order",
            ",".join(CATEGORY_ORDER),
        )
        listed = run_cli(environment, "template", "list", "--repo", str(repo))
        if TEMPLATE_NAME not in listed.stdout:
            raise AssertionError("模板列表未显示刚保存的模板名称")
        if TITLE_FORMAT not in listed.stdout:
            raise AssertionError("模板列表未显示保存的标题格式")

        preview = run_cli(
            environment,
            "github-release-draft",
            FROM_REF,
            TO_REF,
            "--repo",
            str(repo),
            "--project",
            PROJECT,
            "--template",
            TEMPLATE_NAME,
            "--draft-output",
            str(draft_path),
            "--output",
            str(markdown_path),
            "--preview",
        )

        draft_document = json.loads(draft_path.read_text(encoding="utf-8"))
        release_data = draft_document.get("release_data")
        if not isinstance(release_data, dict):
            raise AssertionError("Release 草稿 JSON 缺少 release_data 对象")
        if release_data.get("template_name") != TEMPLATE_NAME:
            raise AssertionError("Release 草稿 JSON 未记录所应用的模板名称")

        expected_title = f"{PROJECT} {TO_REF} 发布说明"
        if release_data.get("title") != expected_title:
            raise AssertionError("Release 草稿 JSON 中的模板标题不符合预期")

        markdown = markdown_path.read_text(encoding="utf-8")
        if not markdown.startswith(f"# {expected_title}\n"):
            raise AssertionError("导出的 Markdown 未使用模板标题")
        if "\n## 变更内容\n" not in markdown or "\n## 升级提示\n" not in markdown:
            raise AssertionError("导出的 Markdown 不符合 GitHub Release 正文结构")
        if markdown not in preview.stdout:
            raise AssertionError("CLI 预览输出未包含导出的 Markdown")

        run_cli(
            environment,
            "release-body",
            TO_REF,
            "--draft-source",
            str(draft_path),
            "--output",
            str(exported_path),
        )
        if exported_path.read_text(encoding="utf-8") != markdown:
            raise AssertionError("从已保存草稿导出的 GitHub Release 正文与预览不一致")

        actual_categories = [
            match.group(1)
            for match in re.finditer(r"(?m)^### (修复|新增功能|其他变更)\s*$", markdown)
        ]
        ordered_present_categories = [
            category for category in CATEGORY_ORDER if category in actual_categories
        ]
        if actual_categories != ordered_present_categories:
            raise AssertionError("模板分类顺序与导出的 Markdown 顺序不一致")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Release Notes 模板烟测失败：{error}", file=sys.stderr)
        return 1

    print("Release Notes 模板保存、列出、GitHub 草稿预览与导出烟测通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
