"""Verify commit-summary output against a temporary Git repository."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import subprocess
import tempfile
import unittest

from release_notes_studio.cli import main


class ReleaseCommitCategoriesCliTest(unittest.TestCase):
    def _create_repo(self, directory: Path) -> tuple[Path, dict[str, str]]:
        repo = directory / "repo"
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

        def commit(message: str) -> str:
            (repo / "README.md").write_text(message + "\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-qm", message)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        git("config", "user.name", "提交分类测试")
        git("config", "user.email", "commit-categories@example.invalid")
        commit("历史基线提交")
        git("tag", "v1.0")
        hashes = {
            "feature": commit("feat: [账户] 支持使用安全密钥登录"),
            "fix": commit("fix: 修复登录后的会话状态"),
        }
        git("tag", "v1.5")
        hashes.update(
            {
                "performance": commit("perf: 加快账户列表加载"),
                "maintenance": commit("chore: 清理测试配置"),
                "other": commit("发布测试版本"),
            }
        )
        git("tag", "v2.0")
        return repo, hashes

    @staticmethod
    def _run_summary(*arguments: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            return_code = main(["commit-summary", *arguments])
        return return_code, stdout.getvalue(), stderr.getvalue()

    @staticmethod
    def _run_generate(*arguments: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            return_code = main(["generate", *arguments])
        return return_code, stdout.getvalue(), stderr.getvalue()

    def test_summary_groups_categories_and_shows_readable_subjects_and_short_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, hashes = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_summary(
                "v1.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("## 新增功能", output)
            self.assertIn("## 修复", output)
            self.assertIn("## 维护变更", output)
            self.assertLess(output.index("## 新增功能"), output.index("## 修复"))
            self.assertLess(output.index("## 修复"), output.index("## 维护变更"))
            self.assertIn(
                f"- [账户] 支持使用安全密钥登录 (`{hashes['feature'][:7]}`)", output
            )
            self.assertIn(f"- 修复登录后的会话状态 (`{hashes['fix'][:7]}`)", output)
            self.assertIn(f"- 清理测试配置 (`{hashes['maintenance'][:7]}`)", output)
            self.assertNotIn("feat:", output)
            self.assertNotIn("chore:", output)
            self.assertNotIn("历史基线提交", output)

    def test_empty_range_reports_no_commits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_summary(
                "v2.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(output, "此版本范围内没有提交。\n")
            self.assertEqual(error, "")

    def test_invalid_range_reports_error_without_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_summary(
                "v1.0", "不存在的版本", "--repo", str(repo)
            )

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("无法在仓库中解析版本", error)

    def test_generate_filters_by_repeated_types_and_shows_scope(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, hashes = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate(
                "v1.0", "v2.0", "--repo", str(repo), "--type", "feat", "--type", "fix"
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("筛选类型：新增功能、修复", output)
            self.assertIn("## 新增功能", output)
            self.assertIn("## 修复", output)
            self.assertIn(hashes["feature"][:7], output)
            self.assertIn(hashes["fix"][:7], output)
            self.assertNotIn("性能优化", output)
            self.assertNotIn("维护变更", output)
            self.assertNotIn("发布测试版本", output)

    def test_generate_shows_no_breaking_change_notice_before_categories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate(
                "v1.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertIn("## 升级注意事项\n\n暂无特殊升级注意事项。", output)
            self.assertLess(output.index("## 升级注意事项"), output.index("## 新增功能"))

    def test_generate_keeps_breaking_changes_at_top_when_filtered_and_exports_them(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))
            output_file = Path(temporary_directory) / "release-notes.md"

            def commit(message: str) -> str:
                (repo / "README.md").write_text(message + "\n", encoding="utf-8")
                subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
                subprocess.run(["git", "commit", "-qm", message], cwd=repo, check=True)
                return subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=repo,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            breaking_hash = commit("docs!: 删除旧版 API")
            feature_hash = commit("feat: 支持简洁登录模式")

            return_code, output, error = self._run_generate(
                "v2.0",
                "HEAD",
                "--repo",
                str(repo),
                "--type",
                "feat",
                "--exclude-other",
                "--output",
                str(output_file),
            )

            self.assertEqual(return_code, 0, error)
            markdown = output_file.read_text(encoding="utf-8")
            self.assertIn("## 升级注意事项", markdown)
            self.assertIn(f"docs!: 删除旧版 API (`{breaking_hash[:7]}`)", markdown)
            self.assertIn(f"支持简洁登录模式 (`{feature_hash[:7]}`)", markdown)
            self.assertNotIn("## 其他变更", markdown)
            self.assertLess(markdown.index("## 升级注意事项"), markdown.index("## 新增功能"))
            self.assertIn("发布说明已导出", output)

    def test_generate_exports_type_scope_and_selected_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, hashes = self._create_repo(Path(temporary_directory))
            output_file = Path(temporary_directory) / "release-notes.md"

            return_code, output, error = self._run_generate(
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--type",
                "perf",
                "--output",
                str(output_file),
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            markdown = output_file.read_text(encoding="utf-8")
            self.assertIn("筛选类型：性能优化", markdown)
            self.assertIn("## 性能优化", markdown)
            self.assertIn(hashes["performance"][:7], markdown)
            self.assertNotIn("新增功能", markdown)
            self.assertIn("发布说明已导出", output)

    def test_generate_reports_no_match_for_selected_type(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate(
                "v1.0", "v1.5", "--repo", str(repo), "--type", "perf"
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("筛选类型：性能优化", output)
            self.assertIn("所选类型没有匹配的提交。", output)
            self.assertNotIn("没有已选变更", output)

    def test_generate_type_filter_uses_conventional_type_with_custom_rules(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))
            rules_file = Path(temporary_directory) / "rules.json"
            rules_file.write_text('{"feat:": "自定义分类"}', encoding="utf-8")

            return_code, output, error = self._run_generate(
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--rules",
                str(rules_file),
                "--type",
                "feat",
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("筛选类型：新增功能", output)
            self.assertIn("## 自定义分类", output)
            self.assertIn("支持使用安全密钥登录", output)
            self.assertNotIn("修复登录后的会话状态", output)


if __name__ == "__main__":
    unittest.main()
