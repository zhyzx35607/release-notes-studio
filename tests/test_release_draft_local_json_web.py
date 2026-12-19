"""Regression coverage for previews of imported Release drafts."""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

from release_notes_studio import web


class LocalJsonReleaseDraftPreviewTest(unittest.TestCase):
    def test_preview_uses_imported_entries_without_git_and_keeps_audience_edits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repository = Path(temporary_directory)
            server = ThreadingHTTPServer(("127.0.0.1", 0), web._handler(repository))
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            try:
                release_items = [
                    {
                        "hash": "imported-commit-1",
                        "subject": "feat: 离线导入的变更",
                        "body": "原始提交说明。",
                        "original_subject": "feat: 离线导入的变更",
                        "original_body": "原始提交说明。",
                        "user_included": True,
                        "category": "新功能",
                    }
                ]
                edited_markdowns = {
                    "user": "# 用户版发布说明\n\n用户编辑内容。\n",
                    "developer": "# 开发者版发布说明\n\n开发者编辑内容。\n",
                }
                payload = {
                    "from_tag": "imported-base-that-does-not-exist",
                    "to_tag": "imported-target-that-does-not-exist",
                    "title": "离线导入发布说明",
                    "release_date": "2026-12-19",
                    "summary": "已导入的摘要。",
                    "body": "已导入的正文。",
                    "release_draft": True,
                    "audience": "developer",
                    "commits": release_items,
                    "markdowns": edited_markdowns,
                    "generated_markdowns": {
                        "user": "# 用户版发布说明\n\n生成的用户版内容。\n",
                        "developer": "# 开发者版发布说明\n\n生成的开发者版内容。\n",
                    },
                }
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/preview/local",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    preview = json.load(response)
            finally:
                server.shutdown()
                server.server_close()
                server_thread.join(timeout=2)

        self.assertEqual(preview["draft"]["release_items"], release_items)
        self.assertEqual(preview["markdowns"], edited_markdowns)
        self.assertEqual(preview["markdown"], edited_markdowns["developer"])
        self.assertEqual(set(preview["generated_markdowns"]), {"user", "developer"})
        self.assertEqual(preview["included_commit_count"], 1)
        self.assertEqual(preview["excluded_commit_count"], 0)


if __name__ == "__main__":
    unittest.main()
