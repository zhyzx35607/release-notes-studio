#!/usr/bin/env python3
"""从源码构建安装产物，验证相对仓库与输出路径的真实 CLI 导出。"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import TextIO


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from smoke_release_first_run import (  # noqa: E402
    CommandRunner,
    assert_repository_unchanged,
    build_command,
    clean_environment,
    copy_clean_source,
    repository_snapshot,
    tree_snapshot,
    venv_python,
    verify_artifacts,
)


def create_repository(repo: Path, runner: CommandRunner) -> dict[str, str]:
    repo.mkdir(parents=True)
    runner.git(repo, "init", "-q")
    runner.git(repo, "config", "user.name", "相对路径导出冒烟验证")
    runner.git(repo, "config", "user.email", "path-export-smoke@example.invalid")
    runner.git(repo, "config", "commit.gpgsign", "false")
    runner.git(repo, "config", "tag.gpgsign", "false")
    runner.git(
        repo,
        "remote",
        "add",
        "origin",
        "https://github.com/example/path-export-smoke.git",
    )

    readme = repo / "README.md"

    def commit(
        subject: str,
        *,
        body: str = "",
        content: str | None = None,
        allow_empty: bool = False,
    ) -> str:
        if content is not None:
            readme.write_text(content, encoding="utf-8")
            runner.git(repo, "add", "--", "README.md")
        arguments = ["commit", "-q"]
        if allow_empty:
            arguments.append("--allow-empty")
        arguments.extend(("-m", subject))
        if body:
            arguments.extend(("-m", body))
        runner.git(repo, *arguments)
        return runner.git(repo, "rev-parse", "HEAD")

    legacy_hash = commit("feat: 旧版本导出", content="旧版本功能\n")
    runner.git(repo, "tag", "版本-1.0")
    original_hash = commit("feat: 添加导出功能", content="旧版本功能\n新导出功能\n")
    exact_revert_hash = commit(
        'Revert "feat: 添加导出功能"',
        body=f"This reverts commit {original_hash}.",
        allow_empty=True,
    )
    ambiguous_revert_hash = commit(
        "Revert: 撤销来源待核对",
        body="This reverts a change without a complete hash.",
        allow_empty=True,
    )
    out_of_range_revert_hash = commit(
        'Revert "feat: 旧版本导出"',
        body=f"This reverts commit {legacy_hash}.",
        allow_empty=True,
    )
    runner.git(repo, "tag", "版本-2.0")
    return {
        "legacy": legacy_hash,
        "original": original_hash,
        "exact_revert": exact_revert_hash,
        "ambiguous_revert": ambiguous_revert_hash,
        "out_of_range_revert": out_of_range_revert_hash,
    }


def verify_export(
    runner: CommandRunner,
    *,
    repo: Path,
    output: Path,
    title: str,
    hashes: dict[str, str],
    expected_history: list[str],
    expected_range: list[str],
) -> None:
    history = [
        tuple(line.split("\t", 1))
        for line in runner.git(repo, "log", "--reverse", "--format=%H%x09%s", "HEAD").splitlines()
    ]
    commits = [
        tuple(line.split("\t", 1))
        for line in runner.git(
            repo,
            "log",
            "--reverse",
            "--format=%H%x09%s",
            "版本-1.0..版本-2.0",
        ).splitlines()
    ]
    if [subject for _, subject in history] != expected_history:
        raise AssertionError("临时 Git 仓库的实际历史与预期提交不同。")
    if [subject for _, subject in commits] != expected_range:
        raise AssertionError("中文标签范围没有包含预期提交。")

    markdown = output.read_text(encoding="utf-8")
    runner.log.write(f"\n生成的 Markdown {output}\n{markdown}\n")
    runner.log.flush()
    if not markdown.startswith(f"# {title}\n"):
        raise AssertionError("导出的 Markdown 缺少预期标题。")
    if "原始 Git 提交范围：版本-1.0..版本-2.0（不含起点，含终点）" not in markdown:
        raise AssertionError("导出的 Markdown 没有记录准确的 Git 标签范围。")

    included_hashes = {commit_hash for commit_hash, _ in commits}
    for commit_hash, subject in commits:
        if subject not in markdown:
            raise AssertionError(f"Markdown 缺少范围内提交 {subject!r}")
        commit_url = f"https://github.com/example/path-export-smoke/commit/{commit_hash}"
        if f"[{commit_hash[:7]}]({commit_url})" not in markdown:
            raise AssertionError(f"Markdown 缺少提交来源链接 {subject!r}")
    for commit_hash, subject in history:
        if commit_hash not in included_hashes and subject in markdown:
            commit_url = (
                f"https://github.com/example/path-export-smoke/commit/{commit_hash}"
            )
            release_entry = f"- {subject} ([{commit_hash[:7]}]({commit_url}))"
            if release_entry in markdown:
                raise AssertionError(f"Markdown 将范围外提交列为发布条目 {subject!r}")

    original_url = (
        f"https://github.com/example/path-export-smoke/commit/{hashes['original']}"
    )
    revert_url = (
        f"https://github.com/example/path-export-smoke/commit/{hashes['exact_revert']}"
    )
    if (
        f"对应原始提交：[{hashes['original'][:7]}]({original_url})" not in markdown
        or f"关联的撤销提交：[{hashes['exact_revert'][:7]}]({revert_url})" not in markdown
    ):
        raise AssertionError("Markdown 缺少已确认撤销关系的来源标注。")
    if "Revert: 撤销来源待核对" not in markdown:
        raise AssertionError("Markdown 隐藏了无法确认目标的撤销提交。")
    review_url = (
        f"https://github.com/example/path-export-smoke/commit/"
        f"{hashes['out_of_range_revert']}"
    )
    if (
        "## 撤销提交待人工审阅" not in markdown
        or "撤回了较早变更" not in markdown
        or f"`{hashes['legacy']}` 不在本次发布范围内" not in markdown
        or f"[{hashes['out_of_range_revert'][:7]}]({review_url})" not in markdown
    ):
        raise AssertionError("Markdown 缺少范围外撤销目标的人工审阅标注或来源链接。")


def smoke_test(workspace: Path, log: TextIO) -> None:
    environment = clean_environment(workspace)
    runner = CommandRunner(environment, log)
    source = workspace / "clean source"
    invocation = workspace / "启动 目录 中文"
    invocation.mkdir()
    copy_clean_source(source, runner)

    artifacts = workspace / "artifacts"
    runner.run(build_command(environment, artifacts, source), cwd=invocation)
    wheel, _, _ = verify_artifacts(source, artifacts)
    source_snapshot = tree_snapshot(source)

    runtime = workspace / "runtime environment"
    runner.run([sys.executable, "-m", "venv", str(runtime)], cwd=invocation)
    python = venv_python(runtime)
    runner.run([str(python), "-m", "pip", "install", str(wheel)], cwd=invocation)
    environment = environment.copy()
    environment["VIRTUAL_ENV"] = str(runtime)
    environment["PATH"] = os.pathsep.join(
        (str(python.parent), environment.get("PATH", ""))
    )
    runner = CommandRunner(environment, log)
    executable = shutil.which("release-notes-studio", path=str(python.parent))
    if executable is None:
        raise AssertionError("安裝產物沒有建立 release-notes-studio 命令入口。")

    repository_argument = Path("项目 空格") / "发布仓库 中文"
    output_argument = Path("导出 结果") / "版本说明 中文.md"
    repo = invocation / repository_argument
    output = invocation / output_argument
    hashes = create_repository(repo, runner)
    if invocation.resolve() == repo.resolve() or repository_argument.is_absolute():
        raise AssertionError("CLI 工作目录必须与仓库目录不同，且 --repo 必须为相对路径。")
    if output_argument.is_absolute() or output.is_relative_to(repo):
        raise AssertionError("--output 必须是相对于 CLI 工作目录的仓库外路径。")

    expected_history = [
        "feat: 旧版本导出",
        "feat: 添加导出功能",
        'Revert "feat: 添加导出功能"',
        "Revert: 撤销来源待核对",
        'Revert "feat: 旧版本导出"',
    ]
    expected_range = expected_history[1:]
    snapshot = repository_snapshot(repo, runner)
    title = "相对路径发布说明 验证版"
    runner.run(
        [
            executable,
            "generate",
            "版本-1.0",
            "版本-2.0",
            "--repo",
            repository_argument.as_posix(),
            "--title",
            title,
            "--output",
            output_argument.as_posix(),
        ],
        cwd=invocation,
    )
    if not output.is_file():
        raise AssertionError("相对 --output 没有在 CLI 启动目录下生成文件。")
    verify_export(
        runner,
        repo=repo,
        output=output,
        title=title,
        hashes=hashes,
        expected_history=expected_history,
        expected_range=expected_range,
    )
    assert_repository_unchanged(repo, runner, snapshot)
    if tree_snapshot(source) != source_snapshot:
        raise AssertionError("调用已安装 CLI 后构建源码快照发生变化。")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temporary_root.mkdir(parents=True, exist_ok=True)
    log_directory = Path(
        tempfile.mkdtemp(prefix="release-notes-path-export-", dir=temporary_root)
    )
    log_path = log_directory / "smoke.log"
    print(f"完整安装与运行日志保存在 {log_path}", flush=True)
    try:
        with log_path.open("w", encoding="utf-8") as log:
            workspace = Path(tempfile.mkdtemp(prefix="work-", dir=log_directory)).resolve()
            smoke_test(workspace, log)
    except (
        AssertionError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        subprocess.SubprocessError,
    ) as error:
        print(
            f"安装路径导出冒烟验证失败，{error}\n完整日志保存在 {log_path}",
            file=sys.stderr,
        )
        return 1
    print("安装路径导出冒烟验证通过，已验证相对仓库路径、相对输出路径、Git 范围与撤销来源。")
    print(f"完整安装与运行日志及生成的 Markdown 正文保存在 {log_path}")
    print(f"安装环境、测试仓库与导出文件保存在 {workspace}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
