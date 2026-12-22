"""通过合成 Git 仓库验证 CHANGELOG 分类筛选和 Markdown 导出。"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "section_filter"


def run(
    command: list[str], *, cwd: Path, environment: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def require_success(result: subprocess.CompletedProcess[str], label: str) -> None:
    if result.returncode != 0:
        raise AssertionError(
            f"{label} failed ({result.returncode}):\n{result.stdout}{result.stderr}"
        )


def smoke_test() -> None:
    with tempfile.TemporaryDirectory(
        prefix="release-section-filter-",
        dir=os.environ.get("TMPDIR"),
    ) as temporary:
        repo = Path(temporary) / "synthetic-repository"
        repo.mkdir()
        shutil.copyfile(EXAMPLE / "CHANGELOG.md", repo / "CHANGELOG.md")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "合成烟测仓库"], cwd=repo, check=True)
        subprocess.run(
            ["git", "config", "user.email", "section-filter-smoke@example.invalid"],
            cwd=repo,
            check=True,
        )
        subprocess.run(["git", "add", "CHANGELOG.md"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "添加合成更新日志"], cwd=repo, check=True)

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "changelog-filter",
            "--from-version",
            "v2.0.0",
            "--to-version",
            "1.5.0",
            "--section",
            "Added",
            "--section",
            "Fixed",
        ]
        preview = run(command, cwd=repo, environment=environment)
        require_success(preview, "终端预览")
        expected = (EXAMPLE / "filtered.md").read_text(encoding="utf-8")
        if preview.stdout != expected:
            raise AssertionError("终端预览与预期筛选 Markdown 不一致")

        output = repo / "filtered.md"
        exported = run(
            [*command, "--output", str(output)], cwd=repo, environment=environment
        )
        require_success(exported, "Markdown 导出")
        if not output.is_file() or output.read_text(encoding="utf-8") != expected:
            raise AssertionError("导出文件与预期筛选 Markdown 不一致")

        no_match_command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "changelog-filter",
            "--from-version",
            "1.0.0",
            "--to-version",
            "1.0.0",
            "--section",
            "Security",
        ]
        no_match_output = repo / "no-match.md"
        unmatched = run(
            [*no_match_command, "--output", str(no_match_output)],
            cwd=repo,
            environment=environment,
        )
        require_success(unmatched, "无匹配结果")
        if "没有匹配" not in unmatched.stderr or no_match_output.exists():
            raise AssertionError("无匹配结果应给出提示且不创建导出文件")

        existing_output = repo / "existing.md"
        existing_output.write_text("保留原文件\n", encoding="utf-8")
        no_overwrite = run(
            [*no_match_command, "--output", str(existing_output)],
            cwd=repo,
            environment=environment,
        )
        require_success(no_overwrite, "保护已有文件")
        if existing_output.read_text(encoding="utf-8") != "保留原文件\n":
            raise AssertionError("无匹配结果覆盖了已有导出文件")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError) as error:
        print(f"发布说明分类筛选冒烟验证失败：{error}", file=sys.stderr)
        return 1
    print("发布说明分类筛选冒烟验证通过：版本范围、预览、Markdown 导出和无匹配保护正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
