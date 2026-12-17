"""Incremental commit-range refresh through the real local web server."""

from __future__ import annotations

import copy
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


class CommitRangeRefreshWebTest(unittest.TestCase):
    def test_load_refresh_and_reject_stale_anchors_without_changing_client_draft(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory) / "示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(filename: str, content: str, subject: str, body: str = "") -> str:
                (repo / filename).write_text(content, encoding="utf-8")
                git("add", filename)
                command = ["commit", "-qm", subject]
                if body:
                    command.extend(("-m", body))
                git(*command)
                return git("rev-parse", "HEAD")

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "refresh-smoke@example.invalid")
            commit("README.md", "基础版本\n", "建立初始版本")
            git("tag", "v1.0")
            target_hash = commit("feature.txt", "首次发布\n", "feat: 首次发布内容")
            git("tag", "v2.0")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(repo),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            def post_error(path: str, payload: dict) -> tuple[int, dict]:
                request = Request(
                    f"{base_url}{path}",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                try:
                    with urlopen(request, timeout=5) as response:
                        self.fail(f"预期请求失败，实际返回 HTTP {response.status}")
                except HTTPError as error:
                    return error.code, json.loads(error.read().decode("utf-8"))

            try:
                deadline = time.monotonic() + 8
                while True:
                    if server.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            self.assertEqual(response.status, 200)
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                with urlopen(f"{base_url}/commit-range-draft", timeout=5) as response:
                    page = response.read().decode("utf-8")
                self.assertIn("from_ref: draftFromRef", page)

                repo_payload = {"repo": str(repo)}
                loaded = post(
                    "/api/commit-range-draft/load",
                    {**repo_payload, "from_ref": "v1.0", "to_ref": "v2.0"},
                )
                self.assertEqual(loaded["anchor_hash"], target_hash)
                self.assertRegex(loaded["anchor_hash"], r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")

                client_draft = {
                    "title": loaded["title"],
                    "entries": [dict(entry) for entry in loaded["entries"]],
                }
                client_draft["entries"][0]["title"] = "用户手工编辑的发布标题"
                original_client_draft = copy.deepcopy(client_draft)

                added_hash = commit("fix.txt", "修复内容\n", "fix: 修复新问题")
                revert_hash = commit(
                    "revert.txt",
                    "撤销内容\n",
                    'Revert "feat: 首次发布内容"',
                    f"This reverts commit {target_hash}.",
                )
                refreshed = post(
                    "/api/commit-range-draft/refresh",
                    {
                        **repo_payload,
                        "from_ref": "v1.0",
                        "anchor_hash": loaded["anchor_hash"],
                    },
                )
                self.assertEqual(refreshed["anchor_hash"], loaded["anchor_hash"])
                self.assertEqual(
                    [entry["hash"] for entry in refreshed["entries"]],
                    [added_hash, revert_hash],
                )
                self.assertEqual(refreshed["entries"][0]["subject"], "fix: 修复新问题")
                self.assertEqual(
                    refreshed["entries"][1]["revert"],
                    {
                        "source_hash": revert_hash,
                        "target_hash": target_hash,
                        "status": "exact_in_range",
                        "target_in_range": True,
                        "can_confirm_bidirectional": True,
                    },
                )

                exported_entries = [
                    dict(entry) for entry in loaded["entries"] + refreshed["entries"]
                ]
                target_entry = next(entry for entry in exported_entries if entry["hash"] == target_hash)
                revert_entry = next(entry for entry in exported_entries if entry["hash"] == revert_hash)
                target_entry["hidden"] = True
                revert_entry["hidden"] = True
                export_payload = {
                    **repo_payload,
                    "from_ref": "v1.0",
                    "to_ref": refreshed["head_hash"],
                    "title": loaded["title"],
                    "entries": exported_entries,
                }
                hidden_preview = post("/api/commit-range-draft/preview", export_payload)
                hidden_export = post("/api/commit-range-draft/export", export_payload)
                self.assertEqual(hidden_preview["markdown"], hidden_export["markdown"])
                self.assertNotIn("首次发布内容", hidden_preview["markdown"])
                self.assertNotIn("Revert", hidden_preview["markdown"])
                self.assertIn("修复新问题", hidden_preview["markdown"])

                target_entry["hidden"] = False
                revert_entry["hidden"] = False
                restored = post("/api/commit-range-draft/export", export_payload)
                self.assertIn("首次发布内容", restored["markdown"])
                self.assertIn("Revert", restored["markdown"])
                self.assertIn("feat", restored["markdown"])
                self.assertIn(f"`{target_hash}`", restored["markdown"])

                unchanged = post(
                    "/api/commit-range-draft/refresh",
                    {
                        **repo_payload,
                        "from_ref": "v1.0",
                        "anchor_hash": refreshed["head_hash"],
                    },
                )
                self.assertEqual(unchanged["head_hash"], refreshed["head_hash"])
                self.assertEqual(unchanged["entries"], [])

                git("checkout", "-q", "-b", "diverged", target_hash)
                diverged_hash = commit("side.txt", "分支内容\n", "feat: 分支独有提交")
                git("checkout", "-q", "--detach", added_hash)

                for stale_anchor in (diverged_hash, "f" * len(target_hash)):
                    with self.subTest(anchor_hash=stale_anchor):
                        status, error = post_error(
                            "/api/commit-range-draft/refresh",
                            {
                                **repo_payload,
                                "from_ref": "v1.0",
                                "anchor_hash": stale_anchor,
                            },
                        )
                        self.assertEqual(status, 400)
                        self.assertIn("请重新选择版本范围", error["error"])
                        self.assertNotIn("entries", error)
                        self.assertEqual(client_draft, original_client_draft)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
