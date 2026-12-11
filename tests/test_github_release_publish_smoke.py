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

from scripts import github_release_api_smoke as api_smoke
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

    def test_cleans_up_release_when_create_response_is_interrupted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "发布测试"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "release-test@example.invalid"], cwd=repo, check=True)
            (repo / "README.md").write_text("测试版本\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "建立测试版本"], cwd=repo, check=True)

            state: dict[str, object] = {"release_by_tag_checks": 0, "created": False, "release_deleted": False, "tag_deleted": False}
            commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()

            def create_then_interrupt(_repo: Path, repository: str, tag: str, title: str, body: str, **_kwargs: object) -> dict:
                state["created"] = True
                state["release"] = {
                    "id": 42,
                    "url": f"https://api.github.com/repos/{repository}/releases/42",
                    "tag_name": tag,
                    "name": title,
                    "body": body,
                    "draft": True,
                }
                raise RuntimeError("interrupted create response")

            def request(endpoint: str, _credential: str, method: str = "GET") -> dict | None:
                if "/releases/tags/" in endpoint:
                    state["release_by_tag_checks"] = int(state["release_by_tag_checks"]) + 1
                    if int(state["release_by_tag_checks"]) == 1 or not state["created"] or state["release_deleted"]:
                        return None
                    return state.get("release")  # type: ignore[return-value]
                if endpoint.endswith("/releases/42"):
                    if method == "DELETE":
                        state["release_deleted"] = True
                        return {"status": 204}
                    return None if state["release_deleted"] else state.get("release")  # type: ignore[return-value]
                if "/git/refs/tags/" in endpoint:
                    if method == "DELETE":
                        state["tag_deleted"] = True
                        return {"status": 204}
                    if state["tag_deleted"] or not state["created"]:
                        return None
                    return {"object": {"sha": commit}}
                self.fail(f"Unexpected API request: {method} {endpoint}")

            record = repo / "result.json"
            with patch.object(api_smoke, "_credential", return_value="test-token"), \
                    patch.object(api_smoke, "create_release", side_effect=create_then_interrupt), \
                    patch.object(api_smoke, "_request", side_effect=request):
                result = api_smoke.run_smoke("octo/test", repo, record)

            self.assertFalse(result["passed"])
            self.assertEqual(result["verification"], {
                "repository_matches": True,
                "tag_matches": True,
                "title_matches": True,
                "body_matches": True,
                "draft": True,
            })
            self.assertTrue(all(result["cleanup"].values()))
            self.assertTrue(state["release_deleted"])
            self.assertTrue(state["tag_deleted"])

    def test_does_not_delete_release_when_readback_does_not_match(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            repo = Path(temporary_directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "发布测试"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "release-test@example.invalid"], cwd=repo, check=True)
            (repo / "README.md").write_text("测试版本\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "建立测试版本"], cwd=repo, check=True)

            state: dict[str, object] = {"tag_lookups": 0, "release_deleted": False, "tag_deleted": False}

            def create(_repo: Path, repository: str, tag: str, title: str, _body: str, **_kwargs: object) -> dict:
                state["release"] = {
                    "id": 42,
                    "url": f"https://api.github.com/repos/{repository}/releases/42",
                    "tag_name": tag,
                    "name": title,
                    "body": "different body",
                    "draft": True,
                }
                return {"id": 42}

            def request(endpoint: str, _credential: str, method: str = "GET") -> dict | None:
                if "/releases/tags/" in endpoint:
                    state["tag_lookups"] = int(state["tag_lookups"]) + 1
                    return None if state["tag_lookups"] == 1 else state.get("release")  # type: ignore[return-value]
                if endpoint.endswith("/releases/42"):
                    if method == "DELETE":
                        state["release_deleted"] = True
                        return {"status": 204}
                    return state.get("release")  # type: ignore[return-value]
                if "/git/refs/tags/" in endpoint:
                    if method == "DELETE":
                        state["tag_deleted"] = True
                        return {"status": 204}
                    return None
                self.fail(f"Unexpected API request: {method} {endpoint}")

            with patch.object(api_smoke, "_credential", return_value="test-token"), \
                    patch.object(api_smoke, "create_release", side_effect=create), \
                    patch.object(api_smoke, "_request", side_effect=request):
                result = api_smoke.run_smoke("octo/test", repo, repo / "result.json")

            self.assertFalse(result["passed"])
            self.assertFalse(result["verification"]["body_matches"])
            self.assertFalse(result["cleanup"]["release_deleted"])
            self.assertFalse(result["cleanup"]["release_absent"])
            self.assertFalse(state["release_deleted"])
            self.assertFalse(state["tag_deleted"])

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
