"""CHANGELOG 版本范围和分类筛选测试。"""

from __future__ import annotations

import unittest

from release_notes_studio.changelog import filter_changelog


CHANGELOG = """# 更新日志

## [2.0.0] - 2026-12-20

### Added

- 新增批量导入

### Fixed

- 修复导出问题

### Changed

- 调整设置页

## [1.5.0] - 2026-12-10

### 新增功能

- 新增离线预览

## [1.0.0] - 2026-11-30

### Security

- 更新安全补丁
"""


class ChangelogFilterTests(unittest.TestCase):
    def test_inclusive_version_range_and_categories_keep_original_content(self) -> None:
        filtered = filter_changelog(
            CHANGELOG,
            from_version="v2.0.0",
            to_version="1.5.0",
            sections=["Added", "修复"],
        )

        self.assertIn("## [2.0.0] - 2026-12-20", filtered)
        self.assertIn("## [1.5.0] - 2026-12-10", filtered)
        self.assertIn("- 新增批量导入", filtered)
        self.assertIn("- 修复导出问题", filtered)
        self.assertIn("- 新增离线预览", filtered)
        self.assertNotIn("## [1.0.0]", filtered)
        self.assertNotIn("- 调整设置页", filtered)

    def test_omitted_section_filter_keeps_all_content(self) -> None:
        filtered = filter_changelog(CHANGELOG, to_version="1.5.0")

        self.assertIn("- 新增批量导入", filtered)
        self.assertIn("- 调整设置页", filtered)
        self.assertNotIn("## [1.0.0]", filtered)

    def test_missing_or_reversed_versions_raise_clear_errors(self) -> None:
        with self.assertRaisesRegex(ValueError, "不在 CHANGELOG 中"):
            filter_changelog(CHANGELOG, from_version="3.0.0")
        with self.assertRaisesRegex(ValueError, "按 CHANGELOG 当前顺序"):
            filter_changelog(CHANGELOG, from_version="1.5.0", to_version="2.0.0")

    def test_no_matching_category_returns_empty_markdown(self) -> None:
        filtered = filter_changelog(
            CHANGELOG,
            from_version="1.0.0",
            to_version="1.0.0",
            sections=["Added"],
        )

        self.assertEqual(filtered, "")

    def test_unknown_category_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "未知分类"):
            filter_changelog(CHANGELOG, sections=["Miscellaneous"])


if __name__ == "__main__":
    unittest.main()
