# Release 文件变更概览

`release` 会在完整 Release Markdown 中汇总版本范围内新增、修改和删除的文件，并保留各路径对应的提交来源。这个示例使用本机合成 Git 仓库，不会修改项目仓库。

安装项目后，在项目根目录运行：

```bash
演示目录="$(mktemp -d "${TMPDIR:-/tmp}/file-change-summary-XXXXXX")"
演示仓库="$演示目录/repository"
python examples/file_change_summary/create_repo.py "$演示仓库"
release-notes-studio release v1.0 v1.1 --repo "$演示仓库" \
  --project "示例项目" \
  --title "示例项目 v1.1 文件变更示例" \
  --date 2025-01-04 \
  --output "$演示目录/发布说明-v1.1.md"
```

生成的 Markdown 保存在演示目录的 `发布说明-v1.1.md`。范围 `v1.0..v1.1` 包含以下文件变化：

- 新增 `src/export.py` 和 `src/validation.py`，各自保留新增它的提交来源。
- 修改 `docs/usage.md` 两次，概览保留两条提交来源。
- 删除 `src/legacy.py`，并保留删除提交来源。

Markdown 中的 `## 文件变更概览` 按新增、修改和删除分组，显示路径、提交主题和短哈希来源。例如：

```markdown
## 文件变更概览

### 新增（2）

- `src/export.py` — feat: 新增批量导出说明 ([02c544c](<https://github.com/example/file-change-summary-demo/commit/02c544c76aa827aaa61f508fb8a146893a4f4d2e>))
- `src/validation.py` — fix: 新增导出目标校验 ([3d984ba](<https://github.com/example/file-change-summary-demo/commit/3d984baca36498f2546df3e18ee3857002f2abf9>))

### 修改（2）

- `docs/usage.md` — feat: 新增批量导出说明 ([02c544c](<https://github.com/example/file-change-summary-demo/commit/02c544c76aa827aaa61f508fb8a146893a4f4d2e>))
- `docs/usage.md` — fix: 更新导出说明并移除旧接口 ([35511f7](<https://github.com/example/file-change-summary-demo/commit/35511f7bb4a8b43e6da68bd96a702dec6ac9b779>))

### 删除（1）

- `src/legacy.py` — fix: 更新导出说明并移除旧接口 ([35511f7](<https://github.com/example/file-change-summary-demo/commit/35511f7bb4a8b43e6da68bd96a702dec6ac9b779>))
```

提交身份与时间固定，重复创建仓库会得到相同的提交哈希。示例仓库配置了虚构的 GitHub `origin`，Markdown 中的哈希链接仅演示来源格式，生成过程不会连接该地址。
