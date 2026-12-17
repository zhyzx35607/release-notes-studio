#!/usr/bin/env python3
"""Smoke-test draft-range preview and --output-file with a temporary Git repo."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str], *, cwd: Path, environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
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


def run_git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, message: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", message)


def require_success(result: subprocess.CompletedProcess[str], context: str) -> None:
    if result.returncode != 0:
        raise AssertionError(
            f"{context} returned {result.returncode}:\n{result.stdout}{result.stderr}"
        )


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(prefix="release-notes-changelog-file-smoke-") as temporary:
        temporary_path = Path(temporary)
        repo = temporary_path / "repository"
        repo.mkdir()
        run_git(repo, "init", "-q")
        run_git(repo, "config", "user.name", "CHANGELOG 文件冒烟验证")
        run_git(repo, "config", "user.email", "changelog-file-smoke@example.invalid")
        run_git(repo, "config", "commit.gpgsign", "false")
        run_git(repo, "config", "tag.gpgsign", "false")
        commit(repo, "README.md", "临时冒烟验证仓库。\n", "初始化临时冒烟仓库")
        run_git(repo, "tag", "v1.0.0")
        commit(repo, "src/export.py", "def export_notes(): pass\n", "新增版本说明导出功能")
        run_git(repo, "tag", "v1.1.0")

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        base_command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "draft-range",
            "v1.0.0",
            "v1.1.0",
            "--repo",
            str(repo),
            "--title",
            "1.1.0 版本说明草稿",
        ]

        preview = run(base_command, cwd=ROOT, environment=environment)
        require_success(preview, "Terminal preview")
        markdown = preview.stdout
        if not markdown.startswith("# 1.1.0 版本说明草稿\n"):
            raise AssertionError("Terminal preview did not contain the expected Markdown title")
        if "新增版本说明导出功能" not in markdown:
            raise AssertionError("Terminal preview omitted the tagged release change")

        output_file = temporary_path / "editable-release-notes.md"
        if output_file.exists():
            raise AssertionError("Output fixture unexpectedly exists before export")
        exported = run(
            [*base_command, "--output-file", str(output_file)],
            cwd=ROOT,
            environment=environment,
        )
        require_success(exported, "--output-file export")
        if not output_file.is_file():
            raise AssertionError("--output-file did not create a regular Markdown file")
        file_markdown = output_file.read_text(encoding="utf-8")
        if file_markdown != markdown:
            raise AssertionError("Exported Markdown differs from the terminal preview")

        edited_markdown = file_markdown.replace("新增版本说明导出功能", "人工修订版本说明", 1)
        output_file.write_text(edited_markdown, encoding="utf-8")
        if output_file.read_text(encoding="utf-8") != edited_markdown:
            raise AssertionError("Exported Markdown could not be edited and read back")

        blocked_parent = temporary_path / "not-a-directory"
        blocked_parent.write_text("This path is a file, not a directory.\n", encoding="utf-8")
        invalid_output = blocked_parent / "release-notes.md"
        invalid = run(
            [*base_command, "--output-file", str(invalid_output)],
            cwd=ROOT,
            environment=environment,
        )
        if invalid.returncode == 0:
            raise AssertionError("Invalid output destination unexpectedly succeeded")
        if "错误：" not in invalid.stderr or str(blocked_parent) not in invalid.stderr:
            raise AssertionError(f"Invalid destination error is unclear: {invalid.stderr!r}")
        if invalid_output.exists():
            raise AssertionError("Invalid destination unexpectedly produced an output file")

        empty_output = temporary_path / "empty-range.md"
        empty = run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v1.1.0",
                "v1.1.0",
                "--repo",
                str(repo),
                "--output-file",
                str(empty_output),
            ],
            cwd=ROOT,
            environment=environment,
        )
        require_success(empty, "Empty tag range")
        if "没有提交" not in empty.stderr or "未生成草稿" not in empty.stderr:
            raise AssertionError(f"Empty-range message is unclear: {empty.stderr!r}")
        if empty_output.exists():
            raise AssertionError("Empty tag range unexpectedly produced an output file")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"CHANGELOG 文件冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("CHANGELOG 文件冒烟验证通过：预览与导出一致，可编辑；无效目标及空范围未生成文件。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
