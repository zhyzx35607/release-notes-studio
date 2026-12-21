"""通过正式命令行验证离线 HTML 导出及原有 Markdown 行为。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.offline_html import render_offline_html


ROOT = Path(__file__).resolve().parents[1]


class OfflineHtmlCliTest(unittest.TestCase):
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

    def _write_saved_draft(self, path: Path) -> dict[str, object]:
        document: dict[str, object] = {
            "schema_version": 1,
            "from_ref": "v1.0",
            "to_ref": "v2.0",
            "audience": "developer",
            "markdowns": {
                "user": "# 人工用户版\r\n\r\n- 第二项 **先发布**\r\n- 第一项\r\n\r\n",
                "developer": "# 人工开发者版\r\n\r\n## 升级步骤\r\n\r\n保留 `配置项` 和空格  \r\n\r\n",
            },
            "generated_markdowns": {
                "user": "# 未编辑的用户版基线\n",
                "developer": "# 未编辑的开发者版基线\n",
            },
            "fields": {"title": "人工发布说明 <离线分享>"},
        }
        path.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return document

    def _create_repository(self, parent: Path) -> tuple[Path, str]:
        repo = parent / "repo"
        repo.mkdir()

        def git(*arguments: str) -> str:
            result = subprocess.run(
                ["git", *arguments],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            )
            return result.stdout.strip()

        git("init", "-q")
        git("config", "user.name", "离线导出测试")
        git("config", "user.email", "offline-export@example.invalid")
        source = repo / "README.md"
        source.write_text("初始版本\n", encoding="utf-8")
        git("add", "README.md")
        git("commit", "-qm", "建立初始版本")
        git("tag", "v1.0")
        source.write_text("初始版本\n新增离线分享\n", encoding="utf-8")
        git("commit", "-qam", "feat: 新增离线分享")
        feature_hash = git("rev-parse", "HEAD")
        source.write_text("初始版本\n新增离线分享\n修复中文显示\n", encoding="utf-8")
        git("commit", "-qam", "fix: 修复中文显示")
        git("tag", "v2.0")
        return repo, feature_hash

    def test_saved_markdown_default_and_explicit_format_preserve_exact_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            draft_path = directory / "已编辑草稿.json"
            document = self._write_saved_draft(draft_path)
            source_bytes = draft_path.read_bytes()
            expected = document["markdowns"]["developer"].encode("utf-8")

            for format_arguments in ((), ("--format", "markdown")):
                with self.subTest(format_arguments=format_arguments):
                    result = self._run_cli(
                        "release-export", str(draft_path), *format_arguments, cwd=directory
                    )
                    self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
                    self.assertEqual(result.stdout, expected)
                    self.assertEqual(result.stderr, b"")

            output_path = directory / "发布说明.md"
            result = self._run_cli(
                "release-export", str(draft_path), "-o", str(output_path), cwd=directory
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
            self.assertEqual(output_path.read_bytes(), expected)
            self.assertEqual(draft_path.read_bytes(), source_bytes)

    def test_saved_html_uses_edited_audience_markdown_without_a_git_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            draft_path = directory / "已编辑草稿.json"
            document = self._write_saved_draft(draft_path)
            source_bytes = draft_path.read_bytes()

            for audience, audience_arguments in (
                ("developer", ()),
                ("user", ("--audience", "user")),
            ):
                with self.subTest(audience=audience):
                    expected = render_offline_html(
                        document["markdowns"][audience], title=document["fields"]["title"]
                    ).encode("utf-8")
                    arguments = (
                        "release-export", str(draft_path), "--format", "html", *audience_arguments
                    )
                    result = self._run_cli(*arguments, cwd=directory)
                    self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
                    self.assertEqual(result.stdout, expected)
                    self.assertEqual(result.stderr, b"")

                    output_path = directory / f"{audience}.html"
                    saved = self._run_cli(*arguments, "-o", str(output_path), cwd=directory)
                    self.assertEqual(saved.returncode, 0, saved.stderr.decode("utf-8"))
                    self.assertIn("Release 草稿已导出", saved.stdout.decode("utf-8"))
                    self.assertEqual(output_path.read_bytes(), expected)
                    self.assertEqual(draft_path.read_bytes(), source_bytes)

    def test_saved_html_accepts_drafts_without_optional_title_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            draft_path = directory / "无标题字段草稿.json"
            document = self._write_saved_draft(draft_path)
            document.pop("fields")
            draft_path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

            result = self._run_cli("release-export", str(draft_path), "--format", "html")

            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
            self.assertEqual(
                result.stdout,
                render_offline_html(document["markdowns"]["developer"]).encode("utf-8"),
            )

    def test_saved_html_rejects_empty_markdown_without_overwriting_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            draft_path = directory / "空正文草稿.json"
            document = self._write_saved_draft(draft_path)
            output_path = directory / "已有发布说明.html"
            original_output = "人工保留的内容\r\n".encode("utf-8")
            output_path.write_bytes(original_output)

            for markdown in ("", " \t\r\n"):
                with self.subTest(markdown=markdown):
                    document["markdowns"]["developer"] = markdown
                    draft_path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

                    result = self._run_cli(
                        "release-export", str(draft_path), "--format", "html", "-o",
                        str(output_path),
                    )

                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, b"")
                    self.assertIn("正文不能为空", result.stderr.decode("utf-8"))
                    self.assertEqual(output_path.read_bytes(), original_output)

    def test_real_git_range_exports_the_same_markdown_through_shared_html_renderer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            repo, feature_hash = self._create_repository(directory)
            title = "真实范围离线发布说明"

            for command in ("generate", "draft-range", "tag-range"):
                with self.subTest(command=command):
                    arguments = (
                        command, "v1.0", "v2.0", "--repo", str(repo), "--title", title
                    )
                    markdown_result = self._run_cli(*arguments)
                    self.assertEqual(
                        markdown_result.returncode, 0, markdown_result.stderr.decode("utf-8")
                    )
                    markdown = markdown_result.stdout.decode("utf-8")
                    self.assertIn("新增离线分享", markdown)
                    self.assertIn("修复中文显示", markdown)
                    self.assertIn(feature_hash[:7], markdown)
                    expected = render_offline_html(markdown, title=title).encode("utf-8")

                    html_result = self._run_cli(*arguments, "--format", "html")
                    self.assertEqual(html_result.returncode, 0, html_result.stderr.decode("utf-8"))
                    self.assertEqual(html_result.stdout, expected)
                    self.assertEqual(html_result.stderr, b"")

                    output_path = directory / f"{command}.html"
                    saved = self._run_cli(
                        *arguments, "--format", "html", "--output-file", str(output_path)
                    )
                    self.assertEqual(saved.returncode, 0, saved.stderr.decode("utf-8"))
                    self.assertIn("已导出", saved.stdout.decode("utf-8"))
                    self.assertEqual(output_path.read_bytes(), expected)

    def test_html_draft_range_preserves_existing_output_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            repo, unused_hash = self._create_repository(directory)
            output_path = directory / "人工稿.html"
            original = "人工修改的现有内容\r\n".encode("utf-8")
            output_path.write_bytes(original)

            result = self._run_cli(
                "draft-range", "v1.0", "v2.0", "--repo", str(repo),
                "--format", "html", "-o", str(output_path),
            )

            self.assertEqual(result.returncode, 2)
            self.assertIn("草稿文件已存在，未覆盖原内容", result.stderr.decode("utf-8"))
            self.assertEqual(output_path.read_bytes(), original)

    def test_empty_html_draft_range_keeps_existing_no_output_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            repo, unused_hash = self._create_repository(directory)
            output_path = directory / "空范围.html"

            result = self._run_cli(
                "draft-range", "v1.0", "v1.0", "--repo", str(repo),
                "--format", "html", "-o", str(output_path),
            )

            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
            self.assertEqual(result.stdout, b"")
            self.assertIn("没有提交，未生成草稿", result.stderr.decode("utf-8"))
            self.assertFalse(output_path.exists())

    def test_unmatched_preview_keeps_json_and_rejects_html_format(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            repo, unused_hash = self._create_repository(directory)
            draft_path = directory / "范围草稿.md"
            generated = self._run_cli("draft-range", "v1.0", "v2.0", "--repo", str(repo))
            self.assertEqual(generated.returncode, 0, generated.stderr.decode("utf-8"))
            draft_path.write_bytes(generated.stdout)
            arguments = (
                "draft-range", "v1.0", "v2.0", "--repo", str(repo),
                "--preview-unmatched", "--draft-file", str(draft_path),
            )

            preview = self._run_cli(*arguments)
            self.assertEqual(preview.returncode, 0, preview.stderr.decode("utf-8"))
            self.assertEqual(json.loads(preview.stdout), {"unmatched_commits": []})

            rejected = self._run_cli(*arguments, "--format", "html")
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("只读未匹配提交预览不能", rejected.stderr.decode("utf-8"))

    def test_html_output_write_failure_reports_chinese_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            draft_path = directory / "草稿.json"
            self._write_saved_draft(draft_path)

            result = self._run_cli(
                "release-export", str(draft_path), "--format", "html", "-o", str(directory)
            )

            self.assertEqual(result.returncode, 2)
            self.assertIn("错误：", result.stderr.decode("utf-8"))
            self.assertEqual(result.stdout, b"")

    def test_format_help_and_invalid_values_are_chinese(self) -> None:
        for command, required_arguments in (
            ("generate", ("v1.0", "v2.0")),
            ("draft-range", ("v1.0", "v2.0")),
            ("release-export", ("草稿.json",)),
        ):
            with self.subTest(command=command):
                help_result = self._run_cli(command, "--help")
                self.assertEqual(help_result.returncode, 0)
                self.assertIn("--format {markdown,html}", help_result.stdout.decode("utf-8"))
                self.assertIn("离线单文件 HTML", help_result.stdout.decode("utf-8"))

                invalid = self._run_cli(command, *required_arguments, "--format", "pdf")
                self.assertEqual(invalid.returncode, 2)
                self.assertIn("无效选项：", invalid.stderr.decode("utf-8"))
                self.assertNotIn("invalid choice", invalid.stderr.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
