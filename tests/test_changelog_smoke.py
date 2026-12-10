"""CHANGELOG 更新的精简真实 Git 冒烟验证。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from release_notes_studio.changelog import parse_changelog, update_changelog, write_changelog


class ChangelogSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.repo = Path(self.temporary_directory.name)
        self.git("init", "-q")
        self.git("config", "user.name", "测试用户")
        self.git("config", "user.email", "test@example.invalid")
        (self.repo / "CHANGELOG.md").write_text(
            "# 更新日志\n\n## [1.0.0] - 2026-01-01\n\n- 保留的历史版本内容\n",
            encoding="utf-8",
        )
        (self.repo / "app.txt").write_text("初始版本\n", encoding="utf-8")
        self.commit("初始化项目")
        self.git("tag", "v1.0")

        (self.repo / "app.txt").write_text("初始版本\n新增筛选\n", encoding="utf-8")
        self.commit("feat: 新增提交筛选")
        (self.repo / "app.txt").write_text("初始版本\n新增筛选\n修复导出\n", encoding="utf-8")
        self.commit("fix: 修复 Markdown 导出")
        self.git("tag", "v2.0")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return result.stdout.strip()

    def commit(self, subject: str) -> None:
        self.git("add", "CHANGELOG.md", "app.txt")
        self.git("commit", "-q", "-m", subject)

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        project_root = Path(__file__).resolve().parents[1]
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(project_root)
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "changelog",
                "v1.0",
                "v2.0",
                "--repo",
                str(self.repo),
                "--version",
                "2.0.0",
                "--date",
                "2026-12-10",
                "--file",
                "CHANGELOG.md",
                *arguments,
            ],
            cwd=self.repo,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_cli_previews_then_writes_generated_release_and_keeps_history(self) -> None:
        changelog_path = self.repo / "CHANGELOG.md"
        original = changelog_path.read_text(encoding="utf-8")

        preview = self.run_cli()

        self.assertIn("## [2.0.0] - 2026-12-10", preview.stdout)
        self.assertIn("## [1.0.0] - 2026-01-01", preview.stdout)
        self.assertEqual(changelog_path.read_text(encoding="utf-8"), original)

        self.run_cli("--write")

        written = changelog_path.read_text(encoding="utf-8")
        entries = parse_changelog(written)
        self.assertEqual([entry["version"] for entry in entries], ["2.0.0", "1.0.0"])
        self.assertEqual(entries[1]["body"], "- 保留的历史版本内容")
        self.assertEqual(entries[0]["date"], "2026-12-10")
        self.assertIn("- 新增提交筛选", entries[0]["body"])
        self.assertIn("- 本次调整：修复 Markdown 导出", entries[0]["body"])

    def test_version_replacement_updates_ordered_body_and_writes_file(self) -> None:
        original = (
            "# 更新日志\n\n## [2.0.0] - 2026-01-01\n\n- 第一项\n- 第二项\n\n"
            "## [1.0.0] - 2025-01-01\n\n- 历史\n"
        )
        reordered = update_changelog(
            original,
            "2.0.0",
            "2026-12-10",
            "- 第二项\n- 第一项",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "CHANGELOG.md"
            write_changelog(path, reordered)
            written = path.read_text(encoding="utf-8")

        entries = parse_changelog(written)
        self.assertEqual([entry["version"] for entry in entries], ["2.0.0", "1.0.0"])
        self.assertEqual(entries[0]["date"], "2026-12-10")
        self.assertEqual(entries[0]["body"], "- 第二项\n- 第一项")
        self.assertEqual(entries[1]["body"], "- 历史")

        hash_heading = update_changelog(
            "## [abc1234] - 2026-01-01\n\n- 旧说明\n",
            "abc1234",
            "2026-12-10",
            "- 新说明",
        )
        hash_entry = parse_changelog(hash_heading)[0]
        self.assertEqual(hash_entry["version"], "abc1234")
        self.assertEqual(hash_entry["date"], "2026-12-10")
        self.assertEqual(hash_entry["body"], "- 新说明")


if __name__ == "__main__":
    unittest.main()
