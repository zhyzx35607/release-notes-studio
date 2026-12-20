"""真实验收 Git 范围、网页当前稿与命令行 HTML 的离线一致性。"""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FROM_REF = "版本-1.0"
TO_REF = "版本-1.1"
TITLE = "离线发布验收项目 v1.1"
SOURCE_URL = "https://github.com/example/offline-release-demo"
ISSUE_URL = f"{SOURCE_URL}/issues/42"
MALICIOUS_HTML = (
    '<script>window.offlineReleaseInjected=true</script>'
    '<img src="https://example.invalid/恶意图片.svg" '
    'onerror="window.offlineReleaseInjected=true">'
)
MANUAL_EDIT = """
## 人工确认的升级步骤

1. 先备份当前配置。
2. 使用 `离线升级` 命令重新生成页面。

```sh
printf '中文离线代码\\n'
```

这段人工补充必须出现在当前下载稿，而不是重新生成的 Git 初稿。
"""
DOM_SNAPSHOT = """root => {
    function snapshot(node) {
        if (node.nodeType === Node.TEXT_NODE) {
            return node.textContent.trim() || node.parentElement.closest('pre, code')
                ? node.textContent : null;
        }
        if (node.nodeType !== Node.ELEMENT_NODE) return null;
        return [node.tagName.toLowerCase(),
            [...node.attributes].map(attribute => [attribute.name, attribute.value]).sort(),
            [...node.childNodes].map(snapshot).filter(value => value !== null)];
    }
    return [...root.childNodes].map(snapshot).filter(value => value !== null);
}"""


class Tee:
    def __init__(self, *streams) -> None:
        self.streams = streams

    def write(self, text: str) -> int:
        for stream in self.streams:
            stream.write(text)
            stream.flush()
        return len(text)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def command(arguments: list[str], cwd: Path = ROOT) -> str:
    print("$ " + " ".join(arguments))
    result = subprocess.run(arguments, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    for output, stream in ((result.stdout, sys.stdout), (result.stderr, sys.stderr)):
        if output:
            print(output, file=stream, end="" if output.endswith("\n") else "\n")
    if result.returncode:
        raise RuntimeError(f"命令退出码为 {result.returncode}：{' '.join(arguments)}")
    return result.stdout.strip()


def git(repo: Path, *arguments: str) -> str:
    return command(["git", *arguments], cwd=repo)


def cli(*arguments: str) -> str:
    return command([sys.executable, "-m", "release_notes_studio", *arguments])


def write_json(path: Path, document: object) -> None:
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def create_repository(repo: Path) -> dict[str, str]:
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main")
    for key, value in {
        "user.name": "离线发布验收维护者",
        "user.email": "offline-release@example.invalid",
        "commit.gpgsign": "false",
    }.items():
        git(repo, "config", key, value)
    git(repo, "remote", "add", "origin", SOURCE_URL + ".git")

    def commit(subject: str) -> str:
        (repo / "中文记录.md").write_text(subject + "\n", encoding="utf-8")
        git(repo, "add", "--", "中文记录.md")
        git(repo, "commit", "--quiet", "-m", subject)
        return git(repo, "rev-parse", "HEAD")

    commit("chore: 初始化中文验收仓库")
    git(repo, "tag", FROM_REF)
    feature = commit(f"feat: 新增 `离线导出` 并关联 [问题 #42]({ISSUE_URL})")
    fix = commit(f"fix: 修复预览并回溯 [来源提交]({SOURCE_URL}/commit/{feature})")
    malicious = commit("fix: 安全展示恶意提交原文 " + MALICIOUS_HTML)
    git(repo, "tag", TO_REF)
    commit("docs: 范围外的下一版本内容")
    return {"feature": feature, "fix": fix, "malicious": malicious}


def stop_server(server: subprocess.Popen) -> None:
    if server.poll() is None:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=10)


def start_server(repo: Path, log_path: Path) -> tuple[subprocess.Popen, str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    arguments = [sys.executable, "-m", "release_notes_studio", "web", "--repo", str(repo),
                 "--host", "127.0.0.1", "--port", str(port)]
    print("启动正式网页入口：" + " ".join(arguments))
    with log_path.open("w", encoding="utf-8") as output:
        server = subprocess.Popen(arguments, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and server.poll() is None:
        try:
            with urlopen(base_url + "/commit-range-draft", timeout=1) as response:
                if response.status == 200:
                    return server, base_url
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    raise RuntimeError("正式网页服务未能启动，请查看网页服务日志。")


def browser_check(repo: Path, evidence: Path, hashes: dict[str, str],
                  server: subprocess.Popen, base_url: str, verification: dict) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError("请先按 README 安装 Playwright；本脚本不会安装浏览器。") from error

    errors = {"pageerror": [], "console.error": [], "requestfailed": [], "HTTP5xx": []}
    requests = []
    phase = "网页预览"
    verification["browser_errors"] = errors
    verification["requests"] = requests
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    launch_options = {"executable_path": executable} if executable else {
        "channel": "chromium-headless-shell"
    }

    def observe(page) -> None:
        page.on("pageerror", lambda error: errors["pageerror"].append(f"{phase}：{error}"))
        page.on("console", lambda message: errors["console.error"].append(f"{phase}：{message.text}")
                if message.type == "error" else None)
        page.on("requestfailed", lambda request: errors["requestfailed"].append(
            f"{phase}：{request.url}：{request.failure}"))
        page.on("request", lambda request: requests.append({
            "phase": phase, "url": request.url, "resource_type": request.resource_type,
        }))
        page.on("response", lambda response: errors["HTTP5xx"].append(
            f"{phase}：HTTP {response.status} {response.url}") if response.status >= 500 else None)

    def content_checks(page, root, *, edited: bool) -> None:
        expect(root.locator("h1")).to_have_text(TITLE)
        for category in ("新增功能", "修复"):
            expect(root.locator("h2").filter(has_text=category)).to_be_visible()
        expect(root.locator("ul li").first).to_be_visible()
        expect(root.locator("code").filter(has_text="离线导出")).to_be_visible()
        expect(root.locator(f'a[href="{ISSUE_URL}"]')).to_have_text("问题 #42")
        expect(root.locator(f'a[href="{SOURCE_URL}/commit/{hashes["feature"]}"]')).to_have_text("来源提交")
        expect(root).to_contain_text(MALICIOUS_HTML)
        assert root.locator("script, img, iframe, object, embed, svg").count() == 0, "恶意原文生成了活动元素。"
        assert page.evaluate("window.offlineReleaseInjected === undefined"), "恶意提交原文执行了脚本。"
        if edited:
            expect(root.locator("ol li")).to_have_count(2)
            expect(root.locator("pre code")).to_have_text("printf '中文离线代码\\n'")
            expect(root).to_contain_text("这段人工补充必须出现在当前下载稿")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **launch_options)
        context = browser.new_context(viewport={"width": 1440, "height": 1100},
                                      locale="zh-CN", accept_downloads=True)
        context.on("page", observe)
        page = context.new_page()
        page.set_default_timeout(20_000)
        try:
            page.goto(base_url + "/commit-range-draft", wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            for selector, value in (("#from-ref", FROM_REF), ("#to-ref", TO_REF), ("#title", TITLE)):
                page.locator(selector).fill(value)
            with page.expect_response("**/api/commit-range-draft/load") as loaded:
                page.locator("#load").click()
            assert loaded.value.ok, "读取真实 Git 范围失败。"
            payload = loaded.value.json()
            write_json(evidence / "range-response.json", payload)
            assert {entry["hash"] for entry in payload["entries"]} == set(hashes.values()), "范围提交不符。"
            verification["checks"]["exact_git_range"] = True
            with page.expect_response("**/api/commit-range-draft/preview") as preview:
                page.locator("#preview").click()
            assert preview.value.ok, "生成网页预览失败。"
            initial_markdown = preview.value.json()["markdown"]
            expect(page.locator("#markdown-output")).to_have_value(initial_markdown)
            assert initial_markdown == (evidence / "cli-range.md").read_text(encoding="utf-8"), "网页与 CLI 读取范围或正文不一致。"
            assert "范围外的下一版本内容" not in initial_markdown, "范围外提交进入了正文。"
            (evidence / "preview-initial.md").write_text(initial_markdown, encoding="utf-8")
            root = page.locator("#markdown-preview")
            content_checks(page, root, edited=False)
            initial_dom = root.evaluate(DOM_SNAPSHOT)
            with page.expect_download() as downloaded:
                page.locator("#download-html").click()
            assert downloaded.value.suggested_filename.endswith(".html"), "下载文件不是 HTML。"
            downloaded.value.save_as(evidence / "web-initial.html")

            edited_markdown = initial_markdown.rstrip() + "\n" + MANUAL_EDIT
            (evidence / "preview-edited.md").write_text(edited_markdown, encoding="utf-8")
            page.locator("#markdown-output").fill(edited_markdown)
            content_checks(page, root, edited=True)
            edited_dom = root.evaluate(DOM_SNAPSHOT)
            with page.expect_download() as downloaded:
                page.locator("#download-html").click()
            downloaded.value.save_as(evidence / "web-edited.html")
            expect(page.locator("#markdown-output")).to_have_value(edited_markdown)
            page.screenshot(path=str(evidence / "preview.png"), full_page=True)
            cli("release", FROM_REF, TO_REF, "--repo", str(repo), "--title", TITLE,
                "--draft-output", str(evidence / "saved-draft.json"), "--output", str(evidence / "seed.md"))
            cli("release-edit", str(evidence / "saved-draft.json"),
                "--markdown-file", str(evidence / "preview-edited.md"))
            cli("release-export", str(evidence / "saved-draft.json"), "--format", "html",
                "--output", str(evidence / "cli-edited.html"))
            saved = json.loads((evidence / "saved-draft.json").read_text(encoding="utf-8"))
            assert saved["markdowns"]["user"] == edited_markdown, "CLI 保存草稿丢失了人工修改。"
            verification["checks"]["same_initial_markdown"] = True
            verification["checks"]["current_edited_markdown_saved"] = True
            write_json(evidence / "preview-dom.json", {"initial": initial_dom, "edited": edited_dom})

            stop_server(server)
            try:
                urlopen(base_url + "/commit-range-draft", timeout=1)
            except OSError:
                verification["checks"]["server_stopped"] = True
            else:
                raise AssertionError("网页服务关闭后仍可访问，不能证明脱离服务。")
            context.set_offline(True)
            verification["checks"]["browser_offline"] = True
            phase = "离线文件"
            dom_results = {}
            for filename, expected_dom, edited in (
                ("cli-range.html", initial_dom, False),
                ("web-initial.html", initial_dom, False),
                ("cli-edited.html", edited_dom, True),
                ("web-edited.html", edited_dom, True),
            ):
                page.goto((evidence / filename).as_uri(), wait_until="networkidle")
                expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
                assert page.evaluate("document.characterSet.toUpperCase()") == "UTF-8", "离线 HTML 编码不是 UTF-8。"
                exported = page.locator("h1").filter(has_text=TITLE).locator("..")
                assert exported.count() == 1, "导出 HTML 没有唯一的发布正文容器。"
                content_checks(page, exported, edited=edited)
                actual_dom = exported.evaluate(DOM_SNAPSHOT)
                dom_results[filename] = actual_dom
                assert actual_dom == expected_dom, f"{filename} 的正文 DOM 与网页预览不一致。"
                assets = page.evaluate("""() => ({
                    scripts: [...document.querySelectorAll('script')].map(script => ({
                        type: script.type,
                        source: script.getAttribute('src'),
                    })),
                    elements: [...document.querySelectorAll(
                        'link[href], img[src], iframe[src], object[data], embed[src], '
                        + 'video[src], audio[src], source[src], track[src], [srcset], [poster]'
                    )].map(element => element.outerHTML),
                    css: [...document.querySelectorAll('style')].map(style => style.textContent)
                        .filter(css => /@import|url\\s*\\(/i.test(css))
                })""")
                assert len(assets["scripts"]) == 3 and all(
                    script["source"] is None for script in assets["scripts"]
                ), f"{filename} 的内嵌渲染脚本不完整或包含外部来源：{assets['scripts']}"
                assert not assets["elements"] and not assets["css"], (
                    f"{filename} 包含离线依赖：{assets}"
                )
                print(f"离线正文、中文、列表、代码、来源链接与安全检查通过：{filename}")
            write_json(evidence / "offline-dom.json", dom_results)
            page.screenshot(path=str(evidence / "offline.png"), full_page=True)
            verification["checks"].update({
                "initial_preview_cli_download_dom_equal": True,
                "edited_preview_cli_download_dom_equal": True,
                "malicious_commit_is_literal_text": True,
                "offline_assets_are_embedded": True,
            })
            external = [request for request in requests if request["url"].startswith(("http://", "https://"))
                        and (request["phase"] == "离线文件" or not request["url"].startswith(base_url + "/"))]
            assert not external, f"页面请求了外部或离线网络资源：{external}"
            assert not any(errors.values()), f"浏览器出现运行错误：{errors}"
            verification["checks"]["no_browser_errors_or_external_requests"] = True
        finally:
            write_json(evidence / "browser-events.json", {"errors": errors, "requests": requests})
            context.close()
            browser.close()


def verify(evidence: Path, verification: dict) -> None:
    verification["source_commit"] = command(["git", "rev-parse", "HEAD"])
    verification["source_worktree"] = command(["git", "status", "--porcelain"])
    (evidence / "source-head.txt").write_text(verification["source_commit"] + "\n", encoding="utf-8")
    repo = evidence / "真实中文仓库"
    hashes = create_repository(repo)
    verification.update({"repository": str(repo), "from_ref": FROM_REF, "to_ref": TO_REF,
                         "commit_hashes": hashes, "remote": git(repo, "remote", "get-url", "origin")})
    git(repo, "bundle", "create", str(evidence / "repository.bundle"), "--all")
    git(repo, "bundle", "verify", str(evidence / "repository.bundle"))
    arguments = [FROM_REF, TO_REF, "--repo", str(repo), "--title", TITLE]
    cli("draft-range", *arguments, "--output", str(evidence / "cli-range.md"))
    cli("draft-range", *arguments, "--format", "html", "--output", str(evidence / "cli-range.html"))
    server_log = evidence / "web-server.log"
    server, base_url = start_server(repo, server_log)
    verification["base_url"] = base_url
    try:
        browser_check(repo, evidence, hashes, server, base_url, verification)
    finally:
        stop_server(server)
        print("\n--- 正式网页服务完整日志 ---")
        print(server_log.read_text(encoding="utf-8", errors="replace"), end="")
    verification["artifacts_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(evidence.iterdir()) if path.is_file() and path.name != "run.log"
    }


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    temporary_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix="release-offline-html-", dir=temporary_root))
    relative_evidence = evidence.relative_to(ROOT)
    os.environ["TMPDIR"] = str(relative_evidence / "tmp")
    os.environ["XDG_CACHE_HOME"] = str(relative_evidence / "cache")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH", ""))))
    Path(os.environ["TMPDIR"]).mkdir()
    sys.dont_write_bytecode = True
    verification = {"command": "python3 scripts/smoke_offline_release_html.py", "checks": {}}
    exit_code = 0
    with (evidence / "run.log").open("w", encoding="utf-8") as log:
        with redirect_stdout(Tee(sys.stdout, log)), redirect_stderr(Tee(sys.stderr, log)):
            print(f"证据目录：{evidence}")
            try:
                verify(evidence, verification)
                print("真实 Git、网页当前稿、CLI HTML 与脱离服务离线验收全部通过。")
            except Exception:
                traceback.print_exc()
                exit_code = 1
            verification["exit_code"] = exit_code
            write_json(evidence / "verification.json", verification)
            print(f"核对 JSON：{evidence / 'verification.json'}")
            print(f"退出码：{exit_code}")
    (evidence / "exit-code.txt").write_text(f"{exit_code}\n", encoding="utf-8")
    print(f"完整实际日志：{evidence / 'run.log'}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
