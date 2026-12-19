"""Exercise Release entry selection and Markdown export in Chromium."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from typing import BinaryIO
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
TITLE = "发布条目选择烟测项目 v1.1"
FEATURE_SUBJECT = "feat: 增加批量导出"
FIX_SUBJECT = "fix: 修复 CSV 编码"
DEVELOPER_SUBJECT = "refactor: 增加性能诊断"
FEATURE_ENTRY = "增加批量导出"
FIX_ENTRY = "修复 CSV 编码"
DEVELOPER_ENTRY = "增加性能诊断"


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
        "user.name": "Release 条目选择烟测",
        "user.email": "selected-release-entries@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        run_git(repo, "config", key, value)
    run_git(repo, "remote", "add", "origin", "https://github.com/example/selected-release-entries.git")

    commit(repo, "README.md", "中文发布条目选择烟测项目。\n", "chore: 初始化烟测项目")
    run_git(repo, "tag", FROM_TAG)
    commit(repo, "src/export.py", "def export_items():\n    return []\n", FEATURE_SUBJECT)
    commit(repo, "src/encoding.py", "DEFAULT_ENCODING = 'utf-8'\n", FIX_SUBJECT)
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
            raise RuntimeError("Release Notes Studio 网页服务提前退出；请查看 server.log。")
        try:
            with urlopen(base_url, timeout=1):
                return server, base_url, server_log
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    server_log.close()
    raise RuntimeError("Release Notes Studio 网页服务未能启动；请查看 server.log。")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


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
        viewport={"width": 1600, "height": 1050},
        locale="zh-CN",
        accept_downloads=True,
    )
    page = context.new_page()
    page.set_default_timeout(20_000)
    return browser, context, page


def expect_selection_count(section, expected: int, total: int, expect) -> None:
    count_text = re.compile(
        rf"(?:已选择\s*{expected}\s*(?:/\s*{total}\s*)?条?|{expected}\s*/\s*{total})"
    )
    expect(section).to_contain_text(count_text)


def entry_checkbox(section, entry: str):
    return section.get_by_role("checkbox", name=re.compile(re.escape(entry)))


def assert_entry_presence(markdown: str, entries: tuple[str, ...], expected: set[str]) -> None:
    present = {entry for entry in entries if entry in markdown}
    if present != expected:
        raise AssertionError(
            f"Release Markdown 条目不符合选择：预期 {sorted(expected)}，实际 {sorted(present)}。"
        )


def assert_request_selection(response, expected_subjects: set[str]) -> None:
    request = response.request.post_data_json
    commits = request.get("commits")
    if not isinstance(commits, list) or any(not isinstance(commit, dict) for commit in commits):
        raise AssertionError("Release 预览请求没有提交有效的发布条目列表。")
    actual_subjects = {commit.get("subject") for commit in commits}
    if actual_subjects != expected_subjects:
        raise AssertionError(
            f"Release 预览请求提交的条目不符合选择：预期 {sorted(expected_subjects)}，"
            f"实际 {sorted(actual_subjects)}。"
        )


def response_markdowns(response, label: str) -> dict[str, str]:
    markdowns = response.json().get("markdowns")
    if (
        not isinstance(markdowns, dict)
        or set(markdowns) != {"user", "developer"}
        or not all(isinstance(markdowns[audience], str) for audience in ("user", "developer"))
    ):
        raise AssertionError(f"{label} Release 预览 API 未返回两种受众版本的 Markdown 正文。")
    return markdowns


def write_preview_exchanges(responses: list, path: Path) -> None:
    with path.open("w", encoding="utf-8") as evidence_file:
        for response in responses:
            request = response.request
            record = {
                "method": request.method,
                "url": response.url,
                "request_body": request.post_data,
                "status": response.status,
                "response_headers": response.headers,
            }
            try:
                record["response_body"] = response.body().decode("utf-8")
            except Exception as error:
                record["response_body_error"] = f"{type(error).__name__}: {error}"
            evidence_file.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_browser_errors(events: dict, path: Path) -> None:
    path.write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def assert_preview_entries(page, entries: tuple[str, ...], expected: set[str], expect) -> None:
    preview = page.locator("#release-draft-preview-body")
    for entry in entries:
        if entry in expected:
            expect(preview).to_contain_text(entry)
        else:
            expect(preview).not_to_contain_text(entry)


def assert_draft_summary(response, page, entries: tuple[str, ...], expected: set[str], expect) -> str:
    summary = response.json().get("draft", {}).get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise AssertionError("Release 预览 API 未返回有效的发布摘要。")
    expect(page.locator("#summary")).to_have_value(summary)
    stale_entries = {entry for entry in entries if entry in summary} - expected
    if stale_entries:
        raise AssertionError(f"发布摘要包含未选择的条目：{sorted(stale_entries)}。")
    return summary


def expected_audience_entries(audience: str, selected: set[str]) -> set[str]:
    if audience == "user":
        return selected - {DEVELOPER_ENTRY}
    return selected


def assert_download(
    page,
    workspace: Path,
    expected_markdown: str,
    label: str,
    selection_label: str,
    audience: str,
) -> None:
    preview_markdown = page.locator("#release-draft-markdown").input_value()
    if preview_markdown != expected_markdown:
        raise AssertionError(f"{selection_label} 后，{audience} 版页面预览与 API 正文不一致。")
    with page.expect_download() as download_event:
        page.locator("#release-draft-download").click()
    download = download_event.value
    destination = workspace / f"{label}-{download.suggested_filename}"
    download.save_as(destination)
    downloaded_markdown = destination.read_bytes()
    expected_bytes = expected_markdown.encode("utf-8")
    if downloaded_markdown != expected_bytes:
        raise AssertionError(f"{selection_label} / {audience} 下载内容与 API 正文不逐字节一致。")
    print(f"PASS: {selection_label} / {audience} 下载与预览逐字节一致")


def save_evidence_screenshot(page, path: Path) -> None:
    page.add_style_tag(content="#repo { color: transparent !important; }")
    page.screenshot(path=str(path), full_page=True)


def expect_release_draft_ready(page, expect) -> None:
    button = page.locator("#release-draft-generate")
    try:
        expect(button).to_be_enabled()
    except AssertionError as error:
        status = page.locator("#status").inner_text()
        raise AssertionError(f"确认提交流程未完成，无法生成 Release 草稿；当前状态：{status}") from error


def run_browser(
    repo: Path,
    download_dir: Path,
    evidence_dir: Path,
    base_url: str,
    preview_responses: list,
    browser_events: dict,
) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError("需要 Playwright Python 包；请先安装项目环境中的 playwright。") from error

    console_errors = browser_events["console_errors"]
    page_errors = browser_events["page_errors"]
    http_errors = browser_events["http_errors"]
    with sync_playwright() as playwright:
        browser = None
        context = None
        page = None
        try:
            browser, context, page = start_browser(playwright)
            page.on(
                "console",
                lambda message: console_errors.append(message.text) if message.type == "error" else None,
            )
            page.on("pageerror", lambda error: page_errors.append(str(error)))

            def observe_response(response) -> None:
                if response.status >= 400:
                    http_errors.append(f"HTTP {response.status} {response.url}")
                if not response.url.endswith("/api/preview"):
                    return
                try:
                    request_payload = response.request.post_data_json
                except Exception:
                    return
                if isinstance(request_payload, dict) and request_payload.get("release_draft") is True:
                    preview_responses.append(response)

            page.on("response", observe_response)
            page.goto(base_url, wait_until="networkidle")
            actual_repo = page.locator("#repo").input_value()
            expected_repo = str(repo.expanduser().resolve())
            if not actual_repo or str(Path(actual_repo).expanduser().resolve()) != expected_repo:
                raise AssertionError(
                    "网页服务未使用烟测创建的临时 Git 仓库："
                    f"页面值={actual_repo!r}，预期值={expected_repo!r}。"
                )
            page.locator("#from-tag").fill(FROM_TAG)
            page.locator("#to-tag").fill(TO_TAG)
            page.locator("#generate").click()
            candidates = page.locator("#candidate-list input[type=checkbox]")
            expect(candidates).to_have_count(3)
            expect(page.locator("#confirm-selection")).to_be_enabled()
            page.locator("#confirm-selection").click()
            expect(page.locator("#workspace")).to_be_visible()
            expect(page.locator("#commit-list article.commit")).to_have_count(3)
            expect_release_draft_ready(page, expect)

            for subject in (FEATURE_SUBJECT, FIX_SUBJECT, DEVELOPER_SUBJECT):
                inclusion = page.get_by_label(f"纳入用户版：{subject}", exact=True)
                if not inclusion.is_checked():
                    inclusion.check()
            page.locator("#title").fill(TITLE)
            page.locator("#release-date").fill("2026-12-18")

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
            ) as preview_event:
                page.locator("#release-draft-generate").click()
            response = preview_event.value
            if not response.ok:
                raise AssertionError(f"Release 预览 API 返回 HTTP {response.status}。")
            assert_request_selection(
                response,
                {FEATURE_SUBJECT, FIX_SUBJECT, DEVELOPER_SUBJECT},
            )
            expect(page.locator("#release-draft-status")).to_contain_text("已生成")
            expect_release_draft_ready(page, expect)
            api_markdowns = response_markdowns(response, "初始")

            entries = (FEATURE_ENTRY, FIX_ENTRY, DEVELOPER_ENTRY)
            all_selected_entries = set(entries)
            assert_draft_summary(response, page, entries, all_selected_entries, expect)
            for audience in ("user", "developer"):
                assert_entry_presence(
                    api_markdowns[audience],
                    entries,
                    expected_audience_entries(audience, all_selected_entries),
                )
            section = page.locator(".release-draft-export")
            checkboxes = section.get_by_role("checkbox")
            expect(checkboxes).to_have_count(len(entries))
            for entry in entries:
                expect(entry_checkbox(section, entry)).to_be_checked()
            expect_selection_count(section, len(entries), len(entries), expect)

            all_button = section.get_by_role("button", name="全选", exact=True)
            clear_button = section.get_by_role("button", name="清空", exact=True)
            expect(all_button).to_be_visible()
            expect(clear_button).to_be_visible()
            expect(all_button).to_be_disabled()
            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and not response.request.post_data_json.get("commits")
            ) as clear_preview_event:
                clear_button.click()
            if not clear_preview_event.value.ok:
                raise AssertionError("清空发布条目后的 Release 预览 API 请求失败。")
            assert_request_selection(clear_preview_event.value, set())
            if clear_preview_event.value.request.post_data_json.get("summary") != "":
                raise AssertionError("自动生成的摘要不应作为手工摘要提交给空选择预览。")
            clear_markdowns = response_markdowns(clear_preview_event.value, "清空选择后")
            assert_draft_summary(clear_preview_event.value, page, entries, set(), expect)
            for audience in ("user", "developer"):
                assert_entry_presence(clear_markdowns.get(audience, ""), entries, set())
            expect_selection_count(section, 0, len(entries), expect)
            for entry in entries:
                expect(entry_checkbox(section, entry)).not_to_be_checked()
            expect(all_button).to_be_enabled()
            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and len(response.request.post_data_json.get("commits", [])) == len(entries)
            ) as all_preview_event:
                all_button.click()
            if not all_preview_event.value.ok:
                raise AssertionError("全选发布条目后的 Release 预览 API 请求失败。")
            assert_request_selection(
                all_preview_event.value,
                {FEATURE_SUBJECT, FIX_SUBJECT, DEVELOPER_SUBJECT},
            )
            all_markdowns = response_markdowns(all_preview_event.value, "全选后")
            for audience in ("user", "developer"):
                assert_entry_presence(
                    all_markdowns.get(audience, ""),
                    entries,
                    expected_audience_entries(audience, all_selected_entries),
                )
            expect_selection_count(section, len(entries), len(entries), expect)
            for entry in entries:
                expect(entry_checkbox(section, entry)).to_be_checked()
            expect_release_draft_ready(page, expect)

            markdowns: dict[str, str] = {}
            for audience in ("user", "developer"):
                button = page.locator(f"#release-draft-audience-{audience}")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                expect_release_draft_ready(page, expect)
                markdown = page.locator("#release-draft-markdown").input_value()
                markdowns[audience] = markdown
                expected = expected_audience_entries(audience, all_selected_entries)
                assert_entry_presence(markdown, entries, expected)
                if markdown != all_markdowns[audience]:
                    raise AssertionError(f"全选后，{audience} 版正文与真实预览 API 不一致。")
                assert_preview_entries(page, entries, expected, expect)
                assert_download(
                    page,
                    download_dir,
                    all_markdowns[audience],
                    f"all-{audience}",
                    "全选",
                    audience,
                )

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and len(response.request.post_data_json.get("commits", [])) == 2
            ) as two_entry_preview_event:
                entry_checkbox(section, DEVELOPER_ENTRY).uncheck()
            if not two_entry_preview_event.value.ok:
                raise AssertionError("取消单个发布条目后的 Release 预览 API 请求失败。")
            assert_request_selection(two_entry_preview_event.value, {FEATURE_SUBJECT, FIX_SUBJECT})
            if two_entry_preview_event.value.request.post_data_json.get("summary") != "":
                raise AssertionError("自动生成的摘要不应作为手工摘要提交给条目选择预览。")
            assert_draft_summary(two_entry_preview_event.value, page, entries, {FEATURE_ENTRY, FIX_ENTRY}, expect)
            two_entry_markdowns = response_markdowns(two_entry_preview_event.value, "部分选择后")
            expect_selection_count(section, 2, len(entries), expect)
            for audience in ("user", "developer"):
                button = page.locator(f"#release-draft-audience-{audience}")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                markdown = page.locator("#release-draft-markdown").input_value()
                expected = {FEATURE_ENTRY, FIX_ENTRY}
                assert_entry_presence(markdown, entries, expected)
                if markdown != two_entry_markdowns[audience]:
                    raise AssertionError(f"取消单个条目后，{audience} 版正文与真实预览 API 不一致。")
                assert_preview_entries(page, entries, expected, expect)
                expect(entry_checkbox(section, FEATURE_ENTRY)).to_be_checked()
                expect(entry_checkbox(section, FIX_ENTRY)).to_be_checked()
                expect(entry_checkbox(section, DEVELOPER_ENTRY)).not_to_be_checked()
                assert_download(
                    page,
                    download_dir,
                    two_entry_markdowns[audience],
                    f"two-{audience}",
                    "部分选择",
                    audience,
                )
                markdowns[audience] = markdown

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and len(response.request.post_data_json.get("commits", [])) == len(entries)
            ) as restored_preview_event:
                entry_checkbox(section, DEVELOPER_ENTRY).check()
            if not restored_preview_event.value.ok:
                raise AssertionError("恢复发布条目后的 Release 预览 API 请求失败。")
            assert_request_selection(
                restored_preview_event.value,
                {FEATURE_SUBJECT, FIX_SUBJECT, DEVELOPER_SUBJECT},
            )
            assert_draft_summary(restored_preview_event.value, page, entries, all_selected_entries, expect)
            restored_markdowns = response_markdowns(restored_preview_event.value, "恢复选择后")
            expect_selection_count(section, len(entries), len(entries), expect)
            for entry in entries:
                expect(entry_checkbox(section, entry)).to_be_checked()
            for audience in ("user", "developer"):
                button = page.locator(f"#release-draft-audience-{audience}")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                markdown = page.locator("#release-draft-markdown").input_value()
                expected = expected_audience_entries(audience, all_selected_entries)
                assert_entry_presence(markdown, entries, expected)
                if markdown != restored_markdowns[audience]:
                    raise AssertionError(f"恢复条目后，{audience} 版正文与真实预览 API 不一致。")
                assert_preview_entries(page, entries, expected, expect)
                assert_download(
                    page,
                    download_dir,
                    restored_markdowns[audience],
                    f"restored-{audience}",
                    "恢复全选",
                    audience,
                )

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and not response.request.post_data_json.get("commits")
            ) as final_clear_preview_event:
                clear_button.click()
            if not final_clear_preview_event.value.ok:
                raise AssertionError("再次清空发布条目后的 Release 预览 API 请求失败。")
            assert_request_selection(final_clear_preview_event.value, set())
            assert_draft_summary(final_clear_preview_event.value, page, entries, set(), expect)
            final_clear_markdowns = response_markdowns(final_clear_preview_event.value, "再次清空选择后")
            for audience in ("user", "developer"):
                assert_entry_presence(final_clear_markdowns.get(audience, ""), entries, set())
            expect_selection_count(section, 0, len(entries), expect)
            for entry in entries:
                expect(entry_checkbox(section, entry)).not_to_be_checked()
            empty_selection_hint = re.compile(
                r"(?:请|至少|尚未|没有|未|暂无).{0,16}(?:选择|勾选).{0,16}(?:发布)?(?:条目|变更)"
                r"|(?:发布)?(?:条目|变更).{0,16}(?:请|至少|尚未|没有|未选择)"
            )
            for audience in ("user", "developer"):
                button = page.locator(f"#release-draft-audience-{audience}")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                if page.locator("#release-draft-markdown").input_value() != final_clear_markdowns[audience]:
                    raise AssertionError(f"空选择时，{audience} 版正文与真实预览 API 不一致。")
                expect(section).to_contain_text(empty_selection_hint)
                expect(page.locator("#release-draft-copy")).to_be_disabled()
                expect(page.locator("#release-draft-download")).to_be_disabled()
                visual_preview = page.locator("#release-draft-preview-body")
                for entry in entries:
                    expect(visual_preview).not_to_contain_text(entry)
                print(f"PASS: 空选 / {audience} 预览一致，下载按钮禁用（无下载）")
            save_evidence_screenshot(page, evidence_dir / "empty-selection.png")

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and len(response.request.post_data_json.get("commits", [])) == 1
            ) as single_entry_preview_event:
                entry_checkbox(section, FEATURE_ENTRY).check()
            if not single_entry_preview_event.value.ok:
                raise AssertionError("选择单个发布条目后的 Release 预览 API 请求失败。")
            assert_request_selection(single_entry_preview_event.value, {FEATURE_SUBJECT})
            assert_draft_summary(single_entry_preview_event.value, page, entries, {FEATURE_ENTRY}, expect)
            single_entry_markdowns = response_markdowns(single_entry_preview_event.value, "单条选择后")
            expect_selection_count(section, 1, len(entries), expect)
            for audience in ("user", "developer"):
                button = page.locator(f"#release-draft-audience-{audience}")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                markdown = page.locator("#release-draft-markdown").input_value()
                assert_entry_presence(markdown, entries, {FEATURE_ENTRY})
                if markdown != single_entry_markdowns[audience]:
                    raise AssertionError(f"单条选择后，{audience} 版正文与真实预览 API 不一致。")
                assert_preview_entries(page, entries, {FEATURE_ENTRY}, expect)
                expect(entry_checkbox(section, FEATURE_ENTRY)).to_be_checked()
                expect(entry_checkbox(section, FIX_ENTRY)).not_to_be_checked()
                expect(entry_checkbox(section, DEVELOPER_ENTRY)).not_to_be_checked()
                assert_download(
                    page,
                    download_dir,
                    single_entry_markdowns[audience],
                    f"one-{audience}",
                    "单条选择",
                    audience,
                )

            save_evidence_screenshot(page, evidence_dir / "single-entry-selection.png")

            manual_summary = "本次发布的手工摘要应在条目切换后保留。"
            page.locator("#summary").fill(manual_summary)
            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and response.request.post_data_json.get("summary") == manual_summary
            ) as manual_summary_preview_event:
                page.locator("#release-draft-generate").click()
            if not manual_summary_preview_event.value.ok:
                raise AssertionError("生成手工摘要 Release 预览的 API 请求失败。")
            if manual_summary_preview_event.value.request.post_data_json.get("summary") != manual_summary:
                raise AssertionError("生成 Release 预览时没有保留手工编辑的发布摘要。")
            expect(page.locator("#summary")).to_have_value(manual_summary)
            if manual_summary_preview_event.value.json().get("draft", {}).get("summary") != manual_summary:
                raise AssertionError("Release 预览 API 未保留手工编辑的发布摘要。")

            with page.expect_response(
                lambda response: response.url.endswith("/api/preview")
                and response.request.post_data_json.get("release_draft") is True
                and len(response.request.post_data_json.get("commits", [])) == 2
            ) as manual_summary_selection_event:
                entry_checkbox(section, DEVELOPER_ENTRY).uncheck()
            if not manual_summary_selection_event.value.ok:
                raise AssertionError("保留手工摘要的 Release 条目切换 API 请求失败。")
            assert_request_selection(
                manual_summary_selection_event.value,
                {FEATURE_SUBJECT, FIX_SUBJECT},
            )
            if manual_summary_selection_event.value.request.post_data_json.get("summary") != manual_summary:
                raise AssertionError("条目切换时没有保留手工编辑的发布摘要。")
            expect(page.locator("#summary")).to_have_value(manual_summary)
            if manual_summary_selection_event.value.json().get("draft", {}).get("summary") != manual_summary:
                raise AssertionError("条目切换后的 Release 预览 API 未保留手工编辑的发布摘要。")

            if console_errors or page_errors or http_errors:
                raise AssertionError(
                    "浏览器运行异常："
                    f"console.error={console_errors}; pageerror={page_errors}; HTTP errors={http_errors}"
                )
        except Exception as error:
            browser_events["failure"] = f"{type(error).__name__}: {error}"
            if page is not None and not page.is_closed():
                try:
                    page.screenshot(path=str(evidence_dir / "failure.png"), full_page=True)
                except Exception as screenshot_error:
                    browser_events["failure_screenshot_error"] = (
                        f"{type(screenshot_error).__name__}: {screenshot_error}"
                    )
            raise
        finally:
            write_preview_exchanges(preview_responses, evidence_dir / "preview-exchanges.jsonl")
            write_browser_errors(browser_events, evidence_dir / "browser-errors.json")
            if context is not None:
                context.close()
            if browser is not None:
                browser.close()


def smoke_test() -> Path:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = cli_environment()
    evidence = Path(tempfile.mkdtemp(prefix="selected-release-entries-evidence-", dir=temp_root))
    download_dir = evidence / "downloads"
    download_dir.mkdir()
    server_log_path = evidence / "server.log"
    server_log_path.touch()
    preview_responses = []
    browser_events = {
        "console_errors": [],
        "page_errors": [],
        "http_errors": [],
    }
    try:
        with tempfile.TemporaryDirectory(prefix="selected-release-entries-smoke-", dir=temp_root) as temporary:
            workspace = Path(temporary)
            repo = workspace / "selected-release-entries-project"
            create_repository(repo)
            original_history = run_git(repo, "rev-list", "--all")
            server, base_url, server_log = start_server(repo, environment, server_log_path)
            browser_error: Exception | None = None
            try:
                run_browser(
                    repo,
                    download_dir,
                    evidence,
                    base_url,
                    preview_responses,
                    browser_events,
                )
            except Exception as error:
                browser_error = error
            finally:
                stop_server(server)
                server_log.close()
            if run_git(repo, "rev-list", "--all") != original_history:
                raise AssertionError("浏览器烟测意外修改了临时仓库的 Git 历史。")
            if browser_error is not None:
                raise RuntimeError(f"临时 Git 历史保持不变；{browser_error}") from browser_error
    except Exception as error:
        browser_events.setdefault("failure", f"{type(error).__name__}: {error}")
        write_browser_errors(browser_events, evidence / "browser-errors.json")
        error_message = str(error)
        for temporary_path in sorted({str(temp_root), str(temp_root.resolve())}, key=len, reverse=True):
            error_message = error_message.replace(temporary_path, "<系统临时目录>")
        existing_screenshots = [
            Path(evidence.name) / name
            for name in ("empty-selection.png", "single-entry-selection.png", "failure.png")
            if (evidence / name).exists()
        ]
        if existing_screenshots:
            evidence_message = (
                "截图路径（相对系统临时目录）："
                + ", ".join(str(path) for path in existing_screenshots)
            )
        else:
            evidence_message = f"截图尚未生成；证据目录（相对系统临时目录）：{evidence.name}"
        raise RuntimeError(f"{error_message}\n{evidence_message}") from error
    return evidence


def main() -> int:
    try:
        evidence = smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        print(f"Release 发布条目选择冒烟验证失败：{error}\n退出码：1", file=sys.stderr)
        return 1

    screenshot_paths = ", ".join(
        str(Path(evidence.name) / filename)
        for filename in ("empty-selection.png", "single-entry-selection.png")
    )
    preview_exchange_path = evidence / "preview-exchanges.jsonl"
    with preview_exchange_path.open(encoding="utf-8") as evidence_file:
        preview_exchange_count = sum(1 for line in evidence_file if line.strip())
    download_count = len(list((evidence / "downloads").glob("*.md")))
    print("Release 条目全选、部分选择、清空、受众切换、预览同步和下载冒烟验证通过。")
    print(f"真实 Release 预览 API 请求/响应：{preview_exchange_count} 组")
    print(f"下载 Markdown：{download_count} 份，均逐字节匹配预览")
    print(f"退出码：0")
    print(f"证据目录（相对系统临时目录）：{evidence.name}")
    print(f"截图路径（相对系统临时目录）：{screenshot_paths}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
