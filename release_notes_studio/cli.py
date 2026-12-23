"""面向版本发布者的中文命令行入口。"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Sequence

from .changelog import filter_changelog, read_changelog, update_changelog, write_changelog
from .changelog_export import convert_drafts, write_changelog as write_export_changelog
from .commit_picker import list_candidates, select_commits
from .commit_range_draft import read_unmatched_commits, resolve_commit_hash
from .commit_range_draft.core import _add_revert_metadata, _locally_resolvable_revert_targets
from .contributor_credits import (
    list_contributors,
    render_markdown as render_contributor_credits,
    summarize_contributors,
)
from .contributor_summary import (
    render_markdown_summary,
    render_terminal_summary,
    summarize_contributors as summarize_range_contributors,
)
from .audience_variants import generate_variants, merge_variant_edits
from .component_overview import (
    build_overview,
    load_component_drafts,
    render_markdown as render_overview_markdown,
)
from .core import (
    COMMIT_TYPE_CATEGORIES,
    classify_commits,
    collect_commits,
    file_change_summary,
    filter_commits_by_paths,
    filter_commits_by_type,
    render_commit_summary,
    render_markdown as render_changes_markdown,
    render_audience_views,
)
from .release_draft import (
    generate_release_draft,
    load_draft,
    load_release_body,
    render_github_release_markdown,
    render_markdown as render_release_markdown,
    save_draft,
)
from .release_draft.bundle_export import build_release_bundle
from .release_draft_diff import compare_markdown, render_markdown_diff
from .release_note_templates import apply_template, list_templates, load_template, save_template
from .release_readiness import check_release_readiness
from .upgrade_guide import generate_upgrade_guide, render_markdown
from .tag_compare import compare_refs, list_refs


class _ChineseHelpFormatter(argparse.HelpFormatter):
    def _format_usage(
        self,
        usage: str | None,
        actions: list[argparse.Action],
        groups: list[argparse._MutuallyExclusiveGroup],
        prefix: str | None,
    ) -> str:
        formatted = super()._format_usage(usage, actions, groups, prefix)
        return formatted.replace("usage:", "用法：", 1)


class _ChineseArgumentParser(argparse.ArgumentParser):
    _help_labels = {
        "positional arguments": "位置参数",
        "options": "选项",
        "optional arguments": "选项",
    }

    def __init__(self, *args: object, **kwargs: object) -> None:
        kwargs["add_help"] = False
        kwargs.setdefault("formatter_class", _ChineseHelpFormatter)
        super().__init__(*args, **kwargs)
        for group in self._action_groups:
            group.title = self._help_labels.get(group.title, group.title)
        self.add_argument(
            "-h", "--help", action="help", help="显示此帮助信息并退出"
        )

    def error(self, message: str) -> None:
        translations = (
            ("the following arguments are required:", "缺少必需参数："),
            ("unrecognized arguments:", "无法识别的参数："),
            ("invalid choice:", "无效选项："),
            (" (choose from ", " (可选值为 "),
            ("invalid int value:", "无效整数："),
            ("invalid float value:", "无效小数："),
            ("expected one argument", "缺少参数值"),
        )
        for english, chinese in translations:
            message = message.replace(english, chinese)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: 错误：{message}\n")


def build_parser(prog: str = "release-notes-studio") -> argparse.ArgumentParser:
    parser = _ChineseArgumentParser(
        prog=prog,
        description="从 Git 版本范围生成发布说明，在本地网页审阅并导出 Markdown。",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    generate = commands.add_parser(
        "generate", help="按 Git 版本范围生成分类发布说明草稿",
        description=(
            "读取起始版本之后、目标版本及之前的提交，分类生成 Markdown。"
            "起始版本和目标版本可使用本地 Git 标签、分支或提交；可运行 `git tag --list` 查看标签。"
            "首次体验可运行 `release-notes-studio demo`。"
            "可按一个或多个仓库目录筛选，默认覆盖整个仓库。"
            "识别提交正文中显式标记的 BREAKING CHANGE 和迁移步骤（也接受迁移说明、Migration Steps 或 Migration）；"
            "迁移步骤只整理提交原文，不会推断、验证或执行。"
            "标准 git revert 仅在撤销提交和被撤销提交都位于本次 Git 范围、正文明确包含完整 40 或 64 位提交哈希，"
            "且两者构成普通提交的一对时确认对应关系；范围外目标、合并提交、链式撤销或无法确认的情况保留原文并标记为人工审阅。"
            "实际生成命令为 `release-notes-studio generate START_REF TARGET_REF --repo PATH`，请将占位符替换为实际引用和仓库路径。"
        ),
    )
    generate.add_argument(
        "from_ref", nargs="?", metavar="起始版本",
        help="起始 Git 标签、分支或提交（不包含）",
    )
    generate.add_argument(
        "to_ref", nargs="?", metavar="目标版本",
        help="目标 Git 标签、分支或提交（包含）",
    )
    generate.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    generate.add_argument("--title", help="发布说明标题（默认使用目标版本）")
    generate.add_argument("--rules", type=Path, help="自定义分类规则 JSON 文件，包含 pattern 和 category")
    generate.add_argument(
        "--path",
        action="append",
        dest="paths",
        metavar="目录",
        help="仅包含仓库内触及指定目录的提交；可重复指定（默认整个仓库）",
    )
    generate.add_argument(
        "--type",
        action="append",
        choices=tuple(COMMIT_TYPE_CATEGORIES),
        dest="types",
        metavar="类型",
        help="仅包含指定提交类型；可重复指定（feat、fix、perf、maintenance、other）",
    )
    generate.add_argument(
        "--group-by-component",
        action="store_true",
        help="按提交变更文件的顶层目录分组；跨目录提交会出现在每个相关组件中",
    )
    generate.add_argument("--exclude-other", action="store_true", help="导出时省略“其他变更”分类")
    generate.add_argument(
        "-o", "--output", "--output-file", type=Path,
        help="Markdown 输出文件（默认输出到终端预览）",
    )
    generate.set_defaults(handler=_run_generate)

    commit_summary = commands.add_parser(
        "commit-summary",
        help="汇总 Git 版本范围内的提交分类与变更",
        description="读取起始版本之后、目标版本及之前的提交，并生成中文摘要。",
    )
    commit_summary.add_argument("from_ref", metavar="起始版本", help="起始 Git 标签、分支或提交（不包含）")
    commit_summary.add_argument("to_ref", metavar="目标版本", help="目标 Git 标签、分支或提交（包含）")
    commit_summary.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    commit_summary.add_argument("--rules", type=Path, help="自定义分类规则 JSON 文件，包含 pattern 和 category")
    commit_summary.add_argument(
        "--group-by-component",
        action="store_true",
        help="按提交变更文件的顶层目录分组；跨目录提交会出现在每个相关组件中",
    )
    commit_summary.set_defaults(handler=_run_commit_summary)

    contributor_summary = commands.add_parser(
        "contributor-summary",
        help="汇总 Git 版本范围内的贡献者",
        description="读取起始版本之后、目标版本及之前的提交，生成贡献者终端摘要和 Markdown 文件。",
    )
    contributor_summary.add_argument("from_ref", metavar="起始版本", help="起始 Git 标签、分支或提交（不包含）")
    contributor_summary.add_argument("to_ref", metavar="目标版本", help="目标 Git 标签、分支或提交（包含）")
    contributor_summary.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    contributor_summary.add_argument(
        "--markdown-output", type=Path, required=True, metavar="Markdown文件", help="贡献者摘要 Markdown 输出文件"
    )
    contributor_summary.set_defaults(handler=_run_contributor_summary)

    multi_format = commands.add_parser(
        "multi-format",
        help="一次生成提交摘要和发布说明 Markdown",
        description=(
            "只读取并分类一次 Git 版本范围内的提交，再将同一批提交渲染为终端摘要并导出 Markdown。"
            "若仓库配置了 GitHub origin，两种输出会保留相同的提交来源链接。"
        ),
    )
    multi_format.add_argument("from_ref", metavar="起始版本", help="起始 Git 标签、分支或提交（不包含）")
    multi_format.add_argument("to_ref", metavar="目标版本", help="目标 Git 标签、分支或提交（包含）")
    multi_format.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    multi_format.add_argument(
        "--markdown-output", type=Path, required=True, metavar="Markdown文件", help="发布说明 Markdown 输出文件"
    )
    multi_format.add_argument("--rules", type=Path, help="自定义分类规则 JSON 文件，包含 pattern 和 category")
    multi_format.add_argument(
        "--group-by-component",
        action="store_true",
        help="按提交变更文件的顶层目录分组；跨目录提交会出现在每个相关组件中",
    )
    multi_format.set_defaults(handler=_run_multi_format)

    draft_range = commands.add_parser(
        "draft-range",
        aliases=["tag-range"],
        help="按两个 Git 标签或其他提交范围预览、生成并编辑发布说明草稿",
        description=(
            "按两个 Git 标签或其他 Git 提交范围预览或生成草稿，可按提交哈希修改标题、分类或隐藏条目。"
            "--preview 以 JSON 只读列出范围提交；--preview-unmatched 检查草稿中未覆盖的提交。"
        ),
    )
    draft_range.add_argument("from_ref", metavar="起始版本", help="起始 Git 标签、分支或提交（不包含）")
    draft_range.add_argument("to_ref", metavar="目标版本", help="目标 Git 标签、分支或提交（包含）")
    draft_range.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    draft_range.add_argument(
        "--preview",
        action="store_true",
        help="只读预览 Git 提交范围，并以 JSON 输出完整提交哈希与合并标记",
    )
    draft_range.add_argument(
        "--preview-unmatched",
        action="store_true",
        help="只读检查 Markdown 草稿中未匹配的范围提交，并以 JSON 输出",
    )
    draft_range.add_argument(
        "--draft-file",
        type=Path,
        help="要检查的 Markdown 草稿文件（与 --preview-unmatched 一起使用）",
    )
    draft_range.add_argument("--title", help="发布说明总标题")
    draft_range.add_argument("--rules", type=Path, help="自定义分类规则 JSON 文件，包含 pattern 和 category")
    draft_range.add_argument(
        "--entry",
        action="append",
        default=[],
        metavar="完整哈希=标题",
        help="修改指定提交的条目标题；可重复指定",
    )
    draft_range.add_argument(
        "--category",
        action="append",
        default=[],
        metavar="完整哈希=分类",
        help="修改指定提交的条目分类；可重复指定",
    )
    draft_range.add_argument(
        "--hide",
        action="append",
        default=[],
        metavar="完整哈希",
        help="隐藏指定提交对应的条目；可重复指定",
    )
    draft_range.add_argument(
        "--merge-duplicates",
        action="store_true",
        help="合并重复条目",
    )
    draft_range.add_argument(
        "-o", "--output", "--output-file", type=Path,
        help="Markdown 草稿输出文件（默认终端预览；已存在的文件不会覆盖）",
    )
    draft_range.set_defaults(handler=_run_draft_range)

    compare = commands.add_parser(
        "compare",
        help="选择两个 Git 标签或引用，预览提交、作者和变更文件",
        description="比较两个 Git 标签、分支或提交，确认范围后可直接生成或更新版本说明草稿。",
    )
    compare.add_argument("from_ref", metavar="起始引用", help="较早的 Git 标签、分支或提交（不包含）")
    compare.add_argument("to_ref", metavar="目标引用", help="较新的 Git 标签、分支或提交（包含）")
    compare.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    compare.add_argument("--rules", type=Path, help="自定义分类规则 JSON 文件，包含 pattern 和 category")
    compare.add_argument("--json", action="store_true", help="以 JSON 输出完整比较结果，便于脚本使用")
    compare.add_argument(
        "--draft", "--create-draft", "--update-draft", dest="draft", action="store_true",
        help="使用当前比较范围生成或更新版本说明草稿",
    )
    compare.add_argument(
        "--draft-output", "--output", dest="draft_output", type=Path,
        help="草稿输出文件；与 --draft 一起使用时写入 Markdown，不指定则输出到终端",
    )
    compare.add_argument("--project", help="发布项目名称（默认使用仓库目录名）")
    compare.add_argument("--title", help="版本说明标题（默认使用项目名和目标版本）")
    compare.add_argument("--date", help="发布日期，格式 YYYY-MM-DD（默认今天）")
    compare.add_argument("--summary", help="自定义发布摘要")
    compare.add_argument("--body-file", type=Path, help="使用指定 Markdown 文件作为草稿正文")
    compare.set_defaults(handler=_run_compare)

    smoke = commands.add_parser(
        "smoke", help="自动创建临时 Git 仓库，实跑生成与 Markdown 导出验证",
    )
    smoke.add_argument("--repo", type=Path, default=Path.cwd(), help="临时示例仓库的存放目录（验证后自动清理）")
    smoke.set_defaults(handler=_run_smoke)

    demo = commands.add_parser(
        "demo", help="创建保留的首次发布演示仓库并导出 Markdown",
        description=(
            "创建保留的首次发布演示仓库，在系统临时目录创建带有真实 Git 标签范围的演示仓库，"
            "并保留仓库和 Markdown 文件。"
        ),
    )
    demo.set_defaults(handler=_run_demo)

    upgrade = commands.add_parser(
        "upgrade",
        help="生成两个版本之间的升级指南",
        description=(
            "根据版本范围内的提交生成新增功能、变化内容和升级注意事项。"
            "迁移步骤只整理提交中显式标记的原文，不会推断、验证或执行。"
        ),
    )
    upgrade.add_argument("from_ref", metavar="起始版本", help="较早的 Git 标签、分支或提交")
    upgrade.add_argument("to_ref", metavar="目标版本", help="较新的 Git 标签、分支或提交")
    upgrade.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    upgrade.add_argument("-o", "--output", type=Path, help="将 Markdown 指南写入文件（默认输出到终端）")
    upgrade.add_argument("--project", help="在指南标题中使用的项目名称")
    upgrade.add_argument(
        "--edit",
        action="store_true",
        help="导出后使用 VISUAL 或 EDITOR 指定的编辑器打开文件（需同时指定 --output）",
    )
    upgrade.set_defaults(handler=_run_upgrade)

    release = commands.add_parser(
        "release",
        aliases=["github-release-draft"],
        help="生成完整 Release 草稿；github-release-draft 别名输出发布页格式",
        description=(
            "从 Git 版本范围生成 Release 草稿。release 输出包含安装、下载等信息的完整草稿；"
            "github-release-draft 别名输出适合粘贴到 GitHub 发布页的标题、变更内容和升级提示。"
            "可用 --audience 生成面向用户或开发者的精简说明。两者均只预览或导出 Markdown，不会上传到 GitHub。"
        ),
    )
    release.add_argument("from_ref", metavar="起始版本", help="较早的 Git 标签、分支或提交")
    release.add_argument("to_ref", metavar="目标版本", help="要发布的 Git 标签、分支或提交")
    release.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    release.add_argument("--template", help="应用指定的发布说明模板")
    release.add_argument("--project", help="发布项目名称（默认使用仓库目录名）")
    release.add_argument("--title", help="自定义发布标题（默认使用项目名和目标版本）")
    release.add_argument("--date", help="发布日期，格式 YYYY-MM-DD（默认今天）")
    release.add_argument("--summary", help="自定义发布摘要（默认根据版本变更生成）")
    release.add_argument(
        "--audience",
        choices=("user", "developer"),
        help="生成用户版或开发者版精简发布说明（与 --body-file、完整草稿元数据选项不兼容）",
    )
    release.add_argument(
        "--prerelease-stage",
        choices=("alpha", "beta", "rc"),
        help="预发布阶段；留空时生成正式版本标签",
    )
    release.add_argument(
        "--prerelease-number",
        type=int,
        default=None,
        help="预发布阶段序号（默认 1；需同时指定 --prerelease-stage）",
    )
    release.add_argument(
        "--body-file", "--notes-file", dest="body_file", type=Path,
        help="使用已整理的 Markdown 文件作为变更正文",
    )
    release.add_argument(
        "--installation",
        help="自定义安装或升级提示（默认提示因完整 Release 或 GitHub 页面格式而异）",
    )
    release.add_argument("--download-url", help="版本下载地址（未填写时保留占位）")
    release.add_argument("--docs-url", help="文档地址（未填写时保留占位）")
    release.add_argument("--acknowledgements", "--thanks", dest="acknowledgements", help="致谢信息")
    release.add_argument(
        "--contributor-credits",
        action="store_true",
        help="根据本次 Git 版本范围自动生成贡献者致谢",
    )
    release.add_argument(
        "--commit",
        action="append",
        dest="commit_hashes",
        metavar="提交哈希",
        help="仅将指定提交纳入草稿；可重复传入以选择多条提交",
    )
    release.add_argument(
        "--select-commits",
        action="store_true",
        help="交互查看提交作者、时间和变更文件，并选择本次发布范围",
    )
    release.add_argument("-o", "--output", type=Path, help="将最终 Markdown 写入文件（默认输出到终端供复制）")
    release.add_argument("--draft-output", type=Path, help="同时保存可重新编辑和导出的 Release 草稿 JSON 文件")
    release.add_argument("--copy", action="store_true", help="将最终 Markdown 复制到系统剪贴板")
    release.add_argument("--preview", action="store_true", help="复制或导出后，同时在终端预览最终 Markdown")
    release.set_defaults(handler=_run_release)

    templates = commands.add_parser(
        "template",
        help="管理发布说明模板",
        description="保存并查看仓库专属的发布说明标题与分类顺序模板。",
    )
    template_commands = templates.add_subparsers(dest="template_command", required=True)

    template_save = template_commands.add_parser(
        "save", help="保存发布说明模板",
        description="为指定 Git 仓库保存标题格式和分类顺序。",
    )
    template_save.add_argument("name", metavar="名称", help="模板名称")
    template_save.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    template_save.add_argument("--title-format", required=True, help="标题格式，可使用 {project} 和 {version}")
    template_save.add_argument(
        "--category-order",
        help="分类顺序，以逗号分隔（默认：新增功能、修复、性能优化、维护、其他变更）",
    )
    template_save.set_defaults(handler=_run_template_save)

    template_list = template_commands.add_parser(
        "list", help="列出发布说明模板",
        description="查看指定 Git 仓库中已保存的发布说明模板。",
    )
    template_list.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    template_list.set_defaults(handler=_run_template_list)

    release_edit = commands.add_parser(
        "release-edit",
        help="重新打开已保存的 Release 草稿并编辑 Markdown",
        description="直接修改已保存的 Markdown，不需要 Git 仓库，也不会重新生成草稿。",
    )
    release_edit.add_argument("draft_path", metavar="草稿文件", type=Path, help="已保存的 Release 草稿 JSON 文件")
    release_edit.add_argument("--markdown-file", type=Path, help="使用此 UTF-8 Markdown 文件替换选中受众的正文；留空时使用 VISUAL 或 EDITOR 编辑")
    release_edit.add_argument("--audience", choices=("user", "developer"), help="编辑用户版或开发者版（默认使用草稿中保存的选择）")
    release_edit.set_defaults(handler=_run_release_edit)

    release_check = commands.add_parser(
        "release-check",
        help="检查已保存的 Release 草稿版本、分类内容和未处理占位符",
        description=(
            "只读检查指定受众的已保存草稿：核对目标版本、变更分类内容与未处理占位符，"
            "并检查链接和来源追溯；列出需要修订的问题，不修改原稿。"
        ),
    )
    release_check.add_argument("draft_path", metavar="草稿文件", type=Path, help="已保存的 Release 草稿 JSON 文件")
    release_check.add_argument("--audience", choices=("user", "developer"), default="user", help="检查用户版或开发者版（默认 user）")
    release_check.add_argument("--timeout", type=_positive_timeout, default=5.0, metavar="秒", help="来源链接检查超时秒数（必须大于 0，默认 5）")
    release_check.add_argument("--json", action="store_true", help="以 JSON 输出检查结果，便于脚本使用")
    release_check.set_defaults(handler=_run_release_check)

    release_export = commands.add_parser(
        "release-export",
        help="原样导出已保存的 Release 草稿 Markdown",
        description="直接导出已保存的 Markdown，不需要 Git 仓库，也不会重新生成草稿。",
    )
    release_export.add_argument("draft_path", metavar="草稿文件", type=Path, help="已保存的 Release 草稿 JSON 文件")
    release_export.add_argument("-o", "--output", type=Path, help="Markdown 输出文件（默认原样输出到终端）")
    release_export.add_argument("--audience", choices=("user", "developer"), help="导出用户版或开发者版（默认使用草稿中保存的选择）")
    release_export.set_defaults(handler=_run_release_export)

    release_bundle_export = commands.add_parser(
        "release-bundle-export",
        help="将已保存的 Release 草稿导出为发布包",
        description="导出指定受众的 Release Markdown 和 metadata.json。",
    )
    release_bundle_export.add_argument("draft_path", metavar="草稿文件", type=Path, help="已保存的 Release 草稿 JSON 文件")
    release_bundle_export.add_argument("--output-dir", type=Path, required=True, metavar="目录", help="发布包输出目录")
    release_bundle_export.add_argument("--audience", choices=("user", "developer"), help="导出用户版或开发者版（默认使用草稿中保存的选择）")
    release_bundle_export.set_defaults(handler=_run_release_bundle_export)

    release_diff = commands.add_parser(
        "release-diff",
        help="比较两个已保存的 Release 草稿",
        description="比较两个已保存草稿所选受众的 Markdown 正文，并输出可阅读的差异。可传入两个草稿文件路径，或通过草稿来源目录和两个版本号查找。",
    )
    release_diff.add_argument(
        "old_draft_path",
        metavar="旧草稿或版本",
        type=Path,
        help="较早的 Release 草稿 JSON 文件；指定 --draft-source 时填写版本号",
    )
    release_diff.add_argument(
        "new_draft_path",
        metavar="新草稿或版本",
        type=Path,
        help="较新的 Release 草稿 JSON 文件；指定 --draft-source 时填写版本号",
    )
    release_diff.add_argument(
        "--draft-source", type=Path,
        help="草稿来源文件或目录；与两个版本号位置参数一起使用以按版本查找草稿",
    )
    release_diff.add_argument("--audience", choices=("user", "developer"), help="比较用户版或开发者版（默认分别使用草稿中保存的选择）")
    release_diff.add_argument("-o", "--output", type=Path, help="将 Markdown 差异写入文件（默认输出到终端）")
    release_diff.set_defaults(handler=_run_release_diff)

    release_body = commands.add_parser(
        "release-body",
        help="按版本导出 GitHub Release 正文和标签",
        description="从已保存的 Release 草稿导出 GitHub Release 正文，并将版本标签写入标准错误。",
    )
    release_body.add_argument("version", metavar="版本", help="要导出的版本号或 Git 标签")
    release_body.add_argument("--draft-source", type=Path, required=True, help="已保存的 Release 草稿 JSON 或 Markdown 文件，也可以指定草稿目录")
    release_body.add_argument("--audience", choices=("user", "developer"), help="导出用户版或开发者版（默认使用草稿中保存的选择）")
    release_body.add_argument("-o", "--output", type=Path, help="将 Markdown 正文写入文件（默认写入标准输出）")
    release_body.set_defaults(handler=_run_release_body)

    audiences = commands.add_parser(
        "audiences",
        help="从同一版本范围生成用户版和开发者版说明",
        description=(
            "保存、编辑、预览并导出同一版本草稿的两种受众说明。"
            "识别提交正文中显式标记的 BREAKING CHANGE 和迁移步骤（也接受迁移说明、Migration Steps 或 Migration）；"
            "迁移步骤只整理提交原文，不会推断、验证或执行。"
        ),
    )
    audiences.add_argument("from_ref", metavar="起始版本", help="较早的 Git 标签、分支或提交")
    audiences.add_argument("to_ref", metavar="目标版本", help="较新的 Git 标签、分支或提交")
    audiences.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    audiences.add_argument("--project", help="发布项目名称（默认使用仓库目录名）")
    audiences.add_argument("--title", help="版本说明标题（默认使用项目名和目标版本）")
    audiences.add_argument("--date", help="发布日期，格式 YYYY-MM-DD（默认今天）")
    audiences.add_argument(
        "--workspace",
        type=Path,
        help="草稿工作区（默认仓库内 .release-notes-studio/audience-variants/<目标版本>）",
    )
    audiences.add_argument(
        "--regenerate",
        action="store_true",
        help="根据当前 Git 版本重新生成未编辑的稿件，并保留各自人工编辑过的稿件",
    )
    audiences.add_argument(
        "--edit",
        action="store_true",
        help="依次使用 VISUAL 或 EDITOR 编辑用户版和开发者版 Markdown",
    )
    audiences.add_argument(
        "--preview",
        choices=("user", "developer", "both"),
        help="在终端预览已保存的用户版、开发者版或两者",
    )
    audiences.add_argument(
        "--export-dir",
        type=Path,
        help="将当前两份已保存稿件复制到指定目录",
    )
    audiences.set_defaults(handler=_run_audiences)

    publish = commands.add_parser(
        "publish",
        help="将确认后的 Markdown 发布为 GitHub Release",
        description="预览仓库、标签、标题和正文后，创建草稿或正式 GitHub Release。",
    )
    publish.add_argument("tag", metavar="本地标签", help="要发布到 GitHub 的本地 Git 标签")
    publish.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    publish.add_argument("--repository", help="GitHub 仓库 owner/name（默认从 origin 远端读取）")
    publish.add_argument("--title", required=True, help="已确认的 Release 标题")
    publish.add_argument("--body-file", type=Path, required=True, help="已确认的 Markdown 正文文件")
    publish.add_argument("--draft", dest="draft", action="store_true", help="仅创建草稿 Release（默认）")
    publish.add_argument("--publish", dest="draft", action="store_false", help="立即正式发布 Release")
    publish.add_argument("--yes", action="store_true", help="确认预览内容并跳过交互提示")
    publish.set_defaults(handler=_run_publish, draft=True)

    changelog = commands.add_parser(
        "changelog", help="预览或更新 CHANGELOG.md 中的版本条目",
        description="根据两个 Git 版本之间的内容生成 CHANGELOG 条目。",
    )
    changelog.add_argument("from_ref", metavar="起始版本", help="较早的 Git 标签、分支或提交")
    changelog.add_argument("to_ref", metavar="目标版本", help="较新的 Git 标签、分支或提交")
    changelog.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    changelog.add_argument("--version", help="CHANGELOG 条目版本号（默认使用目标版本）")
    changelog.add_argument("--date", default=date.today().isoformat(), help="发布日期，格式 YYYY-MM-DD（默认今天）")
    changelog.add_argument("--file", type=Path, default=Path("CHANGELOG.md"), help="CHANGELOG 文件路径（默认仓库根目录）")
    changelog.add_argument("--write", action="store_true", help="写入 CHANGELOG 文件（默认仅预览）")
    changelog.set_defaults(handler=_run_changelog)

    changelog_filter = commands.add_parser(
        "changelog-filter",
        help="按版本范围和内容分类筛选 CHANGELOG",
        description=(
            "按 CHANGELOG 当前版本排列顺序筛选版本，保留指定分类的 Markdown 内容；"
            "版本范围两端均包含。"
        ),
    )
    changelog_filter.add_argument(
        "--file", type=Path, default=Path("CHANGELOG.md"), help="输入 CHANGELOG 文件（默认 CHANGELOG.md）"
    )
    changelog_filter.add_argument("--from-version", help="起始版本（包含；省略时从文件顶部开始）")
    changelog_filter.add_argument("--to-version", help="结束版本（包含；省略时到文件底部结束）")
    changelog_filter.add_argument(
        "--section", action="append", help="保留的内容分类，可重复指定（Added、Changed、Fixed 等）"
    )
    changelog_filter.add_argument("-o", "--output", type=Path, help="将筛选结果导出为 Markdown（默认终端预览）")
    changelog_filter.set_defaults(handler=_run_changelog_filter)

    changelog_export = commands.add_parser(
        "changelog-export",
        help="将版本说明草稿转换为标准 CHANGELOG.md",
        description="读取一个或多个版本说明草稿，按版本日期整理新增、修复和变更条目。",
    )
    changelog_export.add_argument(
        "sources",
        nargs="+",
        type=Path,
        metavar="版本草稿",
        help="Markdown 或 JSON 版本草稿文件，可一次指定多个文件",
    )
    changelog_export.add_argument(
        "--title",
        default="更新日志",
        help="CHANGELOG 标题（默认：更新日志）",
    )
    changelog_export.add_argument(
        "-o",
        "--output",
        type=Path,
        help="将生成的 CHANGELOG.md 保存到指定路径（默认输出到终端预览）",
    )
    changelog_export.set_defaults(handler=_run_changelog_export)

    overview = commands.add_parser(
        "overview",
        aliases=["component-overview"],
        help="将多个组件的版本草稿合并为一份版本总览",
        description="读取现有 Markdown 或 JSON 草稿，填写组件名称、排序和总览信息后导出统一版本总览。",
        epilog=(
            f"示例：{prog} overview drafts/client.md drafts/server.md "
            '--component "客户端" --component "服务端" --order 1,0 '
            '--title "产品版本总览" --output overview.md'
        ),
    )
    overview.add_argument(
        "sources",
        nargs="+",
        type=Path,
        metavar="版本草稿",
        help="组件发布草稿路径（Markdown 或 JSON），可一次指定多个文件或目录",
    )
    component_names = overview.add_mutually_exclusive_group()
    component_names.add_argument(
        "--component",
        "--component-name",
        dest="components",
        action="append",
        metavar="组件名称",
        help="按草稿顺序填写一个组件名称；可重复指定，未填写时读取草稿中的名称",
    )
    component_names.add_argument(
        "--components",
        dest="components_csv",
        metavar="组件名称列表",
        help="用逗号分隔的一组组件名称，按草稿顺序覆盖名称（与 --component 二选一）",
    )
    overview.add_argument(
        "--title", default="版本总览", metavar="标题", help="总览标题（默认：版本总览）"
    )
    overview.add_argument(
        "--date",
        "--release-date",
        dest="release_date",
        metavar="发布日期",
        help="总览发布日期，格式 YYYY-MM-DD（默认今天）",
    )
    overview.add_argument("--summary", metavar="简短说明", help="总览顶部的简短说明")
    overview.add_argument(
        "--order",
        action="append",
        metavar="组件顺序",
        help="组件排列顺序；填写名称或从 0 开始的序号并用逗号分隔（可重复指定）",
    )
    overview.add_argument(
        "-o",
        "--output",
        type=Path,
        metavar="输出文件",
        help="将总览 Markdown 写入文件（默认输出到终端预览）",
    )
    overview.set_defaults(handler=_run_overview)

    web = commands.add_parser("web", aliases=["serve"], help="启动本地网页审阅、编辑和导出界面")
    web.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    web.add_argument("--host", default="localhost", help="监听地址（默认 localhost）")
    web.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    web.set_defaults(handler=_run_web)

    return parser


def _run_template_save(args: argparse.Namespace) -> int:
    try:
        category_order = ["新增功能", "修复", "性能优化", "维护", "其他变更"]
        if args.category_order is not None:
            category_order = [category.strip() for category in args.category_order.split(",")]
            if not category_order or any(not category for category in category_order):
                raise ValueError("分类顺序必须是以逗号分隔的非空分类名称")
        save_template(args.repo, args.name, args.title_format, category_order)
        print(f"已保存发布说明模板：{args.name}（仓库：{args.repo}）")
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_template_list(args: argparse.Namespace) -> int:
    try:
        templates = list_templates(args.repo)
        if not templates:
            print(f"此仓库尚未保存发布说明模板：{args.repo}")
            return 0
        print(f"仓库发布说明模板（{args.repo}）：")
        for template in templates:
            if isinstance(template, dict):
                name = template.get("name", "（未命名）")
                title_format = template.get("title_format", "")
                category_order = template.get("category_order", [])
                categories = "、".join(str(category) for category in category_order)
                print(f"- {name}：标题格式「{title_format}」；分类顺序：{categories}")
            else:
                print(f"- {template}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _render_terminal_file_change_summary(groups: Sequence[dict]) -> str:
    total = sum(int(group.get("count", 0) or 0) for group in groups)
    if not total:
        return "文件变更概览：无文件变更。\n"

    lines = ["文件变更概览"]
    for group in groups:
        category = str(group.get("category", "")).strip()
        changes = group.get("changes", [])
        if not category or not isinstance(changes, list) or not changes:
            continue

        lines.append(f"{category}（{len(changes)}）：")
        for change in changes:
            if not isinstance(change, dict):
                continue
            path = str(change.get("path", "")).strip()
            if not path:
                continue
            old_path = str(change.get("old_path") or "").strip()
            display_path = f"{old_path} → {path}" if old_path else path
            subject = str(change.get("subject", "")).strip()
            short_hash = str(change.get("short_hash") or "").strip()
            if not short_hash:
                source_hash = str(change.get("hash") or "").strip()
                short_hash = source_hash[:7]

            detail = display_path
            if subject:
                detail += f" — {subject}"
            if short_hash:
                detail += f"（{short_hash}）"
            lines.append(f"- {detail}")
    return "\n".join(lines) + "\n"


def _ref_recovery(repo: str | Path, command: str = "generate") -> str:
    lines: list[str] = []
    try:
        refs = list_refs(repo)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        try:
            refs = list_refs(repo, include_commits=False)
        except (OSError, ValueError, subprocess.CalledProcessError):
            lines.append(f"无法列出当前仓库的本地引用：{exc}")
            refs = []
            can_list_refs = False
        else:
            can_list_refs = True
    else:
        can_list_refs = True

    if can_list_refs and not refs:
        lines.append("当前仓库没有可用的本地标签、分支或提交。请先创建提交或获取仓库历史。")
    elif refs:
        tags = [ref for ref in refs if ref.get("kind") == "tag"]
        if not tags:
            lines.append("当前仓库没有本地标签；可选择下面列出的分支或提交引用。")
        lines.append("当前仓库可用引用：")
        kind_labels = {"tag": "标签", "branch": "分支", "commit": "提交"}
        for ref in refs[:12]:
            kind = str(ref.get("kind", "ref"))
            name = str(ref.get("name") or ref.get("ref") or "")
            canonical_ref = str(ref.get("ref") or name)
            lines.append(
                f"  - {kind_labels.get(kind, '引用')} {name}（{canonical_ref}）"
            )
        if len(refs) > 12:
            lines.append(f"  - 另有 {len(refs) - 12} 个引用未显示")

        distinct_commits = {
            str(ref.get("commit")) for ref in refs if ref.get("commit")
        }
        if len(distinct_commits) < 2:
            lines.append(
                f"当前只有 {len(distinct_commits)} 个不同提交，无法生成包含变更的范围；"
                "如需发布变更，请获取更早历史或建立较早的版本基线后重试。"
            )

    repository = shlex.quote(str(Path(repo).expanduser().resolve()))
    lines.append("命令模板（将 START_REF 和 TARGET_REF 替换为上方自行选择的引用；不会自动补值）：")
    lines.append(
        f"  release-notes-studio {command} START_REF TARGET_REF --repo {repository}"
    )
    return "\n".join(lines)


def _run_generate(args: argparse.Namespace) -> int:
    if not str(args.from_ref or "").strip() or not str(args.to_ref or "").strip():
        print("错误：请提供起始版本和目标版本两个 Git 引用。", file=sys.stderr)
        print(_ref_recovery(args.repo), file=sys.stderr)
        return 2

    try:
        rules = json.loads(args.rules.read_text(encoding="utf-8")) if args.rules else None
        if rules is not None and not isinstance(rules, (list, dict)):
            raise ValueError("分类规则 JSON 必须是包含 pattern 和 category 的对象数组或分类映射")
        range_commits = collect_commits(args.repo, args.from_ref, args.to_ref)
        endpoint_history = collect_commits(args.repo, "", args.to_ref)
        endpoint_hash = resolve_commit_hash(args.repo, args.to_ref)
        start_hash = resolve_commit_hash(args.repo, args.from_ref)
        parents_result = subprocess.run(
            ["git", "rev-list", "--parents", "--reverse", endpoint_hash],
            cwd=args.repo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        parent_map = {
            fields[0]: tuple(fields[1:])
            for line in parents_result.stdout.splitlines()
            if (fields := line.split())
        }
        for commit in range_commits:
            parents = parent_map.get(str(commit.get("hash", "")), ())
            commit["is_merge"] = len(parents) > 1
        _add_revert_metadata(
            range_commits,
            bodies={
                str(commit.get("hash", "")): str(commit.get("body", ""))
                for commit in range_commits
            },
            locally_resolvable_hashes=_locally_resolvable_revert_targets(
                args.repo, range_commits
            ),
            endpoint_history=endpoint_history,
            parent_map=parent_map,
        )
        all_commits = classify_commits(range_commits, rules=rules)
        path_scoped_commits = filter_commits_by_paths(all_commits, args.paths or ())
        breaking_commits = [
            commit for commit in path_scoped_commits if commit.get("breaking_change") is True
        ]
        selected_types = list(dict.fromkeys(args.types or ()))
        commits = path_scoped_commits
        if selected_types:
            commits = filter_commits_by_type(commits, selected_types)
        terminal_file_summary = _render_terminal_file_change_summary(
            file_change_summary(commits, selected_paths=args.paths)
        )
        title = args.title or f"{args.to_ref} 发布说明"
        if not path_scoped_commits:
            if args.paths:
                empty_scope_message = "指定目录范围内没有提交。"
            elif start_hash == endpoint_hash:
                empty_scope_message = "起始版本和目标版本指向同一提交，因此此版本范围内没有提交。"
            else:
                empty_scope_message = (
                    "此版本范围内没有提交。请确认起始版本早于目标版本且两者处于同一可达历史；"
                    "浅克隆可能缺少较早历史，可获取完整历史后重试。"
                )
            if args.paths:
                empty_scope_message += "请调整目录或版本范围后重试。"
            markdown = f"# {title}\n\n{empty_scope_message}\n"
        elif selected_types and not commits:
            markdown = f"# {title}\n\n所选类型没有匹配的提交。\n"
        else:
            markdown = render_changes_markdown(
                title,
                commits,
                include_other=not args.exclude_other,
                endpoint_history=endpoint_history,
                group_by_component=getattr(args, "group_by_component", False),
                selected_paths=args.paths,
            )
            review_reverts = [
                commit
                for commit in commits
                if isinstance(commit.get("revert"), dict)
                and commit["revert"].get("status") == "target_out_of_range"
                and (not args.exclude_other or commit.get("category") != "其他变更")
            ]
            if review_reverts:
                review_lines = ["## 撤销提交待人工审阅", ""]
                for commit in review_reverts:
                    subject = str(commit.get("subject", "")).strip() or "（无提交说明）"
                    source_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
                    short_hash = str(commit.get("short_hash") or source_hash[:7]).strip()
                    commit_url = str(commit.get("commit_url") or "").strip()
                    source_reference = (
                        f"[{short_hash}]({commit_url})"
                        if short_hash and commit_url
                        else f"`{short_hash}`"
                    )
                    revert = commit["revert"]
                    target_hash = str(revert.get("target_hash") or "").strip()
                    review_lines.append(
                        f"- {subject}（提交：{source_reference}）撤回了较早变更，引用的原始提交 `"
                        f"{target_hash}` 不在本次发布范围内；请人工审阅这次撤回及其影响。"
                    )
                markdown = markdown.rstrip() + "\n\n" + "\n".join(review_lines) + "\n"

        preamble: list[str] = []
        preamble.append(
            f"原始 Git 提交范围：{args.from_ref}..{args.to_ref}（不含起点，含终点）"
        )
        if args.paths:
            preamble.append(
                f"目录范围：{'、'.join(args.paths)}（提交级筛选，触及任一目录即纳入）"
            )
        else:
            preamble.append("目录范围：整个仓库")
        preamble.append(
            "标准 git revert 仅在撤销提交和被撤销提交都位于本次 Git 范围、正文明确包含完整 40 或 64 位提交哈希，"
            "且两者构成普通提交的一对时确认对应关系；范围外目标、合并提交、链式撤销或无法确认的情况保留原文并标记为人工审阅。"
        )
        preamble.append(
            "实际生成命令：`release-notes-studio generate START_REF TARGET_REF --repo PATH`（请将占位符替换为实际引用和仓库路径）"
        )
        preamble.append("")
        if selected_types:
            selected_categories = "、".join(
                COMMIT_TYPE_CATEGORIES[commit_type] for commit_type in selected_types
            )
            preamble.extend((f"筛选类型：{selected_categories}", ""))
        upgrade_summary = ["## 升级注意事项", ""]
        terminal_upgrade_summary: list[str] = []
        if breaking_commits:
            for commit in breaking_commits:
                subject = str(commit.get("subject", "")).strip() or "（无提交说明）"
                short_hash = str(commit.get("short_hash") or "").strip()
                if not short_hash:
                    source_hash = str(commit.get("hash") or commit.get("source_hash") or "").strip()
                    short_hash = source_hash[:7]
                suffix = f" (`{short_hash}`)" if short_hash else ""
                upgrade_summary.append(f"- {subject}{suffix}")
                author = str(commit.get("author") or "").strip() or "未知"
                upgrade_summary.append(f"  作者：{author}")
                terminal_upgrade_summary.append(f"- {subject}{suffix}")
                terminal_upgrade_summary.append(f"  作者：{author}")
                commit_url = str(commit.get("commit_url") or "").strip()
                source_reference = (
                    f"[{commit_url}]({commit_url})" if commit_url else "无可用来源 URL"
                )
                upgrade_summary.append(f"  来源 URL：{source_reference}")
                terminal_upgrade_summary.append(
                    f"  来源 URL：{commit_url or '无可用来源 URL'}"
                )
                upgrade_summary.append("  原始 BREAKING CHANGE 提示：")
                terminal_upgrade_summary.append("  原始 BREAKING CHANGE 提示：")
                body = str(commit.get("body", "")).strip()
                if body:
                    prompt_lines = [f"  {line}" if line else "  " for line in body.splitlines()]
                    upgrade_summary.extend(prompt_lines)
                    terminal_upgrade_summary.extend(prompt_lines)
                elif "!" in subject.split(":", 1)[0]:
                    prompt_line = f"  提交主题使用 `!` 标记：{subject}"
                    upgrade_summary.append(prompt_line)
                    terminal_upgrade_summary.append(prompt_line)
                else:
                    upgrade_summary.append("  未提供正文提示。")
                    terminal_upgrade_summary.append("  未提供正文提示。")
        else:
            upgrade_summary.append("暂无特殊升级注意事项。")
            upgrade_summary.append("未发现 BREAKING CHANGE 标记。")
            terminal_upgrade_summary.append("未发现 BREAKING CHANGE 标记。")
        preamble.extend(upgrade_summary)
        title_line = f"# {title}\n\n"
        preamble_markdown = "\n".join(preamble).rstrip() + "\n\n"
        markdown = markdown.replace(
            title_line,
            f"{title_line}{preamble_markdown}",
            1,
        )
        if args.output:
            if args.output.exists() and args.output.is_dir():
                raise ValueError(
                    f"输出目标“{args.output}”是目录，请改为具体的 Markdown 文件路径后重试。"
                )
            try:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(markdown, encoding="utf-8")
            except OSError:
                raise ValueError(
                    f"无法写入输出文件“{args.output}”。请检查目标路径、父目录权限，"
                    "并确认输出目标是文件而不是目录后重试。"
                ) from None
            count_summary = (
                f"读取 {len(all_commits)} 条提交（原始 Git 提交范围）；"
                f"目录筛选后 {len(path_scoped_commits)} 条"
            )
            if selected_types:
                count_summary += f"；类型筛选后 {len(commits)} 条用于变更内容"
            if not path_scoped_commits:
                count_summary += f"；{empty_scope_message}"
            elif selected_types and not commits:
                count_summary += "；所选类型没有匹配的提交。"
            print(f"发布标题：{title}")
            print("升级注意事项：")
            print("\n".join(terminal_upgrade_summary))
            print(f"发布说明已导出：{args.output}（{count_summary}）")
            sys.stdout.write(terminal_file_summary)
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        message = str(exc)
        if message.startswith("无法在仓库中解析版本“"):
            message += "\n" + _ref_recovery(args.repo)
        print(f"错误：{message}", file=sys.stderr)
        return 2


def _run_commit_summary(args: argparse.Namespace) -> int:
    try:
        rules = json.loads(args.rules.read_text(encoding="utf-8")) if args.rules else None
        if rules is not None and not isinstance(rules, (list, dict)):
            raise ValueError("分类规则 JSON 必须是包含 pattern 和 category 的对象数组或分类映射")
        commits = classify_commits(
            collect_commits(args.repo, args.from_ref, args.to_ref), rules=rules
        )
        if not commits:
            print("此版本范围内没有提交。")
            return 0
        sys.stdout.write(
            render_commit_summary(
                commits,
                group_by_component=getattr(args, "group_by_component", False),
            )
        )
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_multi_format(args: argparse.Namespace) -> int:
    try:
        rules = json.loads(args.rules.read_text(encoding="utf-8")) if args.rules else None
        if rules is not None and not isinstance(rules, (list, dict)):
            raise ValueError("分类规则 JSON 必须是包含 pattern 和 category 的对象数组或分类映射")

        markdown_output = args.markdown_output.expanduser()
        commits = classify_commits(
            collect_commits(args.repo, args.from_ref, args.to_ref), rules=rules
        )
        terminal_file_summary = _render_terminal_file_change_summary(
            file_change_summary(commits)
        )
        group_by_component = getattr(args, "group_by_component", False)
        summary = render_commit_summary(
            commits,
            link_sources=True,
            group_by_component=group_by_component,
        )
        markdown = render_changes_markdown(
            f"{args.to_ref} 发布说明",
            commits,
            group_by_component=group_by_component,
        )

        markdown_output.parent.mkdir(parents=True, exist_ok=True)
        markdown_output.write_text(markdown, encoding="utf-8")
        sys.stdout.write(summary)
        if summary and not summary.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.write(terminal_file_summary)
        print(f"发布说明已导出：{markdown_output}", file=sys.stderr)
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_contributor_summary(args: argparse.Namespace) -> int:
    try:
        markdown_output = args.markdown_output.expanduser()
        contributors = summarize_range_contributors(
            collect_commits(args.repo, args.from_ref, args.to_ref)
        )
        terminal_summary = render_terminal_summary(contributors, args.from_ref, args.to_ref)
        markdown = render_markdown_summary(contributors, args.from_ref, args.to_ref)

        sys.stdout.write(terminal_summary)
        markdown_output.parent.mkdir(parents=True, exist_ok=True)
        markdown_output.write_text(markdown, encoding="utf-8")
        print(f"贡献者摘要已导出：{markdown_output}", file=sys.stderr)
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_draft_range(args: argparse.Namespace) -> int:
    from .commit_range_draft import apply_edits, read_draft, render_markdown

    try:
        if args.preview and args.preview_unmatched:
            raise ValueError("--preview 与 --preview-unmatched 不能同时使用。")
        if args.preview:
            if args.draft_file is not None:
                raise ValueError("--preview 不能与 --draft-file 一起使用。")
            if any((args.title, args.rules, args.entry, args.category, args.hide, args.merge_duplicates, args.output)):
                raise ValueError("只读范围预览不能与草稿生成或编辑选项一起使用。")

            from_hash = resolve_commit_hash(args.repo, args.from_ref)
            to_hash = resolve_commit_hash(args.repo, args.to_ref)
            commits = collect_commits(args.repo, args.from_ref, args.to_ref)
            parents_result = subprocess.run(
                ["git", "rev-list", "--parents", "--reverse", f"{from_hash}..{to_hash}"],
                cwd=args.repo,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            merge_hashes = {
                fields[0]
                for line in parents_result.stdout.splitlines()
                if len(fields := line.split()) > 2
            }
            preview = {
                "from_ref": args.from_ref,
                "from_hash": from_hash,
                "to_ref": args.to_ref,
                "to_hash": to_hash,
                "commits": [
                    {
                        "hash": commit["hash"],
                        "short_hash": commit["short_hash"],
                        "subject": commit["subject"],
                        "body": commit["body"],
                        "is_merge": commit["hash"] in merge_hashes,
                    }
                    for commit in commits
                ],
            }
            print(json.dumps(preview, ensure_ascii=False, indent=2))
            return 0

        if args.preview_unmatched:
            if args.draft_file is None:
                raise ValueError("使用 --preview-unmatched 时必须提供 --draft-file。")
            if any((args.title, args.rules, args.entry, args.category, args.hide, args.merge_duplicates, args.output)):
                raise ValueError("只读未匹配提交预览不能与草稿生成或编辑选项一起使用。")
            draft_markdown = args.draft_file.read_text(encoding="utf-8")
            unmatched_commits = read_unmatched_commits(
                args.repo,
                args.from_ref,
                args.to_ref,
                draft_markdown,
            )
            print(json.dumps({"unmatched_commits": unmatched_commits}, ensure_ascii=False, indent=2))
            return 0
        if args.draft_file is not None:
            raise ValueError("--draft-file 只能与 --preview-unmatched 一起使用。")

        rules = json.loads(args.rules.read_text(encoding="utf-8")) if args.rules else None
        if rules is not None and not isinstance(rules, (list, dict)):
            raise ValueError("分类规则 JSON 必须是包含 pattern 和 category 的对象数组或分类映射")

        edits_by_hash: dict[str, dict[str, object]] = {}

        def add_edit(argument: str, field: str) -> None:
            commit_hash, separator, value = argument.partition("=")
            commit_hash = commit_hash.strip()
            value = value.strip()
            if not separator or not commit_hash or not value:
                raise ValueError(f"{field} 参数格式应为 HASH=值，且两侧不能为空：{argument}")
            edits_by_hash.setdefault(commit_hash, {})[field] = value

        for entry in args.entry:
            add_edit(entry, "title")
        for category in args.category:
            add_edit(category, "category")
        for commit_hash in args.hide:
            commit_hash = commit_hash.strip()
            if not commit_hash:
                raise ValueError("隐藏条目的提交哈希不能为空")
            edits_by_hash.setdefault(commit_hash, {})["hidden"] = True

        draft = read_draft(
            args.repo,
            args.from_ref,
            args.to_ref,
            title=args.title,
            rules=rules,
        )
        original_entries = draft["entries"]
        edited_entries = [
            {**entry, **edits_by_hash.get(str(entry["hash"]), {})}
            for entry in original_entries
        ]
        known_hashes = {str(entry["hash"]) for entry in original_entries}
        edited_entries.extend(
            {"hash": commit_hash, **fields}
            for commit_hash, fields in edits_by_hash.items()
            if commit_hash not in known_hashes
        )
        draft["entries"] = apply_edits(original_entries, edited_entries)
        if not draft["entries"]:
            print(
                f"提示：Git 提交范围“{args.from_ref}..{args.to_ref}”内没有提交，未生成草稿。",
                file=sys.stderr,
            )
            return 0
        markdown = render_markdown(
            draft["title"],
            draft["entries"],
            merge_duplicates=args.merge_duplicates,
            contributors=draft["contributors"],
        )
        if args.output:
            try:
                args.output.parent.mkdir(parents=True, exist_ok=True)
            except (OSError, ValueError) as exc:
                raise ValueError(
                    f"无法创建草稿输出目录以写入输出文件“{args.output}”：{exc}"
                ) from None
            try:
                with args.output.open("x", encoding="utf-8") as output:
                    output.write(markdown)
            except FileExistsError:
                raise ValueError(f"草稿文件已存在，未覆盖原内容：{args.output}") from None
            except (OSError, ValueError) as exc:
                raise ValueError(f"无法写入草稿输出文件“{args.output}”：{exc}") from None
            print(f"发布说明草稿已导出：{args.output}（读取 {len(draft['entries'])} 条提交）")
        else:
            sys.stdout.write(markdown)
        return 0
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace")
        detail = detail.strip() if detail else ""
        message = f"无法读取 Git 仓库提交记录：{detail}" if detail else "无法读取 Git 仓库提交记录"
        print(f"错误：{message}", file=sys.stderr)
        return 2
    except (OSError, TypeError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _format_compare_preview(comparison: dict[str, object]) -> str:
    commits = comparison.get("commits", [])
    files = comparison.get("files", [])
    authors = comparison.get("authors", [])
    lines = [
        f"比较范围：{comparison.get('from_ref')} → {comparison.get('to_ref')}",
        f"提交：{comparison.get('commit_count', len(commits))} 条；变更文件：{comparison.get('changed_file_count', len(files))} 个；作者：{comparison.get('author_count', len(authors))} 位",
        "",
        "提交列表：",
    ]
    if commits:
        for commit in commits:
            short_hash = str(commit.get("short_hash") or str(commit.get("hash", ""))[:7])
            lines.append(f"- {commit.get('subject', '')}（{short_hash}；作者：{commit.get('author') or '未知'}；{commit.get('date') or '时间未知'}）")
    else:
        lines.append("- 此范围内没有提交。")

    lines.extend(("", "变更文件："))
    if files:
        for entry in files:
            path = str(entry.get("path", ""))
            old_path = entry.get("old_path")
            if old_path:
                path = f"{old_path} → {path}"
            lines.append(f"- [{entry.get('status', '?')}] {path}")
    else:
        lines.append("- 此范围内没有变更文件。")

    lines.extend(("", "作者："))
    if authors:
        for author in authors:
            lines.append(f"- {author.get('author', '未知')}（{author.get('commit_count', 0)} 条提交）")
    else:
        lines.append("- 无")
    return "\n".join(lines) + "\n"


def _run_compare(args: argparse.Namespace) -> int:
    try:
        if args.draft_output and not args.draft:
            raise ValueError("指定草稿输出文件时，请同时使用 --draft")
        rules = json.loads(args.rules.read_text(encoding="utf-8")) if args.rules else None
        if rules is not None and not isinstance(rules, (list, dict)):
            raise ValueError("分类规则 JSON 必须是包含 pattern 和 category 的对象数组或分类映射")

        comparison = compare_refs(args.repo, args.from_ref, args.to_ref, rules=rules)
        draft_markdown = None
        draft = None
        if args.draft:
            if not comparison["commits"]:
                raise ValueError("当前 Git 版本范围内没有变更提交，无法生成版本说明草稿。")
            body = args.body_file.read_text(encoding="utf-8") if args.body_file else None
            draft = generate_release_draft(
                args.repo,
                args.from_ref,
                args.to_ref,
                project_name=args.project,
                title=args.title,
                release_date=args.date,
                summary=args.summary,
                body=body,
                selected_commits=comparison["commits"],
            )
            draft_markdown = render_release_markdown(draft).rstrip() + "\n"
            if args.draft_output:
                args.draft_output.parent.mkdir(parents=True, exist_ok=True)
                args.draft_output.write_text(draft_markdown, encoding="utf-8")

        if args.json:
            result = dict(comparison)
            if draft is not None:
                result["draft"] = draft
                if args.draft_output:
                    result["draft_output"] = str(args.draft_output)
            json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
            sys.stdout.write("\n")
        elif args.draft and not args.draft_output:
            sys.stdout.write(draft_markdown or "")
        else:
            sys.stdout.write(_format_compare_preview(comparison))
            if args.draft_output:
                print(f"\n版本说明草稿已生成：{args.draft_output}")
        return 0
    except (OSError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        message = str(exc)
        if message.startswith("无法在仓库中解析版本“"):
            message += "\n" + _ref_recovery(args.repo, "compare")
        print(f"错误：{message}", file=sys.stderr)
        return 2


def _run_smoke(args: argparse.Namespace) -> int:
    """使用独立的真实仓库验证安装后的命令，不修改用户提交或标签。"""
    try:
        directory = args.repo.expanduser().resolve()
        with tempfile.TemporaryDirectory(prefix=".release-notes-smoke-", dir=directory) as name:
            repo = Path(name)

            def git(*arguments: str) -> None:
                subprocess.run(
                    ["git", *arguments], cwd=repo, check=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )

            git("init", "-q")
            git("config", "user.name", "冒烟验证")
            git("config", "user.email", "smoke@example.invalid")
            git("config", "commit.gpgsign", "false")

            def commit(message: str, path: str, content: str) -> None:
                file_path = repo / path
                file_path.parent.mkdir(parents=True, exist_ok=True)
                file_path.write_text(content + "\n", encoding="utf-8")
                git("add", "--", path)
                git("commit", "-q", "-m", message)

            commit("初始化示例仓库", "README.md", "示例项目")
            git("tag", "v1.0.0")
            commit("feat: 新增提交筛选", "src/filter.py", "def filter_commits(): pass")
            commit("fix: 支持含空格的路径", "docs/发布说明 草稿.md", "修复路径导出")
            commit("docs: 完善使用说明", "docs/README.md", "命令行使用示例")
            git("tag", "v1.1.0")
            commit("feat: 后续版本内容", "src/next.py", "def next_release(): pass")
            output = repo / "发布说明.md"
            subprocess.run(
                [sys.executable, "-m", "release_notes_studio", "generate", "v1.0.0", "v1.1.0",
                 "--repo", str(repo), "-o", str(output)],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            markdown = output.read_text(encoding="utf-8")
            expected = (
                "# v1.1.0 发布说明", "## 新增功能\n\n- feat: 新增提交筛选",
                "## 修复\n\n- fix: 支持含空格的路径", "## 维护\n\n- docs: 完善使用说明",
                "文件：`docs/发布说明 草稿.md`",
            )
            if not all(text in markdown for text in expected):
                raise ValueError("冒烟验证失败：导出的 Markdown 缺少预期分类或提交")
            if "初始化示例仓库" in markdown or "后续版本内容" in markdown:
                raise ValueError("冒烟验证失败：导出了版本范围以外的提交")
        print("冒烟验证通过：已验证真实 Git 标签范围、新增功能、修复、维护及 Markdown 文件导出；临时仓库已清理。")
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        print(f"错误：{detail}", file=sys.stderr)
        return 2


def _load_demo_fixture() -> tuple[str, str, str, list[dict[str, object]]]:
    """读取首次发布演示使用的提交历史资源。"""
    try:
        fixture_resource = resources.files("release_notes_studio.first_release").joinpath(
            "history.json"
        )
        fixture_text = fixture_resource.read_text(encoding="utf-8")
    except ModuleNotFoundError:
        fixture_path = Path(__file__).resolve().parents[1] / "examples" / "first_release" / "history.json"
        fixture_text = fixture_path.read_text(encoding="utf-8")

    fixture = json.loads(fixture_text)
    if not isinstance(fixture, dict):
        raise ValueError("演示数据顶层必须是 JSON 对象")

    title = fixture.get("title")
    from_ref = fixture.get("from_ref")
    to_ref = fixture.get("to_ref")
    commits_value = fixture.get("commits")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("演示数据缺少非空标题")
    if not isinstance(from_ref, str) or not from_ref.strip():
        raise ValueError("演示数据缺少非空起始版本")
    if not isinstance(to_ref, str) or not to_ref.strip():
        raise ValueError("演示数据缺少非空目标版本")
    if not isinstance(commits_value, list) or not commits_value:
        raise ValueError("演示数据中的提交列表必须是非空数组")

    commits: list[dict[str, object]] = []
    for index, value in enumerate(commits_value, start=1):
        if not isinstance(value, dict):
            raise ValueError(f"演示数据中的第 {index} 条提交必须是对象")
        subject = value.get("subject")
        path = value.get("path")
        content = value.get("content")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError(f"演示数据中的第 {index} 条提交缺少非空主题")
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"演示数据中的第 {index} 条提交缺少非空文件路径")
        relative_path = Path(path)
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError(f"演示数据中的第 {index} 条提交文件路径必须位于仓库内")
        if not isinstance(content, str):
            raise ValueError(f"演示数据中的第 {index} 条提交缺少文本内容")
        tag = value.get("tag")
        if tag is not None and (not isinstance(tag, str) or not tag.strip()):
            raise ValueError(f"演示数据中的第 {index} 条提交标签必须是非空字符串")
        commits.append(value)

    from_indices = [index for index, commit in enumerate(commits) if commit.get("tag") == from_ref]
    to_indices = [index for index, commit in enumerate(commits) if commit.get("tag") == to_ref]
    if len(from_indices) != 1 or len(to_indices) != 1 or from_indices[0] >= to_indices[0]:
        raise ValueError("演示数据必须按顺序包含唯一的起始和目标版本标签")
    if to_indices[0] == len(commits) - 1:
        raise ValueError("演示数据必须包含目标版本之后的提交")
    return title, from_ref, to_ref, commits


def _demo_git_environment() -> dict[str, str]:
    """为演示仓库清除外部 Git 配置和仓库定位变量。"""
    environment = os.environ.copy()
    for key in tuple(environment):
        if key.startswith("GIT_CONFIG_"):
            environment.pop(key, None)
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
    ):
        environment.pop(key, None)
    environment.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return environment


def _demo_cli_command() -> list[str]:
    executable = Path(sys.argv[0])
    if executable.stem in {"release-notes", "release-notes-studio"}:
        return [str(executable.resolve())]
    installed_entry = shutil.which("release-notes-studio")
    if installed_entry:
        return [installed_entry]
    return [sys.executable, "-m", "release_notes_studio"]


def _run_demo(args: argparse.Namespace) -> int:
    """创建并保留首次发布演示仓库，然后预览并导出 Markdown。"""
    try:
        title, from_ref, to_ref, commits = _load_demo_fixture()
        demo_directory = Path(tempfile.mkdtemp(prefix="release-notes-demo-")).resolve()
        repository = demo_directory / "repository"
        repository.mkdir()
        hooks_directory = repository / ".hooks"
        hooks_directory.mkdir()
        git_environment = _demo_git_environment()

        def git(*arguments: str) -> None:
            subprocess.run(
                ["git", *arguments],
                cwd=repository,
                env=git_environment,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

        git("init", "--quiet", "--template=")
        git("config", "--local", "user.name", "Release Notes Studio 演示")
        git("config", "--local", "user.email", "release-notes-demo@example.invalid")
        git("config", "--local", "commit.gpgSign", "false")
        git("config", "--local", "tag.gpgSign", "false")
        git("config", "--local", "core.hooksPath", str(hooks_directory))

        for commit in commits:
            path = str(commit["path"])
            destination = repository / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(str(commit["content"]), encoding="utf-8")
            git("add", "--", path)
            git("commit", "--quiet", "-m", str(commit["subject"]))
            tag = commit.get("tag")
            if tag:
                git("tag", str(tag))

        cli_command = _demo_cli_command()
        preview_result = subprocess.run(
            [
                *cli_command,
                "draft-range",
                from_ref,
                to_ref,
                "--repo",
                str(repository),
                "--preview",
            ],
            env=git_environment,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if preview_result.returncode:
            detail = preview_result.stderr.strip() or preview_result.stdout.strip()
            if not detail:
                detail = f"范围预览命令退出码为 {preview_result.returncode}"
            raise ValueError(f"演示预览失败：{detail}")
        preview = json.loads(preview_result.stdout)
        preview_commits = preview.get("commits") if isinstance(preview, dict) else None
        if not isinstance(preview_commits, list):
            raise ValueError("演示预览失败：正式 CLI 未返回提交列表")

        print(f"正式入口：{cli_command[0]}")
        print(f"版本范围：{from_ref}..{to_ref}")
        print(f"范围内提交预览（{len(preview_commits)} 条）：")
        for commit in preview_commits:
            if not isinstance(commit, dict):
                raise ValueError("演示预览失败：提交数据格式无效")
            print(f"- {commit.get('subject', '')}（{commit.get('short_hash', '')}）")

        output = demo_directory / f"发布说明-{to_ref}.md"
        generation = subprocess.run(
            [
                *cli_command,
                "generate",
                from_ref,
                to_ref,
                "--repo",
                str(repository),
                "--title",
                title,
                "-o",
                str(output),
            ],
            env=git_environment,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if generation.returncode:
            detail = generation.stderr.strip() or generation.stdout.strip()
            if not detail:
                detail = f"生成命令退出码为 {generation.returncode}"
            raise ValueError(f"演示生成失败：{detail}")
        if not output.is_file():
            raise ValueError("演示生成失败：未找到 Markdown 文件")
        print("发布说明预览：")
        print(output.read_text(encoding="utf-8").rstrip())

        print(f"演示目录：{demo_directory}")
        print(f"示例仓库：{repository}")
        print(f"Markdown 文件：{output}")
        print("演示目录已保留，便于查看示例仓库和生成的 Markdown。")
        print("下一步：在真实仓库中将版本引用和仓库路径替换为实际值后运行：")
        print(
            "release-notes-studio generate START_REF TARGET_REF "
            "--repo /path/to/your/repository --output RELEASE.md"
        )
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        print(f"错误：{detail}", file=sys.stderr)
        return 2


def _run_upgrade(args: argparse.Namespace) -> int:
    try:
        editor_command: list[str] = []
        if args.edit and not args.output:
            raise ValueError("使用 --edit 时请同时指定 --output 文件路径")
        if args.edit:
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
            if not editor:
                raise ValueError("请设置 VISUAL 或 EDITOR 环境变量以选择 Markdown 编辑器")
            editor_command = shlex.split(editor)
            if not editor_command:
                raise ValueError("VISUAL 或 EDITOR 未指定有效的编辑器命令")
        guide = generate_upgrade_guide(args.repo, args.from_ref, args.to_ref, project_name=args.project)
        markdown = render_markdown(guide).rstrip() + "\n"
        if args.output:
            args.output.write_text(markdown, encoding="utf-8")
            if args.edit:
                subprocess.run([*editor_command, str(args.output)], check=True)
            print(f"升级指南已导出：{args.output}")
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_changelog(args: argparse.Namespace) -> int:
    try:
        guide = generate_upgrade_guide(args.repo, args.from_ref, args.to_ref)
        lines = []
        for heading, entries in guide["sections"].items():
            lines.extend((f"## {heading}", ""))
            lines.extend(f"- {entry}" for entry in entries)
            lines.append("")
        body = "\n".join(lines).rstrip() + "\n"

        path = args.file if args.file.is_absolute() else args.repo / args.file
        current = read_changelog(path)
        version = args.version or args.to_ref.removeprefix("refs/tags/").removeprefix("refs/heads/")
        preview = update_changelog(current, version, args.date, body)
        if args.write:
            write_changelog(path, preview)
            print(f"CHANGELOG 已更新：{path}")
        else:
            sys.stdout.write(preview)
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_changelog_export(args: argparse.Namespace) -> int:
    try:
        markdown = convert_drafts(args.sources, title=args.title).rstrip() + "\n"
        if args.output:
            output = write_export_changelog(args.output, markdown)
            print(f"CHANGELOG 已导出：{output}")
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, TypeError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_changelog_filter(args: argparse.Namespace) -> int:
    try:
        markdown = filter_changelog(
            read_changelog(args.file),
            from_version=args.from_version,
            to_version=args.to_version,
            sections=args.section,
        )
        if not markdown:
            print("提示：没有匹配的版本或分类内容，未生成或覆盖导出文件。", file=sys.stderr)
            return 0
        if args.output:
            write_changelog(args.output, markdown)
            print(f"筛选后的 CHANGELOG 已导出：{args.output}")
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _split_overview_values(values: Sequence[str] | None) -> list[str]:
    """拆开可重复的逗号分隔 CLI 值，并忽略空白项。"""

    result: list[str] = []
    for value in values or ():
        result.extend(item.strip() for item in str(value).split(",") if item.strip())
    return result


def _parse_overview_order(values: Sequence[str] | None) -> list[str | int]:
    """将排序参数中的纯数字转换为组件的零基索引。"""

    parsed: list[str | int] = []
    for value in _split_overview_values(values):
        parsed.append(int(value) if value.isdecimal() else value)
    return parsed


def _run_overview(args: argparse.Namespace) -> int:
    try:
        components = _split_overview_values(
            args.components
            if args.components is not None
            else ([args.components_csv] if args.components_csv else None)
        )
        # 目录参数会展开成多份草稿，先按 API 的规则计算实际条目数再校验名称数量。
        source_drafts = load_component_drafts(args.sources)
        source_count = len(source_drafts)
        if not source_count:
            raise ValueError("至少需要选择一份组件发布草稿")
        if len(components) > source_count:
            raise ValueError(
                f"组件名称数量（{len(components)}）不能多于草稿数量（{source_count}）"
            )
        output_path = args.output.expanduser().resolve() if args.output else None
        if output_path:
            source_paths = [
                Path(str(draft["source"])).expanduser().resolve()
                for draft in source_drafts
                if draft.get("source")
            ]
            aliases_source = output_path in source_paths or any(
                path.exists() and output_path.exists() and os.path.samefile(output_path, path)
                for path in source_paths
            )
            if aliases_source:
                raise ValueError("总览输出文件不能覆盖来源草稿")

        order = _parse_overview_order(args.order)
        overview = build_overview(
            args.sources,
            components=components or None,
            title=args.title,
            release_date=args.release_date,
            summary=args.summary,
            order=order or None,
        )
        markdown = render_overview_markdown(overview).rstrip() + "\n"
        if output_path:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(markdown, encoding="utf-8")
            print(f"版本总览已导出：{output_path}（包含 {len(overview['components'])} 个组件）")
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_audiences(args: argparse.Namespace) -> int:
    try:
        repo = args.repo.expanduser().resolve()
        target = args.to_ref.removeprefix("refs/tags/").removeprefix("refs/heads/")
        safe_target = re.sub(r"[^\w.-]+", "-", target, flags=re.UNICODE).strip(".-_") or "版本说明"
        workspace = args.workspace.expanduser() if args.workspace else (
            repo / ".release-notes-studio" / "audience-variants" / safe_target
        )
        workspace = workspace.resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        state_path = workspace / "draft.json"
        markdown_paths = {
            "user": workspace / "user.md",
            "developer": workspace / "developer.md",
        }

        if args.edit:
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
            if not editor:
                raise ValueError("请设置 VISUAL 或 EDITOR 环境变量以选择 Markdown 编辑器")
            editor_command = shlex.split(editor)
            if not editor_command:
                raise ValueError("VISUAL 或 EDITOR 未指定有效的编辑器命令")
        else:
            editor_command = []

        state: dict[str, object] = {}
        if state_path.exists():
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError(f"草稿状态格式无效：{state_path}")
            state = loaded

        raw_commits = classify_commits(collect_commits(repo, args.from_ref, args.to_ref))
        saved_commits = state.get("commits")
        saved_commits_by_identity: dict[str, dict[str, object]] = {}
        if isinstance(saved_commits, list):
            for saved_commit in saved_commits:
                if not isinstance(saved_commit, dict):
                    continue
                for identity in (saved_commit.get("hash"), saved_commit.get("source_hash")):
                    normalized_identity = str(identity or "").strip().casefold()
                    if normalized_identity:
                        saved_commits_by_identity.setdefault(normalized_identity, saved_commit)

        # 受众稿生成不需要提交作者及邮箱；保留再次生成所需的来源和编辑字段。
        commits = []
        commit_fields = (
            "hash",
            "source_hash",
            "short_hash",
            "date",
            "subject",
            "body",
            "files",
            "module",
            "category",
            "breaking_change",
            "migration_steps",
            "user_included",
            "references",
        )
        editorial_fields = ("source_hash", "breaking_change", "migration_steps", "user_included", "references")
        for raw_commit in raw_commits:
            commit = {key: raw_commit[key] for key in commit_fields if key in raw_commit}
            identities = (commit.get("hash"), commit.get("source_hash"))
            saved_commit = next(
                (
                    saved_commits_by_identity.get(str(identity or "").strip().casefold())
                    for identity in identities
                    if str(identity or "").strip().casefold() in saved_commits_by_identity
                ),
                None,
            )
            if saved_commit is not None:
                # Breaking markers discovered from the current Git message must
                # survive regeneration.  A previously checked editorial flag
                # may add a breaking change, while a saved false value must not
                # hide a marker that is present in the raw commit.
                commit["breaking_change"] = (
                    commit.get("breaking_change") is True
                    or saved_commit.get("breaking_change") is True
                )
                for field in editorial_fields:
                    if field == "breaking_change":
                        continue
                    if field in saved_commit:
                        commit[field] = saved_commit[field]
            commits.append(commit)
        project = args.project or str(state.get("project") or repo.name)
        release_date = args.date or str(state.get("release_date") or date.today().isoformat())
        title = args.title or str(state.get("title") or f"{project} {target} 发布说明")
        generated = generate_variants(title, commits, release_date=release_date)

        saved_markdowns = state.get("markdowns")
        if not isinstance(saved_markdowns, dict):
            saved_markdowns = {}
        previous_markdowns: dict[str, str] = {}
        for audience, path in markdown_paths.items():
            if path.exists():
                previous_markdowns[audience] = path.read_text(encoding="utf-8")
            else:
                value = saved_markdowns.get(audience)
                if isinstance(value, str):
                    previous_markdowns[audience] = value

        old_generated = state.get("generated_markdowns")
        if not isinstance(old_generated, dict):
            old_generated = {}
        if args.regenerate:
            markdowns = merge_variant_edits(generated, previous_markdowns, old_generated)
            generated_markdowns = generated
        elif state_path.exists():
            markdowns = {
                audience: previous_markdowns.get(audience, generated[audience])
                for audience in ("user", "developer")
            }
            generated_markdowns = {
                audience: old_generated.get(audience, generated[audience])
                if isinstance(old_generated.get(audience, generated[audience]), str)
                else generated[audience]
                for audience in ("user", "developer")
            }
        else:
            markdowns = generated
            generated_markdowns = generated

        for audience, path in markdown_paths.items():
            path.write_text(markdowns[audience], encoding="utf-8")
        state = {
            "from_ref": args.from_ref,
            "to_ref": args.to_ref,
            "project": project,
            "title": title,
            "release_date": release_date,
            "include_other": True,
            "commits": commits,
            "generated_markdowns": generated_markdowns,
            "markdowns": markdowns,
        }
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if editor_command:
            for path in markdown_paths.values():
                subprocess.run([*editor_command, str(path)], check=True)
            markdowns = {
                audience: path.read_text(encoding="utf-8")
                for audience, path in markdown_paths.items()
            }
            state["markdowns"] = markdowns
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        export_paths = markdown_paths
        if args.export_dir:
            export_dir = args.export_dir.expanduser().resolve()
            export_dir.mkdir(parents=True, exist_ok=True)
            export_paths = {
                audience: export_dir / path.name
                for audience, path in markdown_paths.items()
            }
            for audience, path in markdown_paths.items():
                if path.resolve() != export_paths[audience].resolve():
                    shutil.copyfile(path, export_paths[audience])

        print(f"用户版已保存：{markdown_paths['user']}")
        print(f"开发者版已保存：{markdown_paths['developer']}")
        print(f"草稿状态已保存：{state_path}")
        if args.export_dir:
            print(f"用户版 Markdown 已导出：{export_paths['user']}")
            print(f"开发者版 Markdown 已导出：{export_paths['developer']}")
        if args.preview:
            selected = ("user", "developer") if args.preview == "both" else (args.preview,)
            for audience in selected:
                if len(selected) == 2:
                    print("\n" + ("## 用户版预览" if audience == "user" else "## 开发者版预览") + "\n")
                sys.stdout.write(markdown_paths[audience].read_text(encoding="utf-8"))
        return 0
    except (OSError, subprocess.CalledProcessError, TypeError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_web(args: argparse.Namespace) -> int:
    try:
        from .web import serve

        serve(args.repo, host=args.host, port=args.port)
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _copy_release_markdown(markdown: str) -> None:
    if sys.platform == "darwin":
        commands = (("pbcopy",),)
    elif sys.platform == "win32":
        commands = (("clip",),)
    else:
        commands = (("wl-copy",), ("xclip", "-selection", "clipboard"), ("xsel", "--clipboard", "--input"))
    command = next((command for command in commands if shutil.which(command[0])), None)
    if command is None:
        raise ValueError("未找到可用的系统剪贴板命令，请安装 wl-copy、xclip 或 xsel，或使用 --output 导出 Markdown。")
    result = subprocess.run(
        command,
        input=markdown.encode("utf-16" if sys.platform == "win32" else "utf-8"),
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise ValueError("复制失败，请确认系统剪贴板可用，或使用 --output 导出 Markdown。")


def _run_release(args: argparse.Namespace) -> int:
    try:
        if not args.prerelease_stage and args.prerelease_number is not None:
            raise ValueError("使用 --prerelease-number 时，请同时指定 --prerelease-stage。")
        if args.audience:
            incompatible_options = (
                (args.body_file, "--body-file"),
                (args.template, "--template"),
                (args.summary, "--summary"),
                (args.installation, "--installation"),
                (args.download_url, "--download-url"),
                (args.docs_url, "--docs-url"),
                (args.acknowledgements, "--acknowledgements"),
                (args.contributor_credits, "--contributor-credits"),
                (args.draft_output, "--draft-output"),
            )
            conflicting = [option for value, option in incompatible_options if value]
            if conflicting:
                raise ValueError(
                    f"--audience 仅生成按提交分类的精简说明，不能与 {', '.join(conflicting)} 同时使用。"
                )
        selected_commits = None
        if args.commit_hashes and args.select_commits:
            raise ValueError("--commit 与 --select-commits 不能同时使用")
        if args.commit_hashes or args.select_commits:
            candidates = list_candidates(args.repo, args.from_ref, args.to_ref)
            if args.select_commits:
                selected_commits = _prompt_commit_selection(candidates)
            else:
                selected_commits = select_commits(candidates, args.commit_hashes)
            if not selected_commits:
                raise ValueError("当前 Git 版本范围未选择任何变更提交，无法生成 GitHub Release 草稿。")

        body = args.body_file.read_text(encoding="utf-8") if args.body_file else None
        acknowledgements = (args.acknowledgements or "").strip()
        if args.contributor_credits:
            generated_credits = render_contributor_credits(
                summarize_contributors(selected_commits)
                if selected_commits is not None
                else list_contributors(args.repo, args.from_ref, args.to_ref)
            )
            if generated_credits:
                acknowledgements = "\n\n".join(
                    part for part in (acknowledgements, generated_credits) if part
                )
        draft = generate_release_draft(
            args.repo,
            args.from_ref,
            args.to_ref,
            project_name=args.project,
            title=args.title,
            release_date=args.date,
            prerelease_stage=args.prerelease_stage,
            prerelease_number=args.prerelease_number if args.prerelease_number is not None else 1,
            summary=args.summary,
            body=body,
            installation=args.installation,
            download_url=args.download_url,
            docs_url=args.docs_url,
            acknowledgements=acknowledgements,
            selected_commits=selected_commits,
        )
        terminal_file_summary = _render_terminal_file_change_summary(
            file_change_summary(draft["release_items"])
        )
        if args.template:
            template = load_template(args.repo, args.template)
            applied_draft = apply_template(
                draft,
                template,
                use_template_title=args.title is None,
            )
            if applied_draft is not None:
                draft = applied_draft
            draft["template_name"] = args.template
        if args.audience:
            markdown = render_audience_views(
                draft["title"],
                draft["release_items"],
                release_date=draft["date"],
            )[args.audience]
        elif args.command == "github-release-draft":
            markdown = render_github_release_markdown(
                draft["title"],
                draft["body"],
                draft["installation"],
            )
        else:
            markdown = render_release_markdown(draft).rstrip() + "\n"
        if args.draft_output:
            save_draft(args.draft_output, {
                "schema_version": 1,
                "from_ref": args.from_ref,
                "to_ref": args.to_ref,
                "audience": "user",
                "markdowns": {"user": markdown, "developer": markdown},
                "generated_markdowns": {"user": markdown, "developer": markdown},
                "fields": {},
                "release_data": draft,
            })
            print(f"Release 草稿已保存：{args.draft_output}")
        if args.output:
            args.output.write_text(markdown, encoding="utf-8")
            print(f"Release 草稿已导出：{args.output}")
        if args.copy:
            _copy_release_markdown(markdown)
            print("Release 草稿已复制到剪贴板。")
        if (args.output or args.copy) and not args.preview:
            sys.stdout.write(terminal_file_summary)
        if args.preview or not (args.output or args.copy):
            sys.stdout.write(markdown)
        return 0
    except (EOFError, OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_release_edit(args: argparse.Namespace) -> int:
    try:
        document = load_draft(args.draft_path)
        audience = args.audience or document["audience"]
        if args.markdown_file:
            with args.markdown_file.open("r", encoding="utf-8", newline="") as markdown_file:
                markdown = markdown_file.read()
        else:
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
            if not editor:
                raise ValueError("请设置 VISUAL 或 EDITOR 环境变量以选择 Markdown 编辑器，或使用 --markdown-file。")
            editor_command = shlex.split(editor)
            if not editor_command:
                raise ValueError("VISUAL 或 EDITOR 未指定有效的编辑器命令")
            with tempfile.TemporaryDirectory(
                prefix="release-draft-edit-", dir=os.environ.get("TMPDIR") or None
            ) as temporary_directory:
                markdown_path = Path(temporary_directory) / "release.md"
                with markdown_path.open("w", encoding="utf-8", newline="") as markdown_file:
                    markdown_file.write(document["markdowns"][audience])
                subprocess.run([*editor_command, str(markdown_path)], check=True)
                with markdown_path.open("r", encoding="utf-8", newline="") as markdown_file:
                    markdown = markdown_file.read()
        document["markdowns"][audience] = markdown
        document["audience"] = audience
        save_draft(args.draft_path, document)
        print(f"Release 草稿已保存：{args.draft_path}")
        return 0
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("超时秒数必须是大于 0 的有限数字") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise argparse.ArgumentTypeError("超时秒数必须是大于 0 的有限数字")
    return timeout


def _run_release_check(args: argparse.Namespace) -> int:
    try:
        document = load_draft(args.draft_path)
        issues = check_release_readiness(
            document,
            audience=args.audience,
            timeout=args.timeout,
        )
        if args.json:
            json.dump(issues, sys.stdout, ensure_ascii=False, indent=2)
            sys.stdout.write("\n")
        elif issues:
            print("发现以下发布问题：")
            for issue in issues:
                print(f"- [{issue['kind']}] {issue['location']}：{issue['message']}")
            print(f"请使用 release-edit {args.draft_path} --audience {args.audience} 返回修订。")
        else:
            print(
                "检查通过：未发现版本、分类内容、未处理占位符、链接或来源追溯问题；"
                "Release 草稿完整，可进入发布流程。"
            )
        return 1 if issues else 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_release_export(args: argparse.Namespace) -> int:
    try:
        document = load_draft(args.draft_path)
        audience = args.audience or document["audience"]
        markdown = document["markdowns"][audience]
        if args.output:
            with args.output.open("w", encoding="utf-8", newline="") as output:
                output.write(markdown)
            print(f"Release 草稿已导出：{args.output}")
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_release_bundle_export(args: argparse.Namespace) -> int:
    try:
        document = load_draft(args.draft_path)
        audience = args.audience or document["audience"]
        if not document["markdowns"][audience].strip():
            raise ValueError(f"Release 草稿正文不能为空，无法导出发布包：{args.draft_path}")
        markdown, metadata = build_release_bundle(document, audience=audience)
        metadata_json = json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        output_dir = args.output_dir.expanduser()
        markdown_path = output_dir / "release-notes.md"
        metadata_path = output_dir / "metadata.json"
        output_dir.mkdir(parents=True, exist_ok=True)
        with markdown_path.open("w", encoding="utf-8", newline="") as output:
            output.write(markdown)
        with metadata_path.open("w", encoding="utf-8", newline="") as output:
            output.write(metadata_json)
        print(f"Release 发布包已导出：{markdown_path} 和 {metadata_path}")
        return 0
    except (OSError, TypeError, ValueError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_release_diff(args: argparse.Namespace) -> int:
    def read_document(path: Path, label: str) -> dict[str, object]:
        try:
            return load_draft(path)
        except FileNotFoundError as exc:
            raise ValueError(f"找不到{label}文件：{path}") from exc
        except OSError as exc:
            raise ValueError(f"无法读取{label}文件：{path}（{exc}）") from exc
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(f"{label}格式无效：{path}（{exc}）") from exc

    try:
        output_path = args.output.expanduser() if args.output else None
        if output_path is not None and args.draft_source is None:
            resolved_output = output_path.resolve(strict=False)
            for draft_path, label in (
                (args.old_draft_path, "旧草稿"),
                (args.new_draft_path, "新草稿"),
            ):
                if resolved_output == draft_path.expanduser().resolve(strict=False):
                    raise ValueError(f"差异输出文件不能覆盖{label}文件：{draft_path}")

        audience_names = {"user": "用户版", "developer": "开发者版"}
        if args.draft_source is not None:
            source_path = args.draft_source.expanduser()
            try:
                old_release = load_release_body(
                    source_path, str(args.old_draft_path), audience=args.audience
                )
                new_release = load_release_body(
                    source_path, str(args.new_draft_path), audience=args.audience
                )
            except FileNotFoundError as exc:
                raise ValueError(f"找不到 Release 草稿来源：{source_path}") from exc
            old_markdown = old_release["body"]
            new_markdown = new_release["body"]
            old_audience = args.audience
            new_audience = args.audience
            old_label = str(old_release.get("tag") or args.old_draft_path)
            new_label = str(new_release.get("tag") or args.new_draft_path)
            source_paths = (old_release["source"], new_release["source"])
            if output_path is not None:
                resolved_output = output_path.resolve(strict=False)
                for draft_path, label in zip(source_paths, ("旧草稿", "新草稿")):
                    if resolved_output == Path(draft_path).resolve(strict=False):
                        raise ValueError(f"差异输出文件不能覆盖{label}文件：{draft_path}")
        else:
            old_document = read_document(args.old_draft_path, "旧草稿")
            new_document = read_document(args.new_draft_path, "新草稿")
            old_audience = args.audience or old_document["audience"]
            new_audience = args.audience or new_document["audience"]
            old_markdown = old_document["markdowns"].get(old_audience)
            new_markdown = new_document["markdowns"].get(new_audience)
            old_label = str(old_document.get("to_ref") or "").strip() or args.old_draft_path.name
            new_label = str(new_document.get("to_ref") or "").strip() or args.new_draft_path.name

        if not isinstance(old_markdown, str) or not old_markdown.strip():
            raise ValueError(
                f"旧草稿没有可比较的{audience_names.get(old_audience, 'Release')} Markdown 正文：{args.old_draft_path}"
            )
        if not isinstance(new_markdown, str) or not new_markdown.strip():
            raise ValueError(
                f"新草稿没有可比较的{audience_names.get(new_audience, 'Release')} Markdown 正文：{args.new_draft_path}"
            )

        comparison = compare_markdown(old_markdown, new_markdown)
        markdown_diff = render_markdown_diff(
            old_label, new_label, comparison
        )
        if output_path is not None:
            with output_path.open("w", encoding="utf-8", newline="") as output:
                output.write(markdown_diff)
            print(f"Release 草稿差异已导出：{output_path}")
        else:
            sys.stdout.write(markdown_diff)
        return 0
    except (OSError, TypeError, ValueError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _run_release_body(args: argparse.Namespace) -> int:
    try:
        release = load_release_body(args.draft_source, args.version, audience=args.audience)
        markdown = release["body"]
        if args.output:
            draft_source = args.draft_source.expanduser().resolve()
            output_path = args.output.expanduser()
            resolved_output = output_path.resolve()
            if draft_source.is_dir() and resolved_output.is_relative_to(draft_source):
                raise ValueError(f"输出文件不能位于 Release 草稿目录中：{args.output}")
            if output_path.exists() and output_path.samefile(release["source"]):
                raise ValueError(f"输出文件不能覆盖 Release 草稿：{args.output}")
            output_path.write_bytes(markdown.encode("utf-8"))
        elif hasattr(sys.stdout, "buffer"):
            sys.stdout.buffer.write(markdown.encode("utf-8"))
        else:
            sys.stdout.write(markdown)
        print(f"版本标签：{release['tag']}", file=sys.stderr)
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def _prompt_commit_selection(candidates: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    """展示真实 Git 候选提交并按输入序号返回所选范围。"""
    if not candidates:
        print("当前版本范围内没有提交。")
        return []

    print("本次版本范围内的提交：")
    for index, commit in enumerate(candidates, start=1):
        short_hash = str(commit.get("short_hash") or str(commit.get("hash", ""))[:7])
        print(
            f"{index}. {commit.get('subject', '')} ({short_hash})"
            f"｜作者：{commit.get('author', '未知')}"
            f"｜时间：{commit.get('date', '未知')}"
        )
        files = commit.get("files", ())
        if isinstance(files, Sequence) and not isinstance(files, (str, bytes)):
            print(f"   变更文件：{'、'.join(str(path) for path in files) or '无'}")

    answer = input("输入要纳入发布的序号（逗号分隔），或输入 all / none：").strip()
    if answer.casefold() in {"all", "全部"}:
        selected_hashes = [str(commit["hash"]) for commit in candidates]
    elif answer.casefold() in {"none", "无"}:
        selected_hashes = []
    else:
        parts = [part.strip() for part in answer.split(",") if part.strip()]
        if not parts:
            raise ValueError("请至少输入一个提交序号，或输入 all / none。")
        if any(not part.isdecimal() for part in parts):
            raise ValueError("提交序号须为数字，并以逗号分隔。")
        indices = [int(part) for part in parts]
        if any(index < 1 or index > len(candidates) for index in indices):
            raise ValueError(f"提交序号范围为 1 至 {len(candidates)}。")
        selected_hashes = [str(candidates[index - 1]["hash"]) for index in dict.fromkeys(indices)]
    return select_commits(candidates, selected_hashes)


def _run_publish(args: argparse.Namespace) -> int:
    try:
        from .github_release_publish import create_release, local_tags, repository_from_remote

        tag = args.tag.removeprefix("refs/tags/")
        tags = local_tags(args.repo)
        if tag not in tags:
            raise ValueError(f"本地 Git 仓库中不存在标签“{tag}”。")
        title = args.title.strip()
        body = args.body_file.read_text(encoding="utf-8").strip()
        if not title:
            raise ValueError("Release 标题不能为空。")
        if not body:
            raise ValueError("Release Markdown 正文不能为空。")
        repository = repository_from_remote(args.repo, args.repository)

        print(f"仓库：{repository}")
        print(f"标签：{tag}")
        print(f"标题：{title}")
        print(f"类型：{'草稿' if args.draft else '正式发布'}")
        print("正文预览：")
        print(body)
        if not args.yes:
            if not sys.stdin.isatty():
                raise ValueError("非交互终端请在检查预览后添加 --yes 以确认发布。")
            if input("确认创建此 GitHub Release？[y/N] ").strip().lower() not in {"y", "yes"}:
                print("已取消发布。")
                return 1

        release = create_release(args.repo, repository, tag, title, body, draft=args.draft)
        print(f"GitHub Release 已{'创建为草稿' if args.draft else '正式发布'}：{release['html_url']}")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def main(argv: Sequence[str] | None = None) -> int:
    executable = Path(sys.argv[0]).name if argv is None else "release-notes-studio"
    prog = executable if executable in {"release-notes", "release-notes-studio"} else "release-notes-studio"
    parser = build_parser(prog=prog)
    args = parser.parse_args(argv)
    return args.handler(args)
