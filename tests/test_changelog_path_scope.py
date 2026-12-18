"""Unit tests for changelog commit path scoping."""

from __future__ import annotations

import unittest

from release_notes_studio.core import filter_commits_by_paths


class ChangelogPathScopeTests(unittest.TestCase):
    def test_matches_commits_in_any_selected_directory(self) -> None:
        commits = [
            {"hash": "client", "files": ["components/client/app.py"]},
            {"hash": "server", "files": ["services/api/routes.py"]},
            {"hash": "other", "files": ["docs/guide.md"]},
        ]

        filtered = filter_commits_by_paths(
            commits, ["components/client", "services/api"]
        )

        self.assertEqual(filtered, commits[:2])

    def test_directory_match_respects_path_boundary(self) -> None:
        commits = [
            {"hash": "client", "files": ["components/client/app.py"]},
            {"hash": "old-client", "files": ["components/client-old/app.py"]},
        ]

        filtered = filter_commits_by_paths(commits, ["components/client"])

        self.assertEqual(filtered, commits[:1])

    def test_matches_directory_paths_containing_spaces(self) -> None:
        commit = {"hash": "spaced", "files": ["packages/my client/src/app.py"]}

        filtered = filter_commits_by_paths([commit], ["packages/my client"])

        self.assertEqual(filtered, [commit])

    def test_commit_matching_multiple_directories_is_returned_once(self) -> None:
        commit = {
            "hash": "cross-directory",
            "files": ["components/client/app.py", "services/api/routes.py"],
        }

        filtered = filter_commits_by_paths(
            [commit], ["components/client", "services/api"]
        )

        self.assertEqual(filtered, [commit])

    def test_empty_path_filter_keeps_all_commits(self) -> None:
        commits = [
            {"hash": "client", "files": ["components/client/app.py"]},
            {"hash": "server", "files": ["services/api/routes.py"]},
        ]

        self.assertEqual(filter_commits_by_paths(commits, []), commits)

    def test_empty_directory_path_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "目录筛选路径不能为空"):
            filter_commits_by_paths([], [""])


if __name__ == "__main__":
    unittest.main()
