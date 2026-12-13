"""Incremental commit-range draft core tests against temporary Git repositories."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

from release_notes_studio.commit_range_draft import read_new_commits, resolve_commit_hash


class CommitRangeDraftCoreTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.repo = Path(self.temporary_directory.name) / "repository"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "测试发布者")
        self.git("config", "user.email", "draft-range@example.invalid")

    def tearDown(self):
        self.temporary_directory.cleanup()

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def commit(self, message: str) -> str:
        (self.repo / "README.md").write_text(message + "\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_reads_and_normalizes_commits_after_exact_hash_anchor(self):
        anchor_hash = self.commit("初始化项目")
        first_hash = self.commit("feat: 增加新功能")
        second_hash = self.commit("docs: 更新使用说明")

        result = read_new_commits(self.repo, anchor_hash)

        self.assertEqual(result["anchor_hash"], anchor_hash)
        self.assertEqual(result["head_hash"], second_hash)
        self.assertEqual([entry["hash"] for entry in result["entries"]], [first_hash, second_hash])
        self.assertEqual(result["entries"][0]["title"], "增加新功能")
        self.assertEqual(result["entries"][0]["category"], "新增功能")
        self.assertEqual(result["entries"][1]["title"], "更新使用说明")
        self.assertTrue(result["entries"][1]["hidden"])
        self.assertEqual(resolve_commit_hash(self.repo, "HEAD"), second_hash)

    def test_same_head_returns_no_new_entries(self):
        head_hash = self.commit("fix: 修正已有问题")

        result = read_new_commits(self.repo, head_hash)

        self.assertEqual(result, {"anchor_hash": head_hash, "head_hash": head_hash, "entries": []})

    def test_missing_or_diverged_anchor_requires_range_reselection(self):
        base_hash = self.commit("初始化项目")
        diverged_anchor = self.commit("feat: 新增但后来移除")
        self.git("reset", "--hard", base_hash)

        for anchor_hash in (diverged_anchor, "f" * 40):
            with self.subTest(anchor_hash=anchor_hash):
                with self.assertRaisesRegex(ValueError, "请重新选择版本范围"):
                    read_new_commits(self.repo, anchor_hash)


if __name__ == "__main__":
    unittest.main()
