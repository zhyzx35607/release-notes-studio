"""离线 HTML 验收脚本失败诊断的高信号回归测试。"""

from __future__ import annotations

import io
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from scripts import smoke_offline_release_html


class OfflineReleaseHtmlSmokeTest(unittest.TestCase):
    def test_exit_evidence_failure_does_not_hide_first_validation_exception(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = io.StringIO()
            original_write_text = Path.write_text

            def fail_exit_code(path: Path, data: str, *args, **kwargs) -> int:
                if path.name == "exit-code.txt":
                    raise OSError("模拟退出码证据磁盘写入失败")
                return original_write_text(path, data, *args, **kwargs)

            with (
                patch.dict(os.environ, {"TMPDIR": temporary_directory}),
                patch.object(
                    smoke_offline_release_html,
                    "verify",
                    side_effect=RuntimeError("模拟首个浏览器验收异常"),
                ),
                patch.object(Path, "write_text", new=fail_exit_code),
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                self.assertEqual(smoke_offline_release_html.main(), 1)

            evidence = next(Path(temporary_directory).glob("offline-release-html-*"))
            log = (evidence / "run.log").read_text(encoding="utf-8")
            self.assertIn("首个有效异常（离线 HTML 验收步骤）", log)
            self.assertIn("模拟首个浏览器验收异常", log)
            self.assertIn("后续证据保存失败（exit-code.txt）", log)
            self.assertIn("模拟退出码证据磁盘写入失败", log)
            self.assertFalse((evidence / "exit-code.txt").exists())


if __name__ == "__main__":
    unittest.main()
