"""验证真实 Web API 的贡献者选择和 Release 双版本预览。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


class ContributorCreditsWebSmokeTest(unittest.TestCase):
    def test_web_selects_real_authors_and_previews_acknowledgements(self) -> None:
        with tempfile.TemporaryDirectory(prefix="临时贡献者仓库-", dir=ROOT) as temporary_directory:
            repo = Path(temporary_directory) / "repo"
            repo.mkdir()

            def git(*args: str, author: str | None = None) -> None:
                env = os.environ.copy()
                if author:
                    env.update({"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": f"{author}@example.invalid"})
                subprocess.run(
                    ["git", *args], cwd=repo, env=env, check=True,
                    capture_output=True, text=True,
                )

            git("init", "-q")
            git("config", "user.name", "提交者配置")
            git("config", "user.email", "committer@example.invalid")
            source = repo / "src" / "功能.md"
            source.parent.mkdir()
            source.write_text("基线\n", encoding="utf-8")
            git("add", "src/功能.md")
            git("commit", "-qm", "建立基线", author="基线作者")
            git("tag", "v1.0.0")

            source.write_text("新增页面\n", encoding="utf-8")
            git("commit", "-qam", "feat: 新增页面", author="王明")
            source.write_text("完善页面\n", encoding="utf-8")
            git("commit", "-qam", "fix: 完善页面", author="王明")
            guide = repo / "docs" / "指南.md"
            guide.parent.mkdir()
            guide.write_text("使用指南\n", encoding="utf-8")
            git("add", "docs/指南.md")
            git("commit", "-qm", "docs: 补充指南", author="陈青")
            git("tag", "v2.0.0")

            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part
            )
            env["PYTHONUNBUFFERED"] = "1"
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repo), "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            base_url = f"http://127.0.0.1:{port}"
            try:
                deadline = time.monotonic() + 10
                while True:
                    if server.poll() is not None:
                        stdout, stderr = server.communicate()
                        self.fail(f"Web 入口提前退出：{stdout}\n{stderr}")
                    try:
                        with urlopen(f"{base_url}/", timeout=1) as response:
                            page = response.read().decode("utf-8")
                        break
                    except (OSError, URLError):
                        if time.monotonic() >= deadline:
                            self.fail("Web 入口未能在限定时间内启动。")
                        time.sleep(0.05)
                self.assertIn("本次版本贡献者", page)
                self.assertIn("生成致谢区", page)

                def post(path: str, payload: dict) -> dict:
                    request = Request(
                        f"{base_url}{path}",
                        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urlopen(request) as response:
                        return json.loads(response.read())

                version_range = {"from_tag": "v1.0.0", "to_tag": "v2.0.0"}
                candidates = post("/api/commits", version_range)["commits"]
                contributors = post("/api/contributors", version_range)["contributors"]
                by_author = {item["author"]: item for item in contributors}
                self.assertEqual(set(by_author), {"王明", "陈青"})
                self.assertEqual(by_author["王明"]["commit_count"], 2)
                self.assertEqual(by_author["陈青"]["commit_count"], 1)
                self.assertEqual(by_author["王明"]["files"], ["src/功能.md"])
                self.assertEqual(by_author["陈青"]["files"], ["docs/指南.md"])

                selection = post("/api/contributors", {
                    **version_range,
                    "contributors": [
                        {"author": "王明", "display_name": "小王", "selected": True},
                        {"author": "陈青", "display_name": "陈青", "selected": False},
                    ],
                })
                self.assertEqual(selection["acknowledgements"], "感谢小王对本次版本的贡献。")

                preview = post("/api/preview", {
                    **version_range,
                    "commits": candidates,
                    "acknowledgements": selection["acknowledgements"],
                })
                self.assertEqual(preview["included_commit_count"], 3)
                for audience in ("user", "developer"):
                    markdown = preview["markdowns"][audience]
                    self.assertIn("## 致谢\n\n感谢小王对本次版本的贡献。", markdown)
                    self.assertNotIn("感谢陈青", markdown)

                exported = post("/api/checklist/export", {
                    **version_range,
                    "audience": "user",
                    "markdown": preview["markdowns"]["user"],
                    "acknowledgements": selection["acknowledgements"],
                    "items": [
                        {**commit, "summary": commit["subject"], "checked": True, "included": True}
                        for commit in candidates
                    ],
                })
                self.assertEqual(exported["included_count"], 3)
                self.assertIn("## 致谢\n\n感谢小王对本次版本的贡献。", exported["markdown"])
                self.assertNotIn("感谢陈青", exported["markdown"])
            finally:
                server.terminate()
                try:
                    server.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.communicate()


if __name__ == "__main__":
    unittest.main()
