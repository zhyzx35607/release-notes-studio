"""真实 Git 仓库上的用户版、开发者版 Web 冒烟验证。"""

from __future__ import annotations

import io
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from urllib.request import Request, urlopen
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AudienceViewsSmokeTest(unittest.TestCase):
    def test_web_exports_both_views_from_real_commit_range(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            temp = Path(temp_dir)
            repo = temp / "示例项目"
            repo.mkdir()
            temporary_storage = temp / "temporary-storage"
            storage_key = hashlib.sha256(str(repo.resolve()).encode("utf-8")).hexdigest()
            draft_dir = temporary_storage / "release-notes-studio" / "illustrated-bundle" / storage_key
            draft_dir.mkdir(parents=True)
            (draft_dir / "draft.json").write_text(
                json.dumps({
                    "title": "旧版单正文草稿",
                    "audience": "user",
                    "markdown": "磁盘中的旧格式正文",
                    "from_tag": "v1.0.0",
                    "to_tag": "v2.0.0",
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            def git(*args: str, env: dict[str, str] | None = None) -> None:
                subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True,
                    text=True, env=env,
                )

            git("init", "-q")
            git("config", "user.name", "冒烟测试")
            git("config", "user.email", "smoke")
            source_dir = repo / "src"
            source_dir.mkdir()
            document = source_dir / "模块说明.py"
            document.write_text("初始版本\n", encoding="utf-8")
            git("add", "src/模块说明.py")

            commit_env = os.environ.copy()
            commit_env.update({
                "GIT_AUTHOR_DATE": "2025-04-15T12:00:00+00:00",
                "GIT_COMMITTER_DATE": "2025-04-15T12:00:00+00:00",
            })

            def commit(subject: str, content: str, body: str = "") -> None:
                document.write_text(content + "\n", encoding="utf-8")
                git("add", "src/模块说明.py")
                args = ["commit", "-q", "-m", subject]
                if body:
                    args.extend(("-m", body))
                git(*args, env=commit_env)

            commit("chore: 初始化项目", "初始版本")
            git("tag", "v1.0.0")
            commit("feat: 新增状态筛选", "新增按状态筛选列表")
            commit(
                "fix: 修复导出换行",
                "导出时保留换行",
                "升级前请迁移旧配置，避免旧配置读取失败。",
            )
            commit("refactor: 拆分 renderer 模块", "提取 renderer 模块")
            git("tag", "v2.0.0")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["TMPDIR"] = str(temporary_storage)
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part
            )
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repo), "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=30) as response:
                    return json.load(response)

            def get_draft() -> dict:
                with urlopen(f"{base_url}/api/illustrated/draft", timeout=30) as response:
                    return json.load(response)

            try:
                page = None
                deadline = time.monotonic() + 30
                while page is None and time.monotonic() < deadline:
                    if server.poll() is not None:
                        self.fail("发布说明网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=10) as response:
                            page = response.read().decode("utf-8")
                    except OSError:
                        time.sleep(0.1)
                self.assertIsNotNone(page, "发布说明网页服务未能启动")
                self.assertIn("data-audience=\"user\"", page)
                self.assertIn("data-audience=\"developer\"", page)
                self.assertIn('href="/upgrade"', page)
                with urlopen(f"{base_url}/upgrade", timeout=10) as response:
                    guide_page = response.read().decode("utf-8")
                self.assertIn("升级指南工作台", guide_page)
                self.assertIn('href="/"', guide_page)

                # 真实磁盘中的旧版单正文 draft.json 可由 Web 入口重新读取。
                legacy = get_draft()
                self.assertEqual(legacy["title"], "旧版单正文草稿")
                self.assertEqual(legacy["markdown"], "磁盘中的旧格式正文")
                self.assertEqual(legacy["markdowns"], {
                    "user": "磁盘中的旧格式正文",
                    "developer": "",
                })

                loaded = post("/api/commits", {
                    "repo": "/不存在的外部仓库", "from_tag": "v1.0.0", "to_tag": "v2.0.0", "rules": [],
                })
                commits = loaded["commits"]
                self.assertEqual(len(commits), 3)
                self.assertEqual(
                    [commit["category"] for commit in commits],
                    ["新增功能", "修复", "其他变更"],
                )
                commits[0]["subject"] = "feat: 新增并人工校订的状态筛选"
                commits[0]["body"] = "经审阅：仅显示当前处理状态。"

                payload = {
                    "title": "v2.0.0 发布说明",
                    "release_date": "2025-04-15",
                    "notes": "人工补充：升级前请迁移旧配置。",
                    "from_tag": "v1.0.0",
                    "to_tag": "v2.0.0",
                    "include_other": True,
                    "commits": commits,
                    "audience": "user",
                }
                preview = post("/api/preview", payload)
                markdowns = preview["markdowns"]
                user_markdown = markdowns["user"]
                developer_markdown = markdowns["developer"]

                self.assertEqual(preview["markdown"], user_markdown)
                self.assertNotEqual(user_markdown, developer_markdown)
                for markdown in (user_markdown, developer_markdown):
                    self.assertIn("# v2.0.0 发布说明", markdown)
                    self.assertIn("发布日期：2025-04-15", markdown)
                    self.assertIn("人工补充：升级前请迁移旧配置。", markdown)

                self.assertIn("## 新功能", user_markdown)
                self.assertIn("新增并人工校订的状态筛选", user_markdown)
                self.assertIn("## 修复与体验优化", user_markdown)
                self.assertIn("## 升级注意事项", user_markdown)
                self.assertIn("升级前请迁移旧配置，避免旧配置读取失败。", user_markdown)
                self.assertNotIn("renderer 模块", user_markdown)
                self.assertIn("## 新增功能", developer_markdown)
                self.assertIn("feat: 新增并人工校订的状态筛选", developer_markdown)
                self.assertIn("renderer 模块", developer_markdown)
                self.assertIn("模块：src", developer_markdown)
                self.assertIn("文件：`src/模块说明.py`", developer_markdown)
                self.assertIn(commits[0]["short_hash"], developer_markdown)

                edited_user = user_markdown + "\n\n用户专属编辑。\n"
                regenerated_note = "重新生成：发布前再次核对配置。"
                regenerated = post("/api/preview", {
                    **payload,
                    "notes": regenerated_note,
                    "markdowns": {
                        "user": edited_user,
                        "developer": developer_markdown,
                    },
                    "generated_markdowns": preview["generated_markdowns"],
                })
                regenerated_markdowns = regenerated["markdowns"]
                new_generated_markdowns = regenerated["generated_markdowns"]
                self.assertEqual(regenerated_markdowns["user"], edited_user)
                self.assertIn("用户专属编辑。", regenerated_markdowns["user"])
                self.assertNotIn(regenerated_note, regenerated_markdowns["user"])
                self.assertEqual(regenerated_markdowns["developer"], new_generated_markdowns["developer"])
                for audience in ("user", "developer"):
                    self.assertNotEqual(
                        new_generated_markdowns[audience],
                        preview["generated_markdowns"][audience],
                    )
                    self.assertIn(regenerated_note, new_generated_markdowns[audience])

                edited_developer = (
                    regenerated_markdowns["developer"] + "\n\n开发者专属升级兼容说明。\n"
                )
                post("/api/illustrated/draft", {
                    "title": "v2.0.0 发布说明",
                    "from_tag": "v1.0.0",
                    "to_tag": "v2.0.0",
                    "audience": "user",
                    "markdown": edited_user,
                    "markdowns": regenerated_markdowns,
                    "generated_markdowns": new_generated_markdowns,
                })
                after_user_save = get_draft()
                self.assertEqual(after_user_save["markdowns"]["user"], edited_user)
                self.assertEqual(
                    after_user_save["markdowns"]["developer"],
                    regenerated_markdowns["developer"],
                )

                post("/api/illustrated/draft", {
                    "title": "v2.0.0 发布说明",
                    "from_tag": "v1.0.0",
                    "to_tag": "v2.0.0",
                    "audience": "developer",
                    "markdown": edited_developer,
                    "markdowns": {
                        "user": after_user_save["markdowns"]["user"],
                        "developer": edited_developer,
                    },
                    "generated_markdowns": new_generated_markdowns,
                })
                reopened = get_draft()
                self.assertEqual(reopened["markdowns"]["user"], edited_user)
                self.assertEqual(reopened["markdowns"]["developer"], edited_developer)
                self.assertEqual(reopened["markdown"], edited_developer)
                self.assertEqual(reopened["generated_markdowns"], new_generated_markdowns)

                # 以重新打开的两份正文分别导出图文 ZIP，并核对其中的 Markdown 文件。
                user_file = temp / "用户版.md"
                developer_file = temp / "开发者版.md"

                def export_markdown(markdown: str, output: Path) -> None:
                    request = Request(
                        f"{base_url}/api/illustrated/export",
                        data=json.dumps({
                            "markdown": markdown,
                            "title": "v2.0.0 发布说明",
                        }, ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urlopen(request, timeout=30) as response:
                        archive = zipfile.ZipFile(io.BytesIO(response.read()))
                    markdown_name = next(name for name in archive.namelist() if name.endswith(".md"))
                    output.write_bytes(archive.read(markdown_name))

                export_markdown(reopened["markdowns"]["user"], user_file)
                export_markdown(reopened["markdowns"]["developer"], developer_file)
                self.assertEqual(user_file.read_text(encoding="utf-8"), edited_user)
                self.assertEqual(developer_file.read_text(encoding="utf-8"), edited_developer)

                selected = post("/api/preview", {**payload, "audience": "developer"})
                self.assertEqual(selected["markdown"], developer_markdown)

                guide = post("/api/guide", {"from_ref": "v1.0.0", "to_ref": "v2.0.0"})
                self.assertIn("升级注意事项", guide["markdown"])
            finally:
                server.terminate()
                server.wait(timeout=15)


if __name__ == "__main__":
    unittest.main()
