"""真实多作者 Git 历史到 Release 致谢预览的冒烟验证。"""

from __future__ import annotations

import json
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from urllib.request import Request, urlopen
import unittest

from release_notes_studio import web


ROOT = Path(__file__).resolve().parents[1]


class ContributorCreditsSmokeTest(unittest.TestCase):
    def test_web_summarizes_real_authors_and_exports_selected_acknowledgements(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args: str, author: tuple[str, str] | None = None) -> str:
                env = os.environ.copy()
                if author:
                    env.update({
                        "GIT_AUTHOR_NAME": author[0],
                        "GIT_AUTHOR_EMAIL": author[1],
                        "GIT_COMMITTER_NAME": author[0],
                        "GIT_COMMITTER_EMAIL": author[1],
                    })
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env,
                )
                return result.stdout.strip()

            def commit(path: str, content: str, subject: str, author: tuple[str, str]) -> None:
                destination = repo / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", path)
                git("commit", "-q", "-m", subject, author=author)

            git("init", "-q")
            git("config", "user.name", "发布维护者")
            git("config", "user.email", "maintainer@example.invalid")
            commit("README.md", "基础版本\n", "建立基础版本", ("发布维护者", "maintainer@example.invalid"))
            git("tag", "v1.0")
            commit("src/export.py", "导出功能\n", "新增导出功能", ("Alice Chen", "alice@example.invalid"))
            commit("docs/export.md", "导出文档\n", "补充导出文档", ("Alice Chen", "alice@example.invalid"))
            commit("src/search.py", "搜索功能\n", "新增搜索功能", ("Bob Li", "bob@example.invalid"))
            git("tag", "v2.0")

            server = ThreadingHTTPServer(("127.0.0.1", 0), web._handler(repo))
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            try:
                summary = post("/api/contributors", {"from_tag": "v1.0", "to_tag": "v2.0"})
                contributors = summary["contributors"]
                alice = next(item for item in contributors if item["name"] == "Alice Chen")
                bob = next(item for item in contributors if item["name"] == "Bob Li")
                self.assertEqual(alice["commit_count"], 2)
                self.assertEqual(alice["files"], ["docs/export.md", "src/export.py"])
                self.assertEqual(bob["commit_count"], 1)

                selected = post("/api/contributors", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "contributors": [
                        {"id": alice["id"], "display_name": "爱丽丝", "selected": True},
                        {"id": bob["id"], "display_name": "鲍勃", "selected": False},
                    ],
                })
                acknowledgements = selected["markdown"]
                self.assertIn("爱丽丝（2 次提交）", acknowledgements)
                self.assertNotIn("鲍勃", acknowledgements)

                commits = post("/api/commits", {
                    "from_tag": "v1.0", "to_tag": "v2.0", "rules": [],
                })["commits"]
                preview = post("/api/preview", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "示例项目 v2.0 发布说明",
                    "release_date": "2026-12-10",
                    "commits": commits,
                    "acknowledgements": acknowledgements,
                })
                for markdown in preview["markdowns"].values():
                    self.assertIn("## 致谢", markdown)
                    self.assertIn("爱丽丝（2 次提交）", markdown)
                    self.assertNotIn("鲍勃", markdown)

                web_export = post("/api/checklist/export", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "示例项目 v2.0 发布说明",
                    "release_date": "2026-12-10",
                    "acknowledgements": acknowledgements,
                    "items": [
                        {
                            **commit,
                            "summary": commit["subject"],
                            "checked": True,
                            "included": True,
                        }
                        for commit in commits
                    ],
                })
                self.assertIn("## 致谢", web_export["markdown"])
                self.assertIn("爱丽丝（2 次提交）", web_export["markdown"])
                self.assertNotIn("鲍勃", web_export["markdown"])

                export_path = temp_path / "Release-CLI.md"
                env = os.environ.copy()
                env["PYTHONPATH"] = os.pathsep.join((str(ROOT), env.get("PYTHONPATH", ""))).rstrip(os.pathsep)
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "release_notes_studio",
                        "release",
                        "v1.0",
                        "v2.0",
                        "--repo",
                        str(repo),
                        "--project",
                        "示例项目",
                        "--include-contributors",
                        "--output",
                        str(export_path),
                    ],
                    cwd=ROOT,
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.stdout.strip(), f"Release 草稿已导出：{export_path}")
                cli_export = export_path.read_text(encoding="utf-8")
                self.assertIn("## 致谢", cli_export)
                self.assertIn("Alice Chen（2 次提交）", cli_export)
                self.assertIn("Bob Li（1 次提交）", cli_export)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
