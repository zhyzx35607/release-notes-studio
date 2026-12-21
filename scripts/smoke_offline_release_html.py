"""用真实网页服务生成图文 ZIP，并在迁移后的 file:// 页面中验收离线预览。"""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from io import BytesIO
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TITLE = "离线图文发布验收项目 2.0"

# A tiny valid PNG keeps this smoke test deterministic and does not require an
# image fixture in the repository.
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/E4cAAAAASUVORK5CYII="
)


class Tee:
    """Write the smoke output to both the terminal and the evidence log."""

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


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def start_server(repo: Path, evidence: Path) -> tuple[subprocess.Popen[bytes], str, Path]:
    """Start the production web entry point and wait until it serves HTTP."""

    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    server_log = evidence / "web-server.log"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT), environment.get("PYTHONPATH", "")) if value
    )
    command = [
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
    ]
    print("启动正式网页入口：" + " ".join(command))
    output = server_log.open("w", encoding="utf-8")
    server = subprocess.Popen(
        command,
        cwd=ROOT,
        env=environment,
        stdout=output,
        stderr=subprocess.STDOUT,
    )
    # The child inherits the log file descriptor.  Closing the parent's copy
    # here still leaves the descriptor open in the child until it exits.
    output.close()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("正式网页服务提前退出。")
        try:
            with urllib.request.urlopen(base_url + "/", timeout=1) as response:
                if response.status == 200:
                    print(f"正式网页入口可访问：{base_url}/")
                    return server, base_url, server_log
        except (OSError, urllib.error.URLError):
            time.sleep(0.05)
    stop_server(server)
    raise RuntimeError("正式网页服务未能启动。")


def stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def request_bytes(
    base_url: str,
    path: str,
    data: bytes | None = None,
    *,
    headers: dict[str, str] | None = None,
    expected_status: int = 200,
) -> bytes:
    request = urllib.request.Request(
        base_url + path,
        data=data,
        headers=headers or {},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            if response.status != expected_status:
                raise RuntimeError(
                    f"{path} 返回 HTTP {response.status}，预期 HTTP {expected_status}。"
                )
            return response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{path} 返回 HTTP {error.code}：{detail}") from error


def create_bundle(repo: Path, cache: Path, evidence: Path) -> dict[str, object]:
    """Upload two screenshots and export a ZIP through the production APIs."""

    # The web process reads TMPDIR when resolving the illustrated-bundle store.
    # The caller sets this before starting the process, while this assertion
    # documents the isolated cache that is retained as evidence.
    cache.mkdir(parents=True, exist_ok=True)
    server, base_url, server_log = start_server(repo, evidence)
    archive_bytes: bytes | None = None
    assets: list[dict[str, str]] = []
    markdown = ""
    try:
        for filename in ("功能截图.png", "迁移后的截图.png"):
            payload = request_bytes(
                base_url,
                "/api/illustrated/assets",
                _PNG,
                headers={
                    "Content-Type": "image/png",
                    "X-File-Name": urllib.parse.quote(filename),
                },
                expected_status=201,
            )
            asset = json.loads(payload)
            if not isinstance(asset, dict) or not isinstance(asset.get("path"), str):
                raise RuntimeError(f"上传图片返回格式无效：{asset!r}")
            assets.append({key: str(value) for key, value in asset.items()})

        markdown = (
            f"# {TITLE}\n\n"
            "## 离线预览\n\n"
            f"![功能截图说明]({assets[0]['path']})\n\n"
            f"![迁移后的截图说明]({assets[1]['path']})\n\n"
            "这个发布包可以复制到另一台机器后直接打开。\n"
        )
        draft = {"title": TITLE, "markdown": markdown, "audience": "user"}
        request_bytes(
            base_url,
            "/api/illustrated/draft",
            json.dumps(draft, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        archive_bytes = request_bytes(
            base_url,
            "/api/illustrated/export",
            json.dumps({"title": TITLE, "markdown": markdown}, ensure_ascii=False).encode(
                "utf-8"
            ),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        if not archive_bytes.startswith(b"PK"):
            raise RuntimeError("图文导出接口没有返回 ZIP 文件。")
        print(f"已通过 API 上传 {len(assets)} 张图片并导出 ZIP（{len(archive_bytes)} 字节）。")
    finally:
        stop_server(server)
        print("正式网页服务已停止，下面的预览验收只使用 file://。")

    if archive_bytes is None:
        raise RuntimeError("图文导出没有产生 ZIP。")
    archive_path = evidence / "artifacts" / "offline-release-bundle.zip"
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_bytes(archive_bytes)
    source_path = archive_path.with_name("offline-release-source.md")
    source_path.write_text(markdown, encoding="utf-8")
    return {
        "archive": archive_path,
        "source": source_path,
        "server_log": server_log,
        "assets": assets,
        "markdown": markdown,
        "cache": cache,
    }


def unpack_and_move(archive_path: Path, evidence: Path) -> dict[str, Path | str]:
    """Extract a bundle, move it, and verify all Markdown image references."""

    extracted = evidence / "extracted-release-bundle"
    moved = evidence / "migrated-release-bundle"
    extracted.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if "preview.html" not in names:
            raise RuntimeError(f"ZIP 缺少 preview.html：{names!r}")
        markdown_names = [name for name in names if name.endswith(".md")]
        if len(markdown_names) != 1:
            raise RuntimeError(f"ZIP 中 Markdown 文件数量异常：{markdown_names!r}")
        archive.extractall(extracted)
    shutil.move(str(extracted), str(moved))
    markdown_path = moved / markdown_names[0]
    preview_path = moved / "preview.html"
    if not markdown_path.is_file() or not preview_path.is_file():
        raise RuntimeError("移动后的图文包缺少 Markdown 或 preview.html。")
    markdown = markdown_path.read_text(encoding="utf-8")
    references = re.findall(r"!\[[^\]]*\]\((images/[^)]+)\)", markdown)
    if len(references) != 2:
        raise RuntimeError(f"移动后的 Markdown 图片引用数量异常：{references!r}")
    for reference in references:
        image_path = moved / reference
        if not image_path.is_file():
            raise RuntimeError(f"移动后的图文包缺少图片：{reference}")
    print(f"ZIP 已解压并移动到：{moved}")
    return {
        "moved": moved,
        "markdown": markdown_path,
        "preview": preview_path,
        "references": references,
    }


def _is_executable_file(path: Path) -> bool:
    try:
        return path.is_file() and bool(path.stat().st_mode & 0o111) and os.access(path, os.X_OK)
    except OSError:
        return False


def _browser_cache_roots(default_path: Path | None) -> list[Path]:
    roots: list[Path] = []
    configured_roots = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured_roots and configured_roots != "0":
        roots.extend(
            Path(value).expanduser()
            for value in configured_roots.split(os.pathsep)
            if value
        )
    if default_path is not None:
        for parent in default_path.parents:
            if re.fullmatch(r"chromium(?:_headless_shell)?-\d+", parent.name):
                roots.append(parent.parent)
    unique_roots: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            unique_roots.append(root)
    return unique_roots


def _discovered_browser_candidates(roots: list[Path]) -> list[Path]:
    candidates: list[Path] = []
    patterns = (
        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
        "chromium-*/chrome-linux64/chrome",
    )
    for root in roots:
        for pattern in patterns:
            try:
                candidates.extend(
                    path for path in root.glob(pattern) if _is_executable_file(path)
                )
            except OSError:
                continue
    unique_candidates = sorted({str(path): path for path in candidates}.values(), key=str)

    def sort_key(path: Path) -> tuple[int, int, str]:
        version_directory = path.parents[1].name
        match = re.search(r"-(\d+)$", version_directory)
        version = int(match.group(1)) if match else -1
        kind = 0 if path.name == "chrome-headless-shell" else 1
        return kind, -version, str(path)

    return sorted(unique_candidates, key=sort_key)


def resolve_chromium_executable(playwright: object) -> Path:
    """Resolve a usable Chromium binary without silently skipping browser checks."""

    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    if configured:
        explicit_path = Path(configured).expanduser()
        if not _is_executable_file(explicit_path):
            raise RuntimeError(
                "PLAYWRIGHT_CHROMIUM_EXECUTABLE 已设置但不是可执行文件："
                f"{explicit_path}"
            )
        return explicit_path

    default_value = getattr(getattr(playwright, "chromium", None), "executable_path", "")
    default_path = Path(str(default_value)).expanduser() if default_value else None
    if default_path is not None and _is_executable_file(default_path):
        return default_path

    roots = _browser_cache_roots(default_path)
    candidates = _discovered_browser_candidates(roots)
    if candidates:
        return candidates[0]

    checked_sources: list[str] = []
    configured_roots = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured_roots:
        checked_sources.append(f"PLAYWRIGHT_BROWSERS_PATH={configured_roots}")
    if default_path is not None:
        checked_sources.append(f"Playwright 默认路径={default_path}")
    if roots:
        checked_sources.append("缓存目录=" + ", ".join(str(root) for root in roots))
    source_text = "；".join(checked_sources) or "未发现可用的 Playwright 浏览器目录"
    raise RuntimeError(
        "未找到可执行的 Chromium，无法进行浏览器离线验收。已检查："
        f"{source_text}。请安装 Chromium，或设置 PLAYWRIGHT_CHROMIUM_EXECUTABLE。"
    )


def run_browser(preview_path: Path, evidence: Path) -> dict[str, object]:
    """Open the moved preview as a local file and inspect its rendered DOM."""

    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "需要 Playwright Python 包；请先安装 playwright 并配置 Chromium。"
        ) from error

    page_errors: list[str] = []
    console_errors: list[str] = []
    failed_requests: list[str] = []
    http_errors: list[str] = []
    network_requests: list[str] = []
    screenshot_path = evidence / "artifacts" / "offline-release-preview.png"
    file_url = preview_path.as_uri()
    # Playwright's temporary Chrome profile includes TMPDIR in its Unix socket
    # path.  A CI workspace can have a very long TMPDIR, which exceeds Chrome's
    # socket limit, so use the conventional short system temporary directory
    # only for the browser process and restore the caller's value afterwards.
    old_tmpdir = os.environ.get("TMPDIR")
    os.environ["TMPDIR"] = "/tmp"
    try:
        with sync_playwright() as playwright:
            browser = None
            context = None
            primary_exception: BaseException | None = None
            try:
                executable = resolve_chromium_executable(playwright)
                browser = playwright.chromium.launch(
                    executable_path=str(executable),
                    headless=True,
                )
                context = browser.new_context(
                    viewport={"width": 1400, "height": 1000}, locale="zh-CN"
                )
                context.set_offline(True)
                page = context.new_page()
                page.set_default_timeout(20_000)
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: console_errors.append(message.text)
                    if message.type == "error"
                    else None,
                )
                page.on(
                    "request",
                    lambda request: network_requests.append(request.url)
                    if urllib.parse.urlsplit(request.url).scheme in {"http", "https"}
                    else None,
                )
                page.on(
                    "requestfailed",
                    lambda request: failed_requests.append(
                        f"{request.url}: {request.failure}"
                    ),
                )
                page.on(
                    "response",
                    lambda response: http_errors.append(
                        f"HTTP {response.status} {response.url}"
                    )
                    if response.status >= 400
                    else None,
                )
                response = page.goto(file_url, wait_until="networkidle")
                if response is not None and response.status >= 400:
                    http_errors.append(f"HTTP {response.status} {response.url}")
                page.wait_for_function(
                    """
                    () => document.images.length === 2 &&
                      [...document.images].every(image => image.complete && image.naturalWidth > 0)
                    """
                )
                title = page.title()
                headings = page.locator("h1, h2").all_text_contents()
                captions = page.locator("figcaption").all_text_contents()
                image_dimensions = page.locator("img").evaluate_all(
                    "images => images.map(image => ({src: image.src, naturalWidth: image.naturalWidth, naturalHeight: image.naturalHeight}))"
                )
                if title != TITLE:
                    raise AssertionError(f"离线预览标题不符：{title!r}")
                if headings != [TITLE, "离线预览"]:
                    raise AssertionError(f"离线预览章节不符：{headings!r}")
                if captions != ["功能截图说明", "迁移后的截图说明"]:
                    raise AssertionError(f"离线预览图片说明不符：{captions!r}")
                if len(image_dimensions) != 2 or any(
                    int(image["naturalWidth"]) <= 0 for image in image_dimensions
                ):
                    raise AssertionError(f"离线预览图片未加载：{image_dimensions!r}")
                page.screenshot(path=str(screenshot_path), full_page=True)
                if (
                    page_errors
                    or console_errors
                    or failed_requests
                    or http_errors
                    or network_requests
                ):
                    raise AssertionError(
                        f"pageerror={page_errors}; console.error={console_errors}; "
                        f"failed requests={failed_requests}; HTTP errors={http_errors}; "
                        f"HTTP(S) requests while offline={network_requests}"
                    )
                print(f"显式断网（Playwright context.set_offline=True）后 file:// 预览验收通过：{file_url}")
                print(f"断网期间 HTTP(S) 请求数：{len(network_requests)}")
                print(f"浏览器验收截图：{screenshot_path}")
                return {
                    "file_url": file_url,
                    "offline_mode": True,
                    "network_requests": network_requests,
                    "title": title,
                    "headings": headings,
                    "captions": captions,
                    "image_dimensions": image_dimensions,
                    "screenshot": screenshot_path,
                    "page_errors": page_errors,
                    "console_errors": console_errors,
                    "failed_requests": failed_requests,
                    "http_errors": http_errors,
                }
            except BaseException as error:
                primary_exception = error
                raise
            finally:
                cleanup_errors: list[BaseException] = []
                if context is not None:
                    try:
                        context.close()
                    except BaseException as error:
                        cleanup_errors.append(error)
                if browser is not None:
                    try:
                        browser.close()
                    except BaseException as error:
                        cleanup_errors.append(error)
                if cleanup_errors:
                    if primary_exception is None:
                        raise cleanup_errors[0]
                    print(
                        "浏览器清理失败，但保留首个验收异常："
                        + "; ".join(str(error) for error in cleanup_errors),
                        file=sys.stderr,
                    )
    finally:
        if old_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = old_tmpdir


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(evidence: Path) -> None:
    root = evidence / "temporary-root"
    repository = root / "项目仓库"
    cache = root / "cache"
    repository.mkdir(parents=True)
    cache.mkdir(parents=True)
    # The production subprocess receives TMPDIR through start_server's copy of
    # the current environment.  Keep this process setting local and explicit.
    old_tmpdir = os.environ.get("TMPDIR")
    os.environ["TMPDIR"] = str(cache)
    try:
        bundle = create_bundle(repository, cache, evidence)
    finally:
        if old_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = old_tmpdir
    moved = unpack_and_move(bundle["archive"], evidence)
    browser = run_browser(moved["preview"], evidence)
    archive_path = bundle["archive"]
    markdown_path = moved["markdown"]
    preview_path = moved["preview"]
    metadata = {
        "command": "python scripts/smoke_offline_release_html.py",
        "title": TITLE,
        "repository": str(repository),
        "cache": str(cache),
        "server_log": str(bundle["server_log"]),
        "archive": str(archive_path),
        "archive_sha256": sha256(archive_path),
        "source_markdown": str(bundle["source"]),
        "moved_directory": str(moved["moved"]),
        "markdown": str(markdown_path),
        "markdown_sha256": sha256(markdown_path),
        "preview": str(preview_path),
        "preview_sha256": sha256(preview_path),
        "image_references": moved["references"],
        "browser": {
            key: str(value) if isinstance(value, Path) else value
            for key, value in browser.items()
        },
    }
    metadata_path = evidence / "verification.json"
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"验收元数据：{metadata_path}")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temporary_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(
        tempfile.mkdtemp(prefix="offline-release-html-", dir=temporary_root)
    )
    log_path = evidence / "run.log"
    exit_path = evidence / "exit-code.txt"
    exit_code = 0
    primary_exception: str | None = None
    with log_path.open("w", encoding="utf-8") as log_file:
        output = Tee(sys.stdout, log_file)
        with redirect_stdout(output), redirect_stderr(output):
            print(f"证据目录：{evidence}")
            print("验收入口：python scripts/smoke_offline_release_html.py")
            try:
                verify(evidence)
                print("真实网页 API 到迁移后 file:// 离线 HTML 验收通过。")
            except Exception:
                primary_exception = traceback.format_exc()
                exit_code = 1
                print("首个有效异常（离线 HTML 验收步骤）：")
                print(primary_exception, end="")
            print(f"退出码：{exit_code}")
            try:
                exit_path.write_text(f"{exit_code}\n", encoding="utf-8")
            except Exception:
                save_exception = traceback.format_exc()
                stage = "后续" if primary_exception else "最终"
                print(
                    f"{stage}证据保存失败（exit-code.txt）；"
                    "不会覆盖首个有效异常。",
                    file=sys.stderr,
                )
                print(save_exception, file=sys.stderr, end="")
                exit_code = 1
    print(f"完整验收日志：{log_path}")
    if exit_path.exists():
        print(f"验收退出码：{exit_path}")
    else:
        print("验收退出码文件未能保存；请查看完整验收日志和进程退出码。")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
