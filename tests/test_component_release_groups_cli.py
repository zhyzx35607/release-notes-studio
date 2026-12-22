"""Exercise component-grouped release output against a real temporary Git repo."""

from __future__ import annotations

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from release_notes_studio.cli import main


REMOTE_URL = "https://github.com/component-group-tests/release-notes"


class ComponentReleaseGroupsCliTest(unittest.TestCase):
    def _create_repository(self, parent: Path) -> tuple[Path, dict[str, str]]:
        repo = parent / "repo"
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

        def commit(subject: str, files: dict[str, str] | None = None) -> str:
            for relative_path, content in (files or {}).items():
                destination = repo / relative_path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", "--", relative_path)
            if files:
                git("commit", "-qm", subject)
            else:
                git("commit", "--allow-empty", "-qm", subject)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        git("config", "user.name", "Component groups test")
        git("config", "user.email", "component-groups@example.invalid")
        git("remote", "add", "origin", f"{REMOTE_URL}.git")
        commit("历史基线提交", {"README.md": "基线\n"})
        git("tag", "v1.0")
        commits = {
            "client_feature": commit(
                "feat: 客户端新增登录入口",
                {"client/ui/login.py": "def login():\n    return True\n"},
            ),
            "server_fix": commit(
                "fix: 服务端修复认证",
                {"server/auth.py": "def authenticate():\n    return True\n"},
            ),
            "root_performance": commit(
                "perf: 优化根目录配置读取",
                {"settings.toml": "[app]\noptimized = true\n"},
            ),
            "root_maintenance": commit(
                "chore: 更新根目录发布说明",
                {"README.md": "基线\n发布说明\n"},
            ),
            "cross_component": commit(
                "feat: 同步客户端和服务端协议",
                {
                    "client/protocol.py": "VERSION = 2\n",
                    "server/protocol.py": "VERSION = 2\n",
                },
            ),
            "unclassified": commit("feat: 记录无文件提交"),
        }
        git("tag", "v2.0")
        commits["outside_range"] = commit(
            "feat: 范围外客户端变更",
            {"client/outside.py": "OUTSIDE_RANGE = True\n"},
        )
        return repo, commits

    @staticmethod
    def _run(*arguments: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            return_code = main(list(arguments))
        return return_code, stdout.getvalue(), stderr.getvalue()

    @staticmethod
    def _component_section(markdown: str, component: str) -> str:
        heading = re.compile(rf"^## (?:组件：)?{re.escape(component)}\s*$", re.MULTILINE)
        match = heading.search(markdown)
        if match is None:
            raise AssertionError(f"缺少组件分组：{component}")
        next_component = re.search(r"^## (?:组件：)?[^\n]+$", markdown[match.end() :], re.MULTILINE)
        end = match.end() + next_component.start() if next_component else len(markdown)
        return markdown[match.start() : end]

    @staticmethod
    def _source_link_counts(markdown: str) -> Counter[str]:
        return Counter(re.findall(r"\((https://github\.com/[^\s)]+/commit/[0-9a-f]{40})\)", markdown))

    def test_generate_groups_component_and_root_entries_with_range_and_categories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo, commits = self._create_repository(temporary_path)
            output_path = temporary_path / "release-notes.md"

            return_code, output, error = self._run(
                "generate",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--group-by-component",
                "--output",
                str(output_path),
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            self.assertIn("发布说明已导出", output)
            markdown = output_path.read_text(encoding="utf-8")

            client_section = self._component_section(markdown, "client")
            self.assertIn("新增功能", client_section)
            self.assertIn("客户端新增登录入口", client_section)
            self.assertIn("同步客户端和服务端协议", client_section)

            server_section = self._component_section(markdown, "server")
            self.assertIn("修复", server_section)
            self.assertIn("服务端修复认证", server_section)
            self.assertIn("同步客户端和服务端协议", server_section)

            root_section = self._component_section(markdown, "仓库根目录")
            self.assertIn("性能优化", root_section)
            self.assertIn("维护", root_section)
            self.assertIn("优化根目录配置读取", root_section)
            self.assertIn("更新根目录发布说明", root_section)

            unclassified_section = self._component_section(markdown, "未归类组件")
            self.assertIn("新增功能", unclassified_section)
            self.assertIn("记录无文件提交", unclassified_section)

            for excluded in ("历史基线提交", "范围外客户端变更"):
                self.assertNotIn(excluded, markdown)

            expected_counts = Counter(
                {
                    f"{REMOTE_URL}/commit/{commit_hash}": 2 if name == "cross_component" else 1
                    for name, commit_hash in commits.items()
                    if name != "outside_range"
                }
            )
            self.assertEqual(self._source_link_counts(markdown), expected_counts)

    def test_multi_format_preserves_grouping_and_source_links_across_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo, commits = self._create_repository(temporary_path)
            markdown_path = temporary_path / "multi-format.md"

            return_code, summary, error = self._run(
                "multi-format",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--group-by-component",
                "--markdown-output",
                str(markdown_path),
            )

            self.assertEqual(return_code, 0, error)
            self.assertIn("发布说明已导出", error)
            markdown = markdown_path.read_text(encoding="utf-8")

            for rendered_output in (summary, markdown):
                client_section = self._component_section(rendered_output, "client")
                server_section = self._component_section(rendered_output, "server")
                root_section = self._component_section(rendered_output, "仓库根目录")
                unclassified_section = self._component_section(rendered_output, "未归类组件")

                self.assertIn("新增功能", client_section)
                self.assertIn("客户端新增登录入口", client_section)
                self.assertIn("同步客户端和服务端协议", client_section)
                self.assertIn("修复", server_section)
                self.assertIn("服务端修复认证", server_section)
                self.assertIn("同步客户端和服务端协议", server_section)
                self.assertIn("性能优化", root_section)
                self.assertIn("维护", root_section)
                self.assertIn("新增功能", unclassified_section)
                self.assertIn("记录无文件提交", unclassified_section)
                self.assertNotIn("范围外客户端变更", rendered_output)

            expected_counts = Counter(
                {
                    f"{REMOTE_URL}/commit/{commit_hash}": 2 if name == "cross_component" else 1
                    for name, commit_hash in commits.items()
                    if name != "outside_range"
                }
            )
            summary_links = self._source_link_counts(summary)
            markdown_links = self._source_link_counts(markdown)
            self.assertEqual(summary_links, expected_counts)
            self.assertEqual(markdown_links, expected_counts)
            self.assertEqual(summary_links, markdown_links)

    def test_commit_summary_groups_entries_by_component(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo, _ = self._create_repository(Path(temporary_directory))

            return_code, summary, error = self._run(
                "commit-summary",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--group-by-component",
            )

            self.assertEqual(return_code, 0, error)
            self.assertEqual(error, "")
            for component, entry in (
                ("client", "客户端新增登录入口"),
                ("server", "服务端修复认证"),
                ("仓库根目录", "优化根目录配置读取"),
                ("未归类组件", "记录无文件提交"),
            ):
                section = self._component_section(summary, component)
                self.assertIn(entry, section)
            self.assertIn("同步客户端和服务端协议", self._component_section(summary, "client"))
            self.assertIn("同步客户端和服务端协议", self._component_section(summary, "server"))
            self.assertNotIn("范围外客户端变更", summary)


if __name__ == "__main__":
    unittest.main()
