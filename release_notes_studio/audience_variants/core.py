"""从同一组版本变更生成并保留不同受众的 Markdown 稿件。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..core import render_audience_views


AUDIENCES = ("user", "developer")


def generate_variants(
    title: str,
    commits: Sequence[Mapping[str, Any]],
    release_date: str | None = None,
    include_other: bool = True,
) -> dict[str, str]:
    """基于同一份版本信息生成用户版和开发者版 Markdown。"""
    return render_audience_views(
        title,
        commits,
        release_date=release_date,
        include_other=include_other,
    )


def merge_variant_edits(
    generated: Mapping[str, str],
    previous: Mapping[str, str] | None = None,
    previous_generated: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """保留人工编辑稿；未编辑的稿件使用本次生成结果。"""
    variants = {audience: generated.get(audience, "") for audience in AUDIENCES}
    if previous is None:
        return variants

    for audience in AUDIENCES:
        edited = previous.get(audience)
        if not isinstance(edited, str) or not edited.strip():
            continue
        baseline = previous_generated.get(audience) if previous_generated is not None else None
        if baseline is None or edited != baseline:
            variants[audience] = edited
    return variants
