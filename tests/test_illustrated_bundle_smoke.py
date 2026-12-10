"""图文版本说明保存与离线发布包的精简冒烟验证。"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import unittest
import zipfile
from io import BytesIO

ROOT = Path(__file__).resolve().parents[1]

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/E4cAAAAASUVORK5CYII="
)


class IllustratedBundleSmokeTest(unittest.TestCase):
    def test_web_entry_persists_two_images_and_exports_movable_bundle(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            root = Path(temporary_directory)
            repository = root / "项目仓库"
            repository.mkdir()
            temporary_cache = root / "cache"
            temporary_cache.mkdir()
            with socket.socket() as socket_probe:
                socket_probe.bind(("127.0.0.1", 0))
                port = socket_probe.getsockname()[1]
            base_url = f"http://127.0.0.1:{port}"
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            environment["TMPDIR"] = str(temporary_cache)
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(repository),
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
            archive_bytes = None
            try:
                for _ in range(100):
                    if server.poll() is not None:
                        self.fail("发布说明网页入口提前退出。")
                    try:
                        with urllib.request.urlopen(base_url, timeout=0.2) as response:
                            self.assertEqual(response.status, 200)
                        break
                    except (OSError, urllib.error.URLError):
                        time.sleep(0.05)
                else:
                    self.fail("发布说明网页入口未能启动。")

                def request(path: str, data: bytes, headers: dict[str, str]) -> bytes:
                    req = urllib.request.Request(
                        f"{base_url}{path}", data=data, headers=headers, method="POST"
                    )
                    with urllib.request.urlopen(req, timeout=5) as response:
                        self.assertEqual(response.status, 200 if path != "/api/illustrated/assets" else 201)
                        return response.read()

                assets = []
                for filename in ("功能截图.png", "更新后的截图.png"):
                    asset_payload = request(
                        "/api/illustrated/assets",
                        _PNG,
                        {
                            "Content-Type": "image/png",
                            "X-File-Name": urllib.parse.quote(filename),
                        },
                    )
                    assets.append(json.loads(asset_payload))

                markdown = (
                    "# 示例项目 2.0\n\n"
                    "## 批量导出\n\n"
                    f"![待修改的截图说明]({assets[0]['path']})\n\n"
                    f"![第二张截图说明]({assets[1]['path']})\n\n"
                    "可以一次导出多个版本。\n"
                )
                draft = {"title": "示例项目 2.0", "markdown": markdown, "audience": "user"}
                request(
                    "/api/illustrated/draft",
                    json.dumps(draft, ensure_ascii=False).encode("utf-8"),
                    {"Content-Type": "application/json; charset=utf-8"},
                )
                draft["markdown"] = markdown.replace("待修改的截图说明", "修改后的截图说明")
                request(
                    "/api/illustrated/draft",
                    json.dumps(draft, ensure_ascii=False).encode("utf-8"),
                    {"Content-Type": "application/json; charset=utf-8"},
                )
                with urllib.request.urlopen(f"{base_url}/api/illustrated/draft", timeout=5) as response:
                    refreshed = json.loads(response.read())
                self.assertEqual(refreshed["title"], draft["title"])
                self.assertEqual(refreshed["audience"], "user")
                self.assertEqual(refreshed["markdowns"], {
                    "user": draft["markdown"],
                    "developer": "",
                })
                self.assertIn("![修改后的截图说明]", refreshed["markdown"])
                self.assertIn("![第二张截图说明]", refreshed["markdown"])
                self.assertNotIn("待修改的截图说明", refreshed["markdown"])

                export_payload = json.dumps(
                    {"title": draft["title"], "markdown": refreshed["markdown"]},
                    ensure_ascii=False,
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{base_url}/api/illustrated/export",
                    data=export_payload,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers.get_content_type(), "application/zip")
                    archive_bytes = response.read()
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)

            self.assertIsNotNone(archive_bytes)
            moved_directory = root / "迁移后的发布包"
            moved_directory.mkdir()
            with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
                markdown_name = next(name for name in archive.namelist() if name.endswith(".md"))
                archive.extractall(moved_directory)

            exported_markdown = (moved_directory / markdown_name).read_text(encoding="utf-8")
            references = re.findall(r"!\[[^\]]*\]\((images/[^)]+)\)", exported_markdown)
            self.assertEqual(len(references), 2)
            for reference in references:
                self.assertTrue((moved_directory / reference).is_file())

            preview = (moved_directory / "preview.html").read_text(encoding="utf-8")
            self.assertIn("img.src = image[2]", preview)
            self.assertIn("img.alt = image[1]", preview)


if __name__ == "__main__":
    unittest.main()
