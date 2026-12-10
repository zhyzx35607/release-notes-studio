"""真实 Git 历史到网页核对和 Markdown 导出的精简冒烟验证。"""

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


class ReleaseChecklistSmokeTest(unittest.TestCase):
    def test_web_review_exports_only_confirmed_included_items(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args: str) -> None:
                subprocess.run(
                    ["git", *args], cwd=repo, check=True,
                    capture_output=True, text=True,
                )

            def commit(subject: str, content: str) -> None:
                (repo / "app.txt").write_text(content, encoding="utf-8")
                git("add", "app.txt")
                git("commit", "-qm", subject)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-smoke@example.invalid")
            commit("建立初始版本", "初始版本\n")
            git("tag", "v1.0")
            commit("feat: 新增批量导出", "初始版本\n批量导出\n")
            commit("fix: 修复文件名", "初始版本\n批量导出\n修复文件名\n")
            commit("docs: 补充升级说明", "初始版本\n批量导出\n修复文件名\n升级说明\n")
            git("tag", "v2.0")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repo), "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def request_json(path: str, payload: dict | None = None) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None,
                    headers={"Content-Type": "application/json"} if payload is not None else {},
                )
                with urlopen(request, timeout=2) as response:
                    return json.load(response)

            try:
                page = None
                deadline = time.monotonic() + 15
                while page is None and time.monotonic() < deadline:
                    if server.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            page = response.read().decode("utf-8")
                    except OSError:
                        time.sleep(0.05)
                self.assertIsNotNone(page, "网页服务未在时限内启动")
                self.assertIn("待核对", page)
                self.assertIn("补充发布条目", page)

                commits = request_json(
                    "/api/commits",
                    {"from_tag": "v1.0", "to_tag": "v2.0", "rules": []},
                )["commits"]
                self.assertEqual(len(commits), 3)
                by_subject = {commit["subject"]: commit for commit in commits}
                self.assertEqual(set(by_subject), {
                    "feat: 新增批量导出",
                    "fix: 修复文件名",
                    "docs: 补充升级说明",
                })

                reviewed = [
                    {
                        **by_subject["feat: 新增批量导出"],
                        "subject": "已确认并编辑的功能摘要",
                        "checked": True,
                        "included": True,
                    },
                    {**by_subject["fix: 修复文件名"], "checked": False, "included": True},
                    {**by_subject["docs: 补充升级说明"], "checked": False, "included": False},
                    {
                        "subject": "新增手工核对条目",
                        "body": "",
                        "category": "新增功能",
                        "checked": True,
                        "included": True,
                        "manual": True,
                    },
                ]
                payload = {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "示例项目 2.0 发布说明",
                    "release_date": "2026-12-10",
                    "items": reviewed,
                }
                pending = request_json("/api/checklist/export", payload)
                self.assertEqual(pending["pending_count"], 1)
                self.assertEqual(pending["included_count"], 2)

                reviewed[1]["checked"] = True
                result = request_json("/api/checklist/export", payload)
                self.assertEqual(result["pending_count"], 0)
                self.assertEqual(result["included_count"], 3)
                markdown = result["markdown"]
                self.assertIn("# 示例项目 2.0 发布说明", markdown)
                self.assertIn("已确认并编辑的功能摘要", markdown)
                self.assertIn("修复文件名", markdown)
                self.assertIn("新增手工核对条目", markdown)
                self.assertNotIn("升级说明", markdown)
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
