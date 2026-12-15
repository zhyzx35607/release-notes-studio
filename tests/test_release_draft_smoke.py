"""真实 Git 历史到 Release Markdown 文件的精简端到端验证。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.release_draft import generate_release_draft, render_markdown
from release_notes_studio.commit_picker import list_candidates, select_commits


ROOT = Path(__file__).resolve().parents[1]


class ReleaseDraftSmokeTest(unittest.TestCase):
    def test_cli_exports_readable_release_from_multiple_commits(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args: str) -> None:
                subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-smoke@example.invalid")
            (repo / "app.py").write_text("初始版本\n", encoding="utf-8")
            git("add", "app.py")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0")

            (repo / "app.py").write_text("支持批量导出\n", encoding="utf-8")
            git("commit", "-qam", "feat: 新增批量导出")
            (repo / "app.py").write_text("支持批量导出\n修复文件名\n", encoding="utf-8")
            git("commit", "-qam", "修复导出文件名")
            (repo / "migrations").mkdir()
            (repo / "migrations" / "2026.sql").write_text("ALTER TABLE items ADD COLUMN status TEXT;\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-qm", "feat!: 更新数据库结构", "-m", "BREAKING CHANGE: 需要执行数据库迁移。")
            git("tag", "v2.0")

            output_path = temp_path / "Release.md"
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join((str(ROOT), env.get("PYTHONPATH", ""))).rstrip(os.pathsep)
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "release",
                    "v1.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                    "--project",
                    "示例项目",
                    "--date",
                    "2026-12-10",
                    "--download-url",
                    "https://example.invalid/download/v2.0",
                    "--docs-url",
                    "https://example.invalid/docs/v2.0",
                    "--thanks",
                    "感谢所有参与测试的用户。",
                    "--output",
                    str(output_path),
                ],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )

            markdown = output_path.read_text(encoding="utf-8")
            self.assertEqual(result.stdout.strip(), f"Release 草稿已导出：{output_path}")
            for expected in (
                "# 示例项目 v2.0 发布说明",
                "**发布日期：** 2026-12-10",
                "本次版本包含 3 项变更",
                "## 安装与升级提示",
                "发布前请在预发布环境完成关键流程验证。",
                "## 变更内容",
                "新增批量导出",
                "修复导出文件名",
                "更新数据库结构",
                "## ⚠️ 破坏性变更与迁移步骤",
                "### 破坏性变更",
                "- 更新数据库结构",
                "### 迁移步骤",
                "- 尚未填写经维护者确认的迁移步骤。",
                "migrations/2026.sql",
                "## 下载与文档",
                "https://example.invalid/download/v2.0",
                "https://example.invalid/docs/v2.0",
                "## 致谢",
            ):
                self.assertIn(expected, markdown)
            self.assertNotIn("检查并执行本次新增或调整的数据库迁移", markdown)

            candidates = list_candidates(repo, "v1.0", "v2.0")
            selected_commits = select_commits(candidates, [candidates[0]["hash"]])
            selected_output = temp_path / "Release-selected.md"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "release",
                    "v1.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                    "--commit",
                    candidates[0]["hash"],
                    "--output",
                    str(selected_output),
                ],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            selected_markdown = selected_output.read_text(encoding="utf-8")
            self.assertIn("本次版本包含 1 项变更", selected_markdown)
            self.assertIn("新增批量导出", selected_markdown)
            self.assertNotIn("修复导出文件名", selected_markdown)
            self.assertNotIn("更新数据库结构", selected_markdown)
            self.assertNotIn("2026.sql", selected_markdown)
            self.assertNotIn("破坏性变更与迁移步骤", selected_markdown)

            selected = generate_release_draft(
                repo,
                "v1.0",
                "v2.0",
                selected_commits=selected_commits,
            )
            self.assertIn("本次版本包含 1 项变更", selected["summary"])
            self.assertNotIn("修复导出文件名", selected["summary"])
            self.assertNotIn("更新数据库结构", selected["body"])
            self.assertNotIn("2026.sql", selected["installation"])
            self.assertNotIn("不兼容变更", selected["installation"])
            self.assertEqual(selected["installation"], "")
            self.assertFalse(any("更新数据库结构" in note for values in selected["sections"].values() for note in values))

            selected["upgrade_guide"] = {
                "steps": [
                    {
                        "title": "运行数据库迁移",
                        "description": "在维护窗口执行迁移并验证数据。",
                        "command": "python migrate.py",
                    }
                ]
            }
            manual_markdown = render_markdown(selected)
            self.assertIn("## ⚠️ 破坏性变更与迁移步骤", manual_markdown)
            self.assertIn("### 迁移步骤", manual_markdown)
            self.assertIn("1. **运行数据库迁移**", manual_markdown)
            self.assertIn("在维护窗口执行迁移并验证数据。", manual_markdown)
            self.assertIn("## 升级指南", manual_markdown)
            self.assertIn("python migrate.py", manual_markdown)


if __name__ == "__main__":
    unittest.main()
