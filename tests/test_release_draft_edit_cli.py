"""真实子进程验证已保存 Release 草稿的编辑与导出入口。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def _write_exact(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        stream.write(text)


class ReleaseDraftEditCliTest(unittest.TestCase):
    def _run_cli(self, *arguments: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        command_env = os.environ.copy()
        command_env["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), command_env.get("PYTHONPATH", "")) if part
        )
        if env:
            command_env.update(env)
        return subprocess.run(
            [sys.executable, "-m", "release_notes_studio", *arguments],
            cwd=ROOT,
            env=command_env,
            capture_output=True,
            text=True,
        )

    def _write_draft(self, path: Path, *, audience: str = "user") -> dict[str, object]:
        document: dict[str, object] = {
            "schema_version": 1,
            "from_ref": "v1.0",
            "to_ref": "v2.0",
            "audience": audience,
            "markdowns": {
                "user": "# 用户版\n\n- 第一项\n- 第二项\n",
                "developer": "# 开发者版\n\n内部顺序 A\n内部顺序 B\n",
            },
            "generated_markdowns": {
                "user": "# 自动生成用户版\n",
                "developer": "# 自动生成开发者版\n",
            },
            "fields": {"title": "保留字段"},
        }
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return document

    def test_editor_invocation_uses_tmpdir_and_preserves_exact_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            tmpdir = temporary_path / "editor-tmp"
            tmpdir.mkdir()
            draft_path = temporary_path / "draft.json"
            original = self._write_draft(draft_path, audience="developer")
            edited_markdown = "## 编辑后\r\n\r\n- 第二项\r\n- 第一项\r\n结尾。\r\n"
            editor_script = temporary_path / "editor.py"
            editor_script.write_text(
                "from pathlib import Path\n"
                "import os\n"
                "import sys\n"
                "path = Path(sys.argv[1])\n"
                "Path(os.environ['EDITOR_LOG']).write_text(str(path), encoding='utf-8')\n"
                "with path.open('w', encoding='utf-8', newline='') as stream:\n"
                "    stream.write(os.environ['EDITOR_MARKDOWN'])\n",
                encoding="utf-8",
            )
            editor_log = temporary_path / "editor-path.txt"

            result = self._run_cli(
                "release-edit",
                str(draft_path),
                env={
                    "TMPDIR": str(tmpdir),
                    "VISUAL": f"{sys.executable} {editor_script}",
                    "EDITOR_LOG": str(editor_log),
                    "EDITOR_MARKDOWN": edited_markdown,
                },
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Release 草稿已保存", result.stdout)
            saved = json.loads(draft_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["audience"], "developer")
            self.assertEqual(saved["markdowns"]["developer"], edited_markdown)
            self.assertEqual(saved["markdowns"]["user"], original["markdowns"]["user"])
            self.assertEqual(saved["generated_markdowns"], original["generated_markdowns"])
            edited_path = Path(editor_log.read_text(encoding="utf-8"))
            self.assertTrue(edited_path.is_absolute())
            self.assertEqual(edited_path.parent.parent, tmpdir)
            self.assertFalse(edited_path.exists())
            self.assertEqual(list(tmpdir.iterdir()), [])

    def test_markdown_file_selects_audience_and_export_is_byte_for_byte(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            draft_path = temporary_path / "draft.json"
            original = self._write_draft(draft_path)
            replacement = "# 开发者编辑稿\n\n第三段\n\n第一段\n"
            replacement_path = temporary_path / "replacement.md"
            _write_exact(replacement_path, replacement)

            edited = self._run_cli(
                "release-edit",
                str(draft_path),
                "--markdown-file",
                str(replacement_path),
                "--audience",
                "developer",
            )
            self.assertEqual(edited.returncode, 0, edited.stderr)

            saved = json.loads(draft_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["audience"], "developer")
            self.assertEqual(saved["markdowns"]["developer"], replacement)
            self.assertEqual(saved["markdowns"]["user"], original["markdowns"]["user"])
            self.assertEqual(saved["generated_markdowns"], original["generated_markdowns"])
            source_bytes = draft_path.read_bytes()

            exported_stdout = self._run_cli("release-export", str(draft_path))
            self.assertEqual(exported_stdout.returncode, 0, exported_stdout.stderr)
            self.assertEqual(exported_stdout.stdout, replacement)
            self.assertEqual(exported_stdout.stderr, "")
            self.assertEqual(draft_path.read_bytes(), source_bytes)

            output_path = temporary_path / "exported.md"
            exported_file = self._run_cli(
                "release-export",
                str(draft_path),
                "--audience",
                "user",
                "--output",
                str(output_path),
            )
            self.assertEqual(exported_file.returncode, 0, exported_file.stderr)
            self.assertEqual(output_path.read_text(encoding="utf-8"), original["markdowns"]["user"])
            self.assertEqual(draft_path.read_bytes(), source_bytes)

    def test_release_draft_output_initializes_both_audiences(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = temporary_path / "repo"
            repo.mkdir()

            def git(*arguments: str) -> None:
                subprocess.run(["git", *arguments], cwd=repo, check=True, capture_output=True, text=True)

            git("init", "-q")
            git("config", "user.name", "Release 测试")
            git("config", "user.email", "release-draft-edit@example.invalid")
            _write_exact(repo / "README.md", "初始版本\n")
            git("add", "README.md")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0")
            _write_exact(repo / "README.md", "初始版本\n新增功能\n")
            git("commit", "-qam", "feat: 新增功能")
            git("tag", "v2.0")

            draft_path = temporary_path / "release-draft.json"
            result = self._run_cli(
                "release",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--project",
                "测试项目",
                "--date",
                "2026-12-15",
                "--draft-output",
                str(draft_path),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            document = json.loads(draft_path.read_text(encoding="utf-8"))
            self.assertEqual(document["audience"], "user")
            self.assertEqual(document["markdowns"]["user"], document["markdowns"]["developer"])
            self.assertEqual(document["generated_markdowns"]["user"], document["generated_markdowns"]["developer"])
            self.assertEqual(document["markdowns"], document["generated_markdowns"])
            self.assertEqual(document["fields"], {})

    def test_invalid_saved_data_reports_chinese_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            draft_path = Path(temporary_directory) / "invalid.json"
            draft_path.write_text("不是 JSON", encoding="utf-8")
            result = self._run_cli("release-export", str(draft_path))
            self.assertEqual(result.returncode, 2)
            self.assertIn("错误：", result.stderr)


if __name__ == "__main__":
    unittest.main()
