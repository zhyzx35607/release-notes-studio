#!/usr/bin/env python3
"""以临时 Git 仓库冒烟验证发布说明变更分类的 CLI 与 Web 输出。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
RULES = [{"pattern": "安全漏洞", "category": "安全更新"}]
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


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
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
    if result.returncode:
        raise AssertionError(
            f"命令 {command!r} 预期成功，实际退出码为 {result.returncode}；"
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
    return result


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
    return run_command(["git", *arguments], cwd=repo, environment=environment).stdout.strip()


def commit(
    repo: Path,
    environment: dict[str, str],
    subject: str,
    index: int,
) -> str:
    filename = f"src/变更-{index}.txt"
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(f"中文变更记录 {index}\n", encoding="utf-8")
    run_git(repo, environment, "add", "--", filename)
    run_git(repo, environment, "commit", "-q", "-m", subject)
    return run_git(repo, environment, "rev-parse", "HEAD")


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少 {expected!r}：{text}")


def require_absent(text: str, unexpected: str, context: str) -> None:
    if unexpected in text:
        raise AssertionError(f"{context}不应包含 {unexpected!r}：{text}")


def make_repository(repo: Path, environment: dict[str, str]) -> dict[str, str]:
    run_git(repo, environment, "init", "-q")
    run_git(repo, environment, "config", "user.name", "变更分类冒烟验证")
    run_git(repo, environment, "config", "user.email", "change-categories@example.invalid")
    run_git(repo, environment, "config", "commit.gpgsign", "false")

    commit(repo, environment, "初始化变更分类冒烟仓库", 0)
    run_git(repo, environment, "tag", "v1.0")
    hashes = {
        "feature": commit(repo, environment, "feat: 新增批量导出功能", 1),
        "fix": commit(repo, environment, "fix: 修复导出路径错误", 2),
        "performance": commit(repo, environment, "perf: 提升导出速度", 3),
        "maintenance": commit(repo, environment, "chore: 更新依赖清单", 4),
        "custom": commit(repo, environment, "chore: 修复安全漏洞", 5),
        "other": commit(repo, environment, "记录发布演练过程", 6),
        "unknown_type": commit(repo, environment, "unknown: 保留外部集成说明", 7),
        "breaking": commit(repo, environment, "feat(api)!: 移除旧版导出接口", 8),
    }
    run_git(repo, environment, "tag", "v1.1")
    hashes["outside"] = commit(repo, environment, "feat: 新增范围外功能", 9)
    return hashes


def verify_cli(
    repo: Path,
    hashes: dict[str, str],
    rules_path: Path,
    environment: dict[str, str],
) -> None:
    result = run_command(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "draft-range",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
            "--rules",
            str(rules_path),
        ],
        cwd=ROOT,
        environment=environment,
    )
    markdown = result.stdout
    for category, title, key in (
        ("新增功能", "新增批量导出功能", "feature"),
        ("修复", "修复导出路径错误", "fix"),
        ("性能优化", "提升导出速度", "performance"),
        ("维护", "更新依赖清单", "maintenance"),
        ("安全更新", "修复安全漏洞", "custom"),
        ("其他变更", "记录发布演练过程", "other"),
        ("其他变更", "unknown: 保留外部集成说明", "unknown_type"),
        ("新增功能", "移除旧版导出接口", "breaking"),
    ):
        require_contains(markdown, f"## {category}", "draft-range 分类")
        require_contains(
            markdown,
            f"- {title}（提交：`{hashes[key]}`）",
            "draft-range 提交说明",
        )
    require_absent(markdown, "初始化变更分类冒烟仓库", "draft-range 范围")
    require_absent(markdown, "新增范围外功能", "draft-range 范围")
    require_absent(markdown, hashes["outside"], "draft-range 范围")

    generated = run_command(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "generate",
            "v1.0",
            "v1.1",
            "--repo",
            str(repo),
            "--rules",
            str(rules_path),
        ],
        cwd=ROOT,
        environment=environment,
    )
    for category, title in (
        ("新增功能", "新增批量导出功能"),
        ("修复", "修复导出路径错误"),
        ("性能优化", "提升导出速度"),
        ("维护", "更新依赖清单"),
        ("安全更新", "修复安全漏洞"),
        ("其他变更", "记录发布演练过程"),
        ("其他变更", "保留外部集成说明"),
        ("新增功能", "移除旧版导出接口"),
    ):
        require_contains(generated.stdout, f"## {category}", "generate 分类")
        require_contains(generated.stdout, title, "generate 提交说明")
    require_contains(generated.stdout, "标记：破坏性变更", "generate 破坏性变更")


def fetch_release_draft(base_url: str, payload: dict[str, object]) -> dict[str, object]:
    request = Request(
        f"{base_url}/api/release-draft",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=8) as response:
        if response.status != 200:
            raise AssertionError(f"Release 草稿 API 返回 HTTP {response.status}")
        return json.load(response)


def verify_web(
    repo: Path,
    hashes: dict[str, str],
    environment: dict[str, str],
    temporary: Path,
) -> None:
    host = "127.0.0.1"
    with socket.socket() as probe:
        probe.bind((host, 0))
        port = probe.getsockname()[1]
    base_url = f"http://{host}:{port}"
    log_path = temporary / "web.log"
    server: subprocess.Popen[bytes] | None = None

    with log_path.open("wb") as server_log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "release_notes_studio",
                "web",
                "--repo",
                str(repo),
                "--host",
                host,
                "--port",
                str(port),
            ],
            cwd=ROOT,
            env=environment,
            stdout=server_log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 8
            while True:
                if server.poll() is not None:
                    server_log.flush()
                    details = log_path.read_text(encoding="utf-8", errors="replace")
                    raise AssertionError(f"网页服务提前退出：{details}")
                try:
                    with urlopen(base_url, timeout=1) as response:
                        if response.status != 200:
                            raise AssertionError(f"网页首页返回 HTTP {response.status}")
                        if "text/html" not in response.headers.get("Content-Type", ""):
                            raise AssertionError("网页首页未返回 HTML 内容")
                        page = response.read().decode("utf-8")
                        break
                except URLError:
                    if time.monotonic() >= deadline:
                        server_log.flush()
                        details = log_path.read_text(encoding="utf-8", errors="replace")
                        raise AssertionError(f"网页服务未在时限内启动：{details}")
                    time.sleep(0.05)

            require_contains(page, "<title>发布说明工作台</title>", "Web 首页")
            payload: dict[str, object] = {
                "repo": str(repo),
                "from_ref": "v1.0",
                "to_ref": "v1.1",
                "rules": RULES,
            }
            result = fetch_release_draft(base_url, payload)
            if result.get("candidate_count") != 8 or result.get("included_commit_count") != 8:
                raise AssertionError(f"Release 草稿提交计数不符：{result!r}")

            draft = result.get("draft")
            if not isinstance(draft, dict):
                raise AssertionError(f"Release 草稿 API 未返回草稿对象：{result!r}")
            release_items = draft.get("release_items")
            if not isinstance(release_items, list):
                raise AssertionError(f"Release 草稿未返回变更条目：{draft!r}")
            expected_categories = {
                hashes["feature"]: "新增功能",
                hashes["fix"]: "修复",
                hashes["performance"]: "性能优化",
                hashes["maintenance"]: "维护",
                hashes["custom"]: "安全更新",
                hashes["other"]: "其他变更",
                hashes["unknown_type"]: "其他变更",
                hashes["breaking"]: "新增功能",
            }
            actual_categories = {
                str(item.get("hash")): item.get("category")
                for item in release_items
                if isinstance(item, dict)
            }
            if actual_categories != expected_categories:
                raise AssertionError(
                    f"Release 草稿分类不符：预期 {expected_categories!r}，实际 {actual_categories!r}"
                )
            actual_breaking_changes = {
                str(item.get("hash")): item.get("breaking_change") is True
                for item in release_items
                if isinstance(item, dict)
            }
            expected_breaking_changes = {
                commit_hash: commit_hash == hashes["breaking"]
                for commit_hash in expected_categories
            }
            if actual_breaking_changes != expected_breaking_changes:
                raise AssertionError(
                    "Release 草稿破坏性变更标记不符："
                    f"预期 {expected_breaking_changes!r}，实际 {actual_breaking_changes!r}"
                )

            markdown = result.get("markdown")
            if not isinstance(markdown, str):
                raise AssertionError(f"Release 草稿 API 未返回 Markdown：{result!r}")
            for category, title in (
                ("新增功能", "新增批量导出功能"),
                ("修复", "修复导出路径错误"),
                ("性能优化", "提升导出速度"),
                ("维护", "更新依赖清单"),
                ("安全更新", "修复安全漏洞"),
                ("其他变更", "记录发布演练过程"),
                ("其他变更", "unknown: 保留外部集成说明"),
                ("新增功能", "移除旧版导出接口"),
            ):
                require_contains(markdown, f"### {category}", "Web Release Markdown 分类")
                require_contains(markdown, title, "Web Release Markdown 条目")
            require_contains(markdown, "### 破坏性变更", "Web Release 破坏性变更 Markdown")
            require_contains(markdown, "移除旧版导出接口", "Web Release 破坏性变更 Markdown")
            require_contains(markdown, "### 迁移步骤", "Web Release 破坏性变更 Markdown")
            require_absent(markdown, "新增范围外功能", "Web Release Markdown 范围")
            require_absent(markdown, hashes["outside"], "Web Release Markdown 范围")
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def smoke_test() -> None:
    environment = isolated_environment()
    source_head_before = run_git(ROOT, environment, "rev-parse", "HEAD")
    source_status_before = run_git(
        ROOT,
        environment,
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
    )
    with tempfile.TemporaryDirectory(
        prefix="release-change-categories-",
        dir=tempfile.gettempdir(),
    ) as temporary_name:
        temporary = Path(temporary_name)
        repo = temporary / "repository"
        repo.mkdir()
        hashes = make_repository(repo, environment)
        rules_path = temporary / "rules.json"
        rules_path.write_text(json.dumps(RULES, ensure_ascii=False), encoding="utf-8")

        verify_cli(repo, hashes, rules_path, environment)
        verify_web(repo, hashes, environment, temporary)

    source_status_after = run_git(
        ROOT,
        environment,
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
    )
    source_head_after = run_git(ROOT, environment, "rev-parse", "HEAD")
    if source_head_after != source_head_before:
        raise AssertionError(
            "冒烟验证改变了源仓库 HEAD："
            f"运行前={source_head_before!r}，运行后={source_head_after!r}"
        )
    if source_status_after != source_status_before:
        raise AssertionError(
            "冒烟验证改变了源仓库 Git 状态："
            f"运行前={source_status_before!r}，运行后={source_status_after!r}"
        )


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"变更分类冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print(
        "变更分类冒烟验证通过：CLI 与 Web 的默认、自定义、未知类型、其他及破坏性变更分类正确；"
        "源仓库 HEAD 与 Git 状态均未改变。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
