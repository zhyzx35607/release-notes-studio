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

    def _create_component_repo(self, directory: Path) -> tuple[Path, dict[str, str]]:
        repo = directory / "component-repo"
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

        def commit(path: str, message: str) -> str:
            file_path = repo / path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(message + "\n", encoding="utf-8")
            git("add", "--", path)
            git("commit", "-qm", message)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        git("config", "user.name", "组件筛选测试")
        git("config", "user.email", "component-path@example.invalid")
        commit("README.md", "历史基线提交")
        git("tag", "v1.0")
        hashes = {
            "client": commit("packages/client/app.py", "feat: 更新客户端组件"),
            "api": commit("services/api/routes.py", "fix: 更新服务端接口"),
            "docs": commit("docs/guide.md", "docs: 更新项目指南"),
        }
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

    def test_generate_equal_commit_range_explains_empty_range(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate(
                "v2.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("起始版本和目标版本指向同一提交", output)
            self.assertIn("此版本范围内没有提交", output)

    def test_generate_missing_endpoints_shows_refs_and_command_template(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate("--repo", str(repo))

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("请提供起始版本和目标版本", error)
            self.assertIn("当前仓库可用引用", error)
            self.assertIn("refs/tags/v1.0", error)
            self.assertIn("refs/tags/v2.0", error)
            self.assertIn("release-notes-studio generate START_REF TARGET_REF", error)
            self.assertIn("不会自动补值", error)

    def test_generate_missing_endpoints_handles_no_tags_and_insufficient_history(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "repo"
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

            git("init", "-q")
            git("config", "user.name", "单提交历史测试")
            git("config", "user.email", "one-commit@example.invalid")
            (repo / "README.md").write_text("初始提交\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-qm", "初始提交")

            return_code, output, error = self._run_generate("--repo", str(repo))

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("当前仓库没有本地标签", error)
            self.assertIn("当前只有 1 个不同提交", error)
            self.assertIn("  - 分支 ", error)
            self.assertIn("refs/heads/", error)
            self.assertIn("START_REF TARGET_REF", error)

    def test_generate_missing_endpoints_handles_repository_without_refs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

            return_code, output, error = self._run_generate("--repo", str(repo))

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("没有可用的本地标签、分支或提交", error)
            self.assertIn("START_REF TARGET_REF", error)

    def test_invalid_range_reports_error_without_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_summary(
                "v1.0", "不存在的版本", "--repo", str(repo)
            )

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("无法在仓库中解析版本", error)

    def test_generate_invalid_ref_suggests_available_local_refs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate(
                "v1.0", "不存在的版本", "--repo", str(repo)
            )

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("无法在仓库中解析版本", error)
            self.assertIn("当前仓库可用引用", error)
            self.assertIn("v1.0", error)
            self.assertIn("v2.0", error)
            self.assertIn("START_REF TARGET_REF", error)

    def test_generate_invalid_repository_path_reports_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "不存在的仓库"

            return_code, output, error = self._run_generate(
                "v1.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn("无法读取 Git 仓库", error)
            self.assertIn(str(repo), error)
            self.assertIn("路径不存在或不是目录", error)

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

    def test_generate_filters_by_multiple_directories_and_defaults_to_full_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, hashes = self._create_component_repo(Path(temporary_directory))

            return_code, scoped_output, error = self._run_generate(
                "v1.0",
                "HEAD",
                "--repo",
                str(repo),
                "--path",
                "packages/client",
                "--path",
                "services/api",
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("目录范围：packages/client、services/api", scoped_output)
            self.assertIn(hashes["client"][:7], scoped_output)
            self.assertIn(hashes["api"][:7], scoped_output)
            self.assertNotIn(hashes["docs"][:7], scoped_output)

            return_code, full_repository_output, error = self._run_generate(
                "v1.0", "HEAD", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("目录范围：整个仓库", full_repository_output)
            for commit_hash in hashes.values():
                self.assertIn(commit_hash[:7], full_repository_output)

    def test_generate_help_documents_repeated_directory_filter_in_chinese(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exit_info:
            main(["generate", "--help"])

        self.assertEqual(exit_info.exception.code, 0)
        self.assertIn("仅包含仓库内触及指定目录的提交", output.getvalue())
        self.assertIn("可重复指定", output.getvalue())
        self.assertIn("默认整个仓库", output.getvalue())
        self.assertIn("本地 Git 标签、分支或提交", output.getvalue())
        self.assertIn("git tag --list", " ".join(output.getvalue().split()))
        self.assertIn("release-notes-studio demo", " ".join(output.getvalue().split()))

    def test_generate_shows_no_breaking_change_notice_before_categories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))

            return_code, output, error = self._run_generate(
                "v1.0", "v2.0", "--repo", str(repo)
            )

            self.assertEqual(return_code, 0, error)
            self.assertIn("## 升级注意事项\n\n暂无特殊升级注意事项。", output)
            self.assertIn("未发现 BREAKING CHANGE 标记。", output)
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
            self.assertIn("作者：提交分类测试", output)
            self.assertIn("来源 URL：无可用来源 URL", output)
            self.assertIn("原始 BREAKING CHANGE 提示：", output)
            self.assertIn("提交主题使用 `!` 标记：docs!: 删除旧版 API", output)
            self.assertIn("发布说明已导出", output)

    def test_generate_terminal_export_shows_breaking_footer_author_and_source_url(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repo(Path(temporary_directory))
            output_file = Path(temporary_directory) / "release-notes.md"
            subject = "feat!: 移除旧账户标识"
            breaking_prompt = "BREAKING CHANGE: 旧账户标识不再受支持。"
            subprocess.run(
                [
                    "git",
                    "remote",
                    "add",
                    "origin",
                    "https://github.com/example/release-notes.git",
                ],
                cwd=repo,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "破坏性变更作者"], cwd=repo, check=True
            )
            (repo / "README.md").write_text("移除旧账户标识\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(
                ["git", "commit", "-m", subject, "-m", breaking_prompt],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            )
            breaking_hash = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

            return_code, output, error = self._run_generate(
                "v2.0",
                "HEAD",
                "--repo",
                str(repo),
                "--title",
                "账户升级发布说明",
                "--output",
                str(output_file),
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            markdown = output_file.read_text(encoding="utf-8")
            expected_source_url = (
                f"https://github.com/example/release-notes/commit/{breaking_hash}"
            )
            self.assertIn("发布标题：账户升级发布说明", output)
            self.assertIn("作者：破坏性变更作者", output)
            self.assertIn(f"来源 URL：{expected_source_url}", output)
            self.assertIn(breaking_prompt, output)
            self.assertIn("作者：破坏性变更作者", markdown)
            self.assertIn(
                f"来源 URL：[{expected_source_url}]({expected_source_url})", markdown
            )
            self.assertIn(breaking_prompt, markdown)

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
                "--title",
                "性能优化发布说明",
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
            self.assertIn("发布标题：性能优化发布说明", output)
            self.assertIn("未发现 BREAKING CHANGE 标记。", output)
            self.assertIn("发布说明已导出", output)

    def test_generate_rejects_output_directory_with_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo, _ = self._create_repo(temp_path)
            output_directory = temp_path / "发布说明目录"
            output_directory.mkdir()

            return_code, output, error = self._run_generate(
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--output",
                str(output_directory),
            )

            self.assertEqual(return_code, 2)
            self.assertEqual(output, "")
            self.assertIn(str(output_directory), error)
            self.assertIn("是目录", error)
            self.assertIn("具体的 Markdown 文件路径", error)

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
