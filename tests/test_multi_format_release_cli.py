"""Integration tests for exporting a release range in two formats."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from release_notes_studio.cli import main


REMOTE_URL = "https://github.com/multi-format-tests/release-notes"


class MultiFormatReleaseCliTest(unittest.TestCase):
    def _create_repository(self, parent: Path) -> tuple[Path, dict[str, str]]:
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

        def commit(path: str, content: str, subject: str) -> str:
            destination = repo / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
            git("add", "--", path)
            git("commit", "-qm", subject)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        git("config", "user.name", "Multi-format CLI test")
        git("config", "user.email", "multi-format@example.invalid")
        git("remote", "add", "origin", "git@github.com:multi-format-tests/release-notes.git")
        commit("README.md", "baseline\n", "排除基线提交")
        git("tag", "v1.0")
        commits = {
            "feature": commit(
                "src/export.py",
                "def export_release():\n    return True\n",
                "新增多格式发布说明导出",
            ),
            "fix": commit(
                "src/links.py",
                "def source_link():\n    return True\n",
                "修复提交来源链接保留",
            ),
        }
        git("tag", "v2.0")
        return repo, commits

    @staticmethod
    def _run_multi_format(*arguments: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            return_code = main(["multi-format", *arguments])
        return return_code, stdout.getvalue(), stderr.getvalue()

    def test_exports_same_range_entries_and_source_links_in_both_formats(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo, commits = self._create_repository(temporary_path)
            markdown_path = temporary_path / "release-notes.md"

            return_code, summary, error = self._run_multi_format(
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--markdown-output",
                str(markdown_path),
            )

            self.assertEqual(return_code, 0, error)
            self.assertIn("发布说明已导出", error)
            markdown = markdown_path.read_text(encoding="utf-8")
            expected_hashes = set(commits.values())

            for commit_hash in expected_hashes:
                expected_link = f"[{commit_hash[:7]}]({REMOTE_URL}/commit/{commit_hash})"
                with self.subTest(commit=commit_hash):
                    self.assertIn(expected_link, summary)
                    self.assertIn(expected_link, markdown)

            summary_links = set(re.findall(r"/commit/([0-9a-f]{40})", summary))
            markdown_links = set(re.findall(r"/commit/([0-9a-f]{40})", markdown))
            self.assertEqual(summary_links, expected_hashes)
            self.assertEqual(markdown_links, expected_hashes)
            self.assertNotIn("排除基线提交", summary)
            self.assertNotIn("排除基线提交", markdown)

    def test_invalid_range_does_not_create_either_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo, _ = self._create_repository(temporary_path)
            markdown_path = temporary_path / "release-notes.md"

            return_code, output, error = self._run_multi_format(
                "v1.0",
                "missing-ref",
                "--repo",
                str(repo),
                "--markdown-output",
                str(markdown_path),
            )

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("无法在仓库中解析版本", error)
            self.assertFalse(markdown_path.exists())


if __name__ == "__main__":
    unittest.main()
