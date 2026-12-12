"""网页与命令行汇总已保存的组件发布草稿。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ComponentOverviewSmokeTest(unittest.TestCase):
    def test_web_and_cli_export_the_same_reordered_saved_drafts(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            workspace = Path(temporary_directory)
            repository = workspace / "overview-repo"
            draft_directory = repository / "drafts"
            draft_directory.mkdir(parents=True)
            client_path = draft_directory / "client-release.md"
            server_path = draft_directory / "server-release.md"
            (repository / "RELEASE_VALIDATION.md").write_text(
                "# Release 草稿验证记录 v9.9.9\n\n"
                "## 问题修复\n- 临时验证说明\n",
                encoding="utf-8",
            )
            self._create_release_draft(
                workspace / "client-repo",
                project="客户端",
                from_version="v3.1.0",
                to_version="v3.2.0",
                changes=(
                    ("feat: 客户端新增离线缓存", "src/cache.py", "# 离线缓存\n"),
                    ("fix: 修复客户端登录状态恢复", "src/auth.py", "# 登录状态恢复\n"),
                ),
                download_url="https://example.com/client/v3.2.0",
                docs_url="https://example.com/docs/client",
                output=client_path,
                release_date="2026-12-10",
            )
            self._create_release_draft(
                workspace / "server-repo",
                project="服务端",
                from_version="v5.0.0",
                to_version="v5.1.0",
                changes=(
                    ("feat: 服务端支持批量任务调度", "src/scheduler.py", "# 批量任务调度\n"),
                    ("fix: 修复服务端会话令牌轮换", "src/session.py", "# 会话令牌轮换\n"),
                ),
                download_url="https://example.com/server/v5.1.0",
                docs_url="https://example.com/docs/server",
                output=server_path,
                release_date="2026-12-11",
            )
            original_drafts = {
                path: path.read_bytes() for path in (client_path, server_path)
            }

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(repository),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def get_json(path: str) -> dict:
                with urlopen(f"{base_url}{path}", timeout=5) as response:
                    return json.load(response)

            def post_json(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            try:
                deadline = time.monotonic() + 8
                while True:
                    if server.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(f"{base_url}/overview", timeout=1) as response:
                            page = response.read().decode("utf-8")
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                self.assertIn("选择组件草稿", page)
                self.assertIn("上移", page)
                self.assertIn("下移", page)
                self.assertIn("下载 Markdown", page)

                query = "?" + urlencode({"repo": str(repository)})
                listed = get_json("/api/overview/sources" + query)["sources"]
                self.assertEqual(
                    {Path(item["source"]).name for item in listed},
                    {client_path.name, server_path.name},
                )
                by_name = {Path(item["source"]).name: item for item in listed}

                # 网页的上移/下移会改变选择器行顺序；提交时按 DOM 顺序发送。
                reordered_sources = [
                    {
                        "source": by_name[server_path.name]["source"],
                        "component": "服务端",
                    },
                    {
                        "source": by_name[client_path.name]["source"],
                        "component": "客户端",
                    },
                ]
                web_result = post_json(
                    "/api/overview/preview",
                    {
                        "repo": str(repository),
                        "sources": reordered_sources,
                        "order": [0, 1],
                        "title": "全产品 3.2 版本总览",
                        "release_date": "2026-12-12",
                        "summary": "客户端与服务端同步更新。",
                    },
                )
                web_markdown = web_result["markdown"]
                self.assertLess(web_markdown.index("## 服务端"), web_markdown.index("## 客户端"))
                self.assertLess(web_markdown.index("**组件版本：** 5.1.0"), web_markdown.index("## 客户端"))
                self.assertEqual(web_markdown.count("**条目数量：** 2"), 2)
                for preserved in (
                    "# 全产品 3.2 版本总览",
                    "**组件版本：** 5.1.0",
                    "**组件版本：** 3.2.0",
                    "### 新增功能",
                    "### 问题修复",
                    "feat: 服务端支持批量任务调度",
                    "fix: 修复服务端会话令牌轮换",
                    "feat: 客户端新增离线缓存",
                    "fix: 修复客户端登录状态恢复",
                    "https://example.com/server/v5.1.0",
                    "https://example.com/docs/server",
                    "https://example.com/client/v3.2.0",
                    "https://example.com/docs/client",
                ):
                    self.assertIn(preserved, web_markdown)
                # 链接在总览中仍是可点击的 Markdown，且不会被渲染成孤立 URL。
                self.assertIn(
                    "[下载版本](https://example.com/server/v5.1.0)",
                    web_markdown,
                )
                self.assertIn(
                    "[查看文档](https://example.com/docs/client)",
                    web_markdown,
                )

                output_path = repository / "统一版本总览.md"
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "release_notes_studio",
                        "overview",
                        str(client_path),
                        str(server_path),
                        "--component",
                        "客户端",
                        "--component",
                        "服务端",
                        "--order",
                        "1,0",
                        "--title",
                        "全产品 3.2 版本总览",
                        "--date",
                        "2026-12-12",
                        "--summary",
                        "客户端与服务端同步更新。",
                        "--output",
                        str(output_path),
                    ],
                    cwd=ROOT,
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                self.assertIn("包含 2 个组件", result.stdout)
                cli_markdown = output_path.read_text(encoding="utf-8")
                self.assertEqual(cli_markdown, web_markdown)
                self.assertEqual(
                    {path: path.read_bytes() for path in original_drafts},
                    original_drafts,
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)

    def test_json_draft_preserves_custom_entry_and_source_bytes(self):
        """JSON 草稿也能直接进入 CLI 总览，且来源文件保持不变。"""
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            workspace = Path(temporary_directory)
            client = workspace / "客户端.json"
            server = workspace / "服务端.json"
            client.write_text(
                json.dumps(
                    {
                        "component": "客户端",
                        "version": "v2.4.0",
                        "date": "2026-12-01",
                        "sections": {
                            "新增功能": ["支持离线缓存"],
                            "兼容性": ["保留旧版配置格式"],
                        },
                        "references": [
                            {"title": "升级文档", "url": "https://example.com/client/upgrade"}
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            server.write_text(
                json.dumps(
                    {
                        "component": "服务端",
                        "version": "v7.0.0",
                        "date": "2026-12-02",
                        "sections": {"问题修复": ["修复任务重试"]},
                        "download_url": "https://example.com/server/v7.0.0",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            originals = {path: path.read_bytes() for path in (client, server)}
            output = workspace / "总览.md"
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "overview",
                    str(client),
                    str(server),
                    "--order",
                    "1,0",
                    "--title",
                    "整套产品 v7.0 总览",
                    "--date",
                    "2026-12-12",
                    "--summary",
                    "客户端与服务端更新。",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            markdown = output.read_text(encoding="utf-8")
            self.assertLess(markdown.index("## 服务端"), markdown.index("## 客户端"))
            self.assertIn("### 兼容性", markdown)
            self.assertIn("保留旧版配置格式", markdown)
            self.assertIn("[升级文档](https://example.com/client/upgrade)", markdown)
            self.assertIn("[下载版本](https://example.com/server/v7.0.0)", markdown)
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def _create_release_draft(
        self,
        component_repo: Path,
        *,
        output: Path,
        project: str,
        from_version: str,
        to_version: str,
        changes: tuple[tuple[str, str, str], ...],
        download_url: str,
        docs_url: str,
        release_date: str,
    ) -> None:
        component_repo.mkdir(parents=True)

        def git(*args: str) -> None:
            subprocess.run(
                ["git", "-C", str(component_repo), *args],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        git("init", "-q")
        git("config", "user.name", "发布草稿冒烟测试")
        git("config", "user.email", "release-smoke@example.invalid")
        baseline = component_repo / "README.md"
        baseline.write_text(f"{project} 初始版本\n", encoding="utf-8")
        git("add", "README.md")
        git("commit", "-m", "chore: 初始化组件仓库")
        git("tag", from_version)

        for subject, relative_path, content in changes:
            changed_file = component_repo / relative_path
            changed_file.parent.mkdir(parents=True, exist_ok=True)
            changed_file.write_text(content, encoding="utf-8")
            git("add", relative_path)
            git("commit", "-m", subject)
        git("tag", to_version)

        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            (str(ROOT), env.get("PYTHONPATH", ""))
        ).rstrip(os.pathsep)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "release",
                from_version,
                to_version,
                "--repo",
                str(component_repo),
                "--project",
                project,
                "--date",
                release_date,
                "--download-url",
                download_url,
                "--docs-url",
                docs_url,
                "--output",
                str(output),
            ],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )


if __name__ == "__main__":
    unittest.main()
