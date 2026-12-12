"""清洗并渲染版本说明条目的参考链接。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import quote, urlsplit


def normalize_reference_links(value: object) -> list[dict[str, str]]:
    """校验参考链接列表并返回标题、地址均完整的链接。"""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("参考链接必须是列表。")

    links: list[dict[str, str]] = []
    for index, entry in enumerate(value, 1):
        if not isinstance(entry, Mapping):
            raise ValueError(f"第 {index} 条参考链接格式无效。")
        title_value = entry.get("title", "")
        url_value = entry.get("url", "")
        title = "" if title_value is None else str(title_value).strip()
        url = "" if url_value is None else str(url_value).strip()
        if not title and not url:
            continue
        if not title or not url:
            raise ValueError(f"第 {index} 条参考链接需要同时填写标题和地址。")
        if any(ord(char) < 32 or ord(char) == 127 for char in title + url):
            raise ValueError(f"第 {index} 条参考链接不能包含换行或控制字符。")

        try:
            parsed = urlsplit(url)
            valid_url = (
                parsed.scheme.lower() in {"http", "https"}
                and bool(parsed.netloc)
                and bool(parsed.hostname)
                and not any(char.isspace() for char in parsed.hostname)
            )
            # Accessing port also checks malformed bracketed hosts and port values.
            _ = parsed.port
        except ValueError:
            valid_url = False
        if not valid_url:
            raise ValueError(f"第 {index} 条参考链接必须使用完整的 http:// 或 https:// 地址。")
        links.append({"title": title, "url": url})
    return links


def render_reference_links(value: object) -> str:
    """将链接列表渲染为可点击的 Markdown 小节；空列表不产生内容。"""
    links = normalize_reference_links(value)
    if not links:
        return ""

    lines = ["### 相关链接", ""]
    for link in links:
        title = re.sub(r"([\\\[\]])", r"\\\1", link["title"])
        # Angle-bracket destinations safely contain Markdown punctuation. Encode
        # spaces and angle brackets while preserving the URL's normal syntax.
        url = quote(link["url"], safe=":/?#[]@!$&'()*+,;=%")
        lines.append(f"- [{title}](<{url}>)")
    return "\n".join(lines)
