#!/usr/bin/env python3
"""Exercise inline Release entry editing, restoration, and Markdown download."""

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
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
SUBJECT = "feat: 增加搜索功能"
ORIGINAL_BODY = "原始说明：支持筛选结果。"
EDITED_TITLE = "新增快速搜索"
EDITED_BODY = "编辑说明：支持拼音与关键词搜索。"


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
        "user.name": "Release 条目编辑烟测",
        "user.email": "release-entry-editing@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        run_git(repo, "config", key, value)
    commit(repo, "README.md", "Release 条目编辑烟测项目。\n", "chore: 初始化烟测项目")
    run_git(repo, "tag", FROM_TAG)
    commit(repo, "src/search.py", "def search(query):\n    return query\n", SUBJECT, ORIGINAL_BODY)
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
            raise RuntimeError("网页服务提前退出；请查看证据目录中的 server.log。")
        try:
            with urlopen(base_url, timeout=1):
                return server, base_url, server_log
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    server_log.close()
    raise RuntimeError("网页服务未能启动；请查看证据目录中的 server.log。")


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


def request_commits(response) -> list[dict]:
    commits = response.request.post_data_json.get("commits")
    if not isinstance(commits, list) or any(not isinstance(commit, dict) for commit in commits):
        raise AssertionError("Release 预览请求没有包含有效的条目列表。")
    return commits


def response_markdowns(response, label: str) -> dict[str, str]:
    markdowns = response.json().get("markdowns")
    if (
        not isinstance(markdowns, dict)
        or set(markdowns) != {"user", "developer"}
        or not all(isinstance(markdowns[audience], str) for audience in ("user", "developer"))
    ):
        raise AssertionError(f"{label} Release 预览 API 未返回两种受众版本的 Markdown。")
    return markdowns


def record_preview(response, preview_responses: list) -> None:
    try:
        preview_responses.append(
            {
                "method": response.request.method,
                "url": response.url,
                "request_body": response.request.post_data_json,
                "status": response.status,
                "response_body": response.json(),
            }
        )
    except Exception as error:
        preview_responses.append({"capture_error": f"{type(error).__name__}: {error}"})


def run_browser(
    repo: Path,
    evidence_dir: Path,
    download_dir: Path,
    base_url: str,
    results: dict,
    preview_responses: list,
) -> None:
    from playwright.sync_api import expect, sync_playwright

    events = results["browser_events"]
    with sync_playwright() as playwright:
        browser = None
        context = None
        page = None
        executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
        browser_source = executable or "Playwright chromium-headless-shell"
        results["dependencies"]["chromium"] = {"available": False, "source": browser_source}
        try:
            launch_options = {"executable_path": executable} if executable else {"channel": "chromium-headless-shell"}
            try:
                browser = playwright.chromium.launch(**launch_options, headless=True)
            except Exception as error:
                raise RuntimeError(
                    f"无法启动 Chromium（{browser_source}）；烟测不会自动安装浏览器。\n{error}"
                ) from error
            results["dependencies"]["chromium"]["available"] = True
            context = browser.new_context(
                viewport={"width": 1600, "height": 1050},
                locale="zh-CN",
                accept_downloads=True,
            )
            page = context.new_page()
            page.set_default_timeout(20_000)
            page.on(
                "console",
                lambda message: events["console_errors"].append(message.text)
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: events["page_errors"].append(str(error)))
            page.on(
                "response",
                lambda response: events["http_errors"].append(f"HTTP {response.status} {response.url}")
                if response.status >= 400
                else None,
            )
            page.on("response", lambda response: record_preview(response, preview_responses) if is_release_preview(response) else None)

            page.goto(base_url, wait_until="networkidle")
            actual_repo = page.locator("#repo").input_value()
            if Path(actual_repo).resolve() != repo.resolve():
                raise AssertionError(f"网页服务未使用烟测仓库：页面值={actual_repo!r}。")
            page.locator("#from-tag").fill(FROM_TAG)
            page.locator("#to-tag").fill(TO_TAG)
            page.locator("#generate").click()
            expect(page.locator("#candidate-list input[type=checkbox]")).to_have_count(1)
            expect(page.locator("#confirm-selection")).to_be_enabled()
            page.locator("#confirm-selection").click()
            expect(page.locator("#workspace")).to_be_visible()
            expect(page.locator("#release-draft-generate")).to_be_enabled()
            page.locator("#title").fill("条目编辑烟测 v1.1")
            page.locator("#release-date").fill("2026-12-19")

            with page.expect_response(is_release_preview) as initial_event:
                page.locator("#release-draft-generate").click()
            initial_response = initial_event.value
            if not initial_response.ok:
                raise AssertionError(f"初始 Release 预览 API 返回 HTTP {initial_response.status}。")
            expect(page.locator("#release-draft-status")).to_contain_text("已生成")
            entries = page.locator("#release-draft-entry-list")
            expect(entries.locator(".release-draft-entry-title")).to_have_count(1)
            expect(entries.locator(".release-draft-entry-body")).to_have_count(1)
            expect(entries.locator(".release-draft-entry-restore")).to_be_disabled()
            results["checks"].append("initial Release draft generated from temporary Git history")

            title_input = entries.locator(".release-draft-entry-title").nth(0)
            with page.expect_response(
                lambda response: is_release_preview(response)
                and len(request_commits(response)) == 1
                and request_commits(response)[0].get("subject") == EDITED_TITLE
            ) as title_event:
                title_input.fill(EDITED_TITLE)
            title_response = title_event.value
            if not title_response.ok or request_commits(title_response)[0].get("subject") != EDITED_TITLE:
                raise AssertionError("编辑条目标题后，预览请求没有提交修改后的标题。")
            expect(entries.locator(".release-draft-entry-title").nth(0)).to_have_value(EDITED_TITLE)
            results["checks"].append("inline title edit regenerated Release preview")

            body_input = entries.locator(".release-draft-entry-body").nth(0)
            with page.expect_response(
                lambda response: is_release_preview(response)
                and len(request_commits(response)) == 1
                and request_commits(response)[0].get("subject") == EDITED_TITLE
                and request_commits(response)[0].get("body") == EDITED_BODY
            ) as body_event:
                body_input.fill(EDITED_BODY)
            body_response = body_event.value
            if not body_response.ok:
                raise AssertionError(f"编辑条目说明后的 Release 预览 API 返回 HTTP {body_response.status}。")
            markdowns = response_markdowns(body_response, "编辑条目说明后")
            if EDITED_TITLE not in markdowns["developer"] or EDITED_BODY not in markdowns["developer"]:
                raise AssertionError("开发者版 Markdown 未包含编辑后的条目标题和说明。")
            page.locator("#release-draft-audience-developer").click()
            expect(page.locator("#release-draft-markdown")).to_have_value(markdowns["developer"])
            expect(page.locator("#release-draft-preview-body")).to_contain_text(EDITED_TITLE)
            expect(page.locator("#release-draft-preview-body")).to_contain_text(EDITED_BODY)
            results["checks"].append("inline body edit appeared in Markdown and visual preview")

            checkbox = entries.locator('input[type="checkbox"]').nth(0)
            with page.expect_response(
                lambda response: is_release_preview(response) and len(request_commits(response)) == 0
            ) as unchecked_event:
                checkbox.uncheck()
            if not unchecked_event.value.ok:
                raise AssertionError("取消勾选条目后的 Release 预览 API 请求失败。")
            expect(page.locator("#release-draft-entry-count")).to_contain_text("已选择 0/1")
            with page.expect_response(
                lambda response: is_release_preview(response)
                and len(request_commits(response)) == 1
                and request_commits(response)[0].get("subject") == EDITED_TITLE
                and request_commits(response)[0].get("body") == EDITED_BODY
            ) as checked_event:
                entries.locator('input[type="checkbox"]').nth(0).check()
            checked_response = checked_event.value
            if not checked_response.ok:
                raise AssertionError("重新勾选条目后的 Release 预览 API 请求失败。")
            rechecked_markdowns = response_markdowns(checked_response, "重新勾选条目后")
            if EDITED_TITLE not in rechecked_markdowns["developer"] or EDITED_BODY not in rechecked_markdowns["developer"]:
                raise AssertionError("取消勾选后重新勾选，条目编辑内容未保留在 Release Markdown 中。")
            results["checks"].append("uncheck and recheck preserved edited title and body")

            with page.expect_response(
                lambda response: is_release_preview(response)
                and len(request_commits(response)) == 1
                and request_commits(response)[0].get("subject") == SUBJECT
                and request_commits(response)[0].get("body") == ORIGINAL_BODY
            ) as restore_event:
                entries.locator(".release-draft-entry-restore").nth(0).click()
            restore_response = restore_event.value
            if not restore_response.ok:
                raise AssertionError(f"恢复条目原文后的 Release 预览 API 返回 HTTP {restore_response.status}。")
            restored_markdowns = response_markdowns(restore_response, "恢复条目原文后")
            expect(entries.locator(".release-draft-entry-title").nth(0)).to_have_value(SUBJECT)
            expect(entries.locator(".release-draft-entry-body").nth(0)).to_have_value(ORIGINAL_BODY)
            expect(entries.locator(".release-draft-entry-restore").nth(0)).to_be_disabled()
            if EDITED_TITLE in restored_markdowns["developer"] or EDITED_BODY in restored_markdowns["developer"]:
                raise AssertionError("恢复原文后，开发者版 Markdown 仍包含编辑后的内容。")
            if SUBJECT not in restored_markdowns["developer"] or ORIGINAL_BODY not in restored_markdowns["developer"]:
                raise AssertionError("恢复原文后的开发者版 Markdown 未包含 Git 原始标题和说明。")
            expect(page.locator("#release-draft-markdown")).to_have_value(restored_markdowns["developer"])
            results["checks"].append("restore original reset title and body and regenerated preview")

            page.screenshot(path=str(evidence_dir / "release-entry-restored.png"), full_page=True)
            with page.expect_download() as download_event:
                page.locator("#release-draft-download").click()
            download = download_event.value
            destination = download_dir / download.suggested_filename
            download.save_as(destination)
            if destination.read_bytes() != restored_markdowns["developer"].encode("utf-8"):
                raise AssertionError("下载的 Markdown 与恢复原文后的页面预览不逐字节一致。")
            results["downloads"].append(
                {
                    "filename": destination.name,
                    "path": str(destination),
                    "audience": "developer",
                    "matches_preview_bytes": True,
                }
            )
            results["checks"].append("downloaded Markdown matched restored preview byte-for-byte")
            page.screenshot(path=str(evidence_dir / "release-entry-editing-pass.png"), full_page=True)

            if events["console_errors"] or events["page_errors"] or events["http_errors"]:
                raise AssertionError(
                    "浏览器运行异常："
                    f"console.error={events['console_errors']}; pageerror={events['page_errors']}; "
                    f"HTTP errors={events['http_errors']}"
                )
        except Exception as error:
            results["failure"] = f"{type(error).__name__}: {error}"
            if page is not None and not page.is_closed():
                try:
                    page.screenshot(path=str(evidence_dir / "failure.png"), full_page=True)
                except Exception as screenshot_error:
                    results["failure_screenshot_error"] = f"{type(screenshot_error).__name__}: {screenshot_error}"
            raise
        finally:
            (evidence_dir / "preview-exchanges.json").write_text(
                json.dumps(preview_responses, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            if context is not None:
                context.close()
            if browser is not None:
                browser.close()


def smoke_test() -> tuple[Path, dict]:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    evidence_dir = Path(tempfile.mkdtemp(prefix="release-entry-editing-evidence-", dir=temp_root))
    download_dir = evidence_dir / "downloads"
    download_dir.mkdir()
    server_log_path = evidence_dir / "server.log"
    server_log_path.touch()
    results = {
        "status": "running",
        "evidence_dir": str(evidence_dir),
        "dependencies": {"playwright_python": False, "chromium": {"available": False, "source": None}},
        "checks": [],
        "downloads": [],
        "browser_events": {"console_errors": [], "page_errors": [], "http_errors": []},
    }
    preview_responses = []
    server = None
    server_log = None
    try:
        try:
            import playwright.sync_api
        except ModuleNotFoundError as error:
            raise RuntimeError("需要项目环境中的 Playwright Python 包；烟测不会自动安装浏览器。") from error
        results["dependencies"]["playwright_python"] = True
        environment = cli_environment()
        with tempfile.TemporaryDirectory(prefix="release-entry-editing-smoke-", dir=temp_root) as temporary:
            workspace = Path(temporary)
            repo = workspace / "release-entry-editing-project"
            create_repository(repo)
            original_history = run_git(repo, "rev-list", "--all")
            server, base_url, server_log = start_server(repo, environment, server_log_path)
            try:
                run_browser(repo, evidence_dir, download_dir, base_url, results, preview_responses)
            finally:
                stop_server(server)
                server_log.close()
                server = None
                server_log = None
            if run_git(repo, "rev-list", "--all") != original_history:
                raise AssertionError("浏览器烟测意外修改了临时仓库的 Git 历史。")
            results["checks"].append("temporary Git history remained unchanged")
        results["status"] = "passed"
    except Exception as error:
        results["status"] = "failed"
        results["failure"] = results.get("failure") or f"{type(error).__name__}: {error}"
        raise
    finally:
        if server is not None:
            stop_server(server)
        if server_log is not None:
            server_log.close()
        (evidence_dir / "browser-events.json").write_text(
            json.dumps(results["browser_events"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (evidence_dir / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return evidence_dir, results


def main() -> int:
    try:
        evidence_dir, results = smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        print(f"Release 条目编辑冒烟验证失败：{error}", file=sys.stderr)
        print(f"证据目录：{error_evidence_path()}", file=sys.stderr)
        return 1
    print("Release 条目标题/说明编辑、取消后重新勾选、恢复原文和 Markdown 下载验证通过。")
    print(f"依赖：Playwright Python={results['dependencies']['playwright_python']}，Chromium={results['dependencies']['chromium']['available']}")
    print(f"下载文件：{results['downloads'][0]['path']}")
    print(f"证据目录：{evidence_dir}")
    print("证据文件：results.json、preview-exchanges.json、browser-events.json、release-entry-restored.png")
    return 0


def error_evidence_path() -> str:
    candidates = sorted(Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).glob("release-entry-editing-evidence-*"))
    return str(candidates[-1]) if candidates else "不可用"


if __name__ == "__main__":
    raise SystemExit(main())
