"""真实子进程验证已保存 Release 草稿之间的差异对比。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseDraftDiffCliTest(unittest.TestCase):
    def _run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        command_env = os.environ.copy()
        command_env["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), command_env.get("PYTHONPATH", "")) if part
        )
        return subprocess.run(
            [sys.executable, "-m", "release_notes_studio", *arguments],
            cwd=ROOT,
            env=command_env,
            capture_output=True,
            text=True,
        )

    def _write_draft(self, path: Path, *, new: bool) -> None:
        user_markdown = "# 发布说明\n\n- 用户共同内容\n"
        developer_markdown = "# 发布说明\n\n- 开发者共同内容\n"
        if new:
            user_markdown += "- 用户新增条目\n"
            developer_markdown += "- 开发者新增条目\n"
        else:
            user_markdown += "- 用户旧条目\n"
            developer_markdown += "- 开发者旧条目\n"

        document = {
            "schema_version": 1,
            "from_ref": "v1.0",
            "to_ref": "v2.0" if new else "v1.0",
            "audience": "developer",
            "markdowns": {"user": user_markdown, "developer": developer_markdown},
            "generated_markdowns": {"user": user_markdown, "developer": developer_markdown},
            "fields": {},
        }
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_default_audience_exports_readable_markdown_without_changing_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            old_path = directory / "old.json"
            new_path = directory / "new.json"
            output_path = directory / "difference.md"
            self._write_draft(old_path, new=False)
            self._write_draft(new_path, new=True)
            source_bytes = (old_path.read_bytes(), new_path.read_bytes())

            result = self._run_cli(
                "release-diff", str(old_path), str(new_path), "-o", str(output_path)
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            markdown = output_path.read_text(encoding="utf-8")
            self.assertTrue(markdown.startswith("# "), markdown)
            self.assertIn("新增", markdown)
            self.assertIn("删除", markdown)
            self.assertIn("不变", markdown)
            self.assertIn("开发者新增条目", markdown)
            self.assertIn("开发者旧条目", markdown)
            self.assertIn("开发者共同内容", markdown)
            self.assertNotIn("用户新增条目", markdown)
            self.assertEqual((old_path.read_bytes(), new_path.read_bytes()), source_bytes)

    def test_audience_option_selects_user_markdown_for_stdout_preview(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            old_path = directory / "old.json"
            new_path = directory / "new.json"
            self._write_draft(old_path, new=False)
            self._write_draft(new_path, new=True)
            source_bytes = (old_path.read_bytes(), new_path.read_bytes())

            result = self._run_cli(
                "release-diff", str(old_path), str(new_path), "--audience", "user"
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("用户新增条目", result.stdout)
            self.assertIn("用户旧条目", result.stdout)
            self.assertIn("用户共同内容", result.stdout)
            self.assertNotIn("开发者新增条目", result.stdout)
            self.assertEqual((old_path.read_bytes(), new_path.read_bytes()), source_bytes)

    def test_missing_draft_fails_with_chinese_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            old_path = directory / "old.json"
            missing_path = directory / "missing.json"
            self._write_draft(old_path, new=False)
            source_bytes = old_path.read_bytes()

            result = self._run_cli("release-diff", str(old_path), str(missing_path))

            self.assertNotEqual(result.returncode, 0)
            self.assertRegex(result.stderr, "[\\u4e00-\\u9fff]")
            self.assertEqual(old_path.read_bytes(), source_bytes)
            self.assertFalse(missing_path.exists())


if __name__ == "__main__":
    unittest.main()
