"""提交范围草稿 CLI 的真实 Git 仓库端到端验证。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CommitRangeDraftSmokeTest(unittest.TestCase):
    def test_cli_applies_edits_merges_duplicates_and_rejects_unknown_hashes(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "repository"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(message: str) -> str:
                (repo / "README.md").write_text(message + "\n", encoding="utf-8")
                git("add", "README.md")
                git("commit", "-qm", message)
                return git("rev-parse", "HEAD")

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "draft-range@example.invalid")
            commit("初始化项目")
            git("tag", "v1.0")
            first_hash = commit("feat: 第一项功能")
            second_hash = commit("fix: 第二项修复")
            hidden_hash = commit("fix: 隐藏此修复")
            git("tag", "v2.0")

            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            output_path = temp_path / "RELEASE.md"
            command = [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--title",
                "版本 2.0",
                "--entry",
                f"{first_hash}=重复功能",
                "--entry",
                f"{second_hash}=重复功能",
                "--category",
                f"{first_hash}=新增功能",
                "--category",
                f"{second_hash}=新增功能",
                "--hide",
                hidden_hash,
                "--merge-duplicates",
                "--output",
                str(output_path),
            ]
            result = subprocess.run(
                command, cwd=ROOT, env=env, capture_output=True, text=True
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("# 版本 2.0", markdown)
            self.assertIn("## 新增功能\n\n- 重复功能（提交：", markdown)
            self.assertEqual(markdown.count("- 重复功能"), 1)
            self.assertIn(f"`{first_hash}`", markdown)
            self.assertIn(f"`{second_hash}`", markdown)
            self.assertNotIn("隐藏此修复", markdown)
            self.assertNotIn(hidden_hash, markdown)

            output_path.write_text("原有草稿内容\n", encoding="utf-8")
            refused_overwrite = subprocess.run(
                command, cwd=ROOT, env=env, capture_output=True, text=True
            )
            self.assertEqual(refused_overwrite.returncode, 2)
            self.assertIn("草稿文件已存在，未覆盖", refused_overwrite.stderr)
            self.assertEqual(output_path.read_text(encoding="utf-8"), "原有草稿内容\n")

            unknown_hash = "f" * 40
            rejected = subprocess.run(
                command[:-3] + ["--hide", unknown_hash],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("当前 Git 版本范围之外", rejected.stderr)

            empty = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    "v2.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(empty.returncode, 0, empty.stderr)
            self.assertIn("没有提交，未生成草稿", empty.stderr)

            invalid = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    "不存在的版本",
                    "v2.0",
                    "--repo",
                    str(repo),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(invalid.returncode, 2)
            self.assertIn("无法在仓库中解析版本", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
