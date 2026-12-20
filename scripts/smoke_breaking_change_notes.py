"""Use a real Git range and Chromium to verify breaking-change highlights."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
CLI = Path("/usr/local/bin/release-notes")
ARTIFACTS = Path(tempfile.gettempdir()) / "breaking-change-notes-smoke"
FROM_TAG = "v1.0"
TO_TAG = "v2.0"
BREAKING_FALLBACK = "请作者补充破坏性变更说明。"
MULTILINE_DESCRIPTION = (
    "Existing clients must send `target` instead of `name`.\n"
    "The old argument is no longer accepted."
)
DUAL_DESCRIPTION = "Legacy endpoint lookup is removed.\nFallback lookup no longer runs."
SENTINEL_CONTENT = "已有草稿内容必须保持不变。\n"
GIT_ENVIRONMENT_KEYS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def run_command(
    arguments: list[str],
    *,
    cwd: Path = ROOT,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def git(repo: Path, *arguments: str, environment: dict[str, str]) -> str:
    result = run_command(["git", *arguments], cwd=repo, environment=environment)
    if result.returncode:
        raise RuntimeError(
            f"Git command failed: {arguments!r}; "
            f"stdout={result.stdout!r}; stderr={result.stderr!r}"
        )
    return result.stdout.strip()


def commit_file(
    repo: Path,
    filename: str,
    contents: str,
    subject: str,
    *,
    body: str = "",
    environment: dict[str, str],
) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(contents, encoding="utf-8")
    git(repo, "add", "--", filename, environment=environment)
    arguments = ["commit", "--quiet", "-m", subject]
    if body:
        arguments.extend(("-m", body))
    git(repo, *arguments, environment=environment)
    return git(repo, "rev-parse", "HEAD", environment=environment)


def create_repository(repo: Path, environment: dict[str, str]) -> dict[str, str]:
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main", environment=environment)
    for key, value in {
        "user.name": "Breaking Change Smoke",
        "user.email": "breaking-change-smoke@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        git(repo, "config", key, value, environment=environment)

    commit_file(
        repo,
        "README.md",
        "Breaking change smoke fixture.\n",
        "chore: 初始化 smoke fixture",
        environment=environment,
    )
    git(repo, "tag", FROM_TAG, environment=environment)
    hashes = {
        "normal": commit_file(
            repo,
            "src/normal.py",
            "def preserve_output():\n    return True\n",
            "fix: 保留既有输出行为",
            environment=environment,
        ),
        "bang": commit_file(
            repo,
            "src/bang.py",
            "def new_api():\n    return None\n",
            "feat!: 替换公开 API",
            environment=environment,
        ),
        "multiline": commit_file(
            repo,
            "src/multiline.py",
            "def send(target):\n    return target\n",
            "feat: 要求显式 target",
            body=(
                "The caller must now identify the target.\n\n"
                "BREAKING CHANGE: Existing clients must send `target` instead of `name`.\n"
                "The old argument is no longer accepted.\n\n"
                "Reviewed-by: smoke fixture"
            ),
            environment=environment,
        ),
        "dual": commit_file(
            repo,
            "src/dual.py",
            "def resolve_endpoint():\n    return None\n",
            "feat!: 移除旧 endpoint 查找",
            body=(
                "BREAKING CHANGE: Legacy endpoint lookup is removed.\n"
                "Fallback lookup no longer runs."
            ),
            environment=environment,
        ),
        "docs": commit_file(
            repo,
            "docs/guide.md",
            "# Fixture guide\n\nThis is excluded by the src path filter.\n",
            "docs: 说明 fixture",
            environment=environment,
        ),
    }
    git(repo, "tag", TO_TAG, environment=environment)
    hashes["range_excluded"] = commit_file(
        repo,
        "src/outside.py",
        "def outside_range():\n    return False\n",
        "feat: 添加 tag 范围外的变更",
        environment=environment,
    )
    return hashes


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for key in GIT_ENVIRONMENT_KEYS:
        environment.pop(key, None)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    environment["GIT_TERMINAL_PROMPT"] = "0"
    return environment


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
    if not CLI.is_file():
        raise RuntimeError(f"Installed Release Notes CLI not found: {CLI}")
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    with server_log.open("w", encoding="utf-8") as output:
        server = subprocess.Popen(
            [
                str(CLI),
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
            raise RuntimeError(f"Web server exited early; see {server_log}.")
        try:
            with urlopen(f"{base_url}/commit-range-draft", timeout=1):
                return server, base_url
        except OSError:
            time.sleep(0.05)
    stop_server(server)
    raise RuntimeError(f"Web server did not start; see {server_log}.")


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
            f"Cannot start Chromium ({browser_source}); this smoke test will not install browsers.\n{error}"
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
        raise AssertionError(f"Reading commit range failed: HTTP {response.status}.")
    request = response.request.post_data_json
    if (
        request.get("from_ref") != FROM_TAG
        or request.get("to_ref") != TO_TAG
        or request.get("path", "") != path
    ):
        raise AssertionError("Range refs or path filter were not sent with the load request.")
    loaded = response.json()
    entries = loaded.get("entries", [])
    actual_hashes = {entry.get("hash") for entry in entries}
    if actual_hashes != hashes:
        raise AssertionError(
            f"Unexpected loaded hashes: expected {sorted(hashes)}, got {sorted(actual_hashes)}."
        )
    expect(page.locator("#entry-list article.entry")).to_have_count(len(hashes))
    return loaded


def assert_entry_metadata(entries: dict[str, dict], hashes: dict[str, str]) -> None:
    expected = {
        "normal": (False, ""),
        "bang": (True, ""),
        "multiline": (True, MULTILINE_DESCRIPTION),
        "dual": (True, DUAL_DESCRIPTION),
    }
    for name, (breaking_change, description) in expected.items():
        entry = entries[hashes[name]]
        if entry.get("breaking_change") is not breaking_change:
            raise AssertionError(f"Incorrect breaking marker for {name}: {entry!r}")
        if entry.get("breaking_description") != description:
            raise AssertionError(f"Incorrect breaking description for {name}: {entry!r}")
        if len(entry.get("hash", "")) != 40:
            raise AssertionError(f"Expected a full commit hash for {name}: {entry!r}")


def run_browser(
    repo: Path,
    hashes: dict[str, str],
    base_url: str,
    artifacts: Path,
) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError("Playwright Python package is required for this smoke test.") from error

    page_errors: list[str] = []
    console_errors: list[str] = []
    failed_requests: list[str] = []
    http_errors: list[str] = []
    browser = None
    context = None
    with sync_playwright() as playwright:
        try:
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
            page.goto(f"{base_url}/commit-range-draft", wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-ref").fill(FROM_TAG)
            page.locator("#to-ref").fill(TO_TAG)
            page.locator("#title").fill("Breaking Change Notes Smoke v2.0")
            page.locator("#path-filter").fill("")

            full_range = load_scope(
                page,
                expect,
                {hashes["normal"], hashes["bang"], hashes["multiline"], hashes["dual"], hashes["docs"]},
                "",
            )
            all_entries = {entry["hash"]: entry for entry in full_range["entries"]}
            if hashes["range_excluded"] in all_entries:
                raise AssertionError("A commit after the target tag entered the selected range.")
            assert_entry_metadata(all_entries, hashes)
            if all_entries[hashes["docs"]].get("subject") != "docs: 说明 fixture":
                raise AssertionError("The in-range documentation commit was not loaded.")
            logging.info("Verified full tag range, commit hashes, and breaking metadata.")

            page.locator("#path-filter").fill("src")
            source_range = load_scope(
                page,
                expect,
                {hashes["normal"], hashes["bang"], hashes["multiline"], hashes["dual"]},
                "src",
            )
            entries = {entry["hash"]: entry for entry in source_range["entries"]}
            assert_entry_metadata(entries, hashes)
            if hashes["docs"] in entries or hashes["range_excluded"] in entries:
                raise AssertionError("Path or tag-range excluded commits appeared in src results.")
            logging.info("Verified src path filter excludes docs and range boundary commits.")

            with page.expect_response(
                lambda response: response.url.endswith("/api/commit-range-draft/preview")
            ) as preview_event:
                page.locator("#preview").click()
            preview_response = preview_event.value
            if not preview_response.ok:
                raise AssertionError(f"Generating Markdown failed: HTTP {preview_response.status}.")
            preview_request = preview_response.request.post_data_json
            if preview_request.get("path", "") != "src":
                raise AssertionError("The Markdown preview did not use the src path filter.")
            markdown = preview_response.json().get("markdown")
            if not isinstance(markdown, str) or not markdown:
                raise AssertionError("The preview response did not contain Markdown.")
            expect(page.locator("#markdown-output")).to_have_value(markdown)

            expected_text = (
                "## 破坏性变更",
                BREAKING_FALLBACK,
                MULTILINE_DESCRIPTION.splitlines()[0],
                MULTILINE_DESCRIPTION.splitlines()[1],
                DUAL_DESCRIPTION.splitlines()[0],
                DUAL_DESCRIPTION.splitlines()[1],
            )
            for text in expected_text:
                if text not in markdown:
                    raise AssertionError(f"Markdown preview is missing expected text: {text!r}")
            preview = page.locator("#markdown-preview")
            expect(preview.get_by_role("heading", name="破坏性变更")).to_be_visible()
            for text in expected_text[1:]:
                expect(preview).to_contain_text(text.replace("`", ""))
            for name in ("normal", "bang", "multiline", "dual"):
                full_hash = hashes[name]
                if full_hash not in markdown:
                    raise AssertionError(f"Markdown preview is missing full hash {full_hash}.")
            for excluded_name in ("docs", "range_excluded"):
                if hashes[excluded_name] in markdown:
                    raise AssertionError(f"Excluded {excluded_name} hash appeared in Markdown.")
            for excluded_subject in (
                "docs: 说明 fixture",
                "feat: 添加 tag 范围外的变更",
            ):
                if excluded_subject in markdown:
                    raise AssertionError(f"Excluded subject appeared in Markdown: {excluded_subject}")
            (artifacts / "preview.md").write_bytes(markdown.encode("utf-8"))
            logging.info("Verified Markdown contains all breaking notes and exact fallback text.")

            page.screenshot(path=artifacts / "breaking-change-notes.png", full_page=True)
            with page.expect_download() as download_event:
                page.locator("#download").click()
            downloaded_file = artifacts / "exported.md"
            download_event.value.save_as(downloaded_file)
            expected_bytes = page.locator("#markdown-output").input_value().encode("utf-8")
            if downloaded_file.read_bytes() != expected_bytes:
                raise AssertionError("Downloaded Markdown differs byte-for-byte from the editor.")
            if (artifacts / "preview.md").read_bytes() != downloaded_file.read_bytes():
                raise AssertionError("Saved preview and downloaded Markdown differ byte-for-byte.")
            logging.info("Verified screenshot and byte-identical browser Markdown download.")

            if page_errors or console_errors or failed_requests or http_errors:
                raise AssertionError(
                    f"pageerror={page_errors}; console.error={console_errors}; "
                    f"failed requests={failed_requests}; HTTP errors={http_errors}"
                )
        finally:
            if context is not None:
                context.close()
            if browser is not None:
                browser.close()


def verify_cli_draft(
    repo: Path,
    environment: dict[str, str],
    hashes: dict[str, str],
) -> None:
    output_path = ARTIFACTS / "cli-draft.md"
    output_path.unlink(missing_ok=True)
    result = run_command(
        [
            str(CLI),
            "draft-range",
            FROM_TAG,
            TO_TAG,
            "--repo",
            str(repo),
            "--title",
            "Breaking Change Notes CLI Smoke v2.0",
            "--hide",
            hashes["docs"],
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
        environment=environment,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"CLI draft generation failed ({result.returncode}); "
            f"stdout={result.stdout!r}; stderr={result.stderr!r}"
        )
    if not output_path.is_file():
        raise AssertionError("CLI draft generation did not create its output file.")

    markdown = output_path.read_text(encoding="utf-8")
    breaking_heading = "## 破坏性变更"
    category_heading = "## 新增功能"
    if breaking_heading not in markdown or category_heading not in markdown:
        raise AssertionError("CLI draft is missing the breaking or feature section.")
    if markdown.index(breaking_heading) >= markdown.index(category_heading):
        raise AssertionError("CLI draft did not place breaking changes before categories.")

    breaking_end = markdown.find("\n## ", markdown.index(breaking_heading) + len(breaking_heading))
    breaking_section = markdown[markdown.index(breaking_heading) : breaking_end]
    breaking_subjects = {
        "bang": "feat!: 替换公开 API",
        "multiline": "feat: 要求显式 target",
        "dual": "feat!: 移除旧 endpoint 查找",
    }
    for name, subject in breaking_subjects.items():
        full_hash = hashes[name]
        if markdown.count(full_hash) < 1:
            raise AssertionError(f"CLI draft is missing full hash {full_hash}.")
        if breaking_section.count(full_hash) != 1 or breaking_section.count(subject) != 1:
            raise AssertionError(
                f"CLI breaking section should list {name} exactly once: {breaking_section!r}"
            )

    for description in (BREAKING_FALLBACK, *MULTILINE_DESCRIPTION.splitlines(), *DUAL_DESCRIPTION.splitlines()):
        if breaking_section.count(description) != 1:
            raise AssertionError(
                f"CLI breaking section should contain this description exactly once: {description!r}"
            )
    for previous, following in (
        (MULTILINE_DESCRIPTION.splitlines()[0], MULTILINE_DESCRIPTION.splitlines()[1]),
        (DUAL_DESCRIPTION.splitlines()[0], DUAL_DESCRIPTION.splitlines()[1]),
    ):
        if breaking_section.index(previous) >= breaking_section.index(following):
            raise AssertionError(f"CLI draft reordered multiline description: {previous!r}")

    excluded = {
        "docs": "docs: 说明 fixture",
        "range_excluded": "feat: 添加 tag 范围外的变更",
    }
    for name, subject in excluded.items():
        if hashes[name] in markdown or subject in markdown:
            raise AssertionError(f"CLI draft unexpectedly contains excluded {name} commit.")
    logging.info("Verified CLI draft export, ordering, breaking notes, hashes, and exclusions: %s", output_path)


def verify_existing_draft_refusal(
    repo: Path,
    environment: dict[str, str],
    sentinel_path: Path,
) -> None:
    sentinel_path.write_text(SENTINEL_CONTENT, encoding="utf-8")
    original_bytes = sentinel_path.read_bytes()
    result = run_command(
        [
            str(CLI),
            "draft-range",
            FROM_TAG,
            TO_TAG,
            "--repo",
            str(repo),
            "--output",
            str(sentinel_path),
        ],
        cwd=ROOT,
        environment=environment,
    )
    if result.returncode != 2:
        raise AssertionError(
            f"CLI should refuse to overwrite an existing draft (got {result.returncode}); "
            f"stdout={result.stdout!r}; stderr={result.stderr!r}"
        )
    if "草稿文件已存在，未覆盖" not in result.stderr:
        raise AssertionError(f"CLI refusal message was unexpected: {result.stderr!r}")
    if sentinel_path.read_bytes() != original_bytes:
        raise AssertionError("The existing draft changed after CLI output refusal.")
    logging.info("Verified installed CLI refuses --output overwrite and preserves existing bytes.")


def configure_logging() -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(ARTIFACTS / "run.log", mode="w", encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


def main() -> int:
    configure_logging()
    environment = cli_environment()
    server = None
    try:
        with tempfile.TemporaryDirectory(prefix="breaking-change-notes-smoke-") as temporary:
            repo = Path(temporary) / "repository"
            hashes = create_repository(repo, environment)
            logging.info("Created temporary Git fixture with %d tagged-range commits.", 5)
            verify_cli_draft(repo, environment, hashes)
            verify_existing_draft_refusal(
                repo,
                environment,
                ARTIFACTS / "existing-draft-sentinel.md",
            )
            server, base_url = start_server(repo, environment, ARTIFACTS / "server.log")
            run_browser(repo, hashes, base_url, ARTIFACTS)
        logging.info("Breaking change notes smoke test passed; artifacts: %s", ARTIFACTS)
        return 0
    except Exception:
        logging.exception("Breaking change notes smoke test failed.")
        return 1
    finally:
        if server is not None:
            stop_server(server)


if __name__ == "__main__":
    raise SystemExit(main())
