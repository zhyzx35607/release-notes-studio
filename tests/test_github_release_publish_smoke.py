"""验证 GitHub Release 请求使用本地标签与审阅后的正文。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from http.server import ThreadingHTTPServer
import subprocess
import tempfile
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
from unittest.mock import patch

from scripts.github_release_api_smoke import _verify_release
from release_notes_studio.github_release_publish import create_release
from release_notes_studio.github_release_publish import core as publish_core
from release_notes_studio import web


class GitHubReleasePublishSmokeTest(unittest.TestCase):
    def test_api_smoke_readback_checks_repository_and_tag(self) -> None:
        endpoint = "https://api.github.com/repos/octo/demo/releases/42"
        response = {
            "url": endpoint,
            "tag_name": "v1.2.3",
            "name": "测试版本 1.2.3",
            "body": "新增示例功能",
            "draft": True,
        }
        verification = _verify_release(response, endpoint, "v1.2.3", "测试版本 1.2.3", "新增示例功能")
        self.assertTrue(all(verification.values()))

        response["url"] = "https://api.github.com/repos/octo/other/releases/42"
        response["tag_name"] = "v1.2.2"
        verification = _verify_release(response, endpoint, "v1.2.3", "测试版本 1.2.3", "新增示例功能")
        self.assertFalse(verification["repository_matches"])
        self.assertFalse(verification["tag_matches"])

    def test_rejects_remote_tag_that_points_to_a_different_commit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "发布测试"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "release-test@example.invalid"], cwd=repo, check=True)
            (repo / "README.md").write_text("测试版本\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "建立测试版本"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.2.3"], cwd=repo, check=True)

            class ApiResponse:
                def __enter__(self) -> "ApiResponse":
                    return self

                def __exit__(self, *args: object) -> None:
                    return None

                def read(self) -> bytes:
                    return json.dumps({"sha": "a" * 40}).encode()

            with patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
                with patch.object(publish_core.urllib.request, "urlopen") as urlopen:
                    urlopen.return_value = ApiResponse()
                    with self.assertRaisesRegex(ValueError, "与本地标签不同"):
                        create_release(repo, "octo/demo", "v1.2.3", "测试版本 1.2.3", "新增示例功能")
                    urlopen.assert_called_once()

    def test_creates_draft_from_local_tag_and_returns_release_url(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory)

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                )
                return result.stdout.strip()

            git("init", "-q")
            git("config", "user.name", "发布测试")
            git("config", "user.email", "release-test@example.invalid")
            (repo / "README.md").write_text("测试版本\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-q", "-m", "建立测试版本")
            git("tag", "release/v1.2.3")
            commit = git("rev-parse", "HEAD")

            response = json.dumps({"html_url": "https://github.com/octo/demo/releases/1"}).encode()

            class ApiResponse:
                def __init__(self, body: bytes) -> None:
                    self.body = body

                def __enter__(self) -> "ApiResponse":
                    return self

                def __exit__(self, *args: object) -> None:
                    return None

                def read(self) -> bytes:
                    return self.body

            with patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
                with patch.object(publish_core.urllib.request, "urlopen") as urlopen:
                    urlopen.side_effect = [
                        ApiResponse(json.dumps({"sha": commit}).encode()),
                        ApiResponse(response),
                    ]
                    release = create_release(
                        repo, "octo/demo", "release/v1.2.3", "测试版本 1.2.3", "新增示例功能",
                    )

            tag_request = urlopen.call_args_list[0].args[0]
            request = urlopen.call_args_list[-1].args[0]
            self.assertEqual(tag_request.full_url, "https://api.github.com/repos/octo/demo/commits/release%2Fv1.2.3")
            self.assertEqual(request.full_url, "https://api.github.com/repos/octo/demo/releases")
            self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
            payload = json.loads(request.data)
            self.assertEqual(
                payload,
                {
                    "tag_name": "release/v1.2.3",
                    "target_commitish": commit,
                    "name": "测试版本 1.2.3",
                    "body": "新增示例功能",
                    "draft": True,
                    "prerelease": False,
                },
            )
            self.assertEqual(release["html_url"], "https://github.com/octo/demo/releases/1")

    def test_web_rejects_non_boolean_draft_without_creating_release(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "发布测试"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "release-test@example.invalid"], cwd=repo, check=True)
            (repo / "README.md").write_text("测试版本\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "建立测试版本"], cwd=repo, check=True)
            subprocess.run(["git", "tag", "v1.2.3"], cwd=repo, check=True)

            server = ThreadingHTTPServer(("127.0.0.1", 0), web._handler(repo))
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                cross_origin_request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/releases",
                    data=json.dumps({
                        "repository": "octo/demo",
                        "tag": "v1.2.3",
                        "title": "测试版本 1.2.3",
                        "body": "新增示例功能",
                        "draft": True,
                    }).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Origin": "http://attacker.example",
                    },
                )
                with patch.object(web, "create_release") as create_release_request:
                    with self.assertRaises(HTTPError) as error:
                        urlopen(cross_origin_request, timeout=5)
                    self.assertEqual(error.exception.code, 403)
                    self.assertIn("跨站请求不能创建", error.exception.read().decode("utf-8"))
                    create_release_request.assert_not_called()

                request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/releases",
                    data=json.dumps({
                        "repository": "octo/demo",
                        "tag": "v1.2.3",
                        "title": "测试版本 1.2.3",
                        "body": "新增示例功能",
                        "draft": "false",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with patch.object(web, "create_release") as create_release_request:
                    with self.assertRaises(HTTPError) as error:
                        urlopen(request, timeout=5)
                    self.assertEqual(error.exception.code, 400)
                    self.assertIn("发布方式必须是布尔值", error.exception.read().decode("utf-8"))
                    create_release_request.assert_not_called()

                valid_request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/releases",
                    data=json.dumps({
                        "repository": "octo/demo",
                        "tag": "v1.2.3",
                        "title": "测试版本 1.2.3",
                        "body": "新增示例功能",
                        "draft": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with patch.object(web, "create_release", return_value={
                    "html_url": "https://github.com/octo/demo/releases/1",
                    "tag_name": "v1.2.3",
                    "name": "测试版本 1.2.3",
                    "draft": True,
                }) as create_release_request:
                    with urlopen(valid_request, timeout=5) as response:
                        result = json.loads(response.read().decode("utf-8"))
                        self.assertEqual(response.status, 201)
                    self.assertEqual(result["url"], "https://github.com/octo/demo/releases/1")
                    create_release_request.assert_called_once_with(
                        repo,
                        "octo/demo",
                        "v1.2.3",
                        "测试版本 1.2.3",
                        "新增示例功能",
                        draft=True,
                    )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
