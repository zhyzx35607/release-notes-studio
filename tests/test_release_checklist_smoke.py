"""在真实本地 Git 历史上验证发布清单核对与 Markdown 导出。"""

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
    def test_web_checks_git_draft_and_exports_clean_markdown(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            repo = Path(temp_dir) / "本地发布示例"
            repo.mkdir()

            def git(*args: str, env: dict[str, str] | None = None) -> None:
                subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True,
                    text=True, encoding="utf-8", env=env,
                )

            git("init", "-q")
            git("config", "user.name", "冒烟测试")
            git("config", "user.email", "test")
            source = repo / "src"
            source.mkdir()
            file = source / "功能说明.txt"
            file.write_text("初始内容\n", encoding="utf-8")
            git("add", "src/功能说明.txt")
            commit_env = os.environ.copy()
            commit_env.update({
                "GIT_AUTHOR_DATE": "2025-04-15T12:00:00+00:00",
                "GIT_COMMITTER_DATE": "2025-04-15T12:00:00+00:00",
            })

            def commit(subject: str, content: str) -> None:
                file.write_text(content + "\n", encoding="utf-8")
                git("add", "src/功能说明.txt")
                git("commit", "-q", "-m", subject, env=commit_env)

            commit("chore: 初始化项目", "初始内容")
            git("tag", "v1.0.0")
            commit("feat: 新增快速搜索", "支持快速搜索")
            commit("fix: 修复导出编码", "导出使用 UTF-8 编码")
            commit("feat: 新增高级筛选", "支持高级筛选条件")
            git("tag", "v1.1.0")

            host = socket.gethostbyname("localhost")
            with socket.socket() as probe:
                probe.bind((host, 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part
            )
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repo), "--host", host, "--port", str(port),
                ],
                cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            base_url = f"http://{host}:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=10) as response:
                    return json.load(response)

            try:
                page = None
                deadline = time.monotonic() + 8
                while page is None and time.monotonic() < deadline:
                    if server.poll() is not None:
                        self.fail("发布说明网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            page = response.read().decode("utf-8")
                    except OSError:
                        time.sleep(0.05)
                self.assertIsNotNone(page, "发布说明网页服务未能启动")
                self.assertIn("发布核对", page)

                draft = post("/api/commits", {"from_tag": "v1.0.0", "to_tag": "v1.1.0"})
                items = draft["commits"]
                self.assertEqual(len(items), 3)
                items[0].update({"subject": "支持跨目录快速搜索", "checked": True, "included": True})
                items[1].update({"checked": False, "included": False})
                items[2].update({"checked": False, "included": True})
                items.append({
                    "subject": "补充迁移提示", "body": "升级前请备份配置。", "category": "其他变更",
                    "checked": True, "included": True, "manual": True,
                })

                exported = post("/api/checklist/preview", {
                    "title": "v1.1.0 发布说明",
                    "release_date": "2025-04-15",
                    "from_tag": "v1.0.0",
                    "to_tag": "v1.1.0",
                    "items": items,
                })
                self.assertEqual(exported["pending_count"], 2)
                markdown = exported["markdown"]
                self.assertIn("# v1.1.0 发布说明", markdown)
                self.assertIn("支持跨目录快速搜索", markdown)
                self.assertIn("补充迁移提示", markdown)
                self.assertNotIn("修复导出编码", markdown)
                self.assertNotIn("新增高级筛选", markdown)

                for item in items:
                    item["checked"] = True
                completed = post("/api/checklist/preview", {
                    "title": "v1.1.0 发布说明",
                    "release_date": "2025-04-15",
                    "from_tag": "v1.0.0",
                    "to_tag": "v1.1.0",
                    "items": items,
                })
                self.assertEqual(completed["pending_count"], 0)
                markdown = completed["markdown"]
                self.assertIn("本次版本包含 3 项变更", markdown)
                self.assertIn("新增高级筛选", markdown)
                self.assertNotIn("修复导出编码", markdown)

                plain_text_export = post("/api/checklist/export", {
                    "title": "v1.1.0 发布说明",
                    "release_date": "2025-04-15",
                    "from_tag": "v1.0.0",
                    "to_tag": "v1.1.0",
                    "items": items,
                })
                self.assertEqual(plain_text_export["pending_count"], 0)
                self.assertEqual(plain_text_export["included_count"], 3)
                self.assertIn("# v1.1.0 发布说明", plain_text_export["markdown"])
                self.assertIn("支持跨目录快速搜索", plain_text_export["markdown"])
                self.assertIn("新增高级筛选", plain_text_export["markdown"])
                self.assertNotIn("修复导出编码", plain_text_export["markdown"])

                confirmed_body = "## 已确认正文\n\n按维护者审阅后的 Markdown 发布。"
                confirmed = post("/api/checklist/preview", {
                    "title": "v1.1.0 发布说明",
                    "release_date": "2025-04-15",
                    "from_tag": "v1.0.0",
                    "to_tag": "v1.1.0",
                    "body": confirmed_body,
                    "items": items,
                })
                self.assertEqual(confirmed["pending_count"], 0)
                self.assertIn(f"## 变更内容\n\n{confirmed_body}", confirmed["markdown"])

                markdown_file = repo / "最终发布说明.md"
                markdown_file.write_text(markdown, encoding="utf-8")
                self.assertEqual(markdown_file.read_text(encoding="utf-8"), markdown)
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
