"""真实 Git 历史到 Release Markdown 文件的精简端到端验证。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.release_draft import generate_release_draft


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
                "本次版本包含 2 项变更",
                "## 安装与升级提示",
                "## 变更内容",
                "新增批量导出",
                "修复导出文件名",
                "## 下载与文档",
                "https://example.invalid/download/v2.0",
                "https://example.invalid/docs/v2.0",
                "## 致谢",
            ):
                self.assertIn(expected, markdown)

            selected = generate_release_draft(
                repo,
                "v1.0",
                "v2.0",
                selected_commits=[{"subject": "feat: 新增批量导出"}],
            )
            self.assertIn("本次版本包含 1 项变更", selected["summary"])
            self.assertNotIn("修复导出文件名", selected["summary"])


if __name__ == "__main__":
    unittest.main()
