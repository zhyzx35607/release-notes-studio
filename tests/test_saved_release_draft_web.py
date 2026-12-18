"""保存完整 Release Markdown 并通过真实 HTTP 服务重新打开。"""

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
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import unittest


ROOT = Path(__file__).resolve().parents[1]
API_PATH = "/api/release-draft/saved"


class SavedReleaseDraftWebTest(unittest.TestCase):
    def test_save_load_restart_and_validate_release_drafts(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as temporary_directory:
            temporary = Path(temporary_directory)
            repository = temporary / "仓库"
            repository.mkdir()
            environment = os.environ.copy()
            environment["TMPDIR"] = temporary_directory
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)

            def start_server() -> tuple[subprocess.Popen, str]:
                with socket.socket() as probe:
                    probe.bind(("127.0.0.1", 0))
                    port = probe.getsockname()[1]
                process = subprocess.Popen(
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
                deadline = time.monotonic() + 8
                while True:
                    if process.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1):
                            return process, base_url
                    except OSError:
                        if time.monotonic() >= deadline:
                            process.terminate()
                            process.wait(timeout=5)
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

            def stop_server(process: subprocess.Popen) -> None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)

            def get(base_url: str, path: str) -> dict:
                with urlopen(base_url + path, timeout=5) as response:
                    return json.load(response)

            def post(base_url: str, payload: dict, path: str = API_PATH) -> dict:
                request = Request(
                    base_url + path,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            def post_error(base_url: str, payload: dict) -> tuple[int, dict]:
                request = Request(
                    base_url + API_PATH,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                try:
                    with urlopen(request, timeout=5) as response:
                        self.fail(f"预期请求失败，实际返回 HTTP {response.status}")
                except HTTPError as error:
                    return error.code, json.loads(error.read().decode("utf-8"))

            def query(from_tag: str, to_tag: str, paths: list[str] | None = None) -> str:
                parameters = [
                    ("repo", str(repository)),
                    ("from_tag", from_tag),
                    ("to_tag", to_tag),
                ]
                if paths:
                    parameters.extend(("paths", path) for path in paths)
                return f"{API_PATH}?{urlencode(parameters)}"

            release_items = [{
                "hash": "0123456789abcdef0123456789abcdef01234567",
                "short_hash": "0123456",
                "subject": "feat!: 更新导出协议",
                "body": "需要重新生成访问令牌。",
                "category": "功能",
                "files": ["src/export.py"],
                "references": [{
                    "title": "问题 #42",
                    "url": "https://example.invalid/issues/42",
                }],
                "included": True,
                "user_included": True,
                "breaking_change": True,
                "migration_steps": "先升级至 2.0，再重新生成访问令牌。",
            }]
            document = {
                "schema_version": 1,
                "from_ref": "v1.0",
                "to_ref": "v2.0",
                "audience": "developer",
                "markdowns": {
                    "user": "# 用户版\n\n第一行\n迁移提醒\n",
                    "developer": "# 开发者版\r\n\r\nAPI 顺序\r\n数据库顺序\r\n",
                },
                "generated_markdowns": {
                    "user": "原用户版基线\n",
                    "developer": "原开发者版基线\r\n",
                },
                "fields": {
                    "title": "发布说明 标题",
                    "summary": "摘要",
                    "include_other": "false",
                    "release_items": json.dumps(release_items, ensure_ascii=False),
                },
            }
            first_server, base_url = start_server()
            try:
                self.assertEqual(get(base_url, query("v1.0", "v2.0")), {
                    "found": False, "saved_draft": None,
                })
                saved = post(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "saved_draft": document,
                })
                self.assertEqual(saved, {"found": True, "saved_draft": document})
                self.assertEqual(get(base_url, query("v1.0", "v2.0")), saved)
                self.assertEqual(get(base_url, query("v1.0", "v2.0", [])), saved)
                empty_paths_saved = post(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "paths": [],
                    "saved_draft": document,
                })
                self.assertEqual(empty_paths_saved, saved)

                client_paths = ["components/client"]
                api_paths = ["services/api"]
                client_document = {
                    **document,
                    "fields": {**document["fields"], "title": "客户端专属草稿"},
                }
                api_document = {
                    **document,
                    "fields": {**document["fields"], "title": "接口专属草稿"},
                }
                client_saved = post(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "paths": client_paths,
                    "saved_draft": client_document,
                })
                api_saved = post(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "paths": api_paths,
                    "saved_draft": api_document,
                })
                self.assertEqual(
                    get(base_url, query("v1.0", "v2.0", client_paths)), client_saved,
                )
                self.assertEqual(
                    get(base_url, query("v1.0", "v2.0", api_paths)), api_saved,
                )
                combined_paths = ["services/api", "components/client"]
                combined_document = {
                    **document,
                    "fields": {**document["fields"], "title": "双目录草稿"},
                }
                combined_saved = post(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "paths": combined_paths,
                    "saved_draft": combined_document,
                })
                self.assertEqual(
                    get(base_url, query("v1.0", "v2.0", ["services/api", "components/client"])),
                    combined_saved,
                )
                self.assertEqual(
                    get(base_url, query("v1.0", "v2.0", ["components/client", "services/api"])),
                    combined_saved,
                )
                self.assertEqual(get(base_url, query("v1.0", "v2.0")), saved)

                other_range = {**document, "from_ref": "v1.0", "to_ref": "v3.0"}
                other_saved = post(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v3.0",
                    "saved_draft": other_range,
                })
                self.assertEqual(other_saved["saved_draft"], other_range)
                self.assertEqual(get(base_url, query("v1.0", "v2.0")), saved)

                status, error = post_error(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "saved_draft": {**document, "to_ref": "v3.0"},
                })
                self.assertEqual(status, 400)
                self.assertIn("范围不一致", error["error"])

                status, error = post_error(base_url, {
                    "repo": str(repository),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "saved_draft": {**document, "audience": "unknown"},
                })
                self.assertEqual(status, 400)
                self.assertIn("audience", error["error"])

                with self.assertRaises(HTTPError) as missing_range:
                    urlopen(base_url + f"{API_PATH}?{urlencode({'repo': str(repository)})}", timeout=5)
                self.assertEqual(missing_range.exception.code, 400)
            finally:
                stop_server(first_server)

            restarted_server, restarted_url = start_server()
            try:
                reloaded = get(restarted_url, query("v1.0", "v2.0"))
                self.assertEqual(reloaded, {"found": True, "saved_draft": document})
                self.assertEqual(
                    reloaded["saved_draft"]["markdowns"]["developer"].splitlines(),
                    ["# 开发者版", "", "API 顺序", "数据库顺序"],
                )
                self.assertEqual(reloaded["saved_draft"]["audience"], "developer")
                reloaded_fields = reloaded["saved_draft"]["fields"]
                self.assertEqual(json.loads(reloaded_fields["release_items"]), release_items)
                self.assertEqual(reloaded_fields["include_other"], "false")
                self.assertEqual(reloaded["saved_draft"]["markdowns"]["user"], "# 用户版\n\n第一行\n迁移提醒\n")
            finally:
                stop_server(restarted_server)


if __name__ == "__main__":
    unittest.main()
