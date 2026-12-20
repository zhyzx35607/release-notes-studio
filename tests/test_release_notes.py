"""少量基于真实临时 Git 仓库的核心功能验证。"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from release_notes_studio.core import (
    COMMIT_TYPE_CATEGORIES,
    classify_commits,
    collect_commits,
    filter_commits_by_type,
    render_audience_views,
    render_breaking_changes,
    render_markdown,
)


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
        arguments = ["commit", "-q", "-m", subject]
        if body:
            arguments.extend(("-m", body))
        self.git(*arguments)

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

    def test_detects_header_and_footer_breaking_markers(self) -> None:
        self.git("tag", "v2.1")
        (self.repo / "README.md").write_text("下一版本内容\n调整 API 配置格式\n", encoding="utf-8")
        self.commit("feat(api)!: 调整配置格式")
        (self.repo / "README.md").write_text(
            "下一版本内容\n调整 API 配置格式\n迁移旧版配置读取\n", encoding="utf-8"
        )
        self.commit(
            "fix: 更新配置读取",
            "读取说明。\n\nBREAKING CHANGE: 旧配置需要迁移到 endpoint。\n\n"
            "迁移步骤:\n1. 将配置中的 `api_url` 改为 `endpoint`。\n"
            "2. 部署前确认 endpoint 可访问。",
        )
        (self.repo / "README.md").write_text(
            "下一版本内容\n调整 API 配置格式\n迁移旧版配置读取\n移除旧配置兼容\n",
            encoding="utf-8",
        )
        self.commit("feat: 移除旧配置兼容", "BREAKING CHANGE: 旧配置不再受支持。")
        (self.repo / "README.md").write_text(
            "下一版本内容\n调整 API 配置格式\n迁移旧版配置读取\n移除旧配置兼容\n修复普通读取问题\n",
            encoding="utf-8",
        )
        self.commit("fix: 修复普通读取问题")
        self.git("tag", "v3.0")

        commits = collect_commits(self.repo, "v2.1", "v3.0")
        self.assertEqual(
            [commit["breaking_change"] for commit in commits],
            [True, True, True, False],
        )
        self.assertEqual(commits[0]["breaking_description"], "")
        self.assertEqual(commits[0]["migration_steps"], "")
        self.assertEqual(commits[1]["breaking_description"], "旧配置需要迁移到 endpoint。")
        self.assertEqual(
            commits[1]["migration_steps"],
            "1. 将配置中的 `api_url` 改为 `endpoint`。\n2. 部署前确认 endpoint 可访问。",
        )
        self.assertEqual(commits[2]["breaking_description"], "旧配置不再受支持。")
        self.assertEqual(commits[2]["migration_steps"], "")
        self.assertFalse(commits[3]["breaking_change"])

        classified = classify_commits(commits)
        self.assertEqual(
            [commit["breaking_change"] for commit in classified],
            [True, True, True, False],
        )
        views = render_audience_views("v3.0 发布说明", classified)
        self.assertIn("破坏性变更：调整配置格式", views["user"])
        self.assertIn("旧配置需要迁移到 endpoint。", views["user"])
        self.assertIn("将配置中的 `api_url` 改为 `endpoint`。", views["user"])
        self.assertIn("待补充迁移步骤", views["user"])
        self.assertIn("- 修复普通读取问题", views["user"])
        self.assertNotIn("破坏性变更：修复普通读取问题", views["user"])

        manually_marked = classify_commits(
            [{"subject": "fix: 需要人工标记", "breaking_change": True}]
        )[0]
        self.assertTrue(manually_marked["breaking_change"])

    def test_breaking_section_is_empty_without_breaking_commits(self) -> None:
        self.assertEqual(render_breaking_changes([]), "")
        self.assertEqual(
            render_breaking_changes([{"subject": "fix: 修复普通读取问题", "breaking_change": False}]),
            "",
        )

    def test_breaking_section_preserves_migration_references_and_missing_steps(self) -> None:
        migrated_hash = "a" * 40
        missing_hash = "b" * 40
        markdown = render_breaking_changes(
            [
                {
                    "subject": "feat!: 调整调用参数",
                    "hash": migrated_hash,
                    "breaking_change": True,
                    "breaking_description": "第一行说明。\n第二行说明。",
                    "migration_steps": "先备份配置。\n再更新调用参数。",
                },
                {
                    "subject": "fix!: 移除兼容入口",
                    "hash": missing_hash,
                    "breaking_change": True,
                },
            ]
        )

        self.assertIn(f"迁移步骤（提交：`{migrated_hash[:7]}`）：", markdown)
        self.assertIn("第一行说明。\n  第二行说明。", markdown)
        self.assertIn("1. 先备份配置。\n  2. 再更新调用参数。", markdown)
        self.assertIn(
            f"迁移步骤（提交：`{missing_hash[:7]}`）：待补充迁移步骤",
            markdown,
        )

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
        self.assertEqual(default_commits[-1]["category"], "维护")
        self.assertIn("整理使用文档", render_markdown("2.0.0", default_commits, include_other=False))

        other_commit = classify_commits([{"subject": "vendor: experimental integration"}])[0]
        self.assertEqual(other_commit["category"], "其他变更")
        self.assertNotIn("experimental integration", render_markdown("2.0.0", [other_commit], include_other=False))

        with self.assertRaisesRegex(ValueError, "无效的分类正则表达式"):
            classify_commits(commits, rules=[{"pattern": "[", "category": "无效"}])

    def test_classifies_conventional_labels_and_renders_categories_in_stable_order(self) -> None:
        subjects_and_categories = [
            ("ci: update workflow", "维护"),
            ("miscellaneous update", "其他变更"),
            ("perf(api)!: speed up lookup", "性能优化"),
            ("feature(ui): add filters", "新增功能"),
            ("hotfix: handle empty input", "修复"),
            ("style: format files", "维护"),
            ("docs: update guide", "维护"),
            ("build: update packaging", "维护"),
            ("refactor(core): simplify parsing", "维护"),
            ("test: cover parser", "维护"),
            ("chore: update dependencies", "维护"),
            ("bugfix: correct output", "修复"),
            ("feat: add export", "新增功能"),
        ]
        commits = classify_commits([{"subject": subject} for subject, _ in subjects_and_categories])

        self.assertEqual(
            [commit["category"] for commit in commits],
            [category for _, category in subjects_and_categories],
        )
        markdown = render_markdown("2.0.0", commits)
        self.assertEqual(
            [line[3:] for line in markdown.splitlines() if line.startswith("## ")],
            ["新增功能", "修复", "性能优化", "维护", "其他变更"],
        )


class CommitTypeFilterTests(unittest.TestCase):
    def test_type_keys_map_to_existing_categories(self) -> None:
        self.assertEqual(
            COMMIT_TYPE_CATEGORIES,
            {
                "feat": "新增功能",
                "fix": "修复",
                "perf": "性能优化",
                "maintenance": "维护",
                "other": "其他变更",
            },
        )

    def test_filters_by_selected_types_preserving_input_order(self) -> None:
        commits = [
            {"subject": "maintenance", "category": "维护"},
            {"subject": "feature", "category": "新增功能", "breaking_change": True},
            {"subject": "custom", "category": "文档"},
            {"subject": "bugfix", "category": "修复"},
            {"subject": "other", "category": "其他变更"},
        ]

        filtered = filter_commits_by_type(commits, {"fix", "feat", "other"})

        self.assertEqual(
            [commit["subject"] for commit in filtered],
            ["feature", "bugfix", "other"],
        )
        self.assertIs(filtered[0], commits[1])
        self.assertTrue(filtered[0]["breaking_change"])
        self.assertEqual(filter_commits_by_type(commits, []), [])

    def test_rejects_unknown_type_keys(self) -> None:
        with self.assertRaisesRegex(ValueError, "未知提交类型"):
            filter_commits_by_type([], ["features"])

    def test_classification_preserves_original_type_when_custom_rules_override_category(self) -> None:
        commits = classify_commits(
            [
                {"subject": "feat: add export"},
                {"subject": "fix: handle missing values"},
                {"subject": "perf: speed up lookup"},
                {"subject": "docs: update guide"},
                {"subject": "miscellaneous update"},
            ],
            rules=[{"pattern": ".*", "category": "自定义"}],
        )

        self.assertEqual(
            [commit["type"] for commit in commits],
            ["feat", "fix", "perf", "maintenance", "other"],
        )
        self.assertEqual([commit["category"] for commit in commits], ["自定义"] * 5)
        self.assertEqual(filter_commits_by_type(commits, ["feat"]), [commits[0]])


if __name__ == "__main__":
    unittest.main()
