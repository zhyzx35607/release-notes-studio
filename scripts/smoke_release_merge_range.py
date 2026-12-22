#!/usr/bin/env python3
"""在临时环境安装当前源码后，通过正式 CLI 验证含合并提交的 Git 版本范围。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"
MERGE_BODY = "来源：feature/report 分支\n此合并提交包含报表导出和中文标题修复。"


class RunRecorder:
    def __init__(self, workspace: Path, temporary_directory: Path) -> None:
        self.workspace = workspace
        self.temporary_directory = temporary_directory
        self.lines: list[str] = []

    def _safe(self, value: str) -> str:
        safe_value = (
            value.replace(str(self.temporary_directory), "$SMOKE_TMP")
            .replace(str(self.workspace), "$WORKSPACE")
            .replace(str(Path.home()), "$HOME")
        )
        return re.sub(r"\b[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "$EMAIL", safe_value)

    def record(
        self,
        command: list[str],
        cwd: Path,
        result: subprocess.CompletedProcess[str],
    ) -> None:
        safe_command = [self._safe(str(part)) for part in command]
        self.lines.extend(
            (
                f"$ (cd {self._safe(str(cwd))} && {json.dumps(safe_command, ensure_ascii=False)})",
                f"退出码：{result.returncode}",
            )
        )
        if result.stdout:
            self.lines.extend(("标准输出：", self._safe(result.stdout.rstrip())))
        if result.stderr:
            self.lines.extend(("标准错误：", self._safe(result.stderr.rstrip())))
        self.lines.append("")

    def write(self, artifact_directory: Path) -> None:
        artifact_directory.mkdir(parents=True, exist_ok=True)
        (artifact_directory / "run.log").write_text(
            self._safe("\n".join(self.lines).rstrip()) + "\n",
            encoding="utf-8",
        )


def run_command(
    command: list[str],
    *,
    cwd: Path,
    expected_returncode: int = 0,
    recorder: RunRecorder | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if recorder is not None:
        recorder.record(command, cwd, result)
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


def run_git(repo: Path, *arguments: str, recorder: RunRecorder | None = None) -> str:
    return run_command(["git", *arguments], cwd=repo, recorder=recorder).stdout.strip()


def commit(
    repo: Path,
    filename: str,
    content: str,
    subject: str,
    body: str = "",
    recorder: RunRecorder | None = None,
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename, recorder=recorder)
    command = ["commit", "-q", "-m", subject]
    if body:
        command.extend(("-m", body))
    run_git(repo, *command, recorder=recorder)
    return run_git(repo, "rev-parse", "HEAD", recorder=recorder)


def make_repository(repo: Path, recorder: RunRecorder) -> dict[str, str]:
    run_git(repo, "init", "-q", recorder=recorder)
    run_git(repo, "branch", "-M", "main", recorder=recorder)
    run_git(repo, "config", "user.name", "合并范围冒烟验证", recorder=recorder)
    run_git(repo, "config", "user.email", "merge-range-smoke@example.invalid", recorder=recorder)
    run_git(repo, "config", "commit.gpgsign", "false", recorder=recorder)
    run_git(repo, "config", "tag.gpgsign", "false", recorder=recorder)

    start_hash = commit(
        repo,
        "README.md",
        "合并范围示例。\n",
        "初始化合并历史示例",
        recorder=recorder,
    )
    run_git(repo, "tag", FROM_REF, recorder=recorder)

    main_hash = commit(
        repo,
        "src/preview.py",
        "def preview_range():\n    return []\n",
        "feat: 新增范围预览",
        recorder=recorder,
    )
    run_git(repo, "switch", "-q", "-c", "feature/report", recorder=recorder)
    feature_hash = commit(
        repo,
        "src/report.py",
        "def export_report():\n    return \"report.md\"\n",
        "feat: 增加报表导出",
        recorder=recorder,
    )
    fix_hash = commit(
        repo,
        "src/report.py",
        "def normalize_title(title):\n    return title.strip()\n",
        "fix: 修复中文标题处理",
        recorder=recorder,
    )

    run_git(repo, "switch", "-q", "main", recorder=recorder)
    main_fix_hash = commit(
        repo,
        "src/compatibility.py",
        "COMPATIBLE = True\n",
        "fix: 保持主线兼容",
        recorder=recorder,
    )
    run_git(
        repo,
        "merge",
        "--no-ff",
        "-m",
        "feat: 合并并行报表能力",
        "-m",
        MERGE_BODY,
        "feature/report",
        recorder=recorder,
    )
    merge_hash = run_git(repo, "rev-parse", "HEAD", recorder=recorder)
    run_git(repo, "tag", TO_REF, recorder=recorder)

    outside_hash = commit(
        repo,
        "src/next.py",
        "NEXT_VERSION = \"v1.2.0\"\n",
        "feat: v1.2 范围外更新",
        recorder=recorder,
    )
    run_git(repo, "tag", "v1.2.0", recorder=recorder)
    return {
        "start": start_hash,
        "main": main_hash,
        "feature": feature_hash,
        "fix": fix_hash,
        "main_fix": main_fix_hash,
        "merge": merge_hash,
        "outside": outside_hash,
    }


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def install_cli(temporary_directory: Path, recorder: RunRecorder) -> Path:
    """在临时虚拟环境中安装当前检出并返回生成的正式 CLI。"""
    virtual_environment = temporary_directory / "venv"
    run_command(
        [
            sys.executable,
            "-m",
            "venv",
            "--system-site-packages",
            "--without-pip",
            str(virtual_environment),
        ],
        cwd=ROOT,
        recorder=recorder,
    )

    python_name = "python.exe" if os.name == "nt" else "python"
    scripts_directory_name = "Scripts" if os.name == "nt" else "bin"
    virtual_environment_python = virtual_environment / scripts_directory_name / python_name
    if importlib.util.find_spec("pip") is not None:
        install_command = [
            sys.executable,
            "-m",
            "pip",
            "--python",
            str(virtual_environment_python),
            "install",
            "--no-deps",
            str(ROOT),
        ]
    else:
        uv_executable = shutil.which("uv")
        if uv_executable is None:
            raise RuntimeError(
                "当前 Python 没有 pip，且 PATH 中没有 uv，无法安装临时 CLI。"
            )
        install_command = [
            uv_executable,
            "pip",
            "install",
            "--python",
            str(virtual_environment_python),
            "--no-deps",
            str(ROOT),
        ]
    run_command(install_command, cwd=ROOT, recorder=recorder)
    executable = virtual_environment / scripts_directory_name / (
        "release-notes-studio.exe" if os.name == "nt" else "release-notes-studio"
    )
    if not executable.is_file():
        raise RuntimeError(f"临时虚拟环境未生成 release-notes-studio：{executable}")
    return executable


def smoke_test(artifact_directory: Path | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix="release-notes-merge-range-smoke-") as temporary:
        temporary_directory = Path(temporary)
        recorder = RunRecorder(ROOT, temporary_directory)
        preview_text: str | None = None
        markdown_text: str | None = None
        verification: dict[str, object] | None = None
        try:
            executable = install_cli(temporary_directory, recorder)
            repo = temporary_directory / "repository"
            repo.mkdir()
            markdown_path = temporary_directory / "发布说明-v1.1.0.md"
            hashes = make_repository(repo, recorder)

            preview_result = run_command(
                [
                    str(executable),
                    "draft-range",
                    FROM_REF,
                    TO_REF,
                    "--repo",
                    str(repo),
                    "--preview",
                ],
                cwd=ROOT,
                recorder=recorder,
            )
            preview_text = preview_result.stdout
            preview = json.loads(preview_text)
            commits = preview["commits"]
            preview_hashes = [commit_entry["hash"] for commit_entry in commits]
            require(preview["from_hash"] == hashes["start"], "预览起始引用解析结果不正确")
            require(preview["to_hash"] == hashes["merge"], "预览目标引用解析结果不正确")
            require(len(preview_hashes) == len(set(preview_hashes)), "预览中同一提交出现多次")

            expected_hashes = {
                hashes["main"],
                hashes["feature"],
                hashes["fix"],
                hashes["main_fix"],
                hashes["merge"],
            }
            require(
                set(preview_hashes) == expected_hashes,
                "预览提交范围不正确，未完整覆盖主线、分支和合并提交，或包含了边界外提交",
            )
            require(hashes["start"] not in preview_hashes, "预览包含了起始标签提交")
            require(hashes["outside"] not in preview_hashes, "预览包含了目标标签之后的提交")

            entries_by_hash = {entry["hash"]: entry for entry in commits}
            ordinary_hashes = {
                hashes["main"],
                hashes["main_fix"],
                hashes["feature"],
                hashes["fix"],
            }
            require(
                all(entries_by_hash[commit_hash]["is_merge"] is False for commit_hash in ordinary_hashes),
                "普通提交或分支提交被错误标记为合并提交",
            )

            merge_entries = [entry for entry in commits if entry["hash"] == hashes["merge"]]
            require(len(merge_entries) == 1, "预览缺少唯一的目标合并提交")
            merge_entry = merge_entries[0]
            require(merge_entry["is_merge"] is True, "预览未将目标提交标记为合并提交")
            require(merge_entry["body"] == MERGE_BODY, "预览未保留合并提交原始正文")

            export_result = run_command(
                [
                    str(executable),
                    "draft-range",
                    FROM_REF,
                    TO_REF,
                    "--repo",
                    str(repo),
                    "--output",
                    str(markdown_path),
                ],
                cwd=ROOT,
                recorder=recorder,
            )
            markdown_text = markdown_path.read_text(encoding="utf-8")
            for commit_hash in expected_hashes:
                require(
                    markdown_text.count(commit_hash) == 1,
                    f"Markdown 中范围内提交 {commit_hash} 未恰好出现一次",
                )
            require(hashes["start"] not in markdown_text, "Markdown 包含起始标签提交")
            require(hashes["outside"] not in markdown_text, "Markdown 包含目标标签之后的提交")
            require("合并并行报表能力" in markdown_text, "Markdown 未生成目标合并提交条目")
            verification = {
                "from_ref": FROM_REF,
                "from_hash": hashes["start"],
                "to_ref": TO_REF,
                "to_hash": hashes["merge"],
                "expected_commit_hashes": sorted(expected_hashes),
                "preview_commit_hashes": preview_hashes,
                "preview_exit_code": preview_result.returncode,
                "export_exit_code": export_result.returncode,
                "commit_classification": {
                    "ordinary_main": {
                        "hash": hashes["main"],
                        "included": hashes["main"] in entries_by_hash,
                        "is_merge": entries_by_hash[hashes["main"]]["is_merge"],
                    },
                    "ordinary_main_follow_up": {
                        "hash": hashes["main_fix"],
                        "included": hashes["main_fix"] in entries_by_hash,
                        "is_merge": entries_by_hash[hashes["main_fix"]]["is_merge"],
                    },
                    "feature_branch": {
                        "hash": hashes["feature"],
                        "included": hashes["feature"] in entries_by_hash,
                        "is_merge": entries_by_hash[hashes["feature"]]["is_merge"],
                    },
                    "feature_branch_follow_up": {
                        "hash": hashes["fix"],
                        "included": hashes["fix"] in entries_by_hash,
                        "is_merge": entries_by_hash[hashes["fix"]]["is_merge"],
                    },
                    "merge": {
                        "hash": hashes["merge"],
                        "included": hashes["merge"] in entries_by_hash,
                        "is_merge": merge_entry["is_merge"],
                    },
                    "outside_range": {
                        "hash": hashes["outside"],
                        "included": hashes["outside"] in entries_by_hash,
                        "is_merge": None,
                    },
                },
                "markdown_occurrences": {
                    commit_hash: markdown_text.count(commit_hash)
                    for commit_hash in sorted(expected_hashes)
                },
                "start_hash_excluded": hashes["start"] not in preview_hashes,
                "after_target_hash_excluded": hashes["outside"] not in preview_hashes,
                "merge_commit_included_once": preview_hashes.count(hashes["merge"]) == 1,
            }
            recorder.lines.append("验证结果：通过；预览与 Markdown 的提交集合完整且无重复。")
        except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
            recorder.lines.append(f"验证结果：失败；{recorder._safe(str(error))}")
            raise
        finally:
            if artifact_directory is not None:
                recorder.write(artifact_directory)
                if preview_text is not None:
                    (artifact_directory / "preview.json").write_text(preview_text, encoding="utf-8")
                if markdown_text is not None:
                    (artifact_directory / "release-notes-v1.1.0.md").write_text(
                        markdown_text,
                        encoding="utf-8",
                    )
                if verification is not None:
                    (artifact_directory / "verification.json").write_text(
                        json.dumps(verification, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )


def main() -> int:
    parser = argparse.ArgumentParser(description="在临时合并历史中验证正式 CLI 的范围预览与 Markdown 导出。")
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        help="可选：保留完整命令日志、预览 JSON、生成的 Markdown 和核验结果",
    )
    args = parser.parse_args()
    try:
        smoke_test(args.artifact_dir)
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"合并历史版本范围冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("合并历史版本范围冒烟验证通过：预览提交唯一，范围边界和 Markdown 均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
