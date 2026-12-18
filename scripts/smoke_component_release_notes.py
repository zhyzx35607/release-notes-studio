#!/usr/bin/env python3
"""以真实 Git 仓库和 Chromium 冒烟验证组件发布说明路径筛选。"""

from __future__ import annotations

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
TO_TAG = "v2.0"
ALPHA_SUBJECT = "feat(alpha): 新增 Alpha 组件能力"
BETA_SUBJECT = "fix(beta): 修复 Beta 组件问题"
ALPHA_TOOLS_SUBJECT = "feat(alpha-tools): 新增 Alpha Tools 能力"
CROSS_SUBJECT = "feat: 增加 Alpha 与 Beta 共享能力"
GAMMA_SUBJECT = "feat(gamma): 新增无关组件能力"
MANUAL_NOTE = "\n## 组件发布人工核对\n\n- 已确认筛选范围与下载原稿一致。\n"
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
            ALPHA_SUBJECT,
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
    if alpha_markdown.count(CROSS_SUBJECT) != 1:
        raise AssertionError(f"Alpha 目录中的跨目录提交被重复收录：{alpha_markdown}")
    logging.info("CLI 验证通过：相似前缀目录不会误匹配。")

    empty = generate_cli(repo, environment, "--path", "components/not-present")
    require_success(empty, "无匹配目录筛选")
    require_contains(empty.stdout, "指定目录范围内没有提交。", "无匹配目录筛选")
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


def load_scope(page, expect, hashes: set[str], path: str) -> dict:
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/load")
    ) as load_event:
        page.locator("#load").click()
    response = load_event.value
    if not response.ok:
        raise AssertionError(f"读取组件提交范围失败：HTTP {response.status}。")
    request = response.request.post_data_json
    if (
        request.get("from_ref") != FROM_TAG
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
    return loaded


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
            page.locator("#path-filter").fill("components/alpha")
            page.locator("#title").fill("Alpha 组件 v2.0 发布说明")

            loaded = load_scope(
                page,
                expect,
                {hashes["alpha"], hashes["cross"]},
                "components/alpha",
            )
            if {entry.get("hash") for entry in loaded["entries"]} != {
                hashes["alpha"],
                hashes["cross"],
            }:
                raise AssertionError("网页 Alpha 组件筛选包含范围外提交。")
            logging.info("网页验证通过：单组件路径随请求发送且只读取匹配提交。")

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as preview_event:
                page.locator("#preview").click()
            preview_response = preview_event.value
            if not preview_response.ok:
                raise AssertionError(f"生成组件 Markdown 失败：HTTP {preview_response.status}。")
            preview_request = preview_response.request.post_data_json
            if preview_request.get("path", "") != "components/alpha":
                raise AssertionError("生成 Markdown 请求未保留组件目录筛选路径。")
            generated_markdown = preview_response.json().get("markdown")
            if not isinstance(generated_markdown, str):
                raise AssertionError("组件 Markdown 预览响应没有返回文本。")
            expect(page.locator("#markdown-output")).to_have_value(generated_markdown)
            require_contains(generated_markdown, ALPHA_SUBJECT, "Alpha 组件 Markdown")
            require_contains(generated_markdown, CROSS_SUBJECT, "Alpha 组件 Markdown")
            require_absent(generated_markdown, BETA_SUBJECT, "Alpha 组件 Markdown")
            require_absent(generated_markdown, ALPHA_TOOLS_SUBJECT, "Alpha 组件 Markdown")
            require_absent(generated_markdown, GAMMA_SUBJECT, "Alpha 组件 Markdown")
            if generated_markdown.count(CROSS_SUBJECT) != 1:
                raise AssertionError(f"网页 Markdown 重复收录跨组件提交：{generated_markdown}")

            edited_markdown = generated_markdown + MANUAL_NOTE
            page.locator("#markdown-output").fill(edited_markdown)
            expect(page.locator("#markdown-preview")).to_contain_text("组件发布人工核对")
            screenshot = artifacts / "component-release-notes.png"
            page.screenshot(path=screenshot, full_page=True)

            downloaded_file = artifacts / "component-release-notes.md"
            with page.expect_download() as download_event:
                page.locator("#download").click()
            download_event.value.save_as(downloaded_file)
            if downloaded_file.read_bytes() != edited_markdown.encode("utf-8"):
                raise AssertionError("下载文件与编辑器当前 Markdown 字节不一致。")
            logging.info("网页验证通过：人工编辑预览、截图及 UTF-8 下载内容。")
            logging.info("页面截图：%s", screenshot)

            if page_errors or console_errors or failed_requests or http_errors:
                raise AssertionError(
                    f"pageerror={page_errors}; console.error={console_errors}; "
                    f"failed requests={failed_requests}; HTTP errors={http_errors}"
                )
        finally:
            context.close()
            browser.close()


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
