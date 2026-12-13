#!/usr/bin/env python3
"""Exercise revert-pair review and Markdown export in a real browser."""

from __future__ import annotations

import argparse
import difflib
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

try:
    from playwright.sync_api import Page, expect, sync_playwright
except ImportError as error:
    raise SystemExit(
        "Playwright is required; install it with `python -m pip install playwright`."
    ) from error


ROOT = Path(__file__).resolve().parents[1]
BASELINE_REF = "v1.0"
EXACT_REF = "v1.1"
OUTSIDE_START_REF = "v1.2"
OUTSIDE_END_REF = "v1.3"
CHAIN_END_REF = "v1.4"
EXACT_TARGET_SUBJECT = "feat: add reversible feature"
EXACT_REVERT_SUBJECT = f'Revert "{EXACT_TARGET_SUBJECT}"'
NORMAL_SUBJECT = "feat: add editable item"
OUTSIDE_TARGET_SUBJECT = "feat: add out-of-range feature"
OUTSIDE_REVERT_SUBJECT = f'Revert "{OUTSIDE_TARGET_SUBJECT}"'
FOLLOWUP_SUBJECT = "feat: add follow-up item"
EDITED_NORMAL_TITLE = "Human-edited release wording"
HIDE_PAIR_LABEL = "从本次说明中排除这两条"
RESTORE_PAIR_LABEL = "恢复这两条"


def run_git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise RuntimeError("Could not create the temporary Git history.")
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> str:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", filename)
    run_git(repo, "commit", "-q", "-m", subject)
    return run_git(repo, "rev-parse", "HEAD")


def make_repository(repo: Path) -> None:
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "Revert Review Smoke")
    run_git(repo, "config", "user.email", "revert-review@example.invalid")
    commit(repo, "base.txt", "initial version\n", "chore: initialize smoke repository")
    run_git(repo, "tag", BASELINE_REF)

    exact_target_hash = commit(
        repo,
        "reversible.txt",
        "feature content\n",
        EXACT_TARGET_SUBJECT,
    )
    commit(repo, "normal.txt", "normal content\n", NORMAL_SUBJECT)
    run_git(repo, "revert", "--no-edit", exact_target_hash)
    run_git(repo, "tag", EXACT_REF)

    outside_target_hash = commit(
        repo,
        "out-of-range.txt",
        "out-of-range content\n",
        OUTSIDE_TARGET_SUBJECT,
    )
    run_git(repo, "tag", OUTSIDE_START_REF)
    run_git(repo, "revert", "--no-edit", outside_target_hash)
    outside_revert_hash = run_git(repo, "rev-parse", "HEAD")
    run_git(repo, "tag", OUTSIDE_END_REF)
    run_git(repo, "revert", "--no-edit", outside_revert_hash)
    run_git(repo, "tag", CHAIN_END_REF)


def reserve_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for_server(process: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The local web server exited before becoming ready.")
        try:
            with urlopen(f"{base_url}/commit-range-draft", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("The local web server did not become ready in time.")


def entry_card(page: Page, subject: str):
    cards = page.locator("#entry-list article.entry").all()
    matching_cards = [
        card
        for card in cards
        if subject
        in (card.locator(".entry-meta").text_content() or "").split(" · ")
    ]
    assert len(matching_cards) == 1, f"Expected one entry with subject {subject!r}."
    return matching_cards[0]


def load_range(page: Page, from_ref: str, to_ref: str, title: str) -> None:
    page.locator("#from-ref").fill(from_ref)
    page.locator("#to-ref").fill(to_ref)
    page.locator("#title").fill(title)
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/load")
        and response.status == 200
    ):
        page.locator("#load").click()
    expect(page.locator("#editor")).to_be_visible()


def redact_repo_input(page: Page) -> None:
    page.evaluate(
        "() => { document.querySelector('#repo').value = '[temporary repository]'; }"
    )


def save_screenshot(page: Page, artifacts: Path, filename: str) -> None:
    repo_input = page.locator("#repo")
    original_repo = repo_input.input_value()
    redact_repo_input(page)
    try:
        page.screenshot(path=artifacts / filename, full_page=True)
    finally:
        repo_input.fill(original_repo)


def expand_all_revert_details(page: Page) -> None:
    views = page.locator("#entry-list .revert-view")
    for index in range(views.count()):
        views.nth(index).click()


def verify_exact_pair(page: Page, artifacts: Path) -> None:
    load_range(page, BASELINE_REF, EXACT_REF, "Revert Review Smoke")
    expect(page.locator("#entry-list .entry")).to_have_count(3)

    target = entry_card(page, EXACT_TARGET_SUBJECT)
    revert = entry_card(page, EXACT_REVERT_SUBJECT)
    expect(target.locator('[data-field="hidden"]')).not_to_be_checked()
    expect(revert.locator('[data-field="hidden"]')).not_to_be_checked()

    revert.locator(".revert-view").click()
    hide_pair = revert.locator(".revert-action")
    expect(hide_pair).to_have_text(HIDE_PAIR_LABEL)
    hide_pair.click()
    expect(target.locator('[data-field="hidden"]')).to_be_checked()
    expect(revert.locator('[data-field="hidden"]')).to_be_checked()
    revert.locator(".revert-view").click()
    expect(revert.locator(".revert-action")).to_have_text(RESTORE_PAIR_LABEL)
    save_screenshot(page, artifacts, "exact-pair-hidden.png")

    revert.locator(".revert-action").click()
    expect(target.locator('[data-field="hidden"]')).not_to_be_checked()
    expect(revert.locator('[data-field="hidden"]')).not_to_be_checked()

    normal = entry_card(page, NORMAL_SUBJECT)
    normal.locator('[data-field="title"]').fill(EDITED_NORMAL_TITLE)
    normal.locator('[data-field="hidden"]').check()

    commit(
        Path(page.locator("#repo").input_value()),
        "follow-up.txt",
        "follow-up content\n",
        FOLLOWUP_SUBJECT,
    )
    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/refresh")
        and response.status == 200
    ):
        page.locator("#refresh").click()

    pending = page.locator("#new-entry-list .new-entry").filter(has_text=FOLLOWUP_SUBJECT)
    expect(pending).to_have_count(1)
    pending.locator('input[type="checkbox"]').check()
    page.locator("#add-selected").click()

    normal = entry_card(page, NORMAL_SUBJECT)
    expect(normal.locator('[data-field="title"]')).to_have_value(EDITED_NORMAL_TITLE)
    expect(normal.locator('[data-field="hidden"]')).to_be_checked()
    target = entry_card(page, EXACT_TARGET_SUBJECT)
    revert = entry_card(page, EXACT_REVERT_SUBJECT)
    expect(target.locator(".revert-badge")).to_contain_text("已被撤销")
    expect(revert.locator(".revert-badge")).to_contain_text("撤销了此提交")
    expect(target.locator('[data-field="hidden"]')).not_to_be_checked()
    expect(revert.locator('[data-field="hidden"]')).not_to_be_checked()

    with page.expect_response(
        lambda response: response.url.endswith("/api/commit-range-draft/preview")
        and response.status == 200
    ):
        page.locator("#preview").click()
    expect(page.locator("#markdown-output")).to_be_visible()
    markdown = page.locator("#markdown-output").text_content() or ""
    assert "add reversible feature" in markdown
    assert EDITED_NORMAL_TITLE not in markdown
    assert "add editable item" not in markdown
    assert "add follow-up item" in markdown
    artifacts.joinpath("exact-range-preview.md").write_text(markdown, encoding="utf-8")

    export_path = artifacts / "exact-range-export.md"
    with page.expect_download() as download_event:
        page.locator("#download").click()
    download_event.value.save_as(export_path)
    exported_markdown = export_path.read_text(encoding="utf-8")
    assert exported_markdown == markdown
    diff = difflib.unified_diff(
        markdown.splitlines(keepends=True),
        exported_markdown.splitlines(keepends=True),
        fromfile="preview.md",
        tofile="export.md",
    )
    artifacts.joinpath("exact-range-preview-export.diff").write_text(
        "".join(diff), encoding="utf-8"
    )

    revert.locator(".revert-view").click()
    expect(revert.locator(".revert-action")).to_have_text(HIDE_PAIR_LABEL)
    save_screenshot(page, artifacts, "exact-range-preview.png")


def verify_chain_review(page: Page, artifacts: Path) -> None:
    load_range(page, EXACT_REF, CHAIN_END_REF, "Chain Review Smoke")
    expect(page.locator("#entry-list .entry")).to_have_count(3)
    for card in page.locator("#entry-list .entry").all():
        expect(card.locator('[data-field="hidden"]')).not_to_be_checked()

    expand_all_revert_details(page)
    expect(page.locator("#entry-list .revert-badge.review")).to_have_count(4)
    expect(page.locator("#entry-list .revert-action")).to_have_count(0)
    save_screenshot(page, artifacts, "chain-review.png")


def verify_outside_review(page: Page, artifacts: Path) -> None:
    load_range(page, OUTSIDE_START_REF, OUTSIDE_END_REF, "Out-of-range Review Smoke")
    expect(page.locator("#entry-list .entry")).to_have_count(1)
    revert = entry_card(page, OUTSIDE_REVERT_SUBJECT)
    expect(revert.locator('[data-field="hidden"]')).not_to_be_checked()
    revert.locator(".revert-view").click()
    expect(revert.locator(".revert-badge.outside")).to_have_text("撤销目标不在本范围")
    expect(revert.locator(".revert-action")).to_have_count(0)
    save_screenshot(page, artifacts, "out-of-range-review.png")


def run_browser_flow(base_url: str, repo: Path, artifacts: Path) -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    server_errors: list[str] = []

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except Exception as error:
            raise RuntimeError(
                "A usable Chromium browser is required. Install it for Playwright before "
                "running this script; the script does not download browsers."
            ) from error
        page = browser.new_page(
            accept_downloads=True,
            viewport={"width": 1440, "height": 1000},
        )
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "response",
            lambda response: server_errors.append(str(response.status))
            if response.status >= 500
            else None,
        )

        try:
            page.goto(f"{base_url}/commit-range-draft", wait_until="domcontentloaded")
            page.locator("#repo").wait_for()
            page.locator("#repo").fill(str(repo))
            verify_exact_pair(page, artifacts)
            verify_chain_review(page, artifacts)
            verify_outside_review(page, artifacts)
        finally:
            browser.close()

    if console_errors:
        raise AssertionError(f"Browser console errors: {console_errors}")
    if page_errors:
        raise AssertionError(f"Browser page errors: {page_errors}")
    if server_errors:
        raise AssertionError(f"HTTP 5xx responses: {server_errors}")


def run_smoke(artifacts: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="revert-review-smoke-") as temporary_directory:
        workdir = Path(temporary_directory)
        repo = workdir / "repository"
        repo.mkdir()
        make_repository(repo)

        port = reserve_port()
        base_url = f"http://127.0.0.1:{port}"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            path for path in (str(ROOT), environment.get("PYTHONPATH", "")) if path
        )
        with (workdir / "server.log").open("w", encoding="utf-8") as server_log:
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
            try:
                wait_for_server(server, base_url)
                run_browser_flow(base_url, repo, artifacts)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


def prepare_artifacts(path: Path | None) -> tuple[Path, tempfile.TemporaryDirectory[str] | None]:
    if path is None:
        temporary_directory = tempfile.TemporaryDirectory(prefix="revert-review-artifacts-")
        artifacts = Path(temporary_directory.name)
        return artifacts, temporary_directory

    artifacts = path.expanduser()
    if artifacts.exists() and (not artifacts.is_dir() or any(artifacts.iterdir())):
        raise ValueError("The artifacts directory must be empty or not exist.")
    artifacts.mkdir(parents=True, exist_ok=True)
    return artifacts.resolve(), None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifacts",
        type=Path,
        help="retain screenshots and Markdown comparisons in this empty directory",
    )
    arguments = parser.parse_args()

    try:
        artifacts, temporary_artifacts = prepare_artifacts(arguments.artifacts)
        try:
            run_smoke(artifacts)
        finally:
            if temporary_artifacts is not None:
                temporary_artifacts.cleanup()
    except Exception as error:
        print(f"Revert review smoke test failed: {error}", file=sys.stderr)
        return 1

    if arguments.artifacts:
        print(
            "Revert review smoke test passed: pair hide/restore, refresh preservation, "
            "preview/export, chain review, and out-of-range review. Artifacts retained."
        )
    else:
        print(
            "Revert review smoke test passed: pair hide/restore, refresh preservation, "
            "preview/export, chain review, and out-of-range review."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
