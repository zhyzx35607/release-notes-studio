"""版本说明草稿转换为 CHANGELOG 的精简端到端冒烟验证。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.changelog_export import parse_draft


ROOT = Path(__file__).resolve().parents[1]


class ChangelogExportSmokeTest(unittest.TestCase):
    """通过真实命令行入口转换两个版本草稿并检查导出文件。"""

    def test_cli_converts_two_drafts_and_writes_standard_changelog(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            workdir = Path(temporary_directory)
            drafts = workdir / "草稿"
            drafts.mkdir()
            (drafts / "v1.0.0.md").write_text(
                """# v1.0.0 - 2026-01-15

## 新增

- feat: 支持批量导入

## 修复

- fix: 修复导入编码
""",
                encoding="utf-8",
            )
            (drafts / "v1.2.0.md").write_text(
                """# v1.2.0 - 2026-03-20

## Added

- 新增离线预览

## Changed

- 改进导出速度
""",
                encoding="utf-8",
            )
            output = workdir / "导出" / "CHANGELOG.md"
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "changelog-export",
                    str(drafts),
                    "--title",
                    "示例项目更新日志",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )

            self.assertIn("CHANGELOG 已导出", result.stdout)
            markdown = output.read_text(encoding="utf-8")
            self.assertTrue(markdown.startswith("# 示例项目更新日志\n"))
            self.assertLess(markdown.index("## [1.2.0] - 2026-03-20"), markdown.index("## [1.0.0] - 2026-01-15"))
            self.assertIn("### Added\n\n- 新增离线预览", markdown)
            self.assertIn("### Changed\n\n- 改进导出速度", markdown)
            self.assertIn("### Fixed\n\n- 修复导入编码", markdown)
            self.assertIn("### Added\n\n- 支持批量导入", markdown)
            self.assertNotIn("feat:", markdown)
            self.assertNotIn("fix:", markdown)

    def test_cli_sorts_unreleased_and_numeric_versions_without_modifying_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            workdir = Path(temporary_directory)
            drafts = workdir / "草稿"
            drafts.mkdir()
            draft_contents = {
                "00-lower.md": (
                    "# 1.2.0 - 2026-02-01\r\n\r\n## Added\r\n\r\n- 1.2.0 条目\r\n"
                ),
                "01-unreleased.md": (
                    "# Unreleased - 2026-05-01\n\n## Added\n\n- 未发布条目\n"
                ),
                "02-ten.md": (
                    "# 1.10.0 - 2026-03-01\n\n## Added\n\n- 1.10.0 条目\n"
                ),
                "03-major.md": (
                    "# 2.0.0 - 2026-04-01\n\n## Added\n\n- 2.0.0 条目\n"
                ),
            }
            for name, content in draft_contents.items():
                (drafts / name).write_bytes(content.encode("utf-8"))
            source_bytes = {
                path: path.read_bytes()
                for path in drafts.iterdir()
            }
            output = workdir / "CHANGELOG.md"
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "changelog-export",
                    str(drafts),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )

            self.assertIn("CHANGELOG 已导出", result.stdout)
            markdown = output.read_text(encoding="utf-8")
            headers = [
                "## [Unreleased] - 2026-05-01",
                "## [2.0.0] - 2026-04-01",
                "## [1.10.0] - 2026-03-01",
                "## [1.2.0] - 2026-02-01",
            ]
            positions = [markdown.index(header) for header in headers]
            self.assertEqual(positions, sorted(positions))
            for item in ("未发布条目", "2.0.0 条目", "1.10.0 条目", "1.2.0 条目"):
                self.assertIn(f"- {item}", markdown)
            self.assertEqual(
                {path: path.read_bytes() for path in drafts.iterdir()},
                source_bytes,
            )

    def test_indented_metadata_after_bullet_is_not_exported_as_an_item(self) -> None:
        draft = parse_draft(
            """# v2.0.0 - 2026-04-01

## Added

- 支持导入
  模块：导入
  文件：`src/importer.py`
"""
        )

        self.assertEqual(draft.sections["Added"], ("支持导入",))


if __name__ == "__main__":
    unittest.main()
