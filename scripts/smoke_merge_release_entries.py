#!/usr/bin/env python3
"""Verify merging related release entries through the local HTTP application."""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
BASELINE_REF = "v1.0"
RELEASE_REF = "v1.1"
PREVIEW_TITLE = "自动归纳的账户变更"
MERGED_TITLE = "统一后的账户格式变更"
MERGED_SUMMARY = "账户格式更新与迁移检测共同完成。"
FIRST_MIGRATION = "请先导出旧版账户索引。\n保留导出文件直至迁移验证通过。"
SECOND_MIGRATION = "确认迁移器报告成功。\n运行兼容性检查后再清除缓存。"
MERGED_MIGRATION = f"{FIRST_MIGRATION}\n\n---\n\n{SECOND_MIGRATION}"
FIRST_SUBJECT = "feat: 迁移账户存储格式"
SECOND_SUBJECT = "fix: 修正兼容字段检测"
UNTOUCHED_SUBJECT = "feat: 新增审计导出"


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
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
        details = [f"命令执行失败（退出码 {result.returncode}）：{command!r}"]
        if result.stdout:
            details.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"stderr:\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(repo: Path, *arguments: str) -> str:
    return run_command(
        ["git", "-C", str(repo), *arguments],
        cwd=ROOT,
    ).stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)


def make_repository(repo: Path) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "Release Merge Smoke")
    run_git(repo, "config", "user.email", "release-merge-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    commit(repo, "README.md", "初始版本\n", "chore: 初始化示例仓库")
    run_git(repo, "tag", BASELINE_REF)
    commit(repo, "src/account.py", "ACCOUNT_FORMAT = 2\n", FIRST_SUBJECT)
    commit(repo, "src/migration.py", "def check_compatibility(): pass\n", SECOND_SUBJECT)
    commit(repo, "src/audit.py", "def export_audit(): pass\n", UNTOUCHED_SUBJECT)
    run_git(repo, "tag", RELEASE_REF)


def reserve_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def request_json(base_url: str, path: str, payload: dict | None = None) -> dict:
    data = None
    headers = {}
    method = "GET"
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code} {path}: {body}") from error


def wait_for_server(
    process: subprocess.Popen[bytes],
    base_url: str,
    log_path: Path,
) -> None:
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"网页服务提前退出，请检查日志：{log_path}")
        try:
            with urlopen(f"{base_url}/commit-range-draft", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"网页服务未能启动，请检查日志：{log_path}")


def saved_draft(base_url: str, repo: Path) -> dict:
    query = urlencode(
        {
            "repo": str(repo),
            "from_ref": BASELINE_REF,
            "to_ref": RELEASE_REF,
        }
    )
    return request_json(base_url, f"/api/commit-range-draft/saved?{query}")


def assert_markdown(markdown: str, merged_entry: dict, untouched_entry: dict) -> None:
    if markdown.count(f"- {MERGED_TITLE}") != 1:
        raise AssertionError("Markdown 中合并后的用户条目没有恰好出现一次。")
    if markdown.count(f"- {untouched_entry['title']}") != 1:
        raise AssertionError("Markdown 未保留未合并条目，或该条目重复出现。")
    if markdown.index(f"- {MERGED_TITLE}") >= markdown.index(f"- {untouched_entry['title']}"):
        raise AssertionError("Markdown 条目顺序与已保存草稿不一致。")

    source_entries = merged_entry.get("source_entries")
    source_hashes = merged_entry.get("source_hashes")
    if not isinstance(source_hashes, list) or len(source_hashes) != 2:
        raise AssertionError("合并条目中的来源哈希与来源条目不一致。")
    if isinstance(source_entries, list) and source_hashes != [
        source["hash"] for source in source_entries
    ]:
        raise AssertionError("合并条目中的来源哈希与来源条目不一致。")
    rendered_lines = set(markdown.splitlines())
    source_titles = (
        [source.get("title") or source.get("subject") or "" for source in source_entries]
        if isinstance(source_entries, list)
        else [FIRST_SUBJECT.removeprefix("feat: "), SECOND_SUBJECT.removeprefix("fix: ")]
    )
    for source_title in source_titles:
        if f"- {source_title}" in rendered_lines or f"- {source_title} (破坏性变更)" in rendered_lines:
            raise AssertionError(f"Markdown 单独保留了已合并的源条目：{source_title}")

    if "(破坏性变更)" not in markdown:
        raise AssertionError("Markdown 未显示合并条目的破坏性变更标记。")
    if "迁移说明：" not in markdown:
        raise AssertionError("Markdown 未显示合并条目的迁移说明。")
    for migration_line in (*FIRST_MIGRATION.splitlines(), *SECOND_MIGRATION.splitlines()):
        if migration_line not in markdown:
            raise AssertionError(f"Markdown 缺少迁移文本：{migration_line}")
    if "来源提交：" not in markdown:
        raise AssertionError("Markdown 未标明合并条目的来源提交。")

    for source_hash in source_hashes:
        source_reference = f"{source_hash[:7]} ({source_hash})"
        if source_reference not in markdown:
            raise AssertionError(f"Markdown 缺少来源提交引用：{source_reference}")


def browser_entry_snapshot(entries) -> list[dict]:
    snapshot = []
    for entry in entries.all():
        snapshot.append(
            {
                "title": entry.locator('[data-field="title"]').input_value(),
                "category": entry.locator('[data-field="category"]').input_value(),
                "hidden": entry.locator('[data-field="hidden"]').is_checked(),
                "breaking_change": entry.locator('[data-field="breaking_change"]').is_checked(),
                "migration_steps": entry.locator('[data-field="migration_steps"]').input_value(),
                "merge_selected": entry.locator('[data-field="merge-selected"]').is_checked(),
            }
        )
    return snapshot


def open_entry_options(entry) -> None:
    entry.locator(".entry-options").evaluate("details => { details.open = true; }")


def browser_entry_semantics(entries) -> list[dict]:
    semantics = []
    for entry in entries.all():
        open_entry_options(entry)
        semantics.append(
            {
                "title": entry.locator('[data-field="title"]').input_value(),
                "category": entry.locator('[data-field="category"]').input_value(),
                "hidden": entry.locator('[data-field="hidden"]').is_checked(),
                "breaking_change": entry.locator('[data-field="breaking_change"]').is_checked(),
                "migration_steps": entry.locator('[data-field="migration_steps"]').input_value(),
            }
        )
    return semantics


def run_browser_smoke(base_url: str, repo: Path, screenshot_path: Path) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError("浏览器烟测需要当前环境中已有的 Playwright Python 包。") from error

    page_errors: list[str] = []
    console_errors: list[str] = []
    server_errors: list[str] = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page(
                    viewport={"width": 1440, "height": 1600},
                    device_scale_factor=1,
                )
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: console_errors.append(message.text)
                    if message.type == "error"
                    else None,
                )
                page.on(
                    "response",
                    lambda response: server_errors.append(
                        f"HTTP {response.status} {response.url}"
                    )
                    if response.status >= 500
                    else None,
                )
                page.goto(f"{base_url}/commit-range-draft", wait_until="domcontentloaded")

                page.locator("#repo").fill(str(repo))
                page.locator("#from-ref").fill(BASELINE_REF)
                page.locator("#to-ref").fill(RELEASE_REF)
                page.locator("#title").fill("账户格式发布说明")
                with page.expect_response(
                    lambda response: response.url.endswith("/api/commit-range-draft/load")
                    and response.request.method == "POST",
                    timeout=10000,
                ) as load_response_info:
                    page.locator("#load").click()
                load_response = load_response_info.value
                if not load_response.ok:
                    raise AssertionError(f"浏览器读取 Git 范围失败：HTTP {load_response.status}")
                loaded_payload = load_response.json()
                original_entries = loaded_payload.get("entries")
                if not isinstance(original_entries, list) or len(original_entries) != 3:
                    raise AssertionError("浏览器加载时未取得三条真实 Git 提交。")
                original_hashes = [entry["hash"] for entry in original_entries]
                page.locator("#status").get_by_text("已读取 3 条提交").wait_for(timeout=10000)

                entries = page.locator("#entry-list .entry")
                if entries.count() != 3:
                    raise AssertionError("浏览器读取提交范围后未显示三条原始草稿条目。")
                for index, subject in enumerate((FIRST_SUBJECT, SECOND_SUBJECT, UNTOUCHED_SUBJECT)):
                    if subject not in entries.nth(index).locator(".entry-meta").inner_text():
                        raise AssertionError("浏览器条目顺序与真实 Git 提交范围不一致。")

                open_entry_options(entries.nth(0))
                entries.nth(0).locator('[data-field="migration_steps"]').fill(FIRST_MIGRATION)
                second_entry = entries.nth(1)
                open_entry_options(second_entry)
                second_entry.locator('[data-field="breaking_change"]').check()
                second_entry.locator('[data-field="migration_steps"]').fill(SECOND_MIGRATION)

                # Select in reverse click order to verify Git-range ordering in the preview.
                second_entry.locator('[data-field="merge-selected"]').check()
                entries.nth(0).locator('[data-field="merge-selected"]').check()
                merge_button = page.locator("#merge-selected")
                merge_button.wait_for(state="visible")
                if merge_button.is_disabled():
                    raise AssertionError("选择两条草稿条目后合并按钮仍处于禁用状态。")

                saved_before_cancel = saved_draft(base_url, repo)
                if saved_before_cancel != {"found": False, "saved_draft": None}:
                    raise AssertionError("浏览器草稿开始时不应存在已保存的提交范围草稿。")
                entries_before_cancel = browser_entry_snapshot(entries)
                merge_button.click()
                merge_panel = page.locator("#merge-preview-panel")
                merge_panel.wait_for(state="visible")
                page.locator("#merge-source-count").get_by_text("2 条来源提交").wait_for()
                source_rows = page.locator("#merge-source-presentation .source-list li")
                if source_rows.count() != 2:
                    raise AssertionError("合并预览未显示两条完整来源提交。")
                preview_hashes = [row.locator("code").inner_text() for row in source_rows.all()]
                if preview_hashes != original_hashes[:2]:
                    raise AssertionError("浏览器合并预览未按 Git 提交顺序展示来源哈希。")

                page.locator("#cancel-merge").click()
                merge_panel.wait_for(state="hidden")
                if entries.count() != 3:
                    raise AssertionError("取消合并预览后，浏览器草稿条目数量发生变化。")
                if browser_entry_snapshot(entries) != entries_before_cancel:
                    raise AssertionError("取消合并预览后，浏览器草稿字段发生变化。")
                if saved_draft(base_url, repo) != saved_before_cancel:
                    raise AssertionError("取消合并预览后，已保存草稿状态发生变化。")
                if page.locator("#status").inner_text() != "已取消合并预览，草稿保持不变。":
                    raise AssertionError("浏览器未显示取消预览且保留原草稿的状态。")

                # Recreate the preview, apply it, then merge that row with the remaining row.
                entries.nth(1).locator('[data-field="merge-selected"]').check()
                entries.nth(0).locator('[data-field="merge-selected"]').check()
                merge_button.click()
                merge_panel.wait_for(state="visible")
                page.locator("#merge-title").fill(MERGED_TITLE)
                page.locator("#merge-summary").fill(MERGED_SUMMARY)
                page.locator("#confirm-merge").click()
                merge_panel.wait_for(state="hidden")
                if entries.count() != 2:
                    raise AssertionError("确认第一次合并后未将两个来源替换为一条草稿条目。")
                merged_title = entries.nth(0).locator('[data-field="title"]')
                if merged_title.input_value() != MERGED_TITLE:
                    raise AssertionError("第一次合并未保留用户编辑后的合并标题。")
                if entries.nth(1).locator('[data-field="title"]').input_value() != untouched_source_title():
                    raise AssertionError("第一次合并改变了未选条目的位置或标题。")

                # A second merge exercises the persisted source-hash chain through the UI.
                entries.nth(1).locator('[data-field="merge-selected"]').check()
                entries.nth(0).locator('[data-field="merge-selected"]').check()
                merge_button.click()
                merge_panel.wait_for(state="visible")
                page.locator("#merge-source-count").get_by_text("3 条来源提交").wait_for()
                source_rows = page.locator("#merge-source-presentation .source-list li")
                if source_rows.count() != 3:
                    raise AssertionError("第二次合并未展开三条原始来源提交。")
                second_preview_hashes = [row.locator("code").inner_text() for row in source_rows.all()]
                if second_preview_hashes != original_hashes:
                    raise AssertionError("多阶段合并丢失或重排了任一原始来源提交。")
                if page.locator("#merge-breaking").is_checked() is not True:
                    raise AssertionError("第二次合并未继承第一阶段的破坏性变更标记。")
                if page.locator("#merge-migration").input_value() != MERGED_MIGRATION:
                    raise AssertionError("第二次合并未逐字保留第一阶段的迁移文本。")

                final_title = "统一后的账户格式与兼容变更"
                page.locator("#merge-title").fill(final_title)
                page.locator("#merge-summary").fill("三个提交共同完成账户格式升级。")
                page.locator("#confirm-merge").click()
                merge_panel.wait_for(state="hidden")
                if (
                    entries.count() != 1
                    or entries.nth(0).locator('[data-field="title"]').input_value() != final_title
                ):
                    raise AssertionError("第二次合并后草稿未显示一条完整的合并条目。")
                expected_reopened_semantics = browser_entry_semantics(entries)

                page.locator("#save-draft").click()
                page.locator("#status").get_by_text("草稿已保存").wait_for(timeout=10000)
                page.reload(wait_until="domcontentloaded")
                page.locator("#repo").fill(str(repo))
                page.locator("#from-ref").fill(BASELINE_REF)
                page.locator("#to-ref").fill(RELEASE_REF)
                page.locator("#title").fill("账户格式发布说明")
                page.locator("#reopen-draft").click()
                page.locator("#status").get_by_text("已重新打开 1 条已保存条目").wait_for(timeout=10000)

                reopened_entry = page.locator("#entry-list .entry").first
                reopened_semantics = browser_entry_semantics(page.locator("#entry-list .entry"))
                if reopened_semantics != expected_reopened_semantics:
                    raise AssertionError("浏览器重新打开草稿后，合并条目的标题、分类、隐藏状态、破坏性标记或迁移步骤发生变化。")
                reopened_source_details = reopened_entry.locator(".source-details")
                reopened_source_details.locator("summary").click()
                reopened_source_rows = reopened_source_details.locator(".source-list li")
                if reopened_source_rows.count() != 3:
                    raise AssertionError("重新打开后未保留三条原始来源提交详情。")
                reopened_hashes = [row.locator("code").inner_text() for row in reopened_source_rows.all()]
                if reopened_hashes != original_hashes:
                    raise AssertionError("重新打开后来源提交顺序或哈希发生变化。")

                page.locator("#preview").click()
                page.locator("#preview-panel").wait_for(state="visible")
                markdown = page.locator("#markdown-output").inner_text()
                if markdown.count(f"- {final_title} (破坏性变更)") != 1:
                    raise AssertionError("浏览器 Markdown 预览未显示唯一的最终破坏性合并条目。")
                for migration_line in (*FIRST_MIGRATION.splitlines(), *SECOND_MIGRATION.splitlines()):
                    if migration_line not in markdown:
                        raise AssertionError(f"浏览器 Markdown 预览缺少迁移文本：{migration_line}")
                if "迁移说明：" not in markdown or "来源提交：" not in markdown:
                    raise AssertionError("浏览器 Markdown 预览缺少迁移说明或来源提交标签。")
                for source_hash in original_hashes:
                    if f"{source_hash[:7]} ({source_hash})" not in markdown:
                        raise AssertionError(f"浏览器 Markdown 预览缺少完整来源哈希：{source_hash}")
                if FIRST_SUBJECT.removeprefix("feat: ") in markdown or SECOND_SUBJECT.removeprefix("fix: ") in markdown:
                    raise AssertionError("浏览器 Markdown 预览单独保留了已合并的源条目标题。")

                with page.expect_download(timeout=10000) as download_info:
                    page.locator("#download").click()
                download = download_info.value
                if download.suggested_filename != f"{final_title}.md":
                    raise AssertionError("浏览器导出文件名与发布说明标题不一致。")
                exported_markdown = Path(download.path()).read_text(encoding="utf-8")
                if exported_markdown != markdown:
                    raise AssertionError("浏览器导出的 Markdown 与页面预览内容不一致。")
                page.locator("#status").get_by_text("Markdown 已下载").wait_for(timeout=10000)

                screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(screenshot_path), full_page=True)
                if page_errors:
                    raise AssertionError(f"浏览器页面运行时错误：{page_errors[0]}")
                if console_errors:
                    raise AssertionError(f"浏览器控制台错误：{console_errors[0]}")
                if server_errors:
                    raise AssertionError(f"浏览器请求返回服务端错误：{server_errors[0]}")
            finally:
                browser.close()
    except (AssertionError, OSError, RuntimeError, ValueError, KeyError):
        raise
    except Exception as error:
        raise RuntimeError(f"浏览器 UI 冒烟验证失败：{error}") from error


def untouched_source_title() -> str:
    return UNTOUCHED_SUBJECT.removeprefix("feat: ")


def run_smoke(base_url: str, repo: Path) -> None:
    range_payload = {
        "repo": str(repo),
        "from_ref": BASELINE_REF,
        "to_ref": RELEASE_REF,
        "title": "账户格式发布说明",
    }
    loaded = request_json(base_url, "/api/commit-range-draft/load", range_payload)
    original_entries = loaded.get("entries")
    if not isinstance(original_entries, list) or len(original_entries) != 3:
        raise AssertionError("真实 Git 范围应生成三条原始草稿条目。")
    if [entry.get("subject") for entry in original_entries] != [
        FIRST_SUBJECT,
        SECOND_SUBJECT,
        UNTOUCHED_SUBJECT,
    ]:
        raise AssertionError("真实 Git 范围中的提交顺序或提交主题不符合烟测数据。")

    first_source, second_source, untouched_source = original_entries
    edited_sources = [dict(entry) for entry in original_entries]
    edited_sources[0]["migration_steps"] = FIRST_MIGRATION
    edited_sources[1]["breaking_change"] = True
    edited_sources[1]["migration_steps"] = SECOND_MIGRATION
    selected_hashes = [second_source["hash"], first_source["hash"]]
    merge_payload = {
        **range_payload,
        "entries": edited_sources,
        "selected_hashes": selected_hashes,
        "title": PREVIEW_TITLE,
        "summary": MERGED_SUMMARY,
    }

    before_cancel = saved_draft(base_url, repo)
    if before_cancel != {"found": False, "saved_draft": None}:
        raise AssertionError("临时草稿开始时不应存在已保存的提交范围草稿。")
    first_preview = request_json(
        base_url,
        "/api/commit-range-draft/merge-preview",
        merge_payload,
    )
    preview_entry = first_preview.get("entry")
    if not isinstance(preview_entry, dict):
        raise AssertionError("合并预览响应缺少合并后的草稿条目。")
    expected_source_hashes = [first_source["hash"], second_source["hash"]]
    if preview_entry.get("source_hashes") != expected_source_hashes:
        raise AssertionError("合并预览未按 Git 提交顺序保留两个来源哈希。")
    if preview_entry.get("breaking_change") is not True:
        raise AssertionError("任一来源标记为破坏性变更时，合并条目应保留该标记。")
    if preview_entry.get("migration_steps") != MERGED_MIGRATION:
        raise AssertionError("合并预览未逐字保留两个来源的迁移文本。")

    # Discard the preview to model cancel. The route must leave both Git data and
    # persisted draft data untouched until the user confirms and saves the merge.
    cancelled_reload = request_json(base_url, "/api/commit-range-draft/load", range_payload)
    if cancelled_reload.get("entries") != original_entries:
        raise AssertionError("取消合并预览后，重新读取的原始草稿条目发生变化。")
    if saved_draft(base_url, repo) != before_cancel:
        raise AssertionError("取消合并预览后，已保存草稿状态发生变化。")

    confirmed = request_json(
        base_url,
        "/api/commit-range-draft/merge-preview",
        merge_payload,
    )
    merged_entry = dict(confirmed["entry"])
    merged_entry["title"] = MERGED_TITLE
    merged_entry["summary"] = MERGED_SUMMARY
    if merged_entry.get("migration_steps") != MERGED_MIGRATION:
        raise AssertionError("确认前的合并条目未保留完整迁移文本。")
    if merged_entry.get("breaking_change") is not True:
        raise AssertionError("确认前的合并条目未保留破坏性变更标记。")
    if merged_entry.get("source_hashes") != expected_source_hashes:
        raise AssertionError("确认前的合并条目未保留全部来源哈希。")

    saved_entries = [merged_entry, dict(untouched_source)]
    save_payload = {
        "repo": str(repo),
        "from_ref": BASELINE_REF,
        "to_ref": RELEASE_REF,
        "title": range_payload["title"],
        "entries": saved_entries,
        "merge_duplicates": False,
    }
    saved = request_json(
        base_url,
        "/api/commit-range-draft/saved",
        save_payload,
    )
    if not saved.get("found") or not isinstance(saved.get("saved_draft"), dict):
        raise AssertionError("合并后的草稿未成功保存。")
    reopened = saved_draft(base_url, repo)
    if reopened != saved:
        raise AssertionError("重新打开的草稿与保存响应不一致。")
    reopened_draft = reopened["saved_draft"]
    reopened_entries = reopened_draft.get("entries")
    if not isinstance(reopened_entries, list) or len(reopened_entries) != 2:
        raise AssertionError("重新打开的草稿未保留一条合并条目和一条原始条目。")
    reopened_merged, reopened_untouched = reopened_entries
    if reopened_merged.get("title") != MERGED_TITLE:
        raise AssertionError("重新打开的草稿未保留编辑后的合并标题。")
    if reopened_merged.get("source_hashes") != expected_source_hashes:
        raise AssertionError("重新打开的草稿未保留两个有序来源哈希。")
    if reopened_merged.get("breaking_change") is not True:
        raise AssertionError("重新打开的草稿未保留破坏性变更标记。")
    if reopened_merged.get("migration_steps") != MERGED_MIGRATION:
        raise AssertionError("重新打开的草稿未逐字保留两个来源的迁移文本。")
    for field in ("hash", "title", "subject", "category"):
        if reopened_untouched.get(field) != untouched_source.get(field):
            raise AssertionError(f"重新打开的草稿未保留第三条原始条目的 {field} 字段。")

    preview_payload = {
        **save_payload,
        "title": reopened_draft["title"],
        "entries": reopened_entries,
    }
    preview = request_json(
        base_url,
        "/api/commit-range-draft/preview",
        preview_payload,
    )
    exported = request_json(
        base_url,
        "/api/commit-range-draft/export",
        preview_payload,
    )
    markdown = preview.get("markdown")
    if not isinstance(markdown, str) or exported.get("markdown") != markdown:
        raise AssertionError("Markdown 预览与导出内容不一致。")
    assert_markdown(markdown, reopened_merged, reopened_untouched)


def smoke_test() -> Path:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )

    with tempfile.TemporaryDirectory(
        prefix="release-merge-smoke-",
        dir=temp_root,
    ) as temporary:
        workdir = Path(temporary)
        api_repo = workdir / "api-repository"
        browser_repo = workdir / "browser-repository"
        make_repository(api_repo)
        make_repository(browser_repo)

        port = reserve_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path = workdir / "server.log"
        with log_path.open("wb") as log_file:
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "release_notes_studio",
                    "web",
                    "--repo",
                    str(browser_repo),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_server(server, base_url, log_path)
                run_smoke(base_url, api_repo)
                screenshot_path = temp_root / "release_merge_smoke.png"
                run_browser_smoke(base_url, browser_repo, screenshot_path)
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)

    return screenshot_path


def main() -> int:
    try:
        screenshot_path = smoke_test()
    except (
        AssertionError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
    ) as error:
        print(f"合并发布条目冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print(f"合并发布条目 HTTP 和浏览器 UI 冒烟验证通过。截图：{screenshot_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
