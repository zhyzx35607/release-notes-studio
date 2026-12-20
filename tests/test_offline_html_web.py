"""通过真实 HTTP 导出当前 Markdown，并验证固定静态资源边界。"""

from __future__ import annotations

from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from release_notes_studio.offline_html import render_offline_html
from release_notes_studio.web import _handler


ROOT = Path(__file__).resolve().parents[1]


class ExportDocument(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.resources: list[str] = []
        self.events: list[str] = []
        self.title: list[str] = []
        self.json_scripts: list[str] = []
        self.in_title = False
        self.json_script: list[str] | None = None

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        values = dict(attributes)
        self.in_title = self.in_title or tag == "title"
        for name, value in attributes:
            if name in {"src", "srcset", "poster"} or (tag == "link" and name == "href"):
                self.resources.append(value or "")
            if name.startswith("on"):
                self.events.append(name)
        if tag == "script" and values.get("type") == "application/json":
            self.json_script = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag == "script" and self.json_script is not None:
            self.json_scripts.append("".join(self.json_script))
            self.json_script = None

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
        if self.json_script is not None:
            self.json_script.append(data)


class OfflineHtmlWebTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), _handler(ROOT / "不存在的离线导出仓库")
        )
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self.stop_server)

    def stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def post(self, payload: object) -> dict:
        request = Request(
            self.base_url + "/api/release-html",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "application/json")
            self.assertEqual(response.headers.get_content_charset(), "utf-8")
            return json.load(response)

    def test_exports_exact_edited_markdown_without_a_repository(self) -> None:
        title = '人工编辑稿 & </title><img src="https://example.invalid/title" onerror="alert(1)">'
        markdown = (
            "# 人工确认的版本说明\r\n\r\n"
            "- 保留手工修改的条目与 **强调**、`代码`。\r\n"
            "- [安装](https://example.invalid/install?a=1&b=2)\r\n"
            "- [文档](https://example.invalid/docs) [致谢](mailto:maintainer@example.invalid)\r\n\r\n"
            '</script><img src="https://example.invalid/track" onerror="alert(1)">'
            "<script>alert('原文不应执行')</script>\r\n"
            "[危险原文](javascript:alert(1)) [数据原文](data:text/html,恶意内容)\r\n"
            "行分隔符：\u2028段分隔符：\u2029\r\n"
        )
        result = self.post({"markdown": markdown, "title": title})
        self.assertEqual(set(result), {"html"})
        document = result["html"]
        self.assertEqual(document, render_offline_html(markdown, title))
        self.assertTrue(document.lower().startswith("<!doctype html>"))
        parsed = ExportDocument()
        parsed.feed(document)
        self.assertEqual("".join(parsed.title), title)
        self.assertEqual(parsed.resources, [])
        self.assertEqual(parsed.events, [])
        decoded_sources = [json.loads(source) for source in parsed.json_scripts]
        self.assertIn(markdown, decoded_sources)
        self.assertEqual(
            self.post({"markdown": "# 无需重新生成\n\n手工补充。\n"})["html"],
            render_offline_html("# 无需重新生成\n\n手工补充。\n", "发布说明"),
        )

    def test_rejects_empty_markdown_and_invalid_field_types(self) -> None:
        payloads = [
            {}, {"markdown": None}, {"markdown": 1}, {"markdown": False},
            {"markdown": []}, {"markdown": {}}, {"markdown": ""},
            {"markdown": " \t\r\n"},
            *({"markdown": "# 草稿", "title": title} for title in (None, 1, False, [], {})),
            [], None, "不是对象",
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(HTTPError) as raised:
                    self.post(payload)
                self.assertEqual(raised.exception.code, 400)
                error = json.loads(raised.exception.read().decode("utf-8"))["error"]
                self.assertRegex(error, "[\u4e00-\u9fff]")

    def test_serves_only_the_fixed_javascript_resource(self) -> None:
        with urlopen(self.base_url + "/static/release_markdown.js", timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "text/javascript")
            self.assertEqual(response.headers.get_content_charset(), "utf-8")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(
                response.read(),
                (ROOT / "release_notes_studio" / "static" / "release_markdown.js").read_bytes(),
            )
        for path in (
            "/static/index.html", "/static/../web.py", "/static/%2e%2e/web.py",
            "/static/release_markdown.js/extra", "/static/release_markdown.js%00",
        ):
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as raised:
                    urlopen(self.base_url + path, timeout=5)
                self.assertEqual(raised.exception.code, 404)
                self.assertRegex(
                    json.loads(raised.exception.read().decode("utf-8"))["error"],
                    "[\u4e00-\u9fff]",
                )


if __name__ == "__main__":
    unittest.main()
