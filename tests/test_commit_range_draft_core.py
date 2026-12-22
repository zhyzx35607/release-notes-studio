"""Incremental commit-range draft core tests against temporary Git repositories."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

from release_notes_studio.commit_range_draft import (
    apply_edits,
    read_draft,
    read_new_commits,
    read_unmatched_commits,
    render_markdown,
    resolve_commit_hash,
)
from release_notes_studio.commit_range_draft.core import _add_revert_metadata


class CommitRangeDraftCoreTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.repo = Path(self.temporary_directory.name) / "repository"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "测试发布者")
        self.git("config", "user.email", "draft-range@example.invalid")

    def tearDown(self):
        self.temporary_directory.cleanup()

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def commit(
        self,
        message: str,
        body: str = "",
        author: str | None = None,
        content: str | None = None,
    ) -> str:
        (self.repo / "README.md").write_text(content or message + "\n", encoding="utf-8")
        self.git("add", "README.md")
        command = ["commit", "-q", "-m", message]
        if body:
            command.extend(("-m", body))
        if author is not None:
            self.git("-c", f"user.name={author}", *command)
        else:
            self.git(*command)
        return self.git("rev-parse", "HEAD")

    def test_reads_and_normalizes_commits_after_exact_hash_anchor(self):
        anchor_hash = self.commit("初始化项目")
        first_hash = self.commit("feat: 增加新功能")
        second_hash = self.commit("docs: 更新使用说明")

        result = read_new_commits(self.repo, anchor_hash)

        self.assertEqual(result["anchor_hash"], anchor_hash)
        self.assertEqual(result["head_hash"], second_hash)
        self.assertEqual([entry["hash"] for entry in result["entries"]], [first_hash, second_hash])
        self.assertEqual(result["entries"][0]["title"], "增加新功能")
        self.assertEqual(result["entries"][0]["category"], "新增功能")
        self.assertFalse(result["entries"][0]["breaking_change"])
        self.assertEqual(result["entries"][0]["migration_steps"], "")
        self.assertEqual(result["entries"][1]["title"], "更新使用说明")
        self.assertTrue(result["entries"][1]["hidden"])
        self.assertFalse(result["entries"][1]["breaking_change"])
        self.assertEqual(result["entries"][1]["migration_steps"], "")
        self.assertEqual(resolve_commit_hash(self.repo, "HEAD"), second_hash)

    def test_normalizes_header_and_footer_breaking_markers(self):
        anchor_hash = self.commit("初始化项目")
        header_hash = self.commit("feat(api)!: 调整配置格式")
        footer_hash = self.commit(
            "fix: 更新配置读取",
            "读取说明。\n\nBREAKING CHANGE: 旧配置需要迁移到 endpoint。\n\n"
            "迁移步骤:\n1. 将配置中的 api_url 改为 endpoint。\n"
            "2. 部署前确认 endpoint 可访问。",
        )
        ordinary_hash = self.commit("fix: 修复普通读取问题")

        result = read_new_commits(self.repo, anchor_hash)

        self.assertEqual(
            [entry["hash"] for entry in result["entries"]],
            [header_hash, footer_hash, ordinary_hash],
        )
        self.assertEqual(
            [entry["breaking_change"] for entry in result["entries"]],
            [True, True, False],
        )
        self.assertEqual(result["entries"][0]["breaking_description"], "")
        self.assertEqual(result["entries"][0]["migration_steps"], "")
        self.assertEqual(
            result["entries"][1]["breaking_description"],
            "旧配置需要迁移到 endpoint。",
        )
        self.assertEqual(
            result["entries"][1]["migration_steps"],
            "1. 将配置中的 api_url 改为 endpoint。\n2. 部署前确认 endpoint 可访问。",
        )

        markdown = render_markdown("v2.0", result["entries"], contributors=[])

        self.assertIn(f"`{header_hash}`", markdown)
        self.assertIn(f"`{footer_hash}`", markdown)
        self.assertIn("破坏性变更说明：\n  旧配置需要迁移到 endpoint。", markdown)
        self.assertIn("迁移步骤（提交：`" + footer_hash[:7] + "`）：", markdown)
        self.assertIn("1. 将配置中的 api_url 改为 endpoint。", markdown)
        self.assertIn("迁移步骤（提交：`" + header_hash[:7] + "`）：待补充迁移步骤", markdown)
        self.assertNotIn(f"破坏性变更（提交：`{ordinary_hash[:7]}`）", markdown)
        self.assertNotIn("待补充迁移步骤", markdown.split("修复普通读取问题", 1)[1])

    def test_merged_duplicate_titles_keep_breaking_and_migration_metadata(self):
        anchor_hash = self.commit("初始化项目")
        step_hash = self.commit(
            "feat(config)!: 更新配置结构",
            "BREAKING CHANGE: 配置结构已调整。\n\n迁移步骤:\n将旧配置转换为新结构。",
        )
        missing_steps_hash = self.commit(
            "feat(config)!: 更新配置结构",
            content="重复标题对应的不同文件内容。\n",
        )
        ordinary_hash = self.commit("fix: 修复普通问题")
        entries = read_new_commits(self.repo, anchor_hash)["entries"]

        markdown = render_markdown("v2.0", entries, merge_duplicates=True, contributors=[])

        self.assertEqual(markdown.count("- 更新配置结构"), 1)
        self.assertIn(f"`{step_hash}`、`{missing_steps_hash}`", markdown)
        self.assertIn("配置结构已调整。", markdown)
        self.assertIn(f"迁移步骤（提交：`{step_hash[:7]}`）：", markdown)
        self.assertIn("将旧配置转换为新结构。", markdown)
        self.assertIn(
            f"迁移步骤（提交：`{missing_steps_hash[:7]}`）：待补充迁移步骤",
            markdown,
        )
        self.assertIn("- 修复普通问题", markdown)
        self.assertNotIn(f"破坏性变更（提交：`{ordinary_hash[:7]}`）", markdown)

    def test_reads_commits_between_two_git_tag_boundaries_with_traceable_hashes(self):
        from_hash = self.commit("初始化 v1.0")
        self.git("tag", "v1.0")
        middle_hash = self.commit("feat: 增加中间版本功能")
        to_hash = self.commit("fix: 修复 v2.0 问题")
        self.git("tag", "-a", "v2.0", "-m", "v2.0")
        outside_hash = self.commit("chore: 发布后维护")

        draft = read_draft(self.repo, "v1.0", "v2.0")

        self.assertEqual(draft["from_ref"], "v1.0")
        self.assertEqual(draft["to_ref"], "v2.0")
        self.assertEqual(draft["title"], "v2.0 发布说明")
        self.assertEqual(
            [entry["hash"] for entry in draft["entries"]],
            [middle_hash, to_hash],
        )
        self.assertNotIn(from_hash, [entry["hash"] for entry in draft["entries"]])
        self.assertNotIn(outside_hash, [entry["hash"] for entry in draft["entries"]])
        self.assertEqual(resolve_commit_hash(self.repo, "v1.0"), from_hash)
        self.assertEqual(resolve_commit_hash(self.repo, "v2.0"), to_hash)
        self.assertTrue(all(len(entry["hash"]) in (40, 64) for entry in draft["entries"]))

    def test_reads_unmatched_commits_using_hashes_and_conventional_subject_lines(self):
        self.commit("初始化项目")
        self.git("tag", "v1.0")
        hash_covered = self.commit("fix: 已按提交哈希记录")
        subject_covered = self.commit("feat: 已按发布说明标题记录")
        unmatched = self.commit("chore: 尚未整理的变更")
        self.git("tag", "v2.0")

        markdown = (
            "# 版本 2.0\n\n"
            f"## 修复\n\n- 已按提交哈希记录（提交：`{hash_covered}`）\n\n"
            "## 新增功能\n\n- 已按发布说明标题记录\n"
        )
        result = read_unmatched_commits(self.repo, "v1.0", "v2.0", markdown)

        self.assertEqual(
            result,
            [{
                "hash": unmatched,
                "short_hash": unmatched[:7],
                "subject": "chore: 尚未整理的变更",
            }],
        )

    def test_reads_unmatched_commits_keeps_hidden_entries_uncovered_and_empty_text(self):
        self.commit("初始化项目")
        self.git("tag", "v1.0")
        first_hash = self.commit("docs: 更新指南")
        second_hash = self.commit("fix: 修复问题")
        self.git("tag", "v2.0")

        markdown = render_markdown(
            "v2.0",
            read_draft(self.repo, "v1.0", "v2.0")["entries"],
        )

        self.assertEqual(
            read_unmatched_commits(self.repo, "v1.0", "v2.0", markdown),
            [{
                "hash": first_hash,
                "short_hash": first_hash[:7],
                "subject": "docs: 更新指南",
            }],
        )
        self.assertEqual(
            [item["hash"] for item in read_unmatched_commits(self.repo, "v1.0", "v2.0", "")],
            [first_hash, second_hash],
        )

    def test_read_unmatched_commits_requires_markdown_text(self):
        with self.assertRaisesRegex(ValueError, "Markdown 文本"):
            read_unmatched_commits(self.repo, "v1.0", "v2.0", None)

    def test_read_unmatched_commits_returns_empty_for_an_empty_range(self):
        commit_hash = self.commit("初始化项目")
        self.git("tag", "v1.0")
        self.git("tag", "v2.0")

        self.assertEqual(read_unmatched_commits(self.repo, "v1.0", "v2.0", ""), [])
        self.assertEqual(resolve_commit_hash(self.repo, "v1.0"), commit_hash)

    def test_read_draft_deduplicates_authors_and_renders_hidden_contributors(self):
        anchor_hash = self.commit("初始化项目")
        self.git("tag", "v1.0")
        self.commit("feat: 增加公开功能", author=" Alice ")
        self.commit("docs: 更新内部文档", author=" Bob ")
        self.commit("fix: 修复问题", author="Alice")
        self.git("tag", "v2.0")

        draft = read_draft(self.repo, "v1.0", "v2.0")
        markdown = render_markdown(draft["title"], draft["entries"])

        self.assertEqual(draft["contributors"], ["Alice", "Bob"])
        self.assertTrue(draft["entries"][1]["hidden"])
        self.assertIn("## 贡献者\n\n- Alice\n- Bob", markdown)

    def test_conventional_labels_render_in_stable_category_order(self):
        anchor_hash = self.commit("初始化项目")
        self.commit("chore: update dependencies")
        self.commit("refactor: simplify setup")
        self.commit("style: format modules")
        self.commit("test: cover edge cases")
        self.commit("build: update toolchain")
        self.commit("ci: run release checks")
        self.commit("perf: speed up search")
        self.commit("fix: handle empty input")
        self.commit("feat: add export")
        self.commit("custom: experimental integration")

        result = read_new_commits(self.repo, anchor_hash)
        entries = result["entries"]
        self.assertEqual(
            [entry["category"] for entry in entries],
            [
                "维护",
                "维护",
                "维护",
                "维护",
                "维护",
                "维护",
                "性能优化",
                "修复",
                "新增功能",
                "其他变更",
            ],
        )
        self.assertEqual(
            [entry["hidden"] for entry in entries[:6]],
            [False, True, True, True, True, True],
        )

        markdown = render_markdown("v2.0", entries, contributors=[])
        self.assertEqual(
            [line[3:] for line in markdown.splitlines() if line.startswith("## ")],
            ["新增功能", "修复", "性能优化", "维护", "其他变更"],
        )

    def test_render_markdown_normalizes_explicit_contributors_and_omits_empty_section(self):
        entries = [{"title": "公开变更", "category": "修复", "author": "   "}]

        markdown = render_markdown(
            "v2.0",
            entries,
            contributors=[" Alice ", "", "Alice", "  Bob  "],
        )
        without_contributors = render_markdown("v2.0", entries)

        self.assertIn("## 贡献者\n\n- Alice\n- Bob", markdown)
        self.assertNotIn("## 贡献者", without_contributors)

    def test_apply_edits_preserves_breaking_change_fields_and_original_order(self):
        anchor_hash = self.commit("初始化项目")
        first_hash = self.commit("feat: 更改配置格式")
        second_hash = self.commit("fix: 修正数据导入")
        original_entries = read_new_commits(self.repo, anchor_hash)["entries"]
        edited_entries = [
            {
                "hash": second_hash,
                "title": original_entries[1]["title"],
                "category": original_entries[1]["category"],
                "hidden": original_entries[1]["hidden"],
                "breaking_change": False,
                "migration_steps": "",
            },
            {
                "hash": first_hash,
                "title": original_entries[0]["title"],
                "category": original_entries[0]["category"],
                "hidden": original_entries[0]["hidden"],
                "breaking_change": True,
                "migration_steps": "先备份配置文件\n再更新配置格式",
            },
        ]

        updated = apply_edits(original_entries, edited_entries)

        self.assertEqual([entry["hash"] for entry in updated], [first_hash, second_hash])
        self.assertTrue(updated[0]["breaking_change"])
        self.assertEqual(updated[0]["migration_steps"], "先备份配置文件\n再更新配置格式")
        self.assertFalse(updated[1]["breaking_change"])
        self.assertEqual(updated[1]["migration_steps"], "")

    def test_apply_edits_accepts_legacy_entries_without_breaking_change_fields(self):
        anchor_hash = self.commit("初始化项目")
        self.commit("feat: 兼容旧草稿")
        current_entries = read_new_commits(self.repo, anchor_hash)["entries"]
        legacy_entries = [
            {key: value for key, value in entry.items() if key not in {"breaking_change", "migration_steps"}}
            for entry in current_entries
        ]

        updated = apply_edits(legacy_entries, legacy_entries)

        self.assertFalse(updated[0]["breaking_change"])
        self.assertEqual(updated[0]["migration_steps"], "")

    def test_apply_edits_rejects_invalid_breaking_change_field_types(self):
        anchor_hash = self.commit("初始化项目")
        self.commit("feat: 需要检查字段类型")
        original_entries = read_new_commits(self.repo, anchor_hash)["entries"]
        base_edit = {
            "hash": original_entries[0]["hash"],
            "title": original_entries[0]["title"],
            "category": original_entries[0]["category"],
            "hidden": original_entries[0]["hidden"],
        }

        for field_values, message in (
            ({"breaking_change": 1}, "破坏性变更状态必须是布尔值"),
            ({"migration_steps": None}, "迁移步骤必须是文本"),
        ):
            with self.subTest(field_values=field_values):
                with self.assertRaisesRegex(ValueError, message):
                    apply_edits(original_entries, [{**base_edit, **field_values}])

    def test_same_head_returns_no_new_entries(self):
        head_hash = self.commit("fix: 修正已有问题")

        result = read_new_commits(self.repo, head_hash)

        self.assertEqual(result, {"anchor_hash": head_hash, "head_hash": head_hash, "entries": []})

    def test_exact_revert_relationship_is_exposed_without_hiding_either_entry(self):
        anchor_hash = self.commit("初始化项目")
        target_hash = self.commit("feat: 增加可撤销功能")
        revert_hash = self.commit(
            'Revert "feat: 增加可撤销功能"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)

        self.assertEqual([entry["hash"] for entry in result["entries"]], [target_hash, revert_hash])
        self.assertFalse(result["entries"][0]["hidden"])
        self.assertFalse(result["entries"][1]["hidden"])
        self.assertEqual(
            result["entries"][0]["revert"],
            {
                "source_hash": None,
                "target_hash": None,
                "status": "not_revert",
                "target_in_range": None,
                "can_confirm_bidirectional": False,
            },
        )
        self.assertEqual(
            result["entries"][1]["revert"],
            {
                "source_hash": revert_hash,
                "target_hash": target_hash,
                "status": "exact_in_range",
                "target_in_range": True,
                "can_confirm_bidirectional": True,
            },
        )

    def test_revert_target_outside_range_is_not_confirmable(self):
        target_hash = self.commit("feat: 范围外的提交")
        anchor_hash = self.commit("设置范围起点")
        revert_hash = self.commit(
            'Revert "feat: 范围外的提交"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], revert_hash)
        self.assertEqual(revert["source_hash"], revert_hash)
        self.assertEqual(revert["target_hash"], target_hash)
        self.assertEqual(revert["status"], "target_out_of_range")
        self.assertFalse(revert["target_in_range"])
        self.assertFalse(revert["can_confirm_bidirectional"])

    def test_unresolvable_revert_target_requires_manual_review(self):
        anchor_hash = self.commit("初始化项目")
        unknown_target_hash = "f" * 40
        revert_hash = self.commit(
            'Revert "未知目标"',
            f"This reverts commit {unknown_target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], revert_hash)
        self.assertEqual(revert["target_hash"], unknown_target_hash)
        self.assertEqual(revert["status"], "manual_review")
        self.assertFalse(revert["target_in_range"])
        self.assertFalse(revert["can_confirm_bidirectional"])

    def test_unrelated_local_revert_target_is_outside_range(self):
        anchor_hash = self.commit("初始化项目")
        self.git("checkout", "--orphan", "unrelated-target")
        self.git("rm", "-rf", ".")
        target_hash = self.commit("feat: 不相关历史中的提交")
        self.git("checkout", "--detach", anchor_hash)
        revert_hash = self.commit(
            'Revert "feat: 不相关历史中的提交"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], revert_hash)
        self.assertEqual(revert["target_hash"], target_hash)
        self.assertEqual(revert["status"], "target_out_of_range")
        self.assertFalse(revert["target_in_range"])
        self.assertFalse(revert["can_confirm_bidirectional"])

    def test_revert_target_in_existing_draft_before_anchor_is_in_range(self):
        initial_anchor = self.commit("初始化项目")
        target_hash = self.commit("feat: 已在草稿中的提交")
        known_entries = read_new_commits(self.repo, initial_anchor)["entries"]
        anchor_hash = self.commit("推进只读锚点")
        revert_hash = self.commit(
            'Revert "feat: 已在草稿中的提交"',
            f"This reverts commit {target_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash, known_entries=known_entries)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], revert_hash)
        self.assertEqual(revert["target_hash"], target_hash)
        self.assertEqual(revert["status"], "exact_in_range")
        self.assertTrue(revert["target_in_range"])
        self.assertTrue(revert["can_confirm_bidirectional"])

    def test_revert_chain_requires_manual_review_for_each_revert(self):
        anchor_hash = self.commit("初始化项目")
        target_hash = self.commit("feat: 链式撤销目标")
        first_revert_hash = self.commit(
            'Revert "feat: 链式撤销目标"',
            f"This reverts commit {target_hash}.",
        )
        second_revert_hash = self.commit(
            'Revert "Revert feat: 链式撤销目标"',
            f"This reverts commit {first_revert_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash)
        entries = {entry["hash"]: entry for entry in result["entries"]}

        for source_hash in (first_revert_hash, second_revert_hash):
            with self.subTest(source_hash=source_hash):
                self.assertEqual(entries[source_hash]["revert"]["status"], "chain_review")
                self.assertFalse(entries[source_hash]["revert"]["can_confirm_bidirectional"])
        self.assertEqual(len(result["entries"]), 3)

    def test_endpoint_revert_chain_reports_restored_relationship(self):
        feature_hash = "a" * 40
        revert_hash = "b" * 40
        reapply_hash = "c" * 40
        entries = [{"hash": reapply_hash, "subject": 'Revert "Revert feature"'}]
        endpoint_history = [
            {"hash": feature_hash, "subject": "feat: feature", "body": ""},
            {
                "hash": revert_hash,
                "subject": 'Revert "feat: feature"',
                "body": f"This reverts commit {feature_hash}.",
            },
            {
                "hash": reapply_hash,
                "subject": 'Revert "Revert feat: feature"',
                "body": f"This reverts commit {revert_hash}.",
            },
        ]

        _add_revert_metadata(
            entries,
            bodies={reapply_hash: f"This reverts commit {revert_hash}."},
            endpoint_history=endpoint_history,
            parent_map={feature_hash: (), revert_hash: (feature_hash,), reapply_hash: (revert_hash,)},
        )

        self.assertEqual(
            entries[0]["revert_chains"],
            [{"hashes": [feature_hash, revert_hash, reapply_hash], "state": "restored", "uncertain": False}],
        )

    def test_endpoint_revert_chain_ignores_history_after_endpoint(self):
        feature_hash = "a" * 40
        revert_hash = "b" * 40
        later_reapply_hash = "c" * 40
        entries = [{"hash": revert_hash, "subject": 'Revert "feat: feature"'}]

        _add_revert_metadata(
            entries,
            bodies={revert_hash: f"This reverts commit {feature_hash}."},
            endpoint_history=[
                {"hash": feature_hash, "subject": "feat: feature", "body": ""},
                {
                    "hash": revert_hash,
                    "subject": 'Revert "feat: feature"',
                    "body": f"This reverts commit {feature_hash}.",
                },
            ],
            parent_map={
                feature_hash: (),
                revert_hash: (feature_hash,),
                later_reapply_hash: (revert_hash,),
            },
        )

        self.assertEqual(
            entries[0]["revert_chains"],
            [{"hashes": [feature_hash, revert_hash], "state": "reverted", "uncertain": False}],
        )

    def test_revert_of_existing_draft_revert_requires_chain_review(self):
        initial_anchor = self.commit("初始化项目")
        target_hash = self.commit("feat: 跨锚点撤销链目标")
        first_revert_hash = self.commit(
            'Revert "feat: 跨锚点撤销链目标"',
            f"This reverts commit {target_hash}.",
        )
        known_entries = read_new_commits(self.repo, initial_anchor)["entries"]
        anchor_hash = self.commit("推进只读锚点")
        second_revert_hash = self.commit(
            'Revert "Revert feat: 跨锚点撤销链目标"',
            f"This reverts commit {first_revert_hash}.",
        )

        result = read_new_commits(self.repo, anchor_hash, known_entries=known_entries)
        revert = result["entries"][0]["revert"]

        self.assertEqual(result["entries"][0]["hash"], second_revert_hash)
        self.assertEqual(revert["target_hash"], first_revert_hash)
        self.assertEqual(revert["status"], "chain_review")
        self.assertTrue(revert["target_in_range"])
        self.assertFalse(revert["can_confirm_bidirectional"])

    def test_revert_subject_without_one_full_hash_target_requires_manual_review(self):
        anchor_hash = self.commit("初始化项目")
        target_hash = self.commit("feat: 原始变更")
        short_hash_revert = self.commit(
            'Revert "feat: 原始变更"',
            f"This reverts commit {target_hash[:12]}.",
        )
        missing_target_revert = self.commit('Revert "feat: 原始变更" (missing target)')
        ambiguous_revert = self.commit(
            'Revert "存在多个撤销目标"',
            f"This reverts commit {target_hash}.\nThis reverts commit {anchor_hash}.",
        )
        malformed_body_revert = self.commit(
            "chore: 不完整的撤销元数据",
            f"This reverts commit {target_hash[:12]}",
        )

        result = read_new_commits(self.repo, anchor_hash)
        entries = {entry["hash"]: entry for entry in result["entries"]}

        for source_hash in (
            short_hash_revert,
            missing_target_revert,
            ambiguous_revert,
            malformed_body_revert,
        ):
            with self.subTest(source_hash=source_hash):
                self.assertEqual(entries[source_hash]["revert"]["status"], "manual_review")
                self.assertIsNone(entries[source_hash]["revert"]["target_hash"])
                self.assertFalse(entries[source_hash]["revert"]["can_confirm_bidirectional"])

    def test_missing_or_diverged_anchor_requires_range_reselection(self):
        base_hash = self.commit("初始化项目")
        diverged_anchor = self.commit("feat: 新增但后来移除")
        self.git("reset", "--hard", base_hash)

        for anchor_hash in (diverged_anchor, "f" * 40):
            with self.subTest(anchor_hash=anchor_hash):
                with self.assertRaisesRegex(ValueError, "请重新选择版本范围"):
                    read_new_commits(self.repo, anchor_hash)


if __name__ == "__main__":
    unittest.main()
