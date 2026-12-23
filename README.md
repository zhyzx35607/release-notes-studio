# 发布说明工作台（Release Notes Studio）

Release Notes Studio 从本地 Git 历史生成中文发布说明、升级指南和 CHANGELOG。它提供命令行工具与本地网页工作台，适合在发布前核对版本范围、筛选提交、编辑条目，并导出可审阅的 Markdown。

安装完成后，`demo` 和普通的本地生成、编辑、导出可在离线环境运行，只需要本机 Python 与 Git，不需要账号或外部服务。项目没有第三方 Python 运行时依赖。可选的 GitHub Release 发布功能需要网络连接，并使用已有的 GitHub 凭据调用 GitHub API。

## 快速开始：四步

### 1. 安装并运行本地演示

需要 Python 3.10 或更高版本以及 Git 2.x 或更高版本。在源码目录运行以下命令，虚拟环境会建在系统临时目录中：

```bash
release_notes_venv="$(mktemp -d "${TMPDIR:-/tmp}/release-notes-studio-venv-XXXXXX")"
python3 -m venv "$release_notes_venv"
. "$release_notes_venv/bin/activate"
python -m pip install .
```

安装完成后，可从任意目录复制运行本地演示：

```bash
release-notes-studio demo
```

演示会在系统临时目录创建独立的示例 Git 仓库，预览 `v1.0.0..v1.1.0` 并生成 Markdown；它不会改动当前仓库。终端会打印示例仓库和 Markdown 的实际路径，供查看或复制。

### 2. 检查版本引用

先查看目标仓库已有的标签、分支和近期提交。标签列表为空时，可以从分支或提交哈希中选择引用：

```bash
repo="/path/to/your/repository"
git -C "$repo" tag --list
git -C "$repo" branch --all
git -C "$repo" log -n 10 --oneline
```

从列表中选出较早的起始引用和较新的目标引用，将下面两个占位值替换成所选引用，再让 `compare` 核对范围内的提交、作者和变更文件：

```bash
from_ref="选择的起始引用"
to_ref="选择的目标引用"
release-notes-studio compare "$from_ref" "$to_ref" --repo "$repo"
```

起始引用不包含在结果中，目标引用包含。命令接受标签、分支或提交哈希。

### 3. 生成发布说明

确认范围无误后，生成 Markdown 文件：

```bash
release-notes-studio generate "$from_ref" "$to_ref" \
  --repo "$repo" \
  --output RELEASE.md
```

此处使用第 2 步选定的引用。相对 `--repo` 和 `--output` 路径都以启动 CLI 时的当前目录为准；指定仓库路径不会改变输出路径的解析位置。

例如，直接生成 `v1.3.0` 的发布说明：

```bash
release-notes-studio generate v1.2.0 v1.3.0 \
  --repo . \
  --output RELEASE-v1.3.0.md
```

也可以从仓库外运行。下面的仓库目录名含中文和空格；相对仓库路径从工作目录解析，导出文件也写入该工作目录：

```bash
cd "/path/to/发布 工作区"
release-notes-studio generate v1.2.0 v1.3.0 \
  --repo "../示例 项目/代码 仓库" \
  --output "发布说明 v1.3.0.md"
```

### 4. 处理引用或空范围错误

如果引用拼错或仓库中不存在，CLI 会提示无法解析版本；`compare` 还会列出当前仓库发现的可用引用。重新查看仓库引用并使用实际标签、分支或提交哈希重试：

```bash
git -C "$repo" tag --list
git -C "$repo" branch --all
git -C "$repo" log -n 10 --oneline
release-notes-studio compare "$from_ref" "$to_ref" --repo "$repo"
```

如果 `compare` 显示“此范围内没有提交”，请检查是否选成了同一个引用，或起止顺序是否相反，再选择确实包含提交的范围。若生成命令显示“此版本范围内没有提交，请调整目录或版本范围后重试”，同样先修正范围后再生成。草稿保存和恢复流程见后文“生成完整 Release 草稿”与“保存、编辑、检查和导出”。

更多首次使用示例见[示例提交和核对命令](examples/first_release/README.md)。

## 功能亮点

- 读取标签、分支或提交之间的 Git 范围，按提交主题自动分为新增功能、修复、性能优化、维护和其他变更。
- 使用 `--path` 和 `--type` 筛选目录与分类；生成条目显示提交短哈希，并在可识别 GitHub `origin` 远程时链接到对应提交，方便回溯来源。
- 在 `generate`、`draft-range` 和 `compare` 之间选择快速导出、逐条编辑或范围预览。
- 通过本地网页审阅提交和变更文件，筛选发布条目，编辑普通读者版与维护者版。
- 保存完整 Release 草稿 JSON，之后可以脱离 Git 继续编辑、检查、比较和导出。
- 在 Release Markdown 中汇总新增、修改和删除的文件，并保留每条路径对应的提交来源。
- 生成升级指南、CHANGELOG、组件版本总览和包含 `metadata.json` 的发布素材包。
- 将已经确认的 Markdown 正文创建为 GitHub Release 草稿，或在明确指定 `--publish` 后正式发布。

## Git 范围和自动分类

所有范围命令都接受 Git 标签、分支或提交哈希。范围遵循 Git 的 `起始引用..目标引用` 语义。起始引用不包含，目标引用包含，提交按从旧到新的顺序处理。

例如，`v1.2.0..v1.3.0` 不会重复列出 `v1.2.0` 对应的提交。目标引用也可以是分支名或完整提交哈希。

下面的写法分别演示普通标签、分支、完整 SHA 和短 SHA。短 SHA 必须能在当前仓库中唯一解析。

```bash
# 普通标签
release-notes-studio generate v1.2.0 v1.3.0 --repo .

# 分支
release-notes-studio generate release/1.2 release/1.3 --repo .

# 完整提交 SHA
release-notes-studio generate \
  0123456789abcdef0123456789abcdef01234567 \
  fedcba9876543210fedcba9876543210fedcba98 --repo .

# 唯一的短提交 SHA
release-notes-studio generate 0123456 fedcba9 --repo .
```

每条命令都读取 `起始引用..目标引用`，因此不含起始提交，含目标提交。

默认分类规则如下。

| 提交主题前缀 | 输出分类 |
| --- | --- |
| `feat:`、`feature:`，包括作用域写法 | 新增功能 |
| `fix:`、`bugfix:`、`hotfix:` | 修复 |
| `perf:` | 性能优化 |
| `docs:`、`chore:`、`refactor:`、`test:`、`build:`、`ci:`、`style:` | 维护 |
| 其他主题 | 其他变更 |

前缀不完整时，工具还会根据中文主题中的“新增”“增加”“添加”“支持”“实现”识别新增功能，根据“修复”“纠正”“解决”“修正”识别修复。其余提交进入其他变更。

破坏性变更会在提交条目和发布说明的升级注意事项中标出。工具识别 Conventional Commits 主题中的 `!`，包括 `feat!:` 和 `fix(api)!:`，也识别正文中的 `BREAKING CHANGE:` 或 `BREAKING-CHANGE:`。迁移步骤仍需要维护者结合实际行为补充。

生成时只读取指定 Git 提交范围内的提交元数据，不分析源码，也不会根据普通措辞推断兼容性。可以用 `--path` 缩小提交范围；只要提交主题带 `!`，或提交正文明确包含上述标记，就会列入单独的升级注意事项。没有明确标记时，终端摘要和 Markdown 都会显示“未发现 BREAKING CHANGE 标记”。

例如，生成 `v1.3.0` 的发布说明并导出 Markdown：

```bash
release-notes-studio generate v1.2.0 v1.3.0 \
  --repo . \
  --output RELEASE-v1.3.0.md
```

终端摘要会保留作者、可复制的完整来源 URL 和原始提示；Markdown 中的来源 URL 是提交链接：

```text
升级注意事项：
- feat(api)!: 移除旧版凭证字段 (`a1b2c3d`)
  作者：张三
  来源 URL：https://github.com/example/project/commit/a1b2c3d...
  原始 BREAKING CHANGE 提示：
  提交主题使用 `!` 标记：feat(api)!: 移除旧版凭证字段
```

上述作者、哈希和 URL 仅用于说明格式；实际内容来自 Git 提交元数据。可运行的合成仓库示例同时演示终端预览和 Markdown 文件导出：[破坏性变更发布说明示例](examples/breaking_changes/README.md)。

建议在破坏性变更的提交正文中说明不兼容变化和已知迁移方式，例如：

```text
feat(config)!: 将 API 地址配置项改名

BREAKING CHANGE: 配置项 `api_url` 已重命名为 `endpoint`。

迁移步骤:
1. 将配置中的 `api_url` 改为 `endpoint`。
2. 部署前确认新配置值指向原 API 地址。
```

提交信息中的迁移步骤是供维护者审阅的原始说明，不代表工具已验证其正确性，也不应省略项目特有的操作细节。

### 目录和类型筛选

`--path` 可以重复指定，路径按仓库相对路径匹配并包含其子目录。筛选以提交为单位：一个提交只要触及任一指定目录，就会整体纳入；不会只保留该目录下的文件。因此，跨目录提交仍是一个完整条目，变更文件中也可能包含未选目录。路径匹配只表示提交触及了所选目录，不代表该提交的全部改动或语义影响都属于对应组件，仍需结合变更文件和实际影响审阅。

`--type` 可以重复指定，值为 `feat`、`fix`、`perf`、`maintenance` 和 `other`。目录筛选与类型筛选可以叠加。筛选只影响输出，不改变 Git 读取范围。

```bash
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --path src/api --path src/web \
  --type feat --type fix \
  --output RELEASE-v1.3.0-api-web.md
```

没有匹配提交时，命令会给出中文提示并停止生成误导性的内容。省略 `--path` 和 `--type` 会读取整个范围。

## `generate` 快速导出

`generate` 直接把版本范围渲染为分类 Markdown，适合已经确认范围、希望快速得到初稿的场景。

```text
release-notes-studio generate 起始版本 目标版本 [选项]
```

常用选项如下。

| 选项 | 作用 |
| --- | --- |
| `--repo PATH` | Git 仓库路径，默认当前目录 |
| `--title TEXT` | 自定义发布说明标题 |
| `--rules PATH` | 读取自定义分类规则 JSON |
| `--path DIR` | 只包含触及目录的提交，可以重复 |
| `--type TYPE` | 只包含指定类型，可以重复 |
| `--exclude-other` | 省略其他变更分类 |
| `-o PATH`、`--output PATH` | 写入 Markdown，省略时输出终端预览 |

生成的条目显示提交短哈希；配置了可识别的 `origin` 远程（例如 GitHub HTTPS 或 SSH 地址）时，短哈希会链接到对应提交页面。链接根据本地 Git 配置生成，不会为了生成说明访问远程；没有 `origin` 或远程地址无法识别时，仍会生成说明并显示普通短哈希，不会因此失败。

```bash
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --output RELEASE-v1.3.0.md
```

生成的 Markdown 条目会以短哈希作为链接文字，并使用完整提交哈希作为链接地址：

```markdown
- 修复批量导出边界问题 ([a1b2c3d](https://github.com/owner/repo/commit/<完整提交哈希>))
```

安装项目后，可以运行 `python scripts/smoke_release_source_links.py` 实跑正式 `release-notes-studio` 命令。脚本会在临时 Git 仓库中生成发布说明，并核对每条发布记录都链接到对应完整提交；没有可识别 GitHub `origin` 的仓库则只保留短哈希。文件变更概览中的路径来源不会被误当成重复的发布记录。成功时会输出 `发布说明提交来源链接冒烟验证通过。`。

每个默认分类都会有明确的标题，空分类会显示暂无相关变更。带有破坏性标记的提交会在正文前出现在升级注意事项中。

### 按顶层目录分组件生成

`--group-by-component` 会在同一份发布说明中按变更文件路径的首段分组，不需要为每个目录单独运行 `generate`。例如，`client/filter.py` 属于 `client` 组件，`server/cache.py` 属于 `server` 组件；仓库根目录文件归入“仓库根目录”，没有文件信息的提交归入“未归类组件”。一个提交若同时修改多个顶层目录，会完整出现在每个相关组件组中，不会拆分提交条目。

```bash
release-notes-studio generate v1.0 v1.1 \
  --repo "/path/to/your/repository" \
  --group-by-component \
  --output RELEASE-v1.1.md
```

来源链接仍依据本地可识别的 GitHub `origin` 生成，不会为了导出访问远程。可运行的合成仓库示例覆盖两个顶层组件、根目录文件和跨组件提交：[按组件分组的发布说明示例](examples/component_release_notes/README.md)。

同一选项也可用于 `commit-summary` 和 `multi-format`；后者会让终端摘要与 Markdown 导出使用相同分组。

## `commit-summary` 查看分类摘要

`commit-summary` 只读取范围并打印分类摘要，适合在生成完整文稿前快速检查提交类型。

```bash
release-notes-studio commit-summary v1.2.0 v1.3.0 --repo .
```

它同样接受 `--rules`。命令只读 Git 历史，不写草稿文件。

## `contributor-summary` 按作者汇总提交

`contributor-summary` 按 Git 作者统计版本范围内的提交数量，并保留各提交哈希，便于核对贡献记录。终端会显示作者统计，Markdown 文件会保存同一范围的作者与提交明细。

```text
release-notes-studio contributor-summary 起始版本 目标版本 --repo 仓库 --markdown-output 文件
```

例如：

```bash
release-notes-studio contributor-summary v1.2.0 v1.3.0 \
  --repo . \
  --markdown-output CONTRIBUTOR-SUMMARY-v1.3.0.md
```

范围遵循 `起始版本..目标版本` 语义：不包含起始引用，包含目标引用。可运行的本地合成仓库示例会同时展示终端摘要和 Markdown 导出：[贡献者摘要示例](examples/contributor_summary/README.md)。

## `multi-format` 同时导出摘要和发布页

`multi-format` 一次读取并分类 Git 版本范围，同时写出便于审阅的终端风格分类摘要和可用于发布页的 Markdown。两个输出来自同一批提交，避免分别运行摘要和 Markdown 命令时范围或分类不一致。

```text
release-notes-studio multi-format 起始版本 目标版本 --repo 仓库路径 --markdown-output 发布页Markdown文件
```

例如：

```bash
release-notes-studio multi-format v1.2.0 v1.3.0 \
  --repo . \
  --markdown-output RELEASE-v1.3.0.md
```

终端摘要直接打印到标准输出，按新增功能、修复、性能优化、维护变更和其他变更分组；发布页 Markdown 写入 `--markdown-output` 指定的文件。范围沿用 `起始版本..目标版本` 语义：不包含起始引用，包含目标引用。两种输出由同一次范围读取生成，包含相同的范围提交；如果本地配置了可识别的 GitHub `origin`，两种输出中的提交短哈希都会链接到对应来源提交，否则显示普通短哈希。链接根据本地 Git 配置生成，不会为了导出访问远程。

可运行的合成仓库示例会导出并核对两种格式：[多格式发布说明示例](examples/multi_format_release/README.md)。

## `draft-range` 逐条编辑范围草稿

`draft-range` 生成带有逐条提交信息的草稿，可以按完整提交哈希修改标题、分类或隐藏条目。`tag-range` 是同一命令的别名。

```bash
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --title "示例项目 v1.3.0 变更说明" \
  --output drafts/changes-v1.3.0.md
```

逐条编辑示例。

```bash
commit_hash=$(git -C . log -1 --format=%H v1.2.0..v1.3.0)
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --entry "$commit_hash=改进批量导出" \
  --category "$commit_hash=新增功能" \
  --hide "$commit_hash" \
  --merge-duplicates \
  --output drafts/changes-v1.3.0.md
```

常用选项如下。

- `--entry HASH=标题` 修改条目标题，可以重复。
- `--category HASH=分类` 修改条目分类，可以重复。
- `--hide HASH` 隐藏指定提交，可以重复。
- `--merge-duplicates` 按分类合并相同标题的条目，并保留来源提交信息。
- `-o`、`--output` 和 `--output-file` 指定 Markdown 文件。

完整哈希可以用 `git log --format=%H 起始引用..目标引用` 查看。输出文件已经存在时不会覆盖。这个命令只写草稿，不创建 Git 提交，也不移动标签。

### 合并历史范围预览与导出

`draft-range --preview` 按 Git 的可达范围读取提交，因此会包含范围内的普通提交、分支提交和合并提交。起始引用不包含，目标引用包含，目标引用之后的提交会被排除；预览 JSON 中的合并提交保留完整哈希、合并标记和原始正文。确认范围后，去掉 `--preview` 即可通过同一正式 CLI 导出 Markdown：

```bash
release-notes-studio draft-range v1.0.0 v1.1.0 --repo . --preview
release-notes-studio draft-range v1.0.0 v1.1.0 --repo . \
  --title "项目 v1.1.0 发布说明" \
  --output drafts/release-v1.1.0.md
```

仓库中的 `scripts/smoke_release_merge_range.py` 会真实创建 `--no-ff` 合并历史，调用上述正式入口，核对主线提交、分支提交、合并提交、范围边界、完整哈希和导出内容。建议在依赖同步完成后运行 `python scripts/smoke_release_merge_range.py --artifact-dir "$TMPDIR/merge-range-artifacts"`；日志、预览 JSON、Markdown 和核验结果会保留在指定目录。依赖同步、构建隔离或安装失败属于环境准备问题；只有依赖就绪后正式 CLI 或该烟测断言失败，才属于产品实现问题。

### 核对草稿中未覆盖的提交

编辑或整理 Markdown 草稿后，可以检查 Git 范围内还有哪些提交没有体现在草稿中。该模式只读取草稿，不会改写文件。

```bash
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --preview-unmatched \
  --draft-file drafts/changes-v1.3.0.md
```

结果以 JSON 输出，`unmatched_commits` 按 Git 范围从旧到新列出未匹配提交，每项包含完整哈希、短哈希和提交主题。草稿中出现提交的完整或短哈希，或条目行与提交主题（也支持去掉 Conventional Commit 前缀后的主题）精确一致时，该提交视为已覆盖。`--hide` 隐藏的条目不会写入 Markdown，因此会出现在未匹配结果中。空列表表示草稿覆盖了范围内的所有提交。

### 审阅标准 Git 撤销关系

`generate` 只把标准 `git revert` 提交正文中单独一行的 `This reverts commit <完整哈希>.` 视为可确认的撤销关系。哈希必须是完整的 40 位或 64 位提交哈希，并且能在当前本地仓库中解析。当原始提交和撤销提交都在发布范围内且撤销关系可双向确认时，两条记录会统一列在“已撤销变更”专节中，并保留相互关联说明；当撤销目标不在范围内时，Markdown 会新增“撤销提交待人工审阅”段落，明确说明该提交撤回了较早变更，并列出撤销提交来源和范围外目标的完整哈希。

“已撤销”（`reverted`）表示标准 `git revert` 明确撤回了目标提交的改动；“已恢复”（`restored`）表示后续标准 `git revert` 又撤销了那条撤销提交，从提交关系上重新应用了原改动。它们描述的是可由提交哈希确认的历史关系，不等于工具验证了当前代码状态。命令不会按相似标题猜测目标；短哈希、缺少或歧义目标以及连续撤销都需要人工核对。生成条目中的短哈希在 `origin` 是可识别的 GitHub 远程地址时会链接到来源提交；该链接由本地 Git 配置生成，不会为了生成说明访问远程。

可运行的合成仓库演示会分别导出范围内完整撤销对和范围外目标的 Markdown，并展示来源提交链接：[标准撤销关系示例](examples/reverted_changes/README.md)。另一个最小演示展示“提交—撤销—撤销撤销”的关系，可运行 `generate` 查看完整范围：[撤销后重新恢复示例](examples/revert_reapply/README.md)。

## `compare` 先核对范围

`compare` 列出范围内的提交、作者和变更文件，并汇总提交数、文件数和作者。它适合在保存 Release 草稿前确认边界。

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo .
```

使用 `--json` 可以得到脚本使用的完整比较结果。

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo . --json
```

确认后可以直接生成 Markdown 草稿。

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo . \
  --draft --draft-output drafts/release-v1.3.0.md \
  --project "示例项目" \
  --title "示例项目 v1.3.0 发布说明"
```

`--create-draft` 和 `--update-draft` 是 `--draft` 的别名。`--draft-output` 与 `--output` 等价。范围为空时仍可使用预览核对引用，但不会生成空草稿。

## 审阅 Git 工作树变更

需要检查尚未提交到 Git 历史的文件时，可以使用 `collect_worktree_changes`。它读取相对于 `HEAD` 的暂存、未暂存、未跟踪、重命名、复制、删除和冲突状态，并返回与提交条目兼容的数据。

```python
from pathlib import Path
from release_notes_studio.core import (
    collect_worktree_changes,
    classify_commits,
    render_markdown,
)

changes = classify_commits(collect_worktree_changes("."))
markdown = render_markdown("工作树变更", changes, include_empty_categories=True)
Path("WORKTREE-CHANGES.md").write_text(markdown, encoding="utf-8")
```

干净工作树返回空列表。每个条目包含状态和路径信息，重命名或复制还会保留原路径。这个 API 只读取 Git 状态和 `HEAD` 元数据，不修改文件或 Git 历史。

## 本地网页审阅

启动本地工作台。

```bash
release-notes-studio web --repo .
```

默认地址是 `http://localhost:8000`。可以指定监听地址或端口。

```bash
release-notes-studio web --repo . --host 127.0.0.1 --port 8080
```

默认启动后打开 `http://localhost:8000/commit-range-draft`；如果使用上面的自定义端口命令，则打开 `http://127.0.0.1:8080/commit-range-draft`。在提交范围原稿页读取 Git 标签或提交范围，点击“生成 Markdown”查看中文内容和网页预览，再点击“下载当前 Markdown”保存文件。

网页工作流通常按以下顺序进行。

1. 在范围区填写起始引用与目标引用，点击“读取提交范围”核对提交、作者和变更文件。
2. 读取候选提交，取消不应进入本次发布的内部提交或临时提交。
3. 逐条修改标题、分类和可见性，查看提交记录与变更文件。
4. 点击“生成 Markdown”，检查中文发布说明和即时预览；需要时可直接编辑 Markdown 原稿。
5. 保存草稿，之后可以用同一范围重新打开并继续编辑。
6. 点击“下载当前 Markdown”，保存并审阅当前原稿文件。

### 导出离线图文包

在网页工作台生成或编辑当前 Markdown 后，点击“下载 ZIP 图文包”。网页按钮通过 `/api/illustrated/export` 生成该 ZIP。下载的 ZIP 根目录包含按标题安全化命名的 Markdown 文件、`preview.html` 和 `images/` 目录。`images/` 中会收录正文 Markdown 引用的图片。需要加入图片时，先在网页工作台上传截图并将其插入正文，再导出图文包。解压后直接打开根目录的 `preview.html`，即可在离线环境中预览，正文中的相对图片路径仍然有效。

网页只服务于本机，不需要单独部署后端或配置外部 API。工作台保存的完整 Release 草稿与命令行 JSON 草稿使用同一种格式，可以在两种入口之间继续处理。

## 生成完整 Release 草稿

`release` 在分类变更之外还包含标题、摘要、日期、安装提示、下载地址、文档地址、致谢和升级注意事项，适合发布前整理完整文稿。

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --project "示例项目" \
  --title "示例项目 v1.3.0" \
  --draft-output drafts/release-v1.3.0.json \
  --output drafts/release-v1.3.0.md
```

`--draft-output` 保存可以重新编辑的 JSON，`--output` 写出当前 Markdown。只指定前者也可以先保存工作稿，之后再导出。`--preview` 会在写入或复制后同时打印 Markdown，`--copy` 会尝试复制到系统剪贴板。

完整 Release Markdown 会在 `文件变更概览` 中按新增、修改和删除列出版本范围内的文件，并为每条路径保留提交主题和短哈希来源，方便复核文件变化与发布条目之间的对应关系。使用 `--output` 导出且未指定 `--preview` 时，终端也会显示同一份分类概览。可运行的本地合成仓库示例演示了多次修改同一路径及对应来源：[文件变更概览示例](examples/file_change_summary/README.md)。

需要从范围中选择特定提交时，可以重复指定完整哈希。

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --commit 0123456789abcdef0123456789abcdef01234567 \
  --commit fedcba9876543210fedcba9876543210fedcba98 \
  --draft-output drafts/release-v1.3.0.json
```

也可以使用 `--select-commits` 交互查看作者、时间和变更文件，再选择发布范围。常用的完整 Release 选项如下。

| 选项 | 作用 |
| --- | --- |
| `--project` | 项目名称，默认使用仓库目录名 |
| `--title` | 自定义标题 |
| `--date YYYY-MM-DD` | 发布日期，默认今天 |
| `--summary TEXT` | 自定义发布摘要 |
| `--body-file PATH` | 使用已有 Markdown 作为变更正文 |
| `--installation TEXT` | 安装或升级提示 |
| `--download-url URL` | 版本下载地址 |
| `--docs-url URL` | 文档地址 |
| `--acknowledgements TEXT` | 致谢信息 |
| `--contributor-credits` | 根据范围自动生成贡献者致谢 |
| `--prerelease-stage alpha\|beta\|rc` | 生成预发布标签 |
| `--prerelease-number N` | 预发布序号，需同时指定阶段 |
| `--commit HASH` | 只纳入指定提交，可以重复 |
| `--select-commits` | 交互选择提交 |
| `--draft-output PATH` | 保存可编辑 JSON 草稿 |
| `-o PATH`、`--output PATH` | 保存 Markdown |

`github-release-draft` 是 `release` 的别名，输出适合粘贴到 GitHub 发布页的标题、变更内容和升级提示。两个命令都只在本地预览或保存文件，不会上传 GitHub，也不会创建 Git 提交。

### 预发布版本

指定预发布阶段可以让草稿使用 Alpha、Beta 或候选版 RC 标签格式。

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --prerelease-stage rc --prerelease-number 2 \
  --draft-output drafts/release-v1.3.0-rc.2.json
```

不指定阶段时按正式版本处理。预发布标签和正文中的版本信息来自同一份草稿，编辑后应再次检查版本号。

## 保存、编辑、检查和导出

保存后的 JSON 草稿可以脱离 Git 继续处理。下面的命令都不会重新读取 Git 范围。

### 编辑正文

使用编辑器打开草稿中的当前受众，或用指定的 UTF-8 Markdown 替换正文。

```bash
release-notes-studio release-edit drafts/release-v1.3.0.json \
  --markdown-file drafts/release-v1.3.0-edited.md \
  --audience user
```

省略 `--markdown-file` 时，命令使用 `VISUAL` 或 `EDITOR`。`--audience` 可以选择 `user` 或 `developer`，省略时沿用草稿保存的受众。

### 检查发布就绪状态

```bash
release-notes-studio release-check drafts/release-v1.3.0.json \
  --audience user --timeout 10
```

检查会核对版本、分类内容、未处理占位符、链接和来源追溯。它只读草稿，不修改文件。需要脚本处理时加入 `--json`。

### 原样导出 Markdown

```bash
release-notes-studio release-export drafts/release-v1.3.0.json \
  --audience user --output RELEASE-v1.3.0.md
```

导出会保留人工编辑的标题、段落和条目顺序，不重新分类。省略 `--output` 时输出到终端。

### 导出发布素材包

```bash
release-notes-studio release-bundle-export drafts/release-v1.3.0.json \
  --output-dir dist/release-v1.3.0 --audience user
```

目录中会生成 `release-notes.md` 和 `metadata.json`。元数据包含标题、版本、起止引用、受众和按分类解析的条目，适合交给后续发布脚本或静态站点。

### 比较两个草稿

```bash
release-notes-studio release-diff \
  drafts/release-v1.2.0.json drafts/release-v1.3.0.json \
  --audience user --output drafts/release-diff.md
```

`release-diff` 比较两个保存草稿的 Markdown 正文。也可以用 `--draft-source` 指定草稿文件或目录，再用两个版本号查找草稿。

## 用户版和开发者版

`audiences` 从同一个 Git 范围保存两份受众稿件。用户版突出功能、修复和体验变化，开发者版保留完整分类和技术细节。

```bash
release-notes-studio audiences v1.2.0 v1.3.0 --repo . \
  --project "示例项目" \
  --title "示例项目 v1.3.0 发布说明" \
  --workspace drafts/audiences/v1.3.0 \
  --preview both --export-dir dist/release-v1.3.0
```

`--preview user`、`--preview developer` 和 `--preview both` 控制终端预览。`--export-dir` 会写出 `user.md` 和 `developer.md`。`--edit` 依次使用 `VISUAL` 或 `EDITOR` 编辑两份稿件。`--regenerate` 根据当前 Git 范围刷新尚未人工编辑的稿件，并保留已经编辑的内容。

省略 `--workspace` 时，工作区位于仓库的 `.release-notes-studio/audience-variants/<目标版本>/`。后续可重复执行同一命令继续使用该工作区。

`--export-dir` 目录会生成两个文件，`user.md` 是用户版，`developer.md` 是开发者版。使用 `--preview both` 可以在终端同时预览这两个版本。

### 受众预览烟测

需要直接为发布页面准备某一种读者版本时，可以在正式 `release` 入口指定 `--audience user` 或 `--audience developer`。每次命令生成一个版本；省略 `--output` 时在终端预览，指定 `--output` 可导出 Markdown，配合 `--preview` 可同时预览和导出。该模式从 Git 提交分类生成精简内容，不含完整 Release 草稿中的摘要、安装或下载元数据，因此不能与 `--body-file`、`--template`、完整草稿元数据选项或 `--draft-output` 混用；需要保存和编辑双版本时继续使用上面的 `audiences` 命令。

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --audience user --output dist/release-v1.3.0-user.md --preview
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --audience developer --output dist/release-v1.3.0-developer.md --preview
```

`examples/audience_preview/` 提供本地合成 Git 仓库生成器和命令示例。独立烟测会在临时目录调用生成器，再通过正式 `release --audience` 入口分别预览和导出用户版、开发者版，并核对预览、Markdown 文件以及内部重构条目的可见性。

在仓库根目录执行：

```bash
python scripts/smoke_release_audience_preview.py
```

## 升级指南

`upgrade` 从两个 Git 引用生成独立的升级指南。

命令格式：

```text
release-notes-studio upgrade <起始版本> <目标版本> --repo . --output UPGRADE.md
```

例如，从 `v1.2.0` 升级到 `v1.3.0`：

```bash
release-notes-studio upgrade v1.2.0 v1.3.0 --repo . \
  --project "示例项目" --output UPGRADE-v1.3.0.md --edit
```

指南包含新增功能、变化内容和升级注意事项。也可以省略 `--edit`，先生成文件，再用任意 Markdown 编辑器打开。使用 `--edit` 时，命令会先写出文件，再调用 `VISUAL` 或 `EDITOR` 中配置的编辑器，因此必须同时指定 `--output`；例如：

```bash
VISUAL="code --wait" release-notes-studio upgrade v1.2.0 v1.3.0 \
  --repo . --output UPGRADE-v1.3.0.md --edit
```

生成的指南可作为初稿。请核对破坏性变更并补齐提交中没有写明的迁移操作；可以在相关注意事项下手工加入明确的 `迁移步骤:` 列表，再检查版本适用范围、配置变更、执行顺序和回退方式。`--edit` 只打开 Markdown 供维护者编辑，不会替维护者推断、补写或验证迁移动作。工具只生成文稿，不会执行迁移、修改配置或创建提交。

## GitHub Release 正文与发布

### 导出 GitHub Release 正文

已有保存草稿时，用 `release-body` 导出适合 GitHub Release 的正文。

```bash
release-notes-studio release-body v1.3.0 \
  --draft-source drafts/release-v1.3.0.json \
  --audience user --output RELEASE-v1.3.0.md
```

命令将 Markdown 正文写入标准输出或指定文件，并把规范化版本标签写入标准错误。它只导出文本，不访问 GitHub。

### 创建或发布 Release

`publish` 需要一个已经存在的本地标签和确认后的 Markdown 文件。默认创建 GitHub Release 草稿。

```bash
release-notes-studio publish v1.3.0 --repo . \
  --repository owner/name \
  --title "示例项目 v1.3.0" \
  --body-file RELEASE-v1.3.0.md
```

检查预览后，需要正式发布时显式加入 `--publish`。

```bash
release-notes-studio publish v1.3.0 --repo . \
  --repository owner/name \
  --title "示例项目 v1.3.0" \
  --body-file RELEASE-v1.3.0.md \
  --publish
```

`--yes` 可以跳过交互确认。`--repository` 省略时，工具读取 `GITHUB_REPOSITORY` 或 `origin` 远端。凭据可以来自已经登录的 `gh`，也可以来自 `RELEASE_NOTES_GITHUB_TOKEN`、`GH_TOKEN`、`GITHUB_TOKEN` 或 `GITHUB_ACCESS_TOKEN`。发布前工具会核对本地标签和远端标签指向的提交，二者不一致时不会创建 Release。

## CHANGELOG 和组件总览

### 更新 CHANGELOG

`changelog` 默认只预览条目，加入 `--write` 才写入文件。

```bash
release-notes-studio changelog v1.2.0 v1.3.0 --repo . \
  --version 1.3.0 --date 2026-12-19 \
  --file CHANGELOG.md --write
```

省略 `--version` 时使用目标引用，省略 `--date` 时使用当天日期。`--file` 默认是仓库根目录的 `CHANGELOG.md`。

已有多个草稿时，可以统一转换为标准 CHANGELOG。

```bash
release-notes-studio changelog-export \
  drafts/release-v1.2.0.json drafts/release-v1.3.0.json \
  --title "更新日志" --output CHANGELOG.md
```

省略 `--output` 时输出到终端。输入可以是 Markdown 或 JSON，也可以一次指定多个文件。

### 按版本和分类筛选 CHANGELOG

`changelog-filter` 会在现有 CHANGELOG 中按文件从上到下的版本顺序筛选，起止版本均包含。版本名称应与 CHANGELOG 标题一致，版本号开头的 `v` 可以省略；省略任一端时会从文件首个版本或延续到末个版本。重复指定 `--section` 可保留多个分类，不指定则保留范围内的全部正文。

```bash
release-notes-studio changelog-filter \
  --file CHANGELOG.md \
  --from-version 1.2.0 --to-version 1.3.0 \
  --section Added --section Fixed \
  --output CHANGELOG-1.2-to-1.3.md
```

省略 `--output` 时在终端预览。分类支持 `Added`、`Changed`、`Fixed`、`Deprecated`、`Removed`、`Security` 及常见中文别名。没有匹配内容时会提示用户，并且不会创建或覆盖导出文件。完整示例见 `examples/section_filter/`。

### 合并组件版本总览

`overview` 将多个组件草稿合并成一份版本总览，`component-overview` 是别名。

多组件项目可以对同一 Git 范围分别按组件目录生成草稿，再合并。例如，客户端与服务端目录分别筛选如下：

```bash
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --path packages/client --output drafts/client.md
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --path services/api --output drafts/server.md
release-notes-studio overview drafts/client.md drafts/server.md \
  --component "客户端" --component "服务端" --output overview.md
```

同一提交若触及两个所选目录，会分别出现在两个组件草稿中；这表示路径命中，不表示提交的全部改动或语义影响都只属于这两个组件。

```bash
release-notes-studio overview drafts/client.md drafts/server.md \
  --component "客户端" --component "服务端" \
  --order 1,0 --title "产品版本总览" \
  --output overview.md
```

`--component` 可以重复，`--components` 可以用逗号提供名称列表。`--order` 支持组件名称或从零开始的序号，可以重复指定。`--summary` 和 `--date` 用于补充总览信息。

## 自定义分类规则

`generate`、`commit-summary`、`draft-range` 和 `compare` 都支持 `--rules PATH`。规则文件是 JSON 数组，每项必须有 `pattern` 和 `category` 字符串。`pattern` 按正则表达式匹配提交主题与正文，数组按顺序检查，第一条匹配规则决定分类。

```json
[
  {
    "pattern": "^perf(?:\\([^)]*\\))?!?[:：]",
    "category": "性能优化"
  },
  {
    "pattern": "^docs(?:\\([^)]*\\))?!?[:：]",
    "category": "文档"
  },
  {
    "pattern": "安全|security",
    "category": "安全修复"
  }
]
```

使用规则文件。

```bash
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --rules examples/rules.json --output RELEASE.md
```

规则匹配后仍会保留破坏性变更识别。没有规则匹配的提交继续使用默认前缀和中文关键词分类。

## 模板

模板用于保存仓库专属的标题格式和分类顺序。

```bash
release-notes-studio template save public \
  --repo . \
  --title-format "{project} {version} 发布说明" \
  --category-order "新增功能,修复,性能优化,维护,其他变更"

release-notes-studio template list --repo .
```

标题格式支持 `{project}` 和 `{version}`。模板只影响后续生成时的默认展示，不改写 Git 历史。

## 常见工作流

### 快速发布

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo .
release-notes-studio generate v1.2.0 v1.3.0 --repo . -o RELEASE-v1.3.0.md
```

### 需要人工审阅

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo .
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --project "示例项目" \
  --draft-output drafts/release-v1.3.0.json
release-notes-studio web --repo .
release-notes-studio release-check drafts/release-v1.3.0.json --audience user
release-notes-studio release-export drafts/release-v1.3.0.json \
  --audience user --output RELEASE-v1.3.0.md
```

### 导出并发布

```bash
release-notes-studio release-body v1.3.0 \
  --draft-source drafts/release-v1.3.0.json \
  --audience user --output RELEASE-v1.3.0.md
release-notes-studio publish v1.3.0 --repo . \
  --repository owner/name --title "示例项目 v1.3.0" \
  --body-file RELEASE-v1.3.0.md
```

发布前应由维护者确认版本范围、破坏性变更、升级步骤、外部链接和 Markdown 正文。工具会生成和检查文稿，不会替你执行应用升级步骤。

## 常见错误提示

命令行会在错误正文前加 `错误：`。工作树路径不是有效 Git 仓库时会显示以下提示。

```text
无法读取 Git 工作树“...”：请确认目录是有效的 Git 仓库
```

仓库还没有任何提交时会显示以下提示。

```text
无法读取 Git 工作树“...”：当前仓库没有 HEAD 提交
```

版本范围中的标签或提交不存在时会显示以下提示。

```text
无法在仓库中解析版本“...”，请检查标签或提交是否存在
```

范围没有提交时，比较命令仍可用于核对引用，并会提示“此范围内没有提交”。生成命令会提示“此版本范围内没有提交，请调整目录或版本范围后重试”，目录筛选没有匹配项时也会给出相同方向的提示。

## 开发和测试

安装项目后，可以运行完整测试套件：

```bash
python -m unittest discover -s tests -v
```

也可以先运行命令行冒烟检查。

```bash
python -m release_notes_studio smoke --repo .
```

在源码仓库根目录运行以下脚本，验证从干净的虚拟环境安装、在仓库外执行 `demo` 和检查生成文件的完整流程。

```bash
python3 scripts/smoke_release_first_run.py
```

仓库中的 `scripts/` 文件按功能提供更小的验证场景，例如范围读取、分类、草稿编辑、素材包导出和 GitHub API 流程。它们会在临时目录中创建测试仓库。网页自动化脚本需要单独安装 Playwright 和浏览器，普通命令行功能不需要这些依赖。

### 按 CI 工作流在本地复现

可以在仓库根目录按 `.github/workflows/ci.yml` 中的 `run` 步骤顺序执行以下命令。工作流为临时文件使用仓库内的 `.tmp` 目录；本地复现时先设置同样的环境变量。系统 Python 若因 PEP 668 拒绝 `python -m pip install .`，先创建并启用仓库内虚拟环境，再执行这些命令。

```bash
mkdir -p .tmp
python3 -m venv .tmp/ci-local-venv
. .tmp/ci-local-venv/bin/activate
export TMPDIR="$PWD/.tmp"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers"

python -m pip install .
python -m compileall -q release_notes_studio tests
python -m unittest discover -s tests -v
python scripts/smoke_current_head_ci_recovery.py
release-notes overview --help
release-notes-studio smoke --repo .
python scripts/smoke_release_source_links.py
python scripts/smoke_release_multi_format.py
python scripts/smoke_release_reverted_changes.py
python scripts/smoke_release_revert_reapply.py
python scripts/smoke_release_merge_range.py

python -m pip install playwright
python -m playwright install --with-deps chromium
python scripts/smoke_selected_release_entries.py
python scripts/smoke_changelog_history_filter.py
python scripts/smoke_release_source_review.py
python scripts/smoke_component_release_notes.py
python scripts/smoke_path_scoped_release_notes.py
python scripts/smoke_editorial_draft.py
python scripts/smoke_release_tag_draft.py
python scripts/smoke_git_release_draft.py
python scripts/smoke_changelog_file.py
python scripts/smoke_release_section_filter.py
python scripts/smoke_changelog_breaking_changes.py
python scripts/smoke_release_breaking_changes.py
python scripts/smoke_breaking_migration_guide.py
python scripts/smoke_release_note_categories.py
python scripts/smoke_change_categories.py
python scripts/smoke_release_contributors.py
python scripts/smoke_release_draft_edit.py
python scripts/smoke_release_draft_diff.py
python scripts/smoke_release_readiness.py
python scripts/smoke_audience_editions.py
python scripts/smoke_audience_release_notes.py
python scripts/smoke_release_audience_versions.py
python scripts/smoke_release_audience_preview.py
python scripts/smoke_github_release_body.py
python scripts/smoke_github_release_draft.py
python scripts/smoke_release_note_templates.py
python scripts/smoke_release_bundle_export.py
python scripts/smoke_offline_release_html.py
```

如需单独验证网页发布说明下载流程，可运行 `python scripts/smoke_release_web_download_recovery.py`。

`python scripts/smoke_offline_release_html.py` 通过正式网页 API 上传图片并导出 ZIP，移动解压目录后再以 `file://` 打开 `preview.html`。浏览器验证会确认断网后页面仍可显示本地图片。

浏览器验证会优先使用 Playwright 报告的可执行文件；如果该路径失效，脚本会在 `PLAYWRIGHT_BROWSERS_PATH` 指定的缓存中查找 Chromium。需要固定浏览器文件时，可显式设置 `PLAYWRIGHT_CHROMIUM_EXECUTABLE`。例如：

```bash
export TMPDIR="$PWD/.tmp"
export PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright"
python scripts/smoke_offline_release_html.py
```

如果使用自定义 Chromium，也可以这样运行：

```bash
PLAYWRIGHT_CHROMIUM_EXECUTABLE="/path/to/chrome" \
  python scripts/smoke_offline_release_html.py
```

显式指定的文件必须真实存在且可执行；脚本找不到浏览器时会直接失败，不会跳过断网浏览器验收。

下面的浏览器验证会创建临时 Git 标签范围、启动正式网页入口，并实际下载发布说明，再核对下载内容与预览一致。先安装 Playwright Python 包并准备 Chromium，再运行：

该脚本在临时 Git 仓库的 `v1.0..v1.1` 标签范围中验证提交筛选，并通过正式网页入口生成预览和下载 Markdown：

```bash
python -m pip install playwright
python -m playwright install chromium
python scripts/smoke_release_web_download_recovery.py
```

## 限制

- 工具依赖本地 Git 历史。范围引用不存在、仓库路径无效或不是 Git 仓库时，命令会报错。
- 自动分类依据提交主题和正文，无法替代维护者对公开措辞的审核。
- 升级步骤、迁移顺序和配置改名示例需要维护者填写，工具不会执行迁移。
- GitHub 发布需要网络连接、有效凭据和对目标仓库的写入权限。
- `publish` 使用已经存在的本地标签，不创建标签，也不推送标签。

## 许可证

本项目使用 [MIT License](LICENSE)。
