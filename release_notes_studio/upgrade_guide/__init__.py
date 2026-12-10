"""基于真实 Git 历史生成版本升级指南。"""

from .core import generate_upgrade_guide, list_versions, render_markdown

__all__ = ["generate_upgrade_guide", "list_versions", "render_markdown"]
