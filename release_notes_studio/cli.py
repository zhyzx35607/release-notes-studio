"""面向版本发布者的中文命令行入口。"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Sequence

from .changelog import read_changelog, update_changelog, write_changelog
from .upgrade_guide import generate_upgrade_guide, render_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release-notes-studio",
        description="比较两个 Git 版本，生成可直接审阅和分享的中文升级指南。",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    upgrade = commands.add_parser(
        "upgrade", help="生成两个版本之间的升级指南", description="生成新增功能、变化内容和升级注意事项。"
    )
    upgrade.add_argument("from_ref", metavar="起始版本", help="较早的 Git 标签、分支或提交")
    upgrade.add_argument("to_ref", metavar="目标版本", help="较新的 Git 标签、分支或提交")
    upgrade.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    upgrade.add_argument("-o", "--output", type=Path, help="将 Markdown 指南写入文件（默认输出到终端）")
    upgrade.add_argument("--project", help="在指南标题中使用的项目名称")
    upgrade.set_defaults(handler=_run_upgrade)

    changelog = commands.add_parser(
        "changelog",
        help="将 Git 版本间的发布说明整理进 CHANGELOG.md",
        description="生成 CHANGELOG 更新预览；使用 --write 将完整内容写入文件。",
    )
    changelog.add_argument("from_ref", metavar="起始版本", help="较早的 Git 标签、分支或提交")
    changelog.add_argument("to_ref", metavar="目标版本", help="较新的 Git 标签、分支或提交")
    changelog.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    changelog.add_argument("--version", help="CHANGELOG 中使用的版本名（默认目标版本）")
    changelog.add_argument(
        "--date",
        default=date.today().isoformat(),
        help="发布日期，格式为 YYYY-MM-DD（默认今天）",
    )
    changelog.add_argument(
        "--file",
        type=Path,
        default=Path("CHANGELOG.md"),
        help="CHANGELOG 文件路径（相对路径以仓库目录为基准）",
    )
    changelog.add_argument("--write", action="store_true", help="将预览写入 CHANGELOG 文件")
    changelog.set_defaults(handler=_run_changelog)

    web = commands.add_parser("web", help="启动本地网页预览和导出界面")
    web.add_argument("--repo", type=Path, default=Path.cwd(), help="Git 仓库路径（默认当前目录）")
    web.add_argument("--host", default="localhost", help="监听地址（默认 localhost）")
    web.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    web.set_defaults(handler=_run_web)

    return parser


def _run_upgrade(args: argparse.Namespace) -> int:
    try:
        guide = generate_upgrade_guide(args.repo, args.from_ref, args.to_ref, project_name=args.project)
        markdown = render_markdown(guide).rstrip() + "\n"
        if args.output:
            args.output.write_text(markdown, encoding="utf-8")
            print(f"升级指南已导出：{args.output}")
        else:
            sys.stdout.write(markdown)
        return 0
    except (OSError, ValueError) as exc:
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


def _run_web(args: argparse.Namespace) -> int:
    try:
        from .web import serve

        serve(args.repo, host=args.host, port=args.port)
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)
