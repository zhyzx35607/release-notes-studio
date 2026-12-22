"""验证真实 Git 范围的作者聚合与 CLI Release 致谢导出。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.contributor_credits import list_contributors


ROOT = Path(__file__).resolve().parents[1]


class ContributorCreditsSmokeTest(unittest.TestCase):
    def test_cli_exports_credits_only_for_authors_in_release_range(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp = Path(temporary_directory)
            repo = temp / "示例项目"
            repo.mkdir()

            def git(*args: str, author: str | None = None) -> None:
                env = os.environ.copy()
                if author:
                    env.update({"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": f"{author}@example.invalid"})
                subprocess.run(
                    ["git", *args], cwd=repo, env=env, check=True,
                    capture_output=True, text=True,
                )

            git("init", "-q")
            git("config", "user.name", "提交者配置")
            git("config", "user.email", "committer@example.invalid")

            source = repo / "src" / "export.py"
            source.parent.mkdir()
            source.write_text("初始版本\n", encoding="utf-8")
            git("add", "src/export.py")
            git("commit", "-qm", "建立基线", author="基线作者")
            git("tag", "v1.0.0")

            source.write_text("新增导出功能\n", encoding="utf-8")
            git("commit", "-qam", "feat: 新增导出", author="王明")
            source.write_text("修复导出路径\n", encoding="utf-8")
            git("commit", "-qam", "fix: 修复导出路径", author="陈青")
            guide = repo / "docs" / "guide.md"
            guide.parent.mkdir()
            guide.write_text("导出使用说明\n", encoding="utf-8")
            git("add", "docs/guide.md")
            git("commit", "-qm", "docs: 补充使用说明", author="王明")
            git("tag", "v2.0.0")

            source.write_text("下一版本内容\n", encoding="utf-8")
            git("commit", "-qam", "chore: 下一版本变更", author="范围外作者")

            contributors = list_contributors(repo, "v1.0.0", "v2.0.0")
            by_author = {item["author"]: item for item in contributors}
            self.assertEqual(set(by_author), {"王明", "陈青"})
            self.assertEqual(by_author["王明"]["commit_count"], 2)
            self.assertEqual(by_author["陈青"]["commit_count"], 1)
            self.assertEqual(by_author["王明"]["files"], ["docs/guide.md", "src/export.py"])
            self.assertEqual(by_author["陈青"]["files"], ["src/export.py"])

            output_path = temp / "Release.md"
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part
            )
            result = subprocess.run(
                [
                    sys.executable, "-m", "release_notes_studio", "release",
                    "v1.0.0", "v2.0.0", "--repo", str(repo),
                    "--contributor-credits", "--output", str(output_path),
                ],
                cwd=repo, env=env, check=True, capture_output=True, text=True,
            )
            markdown = output_path.read_text(encoding="utf-8")
            self.assertTrue(
                result.stdout.startswith(f"Release 草稿已导出：{output_path}\n文件变更概览\n"),
                result.stdout,
            )
            self.assertIn("## 致谢\n\n感谢王明、陈青对本次版本的贡献。", markdown)
            self.assertNotIn("基线作者", markdown)
            self.assertNotIn("范围外作者", markdown)
            self.assertIn("新增导出", markdown)
            self.assertIn("修复导出路径", markdown)
            self.assertIn("补充使用说明", markdown)
            self.assertNotIn("下一版本变更", markdown)


if __name__ == "__main__":
    unittest.main()
