"""真实 Git 仓库中的草稿升级指南保存、重载和 Release 导出验证。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseUpgradeGuideSmokeTest(unittest.TestCase):
    def test_saved_guide_is_reloaded_and_included_in_release_export(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temporary_directory:
            temporary = Path(temporary_directory)
            repo = temporary / "示例项目"
            repo.mkdir()

            def git(*arguments: str) -> None:
                subprocess.run(
                    ["git", *arguments], cwd=repo, check=True,
                    capture_output=True, text=True,
                )

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-guide-smoke@example.invalid")
            config_path = repo / "config" / "settings.toml"
            config_path.parent.mkdir()
            config_path.write_text('[report]\nformat = "text"\n', encoding="utf-8")
            (repo / "app.py").write_text("def export_report():\n    return None\n", encoding="utf-8")
            git("add", ".")
            git("commit", "-qm", "建立报表基础版本")
            git("tag", "v1.0")

            config_path.write_text('[report]\noutput_format = "csv"\n', encoding="utf-8")
            (repo / "app.py").write_text(
                'def export_report():\n    return "CSV 报表"\n', encoding="utf-8"
            )
            git("add", ".")
            git("commit", "-qm", "feat: 新增 CSV 报表导出")
            git("tag", "v2.0")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            command_marker = repo / "命令不应执行"
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), environment.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [
                    sys.executable, "-m", "release_notes_studio", "web",
                    "--repo", str(repo), "--host", "127.0.0.1", "--port", str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            base_url = f"http://127.0.0.1:{port}"

            def post(path: str, payload: dict) -> dict:
                request = Request(
                    base_url + path,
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
                        with urlopen(base_url, timeout=1) as response:
                            self.assertIn("发布说明", response.read().decode("utf-8"))
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                guide = {
                    "applicable_versions": "适用于 v1.0 及更早版本",
                    "preparation": "先备份 config/settings.toml，并确认维护窗口。",
                    "config_before": '[report]\nformat = "text"',
                    "config_after": '[report]\noutput_format = "csv"',
                    "steps": [
                        {
                            "title": "备份生产配置",
                            "description": "将当前配置复制到安全位置。",
                            "command": "cp config/settings.toml config/settings.toml.bak",
                        },
                        {
                            "title": "更新配置项名称",
                            "description": "将 format 改为 output_format。",
                            "command": (
                                "python3 -c \"from pathlib import Path; "
                                f"Path({str(command_marker)!r}).touch()\""
                            ),
                        },
                        {
                            "title": "重启并检查服务",
                            "description": "重启报表服务并确认健康检查通过。",
                            "command": "systemctl restart report-api\nsystemctl status report-api",
                        },
                    ],
                    "recovery": "若健康检查失败，停止新服务并将备份恢复为 config/settings.toml。",
                }
                query = urlencode({"repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0"})
                saved = post(
                    "/api/release-draft/upgrade-guide",
                    {"repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0", "guide": guide},
                )
                self.assertEqual(saved["guide"], guide)

                with urlopen(
                    f"{base_url}/api/release-draft/upgrade-guide?{query}", timeout=5
                ) as response:
                    reloaded = json.load(response)
                self.assertEqual(reloaded["guide"], guide)

                exported = post(
                    "/api/release-draft",
                    {
                        "repo": str(repo),
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "upgrade_guide": reloaded["guide"],
                    },
                )
                markdown = exported["markdown"]
                self.assertIn("## 升级指南", markdown)
                self.assertIn("适用于 v1.0 及更早版本", markdown)
                self.assertIn("先备份 config/settings.toml", markdown)
                self.assertIn("format = \"text\"", markdown)
                self.assertIn("output_format = \"csv\"", markdown)
                self.assertIn("若健康检查失败", markdown)
                self.assertIn("新增 CSV 报表导出", markdown)
                self.assertFalse(command_marker.exists())

                def assert_step_commands_match_order(output_markdown: str) -> None:
                    guide_markdown = output_markdown[
                        output_markdown.index("## 升级指南") :
                    ]
                    for index, step in enumerate(guide["steps"]):
                        title_position = guide_markdown.index(step["title"])
                        command_position = guide_markdown.index(step["command"])
                        next_title_position = (
                            guide_markdown.index(guide["steps"][index + 1]["title"])
                            if index + 1 < len(guide["steps"])
                            else len(guide_markdown)
                        )
                        self.assertLess(title_position, command_position)
                        self.assertLess(command_position, next_title_position)
                        self.assertRegex(
                            guide_markdown,
                            re.escape("```")
                            + r"[^\n]*\n"
                            + re.escape(step["command"])
                            + r"\n```",
                        )

                assert_step_commands_match_order(markdown)

                candidates = post(
                    "/api/commits", {"from_tag": "v1.0", "to_tag": "v2.0"}
                )["commits"]
                review = post(
                    "/api/preview",
                    {
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "title": "v2.0 发布说明",
                        "audience": "user",
                        "commits": candidates,
                        "upgrade_guide": reloaded["guide"],
                    },
                )
                reviewed_markdown = review["markdowns"]["user"]
                self.assertIn("## 升级指南", reviewed_markdown)
                self.assertIn("新增 CSV 报表导出", reviewed_markdown)
                self.assertIn("output_format = \"csv\"", reviewed_markdown)
                self.assertIn("若健康检查失败", reviewed_markdown)
                assert_step_commands_match_order(reviewed_markdown)
                self.assertFalse(command_marker.exists())

                checklist_export = post(
                    "/api/checklist/export",
                    {
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "title": "v2.0 发布说明",
                        "audience": "user",
                        "markdown": reviewed_markdown,
                        "items": [
                            {**commit, "checked": True, "included": True}
                            for commit in candidates
                        ],
                    },
                )
                self.assertEqual(checklist_export["pending_count"], 0)
                self.assertEqual(checklist_export["markdown"], reviewed_markdown)
                exported_path = temporary / "导出版本说明.md"
                exported_path.write_text(checklist_export["markdown"], encoding="utf-8")
                reopened_markdown = exported_path.read_text(encoding="utf-8")
                self.assertIn("## 升级指南", reopened_markdown)
                self.assertIn("新增 CSV 报表导出", reopened_markdown)
                self.assertIn("若健康检查失败", reopened_markdown)

                malformed = post(
                    "/api/release-draft",
                    {
                        "repo": str(repo),
                        "from_tag": "v1.0",
                        "to_tag": "v2.0",
                        "upgrade_guide": {
                            "applicable_versions": True,
                            "steps": [{"title": {"unexpected": "value"}, "command": True}],
                            "recovery": ["not", "text"],
                        },
                    },
                )["markdown"]
                self.assertNotIn("unexpected", malformed)
                self.assertNotIn("command block", malformed)
                self.assertNotIn("True", malformed)
                self.assertNotIn("['not', 'text']", malformed)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
