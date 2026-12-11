"""预发布版本标签生成。"""

from __future__ import annotations

import re


PRERELEASE_STAGES = ("alpha", "beta", "rc")

_SEMVER = re.compile(
    r"^(?P<prefix>v?)(?P<major>0|[1-9][0-9]*)\.(?P<minor>0|[1-9][0-9]*)\.(?P<patch>0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def format_prerelease_version(
    base_version: str,
    stage: str | None,
    number: int = 1,
) -> str:
    """根据基础版本生成 ``alpha.N``、``beta.N`` 或 ``rc.N`` 标签。

    未选择阶段时保留输入版本。选择了阶段时，只使用 ``major.minor.patch``
    作为基础，丢弃基础版本已有的预发布和构建元数据。
    """
    if stage is None or not stage.strip():
        return base_version

    normalized_stage = stage.strip().lower()
    if normalized_stage not in PRERELEASE_STAGES:
        raise ValueError("预发布阶段必须是 alpha、beta 或 rc。")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError("预发布序号必须是大于零的整数。")

    match = _SEMVER.fullmatch(base_version)
    if not match:
        raise ValueError(
            f"预发布版本需要使用语义化基础版本（例如 v1.2.3），当前目标版本为“{base_version}”。"
        )

    stable_base = ".".join(match.group(part) for part in ("major", "minor", "patch"))
    return f"{match.group('prefix')}{stable_base}-{normalized_stage}.{number}"
