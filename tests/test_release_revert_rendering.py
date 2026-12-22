"""Focused coverage for exact revert annotations in release Markdown."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import subprocess
import tempfile
import unittest

from release_notes_studio.cli import main
from release_notes_studio.core import render_markdown


class ReleaseRevertRenderingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_hash = "a" * 40
        self.revert_hash = "b" * 40
        self.commits = [
            {
                "hash": self.original_hash,
                "short_hash": self.original_hash[:7],
                "commit_url": f"https://example.invalid/commit/{self.original_hash}",
                "subject": "feat: add export",
                "category": "新增功能",
                "revert": {
                    "source_hash": None,
                    "target_hash": None,
                    "status": "not_revert",
                    "target_in_range": None,
                    "can_confirm_bidirectional": False,
                },
            },
            {
                "hash": self.revert_hash,
                "short_hash": self.revert_hash[:7],
                "commit_url": f"https://example.invalid/commit/{self.revert_hash}",
                "subject": 'Revert "feat: add export"',
                "body": f"This reverts commit {self.original_hash}.",
                "category": "修复",
                "revert": {
                    "source_hash": self.revert_hash,
                    "target_hash": self.original_hash,
                    "status": "exact_in_range",
                    "target_in_range": True,
                    "can_confirm_bidirectional": True,
                },
            },
        ]

    def test_exact_in_range_pair_renders_both_linked_references_without_hiding_entries(self) -> None:
        markdown = render_markdown("v2.0", self.commits)

        self.assertIn("- feat: add export", markdown)
        self.assertIn('- Revert "feat: add export"', markdown)
        self.assertIn(
            f"对应原始提交：[{self.original_hash[:7]}](https://example.invalid/commit/{self.original_hash})",
            markdown,
        )
        self.assertIn(
            f"关联的撤销提交：[{self.revert_hash[:7]}](https://example.invalid/commit/{self.revert_hash})",
            markdown,
        )
        self.assertNotIn("最终", markdown)

    def test_non_exact_metadata_does_not_create_revert_annotations(self) -> None:
        for status in ("chain_review", "target_out_of_range", "manual_review"):
            with self.subTest(status=status):
                revert_commit = {
                    **self.commits[1],
                    "revert": {
                        **self.commits[1]["revert"],
                        "status": status,
                        "can_confirm_bidirectional": False,
                    },
                }

                markdown = render_markdown("v2.0", [self.commits[0], revert_commit])

                self.assertNotIn("对应原始提交：", markdown)
                self.assertNotIn("关联的撤销提交：", markdown)
                self.assertIn("- feat: add export", markdown)
                self.assertIn('- Revert "feat: add export"', markdown)

    def test_filtered_target_does_not_leave_a_one_sided_annotation(self) -> None:
        markdown = render_markdown("v2.0", [self.commits[1]])

        self.assertIn('- Revert "feat: add export"', markdown)
        self.assertNotIn("对应原始提交：", markdown)
        self.assertNotIn("关联的撤销提交：", markdown)

    def test_excluded_other_entry_does_not_leave_a_one_sided_annotation(self) -> None:
        original = {**self.commits[0], "category": "其他变更"}

        markdown = render_markdown("v2.0", [original, self.commits[1]], include_other=False)

        self.assertNotIn("- feat: add export", markdown)
        self.assertIn('- Revert "feat: add export"', markdown)
        self.assertNotIn("对应原始提交：", markdown)
        self.assertNotIn("关联的撤销提交：", markdown)


class ReleaseRevertGenerateCliTests(unittest.TestCase):
    @staticmethod
    def _git(repo: Path, *arguments: str) -> str:
        result = subprocess.run(
            ["git", *arguments],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    @classmethod
    def _commit(
        cls, repo: Path, subject: str, body: str = "", *, allow_empty: bool = False
    ) -> str:
        arguments = ["commit", "-qm", subject]
        if allow_empty:
            arguments.insert(1, "--allow-empty")
        if body:
            arguments.extend(("-m", body))
        cls._git(repo, *arguments)
        return cls._git(repo, "rev-parse", "HEAD")

    @staticmethod
    def _run_generate(*arguments: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            return_code = main(["generate", *arguments])
        return return_code, stdout.getvalue(), stderr.getvalue()

    def _create_repo(self, repo: Path) -> dict[str, str]:
        repo.mkdir()
        self._git(repo, "init", "-q")
        self._git(repo, "config", "user.name", "撤销关系测试")
        self._git(repo, "config", "user.email", "revert-rendering@example.invalid")
        self._git(
            repo,
            "remote",
            "add",
            "origin",
            "https://github.com/example/revert-awareness.git",
        )

        (repo / "README.md").write_text("历史内容\n", encoding="utf-8")
        self._git(repo, "add", "README.md")
        legacy_hash = self._commit(repo, "feat: legacy export")
        self._git(repo, "tag", "v0.0")

        (repo / "README.md").write_text("历史内容\n新增导出功能\n", encoding="utf-8")
        self._git(repo, "add", "README.md")
        original_hash = self._commit(repo, "feat: add export")
        exact_revert_hash = self._commit(
            repo,
            'Revert "feat: add export"',
            f"This reverts commit {original_hash}.",
            allow_empty=True,
        )
        ambiguous_revert_hash = self._commit(
            repo,
            "Revert: unclear target",
            "This reverts commit but does not identify a full hash.",
            allow_empty=True,
        )
        self._git(repo, "tag", "v1.0")

        out_of_range_revert_hash = self._commit(
            repo,
            'Revert "feat: legacy export"',
            f"This reverts commit {legacy_hash}.",
            allow_empty=True,
        )
        self._git(repo, "tag", "v2.0")
        return {
            "legacy": legacy_hash,
            "original": original_hash,
            "exact_revert": exact_revert_hash,
            "ambiguous_revert": ambiguous_revert_hash,
            "out_of_range_revert": out_of_range_revert_hash,
        }

    def test_generate_renders_exact_links_and_keeps_ambiguous_reverts_visible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "repo"
            hashes = self._create_repo(repo)

            return_code, output, error = self._run_generate(
                "v0.0", "v1.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("- feat: add export", output)
            self.assertIn("Revert: unclear target", output)
            self.assertIn(
                f"对应原始提交：[{hashes['original'][:7]}]"
                f"(https://github.com/example/revert-awareness/commit/{hashes['original']})",
                output,
            )
            self.assertIn(
                f"关联的撤销提交：[{hashes['exact_revert'][:7]}]"
                f"(https://github.com/example/revert-awareness/commit/{hashes['exact_revert']})",
                output,
            )

    def test_generate_adds_full_hash_review_for_out_of_range_revert(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "repo"
            hashes = self._create_repo(repo)

            return_code, output, error = self._run_generate(
                "v1.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("Revert \"feat: legacy export\"", output)
            self.assertIn("## 撤销提交待人工审阅", output)
            self.assertIn(f"`{hashes['legacy']}` 不在本次发布范围内", output)
            self.assertIn("撤回了较早变更", output)
            self.assertIn(
                f"[{hashes['out_of_range_revert'][:7]}]"
                f"(https://github.com/example/revert-awareness/commit/{hashes['out_of_range_revert']})",
                output,
            )

    def test_generate_does_not_promote_unknown_target_to_out_of_range_review(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "repo"
            self._create_repo(repo)
            unknown_target_hash = "f" * 40
            self._commit(
                repo,
                'Revert "unknown target"',
                f"This reverts commit {unknown_target_hash}.",
                allow_empty=True,
            )
            self._git(repo, "tag", "v3.0")

            return_code, output, error = self._run_generate(
                "v2.0", "v3.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn('Revert "unknown target"', output)
            self.assertNotIn("## 撤销提交待人工审阅", output)


if __name__ == "__main__":
    unittest.main()
