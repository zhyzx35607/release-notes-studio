#!/usr/bin/env python3
"""用真实 Git 草稿和本机 HTTP 服务验证 Release 发布前核对 CLI。"""

from __future__ import annotations

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
UNSOURCED_ITEM = "烟测新增但未关联来源条目"


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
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


def require_success(result: subprocess.CompletedProcess[str], command: list[str]) -> None:
    if result.returncode:
        details = [f"命令执行失败（退出码 {result.returncode}）：{command!r}"]
        if result.stdout:
            details.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"stderr:\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))


def run_git(repo: Path, *arguments: str) -> str:
    command = ["git", "-C", str(repo), *arguments]
    result = run_command(command, cwd=ROOT)
    require_success(result, command)
    return result.stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)


def make_repository(repo: Path) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "发布就绪烟测")
    run_git(repo, "config", "user.email", "release-readiness-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    commit(repo, "README.md", "本机 Release 烟测仓库\n", "chore: 初始化烟测仓库")
    run_git(repo, "tag", "v1.0")
    commit(repo, "src/export.py", "def export_items(): return []\n", "feat: 新增批量导出")
    commit(repo, "src/preview.py", "def preview_release(): return True\n", "fix: 修复发布预览")
    run_git(repo, "tag", "v1.1")


def cli_environment(tmpdir: Path) -> dict[str, str]:
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    environment["TMPDIR"] = str(tmpdir)
    no_proxy = "127.0.0.1,localhost"
    environment["NO_PROXY"] = ",".join(
        part for part in (environment.get("NO_PROXY", ""), no_proxy) if part
    )
    environment["no_proxy"] = environment["NO_PROXY"]
    return environment


def run_cli(
    *arguments: str,
    cwd: Path,
    environment: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "release_notes_studio", *arguments]
    result = run_command(command, cwd=cwd, environment=environment)
    if result.returncode and arguments[0] != "release-check":
        require_success(result, command)
    return result


class LocalLinkHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._respond()

    def do_HEAD(self) -> None:
        self._respond()

    def _respond(self) -> None:
        status = 200 if urlsplit(self.path).path == "/ok" else 404
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


def require_text(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise AssertionError(f"{context}：输出缺少 {expected!r}\n{text}")


def require_line_reference(text: str, line_number: int) -> None:
    escaped_number = re.escape(str(line_number))
    patterns = (
        rf"第\s*{escaped_number}\s*行",
        rf"(?i)\bline\s*[:#]?\s*{escaped_number}\b",
        rf"(?i)\bL{escaped_number}\b",
        rf"(?i)markdown\s*[:#]\s*{escaped_number}\b",
    )
    if not any(re.search(pattern, text) for pattern in patterns):
        raise AssertionError(f"断链报告未指出正确的 Markdown 第 {line_number} 行：\n{text}")


def write_draft(document: dict[str, object], draft_path: Path) -> None:
    draft_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="release-readiness-smoke-",
        dir=temp_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / "本机 Release 示例项目"
        draft_path = workspace / "release-draft.json"
        markdown_path = workspace / "edited-release.md"
        make_repository(repo)

        server = ThreadingHTTPServer(("127.0.0.1", 0), LocalLinkHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        environment = cli_environment(workspace)

        try:
            run_cli(
                "release",
                "v1.0",
                "v1.1",
                "--repo",
                str(repo),
                "--project",
                "本机 Release 示例项目",
                "--date",
                "2026-12-16",
                "--summary",
                "本机发布就绪核对烟测",
                "--draft-output",
                str(draft_path),
                cwd=workspace,
                environment=environment,
            )

            document = json.loads(draft_path.read_text(encoding="utf-8"))
            release_data = document.get("release_data")
            if not isinstance(release_data, dict):
                raise AssertionError("release 草稿 JSON 缺少 release_data 元数据")
            release_items = release_data.get("release_items")
            if not isinstance(release_items, list) or not release_items:
                raise AssertionError("release_data 缺少由真实 Git 提交生成的 release_items")
            original_release_data = copy.deepcopy(release_data)
            original_version = str(release_data.get("version") or "")
            if not original_version:
                raise AssertionError("生成的 release_data 未包含目标版本")

            markdowns = document.get("markdowns")
            if not isinstance(markdowns, dict) or not isinstance(markdowns.get("user"), str):
                raise AssertionError("release 草稿 JSON 缺少用户版 Markdown")
            original_markdown = markdowns["user"]

            unsourced_metadata = {
                "title": UNSOURCED_ITEM,
                "subject": UNSOURCED_ITEM,
                "hash": "",
                "source_hash": "",
            }
            release_data["version"] = ""
            release_items.append(unsourced_metadata)
            markdown_lines = original_markdown.rstrip("\n").splitlines()
            markdown_lines = [
                line
                for line in markdown_lines
                if not re.match(r"^\s*\*\*版本标签[：:]\*\*", line)
            ]
            change_heading = re.compile(r"^ {0,3}##\s+变更内容\s*#*\s*$")
            section_heading = re.compile(r"^ {0,3}#{1,2}(?:\s|$)")
            change_start = next(
                (
                    index
                    for index, line in enumerate(markdown_lines)
                    if change_heading.match(line)
                ),
                None,
            )
            if change_start is None:
                raise AssertionError("生成的 Markdown 缺少“变更内容”章节")
            change_end = next(
                (
                    index
                    for index in range(change_start + 1, len(markdown_lines))
                    if section_heading.match(markdown_lines[index])
                ),
                len(markdown_lines),
            )
            markdown_lines.insert(change_end, f"- {UNSOURCED_ITEM}")
            markdown_lines.extend(
                (
                    "",
                    "## 发布前本机核对",
                    f"- 正常链接：[本机正常服务]({base_url}/ok)",
                    f"- 断开链接：[本机断链服务]({base_url}/broken)",
                )
            )
            unsourced_item_line = next(
                index
                for index, line in enumerate(markdown_lines, start=1)
                if line == f"- {UNSOURCED_ITEM}"
            )
            broken_link_line = next(
                index
                for index, line in enumerate(markdown_lines, start=1)
                if f"{base_url}/broken" in line
            )
            first_markdown = "\n".join(markdown_lines) + "\n"
            markdown_path.write_text(first_markdown, encoding="utf-8")
            write_draft(document, draft_path)

            edit_result = run_cli(
                "release-edit",
                str(draft_path),
                "--markdown-file",
                str(markdown_path),
                "--audience",
                "user",
                cwd=workspace,
                environment=environment,
            )
            require_success(
                edit_result,
                [sys.executable, "-m", "release_notes_studio", "release-edit", str(draft_path)],
            )
            saved_state = json.loads(draft_path.read_text(encoding="utf-8"))
            if saved_state.get("markdowns", {}).get("user") != first_markdown:
                raise AssertionError("release-edit 未精确保留首轮 Markdown")
            if saved_state.get("release_data") != release_data:
                raise AssertionError("release-edit 未保留 release_data 中除测试字段外的元数据")

            failed_check = run_cli(
                "release-check",
                str(draft_path),
                cwd=workspace,
                environment=environment,
            )
            if failed_check.returncode != 1:
                raise AssertionError(
                    f"存在发布问题时 release-check 应退出 1，实际为 {failed_check.returncode}\n"
                    f"stdout:\n{failed_check.stdout}\nstderr:\n{failed_check.stderr}"
                )
            failure_output = failed_check.stdout + failed_check.stderr
            require_text(failure_output, "失效链接", "断链报告")
            require_text(failure_output, "404", "断链 HTTP 状态")
            require_line_reference(failure_output, broken_link_line)
            require_text(
                failure_output,
                f"Markdown 第 {unsourced_item_line} 行",
                "无来源列表项定位",
            )
            require_text(failure_output, "release_items[", "无来源元数据报告")
            if not any(term in failure_output for term in ("来源", "source")):
                raise AssertionError(f"核对输出未指出来源关联问题：\n{failure_output}")
            if not any(term in failure_output for term in ("版本", "version")):
                raise AssertionError(f"核对输出未指出目标版本缺失：\n{failure_output}")
            require_text(failure_output, "release-edit", "修复建议")

            after_failed_check = json.loads(draft_path.read_text(encoding="utf-8"))
            if after_failed_check.get("markdowns", {}).get("user") != first_markdown:
                raise AssertionError("release-check 自动改写了草稿 Markdown")
            if after_failed_check.get("release_data") != release_data:
                raise AssertionError("release-check 自动改写了 release_data 元数据")

            repaired_markdown = original_markdown
            markdown_path.write_text(repaired_markdown, encoding="utf-8")
            repaired_document = json.loads(draft_path.read_text(encoding="utf-8"))
            repaired_release_data = repaired_document["release_data"]
            repaired_release_data["version"] = original_version
            repaired_release_data["release_items"] = [
                item
                for item in repaired_release_data["release_items"]
                if not (
                    isinstance(item, dict)
                    and item.get("title") == UNSOURCED_ITEM
                    and item.get("subject") == UNSOURCED_ITEM
                )
            ]
            if repaired_release_data != original_release_data:
                raise AssertionError("修复 metadata 时未仅恢复版本并移除无来源条目")
            write_draft(repaired_document, draft_path)

            repair_edit_result = run_cli(
                "release-edit",
                str(draft_path),
                "--markdown-file",
                str(markdown_path),
                "--audience",
                "user",
                cwd=workspace,
                environment=environment,
            )
            require_success(
                repair_edit_result,
                [sys.executable, "-m", "release_notes_studio", "release-edit", str(draft_path)],
            )
            repaired_state = json.loads(draft_path.read_text(encoding="utf-8"))
            if repaired_state.get("markdowns", {}).get("user") != repaired_markdown:
                raise AssertionError("release-edit 未精确保留修复后的 Markdown")
            if repaired_state.get("release_data") != original_release_data:
                raise AssertionError("release-edit 修改了修复后的 release_data 元数据")

            passed_check = run_cli(
                "release-check",
                str(draft_path),
                cwd=workspace,
                environment=environment,
            )
            if passed_check.returncode != 0:
                raise AssertionError(
                    f"修复后的 release-check 应退出 0，实际为 {passed_check.returncode}\n"
                    f"stdout:\n{passed_check.stdout}\nstderr:\n{passed_check.stderr}"
                )
            if f"{base_url}/broken" in passed_check.stdout + passed_check.stderr:
                raise AssertionError("修复后的 release-check 仍报告已删除的断链")
            final_state = json.loads(draft_path.read_text(encoding="utf-8"))
            if final_state.get("markdowns", {}).get("user") != repaired_markdown:
                raise AssertionError("成功的 release-check 自动改写了草稿 Markdown")
            if final_state.get("release_data") != original_release_data:
                raise AssertionError("成功的 release-check 自动改写了 release_data 元数据")
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=5)


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Release 发布就绪核对冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 发布就绪核对 CLI 冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
