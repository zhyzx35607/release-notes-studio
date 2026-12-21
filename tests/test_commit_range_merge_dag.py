"""End-to-end coverage for release-note ranges containing a merge commit."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.commit_range_draft import read_draft
from release_notes_studio.core import collect_commits


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"
MERGE_BODY = "来源：feature/report 分支\n此合并提交包含报表导出和中文标题修复。"


class CommitRangeMergeDagTest(unittest.TestCase):
    def _run(self, command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def _git(self, repo: Path, *arguments: str) -> str:
        return self._run(["git", *arguments], repo).stdout.strip()

    def _commit(
        self,
        repo: Path,
        filename: str,
        content: str,
        subject: str,
        body: str = "",
    ) -> str:
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        self._git(repo, "add", "--", filename)
        command = ["commit", "-q", "-m", subject]
        if body:
            command.extend(("-m", body))
        self._git(repo, *command)
        return self._git(repo, "rev-parse", "HEAD")

    def _create_repository(self, repo: Path) -> dict[str, str]:
        self._git(repo, "init", "-q")
        self._git(repo, "branch", "-M", "main")
        self._git(repo, "config", "user.name", "Merge Range Test")
        self._git(repo, "config", "user.email", "merge-range-test@example.invalid")
        self._git(repo, "config", "commit.gpgsign", "false")
        self._git(repo, "config", "tag.gpgsign", "false")

        hashes = {
            "start": self._commit(
                repo,
                "README.md",
                "Merge range example.\n",
                "Initialize merge history example",
            )
        }
        self._git(repo, "tag", FROM_REF)

        hashes["main"] = self._commit(
            repo,
            "src/preview.py",
            "def preview_range():\n    return []\n",
            "feat: add range preview",
        )
        self._git(repo, "switch", "-q", "-c", "feature/report")
        hashes["feature"] = self._commit(
            repo,
            "src/report.py",
            "def export_report():\n    return \"report.md\"\n",
            "feat: add report export",
        )
        hashes["feature_fix"] = self._commit(
            repo,
            "src/report.py",
            "def normalize_title(title):\n    return title.strip()\n",
            "fix: normalize report title",
        )

        self._git(repo, "switch", "-q", "main")
        hashes["main_fix"] = self._commit(
            repo,
            "src/compatibility.py",
            "COMPATIBLE = True\n",
            "fix: preserve main compatibility",
        )
        self._git(
            repo,
            "merge",
            "--no-ff",
            "-m",
            "feat: merge parallel report work",
            "-m",
            MERGE_BODY,
            "feature/report",
        )
        hashes["merge"] = self._git(repo, "rev-parse", "HEAD")
        self._git(repo, "tag", TO_REF)

        hashes["outside"] = self._commit(
            repo,
            "src/next.py",
            'NEXT_VERSION = "v1.2.0"\n',
            "feat: out-of-range v1.2 update",
        )
        self._git(repo, "tag", "v1.2.0")
        return hashes

    def _cli_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            (str(ROOT), environment.get("PYTHONPATH", ""))
        ).rstrip(os.pathsep)
        return environment

    def test_api_preview_and_markdown_cover_the_merge_range_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = temporary_path / "repo"
            repo.mkdir()
            hashes = self._create_repository(repo)
            expected_hashes = {
                hashes["main"],
                hashes["feature"],
                hashes["feature_fix"],
                hashes["main_fix"],
                hashes["merge"],
            }
            git_range_hashes = set(
                self._git(repo, "rev-list", "--reverse", f"{FROM_REF}..{TO_REF}").splitlines()
            )
            self.assertEqual(git_range_hashes, expected_hashes)

            commits = collect_commits(repo, FROM_REF, TO_REF)
            commit_hashes = [commit["hash"] for commit in commits]
            self.assertEqual(len(commit_hashes), len(set(commit_hashes)))
            self.assertEqual(set(commit_hashes), git_range_hashes)
            merge_commits = [commit for commit in commits if commit["hash"] == hashes["merge"]]
            self.assertEqual(len(merge_commits), 1)
            self.assertTrue(merge_commits[0]["is_merge"])
            self.assertEqual(merge_commits[0]["body"], MERGE_BODY)

            draft = read_draft(repo, FROM_REF, TO_REF)
            draft_hashes = [entry["hash"] for entry in draft["entries"]]
            self.assertEqual(len(draft_hashes), len(set(draft_hashes)))
            self.assertEqual(set(draft_hashes), git_range_hashes)

            preview = self._run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    FROM_REF,
                    TO_REF,
                    "--repo",
                    str(repo),
                    "--preview",
                ],
                ROOT,
            )
            preview_data = json.loads(preview.stdout)
            preview_hashes = [entry["hash"] for entry in preview_data["commits"]]
            self.assertEqual(preview_data["from_hash"], hashes["start"])
            self.assertEqual(preview_data["to_hash"], hashes["merge"])
            self.assertEqual(len(preview_hashes), len(set(preview_hashes)))
            self.assertEqual(set(preview_hashes), git_range_hashes)
            self.assertNotIn(hashes["outside"], preview_hashes)
            preview_merge = next(
                entry for entry in preview_data["commits"] if entry["hash"] == hashes["merge"]
            )
            self.assertIs(preview_merge["is_merge"], True)
            self.assertEqual(preview_merge["body"], MERGE_BODY)

            markdown_path = temporary_path / "release-notes.md"
            self._run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    FROM_REF,
                    TO_REF,
                    "--repo",
                    str(repo),
                    "--output",
                    str(markdown_path),
                ],
                ROOT,
            )
            markdown = markdown_path.read_text(encoding="utf-8")
            for commit_hash in git_range_hashes:
                self.assertEqual(markdown.count(commit_hash), 1)
            self.assertNotIn(hashes["start"], markdown)
            self.assertNotIn(hashes["outside"], markdown)
            self.assertIn("merge parallel report work", markdown)


if __name__ == "__main__":
    unittest.main()
