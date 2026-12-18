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

    def test_single_path_string_is_treated_as_one_directory(self) -> None:
        commit = {"hash": "client", "files": ["components/client/app.py"]}

        filtered = filter_commits_by_paths([commit], "components/client")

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

    def test_filter_keeps_source_and_breaking_change_metadata(self) -> None:
        commit = {
            "hash": "breaking",
            "source_hash": "full-breaking-hash",
            "breaking_change": True,
            "files": ["components/client/app.py", "services/api/routes.py"],
        }

        filtered = filter_commits_by_paths(
            [commit], ["components/client", "services/api"]
        )

        self.assertEqual(filtered, [commit])
        self.assertIs(filtered[0], commit)
        self.assertTrue(filtered[0]["breaking_change"])
        self.assertEqual(filtered[0]["source_hash"], "full-breaking-hash")

    def test_no_matching_commits_returns_an_empty_list(self) -> None:
        commit = {"hash": "client", "files": ["components/client/app.py"]}

        self.assertEqual(filter_commits_by_paths([commit], ["docs"]), [])

    def test_normalizes_relative_path_segments_and_trailing_slashes(self) -> None:
        commit = {"hash": "client", "files": ["components/client/app.py"]}

        filtered = filter_commits_by_paths([commit], "./components//client/")

        self.assertEqual(filtered, [commit])

    def test_empty_directory_path_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "目录筛选路径不能为空"):
            filter_commits_by_paths([], [""])

    def test_parent_directory_segments_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "不能包含“..”"):
            filter_commits_by_paths([], ["components/../services"])

    def test_root_scope_does_not_skip_validation_of_later_paths(self) -> None:
        invalid_path_lists = (
            ([".", "../outside"], "不能包含“..”"),
            ([".", None], "每项都必须是文本"),
        )

        for paths, message in invalid_path_lists:
            with self.subTest(paths=paths):
                with self.assertRaisesRegex(ValueError, message):
                    filter_commits_by_paths([], paths)

    def test_non_text_paths_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "每项都必须是文本"):
            filter_commits_by_paths([], [None])

    def test_absolute_paths_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "仓库相对路径"):
            filter_commits_by_paths([], ["/components/client"])


if __name__ == "__main__":
    unittest.main()
