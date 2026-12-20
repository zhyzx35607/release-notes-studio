"""用临时真实 Git 历史验证网页范围、预览和 Markdown 下载。"""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
RELEASE_TITLE = "网页下载验收项目 v1.1"
IN_RANGE_SUBJECTS = ("feat: 新增批量导出", "fix: 修复下载文件名")
OUT_OF_RANGE_SUBJECT = "docs: 更新下个版本指南"


class Tee:
    def __init__(self, *streams) -> None:
        self.streams = streams

    def write(self, text: str) -> int:
        for stream in self.streams:
            stream.write(text)
            stream.flush()
        return len(text)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def run_command(arguments: list[str], *, cwd: Path, check: bool = True) -> str:
    print("$ " + " ".join(arguments))
    result = subprocess.run(
        arguments,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
    if check and result.returncode != 0:
        raise RuntimeError(f"命令退出码为 {result.returncode}：{' '.join(arguments)}")
    return result.stdout.strip()


def git(repo: Path, *arguments: str) -> str:
    return run_command(["git", *arguments], cwd=repo)


def commit_file(repo: Path, path: str, contents: str, subject: str) -> str:
    destination = repo / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(contents, encoding="utf-8")
    git(repo, "add", "--", path)
    git(repo, "commit", "-m", subject)
    return git(repo, "rev-parse", "HEAD")


def create_repository(repo: Path) -> dict[str, str]:
    repo.mkdir(parents=True)
    git(repo, "init", "--quiet", "--initial-branch=main")
    for key, value in {
        "user.name": "网页下载烟测维护者",
        "user.email": "release-web-download-smoke@example.invalid",
        "commit.gpgsign": "false",
    }.items():
        git(repo, "config", key, value)

    commit_file(repo, "README.md", "临时中文项目。\n", "chore: 初始化烟测项目")
    git(repo, "tag", FROM_TAG)
    first_hash = commit_file(
        repo,
        "src/export.py",
        "def export_items():\n    return '批量导出'\n",
        IN_RANGE_SUBJECTS[0],
    )
    second_hash = commit_file(
        repo,
        "src/download.py",
        "filename = '发布说明.md'\n",
        IN_RANGE_SUBJECTS[1],
    )
    git(repo, "tag", TO_TAG)
    commit_file(
        repo,
        "docs/next.md",
        "下一版本指南。\n",
        OUT_OF_RANGE_SUBJECT,
    )
    return {"first": first_hash, "second": second_hash}


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def start_server(repo: Path, evidence: Path) -> tuple[subprocess.Popen[bytes], str, Path]:
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    server_log = evidence / "web-server.log"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT), environment.get("PYTHONPATH", "")) if value
    )
    command = [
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
    ]
    print("启动正式网页入口：" + " ".join(command))
    with server_log.open("w", encoding="utf-8") as output:
        server = subprocess.Popen(
            command,
            cwd=ROOT,
            env=environment,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("正式网页服务提前退出。")
        try:
            with urlopen(base_url + "/commit-range-draft", timeout=1) as response:
                if response.status == 200:
                    print(f"正式网页入口可访问：{base_url}/commit-range-draft")
                    return server, base_url, server_log
        except OSError:
            time.sleep(0.05)
    server.terminate()
    server.wait(timeout=10)
    raise RuntimeError("正式网页服务未能启动。")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def run_browser(
    repo: Path,
    evidence: Path,
    base_url: str,
    commit_hashes: dict[str, str],
) -> dict[str, str]:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "需要 Playwright Python 包；请先安装 playwright 并配置 Chromium。"
        ) from error

    page_errors: list[str] = []
    console_errors: list[str] = []
    failed_requests: list[str] = []
    server_errors: list[str] = []
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    launch_options = {"executable_path": executable} if executable else {
        "channel": "chromium-headless-shell"
    }
    artifacts = evidence / "artifacts"
    artifacts.mkdir(exist_ok=True)
    screenshot_path = artifacts / "release-web-download-recovery.png"
    preview_path = artifacts / "网页预览原文.md"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**launch_options, headless=True)
        context = browser.new_context(
            viewport={"width": 1500, "height": 1050},
            locale="zh-CN",
            accept_downloads=True,
        )
        page = context.new_page()
        page.set_default_timeout(20_000)
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on(
            "requestfailed",
            lambda request: failed_requests.append(f"{request.url}: {request.failure}"),
        )
        page.on(
            "response",
            lambda response: server_errors.append(f"HTTP {response.status} {response.url}")
            if response.status >= 500
            else None,
        )
        try:
            page.goto(base_url + "/commit-range-draft", wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-ref").fill(FROM_TAG)
            page.locator("#to-ref").fill(TO_TAG)
            page.locator("#path-filter").fill("")
            page.locator("#title").fill(RELEASE_TITLE)

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/load")
            ) as load_event:
                page.locator("#load").click()
            load_response = load_event.value
            if not load_response.ok:
                raise AssertionError(f"读取 Git 提交范围失败：HTTP {load_response.status}。")
            entries = load_response.json().get("entries", [])
            loaded_hashes = {entry["hash"] for entry in entries}
            if loaded_hashes != set(commit_hashes.values()):
                raise AssertionError(
                    f"Git 范围提交不符：预期 {sorted(commit_hashes.values())}，"
                    f"实际 {sorted(loaded_hashes)}。"
                )
            print(f"Git 标签范围 {FROM_TAG}..{TO_TAG} 返回 {len(entries)} 条预期提交。")

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as preview_event:
                page.locator("#preview").click()
            preview_response = preview_event.value
            if not preview_response.ok:
                raise AssertionError(f"生成发布说明失败：HTTP {preview_response.status}。")
            preview_markdown = preview_response.json().get("markdown")
            if not isinstance(preview_markdown, str) or not preview_markdown.strip():
                raise AssertionError("网页没有生成非空 Markdown 发布说明。")
            preview_path.write_text(preview_markdown, encoding="utf-8")
            expect(page.locator("#markdown-output")).to_have_value(preview_markdown)
            for expected in (RELEASE_TITLE, "新增批量导出", "修复下载文件名"):
                if expected not in preview_markdown:
                    raise AssertionError(f"预览缺少预期中文内容：{expected}。")
            if OUT_OF_RANGE_SUBJECT in preview_markdown or "下个版本指南" in preview_markdown:
                raise AssertionError("预览包含目标标签之后的范围外提交。")
            expect(page.locator("#markdown-preview")).to_contain_text(RELEASE_TITLE)
            expect(page.locator("#markdown-preview")).to_contain_text("新增批量导出")

            with page.expect_download() as download_event:
                page.locator("#download").click()
            download = download_event.value
            download_path = artifacts / download.suggested_filename
            download.save_as(download_path)
            downloaded_markdown = download_path.read_text(encoding="utf-8")
            if downloaded_markdown != preview_markdown:
                raise AssertionError("实际下载文件与网页生成并展示的 Markdown 不一致。")
            page.screenshot(path=str(screenshot_path), full_page=True)

            if page_errors or console_errors or failed_requests or server_errors:
                raise AssertionError(
                    f"pageerror={page_errors}; console.error={console_errors}; "
                    f"failed requests={failed_requests}; HTTP 5xx={server_errors}"
                )
            print(f"下载文件已实际读取并与网页 Markdown 完全一致：{download_path}")
            print(f"浏览器验收截图：{screenshot_path}")
            return {
                "download": str(download_path),
                "preview": str(preview_path),
                "screenshot": str(screenshot_path),
                "preview_markdown": preview_markdown,
            }
        finally:
            context.close()
            browser.close()


def verify(evidence: Path) -> None:
    repo = evidence / "temporary-git-repository"
    commit_hashes = create_repository(repo)
    artifacts = evidence / "artifacts"
    artifacts.mkdir()
    bundle_path = artifacts / "temporary-git-repository.bundle"
    git(repo, "bundle", "create", str(bundle_path), "--all")
    git(repo, "bundle", "verify", str(bundle_path))
    server, base_url, server_log = start_server(repo, evidence)
    try:
        browser_result = run_browser(repo, evidence, base_url, commit_hashes)
    finally:
        stop_server(server)
        print("\n--- 正式网页服务完整日志 ---")
        print(server_log.read_text(encoding="utf-8", errors="replace"), end="")

    metadata = {
        "command": "python scripts/smoke_release_web_download_recovery.py",
        "source_commit": git(ROOT, "rev-parse", "HEAD"),
        "source_worktree_clean": not git(ROOT, "status", "--porcelain"),
        "repository": str(repo),
        "base_url": base_url,
        "from_ref": FROM_TAG,
        "to_ref": TO_TAG,
        "commit_hashes": commit_hashes,
        "git_bundle": str(bundle_path),
        "git_bundle_sha256": hashlib.sha256(bundle_path.read_bytes()).hexdigest(),
        "preview": browser_result["preview"],
        "preview_sha256": hashlib.sha256(
            Path(browser_result["preview"]).read_bytes()
        ).hexdigest(),
        "download": browser_result["download"],
        "download_sha256": hashlib.sha256(
            Path(browser_result["download"]).read_bytes()
        ).hexdigest(),
        "screenshot": browser_result["screenshot"],
        "download_matches_preview": True,
    }
    metadata_path = evidence / "verification.json"
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"验收元数据：{metadata_path}")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temporary_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(
        tempfile.mkdtemp(prefix="release-web-download-recovery-", dir=temporary_root)
    )
    log_path = evidence / "run.log"
    exit_path = evidence / "exit-code.txt"
    exit_code = 0
    with log_path.open("w", encoding="utf-8") as log_file:
        output = Tee(sys.stdout, log_file)
        with redirect_stdout(output), redirect_stderr(output):
            print(f"证据目录：{evidence}")
            print("验收入口：python scripts/smoke_release_web_download_recovery.py")
            try:
                verify(evidence)
                print("真实 Git 到网页预览和下载验收通过。")
            except Exception:
                traceback.print_exc()
                exit_code = 1
            print(f"退出码：{exit_code}")
    exit_path.write_text(f"{exit_code}\n", encoding="utf-8")
    print(f"完整验收日志：{log_path}")
    print(f"验收退出码：{exit_path}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
