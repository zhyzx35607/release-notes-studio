"""验证真实 Release 草稿可导出为离线公告组件。"""

from __future__ import annotations

from io import BytesIO
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]


class AnnouncementWidgetSmokeTest(unittest.TestCase):
    def test_web_exports_offline_widget_for_real_release_range(self) -> None:
        with tempfile.TemporaryDirectory(
            prefix="公告组件冒烟-", dir=tempfile.gettempdir()
        ) as temporary_directory:
            repo = Path(temporary_directory) / "示例项目"
            repo.mkdir()

            def git(*arguments: str) -> None:
                subprocess.run(
                    ["git", *arguments],
                    cwd=repo,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            def commit(path: str, content: str, message: str) -> None:
                destination = repo / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", path)
                git("commit", "-qm", message)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "announcement-widget@example.invalid")
            commit("src/export.py", "def export():\n    return []\n", "建立导出基础")
            git("tag", "v1.0.0")
            commit(
                "src/export.py",
                "def export():\n    return ['全部记录']\n",
                "feat: 新增批量导出",
            )
            commit(
                "src/filename.py",
                "def filename():\n    return '报告.csv'\n",
                "fix: 修复文件名保留中文",
            )
            git("tag", "v2.0.0")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
            )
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
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post_json(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.loads(response.read())

            try:
                deadline = time.monotonic() + 10
                while True:
                    if server.poll() is not None:
                        self.fail("公告组件 Web 服务提前退出")
                    try:
                        with urlopen(f"{base_url}/", timeout=1) as response:
                            self.assertEqual(response.status, 200)
                        break
                    except (OSError, URLError):
                        if time.monotonic() >= deadline:
                            self.fail("公告组件 Web 服务未能在限定时间内启动")
                        time.sleep(0.05)

                generated = post_json(
                    "/api/release-draft",
                    {
                        "repo": str(repo),
                        "from_tag": "v1.0.0",
                        "to_tag": "v2.0.0",
                        "project": "示例项目",
                        "title": "示例项目 v2.0.0 发布说明",
                        "release_date": "2026-12-12",
                        "summary": "公告组件完整摘要。",
                    },
                )
                draft = generated["draft"]
                markdown = generated["markdown"]
                self.assertEqual(draft["version"], "v2.0.0")
                self.assertEqual(draft["title"], "示例项目 v2.0.0 发布说明")
                self.assertIn("新增批量导出", markdown)
                self.assertIn("修复文件名保留中文", markdown)

                highlights = ["新增批量导出", "修复文件名保留中文"]
                details_url = "./v2.0.0-release-notes.html"
                request = Request(
                    f"{base_url}/api/announcement-widget/export",
                    data=json.dumps(
                        {
                            "draft": draft,
                            "markdown": markdown,
                            "highlights": highlights,
                            "details_url": details_url,
                            "theme": "dark",
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    self.assertIn("zip", response.headers.get_content_type())
                    disposition = response.headers.get("Content-Disposition", "")
                    self.assertIn("attachment", disposition.lower())
                    self.assertRegex(disposition, r"announcement-widget-v2\.0\.0\.zip")
                    archive_bytes = response.read()

                with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
                    self.assertEqual(
                        set(archive.namelist()),
                        {
                            "announcement-widget.js",
                            "announcement-widget.css",
                            "example.html",
                            "full-notes.md",
                        },
                    )
                    files = {
                        name: archive.read(name).decode("utf-8")
                        for name in archive.namelist()
                    }

                javascript = files["announcement-widget.js"]
                stylesheet = files["announcement-widget.css"]
                example = files["example.html"]
                full_notes = files["full-notes.md"]

                self.assertIn(
                    '<link rel="stylesheet" href="./announcement-widget.css">',
                    example,
                )
                self.assertIn(
                    '<script src="./announcement-widget.js" defer></script>', example
                )
                self.assertNotRegex(example, r"(?i)<(?:script|link)\b[^>]*https?://")
                self.assertNotRegex(stylesheet, r"(?i)@import|url\(\s*['\"]?https?://")
                self.assertNotRegex(javascript, r"https?://")
                self.assertNotRegex(full_notes, r"https?://")

                data_match = re.search(
                    r'<script id="announcement-widget-data" type="application/json">(.*?)</script>',
                    example,
                    re.DOTALL,
                )
                self.assertIsNotNone(data_match)
                widget_data = json.loads(data_match.group(1))
                self.assertEqual(widget_data["title"], draft["title"])
                self.assertEqual(widget_data["version"], "v2.0.0")
                self.assertEqual(widget_data["highlights"], highlights)
                self.assertEqual(widget_data["detailsUrl"], details_url)
                self.assertEqual(widget_data["theme"], "dark")
                self.assertEqual(full_notes, markdown.rstrip() + "\n")
                for expected in (
                    "# 示例项目 v2.0.0 发布说明",
                    "公告组件完整摘要。",
                    "新增批量导出",
                    "修复文件名保留中文",
                    "## 下载与文档",
                ):
                    self.assertIn(expected, full_notes)

                self.assertIn("查看版本更新", javascript)
                self.assertIn("opener.addEventListener('click', openPanel)", javascript)
                self.assertIn(
                    "window.localStorage.getItem(storageKey) === version", javascript
                )
                self.assertIn(
                    "window.localStorage.setItem(storageKey, version)", javascript
                )
                self.assertIn(
                    "host.dataset.theme = data.theme === 'dark' ? 'dark' : 'light'",
                    javascript,
                )
                self.assertIn("#announcement-widget-root {", stylesheet)
                self.assertIn(
                    '#announcement-widget-root[data-theme="dark"]', stylesheet
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
