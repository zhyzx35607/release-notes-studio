"""用临时 Git 标签验证提交范围草稿、引用保留和安全写入。"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    with tempfile.TemporaryDirectory() as temporary_directory:
        temporary_path = Path(temporary_directory)
        repo = temporary_path / "repository"
        repo.mkdir()

        def git(*args: str) -> str:
            result = subprocess.run(
                ["git", *args], cwd=repo, check=True, capture_output=True, text=True
            )
            return result.stdout.strip()

        def commit(message: str) -> str:
            (repo / "记录.md").write_text(message + "\n", encoding="utf-8")
            git("add", "记录.md")
            git("commit", "-qm", message)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        git("config", "user.name", "测试发布者")
        git("config", "user.email", "smoke@release-notes.invalid")
        commit("初始化项目")
        git("tag", "v1.0")
        first_hash = commit("feat: 新增范围导出")
        second_hash = commit("feat: 新增范围导出（续）")
        git("tag", "v2.0")
        commit("此提交不在目标版本范围内")

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            (str(ROOT), environment.get("PYTHONPATH", ""))
        ).rstrip(os.pathsep)
        output = temporary_path / "发布说明.md"
        command = [
            sys.executable,
            "-m",
            "release_notes_studio",
            "draft-range",
            "v1.0",
            "v2.0",
            "--repo",
            str(repo),
            "--entry",
            f"{first_hash}=统一的范围导出",
            "--entry",
            f"{second_hash}=统一的范围导出",
            "--category",
            f"{first_hash}=新增功能",
            "--category",
            f"{second_hash}=新增功能",
            "--merge-duplicates",
            "--output",
            str(output),
        ]
        generated = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True
        )
        assert generated.returncode == 0, generated.stderr
        markdown = output.read_text(encoding="utf-8")
        assert "## 新增功能" in markdown
        assert markdown.count("- 统一的范围导出") == 1
        assert f"`{first_hash}`" in markdown
        assert f"`{second_hash}`" in markdown
        assert "此提交不在目标版本范围内" not in markdown

        original = temporary_path / "已有草稿.md"
        original.write_text("原有草稿内容\n", encoding="utf-8")
        refused = subprocess.run(
            [*command[:-1], str(original)],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )
        assert refused.returncode == 2
        assert "草稿文件已存在，未覆盖" in refused.stderr
        assert original.read_text(encoding="utf-8") == "原有草稿内容\n"

        empty = subprocess.run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "v2.0",
                "v2.0",
                "--repo",
                str(repo),
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )
        assert empty.returncode == 0, empty.stderr
        assert "没有提交，未生成草稿" in empty.stderr

        invalid = subprocess.run(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "draft-range",
                "不存在的版本",
                "v2.0",
                "--repo",
                str(repo),
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
        )
        assert invalid.returncode == 2
        assert "无法在仓库中解析版本" in invalid.stderr

        print("提交范围草稿冒烟验证通过：标签范围、分类、完整提交引用及安全写入均正确。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
