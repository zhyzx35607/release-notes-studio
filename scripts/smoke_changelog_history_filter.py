"""Verify CHANGELOG history version and section filters in Chromium."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = """# CHANGELOG

## [1.1.0] - 2025-02-01

### 新增功能
- 最新版本功能

### 修复
- 最新版本修复

## [1.0.0] - 2025-01-01

### 新增功能
- 稳定版本功能

### 修复
- 稳定版本修复

### 维护
- 仅旧版本维护内容
"""


def run_git(repository: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
    )


def create_repository(repository: Path) -> None:
    repository.mkdir()
    run_git(repository, "init", "--quiet", "--initial-branch=main")
    run_git(repository, "config", "user.name", "CHANGELOG history filter smoke")
    run_git(repository, "config", "user.email", "changelog-filter@example.invalid")
    (repository / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    run_git(repository, "add", "CHANGELOG.md")
    run_git(repository, "commit", "--quiet", "-m", "Add sample changelog")


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def start_server(repository: Path) -> tuple[subprocess.Popen[bytes], str]:
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "release_notes_studio",
            "web",
            "--repo",
            str(repository),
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
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("CHANGELOG history filter web server exited during startup.")
        try:
            with urlopen(base_url, timeout=1):
                return server, base_url
        except OSError:
            time.sleep(0.05)
    server.terminate()
    server.wait(timeout=5)
    raise RuntimeError("CHANGELOG history filter web server did not start in time.")


def main() -> int:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ModuleNotFoundError as error:
        raise RuntimeError("Playwright is required; install it with `python -m pip install playwright`.") from error

    with tempfile.TemporaryDirectory(prefix="changelog-history-filter-") as temporary:
        repository = Path(temporary) / "repository"
        create_repository(repository)
        server, base_url = start_server(repository)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f"{base_url}/upgrade", wait_until="networkidle")
                    entries = page.locator("#changelog-history .history-entry")
                    expect(entries).to_have_count(2)
                    summaries = page.locator("#changelog-history summary").all_text_contents()
                    if summaries != ["1.1.0 · 2025-02-01", "1.0.0 · 2025-01-01"]:
                        raise AssertionError(f"Unexpected unfiltered release order: {summaries!r}")

                    page.locator("#changelog-version-filter").select_option("1.0.0")
                    expect(entries).to_have_count(1)
                    expect(page.locator("#changelog-history summary")).to_have_text("1.0.0 · 2025-01-01")

                    page.locator("#changelog-filter-reset").click()
                    page.locator("#changelog-section-filter").select_option("新增功能")
                    expect(entries).to_have_count(2)
                    for entry in entries.all():
                        expect(entry.locator("pre")).to_contain_text("功能")
                        expect(entry.locator("pre")).not_to_contain_text("修复")

                    page.locator("#changelog-version-filter").select_option("1.0.0")
                    expect(entries).to_have_count(1)
                    expect(entries.locator("pre")).to_contain_text("稳定版本功能")
                    expect(entries.locator("pre")).not_to_contain_text("稳定版本修复")

                    page.locator("#changelog-section-filter").select_option("维护")
                    expect(entries).to_have_count(1)
                    expect(entries.locator("pre")).to_contain_text("仅旧版本维护内容")
                    page.locator("#changelog-version-filter").select_option("1.1.0")
                    expect(entries).to_have_count(0)
                    expect(page.locator("#changelog-history")).to_contain_text(
                        "没有符合当前筛选条件的 CHANGELOG 记录。"
                    )

                    page.locator("#changelog-filter-reset").click()
                    expect(entries).to_have_count(2)
                    restored_summaries = page.locator("#changelog-history summary").all_text_contents()
                    if restored_summaries != summaries:
                        raise AssertionError(f"Reset did not restore release history: {restored_summaries!r}")
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=5)
    print("CHANGELOG history filters passed: defaults, version, section, combined, no-match, and reset.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
