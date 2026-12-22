"""真实 Git 版本范围上的用户版、开发者版稿件 CLI 冒烟验证。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AudienceVariantsSmokeTest(unittest.TestCase):
    def test_cli_generates_edits_preserves_previews_and_exports_both_variants(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp = Path(temporary_directory)
            repo = temp / "示例项目"
            repo.mkdir()

            def git(*args: str) -> None:
                subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )

            git("init", "-q")
            git("config", "user.name", "版本说明冒烟测试")
            git("config", "user.email", "smoke")
            source = repo / "src" / "模块说明.py"
            source.parent.mkdir()
            source.write_text("初始内容\n", encoding="utf-8")
            git("add", "src/模块说明.py")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0.0")

            source.write_text("初始内容\n支持按状态筛选\n", encoding="utf-8")
            git("commit", "-qam", "feat: 新增状态筛选")
            source.write_text("初始内容\n支持按状态筛选\n导出保留换行\n", encoding="utf-8")
            git("commit", "-qam", "修复导出换行", "-m", "升级前请迁移旧配置。")
            source.write_text("初始内容\n支持按状态筛选\n导出保留换行\n拆分 renderer 模块\n", encoding="utf-8")
            git("commit", "-qam", "refactor: 拆分 renderer 模块")
            source.write_text(
                "初始内容\n支持按状态筛选\n导出保留换行\n拆分 renderer 模块\n配置格式升级\n",
                encoding="utf-8",
            )
            git("commit", "-qam", "feat!: 升级配置格式")
            git("tag", "v2.0.0")

            workspace = temp / "版本草稿"
            export_dir = temp / "导出"
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part
            )

            def run(*arguments: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "release_notes_studio",
                        "audiences",
                        "v1.0.0",
                        "v2.0.0",
                        "--repo",
                        str(repo),
                        "--workspace",
                        str(workspace),
                        *arguments,
                    ],
                    cwd=ROOT,
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            preview = run("--preview", "both", "--export-dir", str(export_dir))
            user_path = workspace / "user.md"
            developer_path = workspace / "developer.md"
            user_markdown = user_path.read_text(encoding="utf-8")
            developer_markdown = developer_path.read_text(encoding="utf-8")
            self.assertNotEqual(user_markdown, developer_markdown)
            self.assertIn("新增状态筛选", user_markdown)
            self.assertNotIn("renderer 模块", user_markdown)
            self.assertIn("renderer 模块", developer_markdown)
            self.assertIn("升级前请迁移旧配置。", developer_markdown)
            self.assertIn(user_markdown, preview.stdout)
            self.assertIn(developer_markdown, preview.stdout)
            self.assertEqual((export_dir / "user.md").read_text(encoding="utf-8"), user_markdown)
            self.assertEqual((export_dir / "developer.md").read_text(encoding="utf-8"), developer_markdown)

            state_path = workspace / "draft.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            editorial_commit = next(
                commit for commit in state["commits"] if commit["subject"] == "feat: 新增状态筛选"
            )
            editorial_commit.update(
                {
                    "breaking_change": True,
                    "migration_steps": "备份筛选设置\n重新配置状态筛选",
                    "user_included": False,
                    "references": [{"title": "迁移指南", "url": "https://example.com/migrate"}],
                }
            )
            detected_breaking_commit = next(
                commit for commit in state["commits"] if commit["subject"] == "feat!: 升级配置格式"
            )
            self.assertTrue(detected_breaking_commit["breaking_change"])
            detected_breaking_commit["breaking_change"] = False
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            run("--regenerate")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            editorial_commit = next(
                commit for commit in state["commits"] if commit["subject"] == "feat: 新增状态筛选"
            )
            self.assertTrue(editorial_commit["breaking_change"])
            self.assertEqual(editorial_commit["migration_steps"], "备份筛选设置\n重新配置状态筛选")
            self.assertFalse(editorial_commit["user_included"])
            self.assertEqual(editorial_commit["references"][0]["title"], "迁移指南")
            detected_breaking_commit = next(
                commit for commit in state["commits"] if commit["subject"] == "feat!: 升级配置格式"
            )
            self.assertTrue(detected_breaking_commit["breaking_change"])
            user_markdown = user_path.read_text(encoding="utf-8")
            developer_markdown = developer_path.read_text(encoding="utf-8")
            self.assertIn("破坏性变更：新增状态筛选", user_markdown)
            self.assertIn("2. 重新配置状态筛选", user_markdown)
            self.assertIn("标记：破坏性变更", developer_markdown)
            self.assertIn("[迁移指南](<https://example.com/migrate>)", developer_markdown)

            edited_user = user_markdown + "\n\n用户专属编辑。\n"
            edited_developer = developer_markdown + "\n\n开发者专属兼容说明。\n"
            user_path.write_text(edited_user, encoding="utf-8")
            developer_path.write_text(edited_developer, encoding="utf-8")

            regenerated = run("--regenerate", "--preview", "user", "--export-dir", str(export_dir))
            self.assertIn("用户专属编辑。", regenerated.stdout)
            self.assertNotIn("开发者专属兼容说明。", regenerated.stdout)
            self.assertEqual(user_path.read_text(encoding="utf-8"), edited_user)
            self.assertEqual(developer_path.read_text(encoding="utf-8"), edited_developer)
            self.assertEqual((export_dir / "user.md").read_text(encoding="utf-8"), edited_user)
            self.assertEqual((export_dir / "developer.md").read_text(encoding="utf-8"), edited_developer)

    def test_regenerate_restores_saved_markdowns_when_files_are_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp = Path(temporary_directory)
            repo = temp / "示例项目"
            repo.mkdir()

            def git(*args: str) -> None:
                subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )

            git("init", "-q")
            git("config", "user.name", "版本说明持久化测试")
            git("config", "user.email", "persistence-smoke")
            source = repo / "src" / "配置.py"
            source.parent.mkdir()
            source.write_text("初始配置\n", encoding="utf-8")
            git("add", "src/配置.py")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0.0")
            source.write_text("初始配置\n支持新配置格式\n", encoding="utf-8")
            git("commit", "-qam", "feat: 支持新配置格式")
            git("tag", "v2.0.0")

            workspace = temp / "版本草稿"
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part
            )

            def run(*arguments: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "release_notes_studio",
                        "audiences",
                        "v1.0.0",
                        "v2.0.0",
                        "--repo",
                        str(repo),
                        "--workspace",
                        str(workspace),
                        *arguments,
                    ],
                    cwd=ROOT,
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            run()
            state_path = workspace / "draft.json"
            user_path = workspace / "user.md"
            developer_path = workspace / "developer.md"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            original_user = state["markdowns"]["user"]
            original_developer = state["markdowns"]["developer"]
            state["markdowns"]["user"] = original_user + "\n\n用户专属编辑。\n"
            commit = state["commits"][0]
            commit["breaking_change"] = True
            commit["migration_steps"] = "备份旧配置\n重新生成配置"
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            user_path.unlink()
            developer_path.unlink()

            run("--regenerate")

            self.assertEqual(user_path.read_text(encoding="utf-8"), state["markdowns"]["user"])
            refreshed_developer = developer_path.read_text(encoding="utf-8")
            self.assertNotEqual(refreshed_developer, original_developer)
            self.assertIn("标记：破坏性变更", refreshed_developer)
            self.assertIn("1. 备份旧配置", refreshed_developer)
            self.assertIn("2. 重新生成配置", refreshed_developer)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["markdowns"]["user"], state["markdowns"]["user"])
            self.assertEqual(saved["markdowns"]["developer"], refreshed_developer)


if __name__ == "__main__":
    unittest.main()
