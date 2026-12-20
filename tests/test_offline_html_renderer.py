"""单文件离线发布说明与共享安全 DOM 渲染器验证。"""

from __future__ import annotations

from contextlib import ExitStack
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Thread
import unittest
from urllib.parse import quote

from release_notes_studio.offline_html import render_offline_html


ROOT = Path(__file__).resolve().parents[1]


class ParsedDocument(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.scripts: list[dict] = []
        self.elements: list[tuple[str, dict]] = []
        self.article_elements: list[tuple[str, dict]] = []
        self.article_text = ""
        self.in_title = False
        self.in_article = False
        self.active_script: dict | None = None
        self.feed(source)

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        attrs = dict(attributes)
        self.elements.append((tag, attrs))
        if tag == "title":
            self.in_title = True
        if tag == "article" and attrs.get("id") == "release-notes":
            self.in_article = True
        if self.in_article:
            self.article_elements.append((tag, attrs))
        if tag == "script":
            self.active_script = {"attributes": attrs, "text": ""}
            self.scripts.append(self.active_script)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag == "article":
            self.in_article = False
        if tag == "script":
            self.active_script = None

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        if self.in_article:
            self.article_text += data
        if self.active_script is not None:
            self.active_script["text"] += data


def find_chromium() -> str | None:
    for variable in ("CHROMIUM_PATH", "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"):
        configured = os.environ.get(variable)
        if configured and Path(configured).is_file():
            return configured
    for command in ("chromium", "chromium-browser", "google-chrome"):
        executable = shutil.which(command)
        if executable:
            return executable
    cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache/ms-playwright"))
    for executable in sorted(cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True):
        if executable.is_file():
            return str(executable)
    return None


CHROMIUM = find_chromium()


class OfflineHtmlRendererTests(unittest.TestCase):
    def test_utf8_document_embeds_shared_resources_and_exact_markdown(self) -> None:
        markdown = "# 中文发布说明\r\n\r\n## 新增功能\n\n- 支持离线阅读 🎉\n"
        source = render_offline_html(markdown, title="示例项目 v2.0")
        document = ParsedDocument(source)
        renderer = (
            files("release_notes_studio")
            .joinpath("static")
            .joinpath("release_markdown.js")
            .read_text(encoding="utf-8")
        )

        self.assertTrue(source.startswith("<!doctype html>"))
        self.assertEqual(source.encode("utf-8").decode("utf-8"), source)
        self.assertIn('<html lang="zh-CN">', source)
        self.assertIn('<meta charset="utf-8">', source)
        self.assertEqual(document.title, "示例项目 v2.0")
        self.assertIn(renderer, source)
        self.assertEqual(len(document.scripts), 3)
        self.assertTrue(all("src" not in script["attributes"] for script in document.scripts))
        payload = document.scripts[0]
        self.assertEqual(payload["attributes"]["type"], "application/json")
        self.assertEqual(json.loads(payload["text"]), markdown)
        self.assertTrue(any(tag == "style" for tag, _ in document.elements))
        self.assertFalse(any(tag in ("link", "img", "iframe") for tag, _ in document.elements))
        policy = next(
            attrs["content"]
            for tag, attrs in document.elements
            if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy"
        )
        self.assertIn("default-src 'none'", policy)

    def test_title_and_markdown_cannot_escape_their_html_contexts(self) -> None:
        title = '</title><script>document.body.dataset.injected="是"</script>&"'
        markdown = (
            "# 安全发布\n\n</ScRiPt><script>document.body.dataset.injected='是'</script>\n"
            '<img src="https://example.invalid/追踪.png" onerror="alert(1)">\n'
            "<!-- 注释 --> & \u2028\u2029"
        )
        source = render_offline_html(markdown, title)
        document = ParsedDocument(source)

        self.assertEqual(document.title, title)
        self.assertEqual(len(document.scripts), 3)
        payload = document.scripts[0]["text"]
        self.assertEqual(json.loads(payload), markdown)
        for unsafe_character in ("<", ">", "&", "\u2028", "\u2029"):
            with self.subTest(character=unsafe_character):
                self.assertNotIn(unsafe_character, payload)
        self.assertFalse(any(tag == "img" for tag, _ in document.elements))

    def test_empty_markdown_uses_chinese_default_title_and_checks_argument_types(self) -> None:
        document = ParsedDocument(render_offline_html(""))

        self.assertEqual(document.title, "发布说明")
        self.assertEqual(json.loads(document.scripts[0]["text"]), "")
        for markdown in (None, b"Markdown", {}):
            with self.subTest(markdown=markdown), self.assertRaisesRegex(TypeError, "Markdown 内容必须是字符串"):
                render_offline_html(markdown)
        with self.assertRaisesRegex(TypeError, "发布标题必须是字符串"):
            render_offline_html("内容", title=1)


@unittest.skipUnless(CHROMIUM, "未找到可复用的 Chromium，跳过浏览器渲染验证")
class OfflineHtmlBrowserTests(unittest.TestCase):
    def render_in_browser(self, source: str, *, serve_http: bool = False) -> tuple[str, ParsedDocument]:
        temporary_root = ROOT / ".tmp"
        temporary_root.mkdir(exist_ok=True)
        with (
            tempfile.TemporaryDirectory(
                prefix="release-offline-renderer-", dir=temporary_root
            ) as temporary_directory,
            ExitStack() as cleanup,
        ):
            temporary = Path(temporary_directory)
            relative_temporary = temporary.relative_to(ROOT)
            chromium_temporary = relative_temporary / "chromium-tmp"
            chromium_temporary.mkdir()
            html_path = temporary / "离线发布说明.html"
            html_path.write_text(source, encoding="utf-8")
            document_url = html_path.as_uri()
            if serve_http:
                handler = partial(SimpleHTTPRequestHandler, directory=temporary_directory)
                server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                cleanup.callback(thread.join, timeout=5)
                cleanup.callback(server.server_close)
                cleanup.callback(server.shutdown)
                document_url = f"http://127.0.0.1:{server.server_port}/{quote(html_path.name)}"
            environment = os.environ.copy()
            environment["TMPDIR"] = str(chromium_temporary)
            environment["XDG_CACHE_HOME"] = str(relative_temporary / "cache")
            result = subprocess.run(
                [
                    CHROMIUM,
                    "--headless",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--disable-background-networking",
                    "--no-first-run",
                    f"--user-data-dir={relative_temporary / 'profile'}",
                    "--dump-dom",
                    document_url,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=environment,
                cwd=ROOT,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout, ParsedDocument(result.stdout)

    def test_file_url_renders_chinese_blocks_inline_styles_and_source_links(self) -> None:
        markdown = (
            "# 中文发布 v2.0\r\n\r\n## 新增功能\r\n\r\n"
            "- 支持 **离线分享**、*强调*、~~旧行为~~ 和 `行内代码`\n"
            "- [提交来源](https://example.invalid/commit/abc)\n"
            "- [更多\\]来源](<http://example.invalid/source>)\n\n"
            "1. 下载页面\n2) 双击打开\n\n"
            "> 中文引用\n> __重要说明__\n\n---\n\n"
            "```javascript\nconst 中文 = '<内容>';\n```\n\n"
            "~~~~text\n``` 保留在代码块内\n<原始代码>\n~~~~\n"
        )
        rendered, document = self.render_in_browser(render_offline_html(markdown, "中文发布 v2.0"))

        self.assertIn("<h1>中文发布 v2.0</h1>", rendered)
        self.assertIn("<h2>新增功能</h2>", rendered)
        self.assertIn("<strong>离线分享</strong>", rendered)
        self.assertIn("<em>强调</em>", rendered)
        self.assertIn("<del>旧行为</del>", rendered)
        self.assertIn("<code>行内代码</code>", rendered)
        self.assertIn("const 中文 = '<内容>';", document.article_text)
        self.assertIn("``` 保留在代码块内\n<原始代码>", document.article_text)
        tags = [tag for tag, _ in document.article_elements]
        for tag in ("ul", "ol", "blockquote", "hr"):
            with self.subTest(tag=tag):
                self.assertIn(tag, tags)
        self.assertEqual(tags.count("pre"), 2)
        links = [attrs for tag, attrs in document.article_elements if tag == "a"]
        self.assertEqual(
            [link["href"] for link in links],
            ["https://example.invalid/commit/abc", "http://example.invalid/source"],
        )
        self.assertTrue(all(link["rel"] == "noopener noreferrer" for link in links))
        self.assertIn("更多]来源", document.article_text)

    def test_absolute_links_render_identically_over_http_and_file(self) -> None:
        literal_links = [
            "[相对链接](guide.html)",
            "[根路径](/guide.html)",
            "[上级路径](../guide.html)",
            "[省略协议](//example.invalid/guide)",
            "[片段](#新增功能)",
            "[尖括号相对链接](<guide.html>)",
            "[缺少双斜线](https:guide.html)",
            "[只有单斜线](https:/guide.html)",
        ]
        markdown = "\n\n".join([
            "# 链接一致性",
            *literal_links,
            "[中文提交来源](https://example.invalid/提交/中文?版本=二)",
            "[带括号的来源](https://example.invalid/a_(b))",
            "[HTTP 来源](HTTP://example.invalid/source)",
            "[尖括号来源](<https://example.invalid/来源>)",
            "[邮件联系](mailto:maintainer@example.invalid)",
        ])
        source = render_offline_html(markdown)
        _, file_document = self.render_in_browser(source)
        _, http_document = self.render_in_browser(source, serve_http=True)

        self.assertEqual(http_document.article_elements, file_document.article_elements)
        self.assertEqual(http_document.article_text, file_document.article_text)
        for context, document in (("file", file_document), ("http", http_document)):
            with self.subTest(context=context):
                links = [attrs for tag, attrs in document.article_elements if tag == "a"]
                self.assertEqual(
                    [link["href"] for link in links],
                    [
                        quote("https://example.invalid/提交/中文?版本=二", safe=":/?="),
                        "https://example.invalid/a_(b)",
                        "http://example.invalid/source",
                        quote("https://example.invalid/来源", safe=":/"),
                        "mailto:maintainer@example.invalid",
                    ],
                )
                self.assertTrue(all(link["target"] == "_blank" for link in links))
                self.assertTrue(all(link["rel"] == "noopener noreferrer" for link in links))
                for literal_link in literal_links:
                    with self.subTest(link=literal_link):
                        self.assertIn(literal_link, document.article_text)
                self.assertIn("中文提交来源", document.article_text)

    def test_unsafe_html_links_and_images_remain_text_without_active_resources(self) -> None:
        markdown = (
            "# 安全发布\n\n"
            "</script><script>document.body.dataset.injected='是'</script>\n\n"
            '<img src="https://example.invalid/追踪.png" onerror="alert(1)">\n\n'
            '<iframe src="https://example.invalid/外部页面"></iframe>\n\n'
            '<style>body{background-image:url(https://example.invalid/追踪)}</style>\n\n'
            "![外部截图](https://example.invalid/截图.png)\n\n"
            "[脚本](javascript:alert%281%29)\n\n"
            "[混合大小写脚本](JaVaScRiPt:alert%281%29)\n\n"
            "[数据](data:text/html;base64,PHNjcmlwdD4=)\n\n"
            "[本地文件](file:///etc/passwd)\n\n"
            "[来源](https://example.invalid/source)\n"
        )
        _, document = self.render_in_browser(render_offline_html(markdown))

        article_tags = [tag for tag, _ in document.article_elements]
        self.assertFalse(any(tag in ("script", "img", "iframe", "style") for tag in article_tags))
        links = [attrs["href"] for tag, attrs in document.article_elements if tag == "a"]
        self.assertEqual(links, ["https://example.invalid/source"])
        self.assertIn("![外部截图](https://example.invalid/截图.png)", document.article_text)
        self.assertIn('<img src="https://example.invalid/追踪.png" onerror="alert(1)">', document.article_text)
        self.assertIn("[脚本](javascript:alert%281%29)", document.article_text)
        body = next(attrs for tag, attrs in document.elements if tag == "body")
        self.assertNotIn("data-injected", body)

    def test_shared_renderer_replaces_previous_preview_content(self) -> None:
        source = render_offline_html("# 旧标题\n\n旧内容")
        source = source.replace(
            "</body>",
            "<script>ReleaseMarkdown.render(document.getElementById('release-notes'), '');"
            "ReleaseMarkdown.render(document.getElementById('release-notes'), '# 新标题\\r\\n\\r\\n新内容');"
            "</script></body>",
        )
        rendered, document = self.render_in_browser(source)

        self.assertIn("<h1>新标题</h1>", rendered)
        self.assertIn("新内容", document.article_text)
        self.assertNotIn("旧标题", document.article_text)
        self.assertNotIn("旧内容", document.article_text)


if __name__ == "__main__":
    unittest.main()
