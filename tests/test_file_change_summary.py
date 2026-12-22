"""Focused tests for the file-change summary API."""

from __future__ import annotations

import unittest

from release_notes_studio.core import file_change_summary, filter_commits_by_paths


class FileChangeSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.commits = [
            {
                "hash": "a" * 40,
                "short_hash": "aaaaaaa",
                "subject": "feat: add a file",
                "file_changes": [
                    {"status": "A", "path": "docs/new.md", "old_path": None},
                    {"status": "M", "path": "src/shared.py", "old_path": None},
                    # Repeated records for one destination in one commit count once.
                    {"status": "M", "path": "src/shared.py", "old_path": None},
                    {
                        "status": "R100",
                        "path": "src/renamed.py",
                        "old_path": "src/old.py",
                    },
                ],
            },
            {
                "hash": "b" * 40,
                "short_hash": "bbbbbbb",
                "subject": "fix: update a shared file",
                "file_changes": [
                    {"status": "M", "path": "src/shared.py", "old_path": None},
                    {"status": "D", "path": "docs/old.md", "old_path": None},
                ],
            },
            {
                "hash": "c" * 40,
                "short_hash": "ccccccc",
                "subject": "docs: legacy commit shape",
                "files": ["legacy.md"],
            },
            {
                "hash": "d" * 40,
                "short_hash": "ddddddd",
                "subject": "docs: explicitly no file changes",
                "files": ["ignored.md"],
                "file_changes": [],
            },
        ]

    def test_groups_and_deduplicates_commit_destination_events(self) -> None:
        groups = file_change_summary(self.commits)

        self.assertEqual(
            [(group["category"], group["count"]) for group in groups],
            [("新增", 1), ("修改", 4), ("删除", 1)],
        )
        modified = groups[1]["changes"]
        self.assertEqual(
            [(change["hash"], change["path"]) for change in modified],
            [
                ("a" * 40, "src/shared.py"),
                ("a" * 40, "src/renamed.py"),
                ("b" * 40, "src/shared.py"),
                ("c" * 40, "legacy.md"),
            ],
        )

    def test_selected_path_matches_both_rename_endpoints(self) -> None:
        old_path_groups = file_change_summary(self.commits, {"src/old.py"})
        new_path_groups = file_change_summary(self.commits, {"src/renamed.py"})

        self.assertEqual(old_path_groups[1]["count"], 1)
        self.assertEqual(new_path_groups[1]["count"], 1)
        self.assertEqual(old_path_groups[1]["changes"][0]["old_path"], "src/old.py")
        self.assertEqual(new_path_groups[1]["changes"][0]["path"], "src/renamed.py")
        self.assertEqual(
            [group["count"] for group in file_change_summary(self.commits, {"missing.py"})],
            [0, 0, 0],
        )

    def test_separate_commits_keep_repeated_path_events(self) -> None:
        groups = file_change_summary(self.commits, {"src/shared.py"})

        self.assertEqual(groups[1]["count"], 2)
        self.assertEqual(
            [change["hash"] for change in groups[1]["changes"]],
            ["a" * 40, "b" * 40],
        )

    def test_copy_status_is_an_addition_and_scope_matches_both_paths(self) -> None:
        copied_commit = {
            "hash": "e" * 40,
            "files": ["docs/copied.md"],
            "file_changes": [
                {
                    "status": "C100",
                    "path": "docs/copied.md",
                    "old_path": "src/original.md",
                }
            ],
        }

        self.assertEqual(
            filter_commits_by_paths([copied_commit], {"src/original.md"}),
            [copied_commit],
        )
        self.assertEqual(
            filter_commits_by_paths([copied_commit], {"docs/copied.md"}),
            [copied_commit],
        )
        groups = file_change_summary([copied_commit], {"src/original.md"})
        self.assertEqual([group["count"] for group in groups], [1, 0, 0])
        self.assertEqual(groups[0]["changes"][0]["status"], "C100")


if __name__ == "__main__":
    unittest.main()
