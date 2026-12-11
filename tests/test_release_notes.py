"""少量基于真实临时 Git 仓库的核心功能验证。"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from release_notes_studio.core import classify_commits, collect_commits, render_markdown


ROOT = Path(__file__).resolve().parents[1]


class ReleaseNotesFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix=".release-notes-tests-", dir=ROOT)
        self.repo = Path(self.temporary_directory.name)
        self.git("init", "-q")
        self.git("config", "user.name", "测试用户")
        self.git("config", "user.email", "release-notes-test")
        (self.repo / "README.md").write_text("初始内容\n", encoding="utf-8")
        self.commit("初始化项目")
        self.git("tag", "v1.0")

        (self.repo / "README.md").write_text("初始内容\n新增筛选功能\n", encoding="utf-8")
        self.commit("feat(core)!: 版本范围选择")
        (self.repo / "README.md").write_text("初始内容\n新增筛选功能\n修复导出格式\n", encoding="utf-8")
        self.commit("fix: 支持含空格的路径", "补充了空行处理。\n\n保留中文说明。")
        (self.repo / "README.md").write_text("初始内容\n新增筛选功能\n修复导出格式\n整理文档\n", encoding="utf-8")
        self.commit("docs: 整理使用文档")
        self.git("tag", "v2.0")
        (self.repo / "README.md").write_text("下一版本内容\n", encoding="utf-8")
        self.commit("fix: 修复下一版本的问题")

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return result.stdout.strip()

    def commit(self, subject: str, body: str = "") -> None:
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", subject, "-m", body)

    def test_collects_only_range_commits_and_parses_metadata(self) -> None:
        commits = collect_commits(self.repo, "v1.0", "v2.0")

        self.assertEqual(
            [commit["subject"] for commit in commits],
            ["feat(core)!: 版本范围选择", "fix: 支持含空格的路径", "docs: 整理使用文档"],
        )
        self.assertEqual(commits[1]["body"], "补充了空行处理。\n\n保留中文说明。")
        self.assertEqual(commits[0]["author"], "测试用户")
        self.assertEqual(commits[0]["files"], ["README.md"])
        self.assertEqual(len(commits[0]["hash"]), 40)
        self.assertEqual(commits[0]["short_hash"], commits[0]["hash"][:7])

    def test_classifies_custom_rules_and_exports_selected_categories(self) -> None:
        commits = classify_commits(
            collect_commits(self.repo, "v1.0", "v2.0"),
            rules=[{"pattern": "docs:", "category": "文档"}],
        )

        self.assertEqual([commit["category"] for commit in commits], ["新增功能", "修复", "文档"])
        markdown = render_markdown("2.0.0", commits, include_other=False)
        self.assertIn("# 2.0.0", markdown)
        self.assertIn("## 新增功能\n\n- feat(core)!: 版本范围选择", markdown)
        self.assertIn("## 修复\n\n- fix: 支持含空格的路径", markdown)
        self.assertIn("## 文档", markdown)
        self.assertIn(commits[1]["short_hash"], markdown)
        self.assertIn("补充了空行处理。", markdown)

        default_commits = classify_commits(collect_commits(self.repo, "v1.0", "v2.0"))
        self.assertEqual(default_commits[-1]["category"], "其他变更")
        self.assertNotIn("整理使用文档", render_markdown("2.0.0", default_commits, include_other=False))

        with self.assertRaisesRegex(ValueError, "无效的分类正则表达式"):
            classify_commits(commits, rules=[{"pattern": "[", "category": "无效"}])


if __name__ == "__main__":
    unittest.main()
