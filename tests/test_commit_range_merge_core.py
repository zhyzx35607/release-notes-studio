"""Core tests for combining related commit-range draft entries."""

from __future__ import annotations

import copy
import unittest

from release_notes_studio.commit_range_draft import apply_edits
from release_notes_studio.commit_range_draft.core import merge_entries


class CommitRangeMergeCoreTest(unittest.TestCase):
    def setUp(self):
        self.original_entries = [
            {
                "hash": "a" * 40,
                "short_hash": "aaaaaaa",
                "subject": "feat: 增加离线缓存",
                "title": "增加离线缓存",
                "category": "新增功能",
                "hidden": False,
                "author": "Alice",
                "date": "2026-12-01",
                "breaking_change": False,
                "migration_steps": "先清理旧缓存",
            },
            {
                "hash": "b" * 40,
                "short_hash": "bbbbbbb",
                "subject": "fix: 修复会话续期",
                "title": "修复会话续期",
                "category": "修复",
                "hidden": False,
                "author": "Bob",
                "date": "2026-12-02",
                "breaking_change": False,
                "migration_steps": "不要丢弃此处的换行\n检查兼容配置",
            },
            {
                "hash": "c" * 40,
                "short_hash": "ccccccc",
                "subject": "feat: 支持缓存预热",
                "title": "支持缓存预热",
                "category": "新增功能",
                "hidden": True,
                "author": "Carol",
                "date": "2026-12-03",
                "breaking_change": True,
                "migration_steps": "先清理旧缓存",
            },
        ]

    def test_merge_replaces_selected_entries_at_earliest_position_and_keeps_sources(self):
        before = copy.deepcopy(self.original_entries)

        merged_layout = merge_entries(
            self.original_entries,
            ["c" * 40, "a" * 40],
            "统一缓存更新",
            summary="两个缓存改进一起说明。",
        )

        self.assertEqual([entry["hash"] for entry in merged_layout], ["a" * 40, "b" * 40])
        merged = merged_layout[0]
        untouched = merged_layout[1]
        self.assertTrue(merged["id"].startswith("merge:"))
        self.assertEqual(merged["source_hashes"], ["a" * 40, "c" * 40])
        self.assertEqual(merged["source_subjects"], [
            "feat: 增加离线缓存",
            "feat: 支持缓存预热",
        ])
        self.assertEqual(merged["title"], "统一缓存更新")
        self.assertEqual(merged["summary"], "两个缓存改进一起说明。")
        self.assertEqual(merged["category"], "新增功能")
        self.assertEqual(merged["author"], "Alice")
        self.assertEqual(merged["date"], "2026-12-01")
        self.assertEqual(merged["short_hash"], "aaaaaaa")
        self.assertFalse(merged["hidden"])
        self.assertTrue(merged["breaking_change"])
        self.assertEqual(
            merged["migration_steps"],
            "先清理旧缓存\n\n---\n\n先清理旧缓存",
        )
        self.assertEqual(untouched, self.original_entries[1])
        self.assertEqual(self.original_entries, before)

    def test_apply_edits_accepts_merged_row_and_preserves_edited_text_and_layout(self):
        merged_layout = merge_entries(
            self.original_entries,
            ["a" * 40, "c" * 40],
            "缓存变更",
            summary="合并摘要",
        )
        edited_group = {
            **merged_layout[0],
            "title": "审阅后的缓存说明",
            "summary": "人工编辑后的摘要",
            "migration_steps": "人工编辑后的迁移步骤",
        }
        edited_untouched = {
            **merged_layout[1],
            "title": "修复会话续期文案",
        }

        applied = apply_edits(self.original_entries, [edited_untouched, edited_group])

        self.assertEqual([entry["hash"] for entry in applied], ["a" * 40, "b" * 40])
        self.assertEqual(applied[0]["id"], merged_layout[0]["id"])
        self.assertEqual(applied[0]["source_hashes"], ["a" * 40, "c" * 40])
        self.assertEqual(applied[0]["source_subjects"], [
            "feat: 增加离线缓存",
            "feat: 支持缓存预热",
        ])
        self.assertEqual(applied[0]["title"], "审阅后的缓存说明")
        self.assertEqual(applied[0]["summary"], "人工编辑后的摘要")
        self.assertEqual(applied[0]["migration_steps"], "人工编辑后的迁移步骤")
        self.assertEqual(applied[1]["title"], "修复会话续期文案")

    def test_nested_merge_flattens_sources_and_apply_edits_restores_canonical_order(self):
        original_entries = [
            *self.original_entries,
            {
                "hash": "d" * 40,
                "short_hash": "ddddddd",
                "subject": "fix: 修复缓存并发问题",
                "title": "修复缓存并发问题",
                "category": "修复",
                "hidden": False,
                "author": "Dana",
                "date": "2026-12-04",
                "breaking_change": False,
                "migration_steps": "",
            },
        ]
        first_merge = merge_entries(
            original_entries,
            ["b" * 40, "c" * 40],
            "会话与缓存更新",
        )
        nested_merge = merge_entries(
            first_merge,
            ["d" * 40, "b" * 40],
            "统一稳定性更新",
        )

        self.assertEqual([entry["hash"] for entry in nested_merge], ["a" * 40, "b" * 40])
        self.assertEqual(
            nested_merge[1]["source_hashes"],
            ["b" * 40, "c" * 40, "d" * 40],
        )

        applied = apply_edits(
            original_entries,
            [nested_merge[1], nested_merge[0]],
        )

        self.assertEqual([entry["hash"] for entry in applied], ["a" * 40, "b" * 40])
        self.assertEqual(applied[1]["source_hashes"], ["b" * 40, "c" * 40, "d" * 40])

    def test_apply_edits_rejects_missing_duplicate_and_forged_source_hashes(self):
        merged_layout = merge_entries(
            self.original_entries,
            ["a" * 40, "c" * 40],
            "缓存变更",
        )
        merged = merged_layout[0]
        untouched = merged_layout[1]

        with self.assertRaises(ValueError):
            apply_edits(self.original_entries, [merged])

        with self.assertRaises(ValueError):
            apply_edits(self.original_entries, [merged, untouched, self.original_entries[2]])

        forged = {**merged, "source_hashes": ["a" * 40, "f" * 40]}
        with self.assertRaises(ValueError):
            apply_edits(self.original_entries, [forged, untouched])


if __name__ == "__main__":
    unittest.main()
