"""CLI integration tests for read-only commit-range previews."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseCommitReviewCliTest(unittest.TestCase):
    def create_repository(self, directory: Path) -> tuple[Path, dict[str, str]]:
        repo = directory / "repository"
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

        def commit(filename: str, subject: str) -> str:
            (repo / filename).write_text(subject + "\n", encoding="utf-8")
            git("add", filename)
            git("commit", "-qm", subject)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        git("config", "user.name", "发布条目审阅测试")
        git("config", "user.email", "release-commit-review@example.invalid")
        commit("README.md", "初始化项目")
        git("tag", "v1.0")
        from_hash = git("rev-parse", "v1.0^{commit}")
        subject_covered_hash = commit("subject.md", "feat: exact subject coverage")
        hash_covered_hash = commit("hash.md", "fix: exact hash coverage")
        unmatched_hash = commit("unmatched.md", "docs: still unmatched commit")
        git("tag", "v2.0")
        to_hash = git("rev-parse", "v2.0^{commit}")

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            value for value in (str(ROOT), environment.get("PYTHONPATH", "")) if value
        )
        return repo, {
            "from_hash": from_hash,
            "to_hash": to_hash,
            "subject_covered_hash": subject_covered_hash,
            "hash_covered_hash": hash_covered_hash,
            "unmatched_hash": unmatched_hash,
            "environment": environment,
        }

    def run_cli(
        self,
        repo: Path,
        environment: dict[str, str],
        *arguments: str,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                *arguments,
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )

    def test_preview_reports_only_unmatched_commits_and_preserves_draft(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo, commits = self.create_repository(temp_path)
            draft_file = temp_path / "release.md"
            draft_file.write_text(
                "# Release\n\n"
                "## Changes\n\n"
                "- feat: exact subject coverage\n"
                f"- Confirmed source `{commits['hash_covered_hash']}`\n"
                "- still unmatched\n",
                encoding="utf-8",
            )
            original_draft = draft_file.read_bytes()

            result = self.run_cli(
                repo,
                commits["environment"],
                "--preview-unmatched",
                "--draft-file",
                str(draft_file),
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(
                payload,
                {
                    "unmatched_commits": [
                        {
                            "hash": commits["unmatched_hash"],
                            "short_hash": commits["unmatched_hash"][:7],
                            "subject": "docs: still unmatched commit",
                        }
                    ]
                },
            )
            self.assertEqual(draft_file.read_bytes(), original_draft)

    def test_preview_reports_resolved_range_and_full_commit_metadata(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo, commits = self.create_repository(temp_path)

            result = self.run_cli(repo, commits["environment"], "--preview")

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["from_ref"], "v1.0")
            self.assertEqual(payload["from_hash"], commits["from_hash"])
            self.assertEqual(payload["to_ref"], "v2.0")
            self.assertEqual(payload["to_hash"], commits["to_hash"])
            self.assertEqual(
                [commit["hash"] for commit in payload["commits"]],
                [
                    commits["subject_covered_hash"],
                    commits["hash_covered_hash"],
                    commits["unmatched_hash"],
                ],
            )
            self.assertTrue(all(len(commit["hash"]) == 40 for commit in payload["commits"]))
            self.assertTrue(all(commit["is_merge"] is False for commit in payload["commits"]))
            self.assertEqual(
                payload["commits"][0]["subject"],
                "feat: exact subject coverage",
            )

    def test_preview_requires_draft_file_and_draft_file_requires_preview(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo, commits = self.create_repository(temp_path)
            draft_file = temp_path / "release.md"
            draft_file.write_text("# Existing draft\n", encoding="utf-8")

            missing_file = self.run_cli(
                repo,
                commits["environment"],
                "--preview-unmatched",
            )
            self.assertEqual(missing_file.returncode, 2)
            self.assertIn("必须提供 --draft-file", missing_file.stderr)

            unexpected_file = self.run_cli(
                repo,
                commits["environment"],
                "--draft-file",
                str(draft_file),
            )
            self.assertEqual(unexpected_file.returncode, 2)
            self.assertIn("只能与 --preview-unmatched 一起使用", unexpected_file.stderr)

            conflicting_previews = self.run_cli(
                repo,
                commits["environment"],
                "--preview",
                "--preview-unmatched",
                "--draft-file",
                str(draft_file),
            )
            self.assertEqual(conflicting_previews.returncode, 2)
            self.assertIn("不能同时使用", conflicting_previews.stderr)

    def test_preview_rejects_draft_generation_options(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo, commits = self.create_repository(temp_path)
            conflicting_options = (
                ("--title", "ignored title"),
                ("--rules", str(temp_path / "missing-rules.json")),
                ("--entry", f"{commits['unmatched_hash']}=edited"),
                ("--category", f"{commits['unmatched_hash']}=分类"),
                ("--hide", commits["unmatched_hash"]),
                ("--merge-duplicates",),
                ("--output", str(temp_path / "generated.md")),
            )

            for option in conflicting_options:
                with self.subTest(option=option):
                    result = self.run_cli(
                        repo,
                        commits["environment"],
                        "--preview",
                        *option,
                    )

                    self.assertEqual(result.returncode, 2)
                    self.assertIn("只读范围预览不能与草稿生成或编辑选项一起使用", result.stderr)


if __name__ == "__main__":
    unittest.main()
