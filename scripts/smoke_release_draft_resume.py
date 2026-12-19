#!/usr/bin/env python3
"""Exercise local Release draft export, import, editing, and Markdown downloads."""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from typing import BinaryIO
from urllib.parse import urlsplit
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
COMMITS = (
    ("feat: 支持批量导出", "可将筛选结果打包导出。", "src/export.py"),
    ("fix: 修复离线预览", "修复断网场景下预览内容丢失。", "src/preview.py"),
    ("docs: 增补迁移指引", "说明版本升级时的迁移步骤。", "docs/migration.md"),
)
SOURCE_EDITED_ENTRIES = (
    ("本地编辑后的批量导出", "升级说明：支持保留筛选条件后继续导出。"),
    ("本地编辑后的离线预览", "迁移说明：重连后保留预览内容。"),
)
RESUMED_TITLE = "导入后继续编辑的离线预览"
RESUMED_BODY = "升级说明：重新连接后继续显示当前预览。"
EVIDENCE_DIR_ENV = "RELEASE_DRAFT_RESUME_EVIDENCE_DIR"
USER_MARKER = "<!-- local-resume-user-edition -->"
DEVELOPER_MARKER = "<!-- local-resume-developer-edition -->"
LOCAL_DRAFT_FORMAT = "release-notes-studio-local-draft"
LOCAL_PREVIEW_ENDPOINT = "/api/preview/local"
GITHUB_ORIGIN = "https://github.com/release-notes-studio/smoke-release-draft-resume.git"


def run_command(
    arguments: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
) -> str:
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


def commit(repo: Path, filename: str, content: str, subject: str, body: str = "") -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "--quiet", "-m", subject, "-m", body)


def create_repository(repo: Path) -> None:
    repo.mkdir()
    run_git(repo, "init", "--quiet", "--initial-branch=main")
    for key, value in {
        "user.name": "Release 草稿恢复烟测",
        "user.email": "release-draft-resume@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        run_git(repo, "config", key, value)
    commit(repo, "README.md", "Release 草稿恢复烟测项目。\n", "chore: 初始化烟测项目")
    run_git(repo, "tag", FROM_TAG)
    commit(repo, COMMITS[0][2], "def export_selected_items():\n    return []\n", *COMMITS[0][:2])
    commit(repo, COMMITS[1][2], "def restore_preview():\n    return True\n", *COMMITS[1][:2])
    commit(repo, COMMITS[2][2], "# 迁移指引\n", *COMMITS[2][:2])
    run_git(repo, "tag", TO_TAG)
    run_git(repo, "remote", "add", "origin", GITHUB_ORIGIN)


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


def start_server(
    repo: Path,
    environment: dict[str, str],
    server_log_path: Path,
) -> tuple[subprocess.Popen[bytes], str, BinaryIO]:
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    server_log = server_log_path.open("wb")
    try:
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
            stdout=server_log,
            stderr=subprocess.STDOUT,
        )
    except Exception:
        server_log.close()
        raise
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            server_log.close()
            raise RuntimeError("网页服务提前退出；请查看证据目录中的 server 日志。")
        try:
            with urlopen(base_url, timeout=1):
                return server, base_url, server_log
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    server_log.close()
    raise RuntimeError("网页服务未能启动；请查看证据目录中的 server 日志。")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def is_release_preview(response) -> bool:
    if not response.url.endswith("/api/preview"):
        return False
    try:
        return response.request.post_data_json.get("release_draft") is True
    except Exception:
        return False


def is_local_release_preview(response) -> bool:
    if not response.url.endswith(LOCAL_PREVIEW_ENDPOINT):
        return False
    try:
        return response.request.post_data_json.get("release_draft") is True
    except Exception:
        return False


def request_commits(response) -> list[dict]:
    commits = response.request.post_data_json.get("commits")
    if not isinstance(commits, list) or any(not isinstance(commit, dict) for commit in commits):
        raise AssertionError("Release 预览请求没有包含有效的条目列表。")
    return commits


def record_response(response, log: list[dict], browser_context: str) -> None:
    request = response.request
    try:
        request_body = request.post_data_json
    except Exception:
        request_body = request.post_data
    try:
        response_body = response.json()
    except Exception:
        response_body = None
    log.append(
        {
            "context": browser_context,
            "method": request.method,
            "url": response.url,
            "status": response.status,
            "request_body": request_body,
            "response_body": response_body,
        }
    )


def record_request(request, log: list[dict], browser_context: str) -> None:
    try:
        request_body = request.post_data_json
    except Exception:
        request_body = request.post_data
    log.append(
        {
            "context": browser_context,
            "method": request.method,
            "url": request.url,
            "resource_type": request.resource_type,
            "request_body": request_body,
        }
    )


def record_browser_events(
    page,
    browser_events: dict,
    response_log: list[dict],
    request_log: list[dict],
    browser_context: str,
) -> None:
    page.on("request", lambda request: record_request(request, request_log, browser_context))
    page.on(
        "console",
        lambda message: browser_events["console_errors"].append(message.text)
        if message.type == "error"
        else None,
    )
    page.on("pageerror", lambda error: browser_events["page_errors"].append(str(error)))
    page.on(
        "requestfailed",
        lambda request: browser_events["request_failures"].append(
            f"{request.method} {request.url}: {request.failure}"
        ),
    )
    page.on("response", lambda response: record_response(response, response_log, browser_context))
    page.on(
        "response",
        lambda response: browser_events["http_errors"].append(f"HTTP {response.status} {response.url}")
        if response.status >= 400
        else None,
    )


def check_browser_events(browser_events: dict) -> None:
    if any(browser_events.values()):
        raise AssertionError(
            "浏览器运行异常："
            f"console.error={browser_events['console_errors']}; "
            f"pageerror={browser_events['page_errors']}; "
            f"request failures={browser_events['request_failures']}; "
            f"HTTP errors={browser_events['http_errors']}"
        )


def check_import_requests_avoid_source_and_github(request_log: list[dict], source_url: str) -> None:
    source_origin = urlsplit(source_url)
    forbidden_requests = []
    for request in request_log:
        if request.get("context") != "resume":
            continue
        url = request.get("url", "")
        hostname = (urlsplit(url).hostname or "").lower()
        is_github_request = any(
            hostname == domain or hostname.endswith(f".{domain}")
            for domain in ("github.com", "githubusercontent.com", "github.io")
        )
        is_source_checkout_request = (
            urlsplit(url).scheme == source_origin.scheme
            and urlsplit(url).netloc == source_origin.netloc
        )
        if is_github_request or is_source_checkout_request:
            forbidden_requests.append(request)
    if forbidden_requests:
        raise AssertionError(
            "导入上下文请求访问了 GitHub 或来源 checkout："
            f"{forbidden_requests!r}。"
        )


def verify_repository_page(page, repo: Path) -> None:
    actual_repo = page.locator("#repo").input_value()
    if Path(actual_repo).resolve() != repo.resolve():
        raise AssertionError(f"网页服务未使用预期烟测仓库：页面值={actual_repo!r}。")


def generate_source_draft(page, repo: Path, checks: list[str]) -> None:
    from playwright.sync_api import expect

    verify_repository_page(page, repo)
    page.locator("#from-tag").fill(FROM_TAG)
    page.locator("#to-tag").fill(TO_TAG)
    page.locator("#generate").click()
    expect(page.locator("#candidate-list input[type=checkbox]")).to_have_count(3)
    page.locator("#confirm-selection").click()
    expect(page.locator("#workspace")).to_be_visible()
    expect(page.locator("#release-draft-generate")).to_be_enabled()
    page.locator("#title").fill("Release 草稿恢复烟测 v1.1")
    page.locator("#release-date").fill("2026-12-19")
    page.locator("#summary").fill("本地 JSON 导出和重新导入测试。")

    with page.expect_response(is_release_preview) as initial_event:
        page.locator("#release-draft-generate").click()
    if not initial_event.value.ok:
        raise AssertionError(f"初始 Release 预览 API 返回 HTTP {initial_event.value.status}。")
    entries = page.locator("#release-draft-entry-list")
    expect(entries.locator(".release-draft-entry-title")).to_have_count(3)
    expect(entries.locator(".release-draft-entry-body")).to_have_count(3)
    checks.append("generated complete Release draft from temporary Git history")

    for index, (edited_title, edited_body) in enumerate(SOURCE_EDITED_ENTRIES):
        title_input = entries.locator(".release-draft-entry-title").nth(index)
        with page.expect_response(
            lambda response: is_release_preview(response)
            and any(commit.get("subject") == edited_title for commit in request_commits(response))
        ) as title_event:
            title_input.fill(edited_title)
            title_input.press("Tab")
        if not title_event.value.ok:
            raise AssertionError(f"导出前编辑第 {index + 1} 条条目标题的 Release 预览 API 请求失败。")

        body_input = entries.locator(".release-draft-entry-body").nth(index)
        with page.expect_response(
            lambda response: is_release_preview(response)
            and any(
                commit.get("subject") == edited_title and commit.get("body") == edited_body
                for commit in request_commits(response)
            )
        ) as body_event:
            body_input.fill(edited_body)
            body_input.press("Tab")
        if not body_event.value.ok:
            raise AssertionError(f"导出前编辑第 {index + 1} 条条目正文的 Release 预览 API 请求失败。")
    checks.append("edited two Release entry titles and bodies before local JSON export")

    with page.expect_response(
        lambda response: is_release_preview(response) and len(request_commits(response)) == 2
    ) as selection_event:
        entries.locator('input[type="checkbox"]').nth(2).uncheck()
    if not selection_event.value.ok:
        raise AssertionError("导出前取消选择第三条目的 Release 预览 API 请求失败。")
    if [entries.locator('input[type="checkbox"]').nth(index).is_checked() for index in range(3)] != [True, True, False]:
        raise AssertionError("导出前三条目的选择状态不符合预期。")
    checks.append("deselected the third Release entry before local JSON export")

    user_markdown = page.locator("#release-draft-markdown")
    expect(page.locator("#release-draft-audience-user")).to_have_attribute("aria-pressed", "true")
    user_markdown.fill(user_markdown.input_value().rstrip() + "\n\n" + USER_MARKER + "\n")
    page.locator("#release-draft-audience-developer").click()
    expect(page.locator("#release-draft-audience-developer")).to_have_attribute("aria-pressed", "true")
    developer_markdown = page.locator("#release-draft-markdown")
    developer_markdown.fill(developer_markdown.input_value().rstrip() + "\n\n" + DEVELOPER_MARKER + "\n")
    page.locator("#release-draft-audience-user").click()
    if USER_MARKER not in page.locator("#release-draft-markdown").input_value():
        raise AssertionError("本地导出前普通读者版编辑没有保留。")
    checks.append("edited and retained both audience Markdown variants before export")


def extract_saved_draft(document: dict) -> dict:
    if not isinstance(document, dict):
        raise AssertionError("本地导出文件的顶层内容必须是 JSON 对象。")
    if document.get("format") != LOCAL_DRAFT_FORMAT:
        raise AssertionError(f"本地导出文件 format 不正确：{document.get('format')!r}。")
    if document.get("schema_version") != 1:
        raise AssertionError("本地导出文件未使用 schema_version: 1。")
    saved_draft = document.get("saved_draft")
    if not isinstance(saved_draft, dict):
        raise AssertionError("本地导出文件缺少 saved_draft 对象。")
    if saved_draft.get("schema_version") != 1:
        raise AssertionError("saved_draft 未使用 schema_version: 1。")
    markdowns = saved_draft.get("markdowns")
    generated_markdowns = saved_draft.get("generated_markdowns")
    if not isinstance(markdowns, dict) or not isinstance(generated_markdowns, dict):
        raise AssertionError("本地草稿缺少两种受众的 Markdown 内容。")
    if not all(isinstance(markdowns.get(audience), str) for audience in ("user", "developer")):
        raise AssertionError("本地草稿缺少普通读者版或维护者版 Markdown。")
    if not all(isinstance(generated_markdowns.get(audience), str) for audience in ("user", "developer")):
        raise AssertionError("本地草稿缺少普通读者版或维护者版生成 Markdown。")
    return saved_draft


def run_source_context(
    browser,
    repo: Path,
    base_url: str,
    local_json_path: Path,
    evidence_dir: Path,
    results: dict,
    response_log: list[dict],
    request_log: list[dict],
) -> dict:
    from playwright.sync_api import expect

    context = browser.new_context(
        viewport={"width": 1600, "height": 1050},
        locale="zh-CN",
        accept_downloads=True,
    )
    page = context.new_page()
    page.set_default_timeout(20_000)
    record_browser_events(
        page,
        results["browser_events"]["source"],
        response_log,
        request_log,
        "source",
    )
    try:
        page.goto(base_url, wait_until="networkidle")
        before_preview_count = len(response_log)
        generate_source_draft(page, repo, results["checks"])
        if not any(
            entry.get("url", "").endswith("/api/preview")
            and isinstance(entry.get("request_body"), dict)
            and entry["request_body"].get("release_draft") is True
            for entry in response_log[before_preview_count:]
        ):
            raise AssertionError("初始 Release 草稿没有通过真实 /api/preview 接口生成。")
        page.screenshot(path=str(evidence_dir / "source-before-export.png"), full_page=True)
        with page.expect_download() as download_event:
            page.locator("#release-draft-export-local").click()
        download = download_event.value
        download.save_as(local_json_path)
        if not local_json_path.is_file() or local_json_path.stat().st_size == 0:
            raise AssertionError("下载的本地 JSON 文件为空。")
        document = json.loads(local_json_path.read_text(encoding="utf-8"))
        saved_draft = extract_saved_draft(document)
        if USER_MARKER not in saved_draft["markdowns"]["user"]:
            raise AssertionError("本地 JSON 未保存编辑后的普通读者版 Markdown。")
        if DEVELOPER_MARKER not in saved_draft["markdowns"]["developer"]:
            raise AssertionError("本地 JSON 未保存编辑后的维护者版 Markdown。")
        fields = saved_draft.get("fields")
        if not isinstance(fields, dict) or not isinstance(fields.get("release_items"), str):
            raise AssertionError("本地 JSON 未保存可继续编辑的 Release 条目。")
        release_items = json.loads(fields["release_items"])
        if not isinstance(release_items, list) or len(release_items) != 3:
            raise AssertionError("本地 JSON 中的 Release 条目与 Git fixture 不符。")
        expected_entries = [
            SOURCE_EDITED_ENTRIES[0],
            SOURCE_EDITED_ENTRIES[1],
            COMMITS[2][:2],
        ]
        for index, (expected_title, expected_body) in enumerate(expected_entries):
            item = release_items[index]
            if item.get("subject") != expected_title or item.get("body") != expected_body:
                raise AssertionError(f"本地 JSON 中第 {index + 1} 条目的标题或正文未完整保存。")
            if not isinstance(item.get("hash"), str) or not item["hash"]:
                raise AssertionError(f"本地 JSON 中第 {index + 1} 条目缺少提交 hash。")

        selected_hashes_value = fields.get("release_draft_selected_hashes")
        if not isinstance(selected_hashes_value, str):
            raise AssertionError("本地 JSON 未保存 Release 条目选择状态。")
        selected_hashes = json.loads(selected_hashes_value)
        expected_selected_hashes = {release_items[index]["hash"] for index in (0, 1)}
        if (
            not isinstance(selected_hashes, list)
            or any(not isinstance(commit_hash, str) for commit_hash in selected_hashes)
            or len(set(selected_hashes)) != len(selected_hashes)
            or set(selected_hashes) != expected_selected_hashes
        ):
            raise AssertionError("本地 JSON 中的条目选择状态未保留前两条已选、第三条未选。")
        for audience in ("user", "developer"):
            generated_markdown = saved_draft["generated_markdowns"][audience]
            if any(title not in generated_markdown for title, _body in SOURCE_EDITED_ENTRIES):
                raise AssertionError(f"本地 JSON 的{audience}生成 Markdown 缺少已选择的编辑条目。")
            if "增补迁移指引" in generated_markdown:
                raise AssertionError(f"本地 JSON 的{audience}生成 Markdown 包含未选择的第三条目。")
        results["checks"].append("downloaded local JSON retained all entries, selection state, both audiences, and edits")
        results["local_json"] = {
            "filename": download.suggested_filename,
            "path": str(local_json_path),
            "format": document["format"],
            "schema_version": document["schema_version"],
            "audience_markdowns": {audience: saved_draft["markdowns"][audience] for audience in ("user", "developer")},
        }
        check_browser_events(results["browser_events"]["source"])
        page.screenshot(path=str(evidence_dir / "source-exported.png"), full_page=True)
        return saved_draft
    except Exception as error:
        results["failure"] = f"{type(error).__name__}: {error}"
        if not page.is_closed():
            try:
                page.screenshot(path=str(evidence_dir / "source-failure.png"), full_page=True)
            except Exception as screenshot_error:
                results["source_screenshot_error"] = f"{type(screenshot_error).__name__}: {screenshot_error}"
        raise
    finally:
        context.close()


def run_import_context(
    browser,
    repo: Path,
    base_url: str,
    source_url: str,
    local_json_path: Path,
    download_dir: Path,
    evidence_dir: Path,
    results: dict,
    response_log: list[dict],
    request_log: list[dict],
    exported_draft: dict,
) -> None:
    from playwright.sync_api import expect

    context = browser.new_context(
        viewport={"width": 1600, "height": 1050},
        locale="zh-CN",
        accept_downloads=True,
    )
    page = context.new_page()
    page.set_default_timeout(20_000)
    events = results["browser_events"]["resume"]
    record_browser_events(page, events, response_log, request_log, "resume")
    try:
        page.goto(base_url, wait_until="networkidle")
        verify_repository_page(page, repo)
        storage_state = page.evaluate(
            """() => ({
              local_storage: Object.keys(window.localStorage),
              session_storage: Object.keys(window.sessionStorage)
            })"""
        )
        cookies = context.cookies()
        if storage_state["local_storage"] or storage_state["session_storage"] or cookies:
            raise AssertionError(
                "导入前的新浏览器上下文不是空白状态："
                f"localStorage={storage_state['local_storage']!r}; "
                f"sessionStorage={storage_state['session_storage']!r}; "
                f"cookies={cookies!r}。"
            )
        results["checks"].append("confirmed localStorage, sessionStorage, and cookies were empty before import")
        requests_before_import = len(response_log)
        with page.expect_file_chooser() as chooser_event:
            page.locator("#release-draft-import-local").click()
        chooser_event.value.set_files(str(local_json_path))
        entries = page.locator("#release-draft-entry-list")
        expect(page.locator("#workspace")).to_be_visible()
        expect(page.locator("#from-tag")).to_have_value(FROM_TAG)
        expect(page.locator("#to-tag")).to_have_value(TO_TAG)
        expect(entries.locator(".release-draft-entry-title")).to_have_count(3)
        expect(entries.locator(".release-draft-entry-body")).to_have_count(3)
        expected_entries = [
            SOURCE_EDITED_ENTRIES[0],
            SOURCE_EDITED_ENTRIES[1],
            COMMITS[2][:2],
        ]
        expected_selected_states = [True, True, False]
        for index, ((expected_title, expected_body), expected_selected) in enumerate(
            zip(expected_entries, expected_selected_states)
        ):
            expect(entries.locator(".release-draft-entry-title").nth(index)).to_have_value(expected_title)
            expect(entries.locator(".release-draft-entry-body").nth(index)).to_have_value(expected_body)
            checkbox = entries.locator('input[type="checkbox"]').nth(index)
            if checkbox.is_checked() != expected_selected:
                raise AssertionError(f"导入后的第 {index + 1} 条目选择状态未恢复。")
        expect(page.locator("#release-draft-markdown")).to_have_value(exported_draft["markdowns"]["user"])
        expect(page.locator("#release-draft-preview-audience")).to_contain_text("普通读者")
        if USER_MARKER not in page.locator("#release-draft-preview-body").inner_text():
            raise AssertionError("导入后的普通读者可视预览未显示本地保存的 Markdown。")
        if DEVELOPER_MARKER not in exported_draft["markdowns"]["developer"]:
            raise AssertionError("导出 JSON 中缺少维护者版自定义 Markdown。")
        results["checks"].append("imported the local JSON into a fresh browser context and second checkout")
        results["checks"].append("restored the ordinary-reader Markdown and visual preview")
        page.screenshot(path=str(evidence_dir / "resume-imported-user.png"), full_page=True)

        page.locator("#release-draft-audience-developer").click()
        expect(page.locator("#release-draft-markdown")).to_have_value(exported_draft["markdowns"]["developer"])
        expect(page.locator("#release-draft-preview-audience")).to_contain_text("维护者")
        if DEVELOPER_MARKER not in page.locator("#release-draft-preview-body").inner_text():
            raise AssertionError("导入后的维护者可视预览未显示本地保存的 Markdown。")
        page.screenshot(path=str(evidence_dir / "resume-imported-developer.png"), full_page=True)
        results["checks"].append("restored and previewed the developer Markdown independently")

        with page.expect_response(
            lambda response: is_local_release_preview(response) and len(request_commits(response)) == 1
        ) as selection_event:
            entries.locator('input[type="checkbox"]').nth(0).uncheck()
        if not selection_event.value.ok:
            raise AssertionError("导入后更改条目选择的 Release 预览请求失败。")
        selected_commits = request_commits(selection_event.value)
        if len(selected_commits) != 1 or selected_commits[0].get("subject") != SOURCE_EDITED_ENTRIES[1][0]:
            raise AssertionError("导入后取消选择一条后，预览请求没有保留恰好一条内容。")
        results["checks"].append("changed selected entries after import and regenerated the preview")

        title_input = entries.locator(".release-draft-entry-title").nth(1)
        with page.expect_response(
            lambda response: is_local_release_preview(response)
            and len(request_commits(response)) == 1
            and request_commits(response)[0].get("subject") == RESUMED_TITLE
        ) as title_event:
            title_input.fill(RESUMED_TITLE)
            title_input.press("Tab")
        if not title_event.value.ok:
            raise AssertionError("导入后编辑条目标题的 Release 预览请求失败。")
        body_input = entries.locator(".release-draft-entry-body").nth(1)
        with page.expect_response(
            lambda response: is_local_release_preview(response)
            and len(request_commits(response)) == 1
            and request_commits(response)[0].get("subject") == RESUMED_TITLE
            and request_commits(response)[0].get("body") == RESUMED_BODY
        ) as body_event:
            body_input.fill(RESUMED_BODY)
            body_input.press("Tab")
        if not body_event.value.ok:
            raise AssertionError("导入后编辑条目说明的 Release 预览请求失败。")
        if any(
            not response.url.endswith(LOCAL_PREVIEW_ENDPOINT)
            for response in (selection_event.value, title_event.value, body_event.value)
        ):
            raise AssertionError("导入后的选择或条目编辑没有全部使用本地预览接口。")
        results["checks"].append("continued editing selected entry title and body after import")

        after_edit_log = response_log[requests_before_import:]
        preview_calls = [
            entry for entry in after_edit_log
            if entry.get("url", "").endswith(("/api/preview", LOCAL_PREVIEW_ENDPOINT))
            and isinstance(entry.get("request_body"), dict)
            and entry["request_body"].get("release_draft") is True
        ]
        if len(preview_calls) != 3 or any(
            not entry["url"].endswith(LOCAL_PREVIEW_ENDPOINT) for entry in preview_calls
        ):
            raise AssertionError(
                "导入后的条目选择、标题和正文编辑应恰好各调用一次 /api/preview/local："
                f"{preview_calls!r}。"
            )
        results["checks"].append("all three imported entry updates used /api/preview/local")
        release_draft_calls = [
            entry for entry in after_edit_log
            if "/api/release-draft" in entry.get("url", "")
        ]
        if release_draft_calls:
            raise AssertionError(f"导入后本地编辑意外调用了 Release 草稿存储 API：{release_draft_calls!r}。")
        results["checks"].append("imported-draft editing made no /api/release-draft requests")
        check_import_requests_avoid_source_and_github(request_log, source_url)
        results["checks"].append("import context made no browser requests to GitHub or the source checkout")

        for audience, audience_button, label in (
            ("user", "#release-draft-audience-user", "用户版"),
            ("developer", "#release-draft-audience-developer", "开发者版"),
        ):
            page.locator(audience_button).click()
            expect(page.locator("#release-draft-preview-audience")).to_contain_text(
                "普通读者" if audience == "user" else "维护者"
            )
            markdown = page.locator("#release-draft-markdown").input_value()
            if RESUMED_TITLE not in markdown or RESUMED_BODY not in markdown:
                raise AssertionError(f"导入后编辑的条目没有出现在{label} Markdown 中。")
            if SOURCE_EDITED_ENTRIES[0][0] in markdown or "增补迁移指引" in markdown:
                raise AssertionError(f"{label} Markdown 包含已取消选择的条目。")
            if audience == "developer":
                expect(page.locator("#release-draft-preview-body")).to_contain_text(RESUMED_TITLE)
                expect(page.locator("#release-draft-preview-body")).to_contain_text(RESUMED_BODY)
            filename = f"resumed-{audience}.md"
            destination = download_dir / filename
            with page.expect_download() as download_event:
                page.locator("#release-draft-download").click()
            download = download_event.value
            download.save_as(destination)
            if destination.read_bytes() != markdown.encode("utf-8"):
                raise AssertionError(f"{label} Markdown 下载内容与页面预览不逐字节一致。")
            results["downloads"].append(
                {
                    "filename": download.suggested_filename,
                    "path": str(destination),
                    "audience": audience,
                    "matches_preview_bytes": True,
                }
            )
            page.screenshot(path=str(evidence_dir / f"resume-edited-{audience}.png"), full_page=True)
        results["checks"].append("downloaded both resumed audience editions byte-for-byte from their previews")

        if any("/api/release-draft" in entry.get("url", "") for entry in response_log[requests_before_import:]):
            raise AssertionError("下载 Markdown 前，本地继续编辑流程访问了 /api/release-draft 接口。")
        check_browser_events(events)
    except Exception as error:
        results["failure"] = f"{type(error).__name__}: {error}"
        if not page.is_closed():
            try:
                page.screenshot(path=str(evidence_dir / "resume-failure.png"), full_page=True)
            except Exception as screenshot_error:
                results["resume_screenshot_error"] = f"{type(screenshot_error).__name__}: {screenshot_error}"
        raise
    finally:
        context.close()


def smoke_test() -> tuple[Path, dict]:
    configured_evidence_dir = os.environ.get(EVIDENCE_DIR_ENV)
    if configured_evidence_dir:
        evidence_dir = Path(configured_evidence_dir).expanduser().resolve()
        evidence_dir.mkdir(parents=True, exist_ok=True)
    else:
        temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
        temp_root.mkdir(parents=True, exist_ok=True)
        evidence_dir = Path(tempfile.mkdtemp(prefix="release-draft-resume-evidence-", dir=temp_root))
    download_dir = evidence_dir / "downloads"
    download_dir.mkdir(exist_ok=True)
    local_json_path = download_dir / "release-draft-local.json"
    results = {
        "status": "running",
        "evidence_dir": str(evidence_dir),
        "dependencies": {"playwright_python": False, "chromium": {"available": False, "source": None}},
        "checks": [],
        "downloads": [],
        "browser_events": {
            "source": {"console_errors": [], "page_errors": [], "request_failures": [], "http_errors": []},
            "resume": {"console_errors": [], "page_errors": [], "request_failures": [], "http_errors": []},
        },
    }
    network_log: list[dict] = []
    request_log: list[dict] = []
    source_server = None
    source_server_log = None
    resume_server = None
    resume_server_log = None
    try:
        try:
            import playwright.sync_api
        except ModuleNotFoundError as error:
            raise RuntimeError("需要项目环境中的 Playwright Python 包；烟测不会自动安装浏览器。") from error
        results["dependencies"]["playwright_python"] = True
        environment = cli_environment()
        workspace = Path(tempfile.mkdtemp(prefix="checkouts-", dir=evidence_dir))
        source_repo = workspace / "release-draft-source"
        resume_repo = workspace / "release-draft-second-checkout"
        results["checkouts"] = {"source": str(source_repo), "resume": str(resume_repo)}
        create_repository(source_repo)
        run_git(source_repo, "clone", "--quiet", "--no-hardlinks", str(source_repo), str(resume_repo))
        run_git(resume_repo, "remote", "set-url", "origin", GITHUB_ORIGIN)
        if source_repo.resolve() == resume_repo.resolve():
            raise AssertionError("本地 JSON 导入没有使用第二个独立 checkout。")
        source_history = run_git(source_repo, "rev-list", "--all", "--reverse")
        resume_history = run_git(resume_repo, "rev-list", "--all", "--reverse")
        if source_history != resume_history:
            raise AssertionError("第二个 checkout 的 Git 历史与来源仓库不一致。")

        source_server, source_url, source_server_log = start_server(
            source_repo, environment, evidence_dir / "source-server.log"
        )
        resume_server, resume_url, resume_server_log = start_server(
            resume_repo, environment, evidence_dir / "resume-server.log"
        )

        try:
            from playwright.sync_api import sync_playwright

            executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            browser_source = executable or "Playwright chromium-headless-shell"
            results["dependencies"]["chromium"] = {"available": False, "source": browser_source}
            launch_options = {"executable_path": executable} if executable else {"channel": "chromium-headless-shell"}
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(**launch_options, headless=True)
                    results["dependencies"]["chromium"]["available"] = True
                    try:
                        saved_draft = run_source_context(
                            browser,
                            source_repo,
                            source_url,
                            local_json_path,
                            evidence_dir,
                            results,
                            network_log,
                            request_log,
                        )
                        run_import_context(
                            browser,
                            resume_repo,
                            resume_url,
                            source_url,
                            local_json_path,
                            download_dir,
                            evidence_dir,
                            results,
                            network_log,
                            request_log,
                            saved_draft,
                        )
                    finally:
                        browser.close()
            except Exception as error:
                if isinstance(error, RuntimeError) and "无法启动 Chromium" in str(error):
                    raise
                if not results["dependencies"]["chromium"]["available"]:
                    raise RuntimeError(
                        f"无法启动 Chromium（{browser_source}）；烟测不会自动安装浏览器。\n{error}"
                    ) from error
                raise
        finally:
            if resume_server is not None:
                stop_server(resume_server)
                if resume_server_log is not None:
                    resume_server_log.close()
                resume_server = None
                resume_server_log = None
            if source_server is not None:
                stop_server(source_server)
                if source_server_log is not None:
                    source_server_log.close()
                source_server = None
                source_server_log = None

        if run_git(source_repo, "rev-list", "--all", "--reverse") != source_history:
            raise AssertionError("导出步骤意外修改了来源 checkout 的 Git 历史。")
        if run_git(resume_repo, "rev-list", "--all", "--reverse") != resume_history:
            raise AssertionError("导入编辑步骤意外修改了第二个 checkout 的 Git 历史。")
        results["checks"].append("both retained checkout histories remained unchanged")
        results["status"] = "passed"
    except Exception as error:
        results["status"] = "failed"
        results["failure"] = results.get("failure") or f"{type(error).__name__}: {error}"
        raise
    finally:
        for server, server_log in (
            (resume_server, resume_server_log),
            (source_server, source_server_log),
        ):
            if server is not None:
                stop_server(server)
            if server_log is not None:
                server_log.close()
        (evidence_dir / "network-events.json").write_text(
            json.dumps(
                {"requests": request_log, "responses": network_log},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (evidence_dir / "browser-events.json").write_text(
            json.dumps(results["browser_events"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (evidence_dir / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return evidence_dir, results


def error_evidence_path() -> str:
    configured_evidence_dir = os.environ.get(EVIDENCE_DIR_ENV)
    if configured_evidence_dir:
        return str(Path(configured_evidence_dir).expanduser().resolve())
    candidates = sorted(Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).glob("release-draft-resume-evidence-*"))
    return str(candidates[-1]) if candidates else "不可用"


def main() -> int:
    try:
        evidence_dir, results = smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        print(f"Release 草稿本地保存和恢复冒烟验证失败：{error}", file=sys.stderr)
        print(f"证据目录：{error_evidence_path()}", file=sys.stderr)
        return 1
    print("Release 草稿本地 JSON 导出、独立 checkout 导入、继续编辑和双受众 Markdown 下载验证通过。")
    print(
        "依赖："
        f"Playwright Python={results['dependencies']['playwright_python']}，"
        f"Chromium={results['dependencies']['chromium']['available']}"
    )
    print("Markdown 下载：" + ", ".join(item["path"] for item in results["downloads"]))
    print(f"本地 JSON：{results['local_json']['path']}")
    print(f"证据目录：{evidence_dir}")
    print("证据文件：results.json、network-events.json、browser-events.json、截图、downloads/、checkouts-*/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
