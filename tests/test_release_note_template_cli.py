"""Verify saved release-note templates through the public CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseNoteTemplateCliTest(unittest.TestCase):
    def _run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        return subprocess.run(
            [sys.executable, "-m", "release_notes_studio", *arguments],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def _create_repo(path: Path) -> Path:
        repo = path / "模板 CLI 测试项目"
        repo.mkdir()

        def git(*arguments: str) -> str:
            result = subprocess.run(
                ["git", *arguments],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            )
            return result.stdout.strip()

        def commit(message: str, filename: str) -> None:
            (repo / filename).write_text(message + "\n", encoding="utf-8")
            git("add", filename)
            git("commit", "-qm", message)

        git("init", "-q")
        git("config", "user.name", "模板 CLI 测试")
        git("config", "user.email", "release-template@example.invalid")
        commit("chore: 初始化项目", "README.md")
        git("tag", "v1.0.0")
        commit("feat: 新增批量导出", "feature.txt")
        commit("fix: 修复导出乱码", "fix.txt")
        commit("docs: 更新部署说明", "docs.txt")
        git("tag", "v2.0.0")
        return repo

    def _generate_release(
        self,
        repo: Path,
        output_directory: Path,
        stem: str,
        *extra_arguments: str,
    ) -> tuple[dict[str, object], str]:
        draft_path = output_directory / f"{stem}.json"
        markdown_path = output_directory / f"{stem}.md"
        result = self._run_cli(
            "release",
            "v1.0.0",
            "v2.0.0",
            "--repo",
            str(repo),
            "--project",
            "模板 CLI 测试项目",
            "--date",
            "2026-12-17",
            "--draft-output",
            str(draft_path),
            "--output",
            str(markdown_path),
            *extra_arguments,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(draft_path.read_text(encoding="utf-8"))
        return document["release_data"], markdown_path.read_text(encoding="utf-8")

    def test_save_list_and_template_reorders_release_title_and_category_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = self._create_repo(temporary_path)
            saved = self._run_cli(
                "template",
                "save",
                "团队模板",
                "--repo",
                str(repo),
                "--title-format",
                "{project} {version} 发布说明",
                "--category-order",
                "修复,新增功能,维护,其他变更",
            )
            self.assertEqual(saved.returncode, 0, saved.stderr)

            listed = self._run_cli("template", "list", "--repo", str(repo))
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn("团队模板", listed.stdout)

            release_data, markdown = self._generate_release(
                repo,
                temporary_path,
                "templated",
                "--template",
                "团队模板",
            )

            expected_title = "模板 CLI 测试项目 v2.0.0 发布说明"
            self.assertEqual(release_data["title"], expected_title)
            self.assertTrue(markdown.startswith(f"# {expected_title}\n"))
            category_positions = [
                markdown.index(f"### {category}")
                for category in ("修复", "新增功能", "维护")
            ]
            self.assertEqual(category_positions, sorted(category_positions))

    def test_explicit_title_overrides_template_and_default_without_template_is_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = self._create_repo(temporary_path)
            saved = self._run_cli(
                "template",
                "save",
                "团队模板",
                "--repo",
                str(repo),
                "--title-format",
                "{project} {version} 发布说明",
                "--category-order",
                "修复,新增功能,维护,其他变更",
            )
            self.assertEqual(saved.returncode, 0, saved.stderr)

            overridden_data, overridden_markdown = self._generate_release(
                repo,
                temporary_path,
                "overridden",
                "--template",
                "团队模板",
                "--title",
                "人工指定标题",
            )
            self.assertEqual(overridden_data["title"], "人工指定标题")
            self.assertTrue(overridden_markdown.startswith("# 人工指定标题\n"))
            template_category_positions = [
                overridden_markdown.index(f"### {category}")
                for category in ("修复", "新增功能", "维护")
            ]
            self.assertEqual(template_category_positions, sorted(template_category_positions))

            default_data, default_markdown = self._generate_release(
                repo,
                temporary_path,
                "default",
            )
            default_title = "模板 CLI 测试项目 v2.0.0 发布说明"
            self.assertEqual(default_data["title"], default_title)
            self.assertTrue(default_markdown.startswith(f"# {default_title}\n"))
            default_category_positions = [
                default_markdown.index(f"### {category}")
                for category in ("新增功能", "修复", "维护")
            ]
            self.assertEqual(default_category_positions, sorted(default_category_positions))


if __name__ == "__main__":
    unittest.main()
