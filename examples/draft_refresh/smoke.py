"""通过真实浏览器验证提交范围草稿的增量更新。"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

try:
    from playwright.sync_api import Page, expect, sync_playwright
except ImportError as error:
    raise SystemExit(
        "Playwright is required; install it with `python3 -m pip install playwright`."
    ) from error


ROOT = Path(__file__).resolve().parents[2]
BASELINE_REF = "v1.0"
DRAFT_REF = "v1.1"
EDITED_SUBJECT = "fix: 安全处理格式异常的凭据"
HIDDEN_SUBJECT = "feat: 添加待隐藏条目"
DUPLICATE_SUBJECT = "feat: 新增发布摘要"
SELECTED_NEW_SUBJECT = "feat: 新增刷新状态提示"
UNSELECTED_NEW_SUBJECT = "fix: 修复刷新时序问题"
EDITED_TITLE = "人工润色：凭据异常场景的安全兜底"


def run_git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", filename)
    run_git(repo, "commit", "-q", "-m", subject)


def make_repository(repo: Path) -> None:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "Draft Refresh Smoke")
    run_git(repo, "config", "user.email", "draft-refresh@example.invalid")
    commit(repo, "base.txt", "初始版本\n", "初始化示例仓库")
    run_git(repo, "tag", BASELINE_REF)
    commit(repo, "feature-one.txt", "第一项\n", DUPLICATE_SUBJECT)
    commit(repo, "feature-two.txt", "第二项\n", DUPLICATE_SUBJECT)
    commit(repo, "credentials.txt", "安全\n", EDITED_SUBJECT)
    commit(repo, "private.txt", "私有\n", HIDDEN_SUBJECT)
    run_git(repo, "tag", DRAFT_REF)


def reserve_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for_server(process: subprocess.Popen[bytes], base_url: str, log_path: Path) -> None:
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"网页服务提前退出，请检查日志：{log_path}")
        try:
            with urlopen(f"{base_url}/api/config", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"网页服务未能启动，请检查日志：{log_path}")


def entry_card(page: Page, subject: str):
    card = page.locator("#entry-list .entry").filter(has_text=subject)
    expect(card).to_have_count(1)
    return card


def click_refresh(page: Page, base_url: str) -> None:
    refresh = page.locator("#refresh")
    if not refresh.count():
        refresh = page.get_by_role("button", name=re.compile(r"刷新|新增提交|检查更新"))
    expect(refresh).to_have_count(1)
    with page.expect_response(
        lambda response: response.url == f"{base_url}/api/commit-range-draft/refresh"
        and response.status == 200
    ):
        refresh.click()


def commit_checkbox(page: Page, subject: str):
    entry = page.locator("#new-entry-list .new-entry").filter(has_text=subject)
    expect(entry).to_have_count(1)
    checkbox = entry.locator('input[type="checkbox"]')
    expect(checkbox).to_have_count(1)
    return checkbox


def apply_refresh_selection(page: Page) -> None:
    apply_button = page.locator("#add-selected")
    expect(apply_button).to_have_count(1)
    if apply_button.is_enabled():
        apply_button.click()


def verify_preserved_state(page: Page) -> None:
    edited = entry_card(page, EDITED_SUBJECT)
    expect(edited.locator('[data-field="title"]')).to_have_value(EDITED_TITLE)
    expect(edited.locator('[data-field="category"]')).to_have_value("新增功能")
    expect(entry_card(page, HIDDEN_SUBJECT).locator('[data-field="hidden"]')).to_be_checked()
    expect(page.locator("#merge-duplicates")).to_be_checked()


def run_browser_flow(base_url: str, workdir: Path, screenshot_path: Path) -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    server_errors: list[str] = []
    markdown_download = workdir / "draft-refresh.md"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(
            accept_downloads=True,
            viewport={"width": 1440, "height": 1000},
        )
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "response",
            lambda response: server_errors.append(f"{response.status} {response.url}")
            if response.status >= 500
            else None,
        )

        page.goto(f"{base_url}/commit-range-draft", wait_until="domcontentloaded")
        repo = workdir / "repository"
        page.locator("#repo").wait_for()
        page.locator("#repo").fill(str(repo))
        page.locator("#from-ref").fill(BASELINE_REF)
        page.locator("#to-ref").fill(DRAFT_REF)
        page.locator("#title").fill("v1.1 Release Notes")
        page.locator("#load").click()
        expect(page.locator("#editor")).to_be_visible()
        expect(page.locator("#entry-list .entry")).to_have_count(4)

        edited = entry_card(page, EDITED_SUBJECT)
        edited.locator('[data-field="title"]').fill(EDITED_TITLE)
        edited.locator('[data-field="category"]').select_option("新增功能")
        hidden = entry_card(page, HIDDEN_SUBJECT).locator('[data-field="hidden"]')
        hidden.check()
        page.locator("#merge-duplicates").check()

        commit(repo, "refresh.txt", "new feature\n", SELECTED_NEW_SUBJECT)
        commit(repo, "race.txt", "follow-up fix\n", UNSELECTED_NEW_SUBJECT)

        click_refresh(page, base_url)
        target_checkbox = commit_checkbox(page, SELECTED_NEW_SUBJECT)
        other_checkbox = commit_checkbox(page, UNSELECTED_NEW_SUBJECT)
        target_checkbox.check()
        other_checkbox.uncheck()
        apply_refresh_selection(page)
        expect(page.locator("#entry-list .entry").filter(has_text=SELECTED_NEW_SUBJECT)).to_have_count(1)
        expect(page.locator("#entry-list .entry").filter(has_text=UNSELECTED_NEW_SUBJECT)).to_have_count(0)
        verify_preserved_state(page)

        click_refresh(page, base_url)
        expect(page.locator("#status")).to_contain_text("本次没有新增提交")
        expect(page.locator("#refresh-count")).to_have_text("本次检查新增 0 条")
        apply_refresh_selection(page)
        expect(page.locator("#entry-list .entry").filter(has_text=SELECTED_NEW_SUBJECT)).to_have_count(1)
        expect(page.locator("#entry-list .entry").filter(has_text=UNSELECTED_NEW_SUBJECT)).to_have_count(0)
        verify_preserved_state(page)

        page.locator("#preview").click()
        expect(page.locator("#markdown-output")).to_be_visible()
        output = page.locator("#markdown-output").inner_text()
        assert EDITED_TITLE in output
        assert "安全处理格式异常的凭据" not in output
        assert output.count("- 新增发布摘要") == 1
        assert "添加待隐藏条目" not in output
        assert "新增刷新状态提示" in output
        assert "修复刷新时序问题" not in output

        with page.expect_download() as download_event:
            page.locator("#download").click()
        download_event.value.save_as(markdown_download)
        downloaded = markdown_download.read_text(encoding="utf-8")
        assert downloaded == output

        page.add_style_tag(
            content=(
                "header, .intro, #refs, .hint, #load, #preview-panel, "
                "section[aria-label='提交范围'] .fields, "
                "section[aria-label='提交范围'] .title-field { display: none !important; }"
            )
        )
        page.screenshot(path=screenshot_path, full_page=True)

        browser.close()

    if console_errors:
        raise AssertionError(f"浏览器控制台错误：{console_errors}")
    if page_errors:
        raise AssertionError(f"浏览器页面错误：{page_errors}")
    if server_errors:
        raise AssertionError(f"HTTP 5xx 响应：{server_errors}")


def main() -> int:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="draft-refresh-smoke-", dir=temp_root))
    screenshot_path = temp_root / "draft_refresh.png"
    repo = workdir / "repository"
    repo.mkdir()
    make_repository(repo)

    port = reserve_port()
    base_url = f"http://127.0.0.1:{port}"
    log_path = workdir / "server.log"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        (str(ROOT), env.get("PYTHONPATH", ""))
    ).rstrip(os.pathsep)

    with log_path.open("w", encoding="utf-8") as server_log:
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
            env=env,
            stdout=server_log,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_for_server(server, base_url, log_path)
            run_browser_flow(base_url, workdir, screenshot_path)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)

    print(f"浏览器增量更新冒烟验证通过。运行产物：{workdir}")
    print(f"脱敏截图：{screenshot_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
