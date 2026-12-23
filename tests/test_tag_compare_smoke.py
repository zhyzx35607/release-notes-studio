"""真实 Git 标签比较到 Release 草稿的精简端到端验证。"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release_notes_studio.release_draft import generate_release_draft
from release_notes_studio.tag_compare import compare_refs, list_refs


ROOT = Path(__file__).resolve().parents[1]


class TagCompareSmokeTest(unittest.TestCase):
    def test_compares_two_real_tags_and_generates_draft(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            repo = Path(temporary_directory) / "标签比较示例"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True,
                    capture_output=True, text=True,
                )
                return result.stdout.strip()

            git("init", "-q")
            git("config", "user.name", "发布验证者")
            git("config", "user.email", "tag-compare@example.invalid")
            (repo / "app.py").write_text("初始版本\n", encoding="utf-8")
            git("add", "app.py")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0")

            (repo / "app.py").write_text("支持标签比较\n", encoding="utf-8")
            git("commit", "-qam", "feat: 新增标签比较")
            (repo / "docs").mkdir()
            (repo / "docs" / "usage.md").write_text("使用比较结果生成草稿。\n", encoding="utf-8")
            git("add", "docs/usage.md")
            git("commit", "-qm", "docs: 补充比较用法")
            git("tag", "v2.0")

            refs = list_refs(repo)
            ref_names = {
                item.get("name", item) if isinstance(item, dict) else item
                for item in refs
            }
            self.assertTrue({"v1.0", "v2.0"}.issubset(ref_names))

            comparison = compare_refs(repo, "v1.0", "v2.0")
            self.assertEqual(comparison["from_ref"], "v1.0")
            self.assertEqual(comparison["to_ref"], "v2.0")
            self.assertEqual(len(comparison["commits"]), 2)
            self.assertEqual(
                {commit["author"] for commit in comparison["commits"]},
                {"发布验证者"},
            )
            changed_paths = {
                item["path"] if isinstance(item, dict) else item
                for item in comparison["files"]
            }
            self.assertEqual(changed_paths, {"app.py", "docs/usage.md"})

            draft = generate_release_draft(
                repo,
                "v1.0",
                "v2.0",
                selected_commits=comparison["commits"],
            )
            self.assertIn("新增标签比较", draft["body"])
            self.assertIn("补充比较用法", draft["body"])
            self.assertIn("本次版本包含 2 项变更", draft["summary"])

            output_path = Path(temporary_directory) / "版本说明.md"
            cli = subprocess.run(
                [
                    sys.executable, "-m", "release_notes_studio", "compare",
                    "v1.0", "v2.0", "--repo", str(repo), "--draft",
                    "--draft-output", str(output_path),
                ],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("版本说明草稿已生成", cli.stdout)
            cli_markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("新增标签比较", cli_markdown)
            self.assertIn("补充比较用法", cli_markdown)

    def test_empty_range_can_be_previewed_but_not_generated_as_a_draft(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "empty-range"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True,
                    capture_output=True, text=True,
                )
                return result.stdout.strip()

            git("init", "-q")
            git("config", "user.name", "发布验证者")
            git("config", "user.email", "tag-compare@example.invalid")
            (repo / "app.py").write_text("初始版本\n", encoding="utf-8")
            git("add", "app.py")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0")

            comparison = subprocess.run(
                [
                    sys.executable, "-m", "release_notes_studio", "compare",
                    "v1.0", "v1.0", "--repo", str(repo),
                ],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("此范围内没有提交", comparison.stdout)
            self.assertIn("此范围内没有变更文件", comparison.stdout)

            output_path = Path(temporary_directory) / "empty-release.md"
            draft = subprocess.run(
                [
                    sys.executable, "-m", "release_notes_studio", "compare",
                    "v1.0", "v1.0", "--repo", str(repo), "--draft",
                    "--draft-output", str(output_path),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(draft.returncode, 2)
            self.assertIn("没有变更提交", draft.stderr)
            self.assertFalse(output_path.exists())

    def test_invalid_cli_reference_shows_available_refs_and_compare_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "invalid-reference"
            repo.mkdir()

            def git(*arguments: str) -> None:
                subprocess.run(
                    ["git", *arguments], cwd=repo, check=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )

            git("init", "-q")
            git("config", "user.name", "发布验证者")
            git("config", "user.email", "tag-compare@example.invalid")
            (repo / "app.py").write_text("初始版本\n", encoding="utf-8")
            git("add", "app.py")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0")
            (repo / "app.py").write_text("更新版本\n", encoding="utf-8")
            git("commit", "-qam", "feat: 更新应用")
            git("tag", "v2.0")

            result = subprocess.run(
                [
                    sys.executable, "-m", "release_notes_studio", "compare",
                    "v1.0", "拼错的版本", "--repo", str(repo),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 2)
            self.assertIn("无法在仓库中解析版本", result.stderr)
            self.assertIn("当前仓库可用引用", result.stderr)
            self.assertIn("refs/tags/v1.0", result.stderr)
            self.assertIn("refs/tags/v2.0", result.stderr)
            self.assertIn("release-notes-studio compare START_REF TARGET_REF", result.stderr)


if __name__ == "__main__":
    unittest.main()
