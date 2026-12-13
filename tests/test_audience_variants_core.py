"""Focused tests for audience-variant generation and edit preservation."""

from __future__ import annotations

import unittest

from release_notes_studio.audience_variants import generate_variants, merge_variant_edits


class AudienceVariantsCoreTest(unittest.TestCase):
    def test_generate_variants_renders_distinct_audiences(self) -> None:
        commits = [
            {
                "category": "新增功能",
                "subject": "feat: 新增状态筛选",
                "hash": "abcdef123456",
                "files": ["src/filter.py"],
            },
            {
                "category": "其他变更",
                "subject": "refactor: 拆分 renderer 模块",
                "hash": "123456abcdef",
                "files": ["src/renderer.py"],
            },
        ]

        variants = generate_variants("v2.0.0 发布说明", commits, release_date="2026-12-13")

        self.assertEqual(set(variants), {"user", "developer"})
        self.assertIn("新增状态筛选", variants["user"])
        self.assertNotIn("renderer 模块", variants["user"])
        self.assertIn("renderer 模块", variants["developer"])
        self.assertIn("发布日期：2026-12-13", variants["developer"])

    def test_merge_refreshes_unedited_variants_and_preserves_edits(self) -> None:
        old_generated = {"user": "old user", "developer": "old developer"}
        generated = {"user": "new user", "developer": "new developer"}
        previous = {"user": old_generated["user"], "developer": "edited developer"}

        variants = merge_variant_edits(generated, previous, old_generated)

        self.assertEqual(variants, {"user": "new user", "developer": "edited developer"})

    def test_merge_preserves_legacy_edits_without_a_baseline(self) -> None:
        generated = {"user": "new user", "developer": "new developer"}

        variants = merge_variant_edits(generated, {"user": "legacy user"})

        self.assertEqual(variants, {"user": "legacy user", "developer": "new developer"})

    def test_merge_preserves_intentionally_blank_edits(self) -> None:
        generated = {"user": "new user", "developer": "new developer"}
        old_generated = {"user": "old user", "developer": "old developer"}

        variants = merge_variant_edits(
            generated,
            {"user": "", "developer": " \n"},
            old_generated,
        )

        self.assertEqual(variants, {"user": "", "developer": " \n"})


if __name__ == "__main__":
    unittest.main()
