"""验证用户版选择、破坏性变更和双受众 Release 导出。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
PROJECT_NAME = "中文示例项目"
FROM_TAG = "v1.0"
TO_TAG = "v1.1"
RELEASE_TITLE = "中文示例项目 v1.1 发布说明"
FEATURE_SUBJECT = "feat: 新增批量导出"
EXCLUDED_SUBJECT = "fix: 修复导出文件名"
BREAKING_SUBJECT = "refactor!: 调整配置格式"
MIGRATION_SUBJECT = "fix: 刷新导出缓存"
MIGRATION_STEPS = "升级前请备份旧配置。\n然后转换配置格式。"
CACHE_MIGRATION_STEPS = "升级后请清理导出缓存。"
SOURCE_REFERENCE = {"title": "导出需求", "url": "https://example.invalid/issues/42"}


def run_command(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        details = [f"命令执行失败（退出码 {result.returncode}）：{command!r}"]
        if result.stdout:
            details.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr:
            details.append(f"stderr:\n{result.stderr.rstrip()}")
        raise RuntimeError("\n".join(details))
    return result


def run_git(repo: Path, *arguments: str) -> str:
    return run_command(["git", "-C", str(repo), *arguments], cwd=ROOT).stdout.strip()


def commit(repo: Path, filename: str, content: str, subject: str) -> None:
    destination = repo / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", filename)
    run_git(repo, "commit", "-q", "-m", subject)


def make_repository(repo: Path) -> None:
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.name", "发布说明烟测")
    run_git(repo, "config", "user.email", "audience-editions-smoke@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")

    commit(repo, "README.md", "中文烟测项目初始版本。\n", "chore: 初始化示例项目")
    run_git(repo, "tag", FROM_TAG)
    commit(repo, "src/export.py", "def export_items():\n    return []\n", FEATURE_SUBJECT)
    commit(repo, "src/names.py", "def export_name():\n    return 'release.csv'\n", EXCLUDED_SUBJECT)
    commit(repo, "config/settings.toml", "format = 'new'\n", BREAKING_SUBJECT)
    commit(repo, "src/cache.py", "def refresh_cache():\n    return True\n", MIGRATION_SUBJECT)
    run_git(repo, "tag", TO_TAG)


def cli_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH", "")) if part
    )
    return environment


def get_available_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def request_json(base_url: str, path: str, payload: dict | None = None) -> dict:
    if payload is None:
        request = Request(f"{base_url}{path}")
    else:
        request = Request(
            f"{base_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        response_body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Web API 请求失败（HTTP {error.code}）：{path}\n{response_body}"
        ) from error


def wait_for_server(server: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("Release Notes Studio 网页服务提前退出。")
        try:
            with urlopen(base_url, timeout=1):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("Release Notes Studio 网页服务未能启动。")


def run_cli(*arguments: str, cwd: Path, environment: dict[str, str]) -> None:
    run_command(
        [sys.executable, "-m", "release_notes_studio", *arguments],
        cwd=cwd,
        environment=environment,
    )


def check_audience_markdowns(markdowns: dict[str, str]) -> None:
    user_markdown = markdowns["user"]
    developer_markdown = markdowns["developer"]

    if "修复导出文件名" in user_markdown:
        raise AssertionError("用户版包含了人工排除的普通变更。")

    for audience, markdown in markdowns.items():
        for expected in (
            "新增批量导出", "调整配置格式", "刷新导出缓存", "破坏性变更与迁移步骤",
            *MIGRATION_STEPS.splitlines(), CACHE_MIGRATION_STEPS,
            "[导出需求](<https://example.invalid/issues/42>)",
        ):
            if expected not in markdown:
                raise AssertionError(f"{audience} 版缺少应保留的内容：{expected}")
    if "修复导出文件名" not in developer_markdown:
        raise AssertionError("开发者版缺少用户版排除的普通变更。")


def smoke_test() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    temp_root.mkdir(parents=True, exist_ok=True)
    environment = cli_environment()

    with tempfile.TemporaryDirectory(
        prefix="audience-editions-smoke-",
        dir=temp_root,
    ) as temporary:
        workspace = Path(temporary)
        repo = workspace / PROJECT_NAME
        make_repository(repo)

        port = get_available_port()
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
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            wait_for_server(server, base_url)
            comparison = request_json(
                base_url,
                "/api/tag-compare",
                {"repo": str(repo), "from_ref": FROM_TAG, "to_ref": TO_TAG},
            )
            candidates = comparison["commits"]
            if len(candidates) != 4:
                raise AssertionError(f"Git 版本范围应有 4 个提交，实际为 {len(candidates)}。")

            subjects = {str(item["subject"]): item for item in candidates}
            required_subjects = {FEATURE_SUBJECT, EXCLUDED_SUBJECT, BREAKING_SUBJECT, MIGRATION_SUBJECT}
            if not required_subjects.issubset(subjects):
                raise AssertionError("真实 Git 比较结果缺少预期的中文提交。")

            selected_items = [dict(item) for item in candidates]
            for item in selected_items:
                subject = item["subject"]
                item["user_included"] = subject == FEATURE_SUBJECT
                item["breaking_change"] = subject == BREAKING_SUBJECT
                item["migration_steps"] = {
                    BREAKING_SUBJECT: MIGRATION_STEPS,
                    MIGRATION_SUBJECT: CACHE_MIGRATION_STEPS,
                }.get(subject, "")
                if subject == FEATURE_SUBJECT:
                    item["references"] = [SOURCE_REFERENCE]

            preview = request_json(
                base_url,
                "/api/preview",
                {
                    "from_tag": FROM_TAG,
                    "to_tag": TO_TAG,
                    "title": RELEASE_TITLE,
                    "release_date": "2026-12-16",
                    "summary": "人工选择用户版条目并保留迁移说明。",
                    "commits": selected_items,
                    "release_draft": True,
                },
            )
            markdowns = preview["markdowns"]
            generated_markdowns = preview["generated_markdowns"]
            if set(markdowns) != {"user", "developer"}:
                raise AssertionError("预览未生成用户版和开发者版 Markdown。")

            resolved_items = preview["draft"]["release_items"]
            saved_document = {
                "schema_version": 1,
                "from_ref": FROM_TAG,
                "to_ref": TO_TAG,
                "audience": "user",
                "markdowns": markdowns,
                "generated_markdowns": generated_markdowns,
                "fields": {
                    "release_date": "2026-12-16",
                    "summary": "人工选择用户版条目并保留迁移说明。",
                    "release_draft_title": RELEASE_TITLE,
                    "release_items": json.dumps(resolved_items, ensure_ascii=False),
                },
            }
            saved = request_json(
                base_url,
                "/api/release-draft/saved",
                {
                    "repo": str(repo),
                    "from_tag": FROM_TAG,
                    "to_tag": TO_TAG,
                    "saved_draft": saved_document,
                },
            )
            if saved.get("found") is not True:
                raise AssertionError("Release 草稿 API 未确认保存成功。")

            query = urlencode({
                "repo": str(repo),
                "from_tag": FROM_TAG,
                "to_tag": TO_TAG,
            })
            reopened = request_json(base_url, f"/api/release-draft/saved?{query}")
            if reopened.get("found") is not True or reopened.get("saved_draft") != saved_document:
                raise AssertionError("重新打开的 Release 草稿与保存内容不一致。")
            reopened_document = reopened["saved_draft"]
            reopened_items = json.loads(reopened_document["fields"]["release_items"])

            items_by_subject = {item["subject"]: item for item in reopened_items}
            if items_by_subject[FEATURE_SUBJECT].get("user_included") is not True:
                raise AssertionError("重新打开后未保留用户版收录选择。")
            if items_by_subject[EXCLUDED_SUBJECT].get("user_included") is not False:
                raise AssertionError("重新打开后未保留人工排除选择。")
            breaking_item = items_by_subject[BREAKING_SUBJECT]
            if breaking_item.get("breaking_change") is not True:
                raise AssertionError("重新打开后未保留破坏性变更标记。")
            if breaking_item.get("migration_steps") != MIGRATION_STEPS:
                raise AssertionError("重新打开后未保留迁移步骤。")
            migration_item = items_by_subject[MIGRATION_SUBJECT]
            if migration_item.get("migration_steps") != CACHE_MIGRATION_STEPS:
                raise AssertionError("重新打开后未保留非破坏性条目的迁移步骤。")
            for subject in (BREAKING_SUBJECT, MIGRATION_SUBJECT):
                if items_by_subject[subject].get("user_included") is not True:
                    raise AssertionError("破坏性变更及迁移条目未被强制纳入用户版。")
            if items_by_subject[FEATURE_SUBJECT].get("references") != [SOURCE_REFERENCE]:
                raise AssertionError("重新打开后未保留条目的来源关联。")

            reopened_by_hash = {str(item["hash"]): item for item in reopened_items}
            compared_by_hash = {str(item["hash"]): item for item in candidates}
            if reopened_by_hash.keys() != compared_by_hash.keys():
                raise AssertionError("保存的 Release 条目与真实 Git 提交的哈希关联不一致。")
            for commit_hash, item in reopened_by_hash.items():
                if item.get("files") != compared_by_hash[commit_hash].get("files"):
                    raise AssertionError(f"提交 {commit_hash[:7]} 的 Git 文件关联未保留。")

            check_audience_markdowns(reopened_document["markdowns"])
            draft_files = list(
                (repo / ".release-notes-studio" / "release-drafts").glob("*-release.json")
            )
            if len(draft_files) != 1:
                raise AssertionError("Release 草稿 API 未在临时仓库中保存唯一草稿文件。")

            exported_markdowns: dict[str, str] = {}
            for audience in ("user", "developer"):
                output_path = workspace / f"{audience}.md"
                run_cli(
                    "release-export",
                    str(draft_files[0]),
                    "--audience",
                    audience,
                    "--output",
                    str(output_path),
                    cwd=workspace,
                    environment=environment,
                )
                exported_markdowns[audience] = output_path.read_text(encoding="utf-8")
                if exported_markdowns[audience] != reopened_document["markdowns"][audience]:
                    raise AssertionError(f"{audience} 导出文件与重新打开的草稿正文不一致。")

            check_audience_markdowns(exported_markdowns)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        print(f"Release 双受众冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("Release 用户版选择、开发者版完整条目与双文件导出冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
