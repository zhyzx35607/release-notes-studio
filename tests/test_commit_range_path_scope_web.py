"""Commit-range web API path-scope integration tests."""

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


class CommitRangePathScopeWebTest(unittest.TestCase):
    def test_load_preview_export_and_refresh_accept_path_unions(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as temporary_directory:
            repository = Path(temporary_directory) / "repository"
            repository.mkdir()

            def git(*arguments: str) -> str:
                result = subprocess.run(
                    ["git", *arguments],
                    cwd=repository,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                return result.stdout.strip()

            def commit(files: dict[str, str], subject: str, author: str) -> str:
                git("config", "user.name", author)
                for relative_path, content in files.items():
                    destination = repository / relative_path
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_text(content, encoding="utf-8")
                    git("add", "--", relative_path)
                git("commit", "-q", "-m", subject)
                return git("rev-parse", "HEAD")

            git("init", "-q")
            git("config", "user.email", "path-scope@example.invalid")
            commit({
                "components/alpha/app.py": "初始组件\n",
                "components/alpha-tools/app.py": "初始工具\n",
                "services/api/routes.py": "初始接口\n",
                "docs/guide.md": "初始文档\n",
            }, "建立初始版本", "初始作者")
            git("tag", "v1.0")
            cross_directory_hash = commit({
                "components/alpha/app.py": "更新组件\n",
                "services/api/routes.py": "更新接口\n",
            }, "feat: 更新组件与接口", "跨目录作者")
            boundary_hash = commit(
                {"components/alpha-tools/app.py": "更新工具\n"},
                "feat: 更新相邻工具",
                "边界作者",
            )
            docs_hash = commit(
                {"docs/guide.md": "更新文档\n"}, "docs: 更新指南", "文档作者"
            )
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
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repository), "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post(endpoint: str, payload: dict) -> dict:
                request = Request(
                    f"{base_url}{endpoint}",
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
                        with urlopen(base_url, timeout=1):
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                common = {
                    "repo": str(repository),
                    "from_ref": "v1.0",
                    "to_ref": "v2.0",
                }
                unmatched_payload = {**common, "path": "components/alpha/"}
                empty_draft = post(
                    "/api/commit-range-draft/unmatched",
                    {**unmatched_payload, "markdown": ""},
                )
                self.assertEqual(
                    [item["hash"] for item in empty_draft["unmatched_commits"]],
                    [cross_directory_hash],
                )

                partially_matched = post(
                    "/api/commit-range-draft/unmatched",
                    {
                        **unmatched_payload,
                        "markdown": f"- {cross_directory_hash}\n",
                    },
                )
                self.assertEqual(
                    [item["hash"] for item in partially_matched["unmatched_commits"]],
                    [],
                )

                fully_matched = post(
                    "/api/commit-range-draft/unmatched",
                    {
                        **unmatched_payload,
                        "markdown": "\n".join(
                            f"- {commit_hash}"
                            for commit_hash in (
                                cross_directory_hash,
                                boundary_hash,
                                docs_hash,
                            )
                        ),
                    },
                )
                self.assertEqual(fully_matched["unmatched_commits"], [])

                whole_range = post(
                    "/api/commit-range-draft/unmatched",
                    {**common, "markdown": ""},
                )
                self.assertEqual(
                    [item["hash"] for item in whole_range["unmatched_commits"]],
                    [cross_directory_hash, boundary_hash, docs_hash],
                )

                unfiltered = post("/api/commit-range-draft/load", {**common, "path": ""})
                self.assertEqual(
                    {entry["hash"] for entry in unfiltered["entries"]},
                    {cross_directory_hash, boundary_hash, docs_hash},
                )
                single_path = post(
                    "/api/commit-range-draft/load",
                    {**common, "path": "./components/alpha/"},
                )
                self.assertEqual(
                    [entry["hash"] for entry in single_path["entries"]],
                    [cross_directory_hash],
                )
                self.assertEqual(single_path["contributors"], ["跨目录作者"])

                union_paths = [
                    "services//api/",
                    "components/alpha",
                    "./components/alpha/",
                ]
                scoped = post(
                    "/api/commit-range-draft/load",
                    {**common, "path": union_paths},
                )
                self.assertEqual(
                    [entry["hash"] for entry in scoped["entries"]],
                    [cross_directory_hash],
                )
                self.assertEqual(scoped["contributors"], ["跨目录作者"])

                preview_payload = {
                    **common,
                    "path": union_paths,
                    "title": "多路径范围",
                    "entries": scoped["entries"],
                }
                preview = post("/api/commit-range-draft/preview", preview_payload)
                exported = post("/api/commit-range-draft/export", preview_payload)
                self.assertEqual(preview["contributors"], ["跨目录作者"])
                self.assertEqual(exported["contributors"], ["跨目录作者"])
                self.assertEqual(preview["markdown"], exported["markdown"])
                self.assertIn("更新组件与接口", preview["markdown"])
                self.assertNotIn("更新相邻工具", preview["markdown"])
                self.assertNotIn("更新指南", preview["markdown"])

                self.assertEqual(
                    post(
                        "/api/commit-range-draft/load",
                        {**common, "path": ["packages/missing"]},
                    )["entries"],
                    [],
                )

                anchor_hash = scoped["anchor_hash"]
                commit(
                    {"components/alpha-tools/app.py": "再次更新工具\n"},
                    "feat: 再次更新相邻工具",
                    "边界作者",
                )
                service_hash = commit(
                    {"services/api/routes.py": "再次更新接口\n"},
                    "feat: 再次更新接口",
                    "接口作者",
                )
                refreshed = post(
                    "/api/commit-range-draft/refresh",
                    {
                        "repo": str(repository),
                        "from_ref": "v1.0",
                        "path": union_paths,
                        "anchor_hash": anchor_hash,
                    },
                )
                self.assertEqual(
                    [entry["hash"] for entry in refreshed["entries"]], [service_hash]
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
