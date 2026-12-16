"""真实 Git 提交范围到可编辑 Markdown 草稿的冒烟验证。"""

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

from release_notes_studio.commit_range_draft import apply_edits, read_draft, render_markdown


ROOT = Path(__file__).resolve().parents[1]


class CommitRangeDraftSmokeTest(unittest.TestCase):
    def test_git_range_module_and_cli_merge_duplicates_and_hide_internal_commit(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            workdir = Path(temporary_directory)
            repo = workdir / "示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(path: str, content: str, subject: str) -> None:
                destination = repo / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", path)
                git("commit", "-qm", subject)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-smoke@example.invalid")
            commit("src/app.py", "基础版本\n", "建立初始版本")
            git("tag", "v1.0")
            commit("src/export.py", "支持批量导出\n", "feat: 新增批量导出")
            commit("src/export.py", "支持批量导出\n第二次提交\n", "feat: 新增批量导出")
            commit("docs/internal.md", "内部维护记录\n", "docs: 更新内部维护说明")
            git("tag", "v2.0")

            title = "示例项目 v2.0 变更说明"
            draft = read_draft(repo, "v1.0", "v2.0", title=title)
            self.assertEqual(len(draft["entries"]), 3)
            self.assertEqual(
                [entry["category"] for entry in draft["entries"]].count("新增功能"),
                2,
            )
            self.assertEqual(sum(entry["hidden"] for entry in draft["entries"]), 1)

            custom_category_draft = read_draft(
                repo,
                "v1.0",
                "v2.0",
                rules=[{"pattern": "feat:", "category": "产品体验"}],
            )
            custom_category_entries = apply_edits(
                custom_category_draft["entries"], custom_category_draft["entries"]
            )
            self.assertEqual(custom_category_entries[0]["category"], "产品体验")

            edited_entries = apply_edits(
                draft["entries"],
                [
                    {
                        "hash": entry["hash"],
                        "title": entry["title"],
                        "category": entry["category"],
                        "hidden": entry["hidden"],
                    }
                    for entry in draft["entries"]
                ],
            )
            preview_markdown = render_markdown(title, edited_entries, merge_duplicates=True)
            self.assertEqual(preview_markdown.count("- 新增批量导出"), 1)
            self.assertNotIn("更新内部维护说明", preview_markdown)

            output = workdir / "导出" / "发布说明.md"
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    "v1.0",
                    "v2.0",
                    "--repo",
                    str(repo),
                    "--title",
                    title,
                    "--merge-duplicates",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )

            self.assertEqual(output.read_text(encoding="utf-8"), preview_markdown)

            host = "127.0.0.1"
            with socket.socket() as probe:
                probe.bind((host, 0))
                port = probe.getsockname()[1]
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(repo),
                    "--host",
                    host,
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://{host}:{port}"

            def post(path: str, payload: dict) -> dict:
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
                        with urlopen(f"{base_url}/commit-range-draft", timeout=1) as response:
                            self.assertEqual(response.status, 200)
                            self.assertIn("text/html", response.headers["Content-Type"])
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                request_payload = {
                    "repo": str(repo),
                    "from_ref": "v1.0",
                    "to_ref": "v2.0",
                }
                loaded = post("/api/commit-range-draft/load", request_payload)
                web_entries = [dict(entry) for entry in loaded["entries"]]
                for entry in web_entries:
                    if entry["category"] == "新增功能":
                        entry["title"] = "网页编辑后的批量导出"

                first_merge_sources = web_entries[:2]
                first_merge = post(
                    "/api/commit-range-draft/merge-preview",
                    {
                        **request_payload,
                        "entries": web_entries,
                        "selected_hashes": [entry["hash"] for entry in first_merge_sources],
                    },
                )
                merged_row = first_merge["entry"]
                second_merge_entries = [merged_row, web_entries[2]]
                second_merge_hashes = [
                    *merged_row["source_hashes"],
                    web_entries[2]["hash"],
                ]
                second_merge = post(
                    "/api/commit-range-draft/merge-preview",
                    {
                        **request_payload,
                        "entries": second_merge_entries,
                        "selected_hashes": second_merge_hashes,
                    },
                )
                self.assertEqual(
                    second_merge["entry"]["source_hashes"],
                    [entry["hash"] for entry in web_entries],
                )
                self.assertEqual(
                    [entry["hash"] for entry in second_merge["sources"]],
                    [entry["hash"] for entry in web_entries],
                )

                web_preview_payload = {
                    **request_payload,
                    "title": title,
                    "entries": web_entries,
                    "merge_duplicates": True,
                }
                web_preview = post(
                    "/api/commit-range-draft/preview", web_preview_payload
                )
                web_export = post(
                    "/api/commit-range-draft/export", web_preview_payload
                )
                self.assertEqual(web_preview["markdown"], web_export["markdown"])
                self.assertEqual(web_preview["markdown"].count("- 网页编辑后的批量导出"), 1)
                self.assertNotIn("更新内部维护说明", web_preview["markdown"])
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
