"""使用真实 Git 仓库和 Chromium 验证提交范围原稿编辑流程。"""

from __future__ import annotations

import hashlib
import json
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
MID_TAG = "v1.0.1"
TO_TAG = "v1.1"
RELEASE_TITLE = "编辑器烟测项目 v1.1"
FEATURE_SUBJECT = "feat: 增加批量导出"
DOCS_SUBJECT = "docs: 更新中文指南"
BREAKING_SUBJECT = "feat!: 升级导出配置"
BREAKING_BODY = "BREAKING CHANGE: export_name 已更名为 output_name。"
NEW_SUBJECT = "feat: 添加实时同步"
NEW_ENTRY_TITLE = "添加实时同步"
OUT_OF_SCOPE_SUBJECT = "chore: 范围外分支提交"
EDITED_FEATURE_TITLE = "新增批量文件导出"
MANUAL_NOTE = "## 编辑补充\n\n- 下载将使用当前编辑后的原稿。\n"
EVIDENCE_DIR = ROOT / "validation-artifacts" / "commit-range-editorial"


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


def commit_file(repo: Path, filename: str, contents: str, subject: str, body: str = "") -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(contents, encoding="utf-8")
    git(repo, "add", "--", filename)
    commit_arguments = ["commit", "--quiet", "-m", subject]
    if body:
        commit_arguments.extend(("-m", body))
    git(repo, *commit_arguments)
    return git(repo, "rev-parse", "HEAD")


def create_repository(repo: Path) -> tuple[dict[str, str], str]:
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main")
    for key, value in {
        "user.name": "编辑器烟测",
        "user.email": "editorial-draft-smoke@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        git(repo, "config", key, value)

    commit_file(repo, "README.md", "中文编辑器烟测项目。\n", "chore: 初始化烟测项目")
    git(repo, "tag", FROM_TAG)
    feature_hash = commit_file(
        repo,
        "src/export.py",
        "def export_items():\n    return []\n",
        FEATURE_SUBJECT,
    )
    git(repo, "tag", MID_TAG)
    docs_hash = commit_file(
        repo,
        "docs/guide.md",
        "# 中文指南\n\n记录项目用法。\n",
        DOCS_SUBJECT,
    )
    breaking_hash = commit_file(
        repo,
        "src/config.py",
        "output_name = 'release.csv'\n",
        BREAKING_SUBJECT,
        BREAKING_BODY,
    )
    git(repo, "tag", TO_TAG)
    git(repo, "switch", "--quiet", "--create", "range-outside", FROM_TAG)
    outside_hash = commit_file(
        repo,
        "outside-scope.txt",
        "此提交只存在于范围外分支。\n",
        OUT_OF_SCOPE_SUBJECT,
    )
    git(repo, "switch", "--quiet", "main")
    return {
        "feature": feature_hash,
        "docs": docs_hash,
        "breaking": breaking_hash,
    }, outside_hash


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


def expect_scope_load(page, expect, expected_count: int | None, path: str) -> dict:
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/load")
    ) as load_event:
        page.locator("#load").click()
    response = load_event.value
    if not response.ok:
        raise AssertionError(f"读取提交范围失败：HTTP {response.status}。")
    request = response.request.post_data_json
    if request.get("path", "") != path:
        raise AssertionError("目录筛选没有随提交范围读取请求发送。")
    response_entries = response.json().get("entries", [])
    expect(page.locator("#entry-list article.entry")).to_have_count(len(response_entries))
    actual_count = page.locator("#entry-list article.entry").count()
    if expected_count is not None and actual_count != expected_count:
        raise AssertionError(
            f"提交范围条目数不正确：预期 {expected_count}，"
            f"实际 {actual_count}。"
        )
    return response.json()


def run_browser(
    repo: Path,
    workspace: Path,
    base_url: str,
    hashes: dict[str, str],
    outside_hash: str,
    evidence_dir: Path,
) -> dict[str, str]:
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
    functional_errors: list[str] = []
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
            page.locator("#to-ref").fill(TO_TAG)
            page.locator("#path-filter").fill("")
            page.locator("#title").fill(RELEASE_TITLE)
            loaded = expect_scope_load(page, expect, 3, "")

            entries = {entry["hash"]: entry for entry in loaded.get("entries", [])}
            if set(entries) != set(hashes.values()):
                raise AssertionError("完整标签范围没有返回预期的三条真实 Git 提交。")
            if outside_hash in entries:
                raise AssertionError("标签范围错误地包含了范围外分支提交。")
            if entries[hashes["breaking"]].get("breaking_change") is not True:
                raise AssertionError("BREAKING CHANGE 提交未标记为破坏性变更。")
            if entries[hashes["docs"]].get("hidden") is not True:
                raise AssertionError("文档维护提交没有按默认规则隐藏。")

            feature_card = page.locator("#entry-list article.entry").filter(
                has_text=FEATURE_SUBJECT
            )
            feature_card.locator('[data-field="title"]').fill(EDITED_FEATURE_TITLE)
            feature_card.locator('[data-field="category"]').select_option("性能优化")
            docs_card = page.locator("#entry-list article.entry").filter(
                has_text=DOCS_SUBJECT
            )
            expect(docs_card.locator('[data-field="hidden"]')).to_be_checked()

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as preview_event:
                page.locator("#preview").click()
            preview_response = preview_event.value
            if not preview_response.ok:
                raise AssertionError(f"生成 Markdown 失败：HTTP {preview_response.status}。")
            generated_markdown = preview_response.json().get("markdown")
            expect(page.locator("#markdown-output")).to_have_value(generated_markdown)
            if not all(
                expected in generated_markdown
                for expected in (
                    RELEASE_TITLE,
                    EDITED_FEATURE_TITLE,
                    "## 性能优化",
                    "升级导出配置",
                )
            ):
                raise AssertionError("生成的 Markdown 缺少编辑后的标题、分类或破坏性变更。")
            if "更新中文指南" in generated_markdown:
                raise AssertionError("生成的 Markdown 包含已隐藏的文档提交。")

            full_scope_markdown = generated_markdown + "\n" + MANUAL_NOTE
            page.locator("#markdown-output").fill(full_scope_markdown)
            expect(page.locator("#markdown-preview")).to_contain_text("编辑补充")
            expect(page.locator("#markdown-preview")).to_contain_text("下载将使用当前编辑后的原稿。")

            page.reload(wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            expect(page.locator("#markdown-output")).to_have_value("")
            page.locator("#from-ref").fill(FROM_TAG)
            page.locator("#to-ref").fill(TO_TAG)
            page.locator("#path-filter").fill("")
            page.locator("#title").fill(RELEASE_TITLE)
            expect_scope_load(page, expect, 3, "")
            page.locator("#restore-local-draft").click()
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)
            expect(page.locator("#local-draft-status")).to_contain_text(
                "已从浏览器 localStorage 恢复原稿"
            )

            page.locator("#from-ref").fill(MID_TAG)
            expect(page.locator("#local-draft-status")).to_contain_text(
                f"旧范围/目录（仓库为 {repo}，Git 提交范围为 {FROM_TAG} → {TO_TAG}"
            )
            expect_scope_load(page, expect, 2, "")
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)
            page.locator("#restore-local-draft").click()
            expect(page.locator("#local-draft-status")).to_contain_text(
                "此范围没有找到本地原稿"
            )
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)

            page.locator("#from-ref").fill(FROM_TAG)
            expect_scope_load(page, expect, 3, "")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#restore-local-draft").click()
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)
            expect(page.locator("#local-draft-status")).to_contain_text(
                "已从浏览器 localStorage 恢复原稿"
            )

            page.locator("#path-filter").fill("src")
            path_loaded = expect_scope_load(page, expect, None, "src")
            path_hashes = {entry["hash"] for entry in path_loaded.get("entries", [])}
            if path_hashes != {hashes["feature"], hashes["breaking"]}:
                functional_errors.append("目录筛选没有隔离到 src 路径下的提交。")
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)
            page.locator("#restore-local-draft").click()
            expect(page.locator("#local-draft-status")).to_contain_text(
                "此范围没有找到本地原稿"
            )
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as path_preview_event:
                page.locator("#preview").click()
            if not path_preview_event.value.ok:
                raise AssertionError(
                    f"生成目录筛选 Markdown 失败：HTTP {path_preview_event.value.status}。"
                )
            path_markdown = page.locator("#markdown-output").input_value()
            if "更新中文指南" in path_markdown:
                functional_errors.append(
                    "目录筛选后的 Markdown 仍包含筛选范围之外的文档提交。"
                )
            path_only_note = path_markdown + "\n## 仅目录草稿\n\n- src 范围专属内容。\n"
            page.locator("#markdown-output").fill(path_only_note)
            page.locator("#path-filter").fill("")
            expect_scope_load(page, expect, 3, "")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#restore-local-draft").click()
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)

            new_hash = commit_file(
                repo,
                "src/sync.py",
                "def sync_items():\n    return True\n",
                NEW_SUBJECT,
            )
            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/refresh")
            ) as refresh_event:
                page.locator("#refresh").click()
            refresh_response = refresh_event.value
            if not refresh_response.ok:
                raise AssertionError(f"检查新增提交失败：HTTP {refresh_response.status}。")
            if refresh_response.json().get("head_hash") != new_hash:
                raise AssertionError("真实 Git 刷新结果没有指向刚创建的范围内 HEAD。")
            expect(page.locator("#new-entry-list")).to_contain_text(NEW_SUBJECT)
            expect(page.locator("#to-ref")).to_have_value(refresh_response.json()["head_hash"])
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)

            new_commit_checkbox = page.locator("#new-entry-list input[type=checkbox]")
            expect(new_commit_checkbox).not_to_be_checked()
            new_commit_checkbox.check()
            page.locator("#add-selected").click()
            expect(page.locator("#entry-list article.entry")).to_have_count(4)
            expect(page.locator("#entry-list")).to_contain_text(NEW_SUBJECT)
            expect(page.locator("#markdown-output")).to_have_value(full_scope_markdown)

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as refreshed_preview_event:
                page.locator("#preview").click()
            refreshed_preview_response = refreshed_preview_event.value
            if not refreshed_preview_response.ok:
                raise AssertionError(
                    "重新生成当前 HEAD 的 Markdown 失败："
                    f"HTTP {refreshed_preview_response.status}。"
                )
            refreshed_markdown = refreshed_preview_response.json().get("markdown")
            if NEW_ENTRY_TITLE not in refreshed_markdown:
                raise AssertionError("当前 HEAD 的 Markdown 未包含选中的新增提交。")
            if "更新中文指南" in refreshed_markdown:
                raise AssertionError("当前 HEAD 的 Markdown 包含已隐藏的文档提交。")
            if OUT_OF_SCOPE_SUBJECT in refreshed_markdown:
                raise AssertionError("当前 HEAD 的 Markdown 包含范围外分支提交。")
            expect(page.locator("#markdown-output")).to_have_value(refreshed_markdown)

            page.screenshot(
                path=str(evidence_dir / "browser-commit-range.png"),
                full_page=True,
                animations="disabled",
                mask=[page.locator("#repo")],
                mask_color="#777777",
            )

            with page.expect_download() as download_event:
                page.locator("#download").click()
            download = download_event.value
            download_path = workspace / download.suggested_filename
            download.save_as(download_path)
            downloaded_markdown = download_path.read_text(encoding="utf-8")
            if downloaded_markdown != refreshed_markdown:
                raise AssertionError("下载文件内容与编辑器中的 Markdown 原稿不一致。")
            exported_in_scope_titles = [
                "升级导出配置",
                NEW_ENTRY_TITLE,
            ]
            missing_exported_titles = [
                title for title in exported_in_scope_titles if title not in downloaded_markdown
            ]
            if missing_exported_titles:
                raise AssertionError(
                    f"下载文件缺少已选择的范围内提交：{missing_exported_titles}。"
                )
            if DOCS_SUBJECT in downloaded_markdown:
                raise AssertionError("下载文件包含已隐藏的范围内文档提交。")
            if OUT_OF_SCOPE_SUBJECT in downloaded_markdown:
                raise AssertionError("下载文件包含范围外分支提交。")
            download_digest = hashlib.sha256(downloaded_markdown.encode("utf-8")).hexdigest()
            (evidence_dir / "downloaded-release-notes.md").write_text(
                downloaded_markdown,
                encoding="utf-8",
            )

            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#restore-generated-draft").click()
            expect(page.locator("#markdown-output")).to_have_value(refreshed_markdown)
            expect(page.locator("#markdown-preview")).not_to_contain_text("编辑补充")

            if (
                functional_errors
                or page_errors
                or console_errors
                or failed_requests
                or http_errors
            ):
                raise AssertionError(
                    f"功能断言={functional_errors}; pageerror={page_errors}; "
                    f"console.error={console_errors}; "
                    f"failed requests={failed_requests}; HTTP errors={http_errors}"
                )
            return {
                "download_sha256": download_digest,
                "initial_range_commit_shas": sorted(hashes.values()),
                "in_scope_commit": NEW_SUBJECT,
                "in_scope_commit_sha": new_hash,
                "in_scope_commit_short_sha": new_hash[:12],
                "exported_in_scope_titles": exported_in_scope_titles,
                "excluded_hidden_in_scope_commit": DOCS_SUBJECT,
                "out_of_scope_commit": OUT_OF_SCOPE_SUBJECT,
                "out_of_scope_commit_sha": outside_hash,
                "out_of_scope_commit_short_sha": outside_hash[:12],
            }
        finally:
            context.close()
            browser.close()


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="editorial-draft-smoke-",
        dir=temporary_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "编辑器烟测项目"
        hashes, outside_hash = create_repository(repo)
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        server, base_url = start_server(repo, cli_environment())
        try:
            evidence = run_browser(repo, workspace, base_url, hashes, outside_hash, EVIDENCE_DIR)
        finally:
            stop_server(server)
    evidence_log = {
        "result": "PASS",
        "entrypoint": "python -m release_notes_studio web",
        "initial_git_range": f"{FROM_TAG}..{TO_TAG}",
        "initial_range_commit_shas": evidence["initial_range_commit_shas"],
        "refreshed_range_head_short_sha": evidence["in_scope_commit_short_sha"],
        "in_scope_commit": evidence["in_scope_commit"],
        "in_scope_commit_sha": evidence["in_scope_commit_sha"],
        "in_scope_commit_short_sha": evidence["in_scope_commit_short_sha"],
        "exported_in_scope_titles": evidence["exported_in_scope_titles"],
        "excluded_hidden_in_scope_commit": evidence["excluded_hidden_in_scope_commit"],
        "out_of_scope_commit": evidence["out_of_scope_commit"],
        "out_of_scope_commit_sha": evidence["out_of_scope_commit_sha"],
        "out_of_scope_commit_short_sha": evidence["out_of_scope_commit_short_sha"],
        "download_matches_preview": True,
        "download_includes_in_scope_commit": True,
        "download_excludes_out_of_scope_commit": True,
        "browser_errors": 0,
        "download_sha256": evidence["download_sha256"],
        "screenshot": "browser-commit-range.png",
        "download": "downloaded-release-notes.md",
    }
    (EVIDENCE_DIR / "run-log.json").write_text(
        json.dumps(evidence_log, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("提交范围编辑器浏览器烟测通过：正式网页入口、真实 Git 范围、预览与下载均已验证。")
    print("范围内提交已下载；范围外分支提交未进入下载。浏览器异常、控制台错误和 HTTP 错误均为 0。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"提交范围编辑器浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
