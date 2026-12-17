#!/usr/bin/env python3
"""用三个有效草稿验证 release-check 的通过、失败与只读行为。"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PASS_TEXT = "检查通过：未发现版本、分类内容、未处理占位符、链接或来源追溯问题；Release 草稿完整，可进入发布流程。"


def cli_environment(tmpdir: Path) -> dict[str, str]:
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    environment["TMPDIR"] = str(tmpdir)
    return environment


def make_draft(
    markdown: str,
    version: str,
    release_items: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "from_ref": "v1.0",
        "to_ref": "v1.1",
        "audience": "user",
        "generated_markdowns": {"user": markdown, "developer": markdown},
        "markdowns": {"user": markdown, "developer": markdown},
        "release_data": {
            "version": version,
            "release_items": release_items if release_items is not None else [],
        },
    }


def write_draft(path: Path, document: dict[str, object]) -> bytes:
    original_bytes = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.write_bytes(original_bytes)
    return original_bytes


def run_check(
    draft_path: Path,
    *,
    cwd: Path,
    environment: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    command = [sys.executable, "-m", "release_notes_studio", "release-check", str(draft_path)]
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
    return result, command


def describe_result(
    result: subprocess.CompletedProcess[str], command: list[str], cwd: Path
) -> str:
    details = [f"命令：{command!r}", f"工作目录：{cwd}", f"退出码：{result.returncode}"]
    if result.stdout:
        details.append(f"stdout：\n{result.stdout.rstrip()}")
    if result.stderr:
        details.append(f"stderr：\n{result.stderr.rstrip()}")
    return "\n".join(details)


def require_unchanged(path: Path, original_bytes: bytes, expected_hash: str) -> None:
    actual_bytes = path.read_bytes()
    actual_hash = hashlib.sha256(actual_bytes).hexdigest()
    if actual_bytes != original_bytes or actual_hash != expected_hash:
        raise AssertionError(
            f"release-check 修改了草稿文件 {path}："
            f"原始 SHA-256={expected_hash}，当前 SHA-256={actual_hash}"
        )


def require_exit_code(
    result: subprocess.CompletedProcess[str],
    command: list[str],
    *,
    cwd: Path,
    expected: int,
    context: str,
) -> str:
    if result.returncode != expected:
        raise AssertionError(
            f"{context}应退出 {expected}，实际为 {result.returncode}\n"
            f"{describe_result(result, command, cwd)}"
        )
    return result.stdout + result.stderr


def require_text(output: str, expected: str, context: str) -> None:
    if expected not in output:
        raise AssertionError(f"{context}缺少 {expected!r}：\n{output}")


def check_fixture(
    path: Path,
    original_bytes: bytes,
    *,
    cwd: Path,
    environment: dict[str, str],
    expected_exit_code: int,
    context: str,
) -> str:
    expected_hash = hashlib.sha256(original_bytes).hexdigest()
    result, command = run_check(path, cwd=cwd, environment=environment)
    require_unchanged(path, original_bytes, expected_hash)
    return require_exit_code(
        result,
        command,
        cwd=cwd,
        expected=expected_exit_code,
        context=context,
    )


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)

    complete_markdown = (
        "# Release\n\n"
        "**版本标签：** v1.1\n\n"
        "## 变更内容\n\n"
        "### 新增功能\n"
        "- 新增批量导出功能。\n"
    )
    incomplete_markdown = (
        "# Release\n\n"
        "**版本标签：** v1.1\n\n"
        "## 变更内容\n\n"
        "### 新增功能\n"
        "- TODO: 补充功能说明\n"
    )

    with tempfile.TemporaryDirectory(prefix="release-readiness-smoke-", dir=temp_root) as temporary:
        workspace = Path(temporary)
        environment = cli_environment(workspace)

        complete_path = workspace / "complete-draft.json"
        source_items = [{"hash": "a" * 40}]
        complete_bytes = write_draft(
            complete_path,
            make_draft(complete_markdown, "v1.1", release_items=source_items),
        )
        complete_output = check_fixture(
            complete_path,
            complete_bytes,
            cwd=workspace,
            environment=environment,
            expected_exit_code=0,
            context="完整草稿检查",
        )
        require_text(complete_output, PASS_TEXT, "完整草稿检查")

        incomplete_path = workspace / "incomplete-draft.json"
        incomplete_bytes = write_draft(
            incomplete_path,
            make_draft(incomplete_markdown, "v1.0", release_items=source_items),
        )
        incomplete_output = check_fixture(
            incomplete_path,
            incomplete_bytes,
            cwd=workspace,
            environment=environment,
            expected_exit_code=1,
            context="不完整草稿检查",
        )
        for expected in (
            "[版本信息] release_data.version / Markdown 第 3 行",
            "[变更内容] Markdown 第 7 行",
            "[未处理占位符] Markdown 第 8 行",
            "目标版本不一致",
            "请补充条目或移除空分类",
            "请替换为可发布的实际内容",
        ):
            require_text(incomplete_output, expected, "不完整草稿检查")

        empty_path = workspace / "empty-draft.json"
        empty_bytes = write_draft(empty_path, make_draft("", ""))
        empty_output = check_fixture(
            empty_path,
            empty_bytes,
            cwd=workspace,
            environment=environment,
            expected_exit_code=1,
            context="空草稿检查",
        )
        require_text(empty_output, "[版本信息] release_data.version / Markdown 版本标签", "空草稿检查")
        require_text(empty_output, "[变更内容] Markdown", "空草稿检查")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Release 就绪检查冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 就绪检查 CLI 冒烟验证通过：完整、不完整和空草稿均符合预期，草稿内容保持不变。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
