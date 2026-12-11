"""Git 标签或引用差异比较。"""

from .core import (
    RefCompareError,
    compare_refs,
    list_refs,
    list_tags,
    resolve_ref,
)

__all__ = [
    "RefCompareError",
    "compare_refs",
    "list_refs",
    "list_tags",
    "resolve_ref",
]
