"""通过真实 HTTP 服务比较已保存的 Release 草稿。"""

from __future__ import annotations

import json
import hashlib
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
SAVED_API_PATH = "/api/release-draft/saved"
DIFF_API_PATH = "/api/release-draft/diff"
DRAFT_LIST_API_PATH = "/api/release-draft/list"


class ReleaseDraftDiffWebTest(unittest.TestCase):
    def test_saved_draft_diff_selects_audience_and_preserves_source_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repository = Path(temporary_directory) / "仓库"
            repository.mkdir()
            environment = os.environ.copy()
            environment["TMPDIR"] = temporary_directory
            environment["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
            )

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

            def stop_server() -> None:
                if process.poll() is not None:
                    return
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)

            self.addCleanup(stop_server)
            deadline = time.monotonic() + 8
            while True:
                if process.poll() is not None:
                    self.fail("网页服务提前退出")
                try:
                    with urlopen(base_url, timeout=1):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        self.fail("网页服务未在时限内启动")
                    time.sleep(0.05)

            def post_saved_draft(from_tag: str, to_tag: str, document: dict) -> None:
                request = Request(
                    base_url + SAVED_API_PATH,
                    data=json.dumps({
                        "repo": str(repository),
                        "from_tag": from_tag,
                        "to_tag": to_tag,
                        "saved_draft": document,
                    }, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    saved = json.load(response)
                self.assertTrue(saved["found"])
                self.assertEqual(saved["saved_draft"], document)

            def get_diff(*, audience: str | None = None, after_to_tag: str = "v3.0") -> dict:
                query = {
                    "before_from_tag": "v1.0",
                    "before_to_tag": "v2.0",
                    "after_from_tag": "v1.0",
                    "after_to_tag": after_to_tag,
                }
                if audience is not None:
                    query["audience"] = audience
                with urlopen(f"{base_url}{DIFF_API_PATH}?{urlencode(query)}", timeout=5) as response:
                    return json.load(response)

            before = {
                "schema_version": 1,
                "from_ref": "v1.0",
                "to_ref": "v2.0",
                "audience": "user",
                "markdowns": {
                    "user": "# 用户版\n\n- 删除的用户项目\n- 不变的用户项目\n",
                    "developer": "# 开发者版\n\n- 删除的开发者项目\n- 不变的开发者项目\n",
                },
                "generated_markdowns": {"user": "", "developer": ""},
                "fields": {},
            }
            after = {
                "schema_version": 1,
                "from_ref": "v1.0",
                "to_ref": "v3.0",
                "audience": "developer",
                "markdowns": {
                    "user": "# 用户版\n\n- 新增的用户项目\n- 不变的用户项目\n",
                    "developer": "# 开发者版\n\n- 新增的开发者项目\n- 不变的开发者项目\n",
                },
                "generated_markdowns": {"user": "", "developer": ""},
                "fields": {},
            }
            post_saved_draft("v1.0", "v2.0", before)
            post_saved_draft("v1.0", "v3.0", after)
            draft_directory = repository / ".release-notes-studio" / "release-drafts"
            guide_range = hashlib.sha256("v1.0\0v9.0".encode("utf-8")).hexdigest()[:20]
            (draft_directory / f"{guide_range}.json").write_text(
                json.dumps({"from_ref": "v1.0", "to_ref": "v9.0"}), encoding="utf-8"
            )
            (draft_directory / "invalid-release.json").write_text("{}", encoding="utf-8")
            with urlopen(
                f"{base_url}{DRAFT_LIST_API_PATH}?{urlencode({'repo': str(repository)})}",
                timeout=5,
            ) as response:
                listed_drafts = json.load(response)["drafts"]
            self.assertEqual(
                {(draft["from_ref"], draft["to_ref"]) for draft in listed_drafts},
                {("v1.0", "v2.0"), ("v1.0", "v3.0")},
            )
            self.assertTrue(all(draft["label"] for draft in listed_drafts))
            original_json_files = {
                path.relative_to(draft_directory): path.read_bytes()
                for path in draft_directory.glob("*.json")
            }

            for audience, added, removed, unchanged, excluded in (
                ("user", "新增的用户项目", "删除的用户项目", "不变的用户项目", "开发者项目"),
                ("developer", "新增的开发者项目", "删除的开发者项目", "不变的开发者项目", "用户项目"),
            ):
                result = get_diff(audience=audience)
                markdown = result["markdown"]
                self.assertIn("新增", markdown)
                self.assertIn("删除", markdown)
                self.assertIn("修改", markdown)
                self.assertIn("保持不变", markdown)
                self.assertIn(added, markdown)
                self.assertIn(removed, markdown)
                self.assertIn(unchanged, markdown)
                self.assertNotIn(excluded, markdown)
                self.assertEqual(
                    result["comparison"]["modified"],
                    [{"before": f"- {removed}", "after": f"- {added}"}],
                )

            identical_result = get_diff(after_to_tag="v2.0")
            self.assertIn("两份草稿正文没有内容差异。", identical_result["markdown"])
            self.assertEqual(identical_result["comparison"]["modified"], [])

            default_markdown = get_diff()["markdown"]
            self.assertIn("删除的用户项目", default_markdown)
            self.assertIn("新增的开发者项目", default_markdown)
            self.assertIn("不变的用户项目", default_markdown)
            self.assertNotIn("删除的开发者项目", default_markdown)
            self.assertNotIn("新增的用户项目", default_markdown)

            with self.assertRaises(HTTPError) as missing_draft:
                get_diff(after_to_tag="v9.9")
            self.assertEqual(missing_draft.exception.code, 404)
            error_body = json.loads(missing_draft.exception.read().decode("utf-8"))
            self.assertRegex(error_body["error"], "[\\u4e00-\\u9fff]")

            self.assertEqual(
                {
                    path.relative_to(draft_directory): path.read_bytes()
                    for path in draft_directory.glob("*.json")
                },
                original_json_files,
            )


if __name__ == "__main__":
    unittest.main()
