#!/usr/bin/env python3
"""以真实 Git 标签范围冒烟验证完整 Release 草稿导出。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run_git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def make_commit(repository: Path, filename: str, content: str, subject: str) -> str:
    destination = repository / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repository, "add", "--", filename)
    run_git(repository, "commit", "-q", "-m", subject)
    return run_git(repository, "rev-parse", "HEAD")


def run_cli(
    repository: Path,
    *arguments: str,
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != expected_returncode:
        raise AssertionError(
            f"CLI 退出码不符合预期（预期 {expected_returncode}，实际 {result.returncode}）："
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
    return result


def create_repository(repository: Path) -> dict[str, str]:
    run_git(repository, "init", "-q")
    run_git(repository, "config", "user.name", "Git Release 草稿冒烟验证")
    run_git(repository, "config", "user.email", "git-release-smoke@example.invalid")
    run_git(repository, "config", "commit.gpgsign", "false")
    run_git(repository, "config", "tag.gpgsign", "false")

    baseline_hash = make_commit(
        repository,
        "README.md",
        "临时 Git Release 冒烟仓库。\n",
        "chore: 初始化版本基线",
    )
    run_git(repository, "tag", "v1.0.0")

    hashes = {
        "feature": make_commit(
            repository,
            "changes/feature.txt",
            "批量导出功能\n",
            "feat: 新增批量导出",
        ),
        "fix": make_commit(
            repository,
            "changes/fix.txt",
            "空响应修复\n",
            "fix: 修复空响应",
        ),
        "performance": make_commit(
            repository,
            "changes/performance.txt",
            "渲染性能优化\n",
            "perf: 优化发布说明渲染",
        ),
        "maintenance": make_commit(
            repository,
            "changes/maintenance.txt",
            "依赖清单更新\n",
            "chore: 更新依赖清单",
        ),
        "other": make_commit(
            repository,
            "changes/metadata.txt",
            "发布元数据\n",
            "记录发布元数据",
        ),
    }
    run_git(repository, "tag", "v2.0.0")

    hashes["outside"] = make_commit(
        repository,
        "changes/after-release.txt",
        "发布后的范围外内容\n",
        "feat: 发布后新增功能",
    )
    hashes["baseline"] = baseline_hash
    return hashes


def require_contains(markdown: str, text: str, context: str) -> None:
    if text not in markdown:
        raise AssertionError(f"{context}：Markdown 中缺少 {text!r}")


def require_absent(markdown: str, text: str, context: str) -> None:
    if text in markdown:
        raise AssertionError(f"{context}：Markdown 中不应出现 {text!r}")


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="git-release-draft-smoke-") as temporary:
        workspace = Path(temporary)
        repository = workspace / "真实 Git 仓库"
        repository.mkdir()
        hashes = create_repository(repository)
        output = workspace / "发布说明.md"

        generated = run_cli(
            repository,
            "release",
            "v1.0.0",
            "v2.0.0",
            "--repo",
            str(repository),
            "--project",
            "演示项目",
            "--date",
            "2026-12-19",
            "--installation",
            "发布前请在预发布环境完成验证。",
            "--output",
            str(output),
        )
        if not output.is_file():
            raise AssertionError("正式 release 入口未生成 Markdown 输出文件")
        if f"Release 草稿已导出：{output}" not in generated.stdout:
            raise AssertionError(f"正式 release 入口缺少导出状态信息：{generated.stdout!r}")

        markdown = output.read_text(encoding="utf-8")
        for expected in (
            "# 演示项目 v2.0.0 发布说明",
            "**版本标签：** v2.0.0",
            "**发布日期：** 2026-12-19",
            "## 安装与升级提示",
            "发布前请在预发布环境完成验证。",
            "## 变更内容",
            "## 下载与文档",
        ):
            require_contains(markdown, expected, "Release Markdown 基本字段")

        categories = ("新增功能", "修复", "性能优化", "维护", "其他变更")
        category_positions = []
        for category in categories:
            heading = f"### {category}"
            require_contains(markdown, heading, f"Release 分类 {category}")
            category_positions.append(markdown.index(heading))
        if category_positions != sorted(category_positions):
            raise AssertionError("Release 分类顺序不是新增功能、修复、性能优化、维护、其他变更")

        subjects = {
            "feature": "feat: 新增批量导出",
            "fix": "fix: 修复空响应",
            "performance": "perf: 优化发布说明渲染",
            "maintenance": "chore: 更新依赖清单",
            "other": "记录发布元数据",
        }
        for key, subject in subjects.items():
            require_contains(
                markdown,
                f"- {subject} (`{hashes[key][:7]}`)",
                f"范围内 {key} 提交及 7 位短 SHA",
            )
            require_absent(markdown, hashes[key], f"范围内 {key} 提交不应输出完整哈希")

        for key, subject in (
            ("baseline", "chore: 初始化版本基线"),
            ("outside", "feat: 发布后新增功能"),
        ):
            require_absent(markdown, subject, f"范围外提交 {key} 不应出现")
            require_absent(markdown, hashes[key][:7], f"范围外提交 {key} 的短 SHA 不应出现")

        empty_output = workspace / "空范围.md"
        empty = run_cli(
            repository,
            "release",
            "v2.0.0",
            "v2.0.0",
            "--repo",
            str(repository),
            "--output",
            str(empty_output),
            expected_returncode=2,
        )
        if empty.stdout.strip():
            raise AssertionError(f"空范围不应输出 Release Markdown：{empty.stdout!r}")
        for expected in ("指向同一个提交", "无法生成 Release 草稿"):
            if expected not in empty.stderr:
                raise AssertionError(f"空范围错误提示缺少 {expected!r}：{empty.stderr!r}")
        if empty_output.exists():
            raise AssertionError("空范围失败时不应生成 Markdown 输出文件")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"Git Release 草稿冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Git Release 草稿冒烟验证通过：版本范围、分类顺序、短 SHA、Markdown 字段及空范围提示均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
