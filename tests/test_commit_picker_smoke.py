"""提交筛选到 Release 草稿的真实 Git 与 Web 冒烟验证。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CommitPickerSmokeTest(unittest.TestCase):
    def test_selected_real_commits_generate_release_without_excluded_change(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(path: str, content: str, subject: str, body: str = "") -> None:
                destination = repo / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", path)
                git("commit", "-q", "-m", subject, "-m", body)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-smoke@example.invalid")
            commit("src/app.py", "基础版本\n", "建立初始版本")
            git("tag", "v1.0")
            commit("src/export.py", "支持批量导出\n", "新增批量导出")
            commit(
                "src/auth.py",
                "采用新令牌格式\n",
                "移除旧版令牌格式支持",
                "不兼容变更：旧版令牌不再受支持。",
            )
            git("config", "user.name", "测试维护者")
            commit("docs/internal.md", "内部维护记录\n", "补充内部维护说明")
            git("tag", "v2.0")

            host = socket.gethostbyname("localhost")
            with socket.socket() as probe:
                probe.bind((host, 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server_output_path = temp_path / "web-server.log"
            with server_output_path.open("w", encoding="utf-8") as server_output:
                server = subprocess.Popen(
                    [
                        sys.executable,
                        "-u",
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
                    env=env,
                    stdout=server_output,
                    stderr=subprocess.STDOUT,
                )
            base_url = f"http://{host}:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=10) as response:
                    return json.load(response)

            try:
                deadline = time.monotonic() + 30
                while True:
                    return_code = server.poll()
                    if return_code is not None:
                        server_output_text = server_output_path.read_text(encoding="utf-8")
                        self.fail(
                            f"网页服务提前退出，退出码 {return_code}。子进程输出："
                            f"{server_output_text or '（无输出）'}"
                        )
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            page = response.read().decode("utf-8")
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            server_output_text = server_output_path.read_text(encoding="utf-8")
                            self.fail(
                                "网页服务在 30 秒内未启动。子进程输出："
                                f"{server_output_text or '（无输出）'}"
                            )
                        time.sleep(0.05)

                self.assertIn('id="commit-selection"', page)
                self.assertIn('id="candidate-list"', page)
                self.assertIn('checkbox.setAttribute("aria-label", `选择提交 ${commit.subject}`)', page)
                self.assertIn("commit.date, commit.author", page)

                candidates = post("/api/commits", {
                    "repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0", "rules": []
                })["commits"]
                self.assertEqual(len(candidates), 3)
                self.assertTrue(all(item.get("author") and item.get("date") for item in candidates))
                self.assertTrue(all(len(item.get("files", [])) == 1 for item in candidates))
                selected = [next(item for item in candidates if item["subject"] == "新增批量导出")]
                preview = post("/api/preview", {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "v2.0 发布说明",
                    "release_date": "2026-12-10",
                    "candidate_count": len(candidates),
                    "commits": selected,
                })
                release = post("/api/release-draft", {
                    "from_tag": "v1.0", "to_tag": "v2.0", "commits": selected
                })
                contributors = post("/api/contributors", {
                    "from_tag": "v1.0", "to_tag": "v2.0", "commits": selected
                })["contributors"]
                self.assertEqual([item["author"] for item in contributors], [selected[0]["author"]])
                self.assertEqual(contributors[0]["commit_count"], 1)
                self.assertEqual(contributors[0]["files"], ["src/export.py"])
                output_path = temp_path / "所选发布说明.md"
                selected_index = candidates.index(selected[0]) + 1
                interactive = subprocess.run(
                    [
                        sys.executable, "-m", "release_notes_studio", "release",
                        "v1.0", "v2.0", "--repo", str(repo), "--select-commits",
                        "--output", str(output_path),
                    ],
                    cwd=ROOT, env=env, input=f"{selected_index}\n",
                    check=True, capture_output=True, text=True,
                )
                for expected in ("测试发布者", "变更文件", "src/export.py", selected[0]["date"]):
                    self.assertIn(expected, interactive.stdout)

                untrusted_selected = [{
                    **selected[0],
                    "author": "伪造作者",
                    "date": "2099-01-01T00:00:00+00:00",
                    "files": ["migrations/伪造.sql"],
                    "checked": True,
                    "included": True,
                }]
                reviewed_files = post("/api/changed-files", {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "commits": untrusted_selected,
                })["groups"]
                file_paths = [
                    file["path"]
                    for group in reviewed_files
                    for file in group["files"]
                ]
                reviewed_commit = reviewed_files[0]["files"][0]["commits"][0]

                checklist_items = [
                    {
                        **untrusted_selected[0],
                        "summary": "新增批量导出",
                    },
                    *[
                        {**commit, "checked": False, "included": False}
                        for commit in candidates
                        if commit["hash"] != selected[0]["hash"]
                    ],
                    {
                        "hash": "manual-smoke",
                        "subject": "手工补充发布说明",
                        "summary": "手工补充发布说明",
                        "category": "其他变更",
                        "manual": True,
                        "checked": True,
                        "included": True,
                        "files": [],
                    },
                ]
                checklist_preview = post("/api/checklist/preview", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "v2.0 核对版",
                    "items": checklist_items,
                })
                checklist_export = post("/api/checklist/export", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "title": "v2.0 核对版",
                    "items": [
                        {**item, "checked": True}
                        for item in checklist_items
                    ],
                })

                self.assertEqual(reviewed_commit["author"], selected[0]["author"])
                self.assertEqual(reviewed_commit["date"], selected[0]["date"])
                self.assertEqual(file_paths, ["src/export.py"])
                self.assertEqual(checklist_preview["pending_count"], 2)
                self.assertEqual(checklist_export["pending_count"], 0)
                for checklist_markdown in (checklist_preview["markdown"], checklist_export["markdown"]):
                    self.assertIn("新增批量导出", checklist_markdown)
                    self.assertIn("手工补充发布说明", checklist_markdown)
                    self.assertNotIn("旧版令牌", checklist_markdown)
                    self.assertNotIn("内部维护", checklist_markdown)
                    self.assertNotIn("migrations/伪造.sql", checklist_markdown)

                with self.assertRaises(HTTPError) as stale_error:
                    post("/api/checklist/export", {
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "items": [
                            *checklist_items,
                            {"hash": "f" * 40, "subject": "旧范围提交", "checked": False},
                        ],
                    })
                self.assertEqual(stale_error.exception.code, 400)

                self.assertEqual(preview["included_commit_count"], 1)
                self.assertEqual(preview["excluded_commit_count"], 2)
                self.assertIn("新增批量导出", preview["draft"]["body"])
                self.assertNotIn("旧版令牌", preview["draft"]["body"])
                self.assertEqual(release["included_commit_count"], 1)
                for audience_markdown in [
                    *preview["markdowns"].values(),
                    release["markdown"],
                    output_path.read_text(encoding="utf-8"),
                ]:
                    self.assertIn("新增批量导出", audience_markdown)
                    self.assertNotIn("旧版令牌", audience_markdown)
                    self.assertNotIn("不兼容变更", audience_markdown)
                    self.assertNotIn("内部维护", audience_markdown)
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
