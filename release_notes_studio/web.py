"""Local web interfaces for release notes and upgrade guides."""

from __future__ import annotations

import json
import hashlib
import re
import subprocess
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .changelog import parse_changelog, read_changelog, update_changelog, write_changelog
from .commit_picker import list_candidates, resolve_selected_commits
from .reference_links import normalize_reference_links
from .audience_variants import merge_variant_edits
from .core import (
    classify_commits,
    collect_commits,
    filter_commits_by_paths,
    group_changed_files,
    render_audience_views,
    render_markdown as render_changes_markdown,
)
from .release_draft import (
    generate_release_draft,
    load_draft as load_saved_release_draft,
    render_markdown as render_release_markdown,
    save_draft as save_release_draft,
)
from .release_draft_diff import compare_markdown, render_markdown_diff
from .commit_range_draft import (
    apply_edits as apply_commit_range_draft_edits,
    read_draft as read_commit_range_draft,
    read_new_commits,
    read_unmatched_commits,
    render_markdown as render_commit_range_draft_markdown,
    resolve_commit_hash,
)
from .commit_range_draft.core import entry_covers_commit as _entry_covers_commit
from .announcement_widget import build_widget_archive, build_widget_files
from .release_checklist import initialize_items, pending_count, preview_items
from .github_release_publish import create_release, local_tags, repository_from_remote
from .upgrade_guide import (
    generate_upgrade_guide,
    list_versions,
    normalize_manual_guide,
    render_manual_guide,
    render_markdown,
)
from .illustrated_bundle import build_bundle, load_draft, read_asset, remove_asset, save_asset, save_draft
from .version_timeline import timeline_entries
from .tag_compare import compare_refs, list_refs
from .version_compare import compare_saved_versions, render_markdown as render_version_comparison
from .contributor_credits.core import (
    list_contributors,
    render_markdown as render_contributor_credits,
    resolve_selected_contributors,
    summarize_contributors,
)
from .component_overview import build_overview, load_component_draft


_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>升级指南工作台</title>
  <style>
    :root { color-scheme: light; font: 16px/1.6 system-ui, -apple-system, "Microsoft YaHei", sans-serif; color: #18212b; background: #f4f6f8; }
    * { box-sizing: border-box; }
    body { margin: 0; }
    main { width: min(1040px, calc(100% - 32px)); margin: 48px auto; }
    h1 { margin: 0 0 6px; font-size: 30px; }
    .intro { margin: 0 0 24px; color: #536170; }
    .panel, .result { background: white; border: 1px solid #dce2e8; border-radius: 12px; padding: 22px; box-shadow: 0 4px 18px #15202b0a; }
    .fields { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    label { display: block; font-weight: 650; }
    input { width: 100%; margin-top: 6px; padding: 10px 12px; border: 1px solid #b9c3ce; border-radius: 7px; background: #fff; color: inherit; font: inherit; }
    select { width: 100%; margin-top: 6px; padding: 10px 12px; border: 1px solid #b9c3ce; border-radius: 7px; background: #fff; color: inherit; font: inherit; }
    button { padding: 9px 14px; border: 0; border-radius: 7px; background: #155eef; color: white; font: inherit; font-weight: 650; cursor: pointer; }
    button.secondary { border: 1px solid #c7d0da; background: white; color: #22303e; }
    button:disabled { opacity: .55; cursor: wait; }
    .actions { display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap; }
    #status { min-height: 1.6em; margin: 10px 0 0; color: #526170; }
    #status.error { color: #b42318; }
    .result { margin-top: 20px; }
    .result h2 { margin: 0 0 14px; font-size: 22px; }
    .result h3 { margin: 22px 0 6px; font-size: 18px; }
    .result h4 { margin: 16px 0 6px; font-size: 16px; }
    .result ul { margin: 0; padding-left: 22px; }
    .result li + li { margin-top: 6px; }
    .editor { margin-top: 20px; }
    .editor label { margin-top: 12px; }
    .editor textarea { width: 100%; min-height: 250px; margin-top: 6px; padding: 12px; border: 1px solid #b9c3ce; border-radius: 7px; color: inherit; background: white; font: 14px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace; }
    .markdown-preview { margin-top: 18px; padding: 18px; border: 1px solid #dce2e8; border-radius: 8px; background: #fbfcfd; }
    .markdown-preview h1, .markdown-preview h2, .markdown-preview h3, .markdown-preview h4, .markdown-preview h5, .markdown-preview h6 { margin: 14px 0 6px; }
    .markdown-preview h1:first-child, .markdown-preview h2:first-child, .markdown-preview h3:first-child { margin-top: 0; }
    .markdown-preview p { margin: 8px 0; }
    .history { margin-top: 20px; }
    .history-filters { display: grid; grid-template-columns: 1fr 1fr auto; gap: 12px; align-items: end; margin-bottom: 14px; }
    .history-entry { border-top: 1px solid #e2e7ec; padding: 12px 0; }
    .history-entry h3 { margin: 0 0 4px; }
    .history-entry pre { margin: 6px 0 0; }
    details { margin-top: 24px; border-top: 1px solid #e2e7ec; padding-top: 12px; }
    summary { cursor: pointer; font-weight: 650; }
    pre { overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font: 14px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace; }
    [hidden] { display: none !important; }
    @media (max-width: 620px) { main { margin: 24px auto; } .fields, .history-filters { grid-template-columns: 1fr; gap: 10px; } .panel, .result { padding: 16px; } }
  </style>
</head>
<body>
  <main>
    <h1>升级指南工作台</h1>
    <p class="intro">选择两个 Git 版本，为发布说明整理新增功能、变化内容和升级注意事项。</p>
    <p class="intro"><a href="/">返回发布说明工作台</a></p>
    <section class="panel" aria-label="版本范围">
      <div class="fields">
        <label for="from-ref">起始版本
          <input id="from-ref" list="from-options" placeholder="选择标签或输入提交哈希" disabled>
          <datalist id="from-options"></datalist>
        </label>
        <label for="to-ref">目标版本
          <input id="to-ref" list="to-options" placeholder="选择标签或输入提交哈希" disabled>
          <datalist id="to-options"></datalist>
        </label>
      </div>
      <div class="actions"><button id="generate" disabled>生成升级指南</button></div>
      <p id="status" role="status" aria-live="polite">正在读取本地 Git 标签和分支…</p>
    </section>
    <section id="result" class="result" hidden aria-live="polite">
      <h2 id="guide-title"></h2>
      <div id="sections"></div>
      <section class="editor" aria-label="编辑升级指南">
        <h2>编辑升级指南</h2>
        <label for="guide-markdown">Markdown 正文</label>
        <textarea id="guide-markdown" spellcheck="false"></textarea>
        <div id="guide-preview" class="markdown-preview" aria-label="升级指南预览"></div>
        <div class="actions">
          <button id="copy" class="secondary">复制 Markdown</button>
          <button id="download-button" class="secondary">导出 Markdown</button>
        </div>
      </section>
    </section>
    <section class="result history" aria-label="现有 CHANGELOG">
      <h2>现有 CHANGELOG.md</h2>
      <p id="changelog-path"></p>
      <div class="history-filters" aria-label="筛选 CHANGELOG 历史">
        <label for="changelog-version-filter">版本
          <select id="changelog-version-filter"><option value="">全部版本</option></select>
        </label>
        <label for="changelog-section-filter">章节
          <select id="changelog-section-filter"><option value="">全部章节</option></select>
        </label>
        <button id="changelog-filter-reset" class="secondary" type="button">重置筛选</button>
      </div>
      <div id="changelog-history"></div>
    </section>
  </main>
  <script>
    const fromSelect = document.querySelector('#from-ref');
    const toSelect = document.querySelector('#to-ref');
    const generateButton = document.querySelector('#generate');
    const status = document.querySelector('#status');
    const guideMarkdown = document.querySelector('#guide-markdown');
    let currentTitle = '升级指南';

    function setStatus(message, isError = false) {
      status.textContent = message;
      status.classList.toggle('error', isError);
    }

    async function loadVersions() {
      try {
        const response = await fetch('/api/versions');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '读取 Git 版本失败');
        const versions = data.versions || [];
        const fromOptions = document.querySelector('#from-options');
        const toOptions = document.querySelector('#to-options');
        for (const datalist of [fromOptions, toOptions]) {
          datalist.replaceChildren(...versions.map(item => {
            const option = document.createElement('option');
            option.value = item.ref;
            option.label = item.label;
            return option;
          }));
        }
        fromSelect.disabled = false;
        toSelect.disabled = false;
        if (versions.length > 1) {
          fromSelect.value = versions[1].ref;
          toSelect.value = versions[0].ref;
        } else if (versions.length === 1) {
          fromSelect.value = versions[0].ref;
          toSelect.value = versions[0].ref;
        }
        generateButton.disabled = false;
        setStatus(versions.length ? '请选择标签或提交；也可以直接输入完整或简短提交哈希。' : '请输入仓库中的两个 Git 标签或提交哈希。');
      } catch (error) {
        setStatus(error.message || '读取 Git 版本失败。', true);
      }
    }

    function appendInlineCode(parent, text) {
      for (const part of text.split(/(`[^`]+`)/g)) {
        if (part.startsWith('`') && part.endsWith('`')) {
          const code = document.createElement('code');
          code.textContent = part.slice(1, -1);
          parent.append(code);
        } else {
          parent.append(document.createTextNode(part));
        }
      }
    }

    function renderGuidePreview() {
      const root = document.querySelector('#guide-preview');
      root.replaceChildren();
      let list = null;
      let paragraph = [];

      function flushParagraph() {
        if (!paragraph.length) return;
        const element = document.createElement('p');
        appendInlineCode(element, paragraph.join(' '));
        root.append(element);
        paragraph = [];
      }

      for (const line of guideMarkdown.value.split('\n')) {
        const heading = line.match(/^(#{1,6})\s+(.+)$/);
        const bullet = line.match(/^\s*[-*+]\s+(.+)$/);
        if (heading) {
          flushParagraph();
          list = null;
          const element = document.createElement(`h${heading[1].length}`);
          appendInlineCode(element, heading[2]);
          root.append(element);
        } else if (bullet) {
          flushParagraph();
          if (!list) {
            list = document.createElement('ul');
            root.append(list);
          }
          const item = document.createElement('li');
          appendInlineCode(item, bullet[1]);
          list.append(item);
        } else if (!line.trim()) {
          flushParagraph();
          list = null;
        } else {
          list = null;
          paragraph.push(line.trim());
        }
      }
      flushParagraph();
    }

    function renderGuide(guide, markdown) {
      document.querySelector('#guide-title').textContent = guide.title || `${guide.project || '项目'}升级指南`;
      const sectionRoot = document.querySelector('#sections');
      sectionRoot.replaceChildren();
      const versions = guide.versions?.length ? guide.versions : [{
        name: `${guide.from_ref} → ${guide.to_ref}`,
        sections: guide.sections,
      }];
      for (const version of versions) {
        const versionSection = document.createElement('section');
        const heading = document.createElement('h3');
        heading.textContent = version.name;
        versionSection.append(heading);
        if (version.from_ref && version.to_ref) {
          const path = document.createElement('p');
          path.textContent = `升级路径：${version.from_ref} → ${version.to_ref}`;
          versionSection.append(path);
        }
        for (const title of ['新增功能', '变化内容', '升级注意事项']) {
          const subsection = document.createElement('h4');
          subsection.textContent = title;
          versionSection.append(subsection);
          const entries = version.sections?.[title] || [];
          if (entries.length === 0) {
            const paragraph = document.createElement('p');
            paragraph.textContent = '本版本区间内暂无相关内容。';
            versionSection.append(paragraph);
            continue;
          }
          const list = document.createElement('ul');
          for (const entry of entries) {
            const item = document.createElement('li');
            item.textContent = entry;
            list.append(item);
          }
          versionSection.append(list);
        }
        sectionRoot.append(versionSection);
      }
      currentTitle = (guide.title || `${guide.project || '升级指南'}升级指南`).replace(/[\\/:*?"<>|\s]+/g, '-') || '升级指南';
      guideMarkdown.value = markdown;
      renderGuidePreview();
      document.querySelector('#result').hidden = false;
    }

    let changelogEntries = [];

    function changelogEntrySections(body) {
      const lines = body.split(/\r?\n/);
      const headings = [];
      for (let index = 0; index < lines.length; index += 1) {
        const match = lines[index].match(/^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$/);
        if (match) {
          headings.push({ line: index, level: match[1].length, title: match[2].trim() });
        }
      }
      if (headings.length === 0) {
        const content = body.trim();
        return content ? [{ title: '正文', content }] : [];
      }

      const sections = [];
      const introduction = lines.slice(0, headings[0].line).join('\n').trim();
      if (introduction) sections.push({ title: '其他内容', content: introduction });
      for (const heading of headings) {
        const nextHeading = headings.find(
          (candidate) => candidate.line > heading.line && candidate.level <= heading.level
        );
        const end = nextHeading ? nextHeading.line : lines.length;
        sections.push({
          title: heading.title,
          content: lines.slice(heading.line, end).join('\n').trim()
        });
      }
      return sections;
    }

    function renderChangelogHistory() {
      const root = document.querySelector('#changelog-history');
      root.replaceChildren();
      if (changelogEntries.length === 0) {
        const empty = document.createElement('p');
        empty.textContent = '尚无可识别的历史版本记录。';
        root.append(empty);
        return;
      }
      const selectedVersion = document.querySelector('#changelog-version-filter').value;
      const selectedSection = document.querySelector('#changelog-section-filter').value;
      const matchingEntries = changelogEntries.flatMap((entry) => {
        const version = entry.version || entry.heading;
        if (selectedVersion && version !== selectedVersion) return [];
        const sections = changelogEntrySections(entry.body || '');
        if (selectedSection) {
          const selectedSections = sections.filter((section) => section.title === selectedSection);
          if (selectedSections.length === 0) return [];
          return [{ entry, body: selectedSections.map((section) => section.content).join('\n\n') }];
        }
        return [{ entry, body: entry.body || '' }];
      });
      if (matchingEntries.length === 0) {
        const empty = document.createElement('p');
        empty.textContent = '没有符合当前筛选条件的 CHANGELOG 记录。';
        root.append(empty);
        return;
      }
      for (const { entry, body: content } of matchingEntries) {
        const section = document.createElement('details');
        section.className = 'history-entry';
        const summary = document.createElement('summary');
        summary.textContent = [entry.version || entry.heading, entry.date].filter(Boolean).join(' · ');
        const body = document.createElement('pre');
        body.textContent = content;
        section.append(summary, body);
        root.append(section);
      }
    }

    function renderChangelog(data) {
      document.querySelector('#changelog-path').textContent = `文件：${data.path}`;
      changelogEntries = data.entries || [];
      const versionFilter = document.querySelector('#changelog-version-filter');
      const sectionFilter = document.querySelector('#changelog-section-filter');
      versionFilter.replaceChildren(new Option('全部版本', ''));
      sectionFilter.replaceChildren(new Option('全部章节', ''));

      const versions = [...new Set(changelogEntries.map((entry) => entry.version || entry.heading).filter(Boolean))];
      const sectionTitles = [...new Set(changelogEntries.flatMap((entry) =>
        changelogEntrySections(entry.body || '').map((section) => section.title)
      ))];
      for (const version of versions) versionFilter.add(new Option(version, version));
      for (const title of sectionTitles) sectionFilter.add(new Option(title, title));
      renderChangelogHistory();
    }

    document.querySelector('#changelog-version-filter').addEventListener('change', renderChangelogHistory);
    document.querySelector('#changelog-section-filter').addEventListener('change', renderChangelogHistory);
    document.querySelector('#changelog-filter-reset').addEventListener('click', () => {
      document.querySelector('#changelog-version-filter').value = '';
      document.querySelector('#changelog-section-filter').value = '';
      renderChangelogHistory();
    });

    generateButton.addEventListener('click', async () => {
      generateButton.disabled = true;
      setStatus('正在分析两个版本之间的 Git 变更…');
      try {
        const response = await fetch('/api/guide', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ from_ref: fromSelect.value, to_ref: toSelect.value })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '生成升级指南失败');
        renderGuide(data.guide, data.markdown);
        setStatus('升级指南已生成，可以复制或导出 Markdown。');
      } catch (error) {
        setStatus(error.message || '生成升级指南失败。', true);
      } finally {
        generateButton.disabled = false;
      }
    });

    document.querySelector('#copy').addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(guideMarkdown.value);
        setStatus('Markdown 已复制到剪贴板。');
      } catch (_) {
        setStatus('无法访问剪贴板，请从编辑区手动复制。', true);
      }
    });

    document.querySelector('#download-button').addEventListener('click', () => {
      const blob = new Blob([guideMarkdown.value], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${currentTitle}.md`;
      link.click();
      URL.revokeObjectURL(url);
    });

    guideMarkdown.addEventListener('input', renderGuidePreview);

    async function loadChangelog() {
      try {
        const response = await fetch('/api/changelog');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '读取 CHANGELOG.md 失败');
        renderChangelog(data);
      } catch (error) {
        document.querySelector('#changelog-history').textContent = error.message || '读取 CHANGELOG.md 失败。';
      }
    }

    loadVersions();
    loadChangelog();
  </script>
</body>
</html>
"""


def _normalize_version(version: str) -> str:
    normalized = version.strip()
    if normalized.lower().startswith("v"):
        normalized = normalized[1:]
    return normalized.casefold()


def _version_options(repo_path: Path) -> list[dict[str, str]]:
    versions = list_versions(str(repo_path))
    options = []
    for item in versions:
        if isinstance(item, dict):
            ref = str(item.get("ref") or item.get("name") or "")
            name = str(item.get("name") or ref)
            kind = str(item.get("type") or "提交")
            short_commit = str(item.get("commit") or "")[:7]
            subject = str(item.get("subject") or "")
            kind_label = {"tag": "标签", "branch": "分支", "commit": "提交"}.get(kind, kind)
            label = f"{kind_label} · {name}"
            if short_commit and kind != "commit" and name != short_commit:
                label += f"（{short_commit}）"
            if subject and subject not in name:
                label += f" — {subject}"
        else:
            ref = str(item)
            label = ref
        if ref:
            options.append({"ref": ref, "label": label})
    return options


def _release_guide_draft_path(repository: Path, from_ref: str, to_ref: str) -> Path:
    """Return the repository-local file for a release range's manual guide."""
    range_key = f"{from_ref}\0{to_ref}".encode("utf-8")
    filename = hashlib.sha256(range_key).hexdigest()[:20] + ".json"
    return repository / ".release-notes-studio" / "release-drafts" / filename


def _canonical_release_draft_paths(paths: object) -> tuple[str, ...]:
    if not isinstance(paths, (list, tuple)) or any(not isinstance(path, str) for path in paths):
        raise ValueError("目录筛选路径格式无效。")
    canonical_paths = {path.rstrip("/") for path in paths}
    if "" in canonical_paths:
        raise ValueError("目录筛选路径不能为空。")
    return tuple(sorted(canonical_paths))


def _saved_release_draft_path(
    repository: Path,
    from_ref: str,
    to_ref: str,
    paths: list[str] | tuple[str, ...] = (),
) -> Path:
    guide_path = _release_guide_draft_path(repository, from_ref, to_ref)
    canonical_paths = _canonical_release_draft_paths(paths)
    if not canonical_paths:
        return guide_path.with_name(f"{guide_path.stem}-release.json")
    scope_key = hashlib.sha256(
        json.dumps(canonical_paths, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    return guide_path.with_name(f"{guide_path.stem}-{scope_key}-release.json")


def _saved_release_draft_entries(repository: Path) -> list[dict[str, str]]:
    storage_root = repository / ".release-notes-studio"
    draft_directory = storage_root / "release-drafts"
    if storage_root.is_symlink() or draft_directory.is_symlink():
        raise ValueError("Release 草稿目录不能通过符号链接读取。")
    if not draft_directory.is_dir():
        return []

    entries = []
    for draft_path in draft_directory.glob("*-release.json"):
        if draft_path.is_symlink() or not draft_path.is_file():
            continue
        try:
            draft = load_saved_release_draft(draft_path)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
        from_ref = draft["from_ref"].strip()
        to_ref = draft["to_ref"].strip()
        if (
            not from_ref
            or not to_ref
            or _saved_release_draft_path(repository, from_ref, to_ref) != draft_path
        ):
            continue
        audience = draft["audience"]
        audience_name = "普通读者精简版" if audience == "user" else "维护者完整版"
        entries.append({
            "from_ref": from_ref,
            "to_ref": to_ref,
            "audience": audience,
            "label": f"{from_ref} → {to_ref}（{audience_name}）",
        })
    return sorted(entries, key=lambda entry: (entry["to_ref"].casefold(), entry["from_ref"].casefold()))


def _overview_source_paths(repository: Path) -> list[Path]:
    """查找仓库中已经保存的版本草稿，排除工作台自身的文档文件。"""

    roots = (
        repository / ".release-notes-studio" / "release-drafts",
        repository / ".release-notes-studio" / "drafts",
        repository / "release-drafts",
        repository / "release-notes",
        repository / "drafts",
    )
    paths: set[Path] = set()
    suffixes = {".md", ".markdown", ".json"}
    for root in roots:
        if not root.is_dir():
            continue
        paths.update(
            path
            for path in root.rglob("*")
            if path.is_file() and path.suffix.casefold() in suffixes
        )

    # CLI 的 --output 常用于仓库根目录；只把名称明显表示草稿/发布说明的
    # 文件加入列表，避免 README、CHANGELOG 等项目文档出现在选择器中。
    for path in repository.iterdir():
        if not path.is_file() or path.suffix.casefold() not in suffixes:
            continue
        lowered = path.name.casefold()
        # 根目录的发布校验记录可能含有版本号和列表，但它不是可供合并的组件草稿。
        if "validation" in lowered:
            continue
        if lowered in {"readme.md", "changelog.md", "contributing.md", "license.md"}:
            continue
        if any(token in lowered for token in ("release", "draft", "版本", "发布")):
            paths.add(path)
    return sorted(paths, key=lambda item: str(item).casefold())


def _overview_source_entry(repository: Path, path: Path) -> dict[str, object] | None:
    """读取一个草稿的可展示元数据；无版本内容的升级指南会被忽略。"""

    try:
        draft = load_component_draft(path)
    except (OSError, ValueError, json.JSONDecodeError, UnicodeError):
        return None
    body = str(draft.get("body") or "").strip()
    sections = draft.get("sections") or {}
    item_count = int(draft.get("item_count") or 0)
    version = str(draft.get("version") or "").strip()
    # .release-notes-studio/release-drafts 也可能包含升级指南 JSON；它没有
    # 组件版本和发布条目，不应混入组件总览选择器。
    if not version or (item_count == 0 and not body):
        return None
    try:
        relative = str(path.resolve().relative_to(repository.resolve()))
    except ValueError:
        relative = str(path)
    return {
        "source": str(path.resolve()),
        "path": relative,
        "component": str(draft.get("component") or path.stem).strip() or path.stem,
        "version": version,
        "date": str(draft.get("date") or draft.get("release_date") or "").strip(),
        "release_date": str(draft.get("release_date") or draft.get("date") or "").strip(),
        "summary": str(draft.get("summary") or "").strip(),
        "item_count": item_count,
        "sections": sections,
        "links": draft.get("links") or [],
    }


def _resolve_checklist_items(
    repository: Path,
    from_tag: str,
    to_tag: str,
    items: list[dict],
) -> list[dict]:
    """Validate checklist Git entries against the current range and keep UI state."""
    candidates = list_candidates(repository, from_tag, to_tag)
    resolved = resolve_selected_commits(candidates, items)
    submitted_by_hash = {
        str(item.get("hash", "")).strip(): item
        for item in items
        if not item.get("manual") and str(item.get("hash", "")).strip()
    }

    for commit in resolved:
        if commit.get("manual"):
            continue
        submitted = submitted_by_hash[str(commit["hash"])]
        for field in ("id", "summary", "checked", "included"):
            if field in submitted:
                commit[field] = submitted[field]
        if "summary" in commit and not isinstance(commit["summary"], str):
            raise ValueError("发布条目摘要必须是文本。")
    return resolved


def _resolve_release_items(
    candidates: list[dict],
    submitted_items: list[dict],
) -> list[dict]:
    """Validate selected sources while preserving submitted order and editorial data."""
    candidate_by_hash = {
        str(candidate.get("hash", "")): candidate
        for candidate in candidates
        if candidate.get("hash")
    }
    claimed_hashes: set[str] = set()
    resolved: list[dict] = []

    def apply_editorial_fields(commit: dict, submitted: dict) -> None:
        for field in ("subject", "body", "category"):
            if field in submitted:
                if not isinstance(submitted[field], str):
                    raise ValueError(f"提交的 {field} 字段必须是字符串。")
                commit[field] = submitted[field]
        if "references" in submitted:
            commit["references"] = normalize_reference_links(submitted["references"])
        if "breaking_change" in submitted:
            if not isinstance(submitted["breaking_change"], bool):
                raise ValueError("破坏性变更标记必须是布尔值。")
            commit["breaking_change"] = submitted["breaking_change"]
        if "migration_steps" in submitted:
            if not isinstance(submitted["migration_steps"], str):
                raise ValueError("迁移步骤必须是文本。")
            commit["migration_steps"] = submitted["migration_steps"]
        if "user_included" in submitted:
            if not isinstance(submitted["user_included"], bool):
                raise ValueError("用户版收录标记必须是布尔值。")
            commit["user_included"] = submitted["user_included"]
        if commit.get("breaking_change") is True or str(commit.get("migration_steps") or "").strip():
            commit["user_included"] = True

    for submitted in submitted_items:
        if not isinstance(submitted, dict):
            raise ValueError("提交列表格式无效。")
        if submitted.get("manual"):
            manual = dict(submitted)
            manual["references"] = normalize_reference_links(manual.get("references"))
            apply_editorial_fields(manual, submitted)
            resolved.append(manual)
            continue

        commit_hash = str(submitted.get("hash", "")).strip()
        if not commit_hash:
            raise ValueError("提交缺少 Git 哈希，请重新加载候选提交。")
        if "source_hashes" not in submitted:
            source_hashes = [commit_hash]
            source_metadata: list[dict] | None = None
        else:
            source_hashes_value = submitted.get("source_hashes")
            source_metadata_value = submitted.get("source_metadata")
            if (
                not isinstance(source_hashes_value, list)
                or not source_hashes_value
                or any(not isinstance(source_hash, str) or not source_hash.strip() for source_hash in source_hashes_value)
            ):
                raise ValueError("合并条目的来源提交格式无效。")
            source_hashes = [source_hash.strip() for source_hash in source_hashes_value]
            if len(set(source_hashes)) != len(source_hashes):
                raise ValueError("合并条目不能重复包含来源提交。")
            if source_hashes[0] != commit_hash:
                raise ValueError("合并条目的 Git 哈希必须与首个来源提交一致。")
            if (
                not isinstance(source_metadata_value, list)
                or len(source_metadata_value) != len(source_hashes)
                or any(not isinstance(metadata, dict) for metadata in source_metadata_value)
            ):
                raise ValueError("合并条目的来源编辑信息格式无效。")
            if [str(metadata.get("hash", "")).strip() for metadata in source_metadata_value] != source_hashes:
                raise ValueError("合并条目的来源编辑信息顺序必须与来源提交一致。")

            source_metadata = []
            for metadata in source_metadata_value:
                normalized_metadata = {"hash": str(metadata["hash"]).strip()}
                for field in ("breaking_change", "user_included"):
                    if field in metadata:
                        if not isinstance(metadata[field], bool):
                            label = "破坏性变更" if field == "breaking_change" else "用户版收录"
                            raise ValueError(f"{label}标记必须是布尔值。")
                        normalized_metadata[field] = metadata[field]
                if "migration_steps" in metadata:
                    if not isinstance(metadata["migration_steps"], str):
                        raise ValueError("迁移步骤必须是文本。")
                    normalized_metadata["migration_steps"] = metadata["migration_steps"]
                if "references" in metadata:
                    normalized_metadata["references"] = normalize_reference_links(metadata["references"])
                source_metadata.append(normalized_metadata)

        if any(source_hash not in candidate_by_hash for source_hash in source_hashes):
            raise ValueError("所选提交已不在当前版本范围内，请重新加载候选提交。")
        if any(source_hash in claimed_hashes for source_hash in source_hashes):
            raise ValueError("同一来源提交不能在多个发布条目中重复使用。")

        commit = dict(candidate_by_hash[commit_hash])
        source_breaking_change = False
        source_migration_steps: list[str] = []
        if source_metadata is not None:
            commit["source_hashes"] = source_hashes
            commit["source_metadata"] = source_metadata
            source_breaking_change = any(
                metadata.get("breaking_change") is True for metadata in source_metadata
            )
            source_migration_steps = [
                metadata["migration_steps"].strip()
                for metadata in source_metadata
                if str(metadata.get("migration_steps") or "").strip()
            ]
            if source_migration_steps:
                commit["migration_steps"] = "\n".join(source_migration_steps)
            commit["breaking_change"] = source_breaking_change
            commit["user_included"] = any(
                metadata.get("user_included", True) is True for metadata in source_metadata
            )
            references = []
            seen_references: set[tuple[str, str]] = set()
            for metadata in source_metadata:
                for reference in metadata.get("references", []):
                    identity = (reference["title"], reference["url"])
                    if identity not in seen_references:
                        seen_references.add(identity)
                        references.append(reference)
            commit["references"] = references

        apply_editorial_fields(commit, submitted)
        if source_metadata is not None:
            commit["breaking_change"] = (
                source_breaking_change or commit.get("breaking_change") is True
            )
            if source_migration_steps:
                source_steps = set(source_migration_steps)
                additional_steps = [
                    step.strip()
                    for step in str(commit.get("migration_steps") or "").splitlines()
                    if step.strip() and step.strip() not in source_steps
                ]
                commit["migration_steps"] = "\n".join(
                    [*source_migration_steps, *additional_steps]
                )
            if (
                commit.get("breaking_change") is True
                or str(commit.get("migration_steps") or "").strip()
            ):
                commit["user_included"] = True
        claimed_hashes.update(source_hashes)
        resolved.append(commit)

    return resolved


def _handler(repo_path: Path) -> type[BaseHTTPRequestHandler]:
    class ReleaseNotesHandler(BaseHTTPRequestHandler):
        def _repo_for(self, supplied: object = None) -> Path:
            path = Path(str(supplied or repo_path)).expanduser().resolve()
            if not path.is_dir():
                raise ValueError(f"仓库目录不存在：{path}")
            return path

        def _send_json(self, status_code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        @staticmethod
        def _announcement_widget_preview_html(files: dict[str, str]) -> str:
            def lookup(path: str) -> str | None:
                normalized = path.replace("\\", "/").split("?", 1)[0].split("#", 1)[0].lstrip("./")
                if normalized in files:
                    return files[normalized]
                basename = normalized.rsplit("/", 1)[-1].lower()
                return next((content for name, content in files.items() if name.rsplit("/", 1)[-1].lower() == basename), None)

            html_files = [
                (name, content) for name, content in files.items()
                if name.lower().endswith(".html")
            ]
            preferred = next(
                (
                    item for item in html_files
                    if Path(item[0]).name.lower() in {"preview.html", "index.html", "demo.html"}
                ),
                html_files[0] if html_files else None,
            )
            if preferred:
                document = preferred[1]

                def inline_stylesheet(match: re.Match[str]) -> str:
                    resource = lookup(match.group(1))
                    return f"<style>{resource}</style>" if resource is not None else ""

                def inline_script(match: re.Match[str]) -> str:
                    resource = lookup(match.group(1))
                    return f"<script>{resource}</script>" if resource is not None else ""

                document = re.sub(
                    r"<link\b(?=[^>]*\brel\s*=\s*['\"]stylesheet['\"])[^>]*\bhref\s*=\s*['\"]([^'\"]+)['\"][^>]*>",
                    inline_stylesheet,
                    document,
                    flags=re.IGNORECASE,
                )
                document = re.sub(
                    r"<script\b[^>]*\bsrc\s*=\s*['\"]([^'\"]+)['\"][^>]*>\s*</script\s*>",
                    inline_script,
                    document,
                    flags=re.IGNORECASE,
                )
                csp = (
                    '<meta http-equiv="Content-Security-Policy" '
                    'content="default-src \'none\'; img-src data: blob:; '
                    'style-src \'unsafe-inline\' data:; script-src \'unsafe-inline\'; '
                    'font-src data:; connect-src \'none\';">'
                )
                if re.search(r"<head\b[^>]*>", document, flags=re.IGNORECASE):
                    document = re.sub(r"(<head\b[^>]*>)", rf"\1{csp}", document, count=1, flags=re.IGNORECASE)
                else:
                    document = f"<!doctype html><html><head>{csp}</head><body>{document}</body></html>"
                return document

            styles = "\n".join(content for name, content in files.items() if name.lower().endswith(".css"))
            scripts = "\n".join(content for name, content in files.items() if name.lower().endswith(".js"))
            if not styles and not scripts:
                raise ValueError("公告组件文件中没有可用于预览的 HTML、CSS 或 JavaScript。")
            csp = (
                '<meta http-equiv="Content-Security-Policy" '
                'content="default-src \'none\'; img-src data: blob:; '
                'style-src \'unsafe-inline\' data:; script-src \'unsafe-inline\'; '
                'font-src data:; connect-src \'none\';">'
            )
            return (
                "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                f"{csp}<style>{styles}</style><title>公告组件预览</title></head>"
                f"<body><div id=\"announcement-widget\"></div><script>{scripts}</script></body></html>"
            )

        @staticmethod
        def _announcement_widget_options(payload: dict) -> tuple[dict, str, object, str, str]:
            draft = payload.get("draft")
            markdown = payload.get("markdown", "")
            highlights = payload.get("highlights", [])
            details_url = payload.get("details_url", "")
            theme = payload.get("theme", "light")
            if not isinstance(draft, dict):
                raise ValueError("请先生成 Release 草稿，再预览或导出公告组件。")
            if not isinstance(markdown, str):
                raise ValueError("Release Markdown 必须是文本。")
            if isinstance(highlights, str):
                highlights = [line.strip() for line in highlights.splitlines() if line.strip()]
            elif not isinstance(highlights, list) or any(not isinstance(item, str) for item in highlights):
                raise ValueError("重点内容请按行填写，或提供文本列表。")
            if not isinstance(details_url, str):
                raise ValueError("详情链接必须是文本。")
            if not isinstance(theme, str):
                raise ValueError("主题格式无效。")
            return draft, markdown, highlights, details_url.strip(), theme

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if path == "/":
                body = (Path(__file__).parent / "static" / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/upgrade":
                body = _PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/commit-range-draft":
                body = (Path(__file__).parent / "static" / "commit_range_draft.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/timeline":
                body = (Path(__file__).parent / "static" / "timeline.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/overview":
                body = (Path(__file__).parent / "static" / "overview.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/timeline":
                try:
                    entries = timeline_entries(repo_path)
                    entries = [
                        {**entry, "tag": entry["tag_name"] or entry["tag_ref"]}
                        for entry in entries
                    ]
                    self._send_json(200, {"entries": entries})
                except (OSError, subprocess.CalledProcessError, ValueError) as error:
                    self._send_json(400, {"error": str(error) or "读取版本时间线失败。"})
                return
            if path in {"/api/overview/sources", "/api/component-overview/sources"}:
                try:
                    query = parse_qs(parsed.query)
                    repository = self._repo_for(query.get("repo", [None])[0])
                    entries = [
                        entry
                        for source_path in _overview_source_paths(repository)
                        if (entry := _overview_source_entry(repository, source_path)) is not None
                    ]
                    self._send_json(200, {"sources": entries, "drafts": entries})
                except (OSError, ValueError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            if path == "/api/config":
                self._send_json(200, {"repo": str(repo_path)})
                return
            if path == "/api/release-draft/list":
                try:
                    query = parse_qs(parsed.query)
                    repository = self._repo_for(query.get("repo", [None])[0])
                    self._send_json(200, {"drafts": _saved_release_draft_entries(repository)})
                except (OSError, ValueError) as error:
                    self._send_json(400, {"error": str(error) or "读取 Release 草稿列表失败。"})
                return
            if path == "/api/release-draft/saved":
                try:
                    query = parse_qs(parsed.query, keep_blank_values=True)
                    repository = self._repo_for(query.get("repo", [None])[0])
                    from_ref = query.get("from_tag", [""])[0].strip()
                    to_ref = query.get("to_tag", [""])[0].strip()
                    if not from_ref or not to_ref:
                        raise ValueError("请先选择起始版本和目标版本。")
                    paths = _canonical_release_draft_paths(query.get("paths", []))
                    draft_path = _saved_release_draft_path(repository, from_ref, to_ref, paths)
                    saved_draft = load_saved_release_draft(draft_path) if draft_path.exists() else None
                    if saved_draft is not None and (
                        saved_draft["from_ref"] != from_ref or saved_draft["to_ref"] != to_ref
                    ):
                        raise ValueError("保存的草稿与所选版本范围不一致。")
                    self._send_json(200, {"found": saved_draft is not None, "saved_draft": saved_draft})
                except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
                    self._send_json(400, {"error": str(error) or "无法打开 Release 草稿。"})
                return
            if path == "/api/release-draft/diff":
                try:
                    query = parse_qs(parsed.query, keep_blank_values=True)

                    def query_value(name: str) -> str:
                        values = query.get(name, [])
                        if len(values) != 1 or not values[0].strip():
                            raise ValueError(f"请提供唯一且非空的 {name} 参数。")
                        return values[0].strip()

                    repository = self._repo_for(query.get("repo", [None])[0])
                    before_from_ref = query_value("before_from_tag")
                    before_to_ref = query_value("before_to_tag")
                    after_from_ref = query_value("after_from_tag")
                    after_to_ref = query_value("after_to_tag")
                    audience_values = query.get("audience", [])
                    if len(audience_values) > 1:
                        raise ValueError("audience 参数只能指定一次。")
                    audience = audience_values[0].strip() if audience_values else None
                    if audience is not None and audience not in {"user", "developer"}:
                        raise ValueError("audience 必须是 user 或 developer。")

                    def load_range_draft(
                        label: str, from_ref: str, to_ref: str
                    ) -> dict:
                        draft_path = _saved_release_draft_path(repository, from_ref, to_ref)
                        storage_directories = (
                            repository / ".release-notes-studio",
                            repository / ".release-notes-studio" / "release-drafts",
                        )
                        if draft_path.is_symlink() or any(
                            directory.is_symlink() for directory in storage_directories
                        ):
                            raise ValueError(f"{label}范围的 Release 草稿不能通过符号链接读取。")
                        try:
                            saved_draft = load_saved_release_draft(draft_path)
                        except FileNotFoundError as error:
                            raise FileNotFoundError(
                                f"找不到{label}范围已保存的 Release 草稿：{from_ref} → {to_ref}。"
                            ) from error
                        if saved_draft["from_ref"] != from_ref or saved_draft["to_ref"] != to_ref:
                            raise ValueError(f"{label}范围的已保存草稿与请求版本范围不一致。")
                        return saved_draft

                    before_draft = load_range_draft("较早", before_from_ref, before_to_ref)
                    after_draft = load_range_draft("较新", after_from_ref, after_to_ref)
                    before_audience = audience or before_draft["audience"]
                    after_audience = audience or after_draft["audience"]
                    before_markdown = before_draft["markdowns"][before_audience]
                    after_markdown = after_draft["markdowns"][after_audience]
                    audience_names = {"user": "用户版", "developer": "开发者版"}
                    if not before_markdown.strip():
                        raise ValueError(f"较早草稿没有可比较的{audience_names[before_audience]} Markdown 正文。")
                    if not after_markdown.strip():
                        raise ValueError(f"较新草稿没有可比较的{audience_names[after_audience]} Markdown 正文。")

                    comparison = compare_markdown(before_markdown, after_markdown)
                    markdown = render_markdown_diff(
                        before_draft["to_ref"], after_draft["to_ref"], comparison
                    )
                    self._send_json(200, {
                        "before": {
                            "from_ref": before_from_ref,
                            "to_ref": before_to_ref,
                            "audience": before_audience,
                        },
                        "after": {
                            "from_ref": after_from_ref,
                            "to_ref": after_to_ref,
                            "audience": after_audience,
                        },
                        "audience": audience,
                        "comparison": comparison,
                        "markdown": markdown,
                    })
                except FileNotFoundError as error:
                    self._send_json(404, {"error": str(error) or "找不到已保存的 Release 草稿。"})
                except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
                    self._send_json(400, {"error": str(error) or "无法比较 Release 草稿。"})
                return
            if path == "/api/release-draft/upgrade-guide":
                try:
                    query = parse_qs(parsed.query)
                    repository = self._repo_for(query.get("repo", [None])[0])
                    from_ref = str(query.get("from_tag", [""])[0]).strip()
                    to_ref = str(query.get("to_tag", [""])[0]).strip()
                    if not from_ref or not to_ref:
                        raise ValueError("请先选择起始版本和目标版本。")
                    guide_path = _release_guide_draft_path(repository, from_ref, to_ref)
                    if guide_path.exists():
                        saved = json.loads(guide_path.read_text(encoding="utf-8"))
                        guide = normalize_manual_guide(saved.get("guide") if isinstance(saved, dict) else {})
                    else:
                        guide = normalize_manual_guide({})
                    self._send_json(200, {"guide": guide})
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            if path == "/api/illustrated/draft":
                try:
                    self._send_json(200, load_draft(repo_path))
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            if path.startswith("/api/illustrated/assets/"):
                asset_id = path.rsplit("/", 1)[-1]
                try:
                    data, content_type = read_asset(repo_path, asset_id)
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                except (OSError, ValueError) as error:
                    self._send_json(404, {"error": str(error)})
                return
            if path == "/api/release-config":
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    configured_repository = query.get("repository", [""])[0].strip() or None
                    self._send_json(200, {
                        "repository": repository_from_remote(repo_path, configured_repository),
                        "tags": local_tags(repo_path),
                    })
                except (OSError, ValueError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            if path == "/api/tags":
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    repository = self._repo_for(query.get("repo", [None])[0])
                    tags = subprocess.run(
                        ["git", "tag", "--sort=-version:refname"],
                        cwd=repository,
                        check=True,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    ).stdout.splitlines()
                    self._send_json(200, {"tags": tags})
                except (OSError, subprocess.CalledProcessError, ValueError) as error:
                    detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
                    self._send_json(400, {"error": detail or "读取 Git 标签失败。"})
                return
            if path == "/api/refs":
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    repository = self._repo_for(query.get("repo", [None])[0])
                    self._send_json(200, {"refs": list_refs(repository)})
                except (OSError, subprocess.CalledProcessError, ValueError) as error:
                    detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
                    self._send_json(400, {"error": detail or "读取 Git 引用失败。"})
                return
            if path == "/api/versions":
                try:
                    self._send_json(200, {"versions": _version_options(repo_path)})
                except (OSError, ValueError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            if path == "/api/changelog":
                try:
                    markdown = read_changelog(repo_path / "CHANGELOG.md")
                    self._send_json(200, {
                        "path": "CHANGELOG.md",
                        "markdown": markdown,
                        "entries": parse_changelog(markdown),
                    })
                except (OSError, ValueError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            self._send_json(404, {"error": "未找到该页面。"})

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if path not in {
                "/api/guide", "/api/commits", "/api/contributors", "/api/changed-files", "/api/preview",
                "/api/overview/preview", "/api/component-overview",
                "/api/checklist/preview", "/api/checklist/export", "/api/releases",
                "/api/release-draft",
                "/api/announcement-widget/preview", "/api/announcement-widget/export",
                "/api/release-draft/upgrade-guide",
                "/api/release-draft/saved",
                "/api/commit-range-draft/load", "/api/commit-range-draft/refresh",
                "/api/commit-range-draft/preview",
                "/api/commit-range-draft/unmatched",
                "/api/commit-range-draft/export",
                "/api/tag-compare",
                "/api/illustrated/draft", "/api/illustrated/assets", "/api/illustrated/export",
                "/api/timeline/detail", "/api/version-compare", "/api/changelog/preview", "/api/changelog/write",
            }:
                self._send_json(404, {"error": "未找到该页面。"})
                return
            if path == "/api/illustrated/assets":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 1 or length > 12 * 1_048_576:
                        raise ValueError("截图大小须在 1 字节到 12 MiB 之间。")
                    data = self.rfile.read(length)
                    if len(data) != length:
                        raise ValueError("截图上传不完整。")
                    asset = save_asset(
                        repo_path,
                        unquote(self.headers.get("X-File-Name", "截图")),
                        self.headers.get("Content-Type", ""),
                        data,
                    )
                    self._send_json(201, asset)
                except (OSError, ValueError) as error:
                    self._send_json(400, {"error": str(error)})
                return
            if path == "/api/releases":
                origin = self.headers.get("Origin")
                if origin:
                    parsed_origin = urlsplit(origin)
                    if parsed_origin.scheme not in {"http", "https"} or parsed_origin.netloc.lower() != self.headers.get("Host", "").lower():
                        self._send_json(403, {"error": "跨站请求不能创建 GitHub Release。"})
                        return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 1_048_576:
                    raise ValueError("请求内容无效。")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("请求内容必须是 JSON 对象。")
                if path == "/api/commit-range-draft/unmatched":
                    repository = self._repo_for(payload.get("repo"))
                    from_ref = payload.get("from_ref")
                    to_ref = payload.get("to_ref")
                    markdown = payload.get("markdown")
                    paths = payload.get("path")
                    if not isinstance(from_ref, str) or not from_ref.strip():
                        raise ValueError("起始引用必须是非空文本。")
                    if not isinstance(to_ref, str) or not to_ref.strip():
                        raise ValueError("目标引用必须是非空文本。")
                    if not isinstance(markdown, str):
                        raise ValueError("发布说明草稿必须是 Markdown 文本。")
                    self._send_json(200, {
                        "unmatched_commits": read_unmatched_commits(
                            repository,
                            from_ref.strip(),
                            to_ref.strip(),
                            markdown,
                            paths=paths,
                        ),
                    })
                    return
                if path == "/api/commit-range-draft/refresh":
                    repository = self._repo_for(payload.get("repo"))
                    anchor_hash = payload.get("anchor_hash")
                    if not isinstance(anchor_hash, str) or not anchor_hash.strip():
                        raise ValueError("请先读取提交范围，再检查新增提交。")
                    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", anchor_hash, re.IGNORECASE):
                        raise ValueError("提交历史已变化，请重新选择版本范围。")
                    try:
                        resolved_anchor = resolve_commit_hash(repository, anchor_hash)
                    except ValueError:
                        raise ValueError("提交历史已变化，请重新选择版本范围。") from None
                    if resolved_anchor.lower() != anchor_hash.lower():
                        raise ValueError("提交历史已变化，请重新选择版本范围。")
                    rules = payload.get("rules")
                    if rules is not None and not isinstance(rules, (dict, list)):
                        raise ValueError("分类规则格式无效。")
                    known_entries = None
                    from_ref = payload.get("from_ref")
                    if from_ref is not None:
                        if not isinstance(from_ref, str) or not from_ref.strip():
                            raise ValueError("起始引用必须是非空文本。")
                        known_entries = read_commit_range_draft(
                            repository,
                            from_ref.strip(),
                            anchor_hash,
                            rules=rules,
                        )["entries"]
                    else:
                        known_hashes = payload.get("known_hashes")
                        if known_hashes is None and "entries" in payload:
                            client_entries = payload.get("entries")
                            if not isinstance(client_entries, list):
                                raise ValueError("已加载草稿条目必须是列表。")
                            known_hashes = [
                                entry.get("hash")
                                for entry in client_entries
                                if isinstance(entry, dict)
                            ]
                            if len(known_hashes) != len(client_entries):
                                raise ValueError("每个已加载草稿条目都必须是对象。")
                        if known_hashes is not None:
                            if not isinstance(known_hashes, list) or any(
                                not isinstance(commit_hash, str)
                                or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", commit_hash, re.IGNORECASE)
                                for commit_hash in known_hashes
                            ):
                                raise ValueError("已加载草稿哈希格式无效。")
                            known_entries = [{"hash": commit_hash} for commit_hash in known_hashes]
                    self._send_json(
                        200,
                        read_new_commits(
                            repository,
                            anchor_hash,
                            rules=rules,
                            known_entries=known_entries,
                            paths=payload.get("path"),
                        ),
                    )
                    return
                if path in {
                    "/api/commit-range-draft/load",
                    "/api/commit-range-draft/preview",
                    "/api/commit-range-draft/export",
                }:
                    repository = self._repo_for(payload.get("repo"))
                    from_ref = str(payload.get("from_ref") or "").strip()
                    to_ref = str(payload.get("to_ref") or "").strip()
                    if not from_ref or not to_ref:
                        raise ValueError("请先提供起始引用和目标引用。")
                    title = payload.get("title")
                    if title is not None and not isinstance(title, str):
                        raise ValueError("发布说明标题必须是文本。")
                    title = title.strip() if isinstance(title, str) and title.strip() else None
                    rules = payload.get("rules")
                    if rules is not None and not isinstance(rules, (dict, list)):
                        raise ValueError("分类规则格式无效。")
                    draft = read_commit_range_draft(
                        repository,
                        from_ref,
                        to_ref,
                        title=title,
                        rules=rules,
                        paths=payload.get("path"),
                    )
                    if path == "/api/commit-range-draft/load":
                        draft["anchor_hash"] = resolve_commit_hash(repository, to_ref)
                        self._send_json(200, draft)
                        return
                    entries = payload.get("entries")
                    if not isinstance(entries, list):
                        raise ValueError("草稿条目必须是列表。")
                    submitted_hashes = {
                        str(entry.get("hash", "")).strip()
                        for entry in entries
                        if isinstance(entry, dict)
                    }
                    selected_git_entries = [
                        entry for entry in draft["entries"]
                        if entry["hash"] in submitted_hashes
                    ]
                    edited_entries = apply_commit_range_draft_edits(selected_git_entries, entries)
                    merge_duplicates = payload.get("merge_duplicates", False)
                    if not isinstance(merge_duplicates, bool):
                        raise ValueError("合并重复条目选项必须是布尔值。")
                    markdown = render_commit_range_draft_markdown(
                        title or draft["title"],
                        edited_entries,
                        merge_duplicates=merge_duplicates,
                        contributors=draft["contributors"],
                    )
                    self._send_json(200, {
                        "title": title or draft["title"],
                        "from_ref": from_ref,
                        "to_ref": to_ref,
                        "contributors": draft["contributors"],
                        "markdown": markdown,
                    })
                    return
                if path in {"/api/announcement-widget/preview", "/api/announcement-widget/export"}:
                    draft, markdown, highlights, details_url, theme = self._announcement_widget_options(payload)
                    if path == "/api/announcement-widget/preview":
                        files = build_widget_files(
                            draft,
                            markdown=markdown,
                            highlights=highlights,
                            details_url=details_url or None,
                            theme=theme,
                        )
                        self._send_json(200, {"html": self._announcement_widget_preview_html(files)})
                        return

                    archive, filename = build_widget_archive(
                        draft,
                        markdown=markdown,
                        highlights=highlights,
                        details_url=details_url or None,
                        theme=theme,
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(archive)))
                    self.send_header(
                        "Content-Disposition",
                        f"attachment; filename*=UTF-8''{quote(filename)}",
                    )
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(archive)
                    return
                if path in {"/api/overview/preview", "/api/component-overview"}:
                    repository = self._repo_for(payload.get("repo"))
                    requested_sources = payload.get("sources")
                    if not isinstance(requested_sources, list) or not requested_sources:
                        raise ValueError("请至少选择一份组件发布草稿。")
                    sources: list[object] = []
                    components: list[str] = []
                    for item in requested_sources:
                        if isinstance(item, str):
                            source_path = Path(item).expanduser()
                            sources.append(source_path if source_path.is_absolute() else repository / source_path)
                            components.append("")
                            continue
                        if not isinstance(item, dict):
                            raise ValueError("组件草稿来源格式无效。")
                        source_value = item.get("source") or item.get("path")
                        draft = item.get("draft")
                        component = str(
                            item.get("component") or item.get("component_name") or item.get("name") or ""
                        ).strip()
                        if source_value:
                            source_path = Path(str(source_value)).expanduser()
                            resolved_source = source_path if source_path.is_absolute() else repository / source_path
                            sources.append({"source": str(resolved_source), "component": component} if component else str(resolved_source))
                            components.append(component)
                        elif isinstance(draft, dict):
                            sources.append({"draft": draft, "component": component})
                            components.append(component)
                        elif any(key in item for key in ("version", "sections", "body", "markdown", "notes")):
                            sources.append({**item, "component": component} if component else item)
                            components.append(component)
                        else:
                            raise ValueError("每个组件都需要提供草稿路径或草稿内容。")
                    raw_components = payload.get("components")
                    if raw_components is not None:
                        if not isinstance(raw_components, list) or any(not isinstance(value, str) for value in raw_components):
                            raise ValueError("组件名称列表格式无效。")
                        components = [value.strip() for value in raw_components]
                    raw_order = payload.get("order")
                    if raw_order is not None and (not isinstance(raw_order, list) or any(not isinstance(value, (int, str)) for value in raw_order)):
                        raise ValueError("组件顺序格式无效。")
                    overview = build_overview(
                        sources,
                        components=components or None,
                        title=str(payload.get("title") or "版本总览"),
                        release_date=str(payload.get("release_date") or payload.get("date") or "") or None,
                        summary=str(payload.get("summary") or "") or None,
                        order=raw_order,
                    )
                    self._send_json(200, {"overview": overview, "markdown": overview["markdown"]})
                    return
                if path == "/api/release-draft/saved":
                    repository = self._repo_for(payload.get("repo"))
                    from_ref = payload.get("from_tag")
                    to_ref = payload.get("to_tag")
                    if not isinstance(from_ref, str) or not isinstance(to_ref, str):
                        raise ValueError("请先选择起始版本和目标版本。")
                    from_ref, to_ref = from_ref.strip(), to_ref.strip()
                    if not from_ref or not to_ref:
                        raise ValueError("请先选择起始版本和目标版本。")
                    paths = _canonical_release_draft_paths(payload.get("paths", []))
                    saved_draft = payload.get("saved_draft")
                    if not isinstance(saved_draft, dict):
                        raise ValueError("Release 草稿必须是 JSON 对象。")
                    if saved_draft.get("from_ref") != from_ref or saved_draft.get("to_ref") != to_ref:
                        raise ValueError("草稿与所选版本范围不一致。")
                    draft_path = _saved_release_draft_path(repository, from_ref, to_ref, paths)
                    draft_path.parent.mkdir(parents=True, exist_ok=True)
                    save_release_draft(draft_path, saved_draft)
                    self._send_json(200, {"found": True, "saved_draft": load_saved_release_draft(draft_path)})
                    return
                if path == "/api/release-draft/upgrade-guide":
                    repository = self._repo_for(payload.get("repo"))
                    from_ref = str(payload.get("from_tag") or "").strip()
                    to_ref = str(payload.get("to_tag") or "").strip()
                    if not from_ref or not to_ref:
                        raise ValueError("请先选择起始版本和目标版本。")
                    guide = normalize_manual_guide(payload.get("guide"))
                    guide_path = _release_guide_draft_path(repository, from_ref, to_ref)
                    guide_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary_path = guide_path.with_name(f"{guide_path.stem}-{uuid.uuid4().hex}.tmp")
                    temporary_path.write_text(
                        json.dumps({"from_ref": from_ref, "to_ref": to_ref, "guide": guide}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    temporary_path.replace(guide_path)
                    self._send_json(200, {"saved": True, "guide": guide})
                    return
                if path == "/api/tag-compare":
                    repository = self._repo_for(payload.get("repo"))
                    from_ref = str(payload.get("from_ref") or payload.get("from_tag") or "").strip()
                    to_ref = str(payload.get("to_ref") or payload.get("to_tag") or "").strip()
                    rules = payload.get("rules") or []
                    if not isinstance(rules, (list, dict)):
                        raise ValueError("分类规则格式无效。")
                    self._send_json(200, compare_refs(repository, from_ref, to_ref, rules))
                    return
                if path == "/api/timeline/detail":
                    repository = self._repo_for(payload.get("repo"))
                    requested_version = payload.get("version")
                    if not isinstance(requested_version, str) or not requested_version.strip():
                        raise ValueError("请提供要查看的版本号。")
                    entries = timeline_entries(repository)
                    entry = next(
                        (
                            item for item in entries
                            if requested_version.strip() in {
                                item["version"], item["tag_name"], item["tag_ref"]
                            }
                        ),
                        None,
                    )
                    if entry is None:
                        raise ValueError("未找到对应版本。")
                    if entry["to_ref"]:
                        commits = classify_commits(
                            collect_commits(repository, entry["from_ref"], entry["to_ref"])
                        )
                        markdowns = render_audience_views(
                            entry["heading"], commits, release_date=entry["date"]
                        )
                    else:
                        markdown = f"# {entry['heading']}\n\n发布日期：{entry['date'] or '待填写'}\n\n{entry['body'].strip()}\n"
                        markdowns = {
                            "user": markdown,
                            "developer": f"{markdown.rstrip()}\n\n## Git 历史\n\n此版本没有关联的 Git 标签或提交范围。\n",
                        }
                    public_entry = {
                        **entry,
                        "tag": entry["tag_name"] or entry["tag_ref"],
                    }
                    self._send_json(200, {"entry": public_entry, "markdowns": markdowns})
                    return
                if path == "/api/version-compare":
                    old_version = payload.get("old_version")
                    new_version = payload.get("new_version")
                    if not isinstance(old_version, str) or not old_version.strip():
                        raise ValueError("请选择旧版本。")
                    if not isinstance(new_version, str) or not new_version.strip():
                        raise ValueError("请选择新版本。")
                    entries = timeline_entries(repo_path)

                    def find_saved_version(requested: str) -> dict[str, str]:
                        entry = next(
                            (
                                item for item in entries
                                if requested.strip() in {
                                    item["version"], item["tag_name"], item["tag_ref"]
                                }
                            ),
                            None,
                        )
                        if entry is None:
                            raise ValueError(f"未找到版本 {requested.strip()}。")
                        if not entry["body"].strip():
                            raise ValueError(f"版本 {entry['version']} 没有已保存的发布说明正文。")
                        return entry

                    old_entry = find_saved_version(old_version)
                    new_entry = find_saved_version(new_version)
                    if old_entry is new_entry:
                        raise ValueError("请选择两个不同的版本。")
                    comparison = compare_saved_versions(old_entry, new_entry)
                    self._send_json(200, {
                        "comparison": comparison,
                        "markdown": render_version_comparison(comparison),
                    })
                    return
                if path in {"/api/changelog/preview", "/api/changelog/write"}:
                    version = payload.get("version")
                    release_date = payload.get("date")
                    body = payload.get("body")
                    if not isinstance(version, str) or not version.strip():
                        raise ValueError("请提供版本号。")
                    if not isinstance(release_date, str) or not release_date.strip():
                        raise ValueError("请提供发布日期。")
                    if not isinstance(body, str):
                        raise ValueError("版本说明必须是 Markdown 文本。")
                    changelog_path = repo_path / "CHANGELOG.md"
                    current = read_changelog(changelog_path)
                    markdown = update_changelog(current, version, release_date, body)
                    if path == "/api/changelog/write":
                        write_changelog(changelog_path, markdown)
                    changelog = {
                        "path": "CHANGELOG.md",
                        "markdown": markdown,
                        "entries": parse_changelog(markdown),
                    }
                    self._send_json(200, {"markdown": markdown, "changelog": changelog})
                    return
                if path == "/api/illustrated/draft":
                    if not isinstance(payload.get("markdown", ""), str):
                        raise ValueError("版本说明必须是 Markdown 文本。")
                    save_draft(repo_path, payload)
                    self._send_json(200, {"saved": True})
                    return
                if path == "/api/illustrated/export":
                    markdown = payload.get("markdown")
                    if not isinstance(markdown, str):
                        raise ValueError("版本说明必须是 Markdown 文本。")
                    title = str(payload.get("title") or "版本说明")
                    archive, filename = build_bundle(repo_path, markdown, title)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(archive)))
                    self.send_header(
                        "Content-Disposition",
                        f"attachment; filename*=UTF-8''{quote(filename)}",
                    )
                    self.end_headers()
                    self.wfile.write(archive)
                    return
                if path == "/api/releases":
                    repository = repository_from_remote(repo_path, str(payload.get("repository") or "").strip() or None)
                    tag = str(payload.get("tag") or "").strip()
                    if tag not in local_tags(repo_path):
                        raise ValueError("请选择当前本地仓库中存在的 Git 标签。")
                    title = str(payload.get("title") or "").strip()
                    body = payload.get("body")
                    if not isinstance(body, str):
                        raise ValueError("Release 正文必须是 Markdown 文本。")
                    draft = payload.get("draft", True)
                    if not isinstance(draft, bool):
                        raise ValueError("发布方式必须是布尔值。")
                    result = create_release(
                        repo_path,
                        repository,
                        tag,
                        title,
                        body,
                        draft=draft,
                    )
                    self._send_json(201, {
                        "url": result["html_url"],
                        "repository": repository,
                        "tag": result.get("tag_name", tag),
                        "title": result.get("name", title),
                        "draft": bool(result.get("draft", draft)),
                    })
                    return
                if path == "/api/commits":
                    repository = self._repo_for(payload.get("repo"))
                    commits = list_candidates(
                        repository,
                        str(payload.get("from_tag", "")),
                        str(payload.get("to_tag", "")),
                        payload.get("rules") or [],
                    )
                    public_commits = [
                        {key: value for key, value in commit.items() if key != "author_email"}
                        for commit in commits
                    ]
                    self._send_json(200, {"commits": public_commits, "candidate_count": len(commits)})
                    return
                if path == "/api/contributors":
                    repository = self._repo_for(payload.get("repo"))
                    from_tag = str(payload.get("from_tag", ""))
                    to_tag = str(payload.get("to_tag", ""))
                    if "commits" in payload:
                        submitted_commits = payload["commits"]
                        if not isinstance(submitted_commits, list) or any(
                            not isinstance(item, dict) for item in submitted_commits
                        ):
                            raise ValueError("提交列表格式无效。")
                        candidates = list_candidates(repository, from_tag, to_tag)
                        commits = resolve_selected_commits(candidates, submitted_commits)
                        contributors = summarize_contributors([
                            commit for commit in commits if not commit.get("manual")
                        ])
                    else:
                        contributors = list_contributors(repository, from_tag, to_tag)
                    selected = payload.get("contributors")
                    if selected is not None:
                        if not isinstance(selected, list) or any(not isinstance(item, dict) for item in selected):
                            raise ValueError("贡献者列表格式无效。")
                        contributors = resolve_selected_contributors(contributors, selected)
                    self._send_json(200, {
                        "contributors": contributors,
                        "acknowledgements": render_contributor_credits(contributors) if selected is not None else "",
                    })
                    return
                if path == "/api/changed-files":
                    repository = self._repo_for(payload.get("repo"))
                    from_tag = str(payload.get("from_tag", ""))
                    to_tag = str(payload.get("to_tag", ""))
                    if "commits" in payload:
                        submitted_commits = payload["commits"]
                        if not isinstance(submitted_commits, list) or any(
                            not isinstance(item, dict) for item in submitted_commits
                        ):
                            raise ValueError("提交列表格式无效。")
                        candidates = list_candidates(repository, from_tag, to_tag)
                        commits = resolve_selected_commits(candidates, submitted_commits)
                    else:
                        commits = list_candidates(repository, from_tag, to_tag)
                    entries = parse_changelog(read_changelog(repository / "CHANGELOG.md"))
                    entry = next(
                        (item for item in entries if _normalize_version(item["version"]) == _normalize_version(to_tag)),
                        None,
                    )
                    entry_body = entry["body"] if entry else ""
                    annotated_commits = []
                    for commit in commits:
                        covered = bool(entry and _entry_covers_commit(entry_body, commit))
                        annotated_commits.append({
                            **{key: value for key, value in commit.items() if key != "author_email"},
                            "covered": covered,
                            "covered_by": entry["heading"] if covered and entry else "",
                        })
                    self._send_json(200, {
                        "entry": {key: entry[key] for key in ("version", "date", "heading")} if entry else None,
                        "groups": group_changed_files(annotated_commits),
                    })
                    return
                if path == "/api/checklist/export":
                    repository = self._repo_for()
                    items = payload.get("items")
                    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                        raise ValueError("发布条目列表格式无效。")
                    from_tag = str(payload.get("from_tag", ""))
                    to_tag = str(payload.get("to_tag", ""))
                    checked_items = _resolve_checklist_items(
                        repository, from_tag, to_tag, initialize_items(items)
                    )
                    final_items = preview_items(checked_items)
                    markdown = payload.get("markdown")
                    if markdown is not None and not isinstance(markdown, str):
                        raise ValueError("版本说明必须是 Markdown 文本。")
                    commits = [
                        {**item, "subject": str(item.get("summary") or item.get("subject") or "").strip()}
                        for item in final_items
                    ]
                    draft = generate_release_draft(
                        repository,
                        from_tag,
                        to_tag,
                        title=str(payload.get("title") or "").strip() or None,
                        release_date=str(payload.get("release_date") or "").strip() or None,
                        summary=str(payload.get("summary") or "").strip() or None,
                        installation=str(payload.get("installation") or "").strip() or None,
                        download_url=str(payload.get("download_url") or "").strip() or None,
                        docs_url=str(payload.get("docs_url") or "").strip() or None,
                        acknowledgements=str(payload.get("acknowledgements") or "").strip() or None,
                        selected_commits=commits,
                        upgrade_guide=payload.get("upgrade_guide"),
                    )
                    self._send_json(200, {
                        "markdown": markdown if markdown is not None else render_release_markdown(draft),
                        "audience": str(payload.get("audience") or "user"),
                        "pending_count": pending_count(checked_items),
                        "included_count": len(final_items),
                    })
                    return
                if path == "/api/release-draft":
                    """按真实 Git 版本范围生成完整 Release Markdown。"""
                    repository = self._repo_for(payload.get("repo"))
                    from_ref = str(payload.get("from_tag") or payload.get("from_ref") or "").strip()
                    to_ref = str(payload.get("to_tag") or payload.get("to_ref") or "").strip()
                    if not from_ref or not to_ref:
                        raise ValueError("请提供起始版本和目标版本。")

                    rules = payload.get("rules") or []
                    if not isinstance(rules, (list, dict)):
                        raise ValueError("分类规则格式无效。")
                    candidates = list_candidates(repository, from_ref, to_ref, rules)
                    paths = _canonical_release_draft_paths(payload.get("paths", []))
                    if paths:
                        candidates = filter_commits_by_paths(candidates, paths)
                        if not candidates:
                            raise ValueError("所选目录范围内没有提交。")
                    submitted = payload.get("commits", payload.get("selected_commits"))
                    if submitted is not None:
                        if not isinstance(submitted, list) or any(not isinstance(item, dict) for item in submitted):
                            raise ValueError("提交列表格式无效。")
                        selected_commits = _resolve_release_items(candidates, submitted)
                    elif rules or paths:
                        # 使用自定义规则或目录筛选时保留处理后的候选提交。
                        selected_commits = candidates
                    else:
                        selected_commits = None

                    draft = generate_release_draft(
                        repository,
                        from_ref,
                        to_ref,
                        project_name=str(payload.get("project") or payload.get("project_name") or "").strip() or None,
                        release_date=str(payload.get("release_date") or payload.get("date") or "").strip() or None,
                        title=str(payload.get("title") or "").strip() or None,
                        summary=str(payload.get("summary") or "").strip() or None,
                        body=str(payload.get("body") or "").strip() or None,
                        installation=str(payload.get("installation") or "").strip() or None,
                        download_url=str(payload.get("download_url") or "").strip() or None,
                        docs_url=str(payload.get("docs_url") or "").strip() or None,
                        acknowledgements=str(payload.get("acknowledgements") or "").strip() or None,
                        selected_commits=selected_commits,
                        upgrade_guide=payload.get("upgrade_guide"),
                        prerelease_stage=str(payload.get("prerelease_stage") or "").strip() or None,
                        prerelease_number=payload.get("prerelease_number", 1),
                    )
                    self._send_json(200, {
                        "draft": draft,
                        "markdown": render_release_markdown(draft),
                        "from_ref": draft["from_ref"],
                        "to_ref": draft["to_ref"],
                        "included_commit_count": len(selected_commits) if selected_commits is not None else len(candidates),
                        "candidate_count": len(candidates),
                    })
                    return
                if path == "/api/preview":
                    repository = self._repo_for(payload.get("repo"))
                    commits = payload.get("commits") or []
                    if not isinstance(commits, list) or any(not isinstance(item, dict) for item in commits):
                        raise ValueError("提交列表格式无效。")
                    from_ref = str(payload.get("from_tag", ""))
                    to_ref = str(payload.get("to_tag", ""))
                    candidates = list_candidates(repository, from_ref, to_ref)
                    commits = _resolve_release_items(candidates, commits)
                    included_commit_count = sum(1 for commit in commits if not commit.get("manual"))
                    change_markdown = render_changes_markdown(
                        str(payload.get("to_tag") or "发布说明"),
                        commits,
                        include_other=bool(payload.get("include_other", True)),
                    )
                    body = str(payload.get("body") or "").strip()
                    if not body:
                        body = "\n".join(change_markdown.splitlines()[2:]).strip()
                    notes = str(payload.get("notes") or "").strip()
                    if notes:
                        body = f"{body}\n\n{notes}".strip()
                    draft = generate_release_draft(
                        repository,
                        from_ref,
                        to_ref,
                        title=str(payload.get("title") or "").strip() or None,
                        release_date=str(payload.get("release_date") or "").strip() or None,
                        summary=str(payload.get("summary") or "").strip() or None,
                        body=body,
                        installation=str(payload.get("installation") or "").strip() or None,
                        download_url=str(payload.get("download_url") or "").strip() or None,
                        docs_url=str(payload.get("docs_url") or "").strip() or None,
                        acknowledgements=str(payload.get("acknowledgements") or "").strip() or None,
                        selected_commits=commits,
                        upgrade_guide=payload.get("upgrade_guide"),
                        prerelease_stage=str(payload.get("prerelease_stage") or "").strip() or None,
                        prerelease_number=payload.get("prerelease_number", 1),
                    )
                    markdowns = render_audience_views(
                        draft["title"],
                        commits,
                        release_date=draft["date"],
                        include_other=bool(payload.get("include_other", True)),
                        user_included_item_ids=[
                            str(commit.get("hash") or commit.get("source_hash") or "").strip()
                            for commit in commits
                            if commit.get("user_included", True)
                        ],
                    )
                    if payload.get("release_draft") is True:
                        additional_body = []
                        if str(payload.get("body") or "").strip():
                            additional_body.extend(("## 补充变更说明", "", str(payload["body"]).strip()))
                        if notes:
                            additional_body.extend(("## 补充说明", "", notes))
                        for audience, markdown in markdowns.items():
                            lines = markdown.splitlines()
                            body_start = 0
                            if lines and lines[0].startswith("# "):
                                body_start = 1
                            if body_start < len(lines) and not lines[body_start].strip():
                                body_start += 1
                            if body_start < len(lines) and lines[body_start].startswith("发布日期："):
                                body_start += 1
                            if body_start < len(lines) and not lines[body_start].strip():
                                body_start += 1
                            audience_body = "\n".join(lines[body_start:]).strip()
                            if additional_body:
                                audience_body = "\n\n".join(filter(None, (
                                    audience_body,
                                    "\n".join(additional_body),
                                )))
                            audience_draft = {**draft, "body": audience_body}
                            markdowns[audience] = render_release_markdown(audience_draft)
                    else:
                        version_line = f"**版本标签：** {draft['version']}"
                        for audience, markdown in markdowns.items():
                            lines = markdown.splitlines()
                            insert_at = 2 if len(lines) > 1 and lines[1] == "" else 1
                            lines[insert_at:insert_at] = [version_line, ""]
                            markdowns[audience] = "\n".join(lines).rstrip() + "\n"
                        supplemental_sections = []
                        if draft["summary"]:
                            supplemental_sections.extend(("## 发布摘要", "", draft["summary"]))
                        if draft["installation"]:
                            supplemental_sections.extend(("## 安装与升级提示", "", draft["installation"]))
                        if draft["download_url"] or draft["docs_url"]:
                            supplemental_sections.extend((
                                "## 下载与文档",
                                "",
                                f"- 下载地址：{draft['download_url'] or '待填写'}",
                                f"- 文档地址：{draft['docs_url'] or '待填写'}",
                            ))
                        if draft["acknowledgements"]:
                            supplemental_sections.extend(("## 致谢", "", draft["acknowledgements"]))
                        if str(payload.get("body") or "").strip():
                            supplemental_sections.extend(("## 补充变更说明", "", str(payload["body"]).strip()))
                        if notes:
                            supplemental_sections.extend(("## 补充说明", "", notes))
                        manual_guide = render_manual_guide(draft.get("upgrade_guide"))
                        if manual_guide:
                            supplemental_sections.extend((manual_guide.rstrip(),))
                        if supplemental_sections:
                            suffix = "\n".join(supplemental_sections).strip()
                            markdowns = {
                                audience: f"{markdown.rstrip()}\n\n{suffix}\n"
                                for audience, markdown in markdowns.items()
                            }
                    generated_markdowns = markdowns
                    previous_markdowns = payload.get("markdowns")
                    if not isinstance(previous_markdowns, dict):
                        previous_markdowns = None
                    previous_generated = payload.get("generated_markdowns")
                    if not isinstance(previous_generated, dict):
                        previous_generated = None
                    markdowns = merge_variant_edits(
                        generated_markdowns,
                        previous_markdowns,
                        previous_generated,
                    )
                    audience = str(payload.get("audience") or "user")
                    if audience not in markdowns:
                        audience = "user"
                    self._send_json(200, {
                        "draft": draft,
                        "markdown": markdowns[audience],
                        "markdowns": markdowns,
                        "generated_markdowns": generated_markdowns,
                        "included_commit_count": included_commit_count,
                        "excluded_commit_count": len(candidates) - included_commit_count,
                    })
                    return
                if path == "/api/checklist/preview":
                    repository = self._repo_for(payload.get("repo"))
                    items = payload.get("items") or []
                    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                        raise ValueError("发布条目列表格式无效。")
                    checked_items = initialize_items(items)
                    from_tag = str(payload.get("from_tag", ""))
                    to_tag = str(payload.get("to_tag", ""))
                    checked_items = _resolve_checklist_items(
                        repository, from_tag, to_tag, checked_items
                    )
                    included_items = preview_items(checked_items)
                    draft = generate_release_draft(
                        repository,
                        from_tag,
                        to_tag,
                        title=str(payload.get("title") or "").strip() or None,
                        release_date=str(payload.get("release_date") or "").strip() or None,
                        summary=str(payload.get("summary") or "").strip() or None,
                        installation=str(payload.get("installation") or "").strip() or None,
                        body=str(payload.get("body") or "").strip() or None,
                        download_url=str(payload.get("download_url") or "").strip() or None,
                        docs_url=str(payload.get("docs_url") or "").strip() or None,
                        acknowledgements=str(payload.get("acknowledgements") or "").strip() or None,
                        selected_commits=included_items,
                    )
                    markdown = payload.get("markdown")
                    if markdown is not None and not isinstance(markdown, str):
                        raise ValueError("版本说明必须是 Markdown 文本。")
                    self._send_json(200, {
                        "pending_count": pending_count(checked_items),
                        "markdown": markdown if markdown is not None else render_release_markdown(draft),
                        "audience": str(payload.get("audience") or "user"),
                    })
                    return
                from_ref = str(payload.get("from_ref", ""))
                to_ref = str(payload.get("to_ref", ""))
                guide = generate_upgrade_guide(str(repo_path), from_ref, to_ref)
                self._send_json(200, {"guide": guide, "markdown": render_markdown(guide)})
            except (OSError, subprocess.CalledProcessError, ValueError, TypeError, json.JSONDecodeError) as error:
                detail = str(error)
                if isinstance(error, subprocess.CalledProcessError) and error.stderr:
                    detail = error.stderr.decode("utf-8", errors="replace").strip() if isinstance(error.stderr, bytes) else error.stderr.strip()
                self._send_json(400, {"error": detail or "无法生成发布草稿。"})

        def do_DELETE(self) -> None:
            path = urlsplit(self.path).path
            if not path.startswith("/api/illustrated/assets/"):
                self._send_json(404, {"error": "未找到该页面。"})
                return
            asset_id = path.rsplit("/", 1)[-1]
            try:
                remove_asset(repo_path, asset_id)
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except (OSError, ValueError) as error:
                self._send_json(404, {"error": str(error)})

        def log_message(self, format: str, *args: object) -> None:
            # Keep the local terminal useful without logging every asset request.
            if self.path != "/":
                super().log_message(format, *args)

    return ReleaseNotesHandler


def serve(repo_path: str | Path, host: str = "localhost", port: int = 8000) -> None:
    """Serve the local release-notes and upgrade-guide UIs for ``repo_path``."""
    path = Path(repo_path).expanduser().resolve()
    server = ThreadingHTTPServer((host, port), _handler(path))
    print(f"发布说明工作台已启动：http://{host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
