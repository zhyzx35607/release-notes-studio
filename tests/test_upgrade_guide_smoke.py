"""End-to-end smoke test for the real CLI using a temporary Git repository."""

import os
import json
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import unittest

from release_notes_studio.upgrade_guide.core import generate_upgrade_guide


ROOT = Path(__file__).resolve().parents[1]


class UpgradeGuideSmokeTest(unittest.TestCase):
    def test_merge_range_omits_tags_not_descending_from_start(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temp_dir:
            repo = Path(temp_dir) / "merge-project"
            repo.mkdir()

            def git(*args):
                return subprocess.run(
                    ["git", *args],
                    cwd=repo,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("init", "-q")
            git("config", "user.name", "发布者")
            git("config", "user.email", "smoke-test")
            (repo / "base.txt").write_text("基础版本\n", encoding="utf-8")
            git("add", "base.txt")
            git("commit", "-qm", "建立基础版本")
            git("tag", "v1.0")

            git("checkout", "-qb", "main")
            (repo / "main.txt").write_text("主线发布\n", encoding="utf-8")
            git("add", "main.txt")
            git("commit", "-qm", "主线改进")
            git("tag", "v1.1")

            git("checkout", "-qb", "side", "v1.0")
            (repo / "side.txt").write_text("侧分支发布\n", encoding="utf-8")
            git("add", "side.txt")
            git("commit", "-qm", "侧分支改进")
            git("tag", "v1.5")

            git("checkout", "main")
            git("merge", "--no-ff", "-qm", "合并侧分支", "side")
            git("tag", "v2.0")

            guide = generate_upgrade_guide(repo, "v1.5", "v2.0")

            self.assertEqual([version["name"] for version in guide["versions"]], ["v2.0"])

    def test_breaking_commits_are_listed_in_upgrade_notes(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temp_dir:
            repo = Path(temp_dir) / "breaking-project"
            repo.mkdir()

            def git(*args):
                subprocess.run(
                    ["git", *args],
                    cwd=repo,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            git("init", "-q")
            git("config", "user.name", "发布者")
            git("config", "user.email", "smoke-test")
            (repo / "config.txt").write_text("legacy=true\n", encoding="utf-8")
            git("add", "config.txt")
            git("commit", "-qm", "建立基础版本")
            git("tag", "v1.0")

            (repo / "config.txt").write_text("modern=true\n", encoding="utf-8")
            git("add", "config.txt")
            git(
                "commit",
                "-m",
                "api-change!: remove legacy config",
                "-m",
                "BREAKING CHANGE: the legacy setting is no longer supported.\n\n"
                "迁移步骤:\n1) 备份旧配置。\n确认新配置已写入。",
            )
            git("tag", "v2.0")

            guide = generate_upgrade_guide(repo, "v1.0", "v2.0")
            notes = guide["versions"][0]["sections"]["升级注意事项"]

            self.assertTrue(any("不兼容变更" in item for item in notes))
            self.assertTrue(any("remove legacy config" in item for item in notes))
            rendered_notes = "\n".join(notes)
            self.assertIn("1) 备份旧配置。", rendered_notes)
            self.assertIn("2. 确认新配置已写入。", rendered_notes)
            self.assertNotIn("1. 1) 备份旧配置。", rendered_notes)

    def test_empty_upgrade_range_has_no_generic_action_warning(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temp_dir:
            repo = Path(temp_dir) / "unchanged-project"
            repo.mkdir()

            def git(*args):
                return subprocess.run(
                    ["git", *args],
                    cwd=repo,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            git("init", "-q")
            git("config", "user.name", "发布者")
            git("config", "user.email", "smoke-test")
            (repo / "app.txt").write_text("基础版本\n", encoding="utf-8")
            git("add", "app.txt")
            git("commit", "-qm", "建立基础版本")
            git("tag", "v1.0")
            git("commit", "--allow-empty", "-qm", "chore: 发布无文件改动版本")
            git("tag", "v1.1")

            guide = generate_upgrade_guide(repo, "v1.0", "v1.1")
            self.assertEqual(guide["sections"]["升级注意事项"], [])

    def test_cli_generates_and_exports_guide_from_real_tags(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temp_dir:
            temp_path = Path(temp_dir)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args):
                subprocess.run(
                    ["git", *args],
                    cwd=repo,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            git("init", "-q")
            git("config", "user.name", "发布者")
            git("config", "user.email", "smoke-test")

            (repo / "app.py").write_text('def report(rows):\n    return rows\n', encoding="utf-8")
            git("add", "app.py")
            git("commit", "-qm", "建立报表基础版本")
            git("tag", "v1.0")

            (repo / "app.py").write_text(
                'def report(rows):\n    return "CSV 报表"\n', encoding="utf-8"
            )
            git("commit", "-qam", "新增 CSV 报表导出功能")

            (repo / "config").mkdir()
            (repo / "config" / "settings.toml").write_text(
                'format = "csv"\n', encoding="utf-8"
            )
            git("add", "config/settings.toml")
            git("commit", "-qm", "修复报表格式兼容问题")
            git("tag", "v2.0")

            (repo / "app.py").write_text(
                'def report(rows):\n    return "CSV 报表（含汇总）"\n', encoding="utf-8"
            )
            git("commit", "-qam", "优化报表汇总展示")
            git("tag", "v3.0")

            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            command = [
                sys.executable,
                "-m",
                "release_notes_studio",
                "upgrade",
                "--repo",
                str(repo),
                "v1.0",
                "v3.0",
            ]

            result = subprocess.run(
                command,
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            for heading in ("新增功能", "变化内容", "升级注意事项"):
                self.assertIn(heading, result.stdout)
            self.assertIn("CSV", result.stdout)
            self.assertLess(result.stdout.index("## v2.0"), result.stdout.index("## v3.0"))

            markdown_path = temp_path / "升级指南.md"
            editor_script = temp_path / "append_team_note.py"
            editor_script.write_text(
                "\n".join(
                    (
                        "import pathlib",
                        "import sys",
                        "path = pathlib.Path(sys.argv[1])",
                        "markdown = path.read_text(encoding='utf-8')",
                        "path.write_text(markdown + '\\n<!-- 团队补充 -->\\n', encoding='utf-8')",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            env["EDITOR"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(editor_script))}"
            exported = subprocess.run(
                [*command, "--output", str(markdown_path), "--edit"],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            markdown = markdown_path.read_text(encoding="utf-8")
            self.assertEqual(exported.stdout.strip(), f"升级指南已导出：{markdown_path}")
            self.assertIn("<!-- 团队补充 -->", markdown)
            for heading in ("新增功能", "变化内容", "升级注意事项"):
                self.assertIn(heading, markdown)
            self.assertIn("CSV", markdown)
            self.assertLess(markdown.index("## v2.0"), markdown.index("## v3.0"))

            with socket.socket() as probe:
                probe.bind(("localhost", 0))
                port = probe.getsockname()[1]
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(repo),
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://localhost:{port}"
            try:
                page = None
                deadline = time.monotonic() + 20
                while page is None and time.monotonic() < deadline:
                    if server.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(f"{base_url}/upgrade", timeout=1) as response:
                            page = response.read().decode("utf-8")
                    except OSError:
                        time.sleep(0.05)
                self.assertIsNotNone(page, "网页服务未在时限内启动")
                self.assertIn("导出 Markdown", page)
                self.assertIn("URL.createObjectURL", page)
                self.assertIn('id="generate"', page)
                self.assertIn('id="guide-markdown"', page)
                self.assertIn('id="guide-preview"', page)

                with urlopen(f"{base_url}/api/versions") as response:
                    versions = json.load(response)["versions"]
                self.assertTrue(any("v1.0" in version["label"] for version in versions))
                self.assertTrue(any("v2.0" in version["label"] for version in versions))
                self.assertTrue(any("v3.0" in version["label"] for version in versions))

                request = Request(
                    f"{base_url}/api/guide",
                    data=json.dumps(
                        {"from_ref": "refs/tags/v1.0", "to_ref": "refs/tags/v3.0"}
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request) as response:
                    web_result = json.load(response)
                self.assertIn("CSV", web_result["markdown"])
                release_names = [
                    release["name"] for release in web_result["guide"]["versions"]
                ]
                self.assertEqual(release_names, ["v2.0", "v3.0"])
                self.assertLess(
                    web_result["markdown"].index("## v2.0"),
                    web_result["markdown"].index("## v3.0"),
                )
                sections = web_result["guide"]["sections"]
                self.assertTrue(any("CSV" in item for item in sections["新增功能"]))
                self.assertTrue(any("格式兼容" in item for item in sections["变化内容"]))
                self.assertTrue(any("settings.toml" in item for item in sections["升级注意事项"]))
                for heading in ("新增功能", "变化内容", "升级注意事项"):
                    self.assertIn(heading, web_result["markdown"])
            finally:
                server.terminate()
                server.wait(timeout=5)

            reversed_range = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "upgrade",
                    "--repo",
                    str(repo),
                    "v3.0",
                    "v1.0",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(reversed_range.returncode, 0)
            self.assertIn("必须早于目标版本", reversed_range.stderr)

            git("checkout", "--orphan", "unrelated")
            git("rm", "-rf", ".")
            (repo / "isolated.txt").write_text("独立历史\n", encoding="utf-8")
            git("add", "isolated.txt")
            git("commit", "-m", "建立不相关版本")
            unrelated_range = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "upgrade",
                    "--repo",
                    str(repo),
                    "v1.0",
                    "unrelated",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(unrelated_range.returncode, 0)
            self.assertIn("必须早于目标版本", unrelated_range.stderr)


if __name__ == "__main__":
    unittest.main()
