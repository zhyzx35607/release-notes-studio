"""真实 CHANGELOG 保存版本经 Web 入口比较并导出 Markdown。"""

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

from release_notes_studio.version_compare import compare_saved_versions


ROOT = Path(__file__).resolve().parents[1]


class VersionCompareSmokeTest(unittest.TestCase):
    def test_release_title_and_empty_consecutive_sections_do_not_change_item_section(self) -> None:
        comparison = compare_saved_versions(
            {
                "version": "1.0.0",
                "body": "# Release 1.0.0\n\n## Empty section\n## Features\n- Same feature",
            },
            {
                "version": "1.1.0",
                "body": "# Release 1.1.0\n\n## Features\n- Same feature",
            },
        )

        self.assertEqual(comparison["counts"], {"added": 0, "modified": 0, "removed": 0})

    def test_saved_versions_compare_and_export_markdown(self) -> None:
        with tempfile.TemporaryDirectory(prefix=".version-compare-smoke-", dir=ROOT) as directory:
            temporary = Path(directory)
            repo = temporary / "版本比较示例"
            repo.mkdir()

            def git(*arguments: str) -> None:
                subprocess.run(["git", *arguments], cwd=repo, check=True, capture_output=True)

            git("init", "-q")
            git("config", "user.name", "版本比较冒烟测试")
            git("config", "user.email", "version-compare-smoke")
            (repo / "README.md").write_text("版本比较冒烟项目\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-qm", "初始化版本比较示例")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]

            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                filter(None, (str(ROOT), environment.get("PYTHONPATH")))
            )
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web", "--repo", str(repo),
                    "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def get_json(path: str) -> dict:
                with urlopen(base_url + path, timeout=5) as response:
                    return json.load(response)

            def post_json(path: str, payload: dict) -> dict:
                request = Request(
                    base_url + path,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            old_body = (
                "## 新增功能\n\n"
                "- 支持按标签导出\n\n"
                "- 跨章节迁移的入口\n\n"
                "## 修复\n\n"
                "- 修复发布说明文件名乱码\n"
                "- 移除旧版分享入口"
            )
            new_body = (
                "## 新增功能\n\n"
                "- 支持按标签导出\n"
                "- 新增双版本差异比较\n\n"
                "## 修复\n\n"
                "- 跨章节迁移的入口\n"
                "- 修复发布说明文件名乱码问题"
            )

            try:
                deadline = time.monotonic() + 10
                while True:
                    if server.poll() is not None:
                        self.fail("版本比较 Web 服务提前退出")
                    try:
                        with urlopen(base_url + "/timeline", timeout=1) as response:
                            timeline_page = response.read().decode("utf-8")
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("版本比较 Web 服务启动超时")
                        time.sleep(0.05)

                self.assertIn("比较已保存版本", timeline_page)
                self.assertIn("/api/version-compare", timeline_page)
                for control in ("detail-old", "detail-new", "detail-compare", "compare-old", "compare-new", "compare-run", "compare-download"):
                    self.assertIn(f'id="{control}"', timeline_page)

                for version, release_date, body in (
                    ("1.0.0", "2025-01-01", old_body),
                    ("1.1.0", "2025-02-01", new_body),
                ):
                    saved = post_json("/api/changelog/write", {
                        "version": version,
                        "date": release_date,
                        "body": body,
                    })
                    self.assertIn(version, saved["markdown"])

                changelog = get_json("/api/changelog")
                self.assertEqual(
                    [entry["version"] for entry in changelog["entries"]],
                    ["1.1.0", "1.0.0"],
                )
                saved_bodies = {entry["version"]: entry["body"] for entry in changelog["entries"]}
                self.assertEqual(saved_bodies, {"1.0.0": old_body, "1.1.0": new_body})

                versions = get_json("/api/timeline")["entries"]
                self.assertEqual(
                    {entry["version"] for entry in versions},
                    {"1.0.0", "1.1.0"},
                )

                result = post_json("/api/version-compare", {
                    "old_version": "1.0.0",
                    "new_version": "1.1.0",
                })
                comparison = result["comparison"]
                self.assertEqual(comparison["counts"], {"added": 1, "modified": 2, "removed": 1})
                self.assertEqual([item["text"] for item in comparison["added"]], ["新增双版本差异比较"])
                edited_item = next(
                    item for item in comparison["modified"]
                    if item["before"]["text"] == "修复发布说明文件名乱码"
                )
                moved_item = next(
                    item for item in comparison["modified"]
                    if item["before"]["text"] == "跨章节迁移的入口"
                )
                self.assertEqual(edited_item["after"]["text"], "修复发布说明文件名乱码问题")
                self.assertEqual(moved_item["before"]["section"], "新增功能")
                self.assertEqual(moved_item["after"]["section"], "修复")
                self.assertEqual([item["text"] for item in comparison["removed"]], ["移除旧版分享入口"])

                references = [
                    comparison["added"][0],
                    edited_item["before"],
                    edited_item["after"],
                    moved_item["before"],
                    moved_item["after"],
                    comparison["removed"][0],
                ]
                for reference in references:
                    self.assertTrue(reference["version_id"])
                    self.assertGreater(reference["line"], 0)
                    detail = post_json("/api/timeline/detail", {"version": reference["version"]})
                    self.assertEqual(detail["entry"]["version"], reference["version"])
                    self.assertIn(reference["text"], detail["entry"]["body"])
                    source_line = detail["entry"]["body"].splitlines()[reference["line"] - 1]
                    self.assertIn(reference["text"], source_line)

                markdown = result["markdown"]
                for expected in (
                    "# 版本差异：1.0.0 → 1.1.0",
                    "## 新增（1）",
                    "## 修改（2）",
                    "章节：新增功能 → 修复",
                    "## 移除（1）",
                    "新增双版本差异比较",
                    "修复发布说明文件名乱码问题",
                    "移除旧版分享入口",
                ):
                    self.assertIn(expected, markdown)

                export_path = temporary / "版本差异-1.0.0-1.1.0.md"
                export_path.write_text(markdown, encoding="utf-8")
                self.assertEqual(export_path.read_text(encoding="utf-8"), markdown)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
