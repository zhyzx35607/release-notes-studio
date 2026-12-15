"""验证 Release 草稿编辑与脱离 Git 导出的真实命令行流程。"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseDraftEditSmokeTest(unittest.TestCase):
    def test_edit_save_and_export_without_git(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "smoke_release_draft_edit.py")],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("冒烟验证通过", result.stdout)


if __name__ == "__main__":
    unittest.main()
