#!/usr/bin/env python3
"""以真实 Git 仓库和 Chromium 冒烟验证组件发布说明路径筛选。"""

from __future__ import annotations

import json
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
MID_TAG = "v1.1"
TO_TAG = "v2.0"
ALPHA_SUBJECT = "feat(alpha)!: 新增 Alpha 组件能力"
ALPHA_BREAKING_DESCRIPTION = (
    "Alpha 改为显式配置，升级时请设置 ALPHA_MODE=explicit。\n"
    "旧的隐式默认值已移除，请勿再依赖自动检测。"
)
ALPHA_MIGRATION_STEPS = (
    "设置 ALPHA_MODE=explicit。\n"
    "部署前验证组件配置可读取。"
)
ALPHA_BREAKING_BODY = (
    f"BREAKING CHANGE: {ALPHA_BREAKING_DESCRIPTION.splitlines()[0]}\n"
    f"{ALPHA_BREAKING_DESCRIPTION.splitlines()[1]}\n\n"
    f"迁移步骤:\n{ALPHA_MIGRATION_STEPS}"
)
BETA_SUBJECT = "fix(beta): 修复 Beta 组件问题"
ALPHA_TOOLS_SUBJECT = "feat(alpha-tools): 新增 Alpha Tools 能力"
CROSS_SUBJECT = "feat: 增加 Alpha 与 Beta 共享能力"
GAMMA_SUBJECT = "feat(gamma): 新增无关组件能力"
MANUAL_NOTE = "\n## 组件发布人工核对\n\n- 已确认筛选范围与下载原稿一致。\n"
ALPHA_NOTE = "\n## Alpha 独立原稿\n\n- 仅属于 Alpha 单目录筛选。\n"
VERSION_NOTE = "\n## Alpha 后续版本原稿\n\n- 仅属于 v1.1 到 v2.0 的 Alpha 范围。\n"
GIT_ENVIRONMENT_KEYS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def isolated_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for key in GIT_ENVIRONMENT_KEYS:
        environment.pop(key, None)
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def run(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def run_git(repo: Path, environment: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def commit(
    repo: Path,
    environment: dict[str, str],
    files: tuple[tuple[str, str], ...],
    subject: str,
) -> str:
    for filename, content in files:
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
    run_git(repo, environment, "add", "--", *(filename for filename, _ in files))
    run_git(repo, environment, "commit", "-q", "-m", subject)
    return run_git(repo, environment, "rev-parse", "HEAD")


def create_repository(repo: Path, environment: dict[str, str]) -> dict[str, str]:
    repo.mkdir(parents=True)
    run_git(repo, environment, "init", "-q")
    run_git(repo, environment, "config", "user.name", "组件发布说明烟测")
    run_git(repo, environment, "config", "user.email", "component-notes@example.invalid")
    run_git(repo, environment, "config", "commit.gpgsign", "false")
    run_git(repo, environment, "config", "tag.gpgsign", "false")
    run_git(repo, environment, "config", "core.hooksPath", os.devnull)

    commit(
        repo,
        environment,
        (("README.md", "临时组件发布说明烟测仓库。\n"),),
        "chore: 初始化烟测仓库",
    )
    run_git(repo, environment, "tag", FROM_TAG)

    hashes = {
        "alpha": commit(
            repo,
            environment,
            (("components/alpha/core.py", "def alpha():\n    return True\n"),),
            f"{ALPHA_SUBJECT}\n\n{ALPHA_BREAKING_BODY}",
        ),
        "beta": commit(
            repo,
            environment,
            (("components/beta/service.py", "def beta():\n    return True\n"),),
            BETA_SUBJECT,
        ),
        "alpha_tools": commit(
            repo,
            environment,
            (("components/alpha-tools/tool.py", "def tool():\n    return True\n"),),
            ALPHA_TOOLS_SUBJECT,
        ),
        "cross": commit(
            repo,
            environment,
            (
                ("components/alpha/shared.py", "ALPHA_SHARED = True\n"),
                ("components/beta/shared.py", "BETA_SHARED = True\n"),
            ),
            CROSS_SUBJECT,
        ),
        "gamma": commit(
            repo,
            environment,
            (("components/gamma/feature.py", "def gamma():\n    return True\n"),),
            GAMMA_SUBJECT,
        ),
    }
    run_git(repo, environment, "tag", MID_TAG, hashes["beta"])
    run_git(repo, environment, "tag", TO_TAG)
    return hashes


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}缺少 {expected!r}：{text}")


def require_absent(text: str, unexpected: str, context: str) -> None:
    if unexpected in text:
        raise AssertionError(f"{context}不应包含 {unexpected!r}：{text}")


def require_success(result: subprocess.CompletedProcess[str], context: str) -> None:
    if result.returncode:
        raise AssertionError(
            f"{context}命令退出码为 {result.returncode}；"
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )


def require_breaking_notes(markdown: str, commit_hash: str, context: str) -> None:
    heading = "## 破坏性变更"
    require_contains(markdown, heading, context)
    require_absent(markdown, "## 升级注意事项", context)
    if markdown.count(heading) != 1:
        raise AssertionError(f"{context}中的破坏性变更章节重复：{markdown}")
    first_section = next(
        (line for line in markdown.splitlines() if line.startswith("## ")), None
    )
    if first_section != heading:
        raise AssertionError(f"{context}中的破坏性变更章节不是首个二级标题：{markdown}")
    if markdown.index(heading) > markdown.index("## 新增功能"):
        raise AssertionError(f"{context}中的破坏性变更章节未置顶：{markdown}")
    section = markdown.split(heading, 1)[1].split("\n## ", 1)[0]
    require_contains(section, f"{ALPHA_SUBJECT} (`{commit_hash}`)", context)
    require_contains(section, ALPHA_BREAKING_DESCRIPTION.splitlines()[0], context)
    require_contains(section, ALPHA_BREAKING_DESCRIPTION.splitlines()[1], context)
    require_contains(section, f"迁移步骤（提交：`{commit_hash[:7]}`）：", context)
    if section.count(f"迁移步骤（提交：`{commit_hash[:7]}`）：") != 1:
        raise AssertionError(f"{context}中的迁移步骤引用重复：{section}")
    for index, step in enumerate(ALPHA_MIGRATION_STEPS.splitlines(), start=1):
        require_contains(section, f"{index}. {step}", context)
    if section.count(ALPHA_SUBJECT) != 1 or section.count(f"`{commit_hash}`") != 1:
        raise AssertionError(f"{context}中的双标记提交未按完整哈希去重：{section}")


def generate_cli(
    repo: Path,
    environment: dict[str, str],
    *options: str,
) -> subprocess.CompletedProcess[str]:
    return run(
        [
            sys.executable,
            "-B",
            "-m",
            "release_notes_studio",
            "generate",
            FROM_TAG,
            TO_TAG,
            "--repo",
            str(repo),
            *options,
        ],
        cwd=ROOT,
        environment=environment,
    )


def run_cli_checks(
    repo: Path,
    hashes: dict[str, str],
    environment: dict[str, str],
    artifacts: Path,
) -> None:
    union = generate_cli(
        repo,
        environment,
        "--path",
        "components/alpha",
        "--path",
        "components/beta",
    )
    require_success(union, "组件目录并集筛选")
    union_markdown = union.stdout
    (artifacts / "cli-path-union.md").write_text(union_markdown, encoding="utf-8")
    require_contains(union_markdown, "目录范围：", "组件目录并集筛选")
    for subject in (ALPHA_SUBJECT, BETA_SUBJECT, CROSS_SUBJECT):
        require_contains(union_markdown, subject, "组件目录并集筛选")
    require_absent(union_markdown, ALPHA_TOOLS_SUBJECT, "组件目录并集筛选")
    require_absent(union_markdown, GAMMA_SUBJECT, "组件目录并集筛选")
    require_breaking_notes(union_markdown, hashes["alpha"], "组件目录并集筛选")
    if union_markdown.count(CROSS_SUBJECT) != 1:
        raise AssertionError(f"跨目录提交被重复收录：{union_markdown}")
    if union_markdown.count(f"`{hashes['cross'][:7]}`") != 1:
        raise AssertionError(f"跨目录提交哈希被重复收录：{union_markdown}")
    logging.info("CLI 验证通过：多目录并集与跨目录提交去重。")

    alpha_only = generate_cli(repo, environment, "--path", "components/alpha")
    require_success(alpha_only, "相似前缀目录边界筛选")
    alpha_markdown = alpha_only.stdout
    (artifacts / "cli-alpha-only.md").write_text(alpha_markdown, encoding="utf-8")
    require_contains(alpha_markdown, ALPHA_SUBJECT, "相似前缀目录边界筛选")
    require_contains(alpha_markdown, CROSS_SUBJECT, "相似前缀目录边界筛选")
    require_absent(alpha_markdown, BETA_SUBJECT, "相似前缀目录边界筛选")
    require_absent(alpha_markdown, ALPHA_TOOLS_SUBJECT, "相似前缀目录边界筛选")
    require_absent(alpha_markdown, GAMMA_SUBJECT, "相似前缀目录边界筛选")
    require_breaking_notes(alpha_markdown, hashes["alpha"], "Alpha 单目录筛选")
    if alpha_markdown.count(CROSS_SUBJECT) != 1:
        raise AssertionError(f"Alpha 目录中的跨目录提交被重复收录：{alpha_markdown}")
    logging.info("CLI 验证通过：相似前缀目录不会误匹配。")

    empty = generate_cli(repo, environment, "--path", "components/not-present")
    require_success(empty, "无匹配目录筛选")
    require_contains(empty.stdout, "指定目录范围内没有提交。", "无匹配目录筛选")
    require_contains(empty.stdout, "调整目录或版本范围", "无匹配目录筛选")
    (artifacts / "cli-no-match.md").write_text(empty.stdout, encoding="utf-8")
    logging.info("CLI 验证通过：无匹配路径显示明确提示。")


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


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
                "-B",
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
            f"无法启动 Chromium（{browser_source}）。请配置可用浏览器；"
            f"烟测不会自动安装浏览器。\n{error}"
        ) from error
    context = browser.new_context(
        viewport={"width": 1500, "height": 1050},
        locale="zh-CN",
        accept_downloads=True,
    )
    page = context.new_page()
    page.set_default_timeout(20_000)
    return browser, context, page


def load_scope(
    page,
    expect,
    hashes: set[str],
    path: str | list[str],
    *,
    from_ref: str = FROM_TAG,
) -> dict:
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/load")
    ) as load_event:
        page.locator("#load").click()
    response = load_event.value
    if not response.ok:
        raise AssertionError(f"读取组件提交范围失败：HTTP {response.status}。")
    request = response.request.post_data_json
    if (
        request.get("from_ref") != from_ref
        or request.get("to_ref") != TO_TAG
        or request.get("path", "") != path
    ):
        raise AssertionError("组件目录筛选路径没有随读取请求发送。")
    loaded = response.json()
    entries = loaded.get("entries", [])
    actual_hashes = {entry.get("hash") for entry in entries}
    if actual_hashes != hashes or len(entries) != len(hashes):
        raise AssertionError(
            f"网页读取的组件提交不正确：预期 {sorted(hashes)}，"
            f"实际 {sorted(actual_hashes)}。"
        )
    expect(page.locator("#entry-list article.entry")).to_have_count(len(hashes))
    if loaded.get("from_ref") != from_ref or loaded.get("to_ref") != TO_TAG:
        raise AssertionError("网页读取响应没有保留所选 Git 版本范围。")
    return loaded


def preview_scope(
    page,
    expect,
    *,
    path: str | list[str],
    from_ref: str = FROM_TAG,
) -> str:
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/preview")
    ) as preview_event:
        page.locator("#preview").click()
    response = preview_event.value
    if not response.ok:
        raise AssertionError(f"生成组件 Markdown 失败：HTTP {response.status}。")
    request = response.request.post_data_json
    if (
        request.get("from_ref") != from_ref
        or request.get("to_ref") != TO_TAG
        or request.get("path", "") != path
    ):
        raise AssertionError("生成 Markdown 请求没有保留当前版本与路径范围。")
    markdown = response.json().get("markdown")
    if not isinstance(markdown, str):
        raise AssertionError("组件 Markdown 预览响应没有返回文本。")
    expect(page.locator("#markdown-output")).to_have_value(markdown)
    return markdown


def restore_local_draft(page, expect, expected_markdown: str) -> None:
    page.locator("#restore-local-draft").click()
    expect(page.locator("#markdown-output")).to_have_value(expected_markdown)
    expect(page.locator("#local-draft-status")).to_contain_text(
        "已从浏览器 localStorage 恢复原稿"
    )


def save_diagnostics(
    artifacts: Path,
    *,
    page_errors: list[str],
    console_errors: list[str],
    failed_requests: list[str],
    http_errors: list[str],
    failure: str | None,
) -> None:
    diagnostics = {
        "pageerror": page_errors,
        "console.error": console_errors,
        "failed_requests": failed_requests,
        "http_errors": http_errors,
        "failure": failure,
    }
    (artifacts / "browser-diagnostics.json").write_text(
        json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def run_browser(
    repo: Path,
    hashes: dict[str, str],
    base_url: str,
    artifacts: Path,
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
    dialogs: list[str] = []
    diagnostic_path = artifacts / "browser-diagnostics.json"
    browser = context = page = None
    failure = None
    try:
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
        page.on(
            "dialog",
            lambda dialog: (dialogs.append(dialog.message), dialog.accept()),
        )
        try:
            page.goto(f"{base_url}/commit-range-draft", wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-ref").fill(FROM_TAG)
            page.locator("#to-ref").fill(TO_TAG)
            page.locator("#path-filter").fill("components/alpha\ncomponents/beta")
            page.locator("#title").fill("Alpha 与 Beta 组件 v2.0 发布说明")

            union_loaded = load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["beta"], hashes["cross"]},
                ["components/alpha", "components/beta"],
            )
            union_alpha = next(
                entry for entry in union_loaded["entries"] if entry.get("hash") == hashes["alpha"]
            )
            if (
                union_alpha.get("short_hash") != hashes["alpha"][:7]
                or union_alpha.get("subject") != ALPHA_SUBJECT
                or union_alpha.get("author") != "组件发布说明烟测"
                or not union_alpha.get("date")
                or union_alpha.get("breaking_change") is not True
                or union_alpha.get("breaking_description") != ALPHA_BREAKING_DESCRIPTION
                or union_alpha.get("migration_steps") != ALPHA_MIGRATION_STEPS
            ):
                raise AssertionError(f"Alpha 提交元数据丢失或错误：{union_alpha}")
            expect(page.locator("#path-scope")).to_contain_text("components/alpha、components/beta")
            logging.info("网页验证通过：多路径请求及 Alpha 提交元数据。")

            union_markdown = preview_scope(
                page,
                expect,
                path=["components/alpha", "components/beta"],
            )
            for title in ("新增 Alpha 组件能力", "修复 Beta 组件问题", "增加 Alpha 与 Beta 共享能力"):
                require_contains(union_markdown, title, "网页多组件 Markdown")
            for title in ("新增 Alpha Tools 能力", "新增无关组件能力"):
                require_absent(union_markdown, title, "网页多组件 Markdown")
            require_breaking_notes(union_markdown, hashes["alpha"], "网页多组件 Markdown")
            expect(page.locator("#markdown-preview")).to_contain_text("破坏性变更")
            expect(page.locator("#markdown-preview")).to_contain_text(
                ALPHA_BREAKING_DESCRIPTION.splitlines()[1]
            )
            expect(page.locator("#markdown-preview")).to_contain_text(
                ALPHA_MIGRATION_STEPS.splitlines()[1]
            )
            if union_markdown.count("增加 Alpha 与 Beta 共享能力") != 1:
                raise AssertionError(f"网页 Markdown 重复收录跨组件提交：{union_markdown}")
            for commit_hash in (hashes["alpha"], hashes["beta"], hashes["cross"]):
                require_contains(union_markdown, f"`{commit_hash}`", "网页多组件 Markdown 完整哈希")
            if union_markdown.count(f"`{hashes['cross']}`") != 1:
                raise AssertionError(f"跨目录提交完整哈希被重复收录：{union_markdown}")

            union_draft = union_markdown + MANUAL_NOTE
            page.locator("#markdown-output").fill(union_draft)
            expect(page.locator("#markdown-preview")).to_contain_text("组件发布人工核对")
            screenshot = artifacts / "component-release-notes.png"
            page.screenshot(path=screenshot, full_page=True)

            downloaded_file = artifacts / "component-release-notes.md"
            with page.expect_download() as download_event:
                page.locator("#download").click()
            download_event.value.save_as(downloaded_file)
            if downloaded_file.read_bytes() != union_draft.encode("utf-8"):
                raise AssertionError("下载文件与编辑器当前 Markdown 字节不一致。")
            logging.info("网页验证通过：多目录并集、人工编辑预览及 UTF-8 下载逐字节一致。")
            logging.info("页面截图：%s", screenshot)

            page.locator("#path-filter").fill("components/alpha")
            alpha_loaded = load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["cross"]},
                "components/alpha",
            )
            if {entry.get("hash") for entry in alpha_loaded["entries"]} != {
                hashes["alpha"],
                hashes["cross"],
            }:
                raise AssertionError("网页 Alpha 筛选包含范围外提交或误匹配 alpha-tools。")
            expect(page.locator("#markdown-output")).to_have_value(union_draft)
            expect(page.locator("#local-draft-status")).to_contain_text("属于旧范围/目录")
            page.locator("#restore-local-draft").click()
            expect(page.locator("#local-draft-status")).to_contain_text("此范围没有找到本地原稿")
            expect(page.locator("#markdown-output")).to_have_value(union_draft)

            alpha_markdown = preview_scope(
                page,
                expect,
                path="components/alpha",
            )
            require_contains(alpha_markdown, "新增 Alpha 组件能力", "Alpha 单目录 Markdown")
            require_contains(alpha_markdown, "增加 Alpha 与 Beta 共享能力", "Alpha 单目录 Markdown")
            require_absent(alpha_markdown, "修复 Beta 组件问题", "Alpha 单目录 Markdown")
            require_absent(alpha_markdown, "新增 Alpha Tools 能力", "Alpha 单目录 Markdown")
            require_absent(alpha_markdown, "新增无关组件能力", "Alpha 单目录 Markdown")
            if alpha_markdown.count("增加 Alpha 与 Beta 共享能力") != 1:
                raise AssertionError(f"Alpha 范围内跨目录提交被重复收录：{alpha_markdown}")
            alpha_draft = alpha_markdown + ALPHA_NOTE
            page.locator("#markdown-output").fill(alpha_draft)
            expect(page.locator("#markdown-preview")).to_contain_text("Alpha 独立原稿")
            alpha_screenshot = artifacts / "component-release-notes-alpha.png"
            page.screenshot(path=alpha_screenshot, full_page=True)

            page.locator("#from-ref").fill(MID_TAG)
            narrow_loaded = load_scope(
                page,
                expect,
                {hashes["cross"]},
                "components/alpha",
                from_ref=MID_TAG,
            )
            if len(narrow_loaded["entries"]) != 1:
                raise AssertionError("Alpha 后续版本范围应只有跨目录提交。")
            page.locator("#restore-local-draft").click()
            expect(page.locator("#local-draft-status")).to_contain_text("此范围没有找到本地原稿")
            expect(page.locator("#markdown-output")).to_have_value(alpha_draft)
            narrow_markdown = preview_scope(
                page,
                expect,
                path="components/alpha",
                from_ref=MID_TAG,
            )
            require_contains(narrow_markdown, "增加 Alpha 与 Beta 共享能力", "Alpha 后续版本 Markdown")
            require_absent(narrow_markdown, "新增 Alpha 组件能力", "Alpha 后续版本 Markdown")
            if narrow_markdown.count("增加 Alpha 与 Beta 共享能力") != 1:
                raise AssertionError(f"Alpha 后续版本跨目录提交重复：{narrow_markdown}")
            narrow_draft = narrow_markdown + VERSION_NOTE
            page.locator("#markdown-output").fill(narrow_draft)
            expect(page.locator("#markdown-preview")).to_contain_text("Alpha 后续版本原稿")
            narrow_screenshot = artifacts / "component-release-notes-alpha-v1.1-v2.0.png"
            page.screenshot(path=narrow_screenshot, full_page=True)

            page.locator("#from-ref").fill(FROM_TAG)
            load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["cross"]},
                "components/alpha",
            )
            restore_local_draft(page, expect, alpha_draft)

            page.locator("#path-filter").fill(
                "components/beta/,\n./components//alpha/,\ncomponents/beta"
            )
            load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["beta"], hashes["cross"]},
                ["components/alpha", "components/beta"],
            )
            expect(page.locator("#path-scope")).to_contain_text("components/alpha、components/beta")
            restore_local_draft(page, expect, union_draft)
            if downloaded_file.read_bytes() != union_draft.encode("utf-8"):
                raise AssertionError("路径等价归一化影响了已下载的并集原稿。")

            page.locator("#path-filter").fill("components/not-present")
            load_scope(page, expect, set(), "components/not-present")
            expect(page.locator("#status")).to_contain_text(
                "当前版本范围内没有匹配这些路径的提交"
            )
            expect(page.locator("#status")).to_contain_text("调整目录或版本范围")
            no_match_scope_screenshot = artifacts / "component-release-notes-no-match-scope.png"
            page.screenshot(path=no_match_scope_screenshot, full_page=True)

            empty_markdown = preview_scope(
                page,
                expect,
                path="components/not-present",
            )
            require_contains(
                empty_markdown,
                "此版本范围内没有可公开的变更。",
                "网页无匹配目录 Markdown",
            )
            expect(page.locator("#status")).to_contain_text(
                "Markdown 已生成"
            )
            no_match_screenshot = artifacts / "component-release-notes-no-match.png"
            page.screenshot(path=no_match_screenshot, full_page=True)
            logging.info("网页验证通过：无匹配路径显示中文提示。")
            logging.info("无匹配范围截图：%s", no_match_scope_screenshot)
            logging.info("无匹配预览截图：%s", no_match_screenshot)

            page.reload(wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-ref").fill(FROM_TAG)
            page.locator("#to-ref").fill(TO_TAG)
            page.locator("#title").fill("Alpha 与 Beta 组件 v2.0 发布说明")
            page.locator("#path-filter").fill("components/alpha\ncomponents/beta")
            load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["beta"], hashes["cross"]},
                ["components/alpha", "components/beta"],
            )
            restore_local_draft(page, expect, union_draft)
            page.locator("#path-filter").fill("components/alpha")
            load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["cross"]},
                "components/alpha",
            )
            restore_local_draft(page, expect, alpha_draft)
            page.locator("#from-ref").fill(MID_TAG)
            load_scope(
                page,
                expect,
                {hashes["cross"]},
                "components/alpha",
                from_ref=MID_TAG,
            )
            restore_local_draft(page, expect, narrow_draft)
            page.locator("#path-filter").fill("components/not-present")
            load_scope(page, expect, set(), "components/not-present", from_ref=MID_TAG)
            page.locator("#restore-local-draft").click()
            expect(page.locator("#local-draft-status")).to_contain_text(
                "此范围没有找到本地原稿"
            )
            expect(page.locator("#markdown-output")).to_have_value(narrow_draft)
            page.locator("#from-ref").fill(FROM_TAG)
            load_scope(page, expect, set(), "components/not-present")
            restore_local_draft(page, expect, empty_markdown)
            logging.info("网页验证通过：不同路径集合和版本范围的 localStorage 原稿相互隔离，刷新后仍可恢复。")

            if not dialogs:
                raise AssertionError("恢复覆盖已有编辑原稿时没有触发确认对话框。")

            if page_errors or console_errors or failed_requests or http_errors:
                raise AssertionError(
                    f"pageerror={page_errors}; console.error={console_errors}; "
                    f"failed requests={failed_requests}; HTTP errors={http_errors}"
                )
        except Exception as error:
            failure = f"{type(error).__name__}: {error}"
            try:
                page.screenshot(
                    path=artifacts / "component-release-notes-failure.png",
                    full_page=True,
                )
            except Exception as screenshot_error:
                logging.error("保存失败截图时出错：%s", screenshot_error)
            raise
        finally:
            save_diagnostics(
                artifacts,
                page_errors=page_errors,
                console_errors=console_errors,
                failed_requests=failed_requests,
                http_errors=http_errors,
                failure=failure,
            )
            context.close()
            browser.close()
    except Exception as error:
        if not diagnostic_path.exists():
            save_diagnostics(
                artifacts,
                page_errors=page_errors,
                console_errors=console_errors,
                failed_requests=failed_requests,
                http_errors=http_errors,
                failure=f"{type(error).__name__}: {error}",
            )
        raise


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temporary_root.mkdir(parents=True, exist_ok=True)
    temporary_root = temporary_root.resolve()
    artifacts = Path(
        tempfile.mkdtemp(prefix="component-release-notes-smoke-", dir=temporary_root)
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
    logging.info("组件发布说明烟测产物目录：%s", artifacts)
    server = None
    try:
        environment = isolated_environment()
        repo = artifacts / "repository"
        hashes = create_repository(repo, environment)
        logging.info("临时真实 Git 仓库已创建：%s", repo)
        run_cli_checks(repo, hashes, environment, artifacts)
        server, base_url = start_server(repo, environment, artifacts / "server.log")
        logging.info("本地网页服务已启动：%s", base_url)
        run_browser(repo, hashes, base_url, artifacts)
        logging.info("组件发布说明烟测通过。")
        return 0
    except Exception:
        logging.exception("组件发布说明烟测失败；产物保留在 %s", artifacts)
        return 1
    finally:
        if server is not None:
            stop_server(server)
        logging.info("运行日志：%s", artifacts / "run.log")


if __name__ == "__main__":
    raise SystemExit(main())
