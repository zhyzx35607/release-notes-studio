"""用真实 Git 范围草稿验证未匹配提交审阅入口。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run_git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def create_commit(repo: Path, filename: str, subject: str) -> str:
    (repo / filename).write_text(f"{subject}\n", encoding="utf-8")
    run_git(repo, "add", filename)
    run_git(repo, "commit", "-qm", subject)
    return run_git(repo, "rev-parse", "HEAD")


def run_cli(arguments: list[str], environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
    )


def main() -> int:
    configured_tmpdir = os.environ.get("TMPDIR")
    temporary_root = (
        Path(configured_tmpdir) if configured_tmpdir else Path(tempfile.gettempdir())
    )
    if not temporary_root.is_dir():
        temporary_root = Path(tempfile.gettempdir())
    with tempfile.TemporaryDirectory(
        prefix="release-commit-review-smoke-", dir=temporary_root
    ) as temporary:
        temporary_path = Path(temporary)
        repo = temporary_path / "repository"
        repo.mkdir()
        run_git(repo, "init", "-q")
        run_git(repo, "config", "user.name", "提交审阅冒烟测试")
        run_git(repo, "config", "user.email", "release-commit-review-smoke")

        create_commit(repo, "README.md", "初始化项目")
        run_git(repo, "tag", "v1.0")
        included_subject = "支持范围草稿功能"
        included_hash = create_commit(repo, "included.txt", included_subject)
        unmatched_subject = "保留未匹配提交清单"
        unmatched_hash = create_commit(repo, "unmatched.txt", unmatched_subject)
        run_git(repo, "tag", "v2.0")

        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
        )

        draft_path = temporary_path / "release-scope.md"
        generated = run_cli(
            [
                "draft-range",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--hide",
                unmatched_hash,
                "--output",
                str(draft_path),
            ],
            environment,
        )
        if generated.returncode != 0:
            raise AssertionError(
                "生成范围草稿失败，退出码 "
                f"{generated.returncode}\nstdout:\n{generated.stdout}\nstderr:\n{generated.stderr}"
            )

        original_draft = draft_path.read_bytes()
        draft_markdown = original_draft.decode("utf-8")
        if included_hash not in draft_markdown or unmatched_hash in draft_markdown:
            raise AssertionError(
                "测试草稿未能只保留预期提交，无法验证未匹配结果。\n"
                f"草稿内容：\n{draft_markdown}"
            )

        reviewed = run_cli(
            [
                "draft-range",
                "v1.0",
                "v2.0",
                "--repo",
                str(repo),
                "--preview-unmatched",
                "--draft-file",
                str(draft_path),
            ],
            environment,
        )
        if reviewed.returncode != 0:
            raise AssertionError(
                "未匹配提交审阅失败，退出码 "
                f"{reviewed.returncode}\nstdout:\n{reviewed.stdout}\nstderr:\n{reviewed.stderr}"
            )
        try:
            result = json.loads(reviewed.stdout)
        except json.JSONDecodeError as error:
            raise AssertionError(
                f"未匹配提交审阅没有输出有效 JSON：{reviewed.stdout!r}"
            ) from error

        unmatched = result.get("unmatched_commits") if isinstance(result, dict) else None
        if not isinstance(unmatched, list) or len(unmatched) != 1:
            raise AssertionError(f"未匹配提交清单不符合预期：{result!r}")
        item = unmatched[0]
        expected = {
            "hash": unmatched_hash,
            "short_hash": unmatched_hash[:7],
            "subject": unmatched_subject,
        }
        if not isinstance(item, dict) or any(item.get(key) != value for key, value in expected.items()):
            raise AssertionError(f"未匹配提交的哈希或主题不正确：{item!r}，预期 {expected!r}")
        if draft_path.read_bytes() != original_draft:
            raise AssertionError("未匹配提交审阅改写了现有范围草稿")

        print(
            "未匹配提交审阅冒烟验证通过：真实 Git 范围、完整哈希、主题及草稿只读行为均正确。"
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError, AssertionError) as error:
        print(f"未匹配提交审阅冒烟验证失败：{error}", file=sys.stderr)
        raise SystemExit(1)
