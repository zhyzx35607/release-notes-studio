#!/usr/bin/env python3
"""通过真实 CLI 验证按版本查找已保存 Release 草稿并比较正文。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
ADDED = "- 批量导入功能"
REMOVED = "- 单项导入功能"
MODIFIED_BEFORE = "- 导入后旧行为"
MODIFIED_AFTER = "- 导入后新行为"
UNCHANGED = "- 稳定 CSV 导出"


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
    expected_returncode: int = 0,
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
    if result.returncode != expected_returncode:
        details = [
            f"命令退出码为 {result.returncode}，预期为 {expected_returncode}：{command!r}"
        ]
        if result.stdout:
            details.append(f"标准输出：\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"标准错误：\n{result.stderr.rstrip()}")
        raise AssertionError("\n".join(details))
    return result


def run_cli(*arguments: str, expected_returncode: int = 0) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONIOENCODING"] = "utf-8"
    return run_command(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=ROOT,
        environment=environment,
        expected_returncode=expected_returncode,
    )


def release_body(*lines: str) -> str:
    return "# 发布说明\n" + "\n".join(lines) + "\n"


def write_draft(path: Path, version: str, markdown: str) -> None:
    document = {
        "schema_version": 1,
        "from_ref": "0.9",
        "to_ref": version,
        "audience": "user",
        "markdowns": {"user": markdown, "developer": markdown},
    }
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少预期内容 {expected!r}：\n{text}")


def require_difference(text: str) -> None:
    for expected in (
        "1.0 → 1.1",
        f"新增（1）\n\n- {ADDED}",
        f"删除（1）\n\n- {REMOVED}",
        "修改（1）",
        f"- 旧：{MODIFIED_BEFORE} → 新：{MODIFIED_AFTER}",
        "保持不变（5）",
        UNCHANGED,
    ):
        require_contains(text, expected, "差异预览")


def smoke_test() -> None:
    old_markdown = release_body(
        UNCHANGED,
        MODIFIED_BEFORE,
        "- 导入兼容说明",
        REMOVED,
        "- 迁移注意事项",
        "- 稳定 API",
    )
    new_markdown = release_body(
        UNCHANGED,
        MODIFIED_AFTER,
        "- 导入兼容说明",
        "- 迁移注意事项",
        "- 稳定 API",
        ADDED,
    )

    with tempfile.TemporaryDirectory(prefix="release-draft-diff-smoke-") as temporary:
        draft_source = Path(temporary) / "草稿"
        draft_source.mkdir()
        write_draft(draft_source / "release-1.0.json", "1.0", old_markdown)
        write_draft(draft_source / "release-1.1.json", "1.1", new_markdown)
        write_draft(draft_source / "release-1.2.json", "1.2", old_markdown)
        originals = {
            path: path.read_bytes()
            for path in sorted(draft_source.glob("*.json"))
        }

        preview = run_cli(
            "release-diff",
            "1.0",
            "1.1",
            "--draft-source",
            str(draft_source),
            "--audience",
            "user",
        )
        require_difference(preview.stdout)

        unchanged = run_cli(
            "release-diff",
            "1.0",
            "1.2",
            "--draft-source",
            str(draft_source),
            "--audience",
            "user",
        )
        require_contains(unchanged.stdout, "两份草稿正文没有内容差异。", "无差异预览")
        require_contains(unchanged.stdout, "新增（0）", "无差异预览")
        require_contains(unchanged.stdout, "删除（0）", "无差异预览")

        missing = run_cli(
            "release-diff",
            "1.0",
            "9.9",
            "--draft-source",
            str(draft_source),
            "--audience",
            "user",
            expected_returncode=2,
        )
        require_contains(missing.stderr, "未找到版本", "缺失版本错误")
        require_contains(missing.stderr, "9.9", "缺失版本错误")

        for path, original in originals.items():
            if path.read_bytes() != original:
                raise AssertionError(f"源草稿字节被改动：{path.name}")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"Release 草稿差异冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 草稿差异冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
