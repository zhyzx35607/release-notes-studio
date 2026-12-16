#!/usr/bin/env python3
"""通过真实 CLI 验证从已保存的草稿导出 GitHub Release 正文。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run_cli(cwd: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT)
    environment["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "release_notes_studio", "release-body", *arguments],
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
    )


def smoke_test() -> None:
    tag = "v2.4.0"
    edited_body = (
        "\r\n# 人工确认的正式发布说明\r\n\r\n"
        "## 升级步骤\r\n\r\n"
        "1. 备份配置文件。  \r\n"
        "2. 执行 `studio upgrade`。\r\n\r\n"
    )
    baseline = "# 自动生成的说明\n\n请检查升级步骤。\n"

    with tempfile.TemporaryDirectory(prefix="github-release-body-smoke-") as temporary:
        workspace = Path(temporary)
        drafts_dir = workspace / "已审阅草稿"
        drafts_dir.mkdir()
        drafts = {}
        for filename, version, body in (
            ("01-上一版本.json", "v2.3.0", "# 上一版本\n\n旧版说明。\n"),
            ("02-正式发布.json", f"refs/tags/{tag}", edited_body),
        ):
            path = drafts_dir / filename
            document = {
                "schema_version": 1,
                "from_ref": "v2.2.0",
                "to_ref": version,
                "audience": "developer",
                "markdowns": {"user": "# 用户版说明\n", "developer": body},
                "generated_markdowns": {"user": baseline, "developer": baseline},
            }
            payload = (json.dumps(document, ensure_ascii=False) + "\n\n").encode("utf-8")
            path.write_bytes(payload)
            drafts[path] = payload

        output = workspace / "release-body.md"
        result = run_cli(workspace, tag, "--draft-source", str(drafts_dir), "-o", str(output))
        if result.returncode or result.stdout:
            raise AssertionError(f"导出命令未按预期完成：{result!r}")
        if result.stderr.decode("utf-8").splitlines() != [f"版本标签：{tag}"]:
            raise AssertionError(f"导出命令未报告预期的版本标签：{result.stderr!r}")
        if output.read_bytes() != edited_body.encode("utf-8"):
            raise AssertionError("导出的正文与草稿中人工编辑的 Markdown 不一致")

        missing_version = "v9.9.9"
        missing_output = workspace / "missing-release-body.md"
        missing = run_cli(
            workspace, missing_version, "--draft-source", str(drafts_dir), "-o", str(missing_output)
        )
        diagnostic = missing.stderr.decode("utf-8")
        if missing.returncode != 2 or missing.stdout or missing_output.exists():
            raise AssertionError(f"未匹配的版本未按预期失败：{missing!r}")
        if "未找到" not in diagnostic or missing_version not in diagnostic:
            raise AssertionError(f"未匹配的版本缺少预期的诊断：{diagnostic!r}")

        for path, original in drafts.items():
            if path.read_bytes() != original:
                raise AssertionError(f"源草稿内容被改动：{path.name}")


def main() -> int:
    try:
        smoke_test()
    except (AssertionError, OSError, ValueError) as error:
        print(f"GitHub Release 正文冒烟验证失败：{error}", file=sys.stderr)
        return 1

    print("GitHub Release 正文冒烟验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
