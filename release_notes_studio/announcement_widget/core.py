"""Generate a self-contained local release announcement widget."""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import zipfile
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit


_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _text(value: Any, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是文本。")
    return value.strip()


def _draft_text(draft: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = draft.get(key)
        if value is not None and value != "":
            return _text(value, key)
    return ""


def _safe_url(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("完整说明链接必须是文本。")
    url = value.strip()
    if not url or any(ord(character) < 32 for character in url):
        return ""
    if url.startswith(("//", "\\")) or "\\" in url:
        return ""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme:
        return url if parsed.scheme.lower() in {"http", "https"} and parsed.netloc else ""
    if parsed.netloc:
        return ""
    return url


def _highlight_items(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        candidates = value.splitlines()
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        candidates = list(value)
    else:
        raise ValueError("版本亮点必须是文本或文本列表。")

    items: list[str] = []
    for candidate in candidates:
        if isinstance(candidate, Mapping):
            candidate = candidate.get("title") or candidate.get("summary") or candidate.get("text") or ""
        if not isinstance(candidate, str):
            raise ValueError("每条版本亮点都必须是文本。")
        item = _BULLET.sub("", candidate.strip())
        if item and item not in items:
            items.append(item)
    return items


def _derive_highlights(draft: Mapping[str, Any], markdown: str) -> list[str]:
    section_items: list[str] = []
    sections = draft.get("sections")
    if isinstance(sections, Mapping):
        for value in sections.values():
            try:
                section_items.extend(_highlight_items(value))
            except ValueError:
                continue
    if section_items:
        return section_items[:8]

    markdown_items = [
        _BULLET.sub("", line.strip())
        for line in markdown.splitlines()
        if _BULLET.match(line) and _BULLET.sub("", line.strip())
    ]
    if markdown_items:
        return list(dict.fromkeys(markdown_items))[:8]

    summary = _draft_text(draft, "summary")
    return [summary] if summary else []


def _safe_json(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_WIDGET_JS = r'''(() => {
  const host = document.getElementById('announcement-widget-root');
  const dataNode = document.getElementById('announcement-widget-data');
  if (!host || !dataNode) return;

  let data;
  try {
    data = JSON.parse(dataNode.textContent || '{}');
  } catch {
    return;
  }

  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const safeHref = (value) => {
    const url = String(value || '').trim();
    if (!url || /[\u0000-\u0020]/.test(url) || url.startsWith('//') || url.startsWith('\\') || url.includes('\\')) return '';
    if (/^[a-z][a-z0-9+.-]*:/i.test(url)) {
      try {
        const parsed = new URL(url);
        return ['http:', 'https:', 'mailto:'].includes(parsed.protocol) ? url : '';
      } catch {
        return '';
      }
    }
    return url;
  };

  const appendInline = (parent, source) => {
    const pattern = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*(.+?)\*\*|__(.+?)__|`([^`]+)`|\*([^*]+)\*|_([^_]+)_/g;
    let position = 0;
    for (const match of source.matchAll(pattern)) {
      parent.append(document.createTextNode(source.slice(position, match.index)));
      if (match[1] !== undefined) {
        const href = safeHref(match[2]);
        if (href) {
          const link = make('a', '', match[1]);
          link.href = href;
          link.rel = 'noopener noreferrer';
          link.target = '_blank';
          parent.append(link);
        } else {
          parent.append(document.createTextNode(match[1]));
        }
      } else if (match[3] !== undefined || match[4] !== undefined) {
        parent.append(make('strong', '', match[3] || match[4]));
      } else if (match[5] !== undefined) {
        parent.append(make('code', '', match[5]));
      } else {
        parent.append(make('em', '', match[6] || match[7]));
      }
      position = match.index + match[0].length;
    }
    parent.append(document.createTextNode(source.slice(position)));
  };

  const renderMarkdown = (target, source) => {
    let paragraph = [];
    let list = null;
    let ordered = false;
    const flushParagraph = () => {
      if (!paragraph.length) return;
      const node = make('p', 'announcement-widget-paragraph');
      appendInline(node, paragraph.join(' '));
      target.append(node);
      paragraph = [];
    };
    const flushList = () => {
      if (list) target.append(list);
      list = null;
    };

    for (const line of String(source || '').split(/\r?\n/)) {
      const heading = line.match(/^(#{1,3})\s+(.+)$/);
      const unorderedItem = line.match(/^\s*[-*+]\s+(.+)$/);
      const orderedItem = line.match(/^\s*\d+[.)]\s+(.+)$/);
      if (heading) {
        flushParagraph();
        flushList();
        const node = make(`h${heading[1].length}`, 'announcement-widget-note-heading');
        appendInline(node, heading[2]);
        target.append(node);
      } else if (unorderedItem || orderedItem) {
        flushParagraph();
        const nextOrdered = Boolean(orderedItem);
        if (!list || ordered !== nextOrdered) {
          flushList();
          ordered = nextOrdered;
          list = make(ordered ? 'ol' : 'ul', 'announcement-widget-note-list');
        }
        const item = make('li', '');
        appendInline(item, (unorderedItem || orderedItem)[1]);
        list.append(item);
      } else if (!line.trim()) {
        flushParagraph();
        flushList();
      } else {
        flushList();
        paragraph.push(line.trim());
      }
    }
    flushParagraph();
    flushList();
  };

  host.dataset.theme = data.theme === 'dark' ? 'dark' : 'light';
  const opener = make('button', 'announcement-widget-opener', '查看版本更新');
  opener.type = 'button';
  opener.setAttribute('aria-expanded', 'false');
  opener.setAttribute('aria-label', '打开版本说明');

  const panel = make('section', 'announcement-widget-panel');
  panel.hidden = true;
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-modal', 'false');
  panel.setAttribute('aria-labelledby', 'announcement-widget-title');

  const header = make('header', 'announcement-widget-header');
  const headingGroup = make('div', 'announcement-widget-heading-group');
  if (data.version || data.date) {
    const meta = [data.version, data.date].filter(Boolean).join(' · ');
    headingGroup.append(make('p', 'announcement-widget-meta', meta));
  }
  const title = make('h2', 'announcement-widget-title', data.title || '版本更新');
  title.id = 'announcement-widget-title';
  headingGroup.append(title);
  const close = make('button', 'announcement-widget-close', '关闭');
  close.type = 'button';
  close.setAttribute('aria-label', '关闭版本说明');
  header.append(headingGroup, close);
  panel.append(header);

  if (Array.isArray(data.highlights) && data.highlights.length) {
    const highlightSection = make('section', 'announcement-widget-highlights');
    highlightSection.setAttribute('aria-label', '版本亮点');
    highlightSection.append(make('h3', 'announcement-widget-section-title', '版本亮点'));
    const list = make('ul', 'announcement-widget-highlight-list');
    for (const highlight of data.highlights) {
      list.append(make('li', '', String(highlight)));
    }
    highlightSection.append(list);
    panel.append(highlightSection);
  }

  const notesSection = make('section', 'announcement-widget-notes');
  notesSection.append(make('h3', 'announcement-widget-section-title', '完整说明'));
  const notes = make('div', 'announcement-widget-markdown');
  if (data.markdown) renderMarkdown(notes, data.markdown);
  else notes.append(make('p', 'announcement-widget-paragraph', '暂无完整说明。'));
  notesSection.append(notes);
  panel.append(notesSection);

  const detailsHref = safeHref(data.detailsUrl);
  if (detailsHref) {
    const details = make('a', 'announcement-widget-details', '查看完整版本说明');
    details.href = detailsHref;
    details.rel = 'noopener noreferrer';
    details.target = '_blank';
    panel.append(details);
  }

  host.append(opener, panel);
  const storageKey = `announcement-widget:${String(data.storageKey || 'default')}`;
  const version = String(data.versionId || '');
  const openPanel = () => {
    panel.hidden = false;
    opener.setAttribute('aria-expanded', 'true');
  };
  const closePanel = () => {
    panel.hidden = true;
    opener.setAttribute('aria-expanded', 'false');
    try {
      window.localStorage.setItem(storageKey, version);
    } catch {
      return;
    }
  };

  opener.addEventListener('click', openPanel);
  close.addEventListener('click', closePanel);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !panel.hidden) closePanel();
  });

  let wasRead = false;
  try {
    wasRead = window.localStorage.getItem(storageKey) === version;
  } catch {
    wasRead = false;
  }
  if (!wasRead) openPanel();
})();
'''


_WIDGET_CSS = r'''#announcement-widget-root {
  --announcement-bg: #ffffff;
  --announcement-text: #17231d;
  --announcement-muted: #637269;
  --announcement-border: #dce5df;
  --announcement-accent: #176b4b;
  --announcement-accent-soft: #eaf5ef;
  --announcement-shadow: 0 18px 54px rgba(12, 34, 23, 0.2);
  box-sizing: border-box;
  color: var(--announcement-text);
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 14px;
  line-height: 1.6;
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 2147483000;
}

#announcement-widget-root[data-theme="dark"] {
  --announcement-bg: #18211c;
  --announcement-text: #f2f7f3;
  --announcement-muted: #b3c0b7;
  --announcement-border: #39483e;
  --announcement-accent: #8ed4ad;
  --announcement-accent-soft: #25392d;
  --announcement-shadow: 0 18px 54px rgba(0, 0, 0, 0.48);
}

#announcement-widget-root,
#announcement-widget-root *,
#announcement-widget-root *::before,
#announcement-widget-root *::after {
  box-sizing: border-box;
}

#announcement-widget-root button,
#announcement-widget-root a {
  font: inherit;
}

#announcement-widget-root button:focus-visible,
#announcement-widget-root a:focus-visible {
  outline: 3px solid var(--announcement-accent);
  outline-offset: 3px;
}

#announcement-widget-root .announcement-widget-opener {
  background: var(--announcement-accent);
  border: 0;
  border-radius: 999px;
  box-shadow: var(--announcement-shadow);
  color: #ffffff;
  cursor: pointer;
  font-weight: 700;
  min-height: 46px;
  padding: 0 18px;
}

#announcement-widget-root[data-theme="dark"] .announcement-widget-opener {
  color: #102017;
}

#announcement-widget-root .announcement-widget-panel {
  background: var(--announcement-bg);
  border: 1px solid var(--announcement-border);
  border-radius: 18px;
  bottom: 60px;
  box-shadow: var(--announcement-shadow);
  color: var(--announcement-text);
  display: flex;
  flex-direction: column;
  max-height: min(76vh, 720px);
  overflow: hidden;
  position: absolute;
  right: 0;
  width: min(400px, calc(100vw - 32px));
}

#announcement-widget-root .announcement-widget-panel[hidden] {
  display: none;
}

#announcement-widget-root .announcement-widget-header {
  align-items: flex-start;
  border-bottom: 1px solid var(--announcement-border);
  display: flex;
  flex: 0 0 auto;
  gap: 12px;
  justify-content: space-between;
  padding: 20px 20px 16px;
}

#announcement-widget-root .announcement-widget-heading-group {
  min-width: 0;
}

#announcement-widget-root .announcement-widget-meta {
  color: var(--announcement-muted);
  font-size: 12px;
  margin: 0 0 4px;
}

#announcement-widget-root .announcement-widget-title {
  font-size: 19px;
  line-height: 1.35;
  margin: 0;
  overflow-wrap: anywhere;
}

#announcement-widget-root .announcement-widget-close {
  background: transparent;
  border: 1px solid var(--announcement-border);
  border-radius: 8px;
  color: var(--announcement-text);
  cursor: pointer;
  flex: 0 0 auto;
  font-size: 12px;
  padding: 5px 9px;
}

#announcement-widget-root .announcement-widget-highlights,
#announcement-widget-root .announcement-widget-notes {
  min-height: 0;
  overflow: auto;
  padding: 16px 20px 0;
}

#announcement-widget-root .announcement-widget-notes {
  padding-bottom: 16px;
}

#announcement-widget-root .announcement-widget-section-title {
  color: var(--announcement-muted);
  font-size: 12px;
  letter-spacing: 0.04em;
  margin: 0 0 8px;
  text-transform: uppercase;
}

#announcement-widget-root .announcement-widget-highlight-list,
#announcement-widget-root .announcement-widget-note-list {
  margin: 0;
  padding-left: 21px;
}

#announcement-widget-root .announcement-widget-highlight-list li + li,
#announcement-widget-root .announcement-widget-note-list li + li {
  margin-top: 5px;
}

#announcement-widget-root .announcement-widget-markdown {
  overflow-wrap: anywhere;
}

#announcement-widget-root .announcement-widget-paragraph {
  margin: 0 0 10px;
}

#announcement-widget-root .announcement-widget-paragraph:last-child {
  margin-bottom: 0;
}

#announcement-widget-root .announcement-widget-note-heading {
  font-size: 15px;
  line-height: 1.4;
  margin: 15px 0 7px;
}

#announcement-widget-root .announcement-widget-note-list {
  margin-bottom: 10px;
}

#announcement-widget-root .announcement-widget-note-list:last-child {
  margin-bottom: 0;
}

#announcement-widget-root .announcement-widget-markdown code {
  background: var(--announcement-accent-soft);
  border-radius: 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.9em;
  padding: 1px 4px;
}

#announcement-widget-root .announcement-widget-markdown a,
#announcement-widget-root .announcement-widget-details {
  color: var(--announcement-accent);
  text-decoration: underline;
  text-underline-offset: 2px;
}

#announcement-widget-root .announcement-widget-details {
  border-top: 1px solid var(--announcement-border);
  flex: 0 0 auto;
  font-weight: 700;
  padding: 13px 20px 17px;
}

@media (max-width: 480px) {
  #announcement-widget-root {
    bottom: 12px;
    right: 12px;
  }

  #announcement-widget-root .announcement-widget-panel {
    bottom: 58px;
    max-height: 78vh;
  }
}
'''


def build_widget_files(
    draft: Mapping[str, Any],
    markdown: str | None = None,
    highlights: Sequence[str] | str | None = None,
    details_url: str | None = None,
    theme: str = "light",
) -> dict[str, str]:
    """Return the local JavaScript, CSS, HTML example, and full notes files."""
    if not isinstance(draft, Mapping):
        raise ValueError("版本说明草稿必须是字典。")
    if theme not in {"light", "dark"}:
        raise ValueError("外观主题必须是 light 或 dark。")

    title = _draft_text(draft, "title") or "版本更新通知"
    version = _draft_text(draft, "version", "to_ref", "tag")
    release_date = _draft_text(draft, "date", "release_date")
    source_markdown = markdown
    if source_markdown is None:
        source_markdown = _draft_text(draft, "markdown", "body", "notes")
    elif not isinstance(source_markdown, str):
        raise ValueError("完整说明必须是 Markdown 文本。")
    source_markdown = source_markdown.strip()
    if not source_markdown:
        source_markdown = _draft_text(draft, "summary")

    if highlights is None:
        raw_highlights = draft.get("highlights")
        normalized_highlights = (
            _highlight_items(raw_highlights)
            if raw_highlights is not None
            else _derive_highlights(draft, source_markdown)
        )
    else:
        normalized_highlights = _highlight_items(highlights)

    if details_url is None:
        details_url = draft.get("details_url") or draft.get("docs_url")
    safe_details_url = _safe_url(details_url)

    project_key = _draft_text(draft, "project", "component", "name") or "default"
    stable_version_id = version
    if not stable_version_id:
        digest_payload = json.dumps(
            [title, source_markdown, normalized_highlights, safe_details_url],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        stable_version_id = hashlib.sha256(digest_payload.encode("utf-8")).hexdigest()[:20]

    config = {
        "title": title,
        "version": version,
        "date": release_date,
        "highlights": normalized_highlights,
        "markdown": source_markdown,
        "detailsUrl": safe_details_url,
        "theme": theme,
        "storageKey": project_key,
        "versionId": stable_version_id,
    }
    page_title = html.escape(title, quote=True)
    config_json = _safe_json(config)
    example = f'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title}</title>
  <link rel="stylesheet" href="./announcement-widget.css">
</head>
<body>
  <main>
    <h1>{page_title}</h1>
    <p>此页面用于预览公告组件。组件关闭后会记住当前版本的已读状态。</p>
  </main>
  <div id="announcement-widget-root"></div>
  <script id="announcement-widget-data" type="application/json">{config_json}</script>
  <script src="./announcement-widget.js" defer></script>
</body>
</html>
'''

    document_markdown = source_markdown
    first_line = document_markdown.splitlines()[0].strip() if document_markdown else ""
    heading_text = re.sub(r"^#{1,6}\s+", "", first_line).strip()
    if heading_text != title:
        document_markdown = f"# {title}\n\n{document_markdown}" if document_markdown else f"# {title}\n"
    full_notes = document_markdown.rstrip() + "\n"

    return {
        "announcement-widget.js": _WIDGET_JS,
        "announcement-widget.css": _WIDGET_CSS,
        "example.html": example,
        "full-notes.md": full_notes,
    }


def build_widget_archive(
    draft: Mapping[str, Any],
    markdown: str | None = None,
    highlights: Sequence[str] | str | None = None,
    details_url: str | None = None,
    theme: str = "light",
) -> tuple[bytes, str]:
    """Build a ZIP archive containing all files needed for local integration."""
    files = build_widget_files(
        draft,
        markdown=markdown,
        highlights=highlights,
        details_url=details_url,
        theme=theme,
    )
    version = _draft_text(draft, "version", "to_ref", "tag") if isinstance(draft, Mapping) else ""
    stem = _FILENAME_CHARS.sub("-", version or "release-notes").strip("-._") or "release-notes"
    filename = f"announcement-widget-{stem[:64]}.zip"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path, content in files.items():
            bundle.writestr(path, content)
    return archive.getvalue(), filename
