#!/usr/bin/env python3
"""兼容入口：以真实 Git 标签端到端验证发布说明草稿。"""

from smoke_tag_range_release_notes import main


if __name__ == "__main__":
    raise SystemExit(main())
