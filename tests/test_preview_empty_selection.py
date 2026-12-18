"""空提交选择的发布预览回归测试。"""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

from release_notes_studio import web


class EmptyPreviewSelectionTest(unittest.TestCase):
    def test_空选择不会回退为整个版本范围(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repository = Path(temporary_directory)

            def git(*arguments: str) -> None:
                subprocess.run(
                    ["git", *arguments],
                    cwd=repository,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            def commit(file_name: str, content: str, subject: str) -> None:
                (repository / file_name).write_text(content, encoding="utf-8")
                git("add", file_name)
                git("commit", "-q", "-m", subject)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "preview-test@example.invalid")
            commit("README.md", "基础项目说明。\n", "建立初始版本")
            git("tag", "v1.0")
            commit("search.py", "搜索功能。\n", "新增搜索功能")
            commit("internal.md", "内部维护记录。\n", "补充内部维护说明")
            git("tag", "v2.0")

            server = ThreadingHTTPServer(("127.0.0.1", 0), web._handler(repository))
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            try:
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/preview",
                    data=json.dumps({
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "title": "v2.0 发布说明",
                        "release_draft": True,
                        "commits": [],
                    }, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    preview = json.load(response)
            finally:
                server.shutdown()
                server.server_close()
                server_thread.join(timeout=2)

        self.assertEqual(preview["draft"]["release_items"], [])
        self.assertEqual(preview["included_commit_count"], 0)
        self.assertEqual(preview["excluded_commit_count"], 2)
        self.assertEqual(set(preview["markdowns"]), {"user", "developer"})
        for audience in ("user", "developer"):
            with self.subTest(audience=audience):
                for markdown in (
                    preview["markdowns"][audience],
                    preview["generated_markdowns"][audience],
                ):
                    self.assertNotIn("新增搜索功能", markdown)
                    self.assertNotIn("补充内部维护说明", markdown)


if __name__ == "__main__":
    unittest.main()
