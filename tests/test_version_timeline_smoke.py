"""通过真实 CLI 和临时 Git 标签验证版本时间线。"""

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


class VersionTimelineSmokeTest(unittest.TestCase):
    def test_web_browses_tagged_releases_and_exposes_markdown_download(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "时间线示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(content: str, subject: str) -> None:
                (repo / "README.md").write_text(content, encoding="utf-8")
                git("add", "README.md")
                git("commit", "-q", "-m", subject)

            git("init", "-q")
            git("config", "user.name", "时间线测试")
            git("config", "user.email", "timeline-smoke@example.invalid")
            commit("初始版本\n", "建立初始版本")
            git("tag", "v1.0.0")
            commit("初始版本\n新增批量导出\n", "feat: 新增批量导出")
            git("tag", "v1.1.0")
            commit("初始版本\n新增批量导出\n修复导出异常\n", "fix: 修复导出异常")
            git("tag", "v2.0.0")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(repo),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def get_json(path: str) -> dict:
                with urlopen(f"{base_url}{path}", timeout=5) as response:
                    return json.load(response)

            def post_json(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            try:
                deadline = time.monotonic() + 10
                page = None
                while page is None and time.monotonic() < deadline:
                    if server.poll() is not None:
                        self.fail("版本说明网页服务提前退出")
                    try:
                        with urlopen(f"{base_url}/timeline", timeout=1) as response:
                            page = response.read().decode("utf-8")
                    except OSError:
                        time.sleep(0.05)

                self.assertIsNotNone(page, "版本时间线页面未能启动")
                assert page is not None
                self.assertIn("筛选", page)
                self.assertIn("导出 Markdown", page)
                self.assertIn("/api/timeline/detail", page)
                self.assertIn("URL.createObjectURL", page)
                self.assertIn(".download", page)

                entries = get_json("/api/timeline")["entries"]
                by_version = {entry["version"]: entry for entry in entries}
                self.assertTrue({"v1.0.0", "v1.1.0", "v2.0.0"}.issubset(by_version))
                self.assertTrue(all(by_version[tag]["date"] for tag in by_version))
                self.assertEqual(by_version["v1.1.0"]["tag"], "v1.1.0")
                self.assertTrue(by_version["v1.1.0"]["from_ref"])
                self.assertTrue(by_version["v1.1.0"]["to_ref"])

                detail = post_json("/api/timeline/detail", {"version": "v1.1.0"})
                self.assertEqual(detail["entry"]["version"], "v1.1.0")
                user_markdown = detail["markdowns"]["user"]
                developer_markdown = detail["markdowns"]["developer"]
                for markdown in (user_markdown, developer_markdown):
                    self.assertIn("v1.1.0", markdown)
                    self.assertIn("批量导出", markdown)
                self.assertNotEqual(user_markdown, developer_markdown)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
