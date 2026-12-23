"""验证首次发布 demo 命令创建并保留真实 Git 仓库。"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


class FirstRunDemoTest(unittest.TestCase):
    def _environment(self, temporary_directory: Path) -> dict[str, str]:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            (str(ROOT), environment.get("PYTHONPATH", ""))
        ).rstrip(os.pathsep)
        environment["TMPDIR"] = str(temporary_directory)
        environment["GIT_CONFIG_GLOBAL"] = os.devnull
        environment["GIT_CONFIG_NOSYSTEM"] = "1"
        return environment

    @staticmethod
    def _path_from_output(output: str, label: str) -> Path:
        prefix = f"{label}："
        values = [line[len(prefix):].strip() for line in output.splitlines() if line.startswith(prefix)]
        if len(values) != 1:
            raise AssertionError(f"缺少唯一的 {label} 输出")
        path = Path(values[0])
        if not path.is_absolute():
            raise AssertionError(f"{label} 不是绝对路径")
        return path

    def test_help_and_unknown_argument_use_chinese_messages(self) -> None:
        environment = self._environment(Path(tempfile.gettempdir()))
        help_result = subprocess.run(
            [sys.executable, "-m", "release_notes_studio", "demo", "--help"],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("创建保留的首次发布演示仓库", help_result.stdout)
        failed = subprocess.run(
            [sys.executable, "-m", "release_notes_studio", "demo", "多余参数"],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )
        self.assertEqual(failed.returncode, 2)
        self.assertIn("错误：无法识别的参数", failed.stderr)

    def test_demo_script_calls_registered_console_entry(self) -> None:
        specification = importlib.util.spec_from_file_location(
            "demo_release_notes", ROOT / "scripts" / "demo_release_notes.py"
        )
        if specification is None or specification.loader is None:
            self.fail("无法载入首次体验脚本。")
        demo_script = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(demo_script)
        with (
            mock.patch.object(
                demo_script.shutil, "which", return_value="/installed/bin/release-notes-studio"
            ),
            mock.patch.object(
                demo_script.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 17),
            ) as run,
        ):
            self.assertEqual(demo_script.main(), 17)
        run.assert_called_once_with(
            ["/installed/bin/release-notes-studio", "demo"], check=False
        )

    def test_demo_keeps_repository_and_exports_only_tag_range(self) -> None:
        with tempfile.TemporaryDirectory(prefix="first-run-demo-test-") as temporary:
            temporary_directory = Path(temporary)
            outside = temporary_directory / "outside"
            outside.mkdir()
            environment = self._environment(temporary_directory)
            result = subprocess.run(
                [sys.executable, "-m", "release_notes_studio", "demo"],
                cwd=outside,
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            demo_directory = self._path_from_output(result.stdout, "演示目录")
            repository = self._path_from_output(result.stdout, "示例仓库")
            output = self._path_from_output(result.stdout, "Markdown 文件")
            self.assertTrue(demo_directory.is_dir())
            self.assertTrue(repository.is_dir())
            self.assertTrue(output.is_file())
            self.assertTrue(repository.is_relative_to(demo_directory))
            self.assertTrue(output.is_relative_to(demo_directory))
            self.assertTrue(demo_directory.is_relative_to(temporary_directory))
            self.assertIn("版本范围：v1.0.0..v1.1.0", result.stdout)
            self.assertIn("正式入口：", result.stdout)
            self.assertIn("范围内提交预览（3 条）：", result.stdout)
            self.assertIn("发布说明预览：", result.stdout)
            self.assertIn("新增功能", result.stdout)
            self.assertIn("支持含空格的路径", result.stdout)
            self.assertIn("将版本引用和仓库路径替换为实际值", result.stdout)
            self.assertIn(
                "release-notes-studio generate START_REF TARGET_REF", result.stdout
            )

            git_environment = environment.copy()
            git_environment["GIT_CONFIG_GLOBAL"] = os.devnull
            history = subprocess.run(
                ["git", "-C", str(repository), "log", "--reverse", "--format=%s", "HEAD"],
                env=git_environment,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
            self.assertEqual(
                history,
                [
                    "初始化示例仓库",
                    "feat: 新增提交筛选",
                    "fix: 支持含空格的路径",
                    "docs: 完善使用说明",
                    "feat: 后续版本内容",
                ],
            )
            ranged = subprocess.run(
                [
                    "git", "-C", str(repository), "log", "--reverse", "--format=%s",
                    "v1.0.0..v1.1.0",
                ],
                env=git_environment,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
            self.assertEqual(
                ranged,
                ["feat: 新增提交筛选", "fix: 支持含空格的路径", "docs: 完善使用说明"],
            )
            markdown = output.read_text(encoding="utf-8")
            for subject in ranged:
                self.assertIn(subject, markdown)
            self.assertNotIn("初始化示例仓库", markdown)
            self.assertNotIn("feat: 后续版本内容", markdown)
            self.assertEqual(
                subprocess.run(
                    ["git", "-C", str(repository), "config", "--local", "--get", "commit.gpgsign"],
                    env=git_environment,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip(),
                "false",
            )
            self.assertEqual(
                subprocess.run(
                    ["git", "-C", str(repository), "config", "--local", "--get", "tag.gpgsign"],
                    env=git_environment,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip(),
                "false",
            )
            self.assertEqual(Path.cwd(), ROOT)


if __name__ == "__main__":
    unittest.main()
