"""保存本地截图，并生成可迁移的 Markdown 发布包。"""

from __future__ import annotations

import hashlib
import html
import io
import json
import mimetypes
import re
import tempfile
import uuid
import zipfile
from pathlib import Path


_ASSET_ID = re.compile(r"^[0-9a-f]{32}$")
_IMAGE_REFERENCE = re.compile(
    r"!\[((?:\\.|[^\]])*)\]\((?:\./)?images/"
    r"([0-9a-f]{32}\.(?:png|jpe?g|gif|webp))\)"
)
_IMAGE_TYPES = {
    "image/png": ("png", b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": ("jpg", b"\xff\xd8\xff"),
    "image/gif": ("gif", (b"GIF87a", b"GIF89a")),
    "image/webp": ("webp", b"RIFF"),
}


def _storage_dir(repo_path: Path) -> Path:
    repository = Path(repo_path).expanduser().resolve()
    key = hashlib.sha256(str(repository).encode("utf-8")).hexdigest()
    return Path(tempfile.gettempdir()) / "release-notes-studio" / "illustrated-bundle" / key


def _image_type(content_type: str, data: bytes) -> tuple[str, str]:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type == "image/jpg":
        media_type = "image/jpeg"
    image = _IMAGE_TYPES.get(media_type)
    if image is None:
        raise ValueError("仅支持 PNG、JPEG、GIF 和 WebP 图片。")
    extension, signature = image
    if isinstance(signature, tuple):
        valid = data.startswith(signature)
    elif media_type == "image/webp":
        valid = len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    else:
        valid = data.startswith(signature)
    if not valid:
        raise ValueError("图片内容与文件类型不匹配。")
    return extension, media_type


def save_asset(repo_path: Path, filename: str, content_type: str, data: bytes) -> dict:
    """以随机文件名保存图片，避免客户端文件名成为磁盘路径。"""
    extension, media_type = _image_type(content_type, data)
    asset_id = uuid.uuid4().hex
    safe_filename = f"{asset_id}.{extension}"
    image_dir = _storage_dir(repo_path) / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    (image_dir / safe_filename).write_bytes(data)
    return {
        "id": asset_id,
        "filename": safe_filename,
        "path": f"images/{safe_filename}",
        "content_type": media_type,
    }


def _asset_path(repo_path: Path, asset_id: str) -> Path:
    if not _ASSET_ID.fullmatch(asset_id):
        raise ValueError("图片资源编号无效。")
    image_dir = _storage_dir(repo_path) / "images"
    matches = list(image_dir.glob(f"{asset_id}.*"))
    if len(matches) != 1:
        raise FileNotFoundError("找不到这张截图。")
    return matches[0]


def read_asset(repo_path: Path, asset_id: str) -> tuple[bytes, str]:
    path = _asset_path(repo_path, asset_id)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return path.read_bytes(), content_type


def remove_asset(repo_path: Path, asset_id: str) -> None:
    _asset_path(repo_path, asset_id).unlink()


def _normalize_draft(draft: dict) -> dict:
    """保留旧版单正文字段，同时规范化两种受众正文。"""
    normalized = dict(draft)
    audience = "developer" if normalized.get("audience") == "developer" else "user"
    markdown = normalized.get("markdown", "")
    if not isinstance(markdown, str):
        raise ValueError("版本说明必须是 Markdown 文本。")

    source_markdowns = normalized.get("markdowns")
    if source_markdowns is None:
        markdowns = {"user": "", "developer": ""}
        markdowns[audience] = markdown
    else:
        if not isinstance(source_markdowns, dict):
            raise ValueError("双受众版本说明格式无效。")
        markdowns = {}
        for name in ("user", "developer"):
            value = source_markdowns.get(name, "")
            if not isinstance(value, str):
                raise ValueError("版本说明必须是 Markdown 文本。")
            markdowns[name] = value
        if audience not in source_markdowns:
            markdowns[audience] = markdown

    normalized["audience"] = audience
    normalized["markdowns"] = markdowns
    normalized["markdown"] = markdowns[audience]
    return normalized


def load_draft(repo_path: Path) -> dict:
    path = _storage_dir(repo_path) / "draft.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return _normalize_draft(payload) if isinstance(payload, dict) else {}


def save_draft(repo_path: Path, draft: dict) -> None:
    if not isinstance(draft, dict):
        raise ValueError("图文草稿格式无效。")
    normalized = _normalize_draft(draft)
    storage_dir = _storage_dir(repo_path)
    storage_dir.mkdir(parents=True, exist_ok=True)
    target = storage_dir / "draft.json"
    temporary = storage_dir / f"draft-{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(normalized, ensure_ascii=False), encoding="utf-8")
    temporary.replace(target)


def _safe_stem(title: str) -> str:
    stem = re.sub(r"[^\w.-]+", "-", title.strip(), flags=re.UNICODE).strip(".-_")
    return stem[:80] or "版本说明"


def _preview_html(markdown: str, title: str) -> str:
    data = json.dumps(markdown, ensure_ascii=False).replace("<", "\\u003c").replace("&", "\\u0026")
    page_title = html.escape(title)
    return f'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title}</title>
  <style>
    body {{ max-width: 860px; margin: 40px auto; padding: 0 20px; color: #24312b; font: 16px/1.75 system-ui, sans-serif; }}
    h1, h2, h3 {{ line-height: 1.3; }}
    figure {{ margin: 18px 0 24px; }}
    img {{ display: block; max-width: 100%; height: auto; border: 1px solid #d8e0da; border-radius: 8px; }}
    figcaption {{ margin-top: 7px; color: #53645a; font-size: 14px; }}
    .inline-image {{ display: inline-flex; max-width: min(100%, 420px); flex-direction: column; margin: 0 4px; vertical-align: middle; }}
    .inline-image img {{ display: inline-block; max-height: 240px; vertical-align: middle; }}
    .inline-image span {{ color: #53645a; font-size: 12px; line-height: 1.4; }}
    li + li {{ margin-top: 5px; }}
  </style>
</head>
<body>
  <main id="content"></main>
  <script>
    const markdown = {data};
    const root = document.querySelector('#content');
    const imagePattern = /!\\[((?:\\\\.|[^\\]])*)\\]\\((?:\\.\\/)?(images\\/[A-Za-z0-9._-]+)\\)/;
    const blockImagePattern = new RegExp(`^${{imagePattern.source}}$`);
    let paragraph = [];
    let list = null;
    function flushParagraph() {{
      if (!paragraph.length) return;
      const node = document.createElement('p');
      appendInlineContent(node, paragraph.join(' '));
      root.append(node);
      paragraph = [];
    }}
    function appendInlineContent(node, text) {{
      const pattern = new RegExp(imagePattern.source, 'g');
      let position = 0;
      for (const match of text.matchAll(pattern)) {{
        node.append(document.createTextNode(text.slice(position, match.index)));
        const inlineImage = document.createElement('span');
        inlineImage.className = 'inline-image';
        const img = document.createElement('img');
        img.src = match[2];
        img.alt = match[1].replace(/\\\\([\\\\[\\]\\\\])/g, '$1');
        inlineImage.append(img);
        if (img.alt) {{
          const caption = document.createElement('span');
          caption.textContent = img.alt;
          inlineImage.append(caption);
        }}
        node.append(inlineImage);
        position = match.index + match[0].length;
      }}
      node.append(document.createTextNode(text.slice(position)));
    }}
    function flushList() {{
      if (list) root.append(list);
      list = null;
    }}
    for (const line of markdown.split(/\\r?\\n/)) {{
      const image = line.match(blockImagePattern);
      if (image) {{
        flushParagraph();
        flushList();
        const figure = document.createElement('figure');
        const img = document.createElement('img');
        img.src = image[2];
        img.alt = image[1].replace(/\\\\([\\\\[\\]\\\\])/g, '$1');
        figure.append(img);
        if (img.alt) {{
          const caption = document.createElement('figcaption');
          caption.textContent = img.alt;
          figure.append(caption);
        }}
        root.append(figure);
        continue;
      }}
      const heading = line.match(/^(#{{1,3}})\\s+(.+)$/);
      if (heading) {{
        flushParagraph();
        flushList();
        const node = document.createElement(`h${{heading[1].length}}`);
        node.textContent = heading[2];
        root.append(node);
      }} else if (/^\\s*[-*+]\\s+/.test(line)) {{
        flushParagraph();
        if (!list) list = document.createElement('ul');
        const item = document.createElement('li');
        item.textContent = line.replace(/^\\s*[-*+]\\s+/, '');
        list.append(item);
      }} else if (!line.trim()) {{
        flushParagraph();
        flushList();
      }} else {{
        flushList();
        paragraph.push(line);
      }}
    }}
    flushParagraph();
    flushList();
  </script>
</body>
</html>
'''


def build_bundle(repo_path: Path, markdown: str, title: str) -> tuple[bytes, str]:
    """生成根目录即含说明、图片和离线预览的 ZIP。"""
    if not isinstance(markdown, str):
        raise ValueError("发布说明必须是 Markdown 文本。")
    stem = _safe_stem(title)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(f"{stem}.md", markdown)
        bundle.writestr("preview.html", _preview_html(markdown, title or "版本说明"))
        included_images: set[str] = set()
        for match in _IMAGE_REFERENCE.finditer(markdown):
            filename = match.group(2)
            if filename in included_images:
                continue
            asset_id, extension = filename.rsplit(".", 1)
            asset_path = _asset_path(repo_path, asset_id)
            if asset_path.name != filename or asset_path.suffix.lower() != f".{extension.lower()}":
                raise ValueError(f"图片引用与已保存资源不匹配：{filename}")
            bundle.write(asset_path, f"images/{filename}")
            included_images.add(filename)
    return archive.getvalue(), f"{stem}.zip"
