"""使用真实 Git 仓库和 Chromium 验证提交来源筛选、编辑与原稿保留。"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
SOURCE_TAG = "v1.1"
NEXT_TAG = "v1.2"
SOURCE_SUBJECT = "feat: 支持按来源目录筛选"
DOCS_SUBJECT = "docs: 补充来源筛选指南"
NEXT_DOCS_SUBJECT = "docs: 更新迁移指南"
SOURCE_TITLE = "支持按来源目录筛选"
NEXT_DOCS_TITLE = "更新迁移指南"
SOURCE_BODY = (
    "Add source-aware release review.\n\n"
    "This body spans multiple lines before its compatibility note.\n\n"
    "BREAKING CHANGE: Consumers must provide an explicit source path."
)
MANUAL_NOTE = "\n## 人工来源审阅\n\n- 已核对生成原稿与对应提交来源。\n"


def run_command(arguments: list[str], *, cwd: Path = ROOT) -> str:
    result = subprocess.run(
        arguments,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def git(repo: Path, *arguments: str) -> str:
    return run_command(["git", *arguments], cwd=repo)


def commit_files(
    repo: Path,
    files: tuple[tuple[str, str], ...],
    subject: str,
    body: str = "",
) -> str:
    for filename, contents in files:
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(contents, encoding="utf-8")
    git(repo, "add", "--", *(filename for filename, _ in files))
    arguments = ["commit", "--quiet", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    git(repo, *arguments)
    return git(repo, "rev-parse", "HEAD")


def create_repository(repo: Path) -> dict[str, str]:
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main")
    for key, value in {
        "user.name": "来源审阅烟测",
        "user.email": "source-review-smoke@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        git(repo, "config", key, value)
    git(repo, "remote", "add", "origin", "https://github.com/source-review/smoke.git")

    commit_files(repo, (("README.md", "来源审阅烟测项目。\n"),), "chore: 初始化烟测项目")
    git(repo, "tag", FROM_TAG)
    source_hash = commit_files(
        repo,
        (("src/export.py", "def export_items(source):\n    return source\n"),),
        SOURCE_SUBJECT,
        SOURCE_BODY,
    )
    docs_hash = commit_files(
        repo,
        (("docs/source-review.md", "# 来源筛选指南\n\n选择要审阅的目录。\n"),),
        DOCS_SUBJECT,
    )
    git(repo, "tag", SOURCE_TAG)
    next_docs_hash = commit_files(
        repo,
        (
            ("docs/migration.md", "# 迁移指南\n\n提供新的来源路径。\n"),
            ("src/future.py", "def future_export():\n    return None\n"),
        ),
        NEXT_DOCS_SUBJECT,
    )
    git(repo, "tag", NEXT_TAG)
    return {"source": source_hash, "docs": docs_hash, "next_docs": next_docs_hash}


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def start_server(
    repo: Path,
    environment: dict[str, str],
    server_log: Path,
) -> tuple[subprocess.Popen[bytes], str]:
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    with server_log.open("w", encoding="utf-8") as output:
        server = subprocess.Popen(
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
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(f"网页服务提前退出；详见 {server_log}。")
        try:
            with urlopen(f"{base_url}/commit-range-draft", timeout=1):
                return server, base_url
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    raise RuntimeError(f"网页服务未能启动；详见 {server_log}。")


def start_browser(playwright):
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    launch_options = (
        {"executable_path": executable}
        if executable
        else {"channel": "chromium-headless-shell"}
    )
    try:
        browser = playwright.chromium.launch(**launch_options, headless=True)
    except Exception as error:
        browser_source = (
            f"PLAYWRIGHT_CHROMIUM_EXECUTABLE={executable}"
            if executable
            else "Playwright chromium-headless-shell"
        )
        raise RuntimeError(
            f"无法启动 Chromium（{browser_source}）。请配置可用浏览器；烟测不会自动安装浏览器。\n{error}"
        ) from error
    context = browser.new_context(
        viewport={"width": 1500, "height": 1050},
        locale="zh-CN",
        accept_downloads=True,
    )
    page = context.new_page()
    page.set_default_timeout(20_000)
    return browser, context, page


def load_scope(page, expect, hashes: set[str], from_ref: str, to_ref: str, path: str) -> dict:
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/load")
    ) as load_event:
        page.locator("#load").click()
    response = load_event.value
    if not response.ok:
        raise AssertionError(f"读取提交范围失败：HTTP {response.status}。")
    request = response.request.post_data_json
    if (
        request.get("from_ref") != from_ref
        or request.get("to_ref") != to_ref
        or request.get("path", "") != path
    ):
        raise AssertionError("提交范围或目录筛选没有随读取请求发送。")
    loaded = response.json()
    entries = loaded.get("entries", [])
    actual_hashes = {entry.get("hash") for entry in entries}
    if actual_hashes != hashes:
        raise AssertionError(
            f"读取提交来源不正确：预期 {sorted(hashes)}，实际 {sorted(actual_hashes)}。"
        )
    expect(page.locator("#entry-list article.entry")).to_have_count(len(hashes))
    return loaded


def run_browser(
    repo: Path,
    hashes: dict[str, str],
    base_url: str,
    artifacts: Path,
    downloaded_file: Path,
) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "需要 Playwright Python 包；请先安装项目环境中的 playwright。"
        ) from error

    page_errors: list[str] = []
    console_errors: list[str] = []
    failed_requests: list[str] = []
    http_errors: list[str] = []
    with sync_playwright() as playwright:
        browser, context, page = start_browser(playwright)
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
            lambda response: http_errors.append(f"HTTP {response.status} {response.url}")
            if response.status >= 400
            else None,
        )
        try:
            page.goto(f"{base_url}/commit-range-draft", wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-ref").fill(FROM_TAG)
            page.locator("#to-ref").fill(SOURCE_TAG)
            page.locator("#path-filter").fill("")
            page.locator("#title").fill("来源审阅 v1.1")

            complete_range = load_scope(
                page,
                expect,
                {hashes["source"], hashes["docs"]},
                FROM_TAG,
                SOURCE_TAG,
                "",
            )
            entries = {entry["hash"]: entry for entry in complete_range["entries"]}
            if hashes["source"] not in entries or hashes["next_docs"] in entries:
                raise AssertionError("标签范围包含了边界之外的提交，或遗漏了范围内来源提交。")
            if entries[hashes["source"]].get("breaking_change") is not True:
                raise AssertionError("多行提交正文后续行中的 BREAKING CHANGE 未被识别。")
            if entries[hashes["docs"]].get("hidden") is not True:
                raise AssertionError("文档维护提交未按默认规则隐藏。")
            logging.info("验证完成：标签边界正确，后续行 BREAKING CHANGE 已识别。")

            page.locator("#path-filter").fill("src")
            source_range = load_scope(
                page,
                expect,
                {hashes["source"]},
                FROM_TAG,
                SOURCE_TAG,
                "src",
            )
            source_entry = source_range["entries"][0]
            if source_entry.get("breaking_change") is not True:
                raise AssertionError("src 路径筛选结果没有保留破坏性变更标记。")
            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as preview_event:
                page.locator("#preview").click()
            preview_response = preview_event.value
            if not preview_response.ok:
                raise AssertionError(f"生成 Markdown 失败：HTTP {preview_response.status}。")
            generated_markdown = preview_response.json().get("markdown")
            if not isinstance(generated_markdown, str):
                raise AssertionError("预览响应没有返回 Markdown 文本。")
            expect(page.locator("#markdown-output")).to_have_value(generated_markdown)
            if SOURCE_TITLE not in generated_markdown or DOCS_SUBJECT in generated_markdown:
                raise AssertionError("目录筛选后的 Markdown 未隔离来源提交。")
            edited_markdown = generated_markdown + MANUAL_NOTE
            page.locator("#markdown-output").fill(edited_markdown)
            expect(page.locator("#markdown-preview")).to_contain_text("人工来源审阅")
            logging.info("验证完成：src 来源已生成 Markdown，人工编辑可见。")

            page.locator("#from-ref").fill(SOURCE_TAG)
            page.locator("#to-ref").fill(NEXT_TAG)
            page.locator("#path-filter").fill("docs")
            page.locator("#title").fill("文档审阅 v1.2")
            later_range = load_scope(
                page,
                expect,
                {hashes["next_docs"]},
                SOURCE_TAG,
                NEXT_TAG,
                "docs",
            )
            if NEXT_DOCS_SUBJECT not in later_range["entries"][0].get("subject", ""):
                raise AssertionError("切换后的 docs 路径没有返回预期的后续提交。")
            expect(page.locator("#markdown-output")).to_have_value(edited_markdown)
            logging.info("验证完成：切换范围与 docs 来源后，人工 Markdown 原稿仍完整保留。")

            page.screenshot(path=artifacts / "source-review.png", full_page=True)
            with page.expect_download() as download_event:
                page.locator("#download").click()
            download_event.value.save_as(downloaded_file)
            downloaded_bytes = downloaded_file.read_bytes()
            expected_bytes = edited_markdown.encode("utf-8")
            if downloaded_bytes != expected_bytes:
                raise AssertionError("下载文件字节与编辑器当前 Markdown 内容不一致。")
            logging.info("验证完成：下载文件与当前 Markdown 按 UTF-8 字节完全一致。")

            page.goto(f"{base_url}/", wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-tag").fill(FROM_TAG)
            page.locator("#to-tag").fill(SOURCE_TAG)
            with page.expect_response(
                lambda response: response.url.endswith("/api/commits")
                and response.request.method == "POST"
            ) as candidates_event:
                page.locator("#generate").click()
            candidates_response = candidates_event.value
            if not candidates_response.ok:
                raise AssertionError(f"编辑页读取候选提交失败：HTTP {candidates_response.status}。")
            expect(page.locator("#commit-selection")).to_be_visible()
            expect(page.locator("#candidate-list")).to_contain_text(SOURCE_SUBJECT)
            expect(page.locator("#candidate-list")).to_contain_text(DOCS_SUBJECT)

            with page.expect_response(
                lambda response: response.url.endswith("/api/changed-files")
                and response.request.method == "POST"
            ) as changed_files_event:
                page.locator("#confirm-selection").click()
            changed_files_response = changed_files_event.value
            if not changed_files_response.ok:
                raise AssertionError(f"编辑页读取变更文件失败：HTTP {changed_files_response.status}。")
            expect(page.locator("#workspace")).to_be_visible()
            page.locator("#view-files").click()
            expect(page.locator("#changed-files")).to_contain_text("docs/source-review.md")
            expect(page.locator("#changed-files")).to_contain_text("src/export.py")

            source_commit = page.locator("#changed-files .file-commit").filter(
                has_text=SOURCE_SUBJECT
            )
            source_details = source_commit.locator("details")
            expect(source_details.locator("summary")).to_have_text("查看提交原文")
            source_details.locator("summary").click()
            expect(source_commit.locator(".file-commit-body")).to_have_text(SOURCE_BODY)
            logging.info("验证完成：编辑页按文件列出来源，并可展开完整多行提交原文。")

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.method == "POST"
                and response.request.post_data_json.get("release_draft") is True
            ) as release_preview_event:
                page.locator("#release-draft-generate").click()
            release_preview_response = release_preview_event.value
            if not release_preview_response.ok:
                raise AssertionError(
                    f"编辑页生成 Release 草稿失败：HTTP {release_preview_response.status}。"
                )
            release_editor = page.locator("#release-draft-markdown")
            expect(release_editor).not_to_have_value("")
            generated_release_markdown = release_editor.input_value()
            edited_release_markdown = generated_release_markdown + MANUAL_NOTE
            release_editor.fill(edited_release_markdown)
            page.locator("#view-commits").click()
            page.locator("#view-files").click()
            expect(release_editor).to_have_value(edited_release_markdown)
            expect(source_commit.locator(".file-commit-body")).to_have_text(SOURCE_BODY)
            logging.info("验证完成：切换来源视图及展开正文后，Release 人工编辑仍保留。")

            with page.expect_download() as release_download_event:
                page.locator("#release-draft-download").click()
            release_download_event.value.save_as(downloaded_file)
            if downloaded_file.read_bytes() != edited_release_markdown.encode("utf-8"):
                raise AssertionError("Release 下载文件字节与编辑器当前 Markdown 内容不一致。")
            logging.info("验证完成：Release 下载内容与编辑器当前内容按 UTF-8 字节完全一致。")
            page.screenshot(path=artifacts / "release-editor-source-review.png", full_page=True)

            if page_errors or console_errors or failed_requests or http_errors:
                raise AssertionError(
                    f"pageerror={page_errors}; console.error={console_errors}; "
                    f"failed requests={failed_requests}; HTTP errors={http_errors}"
                )
        finally:
            context.close()
            browser.close()


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temporary_root.mkdir(parents=True, exist_ok=True)
    temporary_root = temporary_root.resolve()
    artifacts = Path(
        tempfile.mkdtemp(prefix="release-source-review-smoke-", dir=temporary_root)
    )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(artifacts / "run.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )
    logging.info("来源审阅烟测产物目录：%s", artifacts)
    server = None
    try:
        with tempfile.TemporaryDirectory(
            prefix="release-source-review-repo-", dir=temporary_root
        ) as temporary:
            workspace = Path(temporary)
            repo = workspace / "repository"
            hashes = create_repository(repo)
            logging.info("临时真实 Git 仓库已创建：%s", repo)
            server, base_url = start_server(repo, cli_environment(), artifacts / "server.log")
            logging.info("网页服务已启动：%s", base_url)
            try:
                run_browser(
                    repo,
                    hashes,
                    base_url,
                    artifacts,
                    workspace / "downloaded.md",
                )
            finally:
                stop_server(server)
                server = None
        logging.info("浏览器截图：%s", artifacts / "source-review.png")
        logging.info("来源审阅烟测通过。")
        return 0
    except Exception:
        logging.exception("来源审阅烟测失败；网页服务日志：%s", artifacts / "server.log")
        return 1
    finally:
        if server is not None:
            stop_server(server)
        logging.info("运行日志：%s", artifacts / "run.log")


if __name__ == "__main__":
    raise SystemExit(main())
