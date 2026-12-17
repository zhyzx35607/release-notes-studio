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
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
BASE_REF = "v1.0"
BASE_SUBJECT = "chore: initialize smoke repository"
RELEASE_SUBJECTS = (
    "feat: current head recovery release item",
    "fix: current head recovery fix",
)
TITLE = "Current Head CI Recovery"


def run_git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"Git 命令失败：git {' '.join(arguments)}\n{detail}")
    return result.stdout.strip()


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
        for index, subject in enumerate(RELEASE_SUBJECTS, start=1)
    ]
    return release_hashes, run_git(repo, "rev-parse", "HEAD")


def reserve_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def start_server(repo: Path, port: int) -> subprocess.Popen[bytes]:
    environment = os.environ.copy()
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
    with tempfile.TemporaryDirectory(prefix="release-notes-current-head-smoke-") as temporary:
        workspace = Path(temporary)
        repo = workspace / "repository"
        repo.mkdir()
        expected_hashes, actual_head = make_repository(repo)

        port = reserve_port()
        base_url = f"http://127.0.0.1:{port}"
        server = start_server(repo, port)
        try:
            wait_for_server(server, base_url)
            with urlopen(f"{base_url}/commit-range-draft", timeout=5) as response:
                page = response.read().decode("utf-8")
            if "markdown-output" not in page:
                raise AssertionError("网页未提供发布说明 Markdown 预览区域。")

            loaded = post_json(
                base_url,
                "/api/commit-range-draft/load",
                {"repo": str(repo), "from_ref": BASE_REF, "to_ref": "HEAD", "title": TITLE},
            )
            entries = loaded.get("entries")
            if loaded.get("anchor_hash") != actual_head:
                raise AssertionError("加载 HEAD 范围时返回的锚点与真实 Git HEAD 不一致。")
            if not isinstance(entries, list):
                raise AssertionError("加载响应缺少草稿条目列表。")
            if [entry.get("hash") for entry in entries] != expected_hashes:
                raise AssertionError("HEAD 范围未包含真实 Git 历史中的全部发布提交。")
            if [entry.get("subject") for entry in entries] != list(RELEASE_SUBJECTS):
                raise AssertionError("加载的提交主题与临时 Git 历史不一致。")

            preview = post_json(
                base_url,
                "/api/commit-range-draft/preview",
                {
                    "repo": str(repo),
                    "from_ref": BASE_REF,
                    "to_ref": "HEAD",
                    "title": TITLE,
                    "entries": entries,
                    "merge_duplicates": False,
                },
            )
            markdown = preview.get("markdown")
            if not isinstance(markdown, str):
                raise AssertionError("网页预览响应缺少生成的 Markdown。")
            if TITLE not in markdown:
                raise AssertionError("生成的发布说明未包含草稿标题。")
            for expected_title in (
                "current head recovery release item",
                "current head recovery fix",
            ):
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
