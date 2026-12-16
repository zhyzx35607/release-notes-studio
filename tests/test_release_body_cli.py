"""Verify GitHub Release body selection and byte-preserving CLI output."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.release_draft import load_release_body


ROOT = Path(__file__).resolve().parents[1]


class ReleaseBodyCliTest(unittest.TestCase):
    def _run_cli(
        self,
        *arguments: str,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        return subprocess.run(
            [sys.executable, "-m", "release_notes_studio", *arguments],
            cwd=cwd or ROOT,
            env=environment,
            capture_output=True,
        )

    @staticmethod
    def _write_saved_draft(
        path: Path,
        *,
        to_ref: str,
        audience: str,
        user_markdown: str,
        developer_markdown: str,
        title: str,
    ) -> dict[str, object]:
        document: dict[str, object] = {
            "schema_version": 1,
            "from_ref": "v1.0.0",
            "to_ref": to_ref,
            "audience": audience,
            "markdowns": {
                "user": user_markdown,
                "developer": developer_markdown,
            },
            "generated_markdowns": {
                "user": "# 用户版基线\n",
                "developer": "# 开发者版基线\n",
            },
            "fields": {"title": title},
        }
        path.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return document

    def test_saved_json_api_returns_tag_title_and_selected_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            draft_path = Path(temporary_directory) / "release.json"
            user_markdown = "# 用户版\r\n\r\n功能说明  \r\n"
            developer_markdown = "# 开发者版\r\n\r\nAPI 和迁移步骤\r\n"
            self._write_saved_draft(
                draft_path,
                to_ref="v2.0.0-rc.2",
                audience="developer",
                user_markdown=user_markdown,
                developer_markdown=developer_markdown,
                title="示例 2.0 候选版",
            )

            selected = load_release_body(draft_path, "2.0.0-rc.2")
            overridden = load_release_body(draft_path, "v2.0.0-rc.2", audience="user")

            self.assertEqual(selected["tag"], "v2.0.0-rc.2")
            self.assertEqual(selected["title"], "示例 2.0 候选版")
            self.assertEqual(selected["body"], developer_markdown)
            self.assertEqual(overridden["body"], user_markdown)

    def test_directory_selects_prerelease_json_and_exports_exact_body(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory) / "草稿"
            directory.mkdir()
            first_markdown = "# 1.8.0\n\n旧版本正文\n"
            self._write_saved_draft(
                directory / "release-1.json",
                to_ref="v1.8.0",
                audience="user",
                user_markdown=first_markdown,
                developer_markdown="# 开发者旧版\n",
                title="旧版本",
            )
            user_markdown = "# 候选版用户说明\r\n\r\n- 保存人工调整顺序  \r\n\r\n尾部空行\r\n\r\n"
            developer_markdown = "# 候选版维护者说明\r\n\r\n内部细节\r\n"
            selected_path = directory / "release-2.json"
            self._write_saved_draft(
                selected_path,
                to_ref="v2.0.0-rc.2",
                audience="user",
                user_markdown=user_markdown,
                developer_markdown=developer_markdown,
                title="示例 2.0 候选版",
            )
            source_bytes = selected_path.read_bytes()

            result = self._run_cli(
                "release-body",
                "2.0.0-rc.2",
                "--draft-source",
                str(directory),
                cwd=Path(temporary_directory),
            )

            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
            self.assertEqual(result.stdout, user_markdown.encode("utf-8"))
            self.assertEqual(result.stderr.decode("utf-8"), "版本标签：v2.0.0-rc.2\n")
            self.assertEqual(selected_path.read_bytes(), source_bytes)

            output_path = Path(temporary_directory) / "release-body.md"
            exported = self._run_cli(
                "release-body",
                "v2.0.0-rc.2",
                "--draft-source",
                str(directory),
                "--audience",
                "developer",
                "-o",
                str(output_path),
                cwd=Path(temporary_directory),
            )

            self.assertEqual(exported.returncode, 0, exported.stderr.decode("utf-8"))
            self.assertEqual(exported.stdout, b"")
            self.assertEqual(exported.stderr.decode("utf-8"), "版本标签：v2.0.0-rc.2\n")
            self.assertEqual(output_path.read_bytes(), developer_markdown.encode("utf-8"))
            self.assertEqual(selected_path.read_bytes(), source_bytes)

            output_inside_source = directory / "exported.md"
            rejected_export = self._run_cli(
                "release-body",
                "2.0.0-rc.2",
                "--draft-source",
                str(directory),
                "-o",
                str(output_inside_source),
                cwd=Path(temporary_directory),
            )

            self.assertEqual(rejected_export.returncode, 2)
            self.assertEqual(rejected_export.stdout, b"")
            self.assertIn("不能位于 Release 草稿目录中", rejected_export.stderr.decode("utf-8"))
            self.assertFalse(output_inside_source.exists())
            self.assertEqual(selected_path.read_bytes(), source_bytes)

    def test_single_markdown_file_exports_original_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            draft_path = Path(temporary_directory) / "v3.4.5.md"
            markdown = "# 示例 v3.4.5 发布说明\r\n\r\n正文  \t\r\n\r\n"
            with draft_path.open("w", encoding="utf-8", newline="") as stream:
                stream.write(markdown)

            result = self._run_cli(
                "release-body",
                "3.4.5",
                "--draft-source",
                str(draft_path),
                cwd=Path(temporary_directory),
            )

            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
            self.assertEqual(result.stdout, markdown.encode("utf-8"))
            self.assertIn("版本标签：v3.4.5\n", result.stderr.decode("utf-8"))

    def test_missing_version_and_source_overwrite_fail_without_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            draft_path = Path(temporary_directory) / "release.json"
            self._write_saved_draft(
                draft_path,
                to_ref="v1.2.3",
                audience="user",
                user_markdown="# 用户版\n",
                developer_markdown="# 开发者版\n",
                title="示例版本",
            )
            source_bytes = draft_path.read_bytes()

            missing = self._run_cli(
                "release-body",
                "9.9.9",
                "--draft-source",
                str(draft_path),
                cwd=Path(temporary_directory),
            )

            self.assertEqual(missing.returncode, 2)
            self.assertEqual(missing.stdout, b"")
            self.assertIn("未找到版本", missing.stderr.decode("utf-8"))

            overwrite = self._run_cli(
                "release-body",
                "1.2.3",
                "--draft-source",
                str(draft_path),
                "-o",
                str(draft_path),
                cwd=Path(temporary_directory),
            )

            self.assertEqual(overwrite.returncode, 2)
            self.assertEqual(overwrite.stdout, b"")
            self.assertIn("不能覆盖", overwrite.stderr.decode("utf-8"))
            self.assertEqual(draft_path.read_bytes(), source_bytes)


if __name__ == "__main__":
    unittest.main()
