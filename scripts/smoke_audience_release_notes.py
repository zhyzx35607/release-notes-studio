#!/usr/bin/env python3
"""对中文发布说明受众版本 CLI 做端到端烟测。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0.0"
TO_TAG = "v1.1.0"
PROJECT = "中文发布说明烟测项目"
TITLE = "中文发布说明烟测项目 v1.1 发布说明"
RELEASE_DATE = "2026-12-16"
FEATURE_SUBJECT = "feat: 新增中文导出功能"
FEATURE_BODY = "支持将发布说明导出为中文 Markdown。\n保留多行正文。"
FEATURE_FILE = "src/导出器.py"
REFACTOR_SUBJECT = "refactor: 拆分内部渲染器"
REFACTOR_BODY = "将内部渲染逻辑拆分为独立模块。\n仅供开发者维护。"
REFACTOR_FILE = "src/渲染器.py"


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
        details = [f"命令失败（退出码 {result.returncode}）：{command!r}"]
        if result.stdout:
            details.append(f"标准输出：\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"标准错误：\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result.stdout


def run_git(
    repo: Path,
    *arguments: str,
    environment: dict[str, str],
) -> str:
    return run_command(
        ["git", "-C", str(repo), *arguments],
        cwd=ROOT,
        environment=environment,
    ).strip()


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def commit(
    repo: Path,
    filename: str,
    content: str,
    subject: str,
    *,
    body: str = "",
    environment: dict[str, str],
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename, environment=environment)
    commit_arguments = ["commit", "-q", "-m", subject]
    if body:
        commit_arguments.extend(("-m", body))
    run_git(repo, *commit_arguments, environment=environment)
    return run_git(repo, "rev-parse", "HEAD", environment=environment)


def create_repository(
    repo: Path,
    environment: dict[str, str],
) -> dict[str, str]:
    repo.mkdir()
    run_git(repo, "init", "-q", environment=environment)
    for key, value in {
        "user.name": "中文发布说明烟测",
        "user.email": "release-notes-smoke@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
    }.items():
        run_git(repo, "config", key, value, environment=environment)

    commit(
        repo,
        "README.md",
        "临时中文发布说明烟测项目。\n",
        "chore: 初始化烟测项目",
        environment=environment,
    )
    before_range = commit(
        repo,
        "docs/范围外说明.md",
        "起始标签之前的提交不应进入本次发布说明。\n",
        "docs: 增加范围外说明",
        environment=environment,
    )
    run_git(repo, "tag", FROM_TAG, environment=environment)
    feature = commit(
        repo,
        FEATURE_FILE,
        "def export_release_notes():\n    return '中文 Markdown'\n",
        FEATURE_SUBJECT,
        body=FEATURE_BODY,
        environment=environment,
    )
    refactor = commit(
        repo,
        REFACTOR_FILE,
        "def render_internal_notes():\n    return 'developer-only'\n",
        REFACTOR_SUBJECT,
        body=REFACTOR_BODY,
        environment=environment,
    )
    run_git(repo, "tag", TO_TAG, environment=environment)
    after_range = commit(
        repo,
        "docs/发布后说明.md",
        "目标标签之后的提交不应进入本次发布说明。\n",
        "docs: 增加发布后说明",
        environment=environment,
    )
    return {
        "before_range": before_range,
        "feature": feature,
        "refactor": refactor,
        "after_range": after_range,
    }


def git_metadata(
    repo: Path,
    commit_hash: str,
    *,
    environment: dict[str, str],
) -> dict[str, Any]:
    metadata = run_git(
        repo,
        "show",
        "-s",
        "--format=%H%x00%s%x00%b",
        commit_hash,
        environment=environment,
    )
    fields = metadata.split("\x00")
    if len(fields) != 3:
        raise AssertionError(f"无法解析提交元数据：{commit_hash}")
    changed_files = run_git(
        repo,
        "diff-tree",
        "--no-commit-id",
        "--name-only",
        "--root",
        "-r",
        "-m",
        "-z",
        commit_hash,
        environment=environment,
    )
    files = sorted(
        set(path for path in changed_files.split("\x00") if path)
    )
    return {
        "hash": fields[0],
        "subject": fields[1],
        "body": fields[2].strip(),
        "files": files,
    }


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
            FROM_TAG,
            TO_TAG,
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


def assert_commit_metadata(
    saved: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    if saved.get("hash") != expected["hash"]:
        raise AssertionError(f"草稿提交哈希不匹配：{saved!r}")
    source_hash = saved.get("source_hash")
    if source_hash is not None and source_hash != expected["hash"]:
        raise AssertionError(f"草稿 source_hash 不匹配：{saved!r}")
    if saved.get("short_hash") != expected["hash"][:7]:
        raise AssertionError(f"草稿短哈希不匹配：{saved!r}")
    if saved.get("subject") != expected["subject"]:
        raise AssertionError(f"草稿提交主题不匹配：{saved!r}")
    if str(saved.get("body", "")).strip() != expected["body"]:
        raise AssertionError(f"草稿提交正文不匹配：{saved!r}")
    if sorted(saved.get("files", [])) != expected["files"]:
        raise AssertionError(f"草稿提交文件不匹配：{saved!r}")


def smoke_test() -> None:
    environment = cli_environment()
    with tempfile.TemporaryDirectory(prefix="audience-release-notes-smoke-") as temporary:
        root = Path(temporary)
        repo = root / "中文发布说明项目"
        workspace = root / "saved-draft"
        export_dir = root / "exports"
        hashes = create_repository(repo, environment)
        repository_head = run_git(repo, "rev-parse", "HEAD", environment=environment)
        repository_status = run_git(repo, "status", "--porcelain", environment=environment)
        repository_tags = run_git(repo, "tag", "--list", environment=environment).splitlines()

        run_audiences(repo, workspace, environment)
        draft_path = workspace / "draft.json"
        markdown_paths = {
            audience: workspace / f"{audience}.md"
            for audience in ("user", "developer")
        }
        original_draft = draft_path.read_bytes()
        original_markdowns = {
            audience: path.read_bytes() for audience, path in markdown_paths.items()
        }
        state = json.loads(original_draft)
        if state.get("from_ref") != FROM_TAG or state.get("to_ref") != TO_TAG:
            raise AssertionError("草稿没有保存正确的 Git 范围。")
        for key in ("markdowns", "generated_markdowns"):
            values = state.get(key)
            if not isinstance(values, dict) or set(values) != {"user", "developer"}:
                raise AssertionError(f"草稿 {key} 没有同时保存用户版和维护者版。")

        expected_range = run_git(
            repo,
            "rev-list",
            "--reverse",
            f"{FROM_TAG}..{TO_TAG}",
            environment=environment,
        ).splitlines()
        if expected_range != [hashes["feature"], hashes["refactor"]]:
            raise AssertionError("烟测仓库的标签范围没有形成预期提交顺序。")
        commits = state.get("commits")
        if not isinstance(commits, list) or len(commits) != 2:
            raise AssertionError(f"草稿应包含恰好两个范围内提交：{commits!r}")
        saved_hashes = [commit_data.get("hash") for commit_data in commits]
        if saved_hashes != expected_range:
            raise AssertionError(f"草稿提交顺序错误：{saved_hashes!r}")
        if hashes["before_range"] in saved_hashes or hashes["after_range"] in saved_hashes:
            raise AssertionError("范围外提交意外进入草稿。")

        for saved_commit, commit_hash in zip(commits, expected_range):
            if not isinstance(saved_commit, dict):
                raise AssertionError(f"草稿提交不是对象：{saved_commit!r}")
            assert_commit_metadata(
                saved_commit,
                git_metadata(repo, commit_hash, environment=environment),
            )

        user_markdown = original_markdowns["user"].decode("utf-8")
        developer_markdown = original_markdowns["developer"].decode("utf-8")
        for markdown in (user_markdown, developer_markdown):
            if TITLE not in markdown or f"发布日期：{RELEASE_DATE}" not in markdown:
                raise AssertionError("Markdown 缺少标题或发布日期。")
        if "新增中文导出功能" not in user_markdown:
            raise AssertionError("用户版缺少功能提交。")
        if "拆分内部渲染器" in user_markdown:
            raise AssertionError("用户版意外包含内部重构提交。")
        if REFACTOR_BODY in user_markdown or REFACTOR_FILE in user_markdown:
            raise AssertionError("用户版意外包含开发者正文或文件路径。")
        if REFACTOR_SUBJECT not in developer_markdown:
            raise AssertionError("开发者版缺少完整重构主题。")
        if any(line not in developer_markdown for line in REFACTOR_BODY.splitlines()):
            raise AssertionError("开发者版缺少重构正文。")
        if REFACTOR_FILE not in developer_markdown:
            raise AssertionError("开发者版缺少重构正文或文件路径。")
        if user_markdown == developer_markdown:
            raise AssertionError("用户版和开发者版不应相同。")

        output = run_audiences(
            repo,
            workspace,
            environment,
            "--preview",
            "both",
            "--export-dir",
            str(export_dir),
        )
        if draft_path.read_bytes() != original_draft:
            raise AssertionError("导出改变了原始 draft.json。")
        for audience, path in markdown_paths.items():
            if path.read_bytes() != original_markdowns[audience]:
                raise AssertionError(f"导出改变了工作区中的 {audience} 版 Markdown。")
            exported_path = export_dir / path.name
            if not exported_path.exists():
                raise AssertionError(f"缺少导出的 {audience} 版 Markdown。")
            exported_bytes = exported_path.read_bytes()
            if exported_bytes != original_markdowns[audience]:
                raise AssertionError(f"导出的 {audience} 版与工作区稿件不一致。")
            if exported_bytes.decode("utf-8") not in output:
                raise AssertionError(f"预览输出缺少导出的 {audience} 版内容。")
        if run_git(repo, "rev-parse", "HEAD", environment=environment) != repository_head:
            raise AssertionError("预览或导出改变了 Git 仓库 HEAD。")
        if run_git(repo, "status", "--porcelain", environment=environment) != repository_status:
            raise AssertionError("预览或导出改变了 Git 工作树。")
        if run_git(repo, "tag", "--list", environment=environment).splitlines() != repository_tags:
            raise AssertionError("预览或导出改变了 Git 标签列表。")


def main() -> int:
    try:
        smoke_test()
    except (
        AssertionError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        ValueError,
        json.JSONDecodeError,
    ) as error:
        print(f"中文发布说明受众版本烟测失败：{error}", file=sys.stderr)
        return 1

    print("中文发布说明受众版本、范围过滤及导出烟测通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
