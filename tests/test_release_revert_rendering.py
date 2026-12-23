"""Focused coverage for exact revert annotations in release Markdown."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import subprocess
import tempfile
import unittest

from release_notes_studio.cli import main
from release_notes_studio.commit_range_draft.core import _add_revert_metadata
from release_notes_studio.core import render_markdown


class ReleaseRevertRenderingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_hash = "a" * 40
        self.revert_hash = "b" * 40
        self.original_url = f"https://example.invalid/commit/{self.original_hash}"
        self.revert_url = f"https://example.invalid/commit/{self.revert_hash}"
        self.commits = [
            {
                "hash": self.original_hash,
                "short_hash": self.original_hash[:7],
                "commit_url": self.original_url,
                "subject": "feat: add export",
                "category": "新增功能",
                "body": "The export path was introduced for release users.",
                "files": ["frontend/export.py"],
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
                "commit_url": self.revert_url,
                "subject": 'Revert "feat: add export"',
                "body": (
                    f"This reverts commit {self.original_hash}.\n\n"
                    "Reason: the rollout needs more compatibility testing.\n"
                    "Keep the export implementation available for a later release."
                ),
                "category": "修复",
                "files": ["frontend/export.py"],
                "revert": {
                    "source_hash": self.revert_hash,
                    "target_hash": self.original_hash,
                    "status": "exact_in_range",
                    "target_in_range": True,
                    "can_confirm_bidirectional": True,
                },
            },
        ]

    @staticmethod
    def _section(markdown: str, heading: str) -> str:
        """Return one top-level category section from rendered Markdown."""
        lines = markdown.splitlines()
        marker = f"## {heading}"
        try:
            start = lines.index(marker)
        except ValueError:
            return ""
        end = next(
            (
                index
                for index in range(start + 1, len(lines))
                if lines[index].startswith("## ")
            ),
            len(lines),
        )
        return "\n".join(lines[start:end])

    @staticmethod
    def _subject_line(section: str, subject: str) -> str:
        matches = [
            line
            for line in section.splitlines()
            if line.startswith("- ")
            and line.removeprefix("- ").split(" (", 1)[0] == subject
        ]
        if len(matches) != 1:
            raise AssertionError(f"expected one Markdown item for {subject!r}, got {matches!r}")
        return matches[0]

    @staticmethod
    def _commit(
        hash_value: str,
        subject: str,
        category: str,
        *,
        body: str = "",
        files: tuple[str, ...] = (),
        revert: dict[str, object] | None = None,
        is_merge: bool = False,
        commit_url_base: str = "https://example.invalid/commit/",
    ) -> dict[str, object]:
        commit: dict[str, object] = {
            "hash": hash_value,
            "short_hash": hash_value[:7],
            "commit_url": f"{commit_url_base}{hash_value}",
            "subject": subject,
            "category": category,
        }
        if body:
            commit["body"] = body
        if files:
            commit["files"] = list(files)
        if revert is not None:
            commit["revert"] = revert
        if is_merge:
            commit["is_merge"] = True
        return commit

    def test_exact_in_range_pair_is_grouped_under_revoked_changes_with_both_links(self) -> None:
        markdown = render_markdown("v2.0", self.commits)

        revoked_section = self._section(markdown, "已撤销变更")
        self.assertTrue(revoked_section)
        self.assertNotIn("- feat: add export", self._section(markdown, "新增功能"))
        self.assertNotIn('- Revert "feat: add export"', self._section(markdown, "修复"))
        self.assertIn("- feat: add export", revoked_section)
        self.assertIn('- Revert "feat: add export"', revoked_section)
        self.assertIn(f"[{self.original_hash[:7]}]({self.original_url})", self._subject_line(revoked_section, "feat: add export"))
        self.assertIn(f"[{self.revert_hash[:7]}]({self.revert_url})", self._subject_line(revoked_section, 'Revert "feat: add export"'))
        self.assertIn(
            f"对应原始提交：[{self.original_hash[:7]}]({self.original_url})",
            revoked_section,
        )
        self.assertIn(
            f"关联的撤销提交：[{self.revert_hash[:7]}]({self.revert_url})",
            revoked_section,
        )
        self.assertIn("Reason: the rollout needs more compatibility testing.", revoked_section)
        self.assertIn("Keep the export implementation available for a later release.", revoked_section)
        self.assertNotIn("最终", markdown)

    def test_normal_commits_keep_their_original_categories(self) -> None:
        normal = self._commit(
            "c" * 40,
            "perf: retain cache warmup",
            "性能优化",
            body="The cache remains warm between requests.",
            files=("backend/cache.py",),
        )

        markdown = render_markdown("v2.0", [*self.commits, normal])

        performance_section = self._section(markdown, "性能优化")
        self.assertIn("- perf: retain cache warmup", performance_section)
        self.assertIn("The cache remains warm between requests.", performance_section)
        self.assertNotIn("perf: retain cache warmup", self._section(markdown, "已撤销变更"))

    def test_git_revert_mainline_body_stays_in_original_categories_for_manual_review(self) -> None:
        parent_hash = "5" * 40
        merge_hash = "6" * 40
        merge_revert_hash = "7" * 40
        merge = self._commit(
            merge_hash,
            "Merge branch 'feature/export'",
            "新增功能",
            files=("frontend/export.py",),
            is_merge=True,
        )
        merge_revert = self._commit(
            merge_revert_hash,
            'Revert "Merge branch \'feature/export\'"',
            "修复",
            body=(
                f"This reverts commit {merge_hash}, reversing\n"
                f"changes made to {parent_hash}."
            ),
            files=("frontend/export.py",),
        )
        commits = [merge, merge_revert]
        _add_revert_metadata(
            commits,
            bodies={merge_revert_hash: str(merge_revert["body"])},
        )

        self.assertEqual(merge_revert["revert"]["status"], "manual_review")
        self.assertFalse(merge_revert["revert"]["can_confirm_bidirectional"])

        markdown = render_markdown("v2.0", commits)

        feature_section = self._section(markdown, "新增功能")
        fix_section = self._section(markdown, "修复")
        self.assertIn("Merge branch 'feature/export'", feature_section)
        self.assertIn('Revert "Merge branch \'feature/export\'"', fix_section)
        self.assertIn(
            f"This reverts commit {merge_hash}, reversing", fix_section
        )
        self.assertIn(f"changes made to {parent_hash}.", fix_section)
        self.assertFalse(self._section(markdown, "已撤销变更"))

    def test_exact_pair_with_merge_source_or_target_stays_in_original_categories(self) -> None:
        for merge_side in ("source", "target"):
            with self.subTest(merge_side=merge_side):
                target = dict(self.commits[0])
                revert = dict(self.commits[1])
                if merge_side == "target":
                    target["is_merge"] = True
                else:
                    revert["is_merge"] = True

                markdown = render_markdown("v2.0", [target, revert])

                feature_section = self._section(markdown, "新增功能")
                fix_section = self._section(markdown, "修复")
                self.assertIn("- feat: add export", feature_section)
                self.assertIn('- Revert "feat: add export"', fix_section)
                self.assertFalse(self._section(markdown, "已撤销变更"))
                self.assertNotIn("对应原始提交：", markdown)
                self.assertNotIn("关联的撤销提交：", markdown)

    def test_uncertain_out_of_range_chain_and_merge_records_stay_visible(self) -> None:
        out_of_range_hash = "d" * 40
        uncertain_hash = "e" * 40
        chain_hash = "f" * 40
        merge_hash = "1" * 40
        out_of_range = self._commit(
            out_of_range_hash,
            'Revert "legacy export"',
            "修复",
            body="This reverts commit " + ("2" * 40) + ".\nReason: legacy cleanup.",
            revert={
                "source_hash": out_of_range_hash,
                "target_hash": "2" * 40,
                "status": "target_out_of_range",
                "target_in_range": False,
                "can_confirm_bidirectional": False,
            },
        )
        uncertain = self._commit(
            uncertain_hash,
            "Revert: unclear target",
            "维护",
            body="This reverts commit but does not identify a full hash.",
            revert={
                "source_hash": uncertain_hash,
                "target_hash": None,
                "status": "manual_review",
                "target_in_range": None,
                "can_confirm_bidirectional": False,
            },
        )
        chain = self._commit(
            chain_hash,
            "Revert: chained change",
            "性能优化",
            body="The chained relationship needs review.",
            revert={
                "source_hash": chain_hash,
                "target_hash": "3" * 40,
                "status": "chain_review",
                "target_in_range": True,
                "can_confirm_bidirectional": False,
            },
        )
        chain["revert_chains"] = [
            {
                "hashes": ["3" * 40, chain_hash],
                "state": "uncertain",
                "uncertain": True,
            }
        ]
        merge = self._commit(
            merge_hash,
            "Merge branch 'release/2.0'",
            "维护",
            body="Merge commit body remains available for review.",
            is_merge=True,
        )

        markdown = render_markdown(
            "v2.0",
            [*self.commits, out_of_range, uncertain, chain, merge],
        )

        self.assertIn('- Revert "legacy export"', self._section(markdown, "修复"))
        self.assertIn("Reason: legacy cleanup.", self._section(markdown, "修复"))
        self.assertIn("Revert: unclear target", self._section(markdown, "维护"))
        self.assertIn("This reverts commit but does not identify a full hash.", markdown)
        chain_section = self._section(markdown, "性能优化")
        self.assertIn("Revert: chained change", chain_section)
        self.assertIn("撤销链：", chain_section)
        merge_section = self._section(markdown, "维护")
        self.assertIn("Merge branch 'release/2.0'", merge_section)
        self.assertIn("Merge commit body remains available for review.", merge_section)

        revoked_section = self._section(markdown, "已撤销变更")
        self.assertNotIn("legacy export", revoked_section)
        self.assertNotIn("unclear target", revoked_section)
        self.assertNotIn("chained change", revoked_section)
        self.assertNotIn("Merge branch 'release/2.0'", revoked_section)

    def test_component_grouping_keeps_exact_pair_together_and_honors_include_other(self) -> None:
        normal = self._commit(
            "4" * 40,
            "fix: preserve backend behavior",
            "修复",
            files=("backend/cache.py",),
        )
        other = self._commit(
            "5" * 40,
            "vendor: optional integration",
            "其他变更",
            files=("docs/integration.md",),
        )

        markdown = render_markdown(
            "v2.0",
            [*self.commits, normal, other],
            include_other=False,
            group_by_component=True,
            include_file_change_summary=False,
        )

        frontend = self._section(markdown, "frontend")
        self.assertIn("### 已撤销变更", frontend)
        self.assertIn("- feat: add export", frontend)
        self.assertIn('- Revert "feat: add export"', frontend)
        self.assertNotIn("### 新增功能", frontend)
        self.assertNotIn("### 修复", frontend)

        backend = self._section(markdown, "backend")
        self.assertIn("### 修复", backend)
        self.assertIn("- fix: preserve backend behavior", backend)
        self.assertNotIn("### 已撤销变更", backend)

        self.assertNotIn("optional integration", markdown)
        self.assertNotIn("### 其他变更", markdown)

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
