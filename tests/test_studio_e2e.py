"""真实 Git → CLI 草稿 → 本地 HTTP 审阅与 Markdown 导出的闭环。"""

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


ROOT = Path(__file__).resolve().parents[1]


class StudioEndToEndTest(unittest.TestCase):
    def test_generate_review_edit_and_export(self) -> None:
        with tempfile.TemporaryDirectory(prefix=".release-notes-tests-", dir=ROOT) as directory:
            temporary = Path(directory)
            repo = temporary / "示例项目"
            repo.mkdir()

            def git(*arguments: str) -> None:
                subprocess.run(["git", *arguments], cwd=repo, check=True, capture_output=True)

            def commit(subject: str) -> None:
                with (repo / "模块说明.md").open("a", encoding="utf-8") as document:
                    document.write(subject + "\n")
                git("add", "模块说明.md")
                git("commit", "-qm", subject)

            git("init", "-q")
            git("config", "user.name", "冒烟测试")
            git("config", "user.email", "release-notes-test")
            git("config", "commit.gpgsign", "false")
            commit("chore: 初始化示例")
            git("tag", "v1.0")
            commit("feat: 新增提交筛选")
            commit("fix: 修复空格路径")
            commit("docs: 整理操作说明")
            git("tag", "v2.0")
            commit("fix: 修复下一版本的问题")

            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), environment.get("PYTHONPATH"))))
            environment["TMPDIR"] = str(temporary)
            rules = [{"pattern": "^docs:", "category": "文档"}]
            rules_file = temporary / "分类规则.json"
            rules_file.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            draft_path = temporary / "输出" / "v2.0.md"
            generated = subprocess.run(
                [sys.executable, "-m", "release_notes_studio", "generate", "v1.0", "v2.0",
                 "--repo", str(repo), "--rules", str(rules_file), "--exclude-other", "-o", str(draft_path)],
                cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(generated.returncode, 0, generated.stderr)
            draft = draft_path.read_text(encoding="utf-8")
            for expected in ("## 新增功能", "## 修复", "## 文档", "新增提交筛选", "修复空格路径", "整理操作说明"):
                self.assertIn(expected, draft)
            self.assertNotIn("初始化示例", draft)
            self.assertNotIn("下一版本", draft)

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            server = subprocess.Popen(
                [sys.executable, "-m", "release_notes_studio", "web", "--repo", str(repo),
                 "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    base_url + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            try:
                deadline = time.monotonic() + 10
                while True:
                    if server.poll() is not None:
                        self.fail("Web CLI 服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            self.assertIn("发布说明", response.read().decode("utf-8"))
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("Web CLI 服务启动超时")
                        time.sleep(0.05)

                version_range = {"from_tag": "v1.0", "to_tag": "v2.0"}
                loaded = post("/api/commits", {**version_range, "rules": rules})
                self.assertEqual(loaded["candidate_count"], 3)
                self.assertEqual([item["category"] for item in loaded["commits"]], ["新增功能", "修复", "文档"])
                selected = {**loaded["commits"][1], "subject": "修复路径空格问题", "category": "兼容性"}
                preview = post("/api/preview", {
                    **version_range, "title": "v2.0 发布说明", "commits": [selected], "audience": "developer",
                })
                self.assertEqual(preview["included_commit_count"], 1)
                self.assertIn("## 兼容性", preview["markdown"])
                self.assertIn("修复路径空格问题", preview["markdown"])
                self.assertNotIn("新增提交筛选", preview["markdown"])
                self.assertNotIn("整理操作说明", preview["markdown"])

                edited = preview["markdown"] + "\n## 审阅补充\n\n已核对中文路径。\n"
                exported = post("/api/checklist/export", {
                    **version_range, "markdown": edited,
                    "items": [{**selected, "checked": True, "included": True}],
                })
                self.assertEqual(exported["included_count"], 1)
                self.assertEqual(exported["pending_count"], 0)
                self.assertEqual(exported["markdown"], edited)
                export_path = temporary / "审阅结果.md"
                export_path.write_text(exported["markdown"], encoding="utf-8")
                self.assertIn("已核对中文路径。", export_path.read_text(encoding="utf-8"))
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
