"""Run Chromium acceptance for merging editorial release entries."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts" / "editorial-entry-merge"
FROM_TAG = "v1.0"
TO_TAG = "v2.0"
FEATURE = "feat: 增加批量导出"
BREAKING_FIX = "fix: 更新导出配置"
UNMERGED = "refactor: 优化渲染流程"
MERGED_TITLE = "整合导出功能与配置更新"
MERGED_BODY = "新增批量导出，并说明配置升级要求。"
BREAKING_MIGRATION = "升级前备份旧配置，再将 export_name 改为 output_name。"
RELEASE_TITLE = "合并条目验收项目 v2.0 发布说明"


def command(arguments: list[str], *, cwd: Path = ROOT) -> str:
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


def create_repository(repo: Path) -> list[dict[str, str]]:
    repo.mkdir()
    command(["git", "init", "--quiet", "--initial-branch=main"], cwd=repo)
    command(
        [
            "git",
            "remote",
            "add",
            "origin",
            "https://github.com/editorial-entry-merge-smoke/example.git",
        ],
        cwd=repo,
    )
    for key, value in {
        "user.name": "编辑条目合并烟测",
        "user.email": "editorial-merge-smoke@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        command(["git", "config", key, value], cwd=repo)

    entries = [
        ("README.md", "中文条目合并烟测项目。\n", "chore: 初始化烟测项目"),
        ("src/export.py", "def export_items():\n    return []\n", FEATURE),
        ("config/export.toml", "export_name = 'release.csv'\n", BREAKING_FIX),
        ("src/renderer.py", "def render_notes():\n    return ''\n", UNMERGED),
    ]
    commits: list[dict[str, str]] = []
    for index, (filename, content, subject) in enumerate(entries):
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        command(["git", "add", "--", filename], cwd=repo)
        command(["git", "commit", "--quiet", "-m", subject], cwd=repo)
        commit_hash = command(["git", "rev-parse", "HEAD"], cwd=repo)
        commits.append({"subject": subject, "hash": commit_hash})
        if index == 0:
            command(["git", "tag", FROM_TAG], cwd=repo)
    command(["git", "tag", TO_TAG], cwd=repo)
    return commits


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for_server(server: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("Release Notes Studio server exited before becoming ready.")
        try:
            with urlopen(base_url, timeout=1):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("Release Notes Studio server did not become ready.")


def start_server(repo: Path, environment: dict[str, str]) -> tuple[subprocess.Popen, str]:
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
    wait_for_server(server, base_url)
    return server, base_url


def stop_server(server: subprocess.Popen) -> None:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def check(record: dict, name: str, passed: bool, detail: object = None) -> None:
    record["checks"].append({"name": name, "passed": passed, "detail": detail})
    if not passed:
        raise AssertionError(name)


def select_merge_sources(page) -> None:
    for subject in (FEATURE, BREAKING_FIX):
        checkbox = page.get_by_label(f"合并条目 {subject}", exact=True)
        if not checkbox.is_checked():
            checkbox.check()


def start_browser(playwright, record: dict):
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    launch_options = (
        {"executable_path": executable}
        if executable
        else {"channel": "chromium-headless-shell"}
    )
    browser = playwright.chromium.launch(**launch_options, headless=True)
    context = browser.new_context(
        viewport={"width": 1600, "height": 1050},
        locale="zh-CN",
        accept_downloads=True,
    )
    page = context.new_page()
    page.set_default_timeout(20_000)
    page.on("pageerror", lambda error: record["page_errors"].append(str(error)))
    page.on(
        "console",
        lambda message: record["console_errors"].append(message.text)
        if message.type == "error"
        else None,
    )
    page.on(
        "requestfailed",
        lambda request: record["failed_requests"].append(
            {"url": request.url, "failure": request.failure}
        ),
    )
    page.on(
        "response",
        lambda response: record["http_errors"].append(
            {"url": response.url, "status": response.status}
        )
        if response.status >= 400
        else None,
    )
    record["browser"] = {
        "engine": "Chromium",
        "version": browser.version,
        "executable": Path(executable).name if executable else "chrome-headless-shell",
        "headless": True,
    }
    return browser, context, page


def prepare_range(page, repo: Path, base_url: str) -> None:
    page.goto(base_url, wait_until="networkidle")
    expect(page.locator("#repo")).to_have_value(str(repo))
    page.locator("#from-tag").fill(FROM_TAG)
    page.locator("#to-tag").fill(TO_TAG)
    page.locator("#generate").click()
    expect(page.locator("#confirm-selection")).to_be_enabled()
    expect(page.locator("#candidate-list input[type=checkbox]")).to_have_count(3)
    page.locator("#confirm-selection").click()
    expect(page.locator("#workspace")).to_be_visible()
    expect(page.locator("#commit-list article.commit")).to_have_count(3)


def exercise_merge(page, record: dict, expected_hashes: list[str]) -> None:
    page.get_by_label(f"标记为破坏性变更：{BREAKING_FIX}", exact=True).check()
    page.get_by_label(f"编辑迁移步骤：{BREAKING_FIX}", exact=True).fill(BREAKING_MIGRATION)
    page.get_by_label(f"纳入用户版：{FEATURE}", exact=True).uncheck()

    select_merge_sources(page)
    page.locator("#merge-release-items").click()
    expect(page.locator("#merge-release-items-dialog")).to_be_visible()
    page.locator("#merge-release-title").fill("取消后保留的临时标题")
    page.locator("#merge-release-body").fill("取消路径的临时正文。")
    expect(page.locator("#merge-release-preview")).to_contain_text("取消后保留的临时标题")
    expect(page.locator("#merge-release-preview")).to_contain_text("取消路径的临时正文。")
    OUTPUT.joinpath("merge-dialog.png").parent.mkdir(parents=True, exist_ok=True)
    page.locator("#merge-release-items-dialog").screenshot(
        path=str(OUTPUT / "merge-dialog.png")
    )
    page.locator("#merge-release-items-cancel").click()
    expect(page.locator("#merge-release-items-dialog")).to_be_hidden()
    expect(page.locator("#commit-list article.commit")).to_have_count(3)
    for subject in (FEATURE, BREAKING_FIX, UNMERGED):
        expect(page.locator("#commit-list")).to_contain_text(subject)
    check(
        record,
        "Cancel leaves all source entries intact",
        page.locator("#commit-list article.commit").count() == 3
        and all(
            page.locator("#commit-list").get_by_text(subject, exact=True).count() == 1
            for subject in (FEATURE, BREAKING_FIX, UNMERGED)
        ),
    )

    select_merge_sources(page)
    page.locator("#merge-release-items").click()
    expect(page.locator("#merge-release-items-dialog")).to_be_visible()
    page.locator("#merge-release-title").fill(MERGED_TITLE)
    page.locator("#merge-release-body").fill(MERGED_BODY)
    expect(page.locator("#merge-release-preview")).to_contain_text(MERGED_TITLE)
    expect(page.locator("#merge-release-preview")).to_contain_text(MERGED_BODY)
    page.locator("#merge-release-items-confirm").click()
    expect(page.locator("#merge-release-items-dialog")).to_be_hidden()
    expect(page.locator("#commit-list article.commit")).to_have_count(2)
    expect(page.locator("#commit-list")).to_contain_text(MERGED_TITLE)
    expect(page.locator("#commit-list")).to_contain_text(UNMERGED)

    merged = page.evaluate(
        "state.commits.find((item) => item.subject === arguments[0])",
        MERGED_TITLE,
    )
    check(
        record,
        "Confirmed merge replaces the two selected rows with one editorial entry",
        bool(merged)
        and merged.get("hash") == expected_hashes[0]
        and merged.get("source_hashes") == expected_hashes
        and merged.get("body") == MERGED_BODY,
        merged,
    )
    metadata = merged.get("source_metadata", []) if merged else []
    metadata_hashes = [entry.get("hash") for entry in metadata]
    check(
        record,
        "Merged entry keeps source edit metadata in row order",
        metadata_hashes == expected_hashes
        and metadata[0].get("user_included") is False
        and metadata[0].get("breaking_change") is False
        and metadata[1].get("user_included") is True
        and metadata[1].get("breaking_change") is True
        and metadata[1].get("migration_steps") == BREAKING_MIGRATION,
        metadata,
    )
    record["merged_item"] = merged


def generate_downloads_and_save(page, record: dict) -> dict[str, str]:
    page.locator("#title").fill(RELEASE_TITLE)
    page.locator("#release-date").fill("2026-12-16")
    page.locator("#summary").fill("合并编辑条目，并保留原始提交的来源与迁移信息。")
    with page.expect_response(
        lambda response: response.url.endswith("/api/preview")
        and response.request.post_data_json.get("release_draft") is True
    ) as preview_event:
        page.locator("#release-draft-generate").click()
    response = preview_event.value
    expect(page.locator("#release-draft-status")).to_contain_text("已生成")
    preview = response.json()
    check(
        record,
        "Both audience editions are generated after merging",
        response.ok and set(preview["markdowns"]) == {"user", "developer"},
    )

    markdowns: dict[str, str] = {}
    downloads = OUTPUT / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    for audience in ("user", "developer"):
        page.locator(f"#release-draft-audience-{audience}").click()
        expect(page.locator(f"#release-draft-audience-{audience}")).to_have_attribute(
            "aria-pressed", "true"
        )
        markdown = page.locator("#release-draft-markdown").input_value()
        markdowns[audience] = markdown
        required = (RELEASE_TITLE, MERGED_TITLE, MERGED_BODY, BREAKING_MIGRATION)
        check(
            record,
            f"{audience} Markdown includes the merged entry and its migration text",
            all(text in markdown for text in required)
            and (FEATURE not in markdown)
            and (BREAKING_FIX not in markdown),
        )
        check(
            record,
            f"{audience} browser Markdown matches the preview response",
            markdown == preview["markdowns"][audience],
        )
        page.locator("#release-draft-markdown").evaluate(
            "element => { element.style.height = 'auto'; element.style.height = `${element.scrollHeight + 4}px`; }"
        )
        screenshot = OUTPUT / f"merged-release-{audience}.png"
        page.locator(".release-draft-export").screenshot(path=str(screenshot))
        with page.expect_download() as download_event:
            page.locator("#release-draft-download").click()
        download = download_event.value
        destination = downloads / f"{audience}.md"
        download.save_as(destination)
        check(
            record,
            f"{audience} download matches the browser Markdown",
            destination.read_text(encoding="utf-8") == markdown,
            download.suggested_filename,
        )

    page.locator("#release-draft-audience-user").click()
    page.locator("#release-draft-save").click()
    expect(page.locator("#release-draft-save-status")).to_contain_text("已保存")
    check(record, "Merged Release draft saves through the browser", True)
    record["markdowns"] = markdowns
    record["downloads"] = {
        audience: str((downloads / f"{audience}.md").relative_to(ROOT))
        for audience in ("user", "developer")
    }
    record["screenshots"] = {
        "merge_dialog": str((OUTPUT / "merge-dialog.png").relative_to(ROOT)),
        "user": str((OUTPUT / "merged-release-user.png").relative_to(ROOT)),
        "developer": str((OUTPUT / "merged-release-developer.png").relative_to(ROOT)),
    }
    return markdowns


def reopen_saved_draft(playwright, record: dict, repo: Path, base_url: str, expected_hashes: list[str], markdowns: dict[str, str]) -> None:
    browser, context, page = start_browser(playwright, record)
    try:
        page.goto(base_url, wait_until="networkidle")
        expect(page.locator("#repo")).to_have_value(str(repo))
        page.locator("#from-tag").fill(FROM_TAG)
        page.locator("#to-tag").fill(TO_TAG)
        expect(page.locator("#release-draft-open")).to_be_enabled()
        page.locator("#release-draft-open").click()
        expect(page.locator("#release-draft-status")).to_contain_text("已打开")
        restored = page.evaluate(
            "state.commits.find((item) => item.subject === arguments[0])",
            MERGED_TITLE,
        )
        restored_metadata = restored.get("source_metadata", []) if restored else []
        check(
            record,
            "Saved draft restores ordered source hashes and source metadata after server restart",
            bool(restored)
            and restored.get("source_hashes") == expected_hashes
            and [entry.get("hash") for entry in restored_metadata] == expected_hashes
            and restored_metadata[0].get("user_included") is False
            and restored_metadata[0].get("breaking_change") is False
            and restored_metadata[1].get("user_included") is True
            and restored_metadata[1].get("breaking_change") is True
            and restored_metadata[1].get("migration_steps") == BREAKING_MIGRATION,
            {"item": restored, "source_metadata": restored_metadata},
        )
        for audience in ("user", "developer"):
            page.locator(f"#release-draft-audience-{audience}").click()
            check(
                record,
                f"Saved {audience} Markdown survives server restart",
                page.locator("#release-draft-markdown").input_value() == markdowns[audience],
            )
    finally:
        context.close()
        browser.close()


def run_acceptance(record: dict) -> None:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temporary_root.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )

    with tempfile.TemporaryDirectory(
        prefix="editorial-entry-merge-",
        dir=temporary_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "中文条目合并烟测项目"
        fixture = create_repository(repo)
        record["fixture"] = {
            "repository": "temporary tagged Git repository",
            "from_tag": FROM_TAG,
            "to_tag": TO_TAG,
            "commits": fixture,
        }
        expected_hashes = [
            next(item["hash"] for item in fixture if item["subject"] == subject)
            for subject in (FEATURE, BREAKING_FIX)
        ]

        with sync_playwright() as playwright:
            server, base_url = start_server(repo, environment)
            browser = None
            context = None
            try:
                browser, context, page = start_browser(playwright, record)
                prepare_range(page, repo, base_url)
                check(
                    record,
                    "Tagged Git range provides the three expected source entries",
                    page.locator("#commit-list article.commit").count() == 3,
                )
                exercise_merge(page, record, expected_hashes)
                markdowns = generate_downloads_and_save(page, record)
                context.close()
                browser.close()
                context = None
                browser = None
            finally:
                if context is not None:
                    context.close()
                if browser is not None:
                    browser.close()
                stop_server(server)

            restarted_server, restarted_url = start_server(repo, environment)
            try:
                reopen_saved_draft(
                    playwright,
                    record,
                    repo,
                    restarted_url,
                    expected_hashes,
                    markdowns,
                )
            finally:
                stop_server(restarted_server)

        check(record, "Browser reports no JavaScript errors", not record["page_errors"], record["page_errors"])
        check(record, "Browser reports no failed requests", not record["failed_requests"], record["failed_requests"])
        check(record, "Browser reports no HTTP errors", not record["http_errors"], record["http_errors"])
        check(record, "Browser reports no console errors", not record["console_errors"], record["console_errors"])


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    record = {
        "command": "python scripts/smoke_editorial_entry_merge.py",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "source_commit": command(["git", "rev-parse", "HEAD"]),
        "tested_source_sha256": {
            filename: hashlib.sha256((ROOT / filename).read_bytes()).hexdigest()
            for filename in (
                "release_notes_studio/web.py",
                "release_notes_studio/static/index.html",
                "release_notes_studio/release_draft/core.py",
            )
        },
        "checks": [],
        "page_errors": [],
        "console_errors": [],
        "failed_requests": [],
        "http_errors": [],
        "result": "failed",
    }
    try:
        run_acceptance(record)
        record["result"] = "passed"
    except Exception as error:  # noqa: BLE001 - retain browser failures in the acceptance record.
        record["error"] = f"{type(error).__name__}: {error}"
    finally:
        record["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        public_record = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
        for private_path, replacement in (
            (str(ROOT), "<workspace>"),
            (str(Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()), "<TMPDIR>"),
            (str(Path.home()), "<home>"),
        ):
            public_record = public_record.replace(private_path, replacement)
        (OUTPUT / "acceptance.json").write_text(public_record, encoding="utf-8")
    summary = {
        "result": record["result"],
        "passed_checks": sum(item["passed"] for item in record["checks"]),
        "total_checks": len(record["checks"]),
        "record": str((OUTPUT / "acceptance.json").relative_to(ROOT)),
        "error": record.get("error"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if record["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
