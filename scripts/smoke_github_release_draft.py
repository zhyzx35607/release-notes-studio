#!/usr/bin/env python3
"""Exercise the real CLI's local GitHub Release-page draft workflow."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run_git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def commit(repository: Path, message: str, content: str) -> str:
    (repository / "CHANGELOG.md").write_text(content, encoding="utf-8")
    run_git(repository, "add", "-A")
    run_git(repository, "commit", "-qm", message)
    return run_git(repository, "rev-parse", "--short=7", "HEAD")


def run_cli(repository: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="github-release-draft-smoke-") as temporary:
        workspace = Path(temporary)
        repository = workspace / "示例项目"
        repository.mkdir()
        run_git(repository, "init", "-q")
        run_git(repository, "config", "user.name", "Release Smoke")
        run_git(repository, "config", "user.email", "release-smoke@example.invalid")

        commit(repository, "chore: 建立基线", "初始版本\n")
        run_git(repository, "tag", "v1.0.0")
        feature_hash = commit(repository, "feat: 新增批量导出", "支持批量导出\n")
        fix_hash = commit(repository, "fix: 修复空响应", "修复空响应\n")
        run_git(repository, "tag", "v2.0.0")
        run_git(repository, "tag", "v2.0.1")
        commit(repository, "chore: 发布后调整", "发布后调整\n")

        markdown_path = workspace / "github-release.md"
        exported_path = workspace / "exported-github-release.md"
        draft_path = workspace / "release-draft.json"
        title = "示例项目 2.0.0 发布说明"
        upgrade_hint = "升级前请备份数据库。"
        generated = run_cli(
            repository,
            "github-release-draft",
            "v1.0.0",
            "v2.0.0",
            "--repo",
            str(repository),
            "--project",
            "示例项目",
            "--title",
            title,
            "--installation",
            upgrade_hint,
            "--date",
            "2026-12-10",
            "--output",
            str(markdown_path),
            "--draft-output",
            str(draft_path),
        )
        if generated.returncode != 0:
            raise AssertionError(f"Release 草稿生成失败：{generated.stderr}")
        expected_messages = [
            f"Release 草稿已保存：{draft_path}",
            f"Release 草稿已导出：{markdown_path}",
            "文件变更概览",
            "修改（2）：",
            f"- CHANGELOG.md — feat: 新增批量导出（{feature_hash}）",
            f"- CHANGELOG.md — fix: 修复空响应（{fix_hash}）",
        ]
        if generated.stdout.splitlines() != expected_messages:
            raise AssertionError(f"Release 导出状态信息不符合预期：{generated.stdout!r}")
        if not markdown_path.is_file() or not draft_path.is_file():
            raise AssertionError("Release Markdown 导出文件或可编辑草稿未生成")

        markdown = markdown_path.read_text(encoding="utf-8")
        document = json.loads(draft_path.read_text(encoding="utf-8"))
        release_data = document.get("release_data", {})
        expected_sections = (f"# {title}", "## 变更内容", "## 升级提示", upgrade_hint)
        if any(section not in markdown for section in expected_sections):
            raise AssertionError("导出的 GitHub Release 页面缺少标题、变更内容或升级提示")
        for excluded in ("**发布日期：**", "## 安装与升级提示", "## 下载与文档"):
            if excluded in markdown:
                raise AssertionError(f"GitHub Release 页面不应包含完整 Release 字段：{excluded}")
        if release_data.get("title") != title:
            raise AssertionError("可编辑草稿未保留自定义 Release 标题")
        if document.get("from_ref") != "v1.0.0" or document.get("to_ref") != "v2.0.0":
            raise AssertionError("可编辑草稿未保留起止标签")
        if document.get("markdowns", {}).get("user") != markdown:
            raise AssertionError("Markdown 导出与可编辑草稿中的 Release 正文不一致")
        exported = run_cli(
            repository,
            "release-body",
            "v2.0.0",
            "--draft-source",
            str(draft_path),
            "--output",
            str(exported_path),
        )
        if exported.returncode != 0:
            raise AssertionError(f"已保存的 GitHub Release 正文导出失败：{exported.stderr}")
        if exported_path.read_text(encoding="utf-8") != markdown:
            raise AssertionError("release-body 导出与 GitHub Release Markdown 不一致")
        body = release_data.get("body", "")
        for expected in ("新增批量导出", "修复空响应"):
            if expected not in body or expected not in markdown:
                raise AssertionError(f"Release 正文缺少范围内变更：{expected}")
        for excluded in ("建立基线", "发布后调整"):
            if excluded in body or excluded in markdown:
                raise AssertionError(f"Release 正文包含标签范围之外的提交：{excluded}")

        empty_markdown_path = workspace / "empty-release.md"
        empty_draft_path = workspace / "empty-release.json"
        no_changes = run_cli(
            repository,
            "github-release-draft",
            "v2.0.0",
            "v2.0.1",
            "--repo",
            str(repository),
            "--output",
            str(empty_markdown_path),
            "--draft-output",
            str(empty_draft_path),
        )
        if no_changes.returncode == 0 or no_changes.stdout.strip():
            raise AssertionError(f"无变更范围不应生成空白 Release 草稿：{no_changes!r}")
        if "指向同一个提交" not in no_changes.stderr or "无法生成 Release 草稿" not in no_changes.stderr:
            raise AssertionError(f"相同提交的版本范围应拒绝生成空草稿：{no_changes.stderr!r}")
        if empty_markdown_path.exists() or empty_draft_path.exists():
            raise AssertionError("无变更范围不应创建 Markdown 导出或可编辑草稿")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"GitHub Release 草稿冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("GitHub Release 草稿冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
