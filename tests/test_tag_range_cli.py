"""端到端验证通过两个 Git 标签生成发布说明草稿。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TagRangeCliTest(unittest.TestCase):
    def _create_tagged_repository(self, parent: Path) -> Path:
        repo = parent / "repo"
        repo.mkdir()

        def git(*arguments: str) -> str:
            result = subprocess.run(
                ["git", *arguments], cwd=repo, check=True, capture_output=True, text=True
            )
            return result.stdout.strip()

        def commit(message: str) -> None:
            (repo / "README.md").write_text(message + "\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-qm", message)

        git("init", "-q")
        git("config", "user.name", "标签范围测试")
        git("config", "user.email", "tag-range@example.invalid")
        commit("初始化项目")
        git("tag", "v1.0")
        commit("新增待编辑功能")
        git("tag", "v2.0")
        return repo

    def _cli_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            (str(ROOT), environment.get("PYTHONPATH", ""))
        ).rstrip(os.pathsep)
        return environment

    def test_unreadable_repository_has_a_chinese_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            non_repository = temporary_path / "not-a-repository"
            non_repository.mkdir()
            missing_repository = temporary_path / "missing-repository"

            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            environment["GIT_CEILING_DIRECTORIES"] = str(temporary_path)
            for repo in (non_repository, missing_repository):
                with self.subTest(repo=repo):
                    result = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "release_notes_studio",
                            "draft-range",
                            "v1.0",
                            "v2.0",
                            "--repo",
                            str(repo),
                        ],
                        cwd=ROOT,
                        env=environment,
                        capture_output=True,
                        text=True,
                    )

                    self.assertEqual(result.returncode, 2)
                    self.assertIn("错误：无法读取 Git 仓库", result.stderr)
                    self.assertNotIn("无法在仓库中解析版本", result.stderr)

    def test_draft_range_output_file_matches_preview_and_can_be_edited(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = self._create_tagged_repository(temporary_path)
            environment = self._cli_environment()
            command = [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
            ]

            preview = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(preview.returncode, 0, preview.stderr)

            output_path = temporary_path / "发布说明.md"
            saved = subprocess.run(
                [*command, "--output-file", str(output_path)],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
            )

            self.assertEqual(saved.returncode, 0, saved.stderr)
            self.assertIn("发布说明草稿已导出", saved.stdout)
            markdown = output_path.read_text(encoding="utf-8")
            self.assertEqual(markdown, preview.stdout)
            self.assertIn("新增待编辑功能", markdown)

            edited_markdown = markdown.replace("新增待编辑功能", "人工修订功能", 1)
            output_path.write_text(edited_markdown, encoding="utf-8")
            self.assertEqual(output_path.read_text(encoding="utf-8"), edited_markdown)

    def test_draft_range_output_file_reports_invalid_destination_in_chinese(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = self._create_tagged_repository(temporary_path)
            parent_file = temporary_path / "不是目录"
            parent_file.write_text("保留原内容\n", encoding="utf-8")
            output_path = parent_file / "发布说明.md"

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    "v1.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                    "--output-file",
                    str(output_path),
                ],
                cwd=ROOT,
                env=self._cli_environment(),
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 2)
            self.assertIn("错误：", result.stderr)
            self.assertIn("无法创建草稿输出", result.stderr)
            self.assertIn(str(parent_file), result.stderr)
            self.assertFalse(output_path.exists())
            self.assertEqual(parent_file.read_text(encoding="utf-8"), "保留原内容\n")

    def test_empty_draft_range_output_file_shows_hint_without_creating_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = self._create_tagged_repository(temporary_path)
            output_path = temporary_path / "空范围.md"

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    "v1.0",
                    "v1.0",
                    "--repo",
                    str(repo),
                    "--output-file",
                    str(output_path),
                ],
                cwd=ROOT,
                env=self._cli_environment(),
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("提示：", result.stderr)
            self.assertIn("没有提交", result.stderr)
            self.assertIn("未生成草稿", result.stderr)
            self.assertFalse(output_path.exists())

    def test_tag_range_alias_generates_draft_with_traceable_commit_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            repo = temporary_path / "repo"
            repo.mkdir()

            def git(*arguments: str) -> str:
                result = subprocess.run(
                    ["git", *arguments], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(message: str) -> str:
                (repo / "README.md").write_text(message + "\n", encoding="utf-8")
                git("add", "README.md")
                git("commit", "-qm", message)
                return git("rev-parse", "HEAD")

            git("init", "-q")
            git("config", "user.name", "标签范围测试")
            git("config", "user.email", "tag-range@example.invalid")
            commit("初始化项目")
            git("tag", "v1.0")
            in_range_hash = commit("feat: [移动端] 新增标签范围草稿")
            git("tag", "v2.0")

            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            output_path = temporary_path / "RELEASE.md"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "tag-range",
                    "v1.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                    "--output",
                    str(output_path),
                ],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("发布说明草稿已导出", result.stdout)
            markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("# v2.0 发布说明", markdown)
            self.assertIn("新增标签范围草稿", markdown)
            self.assertIn(f"`{in_range_hash}`", markdown)
            self.assertEqual(len(in_range_hash), 40)
            self.assertNotIn("初始化项目", markdown)

            rules_path = temporary_path / "rules.json"
            rules_path.write_text(
                '[{"pattern":"移动端","category":"移动端"}]',
                encoding="utf-8",
            )
            categorized_output_path = temporary_path / "CATEGORIZED.md"
            categorized_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    "v1.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                    "--rules",
                    str(rules_path),
                    "--output",
                    str(categorized_output_path),
                ],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
            )

            self.assertEqual(categorized_result.returncode, 0, categorized_result.stderr)
            categorized_markdown = categorized_output_path.read_text(encoding="utf-8")
            self.assertIn("## 移动端", categorized_markdown)
            self.assertIn("[移动端] 新增标签范围草稿", categorized_markdown)


if __name__ == "__main__":
    unittest.main()
