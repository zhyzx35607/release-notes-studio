"""真实 Git 范围经 Web 入口导出可发布 Release Markdown。"""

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


class ReleaseDraftWebSmokeTest(unittest.TestCase):
    def test_web_exports_selected_commits_as_complete_release_markdown(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary_directory:
            temp_path = Path(temporary_directory)
            repo = temp_path / "示例项目"
            repo.mkdir()

            def git(*args: str) -> str:
                result = subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True
                )
                return result.stdout.strip()

            def commit(path: str, content: str, subject: str, body: str = "") -> None:
                destination = repo / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(content, encoding="utf-8")
                git("add", path)
                arguments = ["commit", "-q", "-m", subject]
                if body:
                    arguments.extend(("-m", body))
                git(*arguments)

            git("init", "-q")
            git("config", "user.name", "测试发布者")
            git("config", "user.email", "release-smoke@example.invalid")
            commit("app.py", "初始版本\n", "建立初始版本")
            git("tag", "v1.0")
            source_body = "批量导出保留 CSV 列顺序。"
            commit("app.py", "支持批量导出\n", "feat: 新增批量导出", source_body)
            commit("docs/guide.md", "安装指南\n", "docs: 更新安装指南")
            commit("app.py", "修复文件名\n", "fix: 修复导出文件名")
            git("tag", "v2.0")
            git("tag", "v2.0.0")

            git("checkout", "-q", "v1.0")
            commit("branch-left.txt", "左分支\n", "feat: 左分支独有变更")
            git("tag", "v2.1-left")
            git("checkout", "-q", "v1.0")
            commit("branch-right.txt", "右分支\n", "feat: 右分支独有变更")
            git("tag", "v2.1-right")

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONPATH"] = os.pathsep.join(
                (str(ROOT), env.get("PYTHONPATH", ""))
            ).rstrip(os.pathsep)
            server = subprocess.Popen(
                [sys.executable, "-m", "release_notes_studio", "web", "--repo", str(repo), "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT,
                env=env,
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

            try:
                deadline = time.monotonic() + 8
                while True:
                    if server.poll() is not None:
                        self.fail("网页服务提前退出")
                    try:
                        with urlopen(base_url, timeout=1) as response:
                            page = response.read().decode("utf-8")
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("网页服务未在时限内启动")
                        time.sleep(0.05)

                self.assertIn('id="tag-comparison"', page)
                self.assertIn('id="prerelease-stage"', page)
                self.assertIn('id="prerelease-number"', page)
                comparison = post("/api/tag-compare", {
                    "repo": str(repo), "from_ref": "v1.0", "to_ref": "v2.0.0",
                })
                self.assertEqual(comparison["commit_count"], 3)
                self.assertEqual(comparison["author_count"], 1)
                self.assertEqual(comparison["changed_file_count"], 2)
                self.assertEqual(
                    {item["path"] for item in comparison["files"]},
                    {"app.py", "docs/guide.md"},
                )
                self.assertEqual(
                    {commit["author"] for commit in comparison["commits"]},
                    {"测试发布者"},
                )
                compared_draft = post("/api/release-draft", {
                    "repo": str(repo),
                    "from_ref": comparison["from_ref"],
                    "to_ref": comparison["to_ref"],
                    "commits": comparison["commits"],
                    "prerelease_stage": "beta",
                    "prerelease_number": 2,
                })
                self.assertEqual(compared_draft["included_commit_count"], 3)
                self.assertEqual(compared_draft["draft"]["version"], "v2.0.0-beta.2")
                self.assertIn("**版本标签：** v2.0.0-beta.2", compared_draft["markdown"])
                self.assertIn("新增批量导出", compared_draft["markdown"])
                self.assertIn("更新安装指南", compared_draft["markdown"])
                self.assertIn("修复导出文件名", compared_draft["markdown"])

                branch_comparison = post("/api/tag-compare", {
                    "repo": str(repo),
                    "from_ref": "v2.1-left",
                    "to_ref": "v2.1-right",
                })
                self.assertEqual(branch_comparison["commit_count"], 1)
                self.assertEqual(branch_comparison["changed_file_count"], 2)
                self.assertEqual(
                    {item["path"] for item in branch_comparison["files"]},
                    {"branch-left.txt", "branch-right.txt"},
                )
                branch_draft = post("/api/release-draft", {
                    "repo": str(repo),
                    "from_ref": branch_comparison["from_ref"],
                    "to_ref": branch_comparison["to_ref"],
                    "commits": branch_comparison["commits"],
                })
                self.assertEqual(branch_draft["included_commit_count"], 1)
                self.assertIn("右分支独有变更", branch_draft["markdown"])
                self.assertNotIn("左分支独有变更", branch_draft["markdown"])

                candidates = post("/api/commits", {
                    "repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0", "rules": []
                })["commits"]
                selected = [item for item in candidates if "安装指南" not in item["subject"]]
                documentation_commit = next(item for item in candidates if "安装指南" in item["subject"])
                first_source, second_source = selected[0], selected[-1]
                merged_item = {
                    "hash": first_source["hash"],
                    "source_hashes": [first_source["hash"], second_source["hash"]],
                    "source_metadata": [
                        {
                            "hash": f" {first_source['hash']} ",
                            "breaking_change": True,
                            "migration_steps": "备份原配置",
                            "user_included": True,
                            "references": [{
                                "title": "迁移指南",
                                "url": "https://example.invalid/migrate",
                            }],
                        },
                        {
                            "hash": second_source["hash"],
                            "migration_steps": "重新生成配置",
                            "references": [
                                {
                                    "title": "迁移指南",
                                    "url": "https://example.invalid/migrate",
                                },
                                {
                                    "title": "问题 #8",
                                    "url": "https://example.invalid/issues/8",
                                },
                            ],
                        },
                    ],
                    "subject": "feat!: 改进导出体验",
                    "body": "合并后的用户可见说明。",
                    "category": "新增功能",
                    "breaking_change": False,
                    "migration_steps": "",
                    "user_included": False,
                    "author": "伪造作者",
                    "files": ["伪造文件.py"],
                }
                merged_draft = post("/api/release-draft", {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "commits": [documentation_commit, merged_item],
                })
                merged_release_items = merged_draft["draft"]["release_items"]
                self.assertEqual(
                    [item["hash"] for item in merged_release_items],
                    [documentation_commit["hash"], first_source["hash"]],
                )
                merged_release_item = merged_release_items[1]
                self.assertEqual(merged_release_item["author"], first_source["author"])
                self.assertEqual(merged_release_item["files"], first_source["files"])
                self.assertEqual(
                    merged_release_item["source_hashes"],
                    [first_source["hash"], second_source["hash"]],
                )
                self.assertTrue(merged_release_item["breaking_change"])
                self.assertEqual(
                    merged_release_item["migration_steps"],
                    "备份原配置\n重新生成配置",
                )
                self.assertTrue(merged_release_item["user_included"])
                self.assertEqual(
                    merged_release_item["references"],
                    [
                        {
                            "title": "迁移指南",
                            "url": "https://example.invalid/migrate",
                        },
                        {
                            "title": "问题 #8",
                            "url": "https://example.invalid/issues/8",
                        },
                    ],
                )

                def assert_bad_selection(commits: list[dict]) -> None:
                    with self.assertRaises(HTTPError) as error:
                        post("/api/release-draft", {
                            "repo": str(repo),
                            "from_tag": "v1.0",
                            "to_tag": "v2.0",
                            "commits": commits,
                        })
                    self.assertEqual(error.exception.code, 400)

                invalid_source = {
                    **merged_item,
                    "hash": "f" * 40,
                    "source_hashes": ["f" * 40, second_source["hash"]],
                    "source_metadata": [
                        {"hash": "f" * 40}, {"hash": second_source["hash"]},
                    ],
                }
                duplicate_source = {
                    **merged_item,
                    "source_hashes": [first_source["hash"], first_source["hash"]],
                    "source_metadata": [
                        {"hash": first_source["hash"]}, {"hash": first_source["hash"]},
                    ],
                }
                reordered_metadata = {
                    **merged_item,
                    "source_metadata": list(reversed(merged_item["source_metadata"])),
                }
                reused_source = {
                    **merged_item,
                    "source_hashes": [documentation_commit["hash"], second_source["hash"]],
                    "hash": documentation_commit["hash"],
                    "source_metadata": [
                        {"hash": documentation_commit["hash"]},
                        {"hash": second_source["hash"]},
                    ],
                }
                for invalid_commits in (
                    [invalid_source],
                    [duplicate_source],
                    [reordered_metadata],
                    [documentation_commit, reused_source],
                ):
                    with self.subTest(invalid_commits=invalid_commits):
                        assert_bad_selection(invalid_commits)

                merged_preview = post("/api/preview", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "commits": [documentation_commit, merged_item],
                    "release_date": "2026-12-12",
                    "release_draft": True,
                })
                merged_preview_items = merged_preview["draft"]["release_items"]
                self.assertEqual(len(merged_preview_items), 2)
                preview_documentation, preview_merged = merged_preview_items
                for field, value in documentation_commit.items():
                    self.assertEqual(preview_documentation[field], value)
                self.assertNotIn("source_hashes", preview_documentation)
                self.assertEqual(
                    preview_merged["source_hashes"],
                    [first_source["hash"], second_source["hash"]],
                )
                self.assertEqual(
                    [metadata["hash"] for metadata in preview_merged["source_metadata"]],
                    [first_source["hash"], second_source["hash"]],
                )
                self.assertTrue(preview_merged["breaking_change"])
                self.assertEqual(
                    preview_merged["migration_steps"],
                    "备份原配置\n重新生成配置",
                )
                self.assertTrue(preview_merged["user_included"])
                self.assertEqual(set(merged_preview["markdowns"]), {"user", "developer"})
                user_markdown = merged_preview["markdowns"]["user"]
                developer_markdown = merged_preview["markdowns"]["developer"]
                user_changes = user_markdown.split("## 变更内容\n", 1)[1].split(
                    "\n## 升级注意事项", 1
                )[0]
                self.assertEqual(
                    sum(line == "- 改进导出体验" for line in user_changes.splitlines()),
                    1,
                    user_changes,
                )
                self.assertEqual(
                    sum(line.startswith("- feat!: 改进导出体验 (`") for line in developer_markdown.splitlines()),
                    1,
                )
                for audience_markdown in (user_markdown, developer_markdown):
                    for expected in (
                        "备份原配置",
                        "重新生成配置",
                        "https://example.invalid/migrate",
                    ):
                        self.assertIn(expected, audience_markdown)
                    self.assertNotIn("新增批量导出", audience_markdown)
                    self.assertNotIn("修复导出文件名", audience_markdown)
                self.assertIn("更新安装指南", user_markdown)
                self.assertIn("更新安装指南", developer_markdown)

                merged_saved_document = {
                    "schema_version": 1,
                    "from_ref": "v1.0",
                    "to_ref": "v2.0",
                    "audience": "developer",
                    "markdowns": merged_preview["markdowns"],
                    "generated_markdowns": merged_preview["generated_markdowns"],
                    "fields": {
                        "release_date": "2026-12-12",
                        "release_items": json.dumps(merged_preview_items, ensure_ascii=False),
                    },
                }
                saved_merged = post("/api/release-draft/saved", {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "saved_draft": merged_saved_document,
                })
                self.assertEqual(saved_merged["saved_draft"], merged_saved_document)
                merged_saved_query = urlencode({
                    "repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0",
                })
                with urlopen(
                    f"{base_url}/api/release-draft/saved?{merged_saved_query}", timeout=5
                ) as response:
                    reopened_merged = json.load(response)["saved_draft"]
                reopened_merged_items = json.loads(
                    reopened_merged["fields"]["release_items"]
                )
                self.assertEqual(reopened_merged_items, merged_preview_items)
                self.assertEqual(reopened_merged["markdowns"], merged_preview["markdowns"])
                merged_draft_path = next(
                    (repo / ".release-notes-studio" / "release-drafts").glob("*-release.json")
                )
                for audience, audience_markdown in reopened_merged["markdowns"].items():
                    output_path = temp_path / f"merged-{audience}.md"
                    exported = subprocess.run(
                        [
                            sys.executable, "-m", "release_notes_studio", "release-export",
                            str(merged_draft_path), "--audience", audience,
                            "--output", str(output_path),
                        ],
                        cwd=temp_path, env=env, capture_output=True, text=True,
                    )
                    self.assertEqual(exported.returncode, 0, exported.stderr)
                    self.assertEqual(output_path.read_bytes(), audience_markdown.encode("utf-8"))

                target_commit = next(item for item in selected if "批量导出" in item["subject"])
                draft_payload = {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "commits": selected,
                    "release_date": "2026-12-12",
                    "download_url": "https://example.invalid/download/v2.0",
                    "docs_url": "https://example.invalid/docs/v2.0",
                    "acknowledgements": "感谢所有参与测试的用户。",
                }
                initial_draft = post("/api/release-draft", draft_payload)
                self.assertNotIn("### 相关链接", initial_draft["markdown"])
                self.assertNotIn("## ⚠️ 破坏性变更与迁移步骤", initial_draft["markdown"])

                target_commit["references"] = []
                target_commit["references"].append({
                    "title": "问题 #123",
                    "url": "https://github.com/example/project/issues/123",
                })
                target_commit["references"].append({
                    "title": "合并请求 #45",
                    "url": "https://github.com/example/project/pull/45",
                })
                target_commit["references"].append({
                    "title": "待删除链接",
                    "url": "https://example.invalid/obsolete",
                })
                added_draft = post("/api/release-draft", draft_payload)
                for expected in (
                    "[问题 #123](<https://github.com/example/project/issues/123>)",
                    "[合并请求 #45](<https://github.com/example/project/pull/45>)",
                    "[待删除链接](<https://example.invalid/obsolete>)",
                ):
                    self.assertIn(expected, added_draft["markdown"])

                target_commit["references"][0].update({
                    "title": "问题 #124（已编辑）",
                    "url": "https://github.com/example/project/issues/124",
                })
                edited_draft = post("/api/release-draft", draft_payload)
                self.assertIn(
                    "[问题 #124（已编辑）](<https://github.com/example/project/issues/124>)",
                    edited_draft["markdown"],
                )
                self.assertNotIn("问题 #123", edited_draft["markdown"])
                self.assertIn("待删除链接", edited_draft["markdown"])

                target_commit["references"].pop()
                result = post("/api/release-draft", draft_payload)

                self.assertEqual(result["included_commit_count"], 2)
                markdown = result["markdown"]
                for expected in (
                    "# 示例项目 v2.0 发布说明",
                    "**发布日期：** 2026-12-12",
                    "## 安装与升级提示",
                    "## 变更内容",
                    "新增批量导出",
                    "修复导出文件名",
                    "## 下载与文档",
                    "https://example.invalid/download/v2.0",
                    "https://example.invalid/docs/v2.0",
                    "## 致谢",
                    "感谢所有参与测试的用户。",
                    "[问题 #124（已编辑）](<https://github.com/example/project/issues/124>)",
                    "[合并请求 #45](<https://github.com/example/project/pull/45>)",
                ):
                    self.assertIn(expected, markdown)
                for removed in (
                    "问题 #123",
                    "https://github.com/example/project/issues/123",
                    "待删除链接",
                    "https://example.invalid/obsolete",
                ):
                    self.assertNotIn(removed, markdown)
                self.assertNotIn("更新安装指南", markdown)

                preview = post("/api/preview", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0",
                    "commits": selected,
                    "release_date": "2026-12-12",
                })
                for audience_markdown in preview["markdowns"].values():
                    self.assertIn(
                        "[问题 #124（已编辑）](<https://github.com/example/project/issues/124>)",
                        audience_markdown,
                    )
                    self.assertIn(
                        "[合并请求 #45](<https://github.com/example/project/pull/45>)",
                        audience_markdown,
                    )
                    self.assertNotIn("问题 #123", audience_markdown)
                    self.assertNotIn("待删除链接", audience_markdown)
                    self.assertNotIn("https://example.invalid/obsolete", audience_markdown)

                release_preview_commits = [dict(commit) for commit in selected]
                release_preview_target = next(
                    commit for commit in release_preview_commits
                    if "批量导出" in commit["subject"]
                )
                release_preview_target.update(
                    subject="feat: 新增批量导出（人工编辑）",
                    body=f"{source_body}\n发布者补充：升级后重新验证导出结果。",
                    migration_steps="先升级至 2.0，再重新生成访问令牌。\n再检查导出任务配置。",
                )
                release_preview_fix = next(
                    commit for commit in release_preview_commits
                    if "修复导出文件名" in commit["subject"]
                )
                release_preview_fix["migration_steps"] = "清理旧文件名缓存。"
                release_fields = {
                    "release_date": "2026-12-12",
                    "summary": "发布者确认的导出更新。",
                    "body": "发布前请核对示例导出结果。",
                }
                saved_api = "/api/release-draft/saved"
                saved_query = urlencode({
                    "repo": str(repo), "from_tag": "v1.0", "to_tag": "v2.0",
                })
                previous_markdowns = {}
                previous_generated = {}
                for markers in ((True, True), (True, False), (False, False)):
                    with self.subTest(breaking_markers=markers):
                        for item, marked in zip(release_preview_commits, markers):
                            item["breaking_change"] = marked
                        release_preview = post("/api/preview", {
                            **release_fields,
                            "from_tag": "v1.0",
                            "to_tag": "v2.0",
                            "commits": release_preview_commits,
                            "release_draft": True,
                            "markdowns": previous_markdowns,
                            "generated_markdowns": previous_generated,
                        })
                        self.assertEqual(set(release_preview["markdowns"]), {"user", "developer"})
                        for audience_markdown in release_preview["markdowns"].values():
                            for expected in (
                                "新增批量导出（人工编辑）",
                                "修复导出文件名",
                                source_body,
                                "发布者补充：升级后重新验证导出结果。",
                                release_fields["summary"],
                                "## 补充变更说明\n\n" + release_fields["body"],
                                "[问题 #124（已编辑）](<https://github.com/example/project/issues/124>)",
                                "[合并请求 #45](<https://github.com/example/project/pull/45>)",
                            ):
                                self.assertIn(expected, audience_markdown)
                            for removed in ("问题 #123", "待删除链接", "更新安装指南"):
                                self.assertNotIn(removed, audience_markdown)
                            heading = "## ⚠️ 破坏性变更与迁移步骤\n\n"
                            self.assertEqual(audience_markdown.count(heading), 1)
                            migration_section = audience_markdown.split(heading, 1)[1].split(
                                "## 下载与文档", 1
                            )[0]
                            self.assertIn("### 迁移步骤\n\n", migration_section)
                            if any(markers):
                                self.assertIn("### 破坏性变更\n\n- 新增批量导出（人工编辑）", migration_section)
                                self.assertEqual("- 修复导出文件名" in migration_section, markers[1])
                            else:
                                self.assertNotIn("### 破坏性变更", migration_section)
                            for item in release_preview_commits:
                                for index, step in enumerate(item["migration_steps"].splitlines(), start=1):
                                    self.assertIn(f"{index}. {step}", audience_markdown)

                        document = {
                            "schema_version": 1,
                            "from_ref": "v1.0",
                            "to_ref": "v2.0",
                            "audience": "developer",
                            "markdowns": release_preview["markdowns"],
                            "generated_markdowns": release_preview["generated_markdowns"],
                            "fields": {
                                **release_fields,
                                "release_items": json.dumps(release_preview_commits, ensure_ascii=False),
                            },
                        }
                        saved = post(saved_api, {
                            "repo": str(repo),
                            "from_tag": "v1.0",
                            "to_tag": "v2.0",
                            "saved_draft": document,
                        })
                        self.assertEqual(saved, {"found": True, "saved_draft": document})
                        with urlopen(f"{base_url}{saved_api}?{saved_query}", timeout=5) as response:
                            reopened = json.load(response)
                        self.assertEqual(reopened, saved)
                        reopened_document = reopened["saved_draft"]
                        reopened_items = json.loads(reopened_document["fields"]["release_items"])
                        self.assertEqual(reopened_items, release_preview_commits)
                        draft_files = list((repo / ".release-notes-studio" / "release-drafts").glob("*-release.json"))
                        self.assertEqual(len(draft_files), 1)
                        for audience, audience_markdown in reopened_document["markdowns"].items():
                            output_path = temp_path / f"{audience}.md"
                            exported = subprocess.run(
                                [
                                    sys.executable, "-m", "release_notes_studio", "release-export",
                                    str(draft_files[0]), "--audience", audience, "--output", str(output_path),
                                ],
                                cwd=temp_path, env=env, capture_output=True, text=True,
                            )
                            self.assertEqual(exported.returncode, 0, exported.stderr)
                            self.assertEqual(output_path.read_bytes(), audience_markdown.encode("utf-8"))
                        release_preview_commits = reopened_items
                        previous_markdowns = reopened_document["markdowns"]
                        previous_generated = reopened_document["generated_markdowns"]

                prerelease = post("/api/release-draft", {
                    "repo": str(repo),
                    "from_tag": "v1.0",
                    "to_tag": "v2.0.0",
                    "project": "示例项目",
                    "prerelease_stage": "beta",
                    "prerelease_number": 2,
                })
                prerelease_markdown = prerelease["markdown"]
                self.assertEqual(prerelease["draft"]["version"], "v2.0.0-beta.2")
                self.assertEqual(prerelease["draft"]["title"], "示例项目 v2.0.0-beta.2 发布说明")
                self.assertIn("# 示例项目 v2.0.0-beta.2 发布说明", prerelease_markdown)
                self.assertIn("**版本标签：** v2.0.0-beta.2", prerelease_markdown)
                self.assertNotIn("**版本标签：** v2.0.0\n", prerelease_markdown)

                prerelease_preview = post("/api/preview", {
                    "from_tag": "v1.0",
                    "to_tag": "v2.0.0",
                    "commits": comparison["commits"],
                    "prerelease_stage": "beta",
                    "prerelease_number": 2,
                })
                self.assertEqual(prerelease_preview["draft"]["version"], prerelease["draft"]["version"])
                self.assertEqual(prerelease_preview["draft"]["title"], prerelease["draft"]["title"])
                for audience_markdown in prerelease_preview["markdowns"].values():
                    self.assertIn("**版本标签：** v2.0.0-beta.2", audience_markdown)
                    self.assertIn("# 示例项目 v2.0.0-beta.2 发布说明", audience_markdown)
                self.assertIn(
                    "**版本标签：** v2.0.0-beta.2",
                    prerelease_markdown,
                )
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
