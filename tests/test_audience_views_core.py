"""Focused tests for audience-specific release note rendering."""

from __future__ import annotations

import unittest

from release_notes_studio.core import render_audience_views


class AudienceViewsCoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.commits = [
            {
                "category": "新增功能",
                "subject": "feat: 新增批量导出",
                "hash": "a" * 40,
            },
            {
                "category": "修复",
                "subject": "fix: 修复导出文件名",
                "hash": "b" * 40,
                "body": "升级前请迁移旧配置。",
            },
            {
                "category": "其他变更",
                "subject": "refactor!: 调整配置格式",
                "hash": "c" * 40,
                "breaking_change": True,
                "migration_steps": "迁移到新的配置格式。",
            },
        ]

    def test_user_selection_filters_regular_items_only(self) -> None:
        views = render_audience_views(
            "v2.0 发布说明",
            self.commits,
            user_included_item_ids=["a" * 40],
        )

        self.assertIn("新增批量导出", views["user"])
        self.assertNotIn("\n- 修复导出文件名\n", views["user"])
        self.assertIn("调整配置格式", views["user"])
        self.assertIn("升级前请迁移旧配置。", views["user"])
        self.assertIn("新增批量导出", views["developer"])
        self.assertIn("修复导出文件名", views["developer"])
        self.assertIn("调整配置格式", views["developer"])

    def test_none_preserves_existing_unfiltered_user_view(self) -> None:
        views = render_audience_views("v2.0 发布说明", self.commits)

        self.assertIn("新增批量导出", views["user"])
        self.assertIn("修复导出文件名", views["user"])
        self.assertIn("调整配置格式", views["user"])

    def test_structured_editorial_fields_render_for_both_audiences(self) -> None:
        commits = [
            {
                "category": "其他变更",
                "subject": "refactor!: 调整配置格式",
                "hash": "c" * 40,
                "breaking_change": True,
                "migration_steps": "备份旧配置\n迁移到新的配置格式",
                "user_included": False,
                "references": [{"title": "迁移指南", "url": "https://example.com/migrate"}],
            }
        ]

        views = render_audience_views(
            "v2.0 发布说明",
            commits,
            include_other=False,
            user_included_item_ids=[],
        )
        developer_views = render_audience_views(
            "v2.0 发布说明",
            commits,
            user_included_item_ids=[],
        )

        self.assertIn("调整配置格式", views["user"])
        self.assertIn("破坏性变更：调整配置格式", views["user"])
        self.assertIn("1. 备份旧配置", views["user"])
        self.assertIn("2. 迁移到新的配置格式", views["user"])
        self.assertIn("[迁移指南](<https://example.com/migrate>)", views["user"])
        self.assertIn("标记：破坏性变更", developer_views["developer"])
        self.assertIn("迁移步骤：", developer_views["developer"])
        self.assertIn("1. 备份旧配置", developer_views["developer"])
        self.assertIn("[迁移指南](<https://example.com/migrate>)", developer_views["developer"])

    def test_breaking_body_is_not_repeated_and_existing_step_numbers_are_kept(self) -> None:
        commits = [
            {
                "category": "修复",
                "subject": "fix(config): 调整配置字段",
                "hash": "9" * 40,
                "breaking_change": True,
                "breaking_description": "旧配置字段已改名。",
                "body": (
                    "BREAKING CHANGE: 旧配置字段已改名。\n\n"
                    "迁移步骤：\n1) 备份旧配置。\n确认新配置已生效。"
                ),
            }
        ]
        views = render_audience_views(
            "v2.0 发布说明",
            commits,
        )

        self.assertEqual(views["user"].count("旧配置字段已改名。"), 1)
        self.assertIn("  1) 备份旧配置。", views["user"])
        self.assertIn("  2. 确认新配置已生效。", views["user"])
        self.assertNotIn("1. 1) 备份旧配置。", views["user"])
        self.assertEqual(views["developer"].count("BREAKING CHANGE: 旧配置字段已改名。"), 1)
        self.assertEqual(views["developer"].count("1) 备份旧配置。"), 1)
        self.assertEqual(views["developer"].count("确认新配置已生效。"), 1)
        self.assertIn("迁移步骤：", views["developer"])

    def test_breaking_body_keeps_unstructured_upgrade_notes(self) -> None:
        commits = [
            {
                "category": "修复",
                "subject": "fix(config): 调整配置字段",
                "hash": "8" * 40,
                "breaking_change": True,
                "breaking_description": "旧配置字段已改名。",
                "body": (
                    "升级后请重新验证导出结果。\n\n"
                    "BREAKING CHANGE: 旧配置字段已改名。\n\n"
                    "迁移步骤：\n备份旧配置。"
                ),
            }
        ]

        views = render_audience_views("v2.0 发布说明", commits)

        self.assertIn("升级后请重新验证导出结果。", views["user"])
        self.assertEqual(views["user"].count("旧配置字段已改名。"), 1)
        self.assertEqual(views["user"].count("备份旧配置。"), 1)

    def test_explicit_user_exclusion_is_respected_for_regular_items(self) -> None:
        commits = [
            {
                "category": "新增功能",
                "subject": "feat: 内部预览功能",
                "hash": "d" * 40,
                "user_included": False,
                "references": [{"title": "内部实现说明", "url": "https://example.com/internal"}],
            }
        ]

        views = render_audience_views("v2.0 发布说明", commits)

        self.assertNotIn("内部预览功能", views["user"])
        self.assertNotIn("https://example.com/internal", views["user"])
        self.assertIn("内部预览功能", views["developer"])
        self.assertIn("[内部实现说明](<https://example.com/internal>)", views["developer"])

    def test_performance_and_maintenance_categories_map_to_audience_sections(self) -> None:
        commits = [
            {
                "category": "性能优化",
                "subject": "perf: 加快搜索速度",
                "hash": "e" * 40,
            },
            {
                "category": "维护",
                "subject": "更新发布配置",
                "hash": "f" * 40,
            },
        ]

        views = render_audience_views("v2.0 发布说明", commits)

        self.assertIn("## 修复与体验优化\n\n- 加快搜索速度", views["user"])
        self.assertIn("## 其他变更\n\n- 更新发布配置", views["user"])
        self.assertIn("## 性能优化\n\n- perf: 加快搜索速度", views["developer"])
        self.assertIn("## 维护\n\n- 更新发布配置", views["developer"])

    def test_developer_view_marks_empty_included_categories(self) -> None:
        views = render_audience_views(
            "v2.0 发布说明",
            [self.commits[0]],
            include_other=False,
        )

        self.assertIn("## 新增功能\n\n- feat: 新增批量导出", views["developer"])
        self.assertIn("## 修复\n\n（本版本暂无相关变更。）", views["developer"])
        self.assertIn("## 性能优化\n\n（本版本暂无相关变更。）", views["developer"])
        self.assertIn("## 维护\n\n（本版本暂无相关变更。）", views["developer"])
        self.assertNotIn("## 其他变更", views["developer"])

    def test_selected_release_preview_omits_empty_categories_for_both_audiences(self) -> None:
        commits = [
            {
                "category": "新增功能",
                "subject": "feat: 新增批量导出",
                "hash": "a" * 40,
                "references": [{"title": "使用指南", "url": "https://example.com/export"}],
            }
        ]

        views = render_audience_views(
            "v2.0 发布说明",
            commits,
            include_empty_categories=False,
        )

        self.assertIn("## 新功能\n\n- 新增批量导出", views["user"])
        self.assertIn("## 新增功能\n\n- feat: 新增批量导出", views["developer"])
        self.assertIn("[使用指南](<https://example.com/export>)", views["user"])
        self.assertIn("[使用指南](<https://example.com/export>)", views["developer"])
        self.assertNotIn("## 修复与体验优化", views["user"])
        self.assertNotIn("## 其他变更", views["user"])
        self.assertNotIn("## 修复", views["developer"])
        self.assertNotIn("## 性能优化", views["developer"])
        self.assertNotIn("## 维护", views["developer"])
        self.assertNotIn("（本版本暂无相关变更。）", views["user"])
        self.assertNotIn("（本版本暂无相关变更。）", views["developer"])


if __name__ == "__main__":
    unittest.main()
