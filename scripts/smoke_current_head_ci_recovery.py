#!/usr/bin/env python3
"""Verify that the web draft refresh recovers commits up to the current Git HEAD."""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
BASE_REF = "v1.0"
TARGET_REF = "v1.1"
BASE_SUBJECT = "chore: initialize smoke repository"
INITIAL_SUBJECTS = (
    "feat: current head recovery release item",
    "fix: current head recovery fix",
)
REFRESH_SUBJECTS = (
    "feat: current head recovery follow-up item",
    "fix: current head recovery follow-up fix",
)
TITLE = "Current Head CI Recovery"


def run_git(repo: Path, *arguments: str) -> str:
    environment = isolated_git_environment(repo)
    result = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"Git 命令失败：git {' '.join(arguments)}\n{detail}")
    return result.stdout.strip()


def isolated_git_environment(repo: Path) -> dict[str, str]:
    environment = os.environ.copy()
    ceiling = str(repo.parent.resolve())
    existing_ceilings = environment.get("GIT_CEILING_DIRECTORIES")
    environment["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(
        value for value in (existing_ceilings, ceiling) if value
    )
    return environment


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> tuple[list[str], str]:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "Current Head Recovery Smoke")
    run_git(repo, "config", "user.email", "current-head-smoke@example.invalid")
    commit(repo, "README.md", "Initial project state\n", BASE_SUBJECT)
    run_git(repo, "tag", BASE_REF)
    release_hashes = [
        commit(repo, f"release-{index}.txt", f"Current release item {index}\n", subject)
        for index, subject in enumerate(INITIAL_SUBJECTS, start=1)
    ]
    run_git(repo, "tag", TARGET_REF)
    return release_hashes, run_git(repo, "rev-parse", "HEAD")


def reserve_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def start_server(repo: Path, port: int) -> subprocess.Popen[bytes]:
    environment = isolated_git_environment(repo)
    python_path = [str(ROOT)]
    if environment.get("PYTHONPATH"):
        python_path.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(python_path)
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "web",
            "--repo",
            str(repo),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_for_server(process: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地网页服务在就绪前退出。")
        try:
            with urlopen(f"{base_url}/commit-range-draft", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("本地网页服务未能及时启动。")


def post_json(base_url: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        f"{base_url}{path}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=5) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise AssertionError(f"{path} 应返回 JSON 对象。")
    return result


def stop_server(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def verify_head_draft_generation() -> None:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    with tempfile.TemporaryDirectory(
        prefix="release-notes-current-head-smoke-",
        dir=temporary_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "repository"
        repo.mkdir()
        expected_initial_hashes, initial_head = make_repository(repo)

        port = reserve_port()
        base_url = f"http://127.0.0.1:{port}"
        server = start_server(repo, port)
        try:
            wait_for_server(server, base_url)
            with urlopen(f"{base_url}/commit-range-draft", timeout=5) as response:
                page = response.read().decode("utf-8")
            if "markdown-output" not in page:
                raise AssertionError("网页未提供发布说明 Markdown 预览区域。")

            invalid_repo = workspace / "not-a-git-repository"
            invalid_repo.mkdir()
            try:
                post_json(
                    base_url,
                    "/api/commit-range-draft/load",
                    {
                        "repo": str(invalid_repo),
                        "from_ref": "v1.0",
                        "to_ref": "v1.1",
                    },
                )
            except HTTPError as error:
                error_payload = json.load(error)
                if error.code != 400:
                    raise AssertionError("网页对无效 Git 仓库应返回 HTTP 400。") from error
            else:
                raise AssertionError("网页不应接受未初始化 Git 的目录。")
            error_message = error_payload.get("error")
            if not isinstance(error_message, str) or "无法读取 Git 仓库" not in error_message:
                raise AssertionError("网页未显示无效 Git 仓库的中文错误提示。")
            if "无法在仓库中解析版本" in error_message:
                raise AssertionError("无效 Git 仓库错误错误地来自父目录的版本标签。")

            loaded = post_json(
                base_url,
                "/api/commit-range-draft/load",
                {
                    "repo": str(repo),
                    "from_ref": BASE_REF,
                    "to_ref": TARGET_REF,
                    "title": TITLE,
                },
            )
            entries = loaded.get("entries")
            anchor_hash = loaded.get("anchor_hash")
            if anchor_hash != initial_head:
                raise AssertionError("加载固定版本范围时返回的锚点与 v1.1 提交不一致。")
            if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
                raise AssertionError("加载响应缺少草稿条目列表。")
            if [entry.get("hash") for entry in entries] != expected_initial_hashes:
                raise AssertionError("固定版本范围未按顺序包含 v1.0 到 v1.1 的全部提交。")
            if [entry.get("subject") for entry in entries] != list(INITIAL_SUBJECTS):
                raise AssertionError("加载的提交主题与临时 Git 历史不一致。")

            expected_refresh_hashes = [
                commit(repo, f"follow-up-{index}.txt", f"Follow-up item {index}\n", subject)
                for index, subject in enumerate(REFRESH_SUBJECTS, start=1)
            ]
            actual_head = run_git(repo, "rev-parse", "HEAD")
            refresh_payload = {
                "repo": str(repo),
                "from_ref": BASE_REF,
                "anchor_hash": anchor_hash,
            }
            refreshed = post_json(
                base_url,
                "/api/commit-range-draft/refresh",
                refresh_payload,
            )
            refresh_entries = refreshed.get("entries")
            if refreshed.get("anchor_hash") != anchor_hash:
                raise AssertionError("刷新新增提交时原始锚点发生变化。")
            if not isinstance(refresh_entries, list) or any(
                not isinstance(entry, dict) for entry in refresh_entries
            ):
                raise AssertionError("刷新响应缺少新增提交列表。")
            if [entry.get("hash") for entry in refresh_entries] != expected_refresh_hashes:
                raise AssertionError("刷新未按 Git 历史顺序返回两个新增提交。")
            if [entry.get("subject") for entry in refresh_entries] != list(REFRESH_SUBJECTS):
                raise AssertionError("刷新返回的新增提交主题与临时 Git 历史不一致。")
            if refreshed.get("head_hash") != actual_head:
                raise AssertionError("刷新响应的 head_hash 与真实 Git HEAD 不一致。")

            refreshed_again = post_json(
                base_url,
                "/api/commit-range-draft/refresh",
                {
                    **refresh_payload,
                    "anchor_hash": refreshed["head_hash"],
                },
            )
            if refreshed_again.get("anchor_hash") != refreshed["head_hash"]:
                raise AssertionError("再次刷新时锚点未保持为前次真实 HEAD。")
            if refreshed_again.get("head_hash") != actual_head:
                raise AssertionError("再次刷新响应的 head_hash 与真实 Git HEAD 不一致。")
            if refreshed_again.get("entries") != []:
                raise AssertionError("再次刷新应返回空新增提交列表。")

            preview = post_json(
                base_url,
                "/api/commit-range-draft/preview",
                {
                    "repo": str(repo),
                    "from_ref": BASE_REF,
                    "to_ref": refreshed["head_hash"],
                    "title": TITLE,
                    "entries": entries + refresh_entries,
                    "merge_duplicates": False,
                },
            )
            markdown = preview.get("markdown")
            if not isinstance(markdown, str):
                raise AssertionError("网页预览响应缺少生成的 Markdown。")
            if TITLE not in markdown:
                raise AssertionError("生成的发布说明未包含草稿标题。")
            for expected_title in (*INITIAL_SUBJECTS, *REFRESH_SUBJECTS):
                expected_title = expected_title.split(": ", 1)[1]
                if expected_title not in markdown:
                    raise AssertionError(f"生成的发布说明缺少当前 HEAD 提交内容 {expected_title!r}。")
            if BASE_SUBJECT in markdown:
                raise AssertionError("生成的发布说明错误包含起始标签之前的基线提交。")
        finally:
            stop_server(server)


def main() -> int:
    try:
        verify_head_draft_generation()
    except (AssertionError, OSError, RuntimeError, ValueError) as error:
        print(f"当前 HEAD 恢复冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("当前 HEAD 恢复冒烟验证通过：真实 Git 提交已通过网页 HTTP 生成发布说明。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
