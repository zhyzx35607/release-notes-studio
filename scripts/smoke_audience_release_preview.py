"""Exercise audience-specific Release Markdown in the real browser UI."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
TITLE = "中文预览烟测项目 v1.1 发布说明"
USER_SUBJECT = "feat: 新增批量导出"
DEVELOPER_SUBJECT = "refactor: 增加性能诊断"


def run_command(arguments: list[str], *, cwd: Path, environment: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        arguments,
        cwd=cwd,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def run_git(repo: Path, *arguments: str) -> str:
    return run_command(["git", "-C", str(repo), *arguments], cwd=ROOT)


def commit(repo: Path, filename: str, content: str, subject: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "--quiet", "-m", subject)


def create_repository(repo: Path) -> None:
    repo.mkdir()
    run_git(repo, "init", "--quiet", "--initial-branch=main")
    for key, value in {
        "user.name": "受众版 Release 预览烟测",
        "user.email": "audience-release-preview@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        run_git(repo, "config", key, value)
    run_git(repo, "remote", "add", "origin", "https://github.com/example/release-preview-project.git")

    commit(repo, "README.md", "中文浏览器烟测项目。\n", "chore: 初始化预览烟测项目")
    run_git(repo, "tag", FROM_TAG)
    commit(repo, "src/export.py", "def export_items():\n    return []\n", USER_SUBJECT)
    commit(repo, "src/diagnostics.py", "def diagnostics():\n    return True\n", DEVELOPER_SUBJECT)
    run_git(repo, "tag", TO_TAG)


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def start_server(repo: Path, environment: dict[str, str]) -> tuple[subprocess.Popen[bytes], str]:
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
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
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("Release Notes Studio 网页服务提前退出。")
        try:
            with urlopen(base_url, timeout=1):
                return server, base_url
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    raise RuntimeError("Release Notes Studio 网页服务未能启动。")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def run_browser(repo: Path, workspace: Path, base_url: str) -> None:
    with sync_playwright() as playwright:
        executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
        launch_options = {"executable_path": executable} if executable else {"channel": "chromium-headless-shell"}
        browser = playwright.chromium.launch(**launch_options, headless=True)
        context = browser.new_context(
            viewport={"width": 1600, "height": 1050},
            locale="zh-CN",
            accept_downloads=True,
        )
        page = context.new_page()
        console_errors: list[str] = []
        page_errors: list[str] = []
        http_errors: list[str] = []
        page.on(
            "console",
            lambda message: console_errors.append(message.text) if message.type == "error" else None,
        )
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "response",
            lambda response: http_errors.append(f"HTTP {response.status} {response.url}")
            if response.status >= 400
            else None,
        )
        page.set_default_timeout(20_000)
        try:
            page.goto(base_url, wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-tag").fill(FROM_TAG)
            page.locator("#to-tag").fill(TO_TAG)
            page.locator("#generate").click()
            expect(page.locator("#confirm-selection")).to_be_enabled()
            candidates = page.locator("#candidate-list input[type=checkbox]")
            expect(candidates).to_have_count(2)
            if not all(candidates.nth(index).is_checked() for index in range(2)):
                raise AssertionError("版本范围内的两个 Git 提交应默认选中。")
            page.locator("#confirm-selection").click()
            expect(page.locator("#workspace")).to_be_visible()
            expect(page.locator("#commit-list article.commit")).to_have_count(2)
            expect(page.locator("#release-draft-generate")).to_be_enabled()

            user_inclusion = page.get_by_label(f"纳入用户版：{USER_SUBJECT}", exact=True)
            developer_inclusion = page.get_by_label(f"纳入用户版：{DEVELOPER_SUBJECT}", exact=True)
            if not user_inclusion.is_checked():
                user_inclusion.check()
            developer_inclusion.uncheck()
            page.locator("#title").fill(TITLE)
            page.locator("#release-date").fill("2026-12-16")
            page.locator("#summary").fill("提供批量导出，并为开发者保留诊断信息。")

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
            ) as preview_event:
                page.locator("#release-draft-generate").click()
            response = preview_event.value
            if not response.ok:
                raise AssertionError(f"Release 预览 API 返回 HTTP {response.status}。")
            preview = response.json()
            if set(preview.get("markdowns", {})) != {"user", "developer"}:
                raise AssertionError("浏览器预览没有同时生成用户版和开发者版 Markdown。")

            markdowns: dict[str, str] = {}
            for audience in ("user", "developer"):
                audience_button = page.locator(f"#release-draft-audience-{audience}")
                audience_button.click()
                expect(audience_button).to_have_attribute("aria-pressed", "true")
                markdown = page.locator("#release-draft-markdown").input_value()
                markdowns[audience] = markdown
                if markdown != preview["markdowns"][audience]:
                    raise AssertionError(f"浏览器中的 {audience} 版与预览 API 正文不一致。")
                if TITLE not in markdown or "新增批量导出" not in markdown:
                    raise AssertionError(f"{audience} 版缺少发布标题或用户条目。")
                visual_preview = page.locator("#release-draft-preview-body")
                expect(visual_preview.locator("h1")).to_have_text(TITLE)
                expect(visual_preview).to_contain_text("新增批量导出")
                has_developer_entry = "增加性能诊断" in markdown
                if has_developer_entry != (audience == "developer"):
                    raise AssertionError(f"{audience} 版未按受众正确筛选开发者条目。")
                if ("增加性能诊断" in visual_preview.inner_text()) != (audience == "developer"):
                    raise AssertionError(f"{audience} 版可视预览未按受众正确筛选开发者条目。")

                with page.expect_download() as download_event:
                    page.locator("#release-draft-download").click()
                download = download_event.value
                destination = workspace / download.suggested_filename
                download.save_as(destination)
                if destination.read_text(encoding="utf-8") != markdown:
                    raise AssertionError(f"{audience} 版下载文件与网页 Markdown 不一致。")

            edited_developer = markdowns["developer"] + "\n## 维护者补充\n\n- **诊断细节**：使用 `--trace` 检查性能。\n"
            page.locator("#release-draft-markdown").fill(edited_developer)
            visual_preview = page.locator("#release-draft-preview-body")
            expect(visual_preview.locator("h2").last).to_have_text("维护者补充")
            expect(visual_preview.locator("strong").last).to_have_text("诊断细节")
            expect(visual_preview.locator("code").last).to_have_text("--trace")
            markdowns["developer"] = edited_developer
            page.locator("#release-draft-audience-user").click()
            expect(page.locator("#release-draft-markdown")).to_have_value(markdowns["user"])
            page.locator("#release-draft-audience-developer").click()
            expect(page.locator("#release-draft-markdown")).to_have_value(edited_developer)
            page.locator("#release-draft-save").click()
            expect(page.locator("#release-draft-save-status")).to_contain_text("已保存")
            page.reload(wait_until="networkidle")
            page.locator("#from-tag").fill(FROM_TAG)
            page.locator("#to-tag").fill(TO_TAG)
            expect(page.locator("#release-draft-open")).to_be_enabled()
            page.locator("#release-draft-open").click()
            expect(page.locator("#release-draft-status")).to_contain_text("已打开")

            expect(page.locator("#release-draft-audience-developer")).to_have_attribute("aria-pressed", "true")
            if page.locator("#release-draft-markdown").input_value() != markdowns["developer"]:
                raise AssertionError("重新打开草稿后没有恢复已选择的开发者版正文。")
            reopened_user_inclusion = page.get_by_label(f"纳入用户版：{USER_SUBJECT}", exact=True)
            reopened_developer_inclusion = page.get_by_label(f"纳入用户版：{DEVELOPER_SUBJECT}", exact=True)
            if not reopened_user_inclusion.is_checked() or reopened_developer_inclusion.is_checked():
                raise AssertionError("重新打开草稿后没有恢复用户版条目选择。")
            if page.locator("#title").input_value() != TITLE:
                raise AssertionError("重新打开草稿后没有恢复发布标题。")

            page.locator("#release-draft-audience-user").click()
            if page.locator("#release-draft-markdown").input_value() != markdowns["user"]:
                raise AssertionError("重新打开草稿后用户版正文没有保留。")
            for audience in ("user", "developer"):
                audience_button = page.locator(f"#release-draft-audience-{audience}")
                audience_button.click()
                expect(audience_button).to_have_attribute("aria-pressed", "true")
                markdown = page.locator("#release-draft-markdown").input_value()
                if markdown != markdowns[audience]:
                    raise AssertionError(f"重新打开后切换到 {audience} 版时没有恢复原正文。")
                with page.expect_download() as download_event:
                    page.locator("#release-draft-download").click()
                download = download_event.value
                destination = workspace / f"reopened-{audience}-{download.suggested_filename}"
                download.save_as(destination)
                if destination.read_text(encoding="utf-8") != markdown:
                    raise AssertionError(f"重新打开后 {audience} 版下载文件与网页 Markdown 不一致。")
            page.locator("#release-draft-audience-developer").click()
            if page.locator("#release-draft-markdown").input_value() != markdowns["developer"]:
                raise AssertionError("重新打开草稿后开发者版正文没有保留。")
            if console_errors or page_errors or http_errors:
                raise AssertionError(
                    "浏览器运行异常："
                    f"console.error={console_errors}; pageerror={page_errors}; HTTP errors={http_errors}"
                )
        finally:
            context.close()
            browser.close()


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = cli_environment()
    with tempfile.TemporaryDirectory(prefix="audience-release-preview-smoke-", dir=temp_root) as temporary:
        workspace = Path(temporary)
        repo = workspace / "release-preview-project"
        create_repository(repo)
        server, base_url = start_server(repo, environment)
        try:
            run_browser(repo, workspace, base_url)
        finally:
            stop_server(server)


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        print(f"Release 双受众预览冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 用户版、开发者版预览、下载及草稿恢复冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
