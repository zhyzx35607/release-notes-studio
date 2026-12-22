#!/usr/bin/env python3
"""通过正式命令行入口运行本地首次发布体验。"""

from __future__ import annotations

import subprocess
import shutil
import sys


def main() -> int:
    executable = shutil.which("release-notes-studio")
    if executable is None:
        print("请先安装项目并确认 release-notes-studio 已加入 PATH。", file=sys.stderr)
        return 1
    result = subprocess.run([executable, "demo"], check=False)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
