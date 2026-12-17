"""Release Notes 模板管理 API。"""

from .core import apply_template, list_templates, load_template, save_template

__all__ = ["save_template", "load_template", "list_templates", "apply_template"]
