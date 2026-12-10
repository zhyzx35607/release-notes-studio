"""中文命令行入口。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .core import classify_commits, collect_commits, render_markdown


def _load_rules(path: str | None) -> Any:
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"无法读取分类规则文件 {path}：{error}") from error
    if isinstance(data, dict) and "rules" in data:
        data = data["rules"]
    if not isinstance(data, (dict, list)):
        raise ValueError("分类规则文件必须是规则数组或正则表达式到分类的对象")
    return data


def _make_markdown(repo: str, from_tag: str, to_tag: str, title: str | None, rules: Any) -> str:
    commits = collect_commits(repo, from_tag, to_tag)
    classified = classify_commits(commits, rules)
    document_title = title or f"{to_tag} 变更说明"
    markdown = render_markdown(document_title, classified)
    heading = f"# {document_title}\n"
    range_line = f"\n> 版本范围：`{from_tag}` → `{to_tag}`\n"
    return markdown.replace(heading, heading + range_line, 1)


def _generate(args: argparse.Namespace) -> int:
    try:
        rules = _load_rules(args.rules)
        markdown = _make_markdown(args.repo, args.from_tag, args.to_tag, args.title, rules)
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(markdown, encoding="utf-8")
    except (ValueError, OSError, subprocess.CalledProcessError, FileNotFoundError) as error:
        detail = getattr(error, "stderr", None)
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace").strip()
        message = f"：{detail}" if detail else f"：{error}"
        print(f"生成失败{message}", file=sys.stderr)
        return 1
    print(f"已生成发布说明：{output.resolve()}")
    return 0


def _git(repo: Path, *arguments: str) -> None:
    subprocess.run(["git", *arguments], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _smoke(args: argparse.Namespace) -> int:
    workspace = Path(args.repo).expanduser().resolve()
    if not workspace.is_dir():
        print(f"冒烟验证失败：目录不存在：{workspace}", file=sys.stderr)
        return 1

    try:
        with tempfile.TemporaryDirectory(prefix="release-notes-smoke-", dir=workspace) as temporary:
            repo = Path(temporary) / "sample-repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "user.name", "发布说明冒烟验证")
            _git(repo, "config", "user.email", "smoke@example.invalid")

            (repo / "README.md").write_text("示例项目\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "chore: 初始化示例项目")
            _git(repo, "tag", "v1.0.0")

            changes = (
                ("src_feature.txt", "功能\n", "feat: 新增导出功能"),
                ("src_fix.txt", "修复\n", "fix: 修复 Markdown 标题空格"),
                ("docs.txt", "文档\n", "docs: 更新使用说明"),
            )
            for filename, contents, message in changes:
                (repo / filename).write_text(contents, encoding="utf-8")
                _git(repo, "add", filename)
                _git(repo, "commit", "-m", message)
            _git(repo, "tag", "v1.1.0")

            markdown = _make_markdown(str(repo), "v1.0.0", "v1.1.0", None, None)
            output = repo / "RELEASE_NOTES.md"
            output.write_text(markdown, encoding="utf-8")
            generated = output.read_text(encoding="utf-8")
            expected = (
                "## 新增功能",
                "feat: 新增导出功能",
                "## 修复",
                "fix: 修复 Markdown 标题空格",
                "## 其他变更",
                "docs: 更新使用说明",
            )
            missing = [text for text in expected if text not in generated]
            if missing:
                print(f"冒烟验证失败：发布说明缺少预期内容：{', '.join(missing)}", file=sys.stderr)
                return 1
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        detail = getattr(error, "stderr", None)
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace").strip()
        message = f"：{detail}" if detail else f"：{error}"
        print(f"冒烟验证失败{message}", file=sys.stderr)
        return 1

    print("冒烟验证通过：已在临时 Git 仓库中生成并检查发布说明。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release-notes-studio",
        description="按 Git 标签范围生成、审阅和导出发布说明。",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    generate = commands.add_parser("generate", help="从两个 Git 标签生成 Markdown 草稿")
    generate.add_argument("--repo", default=".", help="Git 仓库目录（默认：当前目录）")
    generate.add_argument("--from", dest="from_tag", required=True, help="起始标签，不包含该标签")
    generate.add_argument("--to", dest="to_tag", required=True, help="结束标签，包含该标签")
    generate.add_argument("--output", default="RELEASE_NOTES.md", help="输出 Markdown 文件路径")
    generate.add_argument("--title", help="发布说明标题，默认使用结束标签")
    generate.add_argument("--rules", help="自定义分类规则 JSON 文件")
    generate.set_defaults(handler=_generate)

    smoke = commands.add_parser("smoke", help="创建临时示例仓库并验证完整生成流程")
    smoke.add_argument("--repo", default=".", help="放置并清理临时示例仓库的目录")
    smoke.set_defaults(handler=_smoke)

    web = commands.add_parser("web", help="启动本地网页审阅界面")
    web.add_argument("--repo", default=".", help="Git 仓库目录（默认：当前目录）")
    web.add_argument("--host", default="127.0.0.1", help="监听地址（默认：127.0.0.1）")
    web.add_argument("--port", type=int, default=8765, help="监听端口（默认：8765）")
    web.set_defaults(handler=_web)
    return parser


def _web(args: argparse.Namespace) -> int:
    try:
        from .web import serve

        serve(host=args.host, port=args.port, repo=args.repo)
    except (OSError, ValueError) as error:
        print(f"网页启动失败：{error}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
