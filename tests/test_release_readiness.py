"""发布就绪检查的本机 HTTP 集成与定位测试。"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest

from release_notes_studio.release_readiness import check_release_readiness


class _LinkHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        status = 200 if self.path == "/ok" else 404
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b"ok" if status == 200 else b"missing")

    def log_message(self, format: str, *args: object) -> None:
        return


class ReleaseReadinessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _LinkHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=2)

    def test_get_success_and_http_404(self) -> None:
        document = {
            "markdowns": {
                "user": (
                    "# Release\n\n**版本标签：** v2.0\n\n"
                    "[可用页面]({}/ok)\n\n[失效页面]({}/missing)\n"
                ).format(self.base_url, self.base_url)
            },
            "release_data": {"version": "v2.0", "release_items": []},
        }

        issues = check_release_readiness(document)

        self.assertEqual([issue["kind"] for issue in issues], ["失效链接"])
        self.assertEqual(issues[0]["location"], "Markdown 第 7 行")
        self.assertIn("404", issues[0]["message"])

    def test_missing_target_version_is_reported(self) -> None:
        document = {
            "markdowns": {"user": "# Release\n\n## 变更内容\n\n- 有来源的条目\n"},
            "release_data": {"release_items": [{"hash": "a" * 40}]},
        }

        issues = check_release_readiness(document)

        version_issue = next(issue for issue in issues if issue["kind"] == "版本信息")
        self.assertEqual(version_issue["location"], "release_data.version / Markdown 版本标签")

    def test_missing_source_metadata_points_to_body_line(self) -> None:
        document = {
            "markdowns": {
                "user": "# Release\n\n**版本标签：** v2.0\n\n## 变更内容\n\n- 未记录来源\n"
            },
            "release_data": {"version": "v2.0", "release_items": []},
        }

        issues = check_release_readiness(document)

        source_issue = next(issue for issue in issues if issue["kind"] == "来源追溯")
        self.assertEqual(source_issue["location"], "Markdown 第 7 行")
        self.assertIn("没有对应", source_issue["message"])

    def test_source_hash_mismatch_is_reported_at_markdown_line(self) -> None:
        document = {
            "markdowns": {
                "user": (
                    "# Release\n\n**版本标签：** v2.0\n\n## 变更内容\n\n"
                    f"- 改动 (`{'b' * 7}`)\n"
                )
            },
            "release_data": {"version": "v2.0", "release_items": [{"source_hash": "a" * 40}]},
        }

        issues = check_release_readiness(document)

        source_issue = next(issue for issue in issues if issue["kind"] == "来源追溯")
        self.assertEqual(source_issue["location"], "Markdown 第 7 行")
        self.assertIn("不一致", source_issue["message"])


if __name__ == "__main__":
    unittest.main()
