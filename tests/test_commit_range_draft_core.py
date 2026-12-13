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

    def commit(self, message: str, body: str = "") -> str:
        (self.repo / "README.md").write_text(message + "\n", encoding="utf-8")
        self.git("add", "README.md")
        command = ["commit", "-q", "-m", message]
        if body:
            command.extend(("-m", body))
        self.git(*command)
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

    def test_exact_revert_relationship_is_exposed_without_hiding_either_entry(self):
        anchor_hash = self.commit("初始化项目")
        target_hash = self.commit("feat: 增加可撤销功能")
        revert_hash = self.commit(
            'Revert "feat: 增加可撤销功能"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)

        self.assertEqual([entry["hash"] for entry in result["entries"]], [target_hash, revert_hash])
        self.assertFalse(result["entries"][0]["hidden"])
        self.assertFalse(result["entries"][1]["hidden"])
        self.assertEqual(
            result["entries"][0]["revert"],
            {
                "source_hash": None,
                "target_hash": None,
                "status": "not_revert",
                "target_in_range": None,
                "can_confirm_bidirectional": False,
            },
        )
        self.assertEqual(
            result["entries"][1]["revert"],
            {
                "source_hash": revert_hash,
                "target_hash": target_hash,
                "status": "exact_in_range",
                "target_in_range": True,
                "can_confirm_bidirectional": True,
            },
        )

    def test_revert_target_outside_range_is_not_confirmable(self):
        target_hash = self.commit("feat: 范围外的提交")
        anchor_hash = self.commit("设置范围起点")
        revert_hash = self.commit(
            'Revert "feat: 范围外的提交"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], revert_hash)
        self.assertEqual(revert["source_hash"], revert_hash)
        self.assertEqual(revert["target_hash"], target_hash)
        self.assertEqual(revert["status"], "target_out_of_range")
        self.assertFalse(revert["target_in_range"])
        self.assertFalse(revert["can_confirm_bidirectional"])

    def test_revert_target_in_existing_draft_before_anchor_is_in_range(self):
        initial_anchor = self.commit("初始化项目")
        target_hash = self.commit("feat: 已在草稿中的提交")
        known_entries = read_new_commits(self.repo, initial_anchor)["entries"]
        anchor_hash = self.commit("推进只读锚点")
        revert_hash = self.commit(
            'Revert "feat: 已在草稿中的提交"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash, known_entries=known_entries)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], revert_hash)
        self.assertEqual(revert["target_hash"], target_hash)
        self.assertEqual(revert["status"], "exact_in_range")
        self.assertTrue(revert["target_in_range"])
        self.assertTrue(revert["can_confirm_bidirectional"])

    def test_revert_chain_requires_manual_review_for_each_revert(self):
        anchor_hash = self.commit("初始化项目")
        target_hash = self.commit("feat: 链式撤销目标")
        first_revert_hash = self.commit(
            'Revert "feat: 链式撤销目标"',
            f"This reverts commit {target_hash}.",
        )
        second_revert_hash = self.commit(
            'Revert "Revert feat: 链式撤销目标"',
            f"This reverts commit {first_revert_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)
        entries = {entry["hash"]: entry for entry in result["entries"]}

        for source_hash in (first_revert_hash, second_revert_hash):
            with self.subTest(source_hash=source_hash):
                self.assertEqual(entries[source_hash]["revert"]["status"], "chain_review")
                self.assertFalse(entries[source_hash]["revert"]["can_confirm_bidirectional"])
        self.assertEqual(len(result["entries"]), 3)

    def test_revert_of_existing_draft_revert_requires_chain_review(self):
        initial_anchor = self.commit("初始化项目")
        target_hash = self.commit("feat: 跨锚点撤销链目标")
        first_revert_hash = self.commit(
            'Revert "feat: 跨锚点撤销链目标"',
            f"This reverts commit {target_hash}.",
        )
        known_entries = read_new_commits(self.repo, initial_anchor)["entries"]
        anchor_hash = self.commit("推进只读锚点")
        second_revert_hash = self.commit(
            'Revert "Revert feat: 跨锚点撤销链目标"',
            f"This reverts commit {first_revert_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash, known_entries=known_entries)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], second_revert_hash)
        self.assertEqual(revert["target_hash"], first_revert_hash)
        self.assertEqual(revert["status"], "chain_review")
        self.assertTrue(revert["target_in_range"])
        self.assertFalse(revert["can_confirm_bidirectional"])

    def test_revert_subject_without_one_full_hash_target_requires_manual_review(self):
        anchor_hash = self.commit("初始化项目")
        target_hash = self.commit("feat: 原始变更")
        short_hash_revert = self.commit(
            'Revert "feat: 原始变更"',
            f"This reverts commit {target_hash[:12]}.",
        )
        missing_target_revert = self.commit('Revert "feat: 原始变更" (missing target)')
        ambiguous_revert = self.commit(
            'Revert "存在多个撤销目标"',
            f"This reverts commit {target_hash}.\nThis reverts commit {anchor_hash}.",
        )
        malformed_body_revert = self.commit(
            "chore: 不完整的撤销元数据",
            f"This reverts commit {target_hash[:12]}",
        )

        result = read_new_commits(self.repo, anchor_hash)
        entries = {entry["hash"]: entry for entry in result["entries"]}

        for source_hash in (
            short_hash_revert,
            missing_target_revert,
            ambiguous_revert,
            malformed_body_revert,
        ):
            with self.subTest(source_hash=source_hash):
                self.assertEqual(entries[source_hash]["revert"]["status"], "manual_review")
                self.assertIsNone(entries[source_hash]["revert"]["target_hash"])
                self.assertFalse(entries[source_hash]["revert"]["can_confirm_bidirectional"])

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
