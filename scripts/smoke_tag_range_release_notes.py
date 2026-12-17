#!/usr/bin/env python3
"""以真实 Git 标签范围验证发布说明草稿生成。"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != expected_returncode:
        details = [
            f"命令执行失败（预期退出码 {expected_returncode}，实际 {result.returncode}）：{command!r}"
        ]
        if result.stdout:
            details.append(f"标准输出：\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"标准错误：\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(repo: Path, *arguments: str) -> str:
    return run_command(["git", *arguments], cwd=repo).stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def create_repository(repo: Path) -> dict[str, str]:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "标签范围冒烟验证")
    run_git(repo, "config", "user.email", "tag-range-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")
    run_git(repo, "config", "tag.gpgsign", "false")

    start_hash = commit(repo, "README.md", "临时标签范围仓库。\n", "初始化临时仓库")
    run_git(repo, "tag", "-a", "v1.0.0", "-m", "发布版本 1.0.0")

    feature_hash = commit(
        repo,
        "src/export.py",
        "def export_release_notes(): pass\n",
        "新增版本说明导出",
    )
    fix_hash = commit(
        repo,
        "src/path.py",
        "def resolve_release_path(path): return path\n",
        "修复中文路径解析",
    )
    other_hash = commit(
        repo,
        "release-metadata.txt",
        "发布元数据\n",
        "更新发布元数据",
    )
    target_hash = commit(
        repo,
        "release-v1.1.0.txt",
        "版本 1.1.0 发布\n",
        "新增版本 1.1.0 发布支持",
    )
    run_git(repo, "tag", "-a", "v1.1.0", "-m", "发布版本 1.1.0")

    outside_hash = commit(
        repo,
        "src/after-release.py",
        "def after_release(): pass\n",
        "新增范围外功能",
    )
    run_git(repo, "tag", "-a", "v1.2.0", "-m", "发布版本 1.2.0")

    return {
        "start": start_hash,
        "feature": feature_hash,
        "fix": fix_hash,
        "other": other_hash,
        "target": target_hash,
        "outside": outside_hash,
    }


def require_contains(markdown: str, text: str, context: str) -> None:
    if text not in markdown:
        raise AssertionError(f"{context}：草稿中缺少 {text!r}")


def require_absent(markdown: str, text: str, context: str) -> None:
    if text in markdown:
        raise AssertionError(f"{context}：草稿中不应出现 {text!r}")


def require_full_hash(markdown: str, commit_hash: str, context: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit_hash):
        raise AssertionError(f"{context}：Git 未返回完整提交哈希 {commit_hash!r}")
    require_contains(markdown, f"`{commit_hash}`", context)


def smoke_test() -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="release-notes-tag-range-smoke-") as temporary:
        temporary_directory = Path(temporary)
        repo = temporary_directory / "repository"
        repo.mkdir()
        output = temporary_directory / "发布说明.md"
        hashes = create_repository(repo)

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part
            for part in (str(ROOT), environment.get("PYTHONPATH", ""))
            if part
        )
        environment["GIT_CEILING_DIRECTORIES"] = str(temporary_directory)
        run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0.0",
                "v1.1.0",
                "--repo",
                str(repo),
                "--title",
                "冒烟验证：1.1.0 版本说明",
                "--output",
                str(output),
            ],
            cwd=ROOT,
            environment=environment,
        )

        markdown = output.read_text(encoding="utf-8")
        require_contains(markdown, "# 冒烟验证：1.1.0 版本说明", "草稿标题")
        require_contains(markdown, "## 新增功能", "新增功能分类")
        require_contains(markdown, "新增版本说明导出", "范围内新增功能")
        require_contains(markdown, "新增版本 1.1.0 发布支持", "包含目标标签提交")
        require_contains(markdown, "## 修复", "修复分类")
        require_contains(markdown, "修复中文路径解析", "范围内修复")
        require_contains(markdown, "## 其他变更", "其他变更分类")
        require_contains(markdown, "更新发布元数据", "范围内其他变更")
        require_absent(markdown, "初始化临时仓库", "起始标签提交不包含")
        require_absent(markdown, "新增范围外功能", "目标标签之后的提交排除")

        for key in ("feature", "fix", "other", "target"):
            require_full_hash(markdown, hashes[key], f"{key} 提交完整哈希追溯")

        require_absent(markdown, hashes["start"], "起始标签提交哈希不包含")
        require_absent(markdown, hashes["outside"], "范围外提交哈希排除")

        for context, start_ref, target_ref, expected_returncode, expected_message in (
            (
                "无效起始标签",
                "不存在的起始标签",
                "v1.1.0",
                2,
                "错误：无法在仓库中解析版本“不存在的起始标签”，请检查标签或提交是否存在",
            ),
            (
                "无效结束标签",
                "v1.0.0",
                "不存在的结束标签",
                2,
                "错误：无法在仓库中解析版本“不存在的结束标签”，请检查标签或提交是否存在",
            ),
            (
                "相同标签空范围",
                "v1.1.0",
                "v1.1.0",
                0,
                "提示：Git 提交范围“v1.1.0..v1.1.0”内没有提交，未生成草稿。",
            ),
        ):
            scenario_output = temporary_directory / f"{context}.md"
            result = run_command(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "draft-range",
                    start_ref,
                    target_ref,
                    "--repo",
                    str(repo),
                    "--output",
                    str(scenario_output),
                ],
                cwd=ROOT,
                environment=environment,
                expected_returncode=expected_returncode,
            )
            if expected_message not in result.stderr:
                raise AssertionError(f"{context}：缺少清晰提示 {expected_message!r}")
            if result.stdout:
                raise AssertionError(f"{context}：不应输出草稿或导出提示")
            if scenario_output.exists():
                raise AssertionError(f"{context}：不应生成草稿文件")

        unreadable_repo = temporary_directory / "not-a-git-repository"
        unreadable_repo.mkdir()
        unreadable_result = run_command(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.0.0",
                "v1.1.0",
                "--repo",
                str(unreadable_repo),
            ],
            cwd=ROOT,
            environment=environment,
            expected_returncode=2,
        )
        if "错误：无法读取 Git 仓库" not in unreadable_result.stderr:
            raise AssertionError("无效仓库：缺少简体中文仓库错误提示")
        return hashes


def main() -> int:
    try:
        hashes = smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Git 标签范围版本说明冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print(
        "Git 标签范围版本说明冒烟验证通过："
        "起点排除、目标包含、范围外排除、三类内容分类及 4 个完整提交哈希追溯均正确；"
        "无效起始/结束标签、无效仓库报错及相同标签空范围不生成草稿均正确；"
        f"临时仓库已清理（{len(hashes)} 个样例提交）。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
