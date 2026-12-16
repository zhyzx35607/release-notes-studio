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


if __name__ == "__main__":
    unittest.main()
