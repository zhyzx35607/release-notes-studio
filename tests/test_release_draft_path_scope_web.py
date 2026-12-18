"""Release draft web path-scope integration tests."""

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


class ReleaseDraftPathScopeWebTest(unittest.TestCase):
    def test_release_draft_filters_multiple_directories_and_reports_empty_scope(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as temporary_directory:
            temporary = Path(temporary_directory)
            repository = temporary / "repository"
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

            def commit(files: dict[str, str], subject: str) -> None:
                for relative_path, content in files.items():
                    destination = repository / relative_path
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_text(content, encoding="utf-8")
                    git("add", relative_path)
                git("commit", "-q", "-m", subject)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-path-scope@example.invalid")
            commit({
                "components/client/app.py": "初始客户端\n",
                "services/api/routes.py": "初始接口\n",
                "docs/guide.md": "初始文档\n",
            }, "建立初始版本")
            git("tag", "v1.0")
            commit({
                "components/client/app.py": "更新客户端\n",
                "services/api/routes.py": "更新接口\n",
            }, "feat: 更新客户端和接口")
            commit({"docs/guide.md": "更新文档\n"}, "docs: 更新指南")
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

            def post(payload: dict) -> dict:
                request = Request(
                    f"{base_url}/api/release-draft",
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

                scoped = post({
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "paths": ["components/client", "services/api"],
                })
                release_items = scoped["draft"]["release_items"]
                self.assertEqual(scoped["included_commit_count"], 1)
                self.assertEqual(scoped["candidate_count"], 1)
                self.assertEqual(len(release_items), 1)
                self.assertEqual(release_items[0]["subject"], "feat: 更新客户端和接口")
                self.assertEqual(
                    set(release_items[0]["files"]),
                    {"components/client/app.py", "services/api/routes.py"},
                )

                with self.assertRaises(HTTPError) as empty_scope:
                    post({
                        "repo": str(repository),
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "paths": ["packages/missing"],
                    })
                error = json.loads(empty_scope.exception.read().decode("utf-8"))
                self.assertEqual(empty_scope.exception.code, 400)
                self.assertIn("没有提交", error["error"])

                unfiltered = post({
                    "repo": str(repository), "from_tag": "v1.0", "to_tag": "v2.0",
                })
                empty_paths = post({
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "paths": [],
                })
                self.assertEqual(unfiltered["included_commit_count"], 2)
                self.assertEqual(empty_paths["included_commit_count"], 2)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
