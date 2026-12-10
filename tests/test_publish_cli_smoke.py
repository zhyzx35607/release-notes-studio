"""验证 CLI 将已审阅的草稿交给 GitHub Release 发布入口。"""

from __future__ import annotations

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from release_notes_studio.cli import main


class PublishCliSmokeTest(unittest.TestCase):
    def test_publish_uses_reviewed_title_and_body_for_local_tag(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "发布测试"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "release-test@example.invalid"], cwd=repo, check=True)
            (repo / "README.md").write_text("测试版本\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "建立测试版本"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.2.3"], cwd=repo, check=True)
            body_file = repo / "release.md"
            body_file.write_text("## 变更\n\n- 新增示例功能\n", encoding="utf-8")

            output = io.StringIO()
            with patch(
                "release_notes_studio.github_release_publish.create_release",
                return_value={"html_url": "https://github.com/octo/demo/releases/1"},
            ) as create_release:
                with redirect_stdout(output):
                    result = main([
                        "publish", "v1.2.3", "--repo", str(repo),
                        "--repository", "octo/demo", "--title", "版本 1.2.3",
                        "--body-file", str(body_file), "--yes",
                    ])

            self.assertEqual(result, 0)
            create_release.assert_called_once_with(
                repo, "octo/demo", "v1.2.3", "版本 1.2.3",
                "## 变更\n\n- 新增示例功能", draft=True,
            )
            self.assertIn("https://github.com/octo/demo/releases/1", output.getvalue())
            self.assertIn("## 变更", output.getvalue())


if __name__ == "__main__":
    unittest.main()
