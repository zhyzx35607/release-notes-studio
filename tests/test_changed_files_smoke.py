"""真实 Git 版本范围到变更文件审阅与 Release 草稿的端到端验证。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ChangedFilesSmokeTest(unittest.TestCase):
    def test_web_reviews_real_files_and_adds_uncovered_commit_to_draft(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            repo = Path(temporary_directory) / "示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True,
                    capture_output=True, text=True,
                )
                return result.stdout.strip()

            git("init", "-q")
            git("config", "user.name", "冒烟测试")
            git("config", "user.email", "smoke@example.invalid")
            (repo / "README.md").write_text("初始版本\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-qm", "建立初始版本")
            git("tag", "v1.0.0")

            (repo / "backend").mkdir()
            (repo / "backend" / "export.py").write_text("导出格式 = 'csv'\n", encoding="utf-8")
            git("add", "backend/export.py")
            git("commit", "-qm", "feat: 增加 CSV 导出")
            covered_hash = git("rev-parse", "HEAD")

            (repo / "web").mkdir()
            (repo / "web" / "auth.py").write_text("def check_permission():\n    return True\n", encoding="utf-8")
            git("add", "web/auth.py")
            git("commit", "-qm", "fix: 修复权限校验")
            git("tag", "v2.0.0")

            (repo / "CHANGELOG.md").write_text(
                "# 更新日志\n\n"
                "## [v2.0.0] - 2026-12-10\n\n"
                f"- feat: 增加 CSV 导出 (`{covered_hash[:7]}`)\n",
                encoding="utf-8",
            )

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
            )
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repo), "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT, env=environment,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=20) as response:
                    return json.load(response)

            try:
                page = None
                deadline = time.monotonic() + 15
                while page is None and time.monotonic() < deadline:
                    if server.poll() is not None:
                        self.fail("发布说明网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            page = response.read().decode("utf-8")
                    except OSError:
                        time.sleep(0.05)
                self.assertIsNotNone(page, "发布说明网页服务未能启动")
                self.assertIn("变更文件", page)
                self.assertIn("一键加入草稿", page)

                review = post("/api/changed-files", {
                    "from_tag": "v1.0.0",
                    "to_tag": "v2.0.0",
                })
                self.assertEqual(review["entry"]["version"], "v2.0.0")
                files = {
                    item["path"]: item
                    for group in review["groups"]
                    for item in group["files"]
                }
                self.assertEqual(set(files), {"backend/export.py", "web/auth.py"})
                self.assertEqual(
                    [item["directory"] for item in review["groups"]],
                    ["backend", "web"],
                )

                covered = files["backend/export.py"]["commits"][0]
                uncovered = files["web/auth.py"]["commits"][0]
                self.assertTrue(covered["covered"])
                self.assertIn("v2.0.0", covered["covered_by"])
                self.assertFalse(uncovered["covered"])
                self.assertEqual(uncovered["subject"], "fix: 修复权限校验")
                self.assertEqual(uncovered["short_hash"], git("rev-parse", "--short", uncovered["hash"]))

                commits = post("/api/commits", {
                    "from_tag": "v1.0.0", "to_tag": "v2.0.0", "rules": [],
                })["commits"]
                missing = [commit for commit in commits if commit["hash"] == uncovered["hash"]]
                self.assertEqual(len(missing), 1)
                preview = post("/api/preview", {
                    "title": "v2.0.0 发布说明",
                    "release_date": "2026-12-10",
                    "from_tag": "v1.0.0",
                    "to_tag": "v2.0.0",
                    "repo": str(repo),
                    "commits": missing,
                })
                self.assertIn("修复权限校验", preview["draft"]["body"])
                self.assertNotIn("增加 CSV 导出", preview["draft"]["body"])
                self.assertIn("本次版本包含 1 项变更", preview["draft"]["summary"])
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
