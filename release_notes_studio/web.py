"""本地发布说明审阅页面。"""

from __future__ import annotations

import json
import mimetypes
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


STATIC_DIR = Path(__file__).parent / "static"


class ReleaseNotesHandler(BaseHTTPRequestHandler):
    """为单机审阅界面提供静态页面和少量 JSON API。"""

    initial_repo = "."

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._serve_static("index.html")
        elif parsed.path == "/api/config":
            self._send_json({"repo": self.initial_repo})
        elif parsed.path == "/api/tags":
            query = parse_qs(parsed.query)
            repo = query.get("repo", [self.initial_repo])[0]
            try:
                self._list_tags(repo)
            except (OSError, subprocess.SubprocessError) as exc:
                self._send_json({"error": str(exc)}, status=400)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            payload = self._read_json()
            if path == "/api/commits":
                self._load_commits(payload)
            elif path == "/api/preview":
                self._render_preview(payload)
            else:
                self.send_error(404)
        except (ValueError, TypeError, KeyError, re.error) as exc:
            self._send_json({"error": str(exc)}, status=400)
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            self._send_json({"error": str(exc)}, status=400)

    def _serve_static(self, filename: str) -> None:
        content = (STATIC_DIR / filename).read_bytes()
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            raise ValueError("请求内容为空")
        if length > 2_000_000:
            raise ValueError("请求内容过大")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("请求内容必须是 JSON 对象")
        return data

    def _send_json(self, data: dict, status: int = 200) -> None:
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _list_tags(self, repo: str) -> None:
        result = subprocess.run(
            ["git", "-C", repo, "tag", "--list", "--sort=-version:refname"],
            check=True,
            capture_output=True,
            text=True,
        )
        self._send_json({"tags": result.stdout.splitlines()})

    def _load_commits(self, payload: dict) -> None:
        from .core import classify_commits, collect_commits

        repo = payload.get("repo", self.initial_repo)
        from_tag = payload.get("from_tag", "")
        to_tag = payload.get("to_tag", "")
        rules = payload.get("rules")
        if not repo or not from_tag or not to_tag:
            raise ValueError("请选择仓库路径和起止标签")
        commits = collect_commits(repo, from_tag, to_tag)
        classified = classify_commits(commits, rules=rules)
        if classified is not None:
            commits = classified
        self._send_json({"commits": commits})

    def _render_preview(self, payload: dict) -> None:
        from .core import render_markdown

        title = str(payload.get("title", "")).strip()
        commits = payload.get("commits", [])
        notes = str(payload.get("notes", "")).strip()
        from_tag = str(payload.get("from_tag", "")).strip()
        to_tag = str(payload.get("to_tag", "")).strip()
        include_other = bool(payload.get("include_other", True))
        if not isinstance(commits, list):
            raise ValueError("提交记录格式无效")
        markdown = render_markdown(title, commits, include_other=include_other)
        if from_tag and to_tag:
            lines = markdown.splitlines()
            lines.insert(1, "")
            lines.insert(2, f"> 版本范围：`{from_tag}` → `{to_tag}`")
            markdown = "\n".join(lines).rstrip() + "\n"
        if notes:
            markdown = f"{markdown.rstrip()}\n\n## 补充说明\n\n{notes}\n"
        self._send_json({"markdown": markdown})

    def log_message(self, format: str, *args: object) -> None:
        # 页面频繁预览时不向终端重复输出请求日志。
        return


def serve(host: str = "127.0.0.1", port: int = 8765, repo: str = ".") -> None:
    """启动本地 Web 审阅页面并在前台服务请求。"""

    handler = type("ConfiguredReleaseNotesHandler", (ReleaseNotesHandler,), {"initial_repo": repo})
    server = ThreadingHTTPServer((host, port), handler)
    print(f"发布说明审阅页面已启动：http://{host}:{server.server_port}")
    print("按 Ctrl+C 停止服务。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止本地服务。")
    finally:
        server.server_close()
