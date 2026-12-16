"""Run Chromium acceptance against a disposable tagged Git repository."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
FEATURE = "feat: 新增批量导出"
FIX = "fix: 修复导出文件名"
REFACTOR = "refactor: 拆分 renderer 模块"
FEATURE_MIGRATION = "升级后打开批量导出设置并选择 UTF-8 编码。"
FIX_MIGRATIONS = "升级前备份 export.toml。\n将 file_name 配置项改为 export_name 并重新启动。"
TITLE = "中文验收项目 v2.0 发布说明"


def command(arguments: list[str], *, cwd: Path = ROOT) -> str:
    return subprocess.run(
        arguments,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()


def create_repository(repo: Path) -> list[dict[str, str]]:
    repo.mkdir()
    command(["git", "init", "--quiet", "--initial-branch=main"], cwd=repo)
    for key, value in {
        "user.name": "浏览器验收",
        "user.email": "browser-acceptance@example.invalid",
        "commit.gpgsign": "false",
        "tag.gpgsign": "false",
        "core.hooksPath": "/dev/null",
    }.items():
        command(["git", "config", key, value], cwd=repo)

    commits = [
        ("README.md", "中文浏览器验收项目。\n", "chore: 初始化验收项目"),
        ("src/export.py", "def export_items():\n    return []\n", FEATURE),
        ("src/names.py", "EXPORT_NAME = 'release.csv'\n", FIX),
        ("src/renderer.py", "def render_notes():\n    return ''\n", REFACTOR),
    ]
    fixture = []
    for index, (filename, content, subject) in enumerate(commits):
        destination = repo / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        command(["git", "add", "--", filename], cwd=repo)
        command(["git", "commit", "--quiet", "-m", subject], cwd=repo)
        fixture.append({"subject": subject, "hash": command(["git", "rev-parse", "HEAD"], cwd=repo)})
        if index == 0:
            command(["git", "tag", "v1.0"], cwd=repo)
    command(["git", "tag", "v2.0"], cwd=repo)
    command(["git", "remote", "add", "origin", "https://github.com/example/browser-acceptance.git"], cwd=repo)
    return fixture


def available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for_server(server: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("The acceptance server exited before becoming ready.")
        try:
            with urlopen(base_url, timeout=1):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("The acceptance server did not become ready.")


def run_browser(record: dict, repo: Path, temporary: Path, base_url: str) -> None:
    checks = record["checks"]

    def check(name: str, passed: bool, detail: object = None) -> None:
        checks.append({"name": name, "passed": passed, "detail": detail})
        if not passed:
            raise AssertionError(name)

    with sync_playwright() as playwright:
        executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
        launch_options = {"executable_path": executable} if executable else {"channel": "chromium-headless-shell"}
        browser = playwright.chromium.launch(**launch_options, headless=True)
        record["browser"] = {
            "engine": "Chromium",
            "version": browser.version,
            "executable": Path(executable).name if executable else "chrome-headless-shell",
            "headless": True,
        }
        context = browser.new_context(viewport={"width": 1600, "height": 1050}, locale="zh-CN", accept_downloads=True)
        page = context.new_page()
        page.set_default_timeout(20_000)
        page.on("pageerror", lambda error: record["page_errors"].append(str(error)))
        page.on("console", lambda message: record["console_errors"].append(message.text) if message.type == "error" else None)
        page.on("requestfailed", lambda request: record["failed_requests"].append({"url": request.url, "failure": request.failure}))
        page.on("response", lambda response: record["http_errors"].append({"url": response.url, "status": response.status}) if response.status >= 400 else None)
        try:
            page.goto(base_url, wait_until="networkidle")
            expect(page.locator("#repo")).to_have_value(str(repo))
            page.locator("#from-tag").fill("v1.0")
            page.locator("#to-tag").fill("v2.0")
            page.locator("#generate").click()
            expect(page.locator("#confirm-selection")).to_be_enabled()
            candidates = page.locator("#candidate-list input[type=checkbox]")
            check("Three tagged-range candidates are selected", candidates.count() == 3 and all(candidates.nth(index).is_checked() for index in range(3)))
            page.locator("#confirm-selection").click()
            expect(page.locator("#workspace")).to_be_visible()
            expect(page.locator("#release-draft-generate")).to_be_enabled()
            expect(page.locator("#commit-list article.commit")).to_have_count(3)

            inclusion = {subject: page.get_by_label(f"纳入用户版：{subject}", exact=True) for subject in (FEATURE, FIX, REFACTOR)}
            for checkbox in inclusion.values():
                checkbox.uncheck()
            page.get_by_label(f"标记为破坏性变更：{FIX}", exact=True).check()
            page.get_by_label(f"编辑迁移步骤：{FIX}", exact=True).fill(FIX_MIGRATIONS)
            page.get_by_label(f"编辑迁移步骤：{FEATURE}", exact=True).fill(FEATURE_MIGRATION)
            check("Ordinary refactor can be excluded from the user edition", not inclusion[REFACTOR].is_checked() and inclusion[REFACTOR].is_enabled())
            check("Breaking changes force user inclusion", inclusion[FIX].is_checked() and inclusion[FIX].is_disabled())
            check("Migration-only changes force user inclusion", inclusion[FEATURE].is_checked() and inclusion[FEATURE].is_disabled() and not page.get_by_label(f"标记为破坏性变更：{FEATURE}", exact=True).is_checked())
            record["edited_commit_controls"] = [
                {
                    "subject": subject,
                    "user_included": inclusion[subject].is_checked(),
                    "user_inclusion_disabled": inclusion[subject].is_disabled(),
                    "breaking_change": page.get_by_label(f"标记为破坏性变更：{subject}", exact=True).is_checked(),
                    "migration_steps": page.get_by_label(f"编辑迁移步骤：{subject}", exact=True).input_value(),
                }
                for subject in (FEATURE, FIX, REFACTOR)
            ]
            page.locator("#title").fill(TITLE)
            page.locator("#release-date").fill("2026-12-16")
            page.locator("#summary").fill("提供批量导出并修复文件名，请按迁移说明更新配置。")

            with page.expect_response(lambda response: response.url.endswith("/api/preview") and response.request.post_data_json.get("release_draft") is True) as preview_event:
                page.locator("#release-draft-generate").click()
            response = preview_event.value
            record["preview_http_status"] = response.status
            preview = response.json()
            record["submitted_commits"] = response.request.post_data_json["commits"]
            expect(page.locator("#release-draft-status")).to_contain_text("已生成")
            record["generation_status"] = page.locator("#release-draft-status").inner_text()
            check("Both editions are generated through the browser", response.ok and set(preview["markdowns"]) == {"user", "developer"})

            markdowns = {}
            for audience in ("user", "developer"):
                page.locator(f"#release-draft-audience-{audience}").click()
                expect(page.locator(f"#release-draft-audience-{audience}")).to_have_attribute("aria-pressed", "true")
                markdown = page.locator("#release-draft-markdown").input_value()
                markdowns[audience] = markdown
                required = [TITLE, "新增批量导出", "修复导出文件名", "破坏性变更与迁移步骤", FEATURE_MIGRATION, *FIX_MIGRATIONS.splitlines()]
                check(f"{audience} edition preserves feature, fix, breaking section and both kinds of migration steps", all(text in markdown for text in required))
                check(f"{audience} edition has the expected refactor visibility", ("拆分 renderer 模块" in markdown) == (audience == "developer"))
                breaking_section = markdown.split("### 破坏性变更", 1)[1].split("### 迁移步骤", 1)[0]
                check(f"{audience} edition keeps the migration-only feature out of the breaking-change list", "新增批量导出" not in breaking_section)
                check(f"{audience} browser Markdown matches the server response", markdown == preview["markdowns"][audience])

                page.locator("#release-draft-markdown").evaluate("element => { element.style.height = 'auto'; element.style.height = `${element.scrollHeight + 4}px`; }")
                screenshot = OUTPUT / f"{audience}-edition.png"
                page.locator(".release-draft-export").screenshot(path=str(screenshot))
                record["screenshots"].append({"path": str(screenshot.relative_to(ROOT)), "sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest()})
                with page.expect_download() as download_event:
                    page.locator("#release-draft-download").click()
                download = download_event.value
                destination = temporary / download.suggested_filename
                download.save_as(destination)
                check(f"{audience} download contains the selected edition", destination.read_text(encoding="utf-8") == markdown, download.suggested_filename)

            record["markdowns"] = markdowns
            page.locator("#release-draft-audience-user").click()
            page.locator("#release-draft-save").click()
            expect(page.locator("#release-draft-save-status")).to_contain_text("已保存")
            page.reload(wait_until="networkidle")
            page.locator("#from-tag").fill("v1.0")
            page.locator("#to-tag").fill("v2.0")
            expect(page.locator("#release-draft-open")).to_be_enabled()
            page.locator("#release-draft-open").click()
            expect(page.locator("#release-draft-status")).to_contain_text("已打开")
            for audience in ("user", "developer"):
                page.locator(f"#release-draft-audience-{audience}").click()
                check(f"Saved {audience} edition survives a fresh page load", page.locator("#release-draft-markdown").input_value() == markdowns[audience])
            reopened_controls = {}
            for subject in (FEATURE, FIX, REFACTOR):
                reopened_controls[subject] = {
                    "user_included": page.get_by_label(f"纳入用户版：{subject}", exact=True).is_checked(),
                    "user_inclusion_disabled": page.get_by_label(f"纳入用户版：{subject}", exact=True).is_disabled(),
                    "breaking_change": page.get_by_label(f"标记为破坏性变更：{subject}", exact=True).is_checked(),
                    "migration_steps": page.get_by_label(f"编辑迁移步骤：{subject}", exact=True).input_value(),
                }
            check(
                "Freshly reopened controls preserve forced inclusion and the user exclusion",
                reopened_controls == {
                    FEATURE: {
                        "user_included": True,
                        "user_inclusion_disabled": True,
                        "breaking_change": False,
                        "migration_steps": FEATURE_MIGRATION,
                    },
                    FIX: {
                        "user_included": True,
                        "user_inclusion_disabled": True,
                        "breaking_change": True,
                        "migration_steps": FIX_MIGRATIONS,
                    },
                    REFACTOR: {
                        "user_included": False,
                        "user_inclusion_disabled": False,
                        "breaking_change": False,
                        "migration_steps": "",
                    },
                },
                reopened_controls,
            )
            reopened_commits = page.evaluate("state.commits.map(({hash, short_hash, subject, files}) => ({hash, short_hash, subject, files}))")
            expected_commits = [
                {"hash": commit["hash"], "short_hash": commit["hash"][:7], "subject": subject, "files": [filename]}
                for commit, subject, filename in zip(
                    record["fixture"]["commits"][1:],
                    (FEATURE, FIX, REFACTOR),
                    ("src/export.py", "src/names.py", "src/renderer.py"),
                    strict=True,
                )
            ]
            check("Freshly reopened commit hashes and changed files match the tagged Git history", reopened_commits == expected_commits, reopened_commits)
            visible_rows = page.locator("#commit-list article.commit")
            row_hashes = [visible_rows.nth(index).locator(".hash").inner_text() for index in range(visible_rows.count())]
            expected_row_hashes = [commit["short_hash"] for commit in expected_commits]
            check(
                "Freshly reopened commit rows display the matching short hashes",
                row_hashes == expected_row_hashes,
                row_hashes,
            )
            record["reopened_commit_controls"] = reopened_controls
            record["reopened_commits"] = reopened_commits
            record["reopened_row_hashes"] = row_hashes
            page.locator("#commit-list").evaluate("element => { element.style.maxHeight = 'none'; element.style.overflow = 'visible'; }")
            page.locator(".commits-panel").screenshot(path=str(OUTPUT / "reopened-review-controls.png"))
            screenshot = OUTPUT / "reopened-review-controls.png"
            record["screenshots"].append({"path": str(screenshot.relative_to(ROOT)), "sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest()})
            check("Browser reports no JavaScript errors", not record["page_errors"], record["page_errors"])
            check("Browser reports no failed requests", not record["failed_requests"], record["failed_requests"])
            check("Browser reports no HTTP errors", not record["http_errors"], record["http_errors"])
            check("Browser reports no HTTP 5xx responses", not any(error["status"] >= 500 for error in record["http_errors"]))
            check("Browser reports no console errors", not record["console_errors"], record["console_errors"])
        finally:
            context.close()
            browser.close()


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    record = {
        "command": "python artifacts/audience-editions/browser_acceptance.py",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "source_commit": command(["git", "rev-parse", "HEAD"]),
        "tested_source_sha256": {
            filename: hashlib.sha256((ROOT / filename).read_bytes()).hexdigest()
            for filename in ("release_notes_studio/web.py", "release_notes_studio/core.py", "release_notes_studio/release_draft/core.py", "release_notes_studio/static/index.html")
        },
        "checks": [],
        "page_errors": [],
        "console_errors": [],
        "failed_requests": [],
        "http_errors": [],
        "screenshots": [],
        "capture_note": "The Markdown textarea was resized to its scroll height before each native browser screenshot.",
        "result": "failed",
    }
    server = None
    temporary_path = None
    try:
        temp_root = Path(os.environ["TMPDIR"]).resolve()
        with tempfile.TemporaryDirectory(prefix="audience-editions-browser-", dir=temp_root) as temporary:
            temporary_path = Path(temporary)
            repo = temporary_path / "中文验收项目"
            record["fixture"] = {
                "type": "disposable local Git repository",
                "from_tag": "v1.0",
                "to_tag": "v2.0",
                "commits": create_repository(repo),
            }
            base_url = f"http://127.0.0.1:{available_port()}"
            server_command = [sys.executable, "-m", "release_notes_studio", "web", "--repo", str(repo), "--host", "127.0.0.1", "--port", base_url.rsplit(":", 1)[1]]
            record["server_command"] = [
                "python",
                "-m",
                "release_notes_studio",
                "web",
                "--repo",
                "<temporary Git fixture>",
                "--host",
                "127.0.0.1",
                "--port",
                "<ephemeral>",
            ]
            environment = os.environ.copy()
            environment["PYTHONPATH"] = os.pathsep.join(part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part)
            with (temporary_path / "server.log").open("w+", encoding="utf-8") as server_log:
                server = subprocess.Popen(server_command, cwd=ROOT, env=environment, stdout=server_log, stderr=subprocess.STDOUT)
                try:
                    wait_for_server(server, base_url)
                    run_browser(record, repo, temporary_path, base_url)
                    record["result"] = "passed"
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=10)
    except Exception as error:  # noqa: BLE001 - record browser failures before writing the acceptance result.
        record["error"] = f"{type(error).__name__}: {error}"
    finally:
        record["cleanup"] = {
            "server_stopped": server is None or server.poll() is not None,
            "server_exit_code": server.returncode if server is not None else None,
            "temporary_directory_removed": temporary_path is None or not temporary_path.exists(),
        }
        if not all((record["cleanup"]["server_stopped"], record["cleanup"]["temporary_directory_removed"])):
            record["result"] = "failed"
        record["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        public_record = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
        for private_path, replacement in (
            (str(ROOT), "<workspace>"),
            (os.environ["TMPDIR"], "<TMPDIR>"),
            (str(Path.home()), "<home>"),
        ):
            public_record = public_record.replace(private_path, replacement)
        (OUTPUT / "acceptance.json").write_text(public_record, encoding="utf-8")
    print(json.dumps({"result": record["result"], "passed_checks": sum(check["passed"] for check in record["checks"]), "total_checks": len(record["checks"]), "record": str((OUTPUT / "acceptance.json").relative_to(ROOT)), "cleanup": record["cleanup"], "error": record.get("error")}, ensure_ascii=False, indent=2))
    return 0 if record["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
