#!/usr/bin/env python3
"""Smoke-test saving and exporting both audience drafts from a real Git range."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "v1.0.0"
TO_REF = "v1.1.0"
TITLE = "受众版本烟测项目 v1.1 发布说明"
RELEASE_DATE = "2026-12-16"
FEATURE_SUBJECT = "feat: 新增状态筛选"
INTERNAL_SUBJECT = "refactor: 拆分 renderer 模块"


def run_command(command: list[str], *, cwd: Path, environment: dict[str, str]) -> str:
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
    if result.returncode:
        details = [f"Command failed with exit code {result.returncode}: {command!r}"]
        if result.stdout:
            details.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"stderr:\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result.stdout


def run_git(repo: Path, *arguments: str, environment: dict[str, str]) -> str:
    return run_command(["git", "-C", str(repo), *arguments], cwd=ROOT, environment=environment).strip()


def commit(
    repo: Path,
    filename: str,
    content: str,
    subject: str,
    *,
    environment: dict[str, str],
) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename, environment=environment)
    run_git(repo, "commit", "-q", "-m", subject, environment=environment)


def create_repository(repo: Path, environment: dict[str, str]) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q", environment=environment)
    for key, value in {
        "user.name": "受众版本烟测",
        "user.email": "audience-variants-smoke@example.invalid",
        "commit.gpgsign": "false",
    }.items():
        run_git(repo, "config", key, value, environment=environment)

    commit(repo, "README.md", "临时烟测项目。\n", "chore: 初始化烟测项目", environment=environment)
    run_git(repo, "tag", FROM_REF, environment=environment)
    commit(
        repo,
        "src/filter.py",
        "def filter_by_status(items):\n    return items\n",
        FEATURE_SUBJECT,
        environment=environment,
    )
    commit(
        repo,
        "src/renderer.py",
        "def render_release(items):\n    return items\n",
        INTERNAL_SUBJECT,
        environment=environment,
    )
    run_git(repo, "tag", TO_REF, environment=environment)


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run_audiences(
    repo: Path,
    workspace: Path,
    environment: dict[str, str],
    *arguments: str,
) -> str:
    return run_command(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "audiences",
            FROM_REF,
            TO_REF,
            "--repo",
            str(repo),
            "--project",
            "受众版本烟测项目",
            "--title",
            TITLE,
            "--date",
            RELEASE_DATE,
            "--workspace",
            str(workspace),
            *arguments,
        ],
        cwd=ROOT,
        environment=environment,
    )


def smoke_test() -> None:
    environment = cli_environment()
    with tempfile.TemporaryDirectory(prefix="audience-variants-smoke-") as temporary:
        root = Path(temporary)
        repo = root / "sample-project"
        workspace = root / "saved-draft"
        export_dir = root / "exports"
        create_repository(repo, environment)

        run_audiences(repo, workspace, environment)
        draft_path = workspace / "draft.json"
        original_draft = draft_path.read_bytes()
        original_markdowns = {
            audience: (workspace / f"{audience}.md").read_bytes()
            for audience in ("user", "developer")
        }
        state = json.loads(original_draft)
        if set(state.get("markdowns", {})) != {"user", "developer"}:
            raise AssertionError("Saved draft does not contain both audience variants.")

        output = run_audiences(
            repo,
            workspace,
            environment,
            "--preview",
            "both",
            "--export-dir",
            str(export_dir),
        )
        if draft_path.read_bytes() != original_draft:
            raise AssertionError("Export changed the original saved draft JSON.")

        markdowns = {
            audience: (export_dir / f"{audience}.md").read_text(encoding="utf-8")
            for audience in ("user", "developer")
        }
        for audience, markdown in markdowns.items():
            if (workspace / f"{audience}.md").read_bytes() != original_markdowns[audience]:
                raise AssertionError(f"Export changed the saved {audience} draft.")
            if markdown.encode("utf-8") != original_markdowns[audience]:
                raise AssertionError(f"Exported {audience} draft differs from its saved source.")
            if TITLE not in markdown or "新增状态筛选" not in markdown:
                raise AssertionError(f"Exported {audience} draft is missing expected release content.")
            if markdown not in output:
                raise AssertionError(f"CLI preview did not include the exported {audience} draft.")
        if markdowns["user"] == markdowns["developer"]:
            raise AssertionError("User and developer exports should be distinct.")
        if "renderer 模块" in markdowns["user"]:
            raise AssertionError("User export unexpectedly includes the internal refactor.")
        if "renderer 模块" not in markdowns["developer"]:
            raise AssertionError("Developer export is missing the internal refactor.")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Audience-variant smoke test failed: {error}", file=sys.stderr)
        return 1

    print("Audience-variant save and export smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
