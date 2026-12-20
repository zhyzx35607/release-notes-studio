"""使用网页共享的安全渲染器生成单文件离线发布说明。"""

from __future__ import annotations

from html import escape
from importlib.resources import files
import json


_STYLES = """
:root { color-scheme: light; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; color: #23362d; background: #f2f6f3; }
* { box-sizing: border-box; }
body { margin: 0; padding: 40px 20px; line-height: 1.8; }
main { max-width: 900px; margin: 0 auto; padding: 38px 48px; border: 1px solid #dce5df; border-radius: 14px; background: #fff; }
.document-label { margin: 0 0 18px; color: #607367; font-size: 13px; }
article { overflow-wrap: anywhere; }
h1, h2, h3, h4, h5, h6 { color: #183e2b; line-height: 1.35; margin: 1.5em 0 .65em; }
h1 { margin-top: 0; font-size: 2em; }
h2 { padding-bottom: .35em; border-bottom: 1px solid #e4ebe6; font-size: 1.45em; }
h3 { font-size: 1.18em; }
p, ul, ol, blockquote, pre { margin: .8em 0; }
li { margin: .35em 0; }
a { color: #176844; text-decoration-thickness: 1px; text-underline-offset: 3px; }
blockquote { padding: .2em 1em; border-left: 4px solid #b5cdbd; background: #f5f9f6; color: #506358; }
blockquote p { margin: .4em 0; }
code { padding: .12em .35em; border-radius: 4px; background: #edf3ee; font-family: ui-monospace, "SFMono-Regular", Consolas, monospace; font-size: .9em; }
pre { padding: 16px 18px; border-radius: 8px; background: #edf3ee; overflow-x: auto; line-height: 1.6; }
pre code { padding: 0; background: transparent; overflow-wrap: normal; }
hr { margin: 1.7em 0; border: 0; border-top: 1px solid #dce5df; }
@media (max-width: 600px) { body { padding: 12px; } main { padding: 24px 20px; } h1 { font-size: 1.65em; } }
@media print { :root, body { background: #fff; } body { padding: 0; } main { max-width: none; padding: 0; border: 0; border-radius: 0; } pre { white-space: pre-wrap; } a { color: inherit; } }
""".strip()


def render_offline_html(markdown: str, title: str | None = None) -> str:
    """将 Markdown 包装为不依赖网络或本地相邻文件的完整 HTML。"""
    if not isinstance(markdown, str):
        raise TypeError("Markdown 内容必须是字符串")
    if title is not None and not isinstance(title, str):
        raise TypeError("发布标题必须是字符串")

    document_title = escape(title or "发布说明", quote=True)
    markdown_json = (
        json.dumps(markdown, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    renderer = (
        files("release_notes_studio")
        .joinpath("static")
        .joinpath("release_markdown.js")
        .read_text(encoding="utf-8")
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
  <title>{document_title}</title>
  <style>{_STYLES}</style>
</head>
<body>
  <main>
    <p class="document-label">离线发布说明</p>
    <article id="release-notes" aria-label="发布说明"></article>
    <noscript>请在浏览器中启用 JavaScript 后阅读发布说明。</noscript>
  </main>
  <script id="release-markdown" type="application/json">{markdown_json}</script>
  <script>{renderer}</script>
  <script>
    ReleaseMarkdown.render(
      document.getElementById('release-notes'),
      JSON.parse(document.getElementById('release-markdown').textContent)
    );
  </script>
</body>
</html>
"""
