"""Exercise Release editorial entry selection and Markdown download in Chromium."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, BinaryIO, Mapping, Sequence
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
TITLE = "发布条目编辑选择烟测项目 v1.1"
FEATURE_SUBJECTS = ("feat: 增加批量导出", "feat: 支持多工作区")
FIX_SUBJECTS = ("fix: 修复 CSV 编码", "fix: 改善错误提示")
PERF_SUBJECTS = ("perf: 缓存依赖图", "perf: 优化索引构建")
ALL_SUBJECTS = FEATURE_SUBJECTS + FIX_SUBJECTS + PERF_SUBJECTS
ENTRY_BY_SUBJECT = {
    "feat: 增加批量导出": "增加批量导出",
    "feat: 支持多工作区": "支持多工作区",
    "fix: 修复 CSV 编码": "修复 CSV 编码",
    "fix: 改善错误提示": "改善错误提示",
    "perf: 缓存依赖图": "缓存依赖图",
    "perf: 优化索引构建": "优化索引构建",
}
OMITTED_SUBJECT = FIX_SUBJECTS[1]
REFERENCE_TITLE = "发布导出指南"
REFERENCE_URL = "https://example.invalid/guides/export"


def run_command(
    arguments: list[str], *, cwd: Path, environment: dict[str, str] | None = None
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
        "user.name": "Release 编辑选择烟测",
        "user.email": "release-editorial-selection@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        run_git(repo, "config", key, value)
    run_git(repo, "remote", "add", "origin", "https://github.com/example/release-editorial-selection.git")

    commit(repo, "README.md", "中文发布条目编辑选择烟测项目。\n", "chore: 初始化烟测项目")
    run_git(repo, "tag", FROM_TAG)
    commit(repo, "src/export/batch.py", "def export_items():\n    return []\n", FEATURE_SUBJECTS[0])
    commit(repo, "src/export/workspaces/selector.py", "def select_workspace():\n    return None\n", FEATURE_SUBJECTS[1])
    commit(repo, "src/encoding/csv_reader.py", "DEFAULT_ENCODING = 'utf-8'\n", FIX_SUBJECTS[0])
    commit(repo, "src/encoding/errors/presenter.py", "def format_error(error):\n    return str(error)\n", FIX_SUBJECTS[1])
    commit(repo, "src/performance/cache/dependency_graph.py", "def cached_graph():\n    return {}\n", PERF_SUBJECTS[0])
    commit(repo, "src/performance/index/builder.py", "def build_index():\n    return []\n", PERF_SUBJECTS[1])
    run_git(repo, "tag", TO_TAG)


def repository_snapshot(repo: Path) -> dict[str, Any]:
    status = run_git(repo, "status", "--porcelain=v1", "--untracked-files=all")
    head = run_git(repo, "rev-parse", "HEAD")
    history = run_git(repo, "rev-list", "--all")
    files: dict[str, dict[str, int | str]] = {}
    for path in sorted(repo.rglob("*")):
        if not path.is_file() and not path.is_symlink():
            continue
        relative_path = str(path.relative_to(repo))
        mode = path.lstat().st_mode
        if path.is_symlink():
            content = os.readlink(path).encode("utf-8", errors="surrogateescape")
            kind = "symlink"
        else:
            content = path.read_bytes()
            kind = "file"
        files[relative_path] = {
            "kind": kind,
            "mode": mode,
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    return {"status": status, "head": head, "history": history, "files": files}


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
            raise RuntimeError("Release Notes Studio 服务提前退出；请检查证据目录中的 server.log。")
        try:
            with urlopen(base_url, timeout=1):
                return server, base_url, server_log
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    server_log.close()
    raise RuntimeError("Release Notes Studio 服务未能启动；请检查证据目录中的 server.log。")


def is_release_preview(response) -> bool:
    if not response.url.endswith("/api/preview"):
        return False
    try:
        return response.request.post_data_json.get("release_draft") is True
    except Exception:
        return False


def request_subjects(response) -> set[str]:
    commits = response.request.post_data_json.get("commits")
    if not isinstance(commits, list) or any(not isinstance(commit, dict) for commit in commits):
        raise AssertionError("Release 预览请求没有包含有效的条目列表。")
    return {commit.get("subject") for commit in commits}


def response_markdowns(response, label: str) -> dict[str, str]:
    markdowns = response.json().get("markdowns")
    if (
        not isinstance(markdowns, dict)
        or set(markdowns) != {"user", "developer"}
        or not all(isinstance(markdowns[audience], str) for audience in ("user", "developer"))
    ):
        raise AssertionError(f"{label} Release 预览 API 未返回两种受众版本的 Markdown。")
    return markdowns


def assert_markdown_entries(markdowns: dict[str, str], expected: set[str], label: str) -> None:
    all_entries = set(ENTRY_BY_SUBJECT.values())
    for audience, markdown in markdowns.items():
        present = {entry for entry in all_entries if entry in markdown}
        if present != expected:
            raise AssertionError(
                f"{label} / {audience} Markdown 条目不符合选择："
                f"预期 {sorted(expected)}，实际 {sorted(present)}。"
            )


def assert_markdown_order_and_categories(
    markdowns: dict[str, str],
    ordered_entries: Mapping[str, Sequence[str]],
    categories: Mapping[str, Sequence[str]],
    label: str,
    *,
    expect_reference: bool,
) -> None:
    all_categories = {
        "新增功能",
        "修复",
        "性能优化",
        "维护",
        "维护变更",
        "其他变更",
        "新功能",
        "修复与体验优化",
    }
    reference_markdown = f"- [{REFERENCE_TITLE}](<{REFERENCE_URL}>)"
    for audience, markdown in markdowns.items():
        lines = markdown.splitlines()
        actual_categories = [category for category in all_categories if f"## {category}" in lines]
        expected_categories = list(categories[audience])
        if actual_categories != expected_categories:
            if set(actual_categories) != set(expected_categories):
                raise AssertionError(
                    f"{label} / {audience} Markdown 分类不符："
                    f"预期 {expected_categories}，实际 {actual_categories}。"
                )
        positions = [markdown.find(entry) for entry in ordered_entries[audience]]
        if any(position < 0 for position in positions) or positions != sorted(positions):
            raise AssertionError(f"{label} / {audience} Markdown 条目缺失或顺序错误。")
        empty_categories = all_categories - set(expected_categories)
        if any(f"## {category}" in lines for category in empty_categories):
            raise AssertionError(f"{label} / {audience} Markdown 保留了空分类。")
        if expect_reference:
            reference_position = markdown.find(reference_markdown)
            first_entry_position = markdown.find(ordered_entries[audience][0])
            next_entry_position = markdown.find(ordered_entries[audience][1])
            if not (
                "### 相关链接" in lines
                and reference_position > first_entry_position
                and reference_position < next_entry_position
            ):
                raise AssertionError(f"{label} / {audience} Markdown 未保留预期参考链接位置。")
        elif REFERENCE_TITLE in markdown or REFERENCE_URL in markdown:
            raise AssertionError(f"{label} / {audience} 空选择 Markdown 意外包含参考链接。")


def assert_page_markdown(page, expected: str, entries: set[str], omitted: set[str], expect) -> None:
    markdown = page.locator("#release-draft-markdown").input_value()
    if markdown != expected:
        raise AssertionError("页面 Markdown 与 Release 预览 API 正文不一致。")
    preview = page.locator("#release-draft-preview-body")
    for entry in entries:
        expect(preview).to_contain_text(entry)
    for entry in omitted:
        expect(preview).not_to_contain_text(entry)


def redact_text(text: str, replacements: dict[str, str]) -> str:
    for original, replacement in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        if original:
            text = text.replace(original, replacement)
    return text


def redact_value(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, str):
        return redact_text(value, replacements)
    if isinstance(value, list):
        return [redact_value(item, replacements) for item in value]
    if isinstance(value, dict):
        return {
            redact_text(str(key), replacements): redact_value(item, replacements)
            for key, item in value.items()
        }
    return value


def write_preview_exchanges(exchanges: list[dict[str, Any]], path: Path, replacements: dict[str, str]) -> None:
    with path.open("w", encoding="utf-8") as evidence_file:
        for exchange in exchanges:
            evidence_file.write(
                json.dumps(redact_value(exchange, replacements), ensure_ascii=False) + "\n"
            )


def sanitize_file(path: Path, replacements: dict[str, str]) -> None:
    if not path.exists():
        return
    content = path.read_text(encoding="utf-8", errors="replace")
    path.write_text(redact_text(content, replacements), encoding="utf-8")


def screenshot(page, path: Path) -> None:
    page.add_style_tag(content="#repo { color: transparent !important; }")
    page.screenshot(path=str(path), full_page=True)


def run_browser(
    repo: Path,
    evidence_dir: Path,
    download_dir: Path,
    base_url: str,
    preview_exchanges: list[dict[str, Any]],
    browser_events: dict[str, Any],
    replacements: dict[str, str],
) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError("需要 Playwright Python 包；请先安装项目环境中的 playwright。") from error

    with sync_playwright() as playwright:
        browser = None
        context = None
        page = None
        executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
        launch_options = {"executable_path": executable} if executable else {"channel": "chromium-headless-shell"}
        try:
            try:
                browser = playwright.chromium.launch(**launch_options, headless=True)
            except Exception as error:
                source = executable or "Playwright chromium-headless-shell"
                raise RuntimeError(
                    f"无法启动 Chromium（{source}）；请配置可用浏览器，烟测不会自动安装浏览器。\n{error}"
                ) from error
            context = browser.new_context(
                viewport={"width": 1600, "height": 1050},
                locale="zh-CN",
                accept_downloads=True,
            )
            page = context.new_page()
            page.set_default_timeout(20_000)
            page.on(
                "console",
                lambda message: browser_events["console_errors"].append(message.text)
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: browser_events["page_errors"].append(str(error)))

            def observe_response(response) -> None:
                if response.status >= 400:
                    browser_events["http_errors"].append(f"HTTP {response.status} {response.url}")
                if not is_release_preview(response):
                    return
                record: dict[str, Any] = {
                    "method": response.request.method,
                    "url": response.url,
                    "request_body": response.request.post_data_json,
                    "status": response.status,
                }
                try:
                    record["response_body"] = response.json()
                except Exception as error:
                    record["response_body_error"] = f"{type(error).__name__}: {error}"
                preview_exchanges.append(record)

            page.on("response", observe_response)
            page.goto(base_url, wait_until="networkidle")
            actual_repo = page.locator("#repo").input_value()
            if not actual_repo or Path(actual_repo).expanduser().resolve() != repo.resolve():
                raise AssertionError("网页服务未使用烟测创建的临时 Git 仓库。")

            page.locator("#from-tag").fill(FROM_TAG)
            page.locator("#to-tag").fill(TO_TAG)
            page.locator("#generate").click()
            expect(page.locator("#candidate-list input[type=checkbox]")).to_have_count(2)
            expect(page.locator("#confirm-selection")).to_be_enabled()
            page.locator("#confirm-selection").click()
            expect(page.locator("#workspace")).to_be_visible()
            expect(page.locator("#commit-list article.commit")).to_have_count(2)
            expect(page.locator("#release-draft-generate")).to_be_enabled()

            for subject in (FEATURE_SUBJECT, FIX_SUBJECT):
                inclusion = page.get_by_label(f"纳入用户版：{subject}", exact=True)
                if not inclusion.is_checked():
                    inclusion.check()
            page.locator("#title").fill(TITLE)
            page.locator("#release-date").fill("2026-12-20")

            with page.expect_response(is_release_preview) as initial_event:
                page.locator("#release-draft-generate").click()
            initial_response = initial_event.value
            if not initial_response.ok:
                raise AssertionError(f"初始 Release 预览 API 返回 HTTP {initial_response.status}。")
            all_subjects = {FEATURE_SUBJECT, FIX_SUBJECT}
            if request_subjects(initial_response) != all_subjects:
                raise AssertionError("初始 Release 预览请求没有提交全部候选条目。")
            initial_markdowns = response_markdowns(initial_response, "初始生成后")
            all_entries = {FEATURE_ENTRY, FIX_ENTRY}
            assert_markdown_entries(initial_markdowns, all_entries, "初始生成后")

            section = page.locator(".release-draft-entry-selection")
            entry_checkboxes = section.locator("#release-draft-entry-list input[type=checkbox]")
            expect(entry_checkboxes).to_have_count(2)
            for index in range(2):
                expect(entry_checkboxes.nth(index)).to_be_checked()

            deselected = page.get_by_label(f"纳入 Release 条目：{FIX_SUBJECT}", exact=True)
            with page.expect_response(
                lambda response: is_release_preview(response)
                and request_subjects(response) == {FEATURE_SUBJECT}
            ) as deselect_event:
                deselected.uncheck()
            deselect_response = deselect_event.value
            if not deselect_response.ok:
                raise AssertionError(f"取消条目后的 Release 预览 API 返回 HTTP {deselect_response.status}。")
            deselected_markdowns = response_markdowns(deselect_response, "取消单条后")
            selected_entries = {FEATURE_ENTRY}
            assert_markdown_entries(deselected_markdowns, selected_entries, "取消单条后")
            expect(section).to_contain_text("已选择 1/2 条")
            expect(deselected).not_to_be_checked()
            expect(page.get_by_label(f"纳入 Release 条目：{FEATURE_SUBJECT}", exact=True)).to_be_checked()
            assert_page_markdown(
                page,
                deselected_markdowns["user"],
                selected_entries,
                {FIX_ENTRY},
                expect,
            )
            screenshot(page, evidence_dir / "one-entry-selected.png")

            select_all = section.locator("#release-draft-select-all")
            expect(select_all).to_be_enabled()
            with page.expect_response(
                lambda response: is_release_preview(response)
                and request_subjects(response) == all_subjects
            ) as select_all_event:
                select_all.click()
            all_response = select_all_event.value
            if not all_response.ok:
                raise AssertionError(f"全选条目后的 Release 预览 API 返回 HTTP {all_response.status}。")
            all_markdowns = response_markdowns(all_response, "全选后")
            assert_markdown_entries(all_markdowns, all_entries, "全选后")
            expect(section).to_contain_text("已选择 2/2 条")
            expect(select_all).to_be_disabled()
            for index in range(2):
                expect(entry_checkboxes.nth(index)).to_be_checked()

            for audience in ("user", "developer"):
                audience_button = page.locator(f"#release-draft-audience-{audience}")
                audience_button.click()
                expect(audience_button).to_have_attribute("aria-pressed", "true")
                assert_page_markdown(page, all_markdowns[audience], all_entries, set(), expect)

            page.locator("#release-draft-audience-user").click()
            assert_page_markdown(page, all_markdowns["user"], all_entries, set(), expect)
            screenshot(page, evidence_dir / "all-entries-selected.png")
            with page.expect_download() as download_event:
                page.locator("#release-draft-download").click()
            download = download_event.value
            destination = download_dir / download.suggested_filename
            download.save_as(destination)
            if destination.read_bytes() != all_markdowns["user"].encode("utf-8"):
                raise AssertionError("下载的 Markdown 与全选后的用户版预览 API 正文不逐字节一致。")

            if any(browser_events.values()):
                raise AssertionError(f"浏览器运行异常：{browser_events}。")
        except Exception as error:
            browser_events["failure"] = f"{type(error).__name__}: {error}"
            if page is not None and not page.is_closed():
                try:
                    screenshot(page, evidence_dir / "failure.png")
                except Exception as screenshot_error:
                    browser_events["failure_screenshot_error"] = (
                        f"{type(screenshot_error).__name__}: {screenshot_error}"
                    )
            raise
        finally:
            write_preview_exchanges(
                preview_exchanges,
                evidence_dir / "preview-exchanges.jsonl",
                replacements,
            )
            events_path = evidence_dir / "browser-events.json"
            events_path.write_text(
                json.dumps(redact_value(browser_events, replacements), ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            if context is not None:
                context.close()
            if browser is not None:
                browser.close()


def smoke_test() -> tuple[Path, dict[str, int]]:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    temp_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(
        tempfile.mkdtemp(prefix="release-editorial-selection-evidence-", dir=temp_root)
    ).resolve()
    download_dir = evidence / "downloads"
    download_dir.mkdir()
    server_log_path = evidence / "server.log"
    server_log_path.touch()
    preview_exchanges: list[dict[str, Any]] = []
    browser_events: dict[str, Any] = {
        "console_errors": [],
        "page_errors": [],
        "http_errors": [],
    }
    replacements = {
        str(evidence): "<EVIDENCE>",
        str(temp_root): "<TMPDIR>",
        "": "",
    }
    server: subprocess.Popen[bytes] | None = None
    server_log: BinaryIO | None = None
    repo: Path | None = None
    workspace: Path | None = None
    failure: Exception | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="release-editorial-selection-smoke-", dir=temp_root) as temporary:
            workspace = Path(temporary).resolve()
            repo = workspace / "release-editorial-selection-project"
            create_repository(repo)
            replacements[str(repo.resolve())] = "<TEMP_REPO>"
            replacements[str(workspace)] = "<TEMP_WORKSPACE>"
            initial_snapshot = repository_snapshot(repo)
            server, base_url, server_log = start_server(repo, cli_environment(), server_log_path)
            replacements[base_url] = "<LOCAL_SERVER>"
            try:
                run_browser(
                    repo,
                    evidence,
                    download_dir,
                    base_url,
                    preview_exchanges,
                    browser_events,
                    replacements,
                )
            except Exception as error:
                failure = error
            finally:
                stop_server(server)
                server_log.close()
                server_log = None
            final_snapshot = repository_snapshot(repo)
            if final_snapshot != initial_snapshot:
                raise AssertionError("Release 网页烟测更改了临时仓库的历史、索引或工作区文件。")
            if failure is not None:
                raise RuntimeError(f"临时 Git 仓库保持不变；{failure}") from failure
    except Exception as error:
        failure = error
        browser_events.setdefault("failure", f"{type(error).__name__}: {error}")
    finally:
        if server is not None:
            stop_server(server)
        if server_log is not None:
            server_log.close()
        sanitize_file(server_log_path, replacements)
        if not (evidence / "preview-exchanges.jsonl").exists():
            write_preview_exchanges(preview_exchanges, evidence / "preview-exchanges.jsonl", replacements)
        (evidence / "browser-events.json").write_text(
            json.dumps(redact_value(browser_events, replacements), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if failure is not None:
        error_text = redact_text(str(failure), replacements)
        screenshot_paths = sorted(path.name for path in evidence.glob("*.png"))
        screenshots = ", ".join(screenshot_paths) if screenshot_paths else "none"
        raise RuntimeError(
            f"{error_text}\n证据目录（相对 TMPDIR）：{evidence.name}\n截图：{screenshots}"
        ) from failure

    return evidence, {"previews": len(preview_exchanges), "downloads": len(list(download_dir.glob("*.md")))}


def main() -> int:
    try:
        evidence, counts = smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        print(f"Release 编辑条目选择烟测失败：{error}\n退出码：1", file=sys.stderr)
        return 1

    screenshots = ", ".join(
        str(Path(evidence.name) / filename)
        for filename in ("one-entry-selected.png", "all-entries-selected.png")
    )
    print("Release 条目取消勾选、全选、预览同步和 Markdown 下载烟测通过。")
    print(f"真实 Release 预览 API 请求/响应：{counts['previews']} 组")
    print(f"下载 Markdown：{counts['downloads']} 份，逐字节匹配用户版预览")
    print(f"证据目录（相对 TMPDIR）：{evidence.name}")
    print(f"截图：{screenshots}")
    print("退出码：0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
