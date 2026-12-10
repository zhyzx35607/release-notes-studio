"""提交筛选到 Release 草稿的真实 Git 与 Web 冒烟验证。"""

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


class CommitPickerSmokeTest(unittest.TestCase):
    def test_selected_real_commits_generate_release_without_excluded_change(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(path: str, content: str, subject: str, body: str = "") -> None:
                destination = repo / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", path)
                git("commit", "-q", "-m", subject, "-m", body)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-smoke@example.invalid")
            commit("src/app.py", "基础版本\n", "建立初始版本")
            git("tag", "v1.0")
            commit("src/export.py", "支持批量导出\n", "新增批量导出")
            commit(
                "src/auth.py",
                "采用新令牌格式\n",
                "移除旧版令牌格式支持",
                "不兼容变更：旧版令牌不再受支持。",
            )
            commit("docs/internal.md", "内部维护记录\n", "补充内部维护说明")
            git("tag", "v2.0")

            with socket.socket() as probe:
                probe.bind(("localhost", 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [sys.executable, "-m", "release_notes_studio", "web", "--repo", str(repo), "--port", str(port)],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://localhost:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=3) as response:
                    return json.load(response)

            try:
                deadline = time.monotonic() + 8
                while True:
                    if server.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1):
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                candidates = post("/api/commits", {
                    "repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0", "rules": []
                })["commits"]
                self.assertEqual(len(candidates), 3)
                self.assertTrue(all(item.get("author") and item.get("date") for item in candidates))
                self.assertTrue(all(len(item.get("files", [])) == 1 for item in candidates))
                selected = [next(item for item in candidates if item["subject"] == "新增批量导出")]
                preview = post("/api/preview", {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "v2.0 发布说明",
                    "release_date": "2026-12-10",
                    "candidate_count": len(candidates),
                    "commits": selected,
                })

                self.assertEqual(preview["included_commit_count"], 1)
                self.assertEqual(preview["excluded_commit_count"], 2)
                for audience_markdown in preview["markdowns"].values():
                    self.assertIn("新增批量导出", audience_markdown)
                    self.assertNotIn("旧版令牌", audience_markdown)
                    self.assertNotIn("不兼容变更", audience_markdown)
                    self.assertNotIn("内部维护", audience_markdown)
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
