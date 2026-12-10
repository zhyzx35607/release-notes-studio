"""Local web interfaces for release notes and upgrade guides."""

from __future__ import annotations

import json
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .changelog import parse_changelog, read_changelog
from .commit_picker import list_candidates, resolve_selected_commits
from .core import (
    classify_commits,
    collect_commits,
    group_changed_files,
    render_audience_views,
    render_markdown as render_changes_markdown,
)
from .release_draft import generate_release_draft, render_markdown as render_release_markdown
from .release_checklist import initialize_items, pending_count, preview_items
from .github_release_publish import create_release, local_tags, repository_from_remote
from .upgrade_guide import generate_upgrade_guide, list_versions, render_markdown
from .illustrated_bundle import build_bundle, load_draft, read_asset, remove_asset, save_asset, save_draft
from .version_timeline import timeline_entries
from .contributor_credits.core import (
    list_contributors,
    render_markdown as render_contributor_credits,
    resolve_selected_contributors,
)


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
    button { padding: 9px 14px; border: 0; border-radius: 7px; background: #155eef; color: white; font: inherit; font-weight: 650; cursor: pointer; }
    button.secondary { border: 1px solid #c7d0da; background: white; color: #22303e; }
    button:disabled { opacity: .55; cursor: wait; }
    .actions { display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap; }
    #status { min-height: 1.6em; margin: 10px 0 0; color: #526170; }
    #status.error { color: #b42318; }
    .result { margin-top: 20px; }
    .result h2 { margin: 0 0 14px; font-size: 22px; }
    .result h3 { margin: 22px 0 6px; font-size: 18px; }
    .result ul { margin: 0; padding-left: 22px; }
    .result li + li { margin-top: 6px; }
    .editor { margin-top: 20px; }
    .editor label { margin-top: 12px; }
    .editor textarea { width: 100%; min-height: 250px; margin-top: 6px; padding: 12px; border: 1px solid #b9c3ce; border-radius: 7px; color: inherit; background: white; font: 14px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace; }
    .sortable { padding-left: 22px; }
    .sortable li { padding: 5px 8px; border: 1px solid #e2e7ec; border-radius: 6px; cursor: grab; background: #fff; }
    .sortable li.dragging { opacity: .45; }
    .history { margin-top: 20px; }
    .history-entry { border-top: 1px solid #e2e7ec; padding: 12px 0; }
    .history-entry h3 { margin: 0 0 4px; }
    .history-entry pre { margin: 6px 0 0; }
    details { margin-top: 24px; border-top: 1px solid #e2e7ec; padding-top: 12px; }
    summary { cursor: pointer; font-weight: 650; }
    pre { overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font: 14px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace; }
    [hidden] { display: none !important; }
    @media (max-width: 620px) { main { margin: 24px auto; } .fields { grid-template-columns: 1fr; gap: 10px; } .panel, .result { padding: 16px; } }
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
      <div class="actions">
        <button id="copy" class="secondary">复制 Markdown</button>
        <button id="download" class="secondary">导出 Markdown</button>
      </div>
      <details><summary>预览 Markdown 源文</summary><pre id="markdown"></pre></details>
      <section class="editor" aria-label="整理并更新 CHANGELOG">
        <h2>整理到 CHANGELOG.md</h2>
        <div class="fields">
          <label for="release-version">版本号
            <input id="release-version" placeholder="例如 v1.2.0">
          </label>
          <label for="release-date">发布日期
            <input id="release-date" type="date">
          </label>
        </div>
        <label for="release-body">本版本正文（可直接编辑 Markdown）</label>
        <textarea id="release-body" spellcheck="false"></textarea>
        <div id="sortable-sections"></div>
        <div class="actions">
          <button id="preview-changelog" class="secondary">预览 CHANGELOG 更新</button>
          <button id="write-changelog">写入 CHANGELOG.md</button>
        </div>
        <details id="changelog-preview" hidden><summary>更新后的完整文件</summary><pre id="changelog-markdown"></pre></details>
      </section>
    </section>
    <section class="result history" aria-label="现有 CHANGELOG">
      <h2>现有 CHANGELOG.md</h2>
      <p id="changelog-path"></p>
      <div id="changelog-history"></div>
    </section>
  </main>
  <script>
    const fromSelect = document.querySelector('#from-ref');
    const toSelect = document.querySelector('#to-ref');
    const generateButton = document.querySelector('#generate');
    const status = document.querySelector('#status');
    const releaseVersion = document.querySelector('#release-version');
    const releaseDate = document.querySelector('#release-date');
    const releaseBody = document.querySelector('#release-body');
    let currentMarkdown = '';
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

    function renderChangelog(data) {
      document.querySelector('#changelog-path').textContent = `文件：${data.path}`;
      const root = document.querySelector('#changelog-history');
      root.replaceChildren();
      if (!data.entries?.length) {
        const empty = document.createElement('p');
        empty.textContent = '尚无可识别的历史版本记录。';
        root.append(empty);
        return;
      }
      for (const entry of data.entries) {
        const section = document.createElement('details');
        section.className = 'history-entry';
        const summary = document.createElement('summary');
        summary.textContent = [entry.version || entry.heading, entry.date].filter(Boolean).join(' · ');
        const body = document.createElement('pre');
        body.textContent = entry.body || '';
        section.append(summary, body);
        root.append(section);
      }
    }

    function renderSortableEntries() {
      const root = document.querySelector('#sortable-sections');
      root.replaceChildren();
      const lines = releaseBody.value.split('\n');
      const headings = [];
      lines.forEach((line, index) => {
        if (/^##\s+/.test(line)) headings.push({ title: line.replace(/^##\s+/, ''), start: index });
      });
      for (let sectionIndex = 0; sectionIndex < headings.length; sectionIndex += 1) {
        const heading = headings[sectionIndex];
        const end = headings[sectionIndex + 1]?.start ?? lines.length;
        const bulletStarts = [];
        for (let index = heading.start + 1; index < end; index += 1) {
          if (/^-\s+/.test(lines[index])) bulletStarts.push(index);
        }
        if (bulletStarts.length < 2) continue;
        const title = document.createElement('h3');
        title.textContent = `拖动条目调整「${heading.title}」顺序`;
        const list = document.createElement('ul');
        list.className = 'sortable';
        const blocks = bulletStarts.map((start, index) => {
          const blockEnd = bulletStarts[index + 1] ?? end;
          return lines.slice(start, blockEnd);
        });
        function syncBlocks() {
          const first = bulletStarts[0];
          const replacement = Array.from(list.children).map(item => JSON.parse(item.dataset.block));
          const next = [...lines.slice(0, first), ...replacement.flat(), ...lines.slice(end)];
          releaseBody.value = next.join('\n');
          renderSortableEntries();
        }
        blocks.forEach((block, index) => {
          const item = document.createElement('li');
          item.draggable = true;
          item.dataset.block = JSON.stringify(block);
          item.textContent = block[0].replace(/^\s*-\s+/, '').trim();
          item.addEventListener('dragstart', () => item.classList.add('dragging'));
          item.addEventListener('dragend', () => item.classList.remove('dragging'));
          item.addEventListener('dragover', event => event.preventDefault());
          item.addEventListener('drop', event => {
            event.preventDefault();
            const dragging = list.querySelector('.dragging');
            if (!dragging || dragging === item) return;
            const ordered = Array.from(list.children);
            const from = ordered.indexOf(dragging);
            const to = ordered.indexOf(item);
            list.insertBefore(dragging, from < to ? item.nextSibling : item);
            syncBlocks();
          });
          list.append(item);
        });
        root.append(title, list);
      }
    }

    function renderGuide(guide, markdown) {
      document.querySelector('#guide-title').textContent = guide.title || `${guide.project || '项目'}升级指南`;
      const sectionRoot = document.querySelector('#sections');
      sectionRoot.replaceChildren();
      for (const title of ['新增功能', '变化内容', '升级注意事项']) {
        const heading = document.createElement('h3');
        heading.textContent = title;
        sectionRoot.append(heading);
        const entries = guide.sections?.[title] || [];
        if (entries.length === 0) {
          const paragraph = document.createElement('p');
          paragraph.textContent = '本版本区间内暂无相关内容。';
          sectionRoot.append(paragraph);
          continue;
        }
        const list = document.createElement('ul');
        for (const entry of entries) {
          const item = document.createElement('li');
          item.textContent = entry;
          list.append(item);
        }
        sectionRoot.append(list);
      }
      currentMarkdown = markdown;
      currentTitle = (guide.title || '升级指南').replace(/[\\/:*?"<>|\s]+/g, '-') || '升级指南';
      document.querySelector('#markdown').textContent = markdown;
      document.querySelector('#result').hidden = false;
      releaseVersion.value = toSelect.value.replace(/^refs\/(?:tags|heads)\//, '');
      releaseDate.value = new Date().toISOString().slice(0, 10);
      releaseBody.value = markdown.split('\n').slice(4).join('\n').trim() + '\n';
      renderSortableEntries();
    }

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
        await navigator.clipboard.writeText(currentMarkdown);
        setStatus('Markdown 已复制到剪贴板。');
      } catch (_) {
        setStatus('无法访问剪贴板，请展开 Markdown 源文后手动复制。', true);
      }
    });

    document.querySelector('#download').addEventListener('click', () => {
      const blob = new Blob([currentMarkdown], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${currentTitle}.md`;
      link.click();
      URL.revokeObjectURL(url);
    });

    releaseBody.addEventListener('input', renderSortableEntries);

    async function updateChangelog(write) {
      const button = document.querySelector(write ? '#write-changelog' : '#preview-changelog');
      button.disabled = true;
      setStatus(write ? '正在写入 CHANGELOG.md…' : '正在生成 CHANGELOG 更新预览…');
      try {
        const response = await fetch(write ? '/api/changelog/write' : '/api/changelog/preview', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ version: releaseVersion.value, date: releaseDate.value, body: releaseBody.value })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '更新 CHANGELOG 失败');
        document.querySelector('#changelog-markdown').textContent = data.markdown;
        document.querySelector('#changelog-preview').hidden = false;
        if (write) {
          renderChangelog(data.changelog);
          setStatus('CHANGELOG.md 已更新。');
        } else {
          setStatus('CHANGELOG 更新预览已生成，请检查完整文件后再写入。');
        }
      } catch (error) {
        setStatus(error.message || '更新 CHANGELOG 失败。', true);
      } finally {
        button.disabled = false;
      }
    }

    document.querySelector('#preview-changelog').addEventListener('click', () => updateChangelog(false));
    document.querySelector('#write-changelog').addEventListener('click', () => updateChangelog(true));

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


def _entry_covers_commit(entry_body: str, commit: dict) -> bool:
    full_hash = str(commit.get("hash", ""))
    short_hash = str(commit.get("short_hash") or full_hash[:7])
    for commit_hash in (full_hash, short_hash):
        if commit_hash and re.search(
            rf"(?<![0-9a-fA-F]){re.escape(commit_hash)}(?![0-9a-fA-F])", entry_body
        ):
            return True

    subject = str(commit.get("subject", "")).strip()
    summary = re.sub(
        r"^(?:feat(?:ure)?|fix|bugfix|hotfix|docs?|chore|refactor|perf|style|test|build|ci)"
        r"(?:\([^)]+\))?\s*[:：]\s*",
        "",
        subject,
        flags=re.IGNORECASE,
    )
    subjects = {candidate for candidate in (subject, summary) if candidate}
    if not subjects:
        return False
    return any(
        re.sub(r"^\s*[-*+]\s+", "", line).strip() in subjects
        for line in entry_body.splitlines()
    )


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

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path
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
            if path == "/timeline":
                body = (Path(__file__).parent / "static" / "timeline.html").read_bytes()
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
            if path == "/api/config":
                self._send_json(200, {"repo": str(repo_path)})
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
                "/api/checklist/preview", "/api/checklist/export", "/api/releases",
                "/api/illustrated/draft", "/api/illustrated/assets", "/api/illustrated/export",
                "/api/timeline/detail",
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
                if path == "/api/timeline/detail":
                    repository = self._repo_for()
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
                    repository = self._repo_for()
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
                    repository = self._repo_for()
                    contributors = list_contributors(
                        repository,
                        str(payload.get("from_tag", "")),
                        str(payload.get("to_tag", "")),
                    )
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
                    repository = self._repo_for()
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
                    final_items = preview_items(items)
                    markdown = payload.get("markdown")
                    if markdown is not None and not isinstance(markdown, str):
                        raise ValueError("版本说明必须是 Markdown 文本。")
                    commits = [
                        {**item, "subject": str(item.get("summary") or item.get("subject") or "").strip()}
                        for item in final_items
                    ]
                    draft = generate_release_draft(
                        repository,
                        str(payload.get("from_tag", "")),
                        str(payload.get("to_tag", "")),
                        title=str(payload.get("title") or "").strip() or None,
                        release_date=str(payload.get("release_date") or "").strip() or None,
                        summary=str(payload.get("summary") or "").strip() or None,
                        installation=str(payload.get("installation") or "").strip() or None,
                        download_url=str(payload.get("download_url") or "").strip() or None,
                        docs_url=str(payload.get("docs_url") or "").strip() or None,
                        acknowledgements=str(payload.get("acknowledgements") or "").strip() or None,
                        selected_commits=commits,
                    )
                    self._send_json(200, {
                        "markdown": markdown if markdown is not None else render_release_markdown(draft),
                        "audience": str(payload.get("audience") or "user"),
                        "pending_count": pending_count(items),
                        "included_count": len(final_items),
                    })
                    return
                if path == "/api/preview":
                    repository = self._repo_for()
                    commits = payload.get("commits") or []
                    if not isinstance(commits, list) or any(not isinstance(item, dict) for item in commits):
                        raise ValueError("提交列表格式无效。")
                    from_ref = str(payload.get("from_tag", ""))
                    to_ref = str(payload.get("to_tag", ""))
                    candidates = list_candidates(repository, from_ref, to_ref)
                    commits = resolve_selected_commits(candidates, commits)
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
                    )
                    markdowns = render_audience_views(
                        draft["title"],
                        commits,
                        release_date=draft["date"],
                        include_other=bool(payload.get("include_other", True)),
                    )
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
                    if supplemental_sections:
                        suffix = "\n".join(supplemental_sections).strip()
                        markdowns = {
                            audience: f"{markdown.rstrip()}\n\n{suffix}\n"
                            for audience, markdown in markdowns.items()
                        }
                    audience = str(payload.get("audience") or "user")
                    if audience not in markdowns:
                        audience = "user"
                    self._send_json(200, {
                        "draft": draft,
                        "markdown": markdowns[audience],
                        "markdowns": markdowns,
                        "included_commit_count": included_commit_count,
                        "excluded_commit_count": len(candidates) - included_commit_count,
                    })
                    return
                if path == "/api/checklist/preview":
                    repository = self._repo_for()
                    items = payload.get("items") or []
                    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                        raise ValueError("发布条目列表格式无效。")
                    checked_items = initialize_items(items)
                    included_items = preview_items(checked_items)
                    from_tag = str(payload.get("from_tag", ""))
                    to_tag = str(payload.get("to_tag", ""))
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
