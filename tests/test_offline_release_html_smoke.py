"""离线 HTML 验收脚本失败诊断的高信号回归测试。"""

from __future__ import annotations

import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from scripts import smoke_offline_release_html


class OfflineReleaseHtmlSmokeTest(unittest.TestCase):
    def test_run_browser_preserves_validation_error_when_context_cleanup_fails(self) -> None:
        class FakePage:
            def __init__(self) -> None:
                self.locator_values: list[str] = []

            def set_default_timeout(self, timeout: int) -> None:
                del timeout

            def on(self, event: str, callback) -> None:
                del event, callback

            def goto(self, url: str, *, wait_until: str):
                del url, wait_until
                return None

            def wait_for_function(self, expression: str) -> None:
                del expression

            def title(self) -> str:
                return "错误标题"

            def locator(self, selector: str):
                del selector
                return self

            def all_text_contents(self) -> list[str]:
                return []

            def evaluate_all(self, expression: str) -> list[dict[str, int]]:
                del expression
                return []

        class FakeContext:
            def __init__(self) -> None:
                self.closed = False

            def set_offline(self, offline: bool) -> None:
                del offline

            def new_page(self) -> FakePage:
                return FakePage()

            def close(self) -> None:
                self.closed = True
                raise RuntimeError("模拟 context.close 失败")

        class FakeBrowser:
            def __init__(self) -> None:
                self.context = FakeContext()
                self.closed = False

            def new_context(self, **kwargs) -> FakeContext:
                del kwargs
                return self.context

            def close(self) -> None:
                self.closed = True

        class FakeChromium:
            executable_path = "/unused"

            def __init__(self, browser: FakeBrowser) -> None:
                self.browser = browser

            def launch(self, **kwargs) -> FakeBrowser:
                del kwargs
                return self.browser

        class FakePlaywright:
            def __init__(self, browser: FakeBrowser) -> None:
                self.chromium = FakeChromium(browser)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback) -> bool:
                del exc_type, exc_value, traceback
                return False

        browser = FakeBrowser()
        fake_playwright_module = SimpleNamespace(
            sync_playwright=lambda: FakePlaywright(browser)
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            preview = root / "preview.html"
            preview.write_text("<html>", encoding="utf-8")
            evidence = root / "evidence"
            evidence.mkdir()
            with (
                patch.dict(
                    sys.modules,
                    {"playwright.sync_api": fake_playwright_module},
                ),
                patch.object(
                    smoke_offline_release_html,
                    "resolve_chromium_executable",
                    return_value=Path("/unused"),
                ),
                self.assertRaisesRegex(AssertionError, "标题不符"),
            ):
                smoke_offline_release_html.run_browser(preview, evidence)

        self.assertTrue(browser.context.closed)
        self.assertTrue(browser.closed)

    def test_run_browser_reports_all_cleanup_failures_without_replacing_validation_error(
        self,
    ) -> None:
        class FakePage:
            def set_default_timeout(self, timeout: int) -> None:
                del timeout

            def on(self, event: str, callback) -> None:
                del event, callback

            def goto(self, url: str, *, wait_until: str):
                del url, wait_until
                raise RuntimeError("模拟页面验收失败")

        class FakeContext:
            def __init__(self) -> None:
                self.closed = False

            def set_offline(self, offline: bool) -> None:
                del offline

            def new_page(self) -> FakePage:
                return FakePage()

            def close(self) -> None:
                self.closed = True
                raise RuntimeError("模拟 context.close 失败")

        class FakeBrowser:
            def __init__(self) -> None:
                self.context = FakeContext()
                self.closed = False

            def new_context(self, **kwargs) -> FakeContext:
                del kwargs
                return self.context

            def close(self) -> None:
                self.closed = True
                raise RuntimeError("模拟 browser.close 失败")

        class FakeChromium:
            executable_path = "/unused"

            def __init__(self, browser: FakeBrowser) -> None:
                self.browser = browser

            def launch(self, **kwargs) -> FakeBrowser:
                del kwargs
                return self.browser

        class FakePlaywright:
            def __init__(self, browser: FakeBrowser) -> None:
                self.chromium = FakeChromium(browser)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback) -> bool:
                del exc_type, exc_value, traceback
                return False

        browser = FakeBrowser()
        fake_playwright_module = SimpleNamespace(
            sync_playwright=lambda: FakePlaywright(browser)
        )
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            preview = root / "preview.html"
            preview.write_text("<html>", encoding="utf-8")
            evidence = root / "evidence"
            evidence.mkdir()
            with (
                patch.dict(
                    sys.modules,
                    {"playwright.sync_api": fake_playwright_module},
                ),
                patch.object(
                    smoke_offline_release_html,
                    "resolve_chromium_executable",
                    return_value=Path("/unused"),
                ),
                redirect_stderr(stderr),
                self.assertRaisesRegex(RuntimeError, "模拟页面验收失败"),
            ):
                smoke_offline_release_html.run_browser(preview, evidence)

        self.assertTrue(browser.context.closed)
        self.assertTrue(browser.closed)
        self.assertIn("模拟 context.close 失败", stderr.getvalue())
        self.assertIn("模拟 browser.close 失败", stderr.getvalue())

    def test_run_browser_raises_cleanup_failure_after_successful_validation(self) -> None:
        class FakePage:
            def set_default_timeout(self, timeout: int) -> None:
                del timeout

            def on(self, event: str, callback) -> None:
                del event, callback

            def goto(self, url: str, *, wait_until: str):
                del url, wait_until
                return None

            def wait_for_function(self, expression: str) -> None:
                del expression

            def title(self) -> str:
                return smoke_offline_release_html.TITLE

            def locator(self, selector: str):
                if selector == "h1, h2":
                    self.locator_values = [
                        smoke_offline_release_html.TITLE,
                        "离线预览",
                    ]
                elif selector == "figcaption":
                    self.locator_values = ["功能截图说明", "迁移后的截图说明"]
                elif selector == "img":
                    self.locator_values = []
                else:
                    raise AssertionError(f"未预期的选择器：{selector}")
                return self

            def all_text_contents(self) -> list[str]:
                return self.locator_values

            def evaluate_all(self, expression: str) -> list[dict[str, int]]:
                del expression
                return [{"naturalWidth": 1, "naturalHeight": 1} for _ in range(2)]

            def screenshot(self, *, path: str, full_page: bool) -> None:
                del path, full_page

        class FakeContext:
            def __init__(self) -> None:
                self.closed = False

            def set_offline(self, offline: bool) -> None:
                del offline

            def new_page(self) -> FakePage:
                return FakePage()

            def close(self) -> None:
                self.closed = True
                raise RuntimeError("模拟 context.close 失败")

        class FakeBrowser:
            def __init__(self) -> None:
                self.context = FakeContext()
                self.closed = False

            def new_context(self, **kwargs) -> FakeContext:
                del kwargs
                return self.context

            def close(self) -> None:
                self.closed = True
                raise RuntimeError("模拟 browser.close 失败")

        class FakeChromium:
            executable_path = "/unused"

            def __init__(self, browser: FakeBrowser) -> None:
                self.browser = browser

            def launch(self, **kwargs) -> FakeBrowser:
                del kwargs
                return self.browser

        class FakePlaywright:
            def __init__(self, browser: FakeBrowser) -> None:
                self.chromium = FakeChromium(browser)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback) -> bool:
                del exc_type, exc_value, traceback
                return False

        browser = FakeBrowser()
        fake_playwright_module = SimpleNamespace(
            sync_playwright=lambda: FakePlaywright(browser)
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            preview = root / "preview.html"
            preview.write_text("<html>", encoding="utf-8")
            evidence = root / "evidence"
            evidence.mkdir()
            with (
                patch.dict(
                    sys.modules,
                    {"playwright.sync_api": fake_playwright_module},
                ),
                patch.object(
                    smoke_offline_release_html,
                    "resolve_chromium_executable",
                    return_value=Path("/unused"),
                ),
                self.assertRaisesRegex(RuntimeError, "模拟 context.close 失败"),
            ):
                smoke_offline_release_html.run_browser(preview, evidence)

        self.assertTrue(browser.context.closed)
        self.assertTrue(browser.closed)

    def test_resolve_chromium_executable_prefers_explicit_executable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            explicit = root / "explicit-chromium"
            explicit.write_text("browser", encoding="utf-8")
            explicit.chmod(0o755)
            default = root / "default-chromium"
            default.write_text("browser", encoding="utf-8")
            default.chmod(0o755)
            playwright = SimpleNamespace(
                chromium=SimpleNamespace(executable_path=str(default))
            )

            with patch.dict(
                os.environ,
                {"PLAYWRIGHT_CHROMIUM_EXECUTABLE": str(explicit)},
                clear=True,
            ):
                resolved = smoke_offline_release_html.resolve_chromium_executable(
                    playwright
                )

            self.assertEqual(resolved, explicit)

    def test_resolve_chromium_executable_discovers_browser_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            headless = (
                root
                / "chromium_headless_shell-1255"
                / "chrome-headless-shell-linux64"
                / "chrome-headless-shell"
            )
            chromium = root / "chromium-1260" / "chrome-linux64" / "chrome"
            for executable in (headless, chromium):
                executable.parent.mkdir(parents=True, exist_ok=True)
                executable.write_text("browser", encoding="utf-8")
                executable.chmod(0o755)
            default = root / "chromium-9999" / "chrome-linux64" / "chrome"
            playwright = SimpleNamespace(
                chromium=SimpleNamespace(executable_path=str(default))
            )

            with patch.dict(
                os.environ,
                {"PLAYWRIGHT_BROWSERS_PATH": str(root)},
                clear=True,
            ):
                resolved = smoke_offline_release_html.resolve_chromium_executable(
                    playwright
                )

            self.assertEqual(resolved, headless)

    def test_resolve_chromium_executable_reports_missing_browser(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            default = root / "chromium-9999" / "chrome-linux64" / "chrome"
            playwright = SimpleNamespace(
                chromium=SimpleNamespace(executable_path=str(default))
            )

            with (
                patch.dict(
                    os.environ,
                    {"PLAYWRIGHT_BROWSERS_PATH": str(root / "empty-cache")},
                    clear=True,
                ),
                self.assertRaisesRegex(
                    RuntimeError,
                    "未找到可执行的 Chromium.*无法进行浏览器离线验收",
                ),
            ):
                smoke_offline_release_html.resolve_chromium_executable(playwright)

    def test_resolve_chromium_executable_does_not_fallback_from_invalid_explicit_path(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            fallback = root / "chromium-1260" / "chrome-linux64" / "chrome"
            fallback.parent.mkdir(parents=True)
            fallback.write_text("browser", encoding="utf-8")
            fallback.chmod(0o755)
            playwright = SimpleNamespace(
                chromium=SimpleNamespace(executable_path=str(fallback))
            )

            with (
                patch.dict(
                    os.environ,
                    {
                        "PLAYWRIGHT_CHROMIUM_EXECUTABLE": str(
                            root / "missing-chromium"
                        ),
                        "PLAYWRIGHT_BROWSERS_PATH": str(root),
                    },
                    clear=True,
                ),
                self.assertRaisesRegex(
                    RuntimeError,
                    "PLAYWRIGHT_CHROMIUM_EXECUTABLE 已设置但不是可执行文件",
                ),
            ):
                smoke_offline_release_html.resolve_chromium_executable(playwright)

    def test_exit_evidence_failure_does_not_hide_first_validation_exception(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = io.StringIO()
            original_write_text = Path.write_text

            def fail_exit_code(path: Path, data: str, *args, **kwargs) -> int:
                if path.name == "exit-code.txt":
                    raise OSError("模拟退出码证据磁盘写入失败")
                return original_write_text(path, data, *args, **kwargs)

            with (
                patch.dict(os.environ, {"TMPDIR": temporary_directory}),
                patch.object(
                    smoke_offline_release_html,
                    "verify",
                    side_effect=RuntimeError("模拟首个浏览器验收异常"),
                ),
                patch.object(Path, "write_text", new=fail_exit_code),
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                self.assertEqual(smoke_offline_release_html.main(), 1)

            evidence = next(Path(temporary_directory).glob("offline-release-html-*"))
            log = (evidence / "run.log").read_text(encoding="utf-8")
            self.assertIn("首个有效异常（离线 HTML 验收步骤）", log)
            self.assertIn("模拟首个浏览器验收异常", log)
            self.assertIn("后续证据保存失败（exit-code.txt）", log)
            self.assertIn("模拟退出码证据磁盘写入失败", log)
            self.assertFalse((evidence / "exit-code.txt").exists())


if __name__ == "__main__":
    unittest.main()
