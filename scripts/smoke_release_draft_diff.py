#!/usr/bin/env python3
"""通过真实 CLI 验证已保存 Release 草稿之间的差异。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
ADDED = "批量导入功能"
REMOVED = "单项导入功能"
UNCHANGED = "稳定 CSV 导出"


def run_cli(cwd: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "release_notes_studio", "release-diff", *arguments],
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def write_draft(path: Path, version: str, markdown: str) -> bytes:
    document = {
        "schema_version": 1,
        "from_ref": "v0.9",
        "to_ref": version,
        "audience": "user",
        "markdowns": {"user": markdown, "developer": markdown},
        "generated_markdowns": {"user": markdown, "developer": markdown},
    }
    payload = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.write_bytes(payload)
    return payload


def require_content(text: str, context: str) -> None:
    for content in (ADDED, REMOVED, UNCHANGED):
        if content not in text:
            raise AssertionError(f"{context}缺少预期内容 {content!r}：\n{text}")
    for category in ("新增", "删除", "保持不变"):
        if category not in text:
            raise AssertionError(f"{context}缺少“{category}”差异分类：\n{text}")


def smoke_test() -> None:
    old_markdown = f"# v1.0\n\n- {REMOVED}\n- {UNCHANGED}\n"
    new_markdown = f"# v1.1\n\n- {ADDED}\n- {UNCHANGED}\n"

    with tempfile.TemporaryDirectory(prefix="release-draft-diff-smoke-") as temporary:
        workspace = Path(temporary)
        old_draft = workspace / "旧版草稿.json"
        new_draft = workspace / "新版草稿.json"
        originals = {
            old_draft: write_draft(old_draft, "v1.0", old_markdown),
            new_draft: write_draft(new_draft, "v1.1", new_markdown),
        }

        arguments = (str(old_draft), str(new_draft), "--audience", "user")
        preview = run_cli(workspace, *arguments)
        if preview.returncode != 0 or preview.stderr:
            raise AssertionError(f"差异预览命令未按预期完成：{preview!r}")
        require_content(preview.stdout, "差异预览")

        output = workspace / "草稿差异.md"
        exported = run_cli(workspace, *arguments, "--output", str(output))
        if exported.returncode != 0 or exported.stderr:
            raise AssertionError(f"差异导出命令未按预期完成：{exported!r}")
        if not output.is_file():
            raise AssertionError("差异导出命令没有创建 Markdown 文件")
        require_content(output.read_text(encoding="utf-8"), "导出的 Markdown")

        missing_draft = workspace / "缺失草稿.json"
        missing = run_cli(workspace, str(missing_draft), str(new_draft))
        diagnostic = missing.stderr
        if missing.returncode == 0:
            raise AssertionError("缺失草稿命令应以非零状态退出")
        if "草稿" not in diagnostic or missing_draft.name not in diagnostic:
            raise AssertionError(f"缺失草稿没有清楚指出中文错误：{diagnostic!r}")

        for path, original in originals.items():
            if path.read_bytes() != original:
                raise AssertionError(f"源草稿字节被改动：{path.name}")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, ValueError) as error:
        print(f"Release 草稿差异冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 草稿差异冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
