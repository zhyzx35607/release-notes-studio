#!/usr/bin/env python3
"""以临时真实 Git 仓库冒烟验证发布说明目录范围筛选。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
GIT_ENVIRONMENT_KEYS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def isolated_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for key in GIT_ENVIRONMENT_KEYS:
        environment.pop(key, None)
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def commit(
    repo: Path,
    environment: dict[str, str],
    files: tuple[tuple[str, str], ...],
    subject: str,
    index: int,
    body: str = "",
) -> str:
    for filename, content in files:
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
    run_git(repo, environment, "add", "--", *(filename for filename, _ in files))
    arguments = ["commit", "-q", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    run_git(repo, environment, *arguments)
    return run_git(repo, environment, "rev-parse", "HEAD")


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少 {expected!r}：{text}")


def require_absent(text: str, unexpected: str, context: str) -> None:
    if unexpected in text:
        raise AssertionError(f"{context}不应包含 {unexpected!r}：{text}")


def require_success(result: subprocess.CompletedProcess[str], context: str) -> None:
    if result.returncode:
        raise AssertionError(
            f"{context}命令退出码为 {result.returncode}；"
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )


def generate_cli(
    repo: Path,
    environment: dict[str, str],
    *options: str,
) -> subprocess.CompletedProcess[str]:
    return run(
        [
            sys.executable,
            "-B",
            "-m",
            "release_notes_studio",
            "generate",
            "v1.0",
            "v2.0",
            "--repo",
            str(repo),
            *options,
        ],
        cwd=ROOT,
        environment=environment,
    )


def require_scope_annotations(markdown: str, context: str) -> None:
    require_contains(markdown, "提交范围：", context)
    require_contains(markdown, "v1.0..v2.0", context)
    require_contains(markdown, "目录范围：", context)


def split_file_summary(markdown: str, context: str) -> tuple[str, str]:
    entries, separator, summary = markdown.partition("\n## 文件变更概览")
    if not separator:
        raise AssertionError(f"{context}缺少文件变更概览：{markdown}")
    return entries, summary


def require_breaking_notices(markdown: str, context: str) -> None:
    require_contains(markdown, "## 升级注意事项", context)
    notice = markdown.split("## 升级注意事项", 1)[1].split("\n## ", 1)[0]
    require_contains(notice, "feat(api)!: 移除 Alpha 旧接口", context)
    require_contains(notice, "fix(storage): 移除 Beta 旧格式", context)
    require_contains(notice, "BREAKING CHANGE: Beta 旧格式不再支持。", context)
    require_absent(notice, "gamma", context)
    require_absent(notice, "不应进入筛选结果的维护变更", context)


def smoke_test() -> None:
    environment = isolated_environment()
    temporary_root = Path(tempfile.gettempdir()).resolve()
    with tempfile.TemporaryDirectory(
        prefix="release-notes-path-scope-", dir=temporary_root
    ) as temporary:
        temporary_path = Path(temporary)
        if temporary_path.resolve().parent != temporary_root:
            raise AssertionError(f"冒烟验证临时仓库未创建在 TMPDIR 中：{temporary_path}")
        repo = temporary_path / "repository"
        repo.mkdir()
        run_git(repo, environment, "init", "-q")
        run_git(repo, environment, "config", "user.name", "目录范围冒烟验证")
        run_git(repo, environment, "config", "user.email", "path-scope@example.invalid")
        run_git(repo, environment, "config", "commit.gpgsign", "false")
        run_git(repo, environment, "config", "tag.gpgsign", "false")

        commit(
            repo,
            environment,
            (("README.md", "临时目录范围冒烟验证仓库。\n"),),
            "初始化临时仓库",
            0,
        )
        run_git(repo, environment, "tag", "v1.0")

        alpha_hash = commit(
            repo,
            environment,
            (("components/alpha/api.py", "alpha api\n"),),
            "feat(api)!: 移除 Alpha 旧接口",
            1,
        )
        beta_hash = commit(
            repo,
            environment,
            (("components/beta/format.py", "beta format\n"),),
            "fix(storage): 移除 Beta 旧格式",
            2,
            "BREAKING CHANGE: Beta 旧格式不再支持。",
        )
        gamma_hash = commit(
            repo,
            environment,
            (("components/gamma/api.py", "gamma api\n"),),
            "feat!: gamma 无关组件的不兼容变更",
            3,
        )
        maintenance_hash = commit(
            repo,
            environment,
            (("components/alpha/maintenance.txt", "maintenance\n"),),
            "chore: 不应进入筛选结果的维护变更",
            4,
        )
        cross_directory_hash = commit(
            repo,
            environment,
            (
                ("components/alpha/shared.txt", "shared alpha\n"),
                ("components/beta/shared.txt", "shared beta\n"),
            ),
            "feat: 增加跨目录共享能力",
            5,
        )
        prefix_neighbor_hash = commit(
            repo,
            environment,
            (("components/alpha-old/feature.py", "neighbor component\n"),),
            "feat: 增加相似前缀组件能力",
            6,
        )
        spaced_path = "components/space module"
        spaced_hash = commit(
            repo,
            environment,
            ((f"{spaced_path}/feature.txt", "space module\n"),),
            "feat: 支持带空格目录",
            7,
        )
        run_git(repo, environment, "tag", "v2.0")
        out_of_range_hash = commit(
            repo,
            environment,
            (("components/alpha/after-release.py", "after release\n"),),
            "feat: 发布范围外的 Alpha 能力",
            8,
        )

        single_path = generate_cli(repo, environment, "--path", "components/alpha")
        require_success(single_path, "单目录筛选")
        single_markdown = single_path.stdout
        require_scope_annotations(single_markdown, "单目录筛选")
        require_contains(single_markdown, "components/alpha", "单目录筛选")
        require_contains(single_markdown, "feat(api)!: 移除 Alpha 旧接口", "单目录筛选")
        single_entries, single_file_summary = split_file_summary(single_markdown, "单目录筛选")
        if single_entries.count(f"`{alpha_hash[:7]}`") != 2:
            raise AssertionError(f"单目录筛选未保留 Alpha 提交：{single_markdown}")
        if single_entries.count(f"`{cross_directory_hash[:7]}`") != 1:
            raise AssertionError(f"单目录筛选未完整纳入触及 Alpha 的跨目录提交：{single_markdown}")
        require_contains(single_file_summary, "`components/alpha/shared.txt`", "单目录文件变更概览")
        require_absent(single_file_summary, "`components/beta/shared.txt`", "单目录文件变更概览")
        for excluded_text in (
            "Beta 旧格式",
            "gamma 无关组件",
            "相似前缀组件",
            "支持带空格目录",
            "发布范围外",
        ):
            require_absent(single_markdown, excluded_text, "单目录筛选")

        duplicate_path = generate_cli(
            repo,
            environment,
            "--path",
            "components/alpha",
            "--path",
            "components/alpha",
        )
        require_success(duplicate_path, "重复目录筛选")
        duplicate_markdown = duplicate_path.stdout
        require_scope_annotations(duplicate_markdown, "重复目录筛选")
        require_contains(duplicate_markdown, "feat(api)!: 移除 Alpha 旧接口", "重复目录筛选")
        duplicate_entries, _ = split_file_summary(duplicate_markdown, "重复目录筛选")
        if duplicate_entries.count(f"`{alpha_hash[:7]}`") != 2:
            raise AssertionError(f"重复 --path 导致提交重复或遗漏：{duplicate_markdown}")
        require_absent(duplicate_markdown, "Beta 旧格式", "重复目录筛选")
        require_absent(duplicate_markdown, "gamma 无关组件", "重复目录筛选")
        require_absent(duplicate_markdown, "相似前缀组件", "重复目录筛选")
        require_absent(duplicate_markdown, "发布范围外", "重复目录筛选")

        scoped_options = (
            "--path",
            "components/alpha",
            "--path",
            "components/beta",
            "--path",
            spaced_path,
            "--type",
            "feat",
            "--type",
            "fix",
        )
        preview = generate_cli(repo, environment, *scoped_options)
        require_success(preview, "终端目录范围预览")
        preview_markdown = preview.stdout
        preview_entries, _ = split_file_summary(preview_markdown, "终端目录范围预览")
        require_scope_annotations(preview_markdown, "终端目录范围预览")
        require_contains(preview_markdown, "components/alpha", "终端目录范围预览")
        require_contains(preview_markdown, "components/beta", "终端目录范围预览")
        require_contains(preview_markdown, spaced_path, "终端目录范围预览")
        require_contains(preview_markdown, "筛选类型：", "终端目录范围预览")
        require_contains(preview_markdown, "新增功能", "终端目录范围预览")
        require_contains(preview_markdown, "修复", "终端目录范围预览")
        require_breaking_notices(preview_markdown, "终端目录范围预览")
        for included_hash, context in (
            (alpha_hash, "Alpha 不兼容变更"),
            (beta_hash, "Beta 不兼容变更"),
        ):
            if preview_entries.count(f"`{included_hash[:7]}`") != 2:
                raise AssertionError(f"{context}未正确聚合或重复：{preview_markdown}")
        for included_hash, context in (
            (cross_directory_hash, "跨目录提交"),
            (spaced_hash, "带空格目录提交"),
        ):
            if preview_entries.count(f"`{included_hash[:7]}`") != 1:
                raise AssertionError(f"{context}未命中或重复：{preview_markdown}")
        for excluded_hash, context in (
            (gamma_hash, "无关组件提交"),
            (maintenance_hash, "未选择类型的提交"),
            (prefix_neighbor_hash, "相似前缀目录提交"),
            (out_of_range_hash, "版本范围外提交"),
        ):
            if f"`{excluded_hash[:7]}`" in preview_markdown:
                raise AssertionError(f"{context}未排除：{preview_markdown}")
        require_absent(preview_markdown, "gamma 无关组件", "终端目录范围预览")
        require_absent(preview_markdown, "不应进入筛选结果的维护变更", "终端目录范围预览")
        require_absent(preview_markdown, "相似前缀组件", "终端目录范围预览")
        require_absent(preview_markdown, "发布范围外", "终端目录范围预览")
        if preview_entries.count("增加跨目录共享能力") != 1:
            raise AssertionError(f"跨目录提交被重复收录：{preview_markdown}")

        output_file = temporary_path / "release notes with scope.md"
        exported = generate_cli(
            repo,
            environment,
            *scoped_options,
            "-o",
            str(output_file),
        )
        require_success(exported, "-o 目录范围导出")
        require_contains(exported.stdout, "发布说明已导出", "-o 目录范围导出")
        if not output_file.is_file():
            raise AssertionError("-o 未创建发布说明 Markdown 文件")
        file_markdown = output_file.read_text(encoding="utf-8")
        if file_markdown != preview_markdown:
            raise AssertionError("-o 文件与终端预览内容不一致")
        require_scope_annotations(file_markdown, "-o 目录范围导出")
        require_contains(file_markdown, "筛选类型：", "-o 目录范围导出")
        require_breaking_notices(file_markdown, "-o 目录范围导出")

        empty_output = temporary_path / "no matching path.md"
        empty = generate_cli(
            repo,
            environment,
            "--path",
            "components/not-present",
            "-o",
            str(empty_output),
        )
        if empty.returncode:
            raise AssertionError(
                f"无匹配目录应给出提示而非失败；"
                f"stdout={empty.stdout!r} stderr={empty.stderr!r}"
            )
        require_contains(empty.stdout, "目录筛选后 0 条", "无匹配目录导出摘要")
        if not empty_output.is_file():
            raise AssertionError("-o 应导出含无匹配提示的 Markdown 文件")
        empty_markdown = empty_output.read_text(encoding="utf-8")
        require_scope_annotations(empty_markdown, "无匹配目录导出")
        require_contains(
            empty_markdown,
            "指定目录范围内没有提交。",
            "无匹配目录导出",
        )
        for category in ("## 新增功能", "## 修复", "## 性能优化", "## 维护", "## 其他变更"):
            require_absent(empty_markdown, category, "无匹配目录导出")
        for excluded_hash in (
            alpha_hash,
            beta_hash,
            gamma_hash,
            maintenance_hash,
            cross_directory_hash,
            prefix_neighbor_hash,
            spaced_hash,
            out_of_range_hash,
        ):
            require_absent(empty_markdown, f"`{excluded_hash[:7]}`", "无匹配目录导出")

        unscoped_preview = generate_cli(repo, environment)
        require_success(unscoped_preview, "未指定目录的全仓库预览")
        unscoped_markdown = unscoped_preview.stdout
        require_scope_annotations(unscoped_markdown, "未指定目录的全仓库预览")
        require_contains(unscoped_markdown, "目录范围：整个仓库", "未指定目录的全仓库预览")
        for in_range_hash, context in (
            (alpha_hash, "Alpha 提交"),
            (beta_hash, "Beta 提交"),
            (gamma_hash, "Gamma 提交"),
            (maintenance_hash, "维护提交"),
            (cross_directory_hash, "跨目录提交"),
            (prefix_neighbor_hash, "相似前缀目录提交"),
            (spaced_hash, "带空格目录提交"),
        ):
            require_contains(unscoped_markdown, f"`{in_range_hash[:7]}`", f"全仓库预览：{context}")
        require_absent(unscoped_markdown, f"`{out_of_range_hash[:7]}`", "全仓库预览")
        require_absent(unscoped_markdown, "发布范围外", "全仓库预览")

        unscoped_output = temporary_path / "whole repository.md"
        unscoped_export = generate_cli(
            repo,
            environment,
            "-o",
            str(unscoped_output),
        )
        require_success(unscoped_export, "未指定目录的全仓库导出")
        require_contains(unscoped_export.stdout, "发布说明已导出", "未指定目录的全仓库导出")
        if not unscoped_output.is_file():
            raise AssertionError("未指定 --path 时未创建全仓库发布说明")
        unscoped_file_markdown = unscoped_output.read_text(encoding="utf-8")
        if unscoped_file_markdown != unscoped_markdown:
            raise AssertionError("未指定 --path 时导出文件与全仓库预览内容不一致")

        invalid_path = generate_cli(repo, environment, "--path", "")
        if invalid_path.returncode != 2:
            raise AssertionError(
                f"空目录参数应被拒绝而不能意外生成全仓库说明；"
                f"stdout={invalid_path.stdout!r} stderr={invalid_path.stderr!r}"
            )
        require_contains(invalid_path.stderr, "目录筛选路径不能为空。", "空目录参数错误提示")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"发布说明目录范围冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print(
        "发布说明目录范围冒烟验证通过：真实 generate CLI 的单目录、多目录去重、"
        "路径边界、含空格目录、版本范围、无匹配结果、未指定目录默认行为及预览导出均正确。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
