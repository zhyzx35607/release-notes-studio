# Release Notes Studio · 发布说明工作台

从本地 Git 历史生成可审阅、可编辑的中文发布说明。给定起止标签，工具会读取真实提交，按「新增功能」「修复」「性能优化」「维护」「其他变更」整理草稿；你可以在命令行导出 Markdown，也可以在本地网页中筛选提交、调整分类、修改文字并预览最终内容。

项目本体没有第三方 Python 运行时依赖，生成和审阅在本地完成，无需账号、令牌或外部生成服务。读取 Git 历史需要安装 Git。可选的 GitHub Release 发布功能会调用 GitHub API，并使用你已有的 GitHub 凭据。

## 功能亮点

- 按 Git 标签、分支或提交范围读取真实变更，整理新增功能、修复、性能优化、维护和其他变更。
- 在命令行或本地网页中编辑版本草稿、审阅提交与文件，并预览和导出 Markdown。
- 在完整 Release 草稿中逐条编辑条目标题和正文，分别维护普通读者精简版与维护者完整版，实时查看最终 Markdown 预览并复制或下载当前版本。
- 从同一份完整 Release 草稿分别整理用户版和开发者版：人工筛选用户版条目、保留开发者版完整内容；破坏性变更和迁移说明始终保留，保存后可重新打开。
- 将 Release 草稿导出为可离线使用的网站公告组件，支持明暗主题，并在浏览器中记住已读版本。
- 为完整 Release 草稿选择 Alpha、Beta 或候选版 RC 阶段，按基础版本生成规范预发布标签，并在预览和导出中保持一致。
- 为当前版本草稿补充可执行的升级步骤、配置项改名示例和人工恢复说明，升级指南会随版本说明一起保存和导出。
- 在提交范围草稿中标出可精确识别的撤销关系，供发布者人工复核后再决定如何呈现。
- 比较版本范围、检查 CHANGELOG 覆盖情况、生成用户版与开发者版说明，并可选发布为 GitHub Release。

## 快速运行

下面的快速开始以 `v1.2.0` 和 `v1.3.0` 为例，演示从两个实际存在的 Git 标签生成并审阅版本草稿。范围采用 Git 的 `起始标签..目标标签` 语义，不包含起始标签，包含目标标签。

### 安装

需要 Python 3.10 或更高版本，以及 Git。在源码目录中安装命令行入口：

```bash
python3 -m pip install .
```

建议在项目专用的虚拟环境中安装，避免与系统 Python 的其他依赖互相影响：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

Windows PowerShell 的激活命令为 `.venv\\Scripts\\Activate.ps1`。安装完成后可以运行
`release-notes-studio --help` 检查命令行入口是否可用。也可以不安装入口，直接使用
`python3 -m release_notes_studio` 运行同样的命令。

如果希望直接从 GitHub 安装，可使用 `pipx`：

```bash
pipx install "git+https://github.com/zhyzx35607/release-notes-studio.git"
```

### 同一份 Git 范围生成双受众版本

`audiences` 使用同一仓库和起止 Git 引用生成用户版与开发者版。用户版面向普通读者，突出新功能、修复与体验优化；开发者版保留完整分类和技术细节。两版都保留版本标题、发布日期及升级注意事项。某分类没有内容时会显示“本版本暂无相关变更”，避免读者误以为内容遗漏。

例如，先在目标仓库中确认 `v1.2.0` 和 `v1.3.0` 标签存在，再运行：

```bash
release-notes-studio audiences v1.2.0 v1.3.0 --repo ./my-project \
  --project "示例项目" --title "示例项目 v1.3.0 发布说明" \
  --workspace ./drafts/v1.3.0 \
  --preview both --export-dir ./release-notes
```

命令按 `v1.2.0..v1.3.0` 读取同一组真实提交，并在终端依次预览两版；`--preview user` 或 `--preview developer` 可单独预览。`--export-dir` 会分别写出 `user.md` 和 `developer.md`，标题、版本信息和 Markdown 正文均可直接审阅。`--workspace` 保存两版工作稿和来源信息；后续再次运行同一命令可继续使用该工作区。省略它时，工作区默认位于仓库的 `.release-notes-studio/audience-variants/<目标版本>/`。

如需先用本地编辑器逐份修改 Markdown，再预览并导出，可设置 `VISUAL` 或 `EDITOR` 并加上 `--edit`：

```bash
EDITOR=nano release-notes-studio audiences v1.2.0 v1.3.0 --repo ./my-project \
  --workspace ./drafts/v1.3.0 --edit --preview both \
  --export-dir ./release-notes
```

未识别到某类变更时，两版都会在对应分类下明确标注暂无相关变更；如果用户版和开发者版之间没有内容差异，也可在导出后分别核对两个文件。需要根据新增提交刷新已有工作稿时使用 `--regenerate`，人工编辑过的版本会保留。

安装完成后，在目标仓库中确认标签存在：

```bash
git tag --sort=version:refname
```

### 命令行生成草稿

`generate` 会按提交前缀和主题将范围内的提交归入新增功能、修复、性能优化、维护和其他变更，并导出 Markdown：

```bash
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --title "示例项目 v1.3.0 发布说明" \
  --output RELEASE-v1.3.0.md
```

`generate` 会将 `feat!:`、`fix(api)!:` 等主题标记，以及正文中的 `BREAKING CHANGE:` 或 `BREAKING-CHANGE:` 识别为破坏性变更，并在分类摘要之前集中列出「升级注意事项」；对应提交仍会在分类条目中标注「破坏性变更」。如果没有识别到不兼容变更，会明确显示「暂无特殊升级注意事项。」。该提示会保留在 `--type` 筛选结果和 Markdown 文件中，方便发布者先审阅迁移影响，再查看其他变更；实际迁移步骤应由维护者确认后补充。

可用可重复的 `--type` 只导出指定分类及其提交。支持的类型值为 `feat`（新增功能）、`fix`（修复）、`perf`（性能优化）、`maintenance`（维护）和 `other`（其他变更）；例如只导出新增功能和修复：

```bash
release-notes-studio generate v1.2.0 v1.3.0 --repo . \
  --type feat --type fix \
  --output RELEASE-v1.3.0.md
```

该筛选仅影响导出的发布说明内容，不改变读取的 Git 版本范围。所选类型没有匹配的提交时，命令会显示简体中文提示「所选类型没有匹配的提交。」。

可重复指定 `--path`，按仓库相对目录筛选提交。下面的命令会创建带有 `v1.2.0` 和 `v1.3.0` 标签的临时 Git 仓库，演示 API 和 Web 组件筛选、无匹配目录提示，以及省略 `--path` 时的默认范围。运行前需要完成上文的 CLI 安装。

```bash
(
  set -eu
  demo_repo=$(mktemp -d)
  trap 'rm -rf "$demo_repo"' EXIT

  git -C "$demo_repo" init -q
  git -C "$demo_repo" config user.name "发布说明示例"
  git -C "$demo_repo" config user.email "release-notes-example@example.invalid"
  mkdir -p "$demo_repo/src/api" "$demo_repo/src/web" "$demo_repo/docs"

  printf '# 组件示例\n' > "$demo_repo/README.md"
  git -C "$demo_repo" add README.md
  git -C "$demo_repo" commit -qm "chore: 初始化组件示例"
  git -C "$demo_repo" tag v1.2.0

  printf 'def get_status():\n    return "ok"\n' > "$demo_repo/src/api/client.py"
  git -C "$demo_repo" add src/api/client.py
  git -C "$demo_repo" commit -qm "feat: 添加 API 客户端"

  printf 'export function start() {}\n' > "$demo_repo/src/web/app.js"
  git -C "$demo_repo" add src/web/app.js
  git -C "$demo_repo" commit -qm "fix: 修复 Web 页面"

  printf '# 使用指南\n' > "$demo_repo/docs/guide.md"
  git -C "$demo_repo" add docs/guide.md
  git -C "$demo_repo" commit -qm "chore: 更新使用指南"
  git -C "$demo_repo" tag v1.3.0

  # 只读取 API 或 Web 目录中有变更的 feat 和 fix 提交。
  release-notes-studio generate v1.2.0 v1.3.0 --repo "$demo_repo" \
    --path src/api --path src/web \
    --type feat --type fix \
    --output "$demo_repo/RELEASE-v1.3.0-api-web.md"
  cat "$demo_repo/RELEASE-v1.3.0-api-web.md"

  # src/mobile 没有提交，会显示「指定目录范围内没有提交。」。
  release-notes-studio generate v1.2.0 v1.3.0 --repo "$demo_repo" \
    --path src/mobile \
    --output "$demo_repo/RELEASE-v1.3.0-no-match.md"
  cat "$demo_repo/RELEASE-v1.3.0-no-match.md"

  # 省略 --path 会读取整个仓库，包括 docs/guide.md 的提交。
  release-notes-studio generate v1.2.0 v1.3.0 --repo "$demo_repo" \
    --output "$demo_repo/RELEASE-v1.3.0-all.md"
  cat "$demo_repo/RELEASE-v1.3.0-all.md"
)
```

输出会分别标明「Git 提交范围」和「目录范围」。Git 范围从起始标签之后到目标标签为止，目录范围显示所选路径。多个 `--path` 按目录并集进行提交级筛选，目录按完整路径段匹配，并包含子目录。提交只要触及任一目标目录就会纳入，跨目录提交会完整保留且只列一次。`--type` 可与目录筛选叠加，进一步限定导出的提交类型。目录范围有提交、但所选类型没有匹配时会提示「所选类型没有匹配的提交。」。遇到空结果时，可核对仓库相对路径、移除 `--type`，或省略 `--path` 查看整个范围。临时仓库会在命令结束后自动删除。

需要逐条修改标题、分类或隐藏提交时，使用 `draft-range`（`tag-range` 为同一命令的别名）：

```bash
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --title "示例项目 v1.3.0 变更说明" \
  --output RELEASE-v1.3.0.md
```

省略 `--output` 会把草稿输出到终端。两个位置参数也接受分支或提交哈希，工具只读取 Git 历史，不会创建提交或移动标签。需要包含安装提示、下载地址和升级信息的完整发布草稿时，可将 `generate` 换成 `release`，详见下文“生成可直接发布的 Release 草稿”。

`draft-range` 会按所选 Git 范围自动列出贡献者：作者名称去除首尾空白并去重，范围内即使被隐藏的条目也会计入名单。直接预览时名单会显示在终端 Markdown 中，指定 `--output` 时则一并导出；网页 `/commit-range-draft` 会在条目编辑区展示名单，并在预览和导出中保留：

```bash
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --output RELEASE-v1.3.0.md
```

该名单只依据本地提交作者，不查询 GitHub 资料；完整 Release 草稿的模板、编辑和 GitHub 发布正文导出流程不受影响。可运行 `python scripts/smoke_release_contributors.py`，用临时真实 Git 仓库验证范围过滤、作者去重、预览和 Markdown 导出。

### 查看提交分类摘要

`commit-summary` 只读汇总 Git 版本范围内的提交分类，并显示短提交哈希；范围不包含起始版本，包含目标版本。`feat`/`feature`、`fix`/`bugfix`/`hotfix`、`perf` 分别归入「新增功能」「修复」「性能优化」；`doc`/`docs`、`chore`、`refactor`、`style`、`test`、`build`、`ci` 归入「维护变更」。没有已识别类型前缀时，会按主题中的「修复」「纠正」「解决」「修正」「新增」「增加」「添加」「支持」「实现」等词识别为「修复」或「新增功能」，其余归入「其他变更」：

```bash
release-notes-studio commit-summary <起始版本> <目标版本> --repo <仓库路径>
```

空范围会明确提示没有可汇总的提交；仓库或版本范围无法读取时会报告错误，而不会生成误导性摘要。可用真实 CLI 冒烟脚本验证分类和范围行为：

```bash
python scripts/smoke_release_commit_categories.py
```

### 网页审阅和导出

在目标仓库启动本地工作台：

```bash
release-notes-studio web --repo .
```

浏览器打开终端显示的地址（默认 `http://localhost:8000`），在比较区选择 `v1.2.0`、`v1.3.0`，点击「预览差异」核对范围。随后在起止标签输入框填写相同引用，点击「读取候选提交」；核对候选提交的标题、哈希、作者和变更文件，取消不纳入本次发布的提交，再点击「确认选择并生成草稿」。

生成草稿后，在「版本内容」区切换「提交记录」和「变更文件」审阅；文件视图中可展开「查看提交摘要」了解相关提交说明。切换这两个审阅视图不会清空完整 Release Markdown 编辑框中的文字。在「版本内容」中逐条勾选「用户版」，决定哪些条目进入普通读者精简版；再在「完整 Release 草稿」区点击「生成 Release 草稿」，切换「普通读者 · 精简版」和「维护者 · 完整版」检查、编辑对应 Markdown 及其可视预览。两种版本分别编辑，下载会导出当前选中版本的编辑内容。

完整 Release 草稿生成后，发布条目默认全部选中；可用「全选」或「清空」批量调整，列表会显示选中数量。调整勾选后，当前版本的 Markdown 和可视预览会同步更新；在普通读者版与维护者版之间切换时，条目勾选状态会保留。清空选择后不会导出空条目内容。

该浏览器冒烟脚本除项目所需的 Python 3.10 或更高版本和 Git 外，还需要 Playwright Python 包及其 Chromium 浏览器。它们不会随项目安装。先在上文项目虚拟环境中安装 Playwright；如果 `/root/.cache/ms-playwright` 中已有浏览器，就通过 `PLAYWRIGHT_BROWSERS_PATH` 复用，否则安装 Chromium，再运行脚本：

```bash
python -m pip install playwright
if [ -d /root/.cache/ms-playwright ]; then
  PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright \
    python scripts/smoke_selected_release_entries.py
else
  python -m playwright install chromium
  python scripts/smoke_selected_release_entries.py
fi
```

首次安装浏览器需要网络连接。脚本使用 Playwright 的无头 Chromium，在临时 Git 仓库中验证发布条目选择、预览同步和下载行为。要复现旧版脚本，可把对应提交归档到系统临时目录，再从归档目录运行原脚本；以下以 `39b6299ccda81c852a2134a27eef8c59d1c60a3f` 为例，复现另一版本时替换提交哈希：

```bash
repro_dir=$(mktemp -d "${TMPDIR:-/tmp}/selected-release-repro.XXXXXX")
git archive 39b6299ccda81c852a2134a27eef8c59d1c60a3f | tar -x -C "$repro_dir"
(
  cd "$repro_dir"
  python scripts/smoke_selected_release_entries.py
)
```

在 `39b6299ccda81c852a2134a27eef8c59d1c60a3f` 上，原脚本等待「全选」按钮变为可用并超时；在 `030da32da5d8f3b8b278eb65ee2dd89172f24721` 上，清空选择后 Markdown 仍包含「增加批量导出」和「修复 CSV 编码」。复现定位到网页条目选择流程，以及旧正文和自动摘要的更新处理；当前主干已有修复。GitHub Actions run `50355871759` 和 `50367222518` 的选择步骤均退出码为 `1`。受 API 限流和网页登录限制，历史 Actions 原始日志尚未取得。

更新后的脚本会在系统临时目录保留 `preview-exchanges.jsonl`（每次真实 `release_draft` 预览 API 请求及原始响应）、`downloads/` 下 8 份下载文件（逐字节对比对应预览 Markdown）、`server.log`、`browser-errors.json` 和失败时的 `failure.png`。页面下载 Blob 直接由预览中的 Markdown 创建。成功截图包括空选择状态和单条选择状态，单条截图会在只选中一条时截取。脚本会打印相对 `TMPDIR` 的证据路径和退出码。

继续其他工作或离开页面前，点击「保存草稿」。之后填写相同的起止标签并点击「打开草稿」，即可恢复已保存内容并继续编辑。需要更换端口时加入 `--port 8080`。网页无需单独部署服务或配置外部 API。

### 一键冒烟验证

安装后可用一条命令验证标签范围解析、提交分类和 Markdown 导出：

```bash
python scripts/smoke_release_tag_draft.py
```

脚本会在系统临时目录创建真实 Git 仓库和标签，调用 `draft-range` 生成 Markdown 文件，并检查起始标签不包含、目标标签包含、三类提交分类、完整提交哈希追溯及范围外提交排除；也会验证无效标签报错、空范围不生成草稿，以及非 Git 目录给出简体中文错误提示。验证结束会自动清理临时仓库，不会修改目标仓库。成功时退出码为 `0`，失败时为非零值。安装后的通用 CLI 冒烟检查仍可单独运行：`release-notes-studio smoke --repo .`。旧入口 `python scripts/smoke_tag_range_release_notes.py` 仍可使用。

如果刚从源码克隆仓库，可以把安装和验证合并为一条命令：

```bash
python3 -m pip install . && python3 scripts/smoke_release_tag_draft.py
```

这条命令只创建并清理临时测试仓库。想验证完整 Release 草稿的保存、人工编辑和脱离 Git 导出，可运行：

```bash
python3 scripts/smoke_release_draft_edit.py
```

### 发布前编辑流程

发布前建议先确认 Git 范围，再编辑草稿，最后导出定稿。下面的示例使用目标项目中的
`v1.2.0` 和 `v1.3.0` 标签，实际使用时请替换为已经存在的标签、分支或提交：

1. **确认范围。** 列出提交、作者和变更文件，检查起始引用不在范围内，目标引用在范围内。

   ```bash
   release-notes-studio compare v1.2.0 v1.3.0 --repo ./my-project
   ```

2. **生成可重新编辑的草稿。** `--draft-output` 保存 JSON 工作稿，`--output` 导出当前 Markdown，两个文件都可以保留在发布目录中。

   ```bash
   release-notes-studio release v1.2.0 v1.3.0 --repo ./my-project \
     --project "示例项目" \
     --draft-output drafts/release-v1.3.0.json \
     --output drafts/release-v1.3.0.md
   ```

3. **打开本地编辑页。** 在版本范围区读取候选提交，取消不应公开的内部或临时提交，调整条目分类和标题，再生成预览。对会造成不兼容的已有变更条目，发布者需显式标记为「破坏性变更」，并结合项目行为在升级指南中手动填写适用版本、准备事项和迁移步骤。编辑区可以分别维护用户版和开发者版，并填写摘要、安装提示、下载地址、文档地址以及升级指南。

   ```bash
   release-notes-studio web --repo ./my-project
   ```

4. **保存并复核。** 在「完整 Release 草稿」中点击「保存草稿」，重新打开相同范围，确认条目的破坏性变更标记、手动填写的迁移步骤和其他人工修改仍在。需要精确控制提交时，可以在命令行使用 `--select-commits` 或重复传入 `--commit <完整哈希>`。

5. **导出定稿。** 网页中下载当前受众的 Markdown，或把编辑后的正文写回 JSON，再原样导出。导出的 Markdown 会保留破坏性变更标记并展示升级清单，读者可以据此查看需要完成的迁移步骤。`release-edit` 和 `release-export` 不会重新读取 Git，也不会重排人工编辑的标题、段落和条目。

   ```bash
   release-notes-studio release-edit drafts/release-v1.3.0.json \
     --markdown-file drafts/release-v1.3.0.md --audience user
   release-notes-studio release-export drafts/release-v1.3.0.json \
     --audience user --output RELEASE-v1.3.0.md
   ```

6. **发布前检查。** 阅读导出的 Markdown，确认版本标签、日期、变更范围、升级步骤和链接。对保存的 JSON 草稿运行 `release-check`：

   ```text
   release-notes-studio release-check 草稿.json [--audience user|developer] [--timeout 秒]
   ```

   `release-check` 会按指定受众核对目标版本信息、变更分类内容和未替换的占位文本，并检查链接及 Git 来源追溯。发现问题时，会列出问题类别、位置（适用时标出 Markdown 行号）和修改提示，并指引使用 `release-edit` 修订。完整草稿通过时会明确报告“Release 草稿完整，可进入发布流程”。这是只读检查，不会改写原稿；`--timeout` 指定链接检查的超时秒数。以下示例检查用户版；如有问题，先修改 Markdown，再用 `release-edit` 写回草稿并重新检查：

   ```bash
   release-notes-studio release-check drafts/release-v1.3.0.json \
     --audience user --timeout 10
   ```

   可运行本机冒烟检查验证发布就绪检查流程：

   ```bash
   python scripts/smoke_release_readiness.py
   ```

   ```bash
   release-notes-studio release-edit drafts/release-v1.3.0.json \
     --markdown-file drafts/release-v1.3.0.md --audience user
   release-notes-studio release-check drafts/release-v1.3.0.json \
     --audience user --timeout 10
   release-notes-studio release-export drafts/release-v1.3.0.json \
     --audience user --output RELEASE-v1.3.0.md
   ```

   最后可按需要运行 `release-notes-studio smoke --repo ./my-project`。发布到 GitHub 前，先确认本地标签指向的提交与远端一致，再使用网页发布区或 `publish` 命令。

网页和命令行只写入草稿、导出文件或工作区，不会创建提交、移动标签或执行升级指南中的命令。保留 JSON 工作稿，后续可以继续编辑；Markdown 文件适合提交到发布流程或复制到发布页面。

## 生成可直接发布的 Release 草稿

`release` 命令会根据两个 Git 版本之间的提交，自动整理发布标题、日期、摘要和变更正文，并补上安装与升级提示、下载地址和文档地址字段。未传入 `--installation` 时，提示内容为固定的预发布验证提醒；升级步骤请在网页版本草稿中填写升级指南。未提供下载或文档链接时，导出的 Markdown 会保留「待填写」占位；也可以传入致谢信息。

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --title "示例项目 v1.3.0" \
  --summary "改进项目管理体验并修复若干问题。" \
  --installation "升级前请备份数据；部署后检查后台登录。" \
  --download-url "https://example.com/releases/v1.3.0" \
  --docs-url "https://example.com/docs/upgrade" \
  --acknowledgements "感谢所有参与本次发布的贡献者。" \
  --output RELEASE-v1.3.0.md --preview
```

不传 `--title`、`--summary` 或 `--installation` 时，工具会按仓库名称和版本、提交记录及版本差异生成默认内容；发布日期默认为当天。已有整理好的变更正文可以通过 `--body-file notes.md` 使用。`--copy` 可将完整 Markdown 复制到系统剪贴板，`--output` 可导出文件，二者都可与 `--preview` 一起使用。省略 `--output` 和 `--copy` 时，Markdown 会输出到终端，方便直接复制。

需要为同一仓库重复使用标题格式和分类顺序时，可以保存发布模板并查看已有模板：

```bash
release-notes-studio template save 团队版 --repo ./my-project \
  --title-format '{project} {version} 更新说明' \
  --category-order '修复,新增功能,其他变更'
release-notes-studio template list --repo ./my-project
```

标题格式中的 `{project}` 会替换为项目名称，`{version}` 会替换为目标版本。`--category-order` 按逗号分隔的分类名称指定 Markdown 中的分类顺序。生成草稿时通过 `--template` 选择模板；以下命令同时预览并导出 Markdown，可将预览结果审阅后作为 GitHub Release 正文：

```bash
release-notes-studio github-release-draft v1.2.0 v1.3.0 --repo ./my-project \
  --template 团队版 --draft-output drafts/release-v1.3.0.json \
  --output GITHUB-RELEASE-v1.3.0.md --preview
release-notes-studio release-body v1.3.0 \
  --draft-source drafts/release-v1.3.0.json --output GITHUB-RELEASE-v1.3.0.md
```

`github-release-draft` 是 `release` 的别名，会输出适用于 GitHub 发布页的标题、变更内容和升级提示；`release-body` 可从已保存草稿再次导出正文，不会重新生成或改写内容。未指定 `--template` 时，命令仍使用默认生成流程。

需要先确认实际发布范围时，为 `release` 命令加上 `--select-commits`。交互列表会展示每条真实提交的摘要、作者、时间和变更文件，输入逗号分隔的序号即可仅用所选提交生成 Release 草稿，也可以输入 `all` 或 `none`。

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --select-commits --output RELEASE-v1.3.0.md
```

若已知提交哈希，也可重复传入 `--commit <提交哈希>` 精确指定纳入范围。交互选择和哈希选择会限定自动生成的变更正文以及按需生成的贡献者致谢，生成内容以所选提交为准。安装与升级提示由 `--installation` 参数提供，留空时使用固定的预发布验证提醒。

### 按版本范围生成贡献者致谢

`release --contributor-credits` 会读取本地 Git 版本范围内的提交作者，按作者名称汇总后生成致谢；范围外的作者不会纳入，致谢中重复的展示名称只保留一次。可同时预览、导出 Markdown，并用 `--draft-output` 保存可继续编辑的完整 JSON 草稿：

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --contributor-credits --preview \
  --draft-output drafts/release-v1.3.0.json \
  --output RELEASE-v1.3.0.md
```

若只想致谢实际纳入发布的部分提交，可加 `--select-commits` 交互选择，或重复传入 `--commit <提交哈希>`；贡献者名单会随所选提交范围更新。此功能仅读取本地 Git 历史，不查询 GitHub 用户资料，也不会发布到 GitHub；已有的手动 `--acknowledgements`、草稿编辑及 GitHub Release 正文导出流程保持不变。

### 保存、编辑和重新打开完整草稿

为 `release` 加上 `--draft-output`，即可把生成的完整 Markdown 保存为可再次打开的 JSON 草稿；`--output` 仍用于导出 Markdown 文件。下面先生成同一份草稿和可编辑正文：

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --title "示例项目 v1.3.0 发布说明" \
  --draft-output 版本草稿-v1.3.0.json \
  --output 发布说明-v1.3.0.md
```

使用任意文本编辑器修改 `发布说明-v1.3.0.md`，例如改写标题、补充段落、重排或删除条目，再把整份正文保存回草稿并导出：

```bash
release-notes-studio release-edit 版本草稿-v1.3.0.json \
  --markdown-file 发布说明-v1.3.0.md --audience user
release-notes-studio release-export 版本草稿-v1.3.0.json \
  --audience user --output 发布说明-v1.3.0-定稿.md
```

省略 `--markdown-file` 时，`release-edit` 会调用 `VISUAL` 或 `EDITOR` 指定的本地编辑器；请先设置其中一个环境变量。使用 `--audience developer` 可编辑或导出开发者版，用户版使用 `--audience user`。`release-export` 的 `--output` 也可简写为 `-o`，不指定输出文件时会把正文输出到终端。

```bash
release-notes-studio release-edit 版本草稿-v1.3.0.json --audience user
```

`release-edit` 和 `release-export` 直接使用已保存的完整 Markdown，不需要重新读取 Git 提交，也不会按分类或提交重新拼装正文。人工修改的标题、段落、空行和条目顺序会原样保留。JSON 是可重新编辑的工作稿，Markdown 是导出的正文；需要继续修改时请保留 JSON 文件。

### 对比两个已保存的 Release 草稿

`release-diff` 可比较两份已保存的完整 Release 草稿，并将差异 Markdown 输出到终端或文件。可以直接传入两份 JSON 草稿路径，也可以使用 `--draft-source` 指定草稿文件或目录，并在位置参数中传入两个版本号来查找草稿。按版本查找时，可使用草稿中的版本、标签或 `to_ref` 标识；版本号可省略 `v` 前缀或 `refs/tags/`。省略 `--audience` 时，分别使用两份草稿各自保存时选中的受众（`user` 或 `developer`）进行比较；指定 `user` 或 `developer` 时，则按指定受众比较两份草稿。省略 `-o` 会将结果输出到终端。此命令只读取输入草稿，不会修改原稿；找不到版本对应的草稿时会显示中文错误并以状态码 `2` 退出。

差异按 Markdown 非空行比较，并保留原有顺序，报告分为「新增」「删除」「修改」和「保持不变」四类。两份正文没有差异时，报告会显示「两份草稿正文没有内容差异。」；新增、删除和修改均显示为 `（0）`，相同内容列在「保持不变」下。某一类没有条目时显示「无」。

```bash
release-notes-studio release-diff drafts/release-v1.2.0.json drafts/release-v1.3.0.json
release-notes-studio release-diff drafts/release-v1.2.0.json drafts/release-v1.3.0.json \
  --audience user -o drafts/release-v1.2.0-v1.3.0-diff.md
release-notes-studio release-diff v1.2.0 v1.3.0 \
  --draft-source .release-notes-studio/release-drafts \
  --audience user -o drafts/release-v1.2.0-v1.3.0-diff.md
```

命令格式：

```text
release-notes-studio release-diff 旧草稿.json 新草稿.json [--audience user|developer] [-o 对比结果.md]
release-notes-studio release-diff 旧版本 新版本 --draft-source 草稿文件或目录 [--audience user|developer] [-o 对比结果.md]
```

网页也可直接对比已保存的草稿：在目标仓库运行 `release-notes-studio web --repo .`，打开页面后从「对比已保存的 Release 草稿」区域分别选择较早和较新的草稿，点击「比较草稿」查看新增、删除、修改和保持不变的条目，再点击「下载 Markdown 对比结果」导出报告。若列表中没有所需版本，先在「完整 Release 草稿」区保存对应草稿，再点击「重新读取草稿列表」。

网页中，在「完整 Release 草稿」区生成草稿后，可以切换「普通读者 · 精简版」和「维护者 · 完整版」分别预览、编辑。在「当前 Release 可视预览」中可核对所选版本的标题和条目。两版沿用同一版本范围和发布信息，正文分别保存；普通读者版可人工挑选面向使用者的条目，维护者版保留完整变更与技术细节。点击「保存草稿」后，用同一仓库和起止引用选择「打开草稿」，即可继续编辑两版，并恢复保存时选择的受众，不必重新读取提交或生成草稿。切换受众不会丢失另一版的修改；使用「复制 Markdown」或「下载 Markdown」导出当前所选版本的正文。

### 同一份 Release 草稿整理双版本

例如，某版本范围内有「增加批量导出」「新增导出 API 筛选参数」「修复导出文件名」，并涉及一项不兼容的配置变更：

1. 填写起始和结束标签，点击「读取候选提交」，确认本次发布包含的提交后，点击「确认选择并生成草稿」。
2. 如果多条提交实际描述的是同一项面向用户的改进，在「版本内容」中勾选这些条目并点击「合并所选条目」，填写合并后的摘要和正文，并先检查合并预览。例如，将「增加批量导出」和「修复导出文件名」整理为「改进导出体验」，并在正文写明这两项改进。点击「取消」会保留原条目；确认预览无误后点击「确认合并」，所选条目才会由一个合并条目替代。合并结果保留各来源提交信息以便追溯，不会改写 Git 历史。
3. 在「版本内容」列表中逐条操作「用户版」复选框。将合并后的「改进导出体验」纳入用户版，取消「新增导出 API 筛选参数」；开发者版仍保留本次发布选中的完整变更和技术细节。
4. 在不兼容变更对应的条目上勾选「破坏性变更」，并在「迁移步骤（每行一项）」中填写升级步骤。破坏性变更和填写了迁移步骤的条目会自动纳入用户版，两版 Markdown 都会保留破坏性变更和迁移说明。
5. 点击「生成 Release 草稿」，再分别切换「普通读者 · 精简版」和「维护者 · 完整版」，检查「最终 Release Markdown（可编辑）」及「当前 Release 可视预览」中的标题和条目。完整维护者版和普通读者精简版复用同一合并结果：合并项在两版中均作为一个条目呈现；普通读者版仍按条目选择筛选，并遵循破坏性变更、迁移步骤的必含规则。确认当前受众的预览后，点击「复制 Markdown」或「下载 Markdown」即可导出对应版本。
6. 点击「保存草稿」。之后选择相同仓库、起始标签和结束标签，再点击「打开草稿」，即可恢复合并条目及其来源提交、逐条普通读者版选择、破坏性变更和迁移信息、两版 Markdown，以及保存时选中的受众版本。

网页完整草稿保存在仓库内的 `.release-notes-studio/release-drafts/<范围哈希>-release.json`，与升级指南使用的 `<范围哈希>.json` 分开存放。此 JSON 与命令行保存的草稿格式一致，可直接传给 `release-edit` 或 `release-export`，无需重新读取 Git。保存和导出保留完整 Markdown 原文，不会重建标题、段落或条目顺序。

### 导出发布素材包

已有完整 Release JSON 草稿时，可将所选受众导出为包含 `release-notes.md` 和 `metadata.json` 的发布素材包。元数据包含标题、版本及按分类整理的 `sections`；若所选版本的正文为空，命令会显示中文提示。导出在本地完成，不调用外部服务，也不会发布内容。

```text
release-notes-studio release-bundle-export 草稿.json --output-dir ./发布素材包 [--audience user|developer]
```

例如，先沿用 `release` 保存可编辑 JSON 草稿，再导出用户版素材包：

```bash
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --draft-output drafts/release-v1.3.0.json
release-notes-studio release-bundle-export drafts/release-v1.3.0.json \
  --output-dir ./发布素材包 --audience user
```

## 比较任意两个标签并送入版本草稿

准备发布前，可以先用 `compare` 命令快速核对任意两个 Git 标签、分支或提交引用之间的真实差异。命令会列出范围内的提交、作者和变更文件，并显示提交总数、文件总数及作者汇总；范围使用 Git 的 `起始引用..目标引用` 语义（不包含起始引用，包含目标引用），提交按从旧到新排列。范围为空时，预览会明确显示「此范围内没有提交」和「此范围内没有变更文件」，便于检查是否选错标签。

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo ./my-project
```

确认范围后，加入 `--draft` 可以立即把同一批提交生成版本说明草稿；`--create-draft` 和 `--update-draft` 是它的别名。使用 `--draft-output` 将草稿写入文件（`--output` 是同义别名），省略输出文件时则直接打印到终端，`--title` 可指定标题。若范围为空，预览仍可用于核对，但使用 `--draft` 会提示范围内没有变更提交并停止，不会生成空草稿。这样可以在保存草稿前先检查发布边界，避免误把其他版本的提交带入发布说明。

```bash
release-notes-studio compare v1.2.0 v1.3.0 --repo ./my-project \
  --draft --draft-output RELEASE-v1.3.0.md \
  --title "示例项目 v1.3.0 发布说明"
```

需要脚本继续处理结果时，加入 `--json` 输出机器可读的提交、作者和文件列表；仍可使用任意 Git 引用，不要求引用名称以 `v` 开头。比较命令和网页审阅都读取当前仓库的真实历史，不会修改标签或提交。

也可以通过网页审阅并导出 Release 草稿：

```bash
release-notes-studio web --repo .
```

打开终端显示的本地地址，在「起始标签或引用」和「目标标签或引用」中选择标签、分支，或输入提交哈希。点击「预览差异」即可核对提交列表、作者汇总和变更文件；确认范围后，点击「将此范围用于版本草稿」，会在比较区的只读 Markdown 文本框中生成该范围的草稿，不会自动载入下方的提交筛选和编辑流程。更换范围后可以再次比较并更新此处的草稿。

需要筛选或编辑时，在下方版本范围区选择相同引用，点击「读取候选提交」，取消不应发布的临时提交、内部维护或尚未上线的条目，再点击「确认选择并生成草稿」。这一选择会同时限定变更说明、文件审阅和完整 Release 草稿。变更说明默认生成用户版和开发者版，可分别审阅和编辑，使用「复制当前版本」或「下载当前版本」导出。

需要完整发布说明时，在「编辑与预览」中完善标题、发布日期、摘要、安装与升级提示、变更正文、下载地址、文档地址和致谢，再点击「生成 Release 草稿」。在「完整 Release 草稿」区切换「普通读者 · 精简版」和「维护者 · 完整版」分别编辑 Markdown，并在可视预览中核对所选版本的标题与条目。通过「保存草稿」「打开草稿」继续审阅并恢复保存时的受众选择，或使用「复制 Markdown」「下载 Markdown」导出当前所选版本的完整正文。

贡献者致谢也可在首页工作台生成：运行 `release-notes-studio web --repo .`，确认版本范围并生成草稿后，在「本次版本贡献者」区域点击「读取当前范围贡献者」，按需取消勾选作者或修改展示名称，再点击「生成致谢区」。致谢会写入 Release 草稿并更新双版本预览，之后沿用「复制 Markdown」或「下载 Markdown」导出。此入口位于首页 `/` 的完整版本草稿流程；`/commit-range-draft` 仍用于编辑提交范围变更说明，不替代完整 Release 草稿的致谢与导出流程。

## 从提交范围起草并编辑变更说明

`draft-range` 直接读取两个 Git 引用之间的提交，并生成可编辑的 Markdown 草稿。范围遵循 Git 的 `起始引用..目标引用` 语义：不包含起始引用，包含目标引用。草稿按分类列出条目，并在每项后保留完整提交哈希；合并重复标题时，会保留该条目对应的全部提交引用。可以指定总标题、按提交哈希编辑条目标题和分类、隐藏指定提交的条目。

```bash
COMMIT_HASH=$(git log -1 --format=%H v1.2.0..v1.3.0)
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --title "示例项目 v1.3.0 变更说明" \
  --entry "$COMMIT_HASH"="增加批量导入" \
  --category "$COMMIT_HASH"=新增功能 \
  --merge-duplicates \
  --output-file drafts/changes-v1.3.0.md
```

`--output-file` 将草稿写入指定 Markdown 文件，之后可用文本编辑器继续审阅和修改。为避免覆盖已有内容，目标文件必须尚不存在；如果文件已存在，命令会提示且不覆盖。省略 `--output-file` 时，草稿默认预览在终端；原有的 `--output` 和 `-o` 参数仍可用于指定输出文件。范围内没有提交时会提示未生成草稿；标签、分支或提交无法解析时会显示错误并以非零状态退出。草稿只供审阅和编辑，不会自动改写已有草稿或发布内容。

两个位置参数分别是起始引用和目标引用；`--title` 设置草稿总标题，`--entry 完整哈希=标题` 修改对应提交的条目标题，`--category 完整哈希=分类` 修改分类（默认分类包括「新增功能」「修复」「性能优化」「维护」「其他变更」，也可指定自定义分类），`--hide 完整哈希` 隐藏对应提交的条目。这三个按提交操作的选项都可重复传入，哈希必须是完整提交哈希，可用 `git log --format=%H 起始引用..目标引用` 查看。`--merge-duplicates` 按分类合并同名条目，`--output-file`（兼容 `--output` 和 `-o`）指定 Markdown 草稿文件路径；省略输出路径时草稿会预览在终端。命令只读取仓库历史并写入草稿，不会创建提交或移动标签。

可运行以下冒烟脚本，在系统临时目录的真实 Git 仓库中验证提交范围草稿写入文件；脚本会清理临时仓库，不会修改当前仓库：

```bash
python scripts/smoke_changelog_file.py
```

默认分类与 `generate` 使用相同规则：`feat`/`feature` 前缀归为「新增功能」，`fix`/`bugfix`/`hotfix` 归为「修复」，`perf` 归为「性能优化」，`docs`、`chore`、`refactor`、`style`、`test`、`build` 和 `ci` 等维护前缀归为「维护」。无标准前缀时，主题含「修复」「纠正」「解决」「修正」归为修复；含「新增」「增加」「添加」「支持」「实现」归为新增功能；其余归为「其他变更」，并保留在草稿中供人工审阅，不会因无法分类而丢弃。自动分类不会推断变更是否破坏兼容性：请在提交主题中使用 `feat!:`、`fix(api)!:` 等标记，或在正文写 `BREAKING CHANGE:` / `BREAKING-CHANGE:`；网页编辑器也可为确认的不兼容条目勾选「破坏性变更」。需要更正单条分类时，用 `--category HASH=分类` 覆盖自动分类。

为避免内部记录意外出现在公开草稿中，`docs`、`refactor`、`test`、`build`、`ci`、`style` 前缀的提交默认标记为隐藏；`chore` 归入「维护」且默认可见。网页可在编辑列表中调整隐藏状态，CLI 可用 `--hide HASH` 隐藏条目。隐藏条目不会写入 Markdown。

也可以在网页中生成并增量检查提交范围草稿。先在目标仓库运行本地工作台，再打开终端显示的地址，点击首页顶部的「提交范围草稿」，或访问 `/commit-range-draft`：

```bash
release-notes-studio web --repo .
```

网页提交范围编辑器支持「目录或文件路径筛选」，每行填写一个仓库相对路径，可同时选择多个组件。目录按完整路径段匹配，并包含子目录，`components/client` 与 `components/client-old` 分别匹配各自目录。提交只要触及任一路径，就会按完整提交纳入草稿，重复路径和跨目录匹配的提交会去重。留空时包含整个提交范围。Markdown 草稿按仓库路径、提交范围和筛选路径集合分别保存在当前浏览器的 `localStorage` 中。

筛选结果为空时，可核对路径相对于仓库根目录的位置，改用上级目录，或清空路径筛选查看整个范围。Git 提交范围与路径范围会分别显示，便于核对起止引用和组件选择。

例如，从 `v1.2.0` 到 `v1.3.0` 起草后，在同一编辑器中完成审阅：

1. 填写起始引用 `v1.2.0`、目标引用 `v1.3.0` 和总标题。需要按组件筛选时，在「目录或文件路径筛选」中分行填写 `components/client` 和 `services/api`，也可填写具体文件路径，再点击「读取提交范围」。读取范围从起始引用之后到目标引用为止。
2. 在「编辑条目」列表中改总标题和需要调整的条目标题；每条标题都可直接编辑。用分类下拉框调整分类，勾选不应发布的条目的「隐藏」，并按需勾选「合并同分类重复标题」。隐藏条目不会出现在生成的 Markdown 中；合并只影响生成结果，不会改 Git 历史。
3. 点击「生成 Markdown」生成可编辑的 Markdown 原稿。条目的说明正文可在「Markdown 源文」中直接编辑，右侧「即时预览」会同步更新；修改会自动保存到当前浏览器的 `localStorage`。修改条目标题、分类、隐藏状态或合并选项后，需要再次点击「生成 Markdown」才能把这些条目改动写入原稿；重新生成会替换文本框中的全部现有内容，包括手工编辑的正文。
4. 本地原稿按仓库路径、起始引用、目标引用和目录/文件筛选路径集合分别归属。相同路径集合使用同一份本地原稿，重复填写路径或调整路径顺序后仍可恢复。切换提交范围或筛选目录时，页面会显示当前原稿归属并继续保存到原归属。重新读取相同范围后，点击「恢复此范围的本地原稿」可恢复此前保存的整份 Markdown；若当前文本框已有不同内容，页面会先询问是否替换。「恢复生成时的原稿」会将整份 Markdown 恢复为最近一次生成的版本，不是单条目恢复。若只需撤销一处正文修改，可直接在「Markdown 源文」中改回；再次生成或恢复生成版本都会替换整份文本。清理浏览器站点数据可能会删除本地原稿。
5. 之后若目标版本之后又有提交到达当前 `HEAD`，点击「检查新增提交」读取新增候选；首次检查从最初目标引用解析出的提交之后开始，后续检查从上次检查时的 `HEAD` 开始。只勾选本次要补入说明的候选，再点击「加入所选条目」；检查本身不会把候选自动加入草稿。新增条目后，如需反映到 Markdown，重新生成原稿（这会替换当前文本）。
6. 点击「下载当前 Markdown」会直接导出文本框中的现有内容，包括手工编辑内容；下载不会重新生成或提交 Git，也不会调用发布接口。

网页编辑器不会自动把草稿写回 Git 仓库；请下载 Markdown 文件保留当前编辑结果。检查提交只读取仓库历史，不会创建提交或移动标签。

候选提交列表显示提交摘要、短哈希、日期和作者；导出的 Markdown 保留完整提交哈希。合并重复条目时会保留全部来源提交哈希，便于追溯。

### 演示撤销关系复核

安装源码后，在仓库根目录运行内置演示脚本。若尚未克隆源码，请先按下文「详细安装方式」中的源码安装步骤克隆并安装；运行目录应是源码根目录：

```bash
python scripts/smoke_revert_review.py
```

操作示例：假设 `v1.2.0..v1.3.0` 范围中先有提交 `feat: 增加批量导入`，随后有标准 Git 撤销提交，正文指向该功能提交的完整哈希。打开 `release-notes-studio web --repo .`，进入「提交范围草稿」并读取这个范围；检查工具标出的撤销关联，核对原提交与撤销提交后，再由人工确认是否作为一对处理。确认后仍需预览草稿，决定最终说明如何呈现。

撤销目标不在当前范围内、存在连续撤销关系或无法唯一识别时，应人工复核提交和范围，不要直接确认成对关系。完整哈希只证明撤销提交指向某个提交，不证明相关改动之后没有被重新引入。识别和复核不会自动执行 `git revert`、改写 Git 历史、创建提交或删除用户已编辑的草稿内容；提交是否隐藏、如何措辞以及是否导出，仍由使用者决定。

## 详细安装方式

需要 **Python 3.10+、Git**。已安装 [pipx](https://pipx.pypa.io/) 时，一条命令即可从本仓库安装，随后可在任意本地 Git 仓库运行：

```bash
pipx install "git+https://github.com/zhyzx35607/release-notes-studio.git"
```

也可以克隆源码，在自己的 Python 环境中安装：

```bash
git clone https://github.com/zhyzx35607/release-notes-studio.git
cd release-notes-studio
python3 -m pip install .
release-notes-studio --help
```

## 三步生成发布说明

在需要发布的项目目录中，先查看已有标签，再生成草稿：

```bash
git tag --sort=version:refname
release-notes-studio generate v1.0.0 v1.1.0 --repo . \
  --title "示例项目 v1.1.0 发布说明" \
  -o RELEASE-v1.1.0.md
```

这里的版本号要替换为项目中实际存在的标签。范围采用 Git 的 `v1.0.0..v1.1.0` 语义：**不包含起始标签，包含结束标签**，按提交顺序从旧到新整理；也接受分支或提交哈希。草稿保留提交摘要、短哈希、正文和变更文件，方便核对来源。没有变更时会明确显示空范围提示。

省略 `-o` 可直接在终端预览 Markdown；加入 `--exclude-other` 可不导出「其他变更」。工具不会自动修改项目的提交或标签。

接着启动本地编辑页：

```bash
release-notes-studio web --repo .
```

浏览器打开终端显示的地址，默认是 `http://localhost:8000`。`serve` 是 `web` 的别名；需要其他端口时加上 `--port 8080`。

最后在网页中完成审阅：

1. 在比较区选择起始和目标标签或引用，点击「预览差异」核对范围；「将此范围用于版本草稿」只在比较区生成只读草稿。需要继续编辑时，在下方版本范围区选择相同引用，点击「读取候选提交」，按摘要、作者、哈希或文件名搜索，取消本次不应发布的提交，再点击「确认选择并生成草稿」。
2. 在变更列表中修改发布摘要和补充说明，用分类下拉框调整分类，并选择要纳入说明的条目。搜索或分类筛选用于定位条目，是否导出由条目的纳入状态决定。需要关联开发记录时，在对应条目的「参考链接」区域填写链接标题和完整的 `http://` 或 `https://` 地址，点击「添加」即可；可添加多条，也可编辑或删除。条目预览会显示可点击的标题和地址，生成的 Markdown 会保留输入的标题与链接地址。
3. 在右侧编辑 Markdown，检查预览，点击「下载当前版本」导出 `.md` 文件，或点击「复制当前版本」复制正文。用户版和开发者版可分别编辑。

### 导出提交范围的双版本变更摘要

本节介绍按提交范围生成的变更摘要双版本，与上文「完整 Release 草稿」中的双版本编辑流程相互独立。在 Markdown 编辑区上方切换「用户版」和「开发者版」，可以分别查看、编辑两份摘要。「重新生成两版」会按当前版本范围和提交选择重新生成两种视图；同一范围内，未编辑的稿件会使用新生成内容，而相较上次生成内容有人工改动的稿件会整份保留，不会自动合并新提交。若要让人工编辑稿包含新增变更，请自行合并。切换版本范围后，会按新范围生成草稿。

这里的「开发者版」面向维护者；CLI 受众值和导出文件名仍沿用 `developer` 与 `developer.md`。完整 Release 网页编辑器中对应的受众显示为「维护者 · 完整版」。

网页的「下载当前版本」一次只导出当前选中的一版；需要两份文件时，切换受众版本后分别下载。命令行可以一次预览并导出两版：

```bash
release-notes-studio audiences v1.0.0 v1.1.0 --repo . \
  --preview both --export-dir ./release-notes
```

导出目录中会生成 `user.md` 和 `developer.md`。已有草稿需要根据当前 Git 版本重新生成时，加上 `--regenerate`；未编辑的稿件会更新，人工编辑过的稿件会整份保留，不会自动合并新提交。默认草稿工作区位于仓库内的 `.release-notes-studio/audience-variants/<目标版本>/`。这是变更说明的双受众工作区，与 `release --draft-output` 保存的完整 Release 草稿及其 `release-edit`、`release-export` 流程相互独立。

### 为 Release 草稿选择预发布阶段

在网页的「完整 Release 草稿」卡片中，点击生成前选择「预发布阶段」和「阶段序号」。可选择正式版、Alpha 测试版、Beta 测试版或候选版 RC；序号默认为 `1`。正式版沿用目标版本标签，预发布阶段会把目标 Git 标签作为基础版本生成新标签，并保留标签前的 `v`。例如，目标标签为 `v2.1.0` 时选择 Beta 测试版和序号 `1`，会生成 `v2.1.0-beta.1`；选择候选版 RC 和序号 `2` 则生成 `v2.1.0-rc.2`。预发布标签要求目标版本为 `v1.2.3` 这样的三段式语义化版本。

审阅预览和下载的 Markdown 使用同一个生成标签，例如：

```markdown
# 示例项目 v2.1.0-beta.1 发布说明

**版本标签：** v2.1.0-beta.1

**发布日期：** 2026-12-11

本次版本包含 2 项变更，重点包括：新增导出、修复登录。
```

也可以通过命令行生成并导出同样的预发布草稿。`--prerelease-stage` 支持 `alpha`、`beta` 和 `rc`，`--prerelease-number` 指定阶段序号（默认 `1`）；省略阶段参数时使用目标版本原标签。

```bash
release-notes-studio release v2.0.0 v2.1.0 --repo ./my-project \
  --project "示例项目" \
  --prerelease-stage beta --prerelease-number 1 \
  --output RELEASE-v2.1.0-beta.1.md --preview
```

该命令会把 Markdown 写入 `RELEASE-v2.1.0-beta.1.md`，并在终端预览同一份内容；标题和「版本标签」字段都会是 `v2.1.0-beta.1`。预发布阶段要求目标引用是 `v1.2.3` 这类三段式语义化版本；已有预发布或构建元数据会以 `major.minor.patch` 为基础重新生成标签。

### 将 Release 草稿嵌入网站公告组件

在项目仓库中启动本地工作台，打开终端显示的地址：

```bash
release-notes-studio web --repo .
```

1. 填写「起始标签」和「结束标签」，点击「读取候选提交」。勾选本次发布的提交，点击「确认选择并生成草稿」。
2. 在「编辑与预览」中完善发布信息和变更正文，再到「完整 Release 草稿」点击「生成 Release 草稿」。
3. 在公告组件中每行填写一条版本亮点，按需填写详情链接，选择浅色或深色主题。点击「预览公告组件」核对内容，再点击「下载公告组件 ZIP」。

解压 `announcement-widget-{version}.zip` 后，直接打开 `example.html` 即可离线验证。部署时只需把其余三个文件放在网站的同一静态资源目录：

- `announcement-widget.js`：组件逻辑、公告正文和配置，无需另行复制 JSON 或调用初始化函数。
- `announcement-widget.css`：组件样式和明暗主题。
- `full-notes.md`：完整的 Release Markdown。详情链接留空时，「查看完整版本说明」默认打开与脚本同目录的这个文件。

在目标页面的 `<head>` 中引入样式，在 `<body>` 中加入容器和脚本。以下示例假定资源与页面同目录；部署到其他目录时，调整 `href` 和 `src`：

```html
<link rel="stylesheet" href="./announcement-widget.css">
<div id="announcement-widget-root"></div>
<script src="./announcement-widget.js" defer></script>
```

组件由网站自行托管，不依赖第三方脚本，也不发送统计请求。访客首次看到新版本时，公告会自动展开。点击「关闭」或按 `Escape` 后，组件会把已读版本记入浏览器的 `localStorage`。刷新页面时同一版本不再自动展开，访客仍可点击「查看版本更新」重新打开。浏览器禁用本地存储时仍可使用组件，但刷新后无法保留已读状态。

发布新版本时，重新生成并下载公告组件，同步替换网站上的 JS、CSS 和 `full-notes.md` 文件。资源路径不变时，无需修改页面的嵌入代码。

### 为版本草稿整理升级指南

在版本草稿的编辑区填写适用版本、升级前准备和恢复说明，再按执行顺序添加步骤。每一步可以包含说明和命令块，步骤顺序可调整。配置变更示例会并排展示改名前后的内容，便于审阅者确认配置项名称和值。保存后，升级指南会出现在当前草稿的审阅预览和 Markdown 导出文件中。命令仅作为文档内容展示，不会被工作台执行；迁移步骤和恢复方法由维护者填写。

例如，`server.timeout_seconds` 改名为 `server.request_timeout_seconds`，升级指南可以按以下内容填写。

适用版本为 `v1.2.0 → v1.3.0`。升级前备份 `/etc/demo/config.json`，确认目标版本支持新配置项，并先在预发布环境验证。

改名前的配置：

```json
{
  "server": {
    "timeout_seconds": 30
  }
}
```

改名后的配置：

```json
{
  "server": {
    "request_timeout_seconds": 30
  }
}
```

按顺序执行以下步骤：

1. 备份现有配置，并确认备份可读。

   ```bash
   cp /etc/demo/config.json /etc/demo/config.json.bak
   ```

2. 将 `timeout_seconds` 改为 `request_timeout_seconds`，保留原有数值 `30`，并删除旧配置项。

3. 重启服务并检查健康状态。请将示例服务名和地址替换为实际部署值。

   ```bash
   sudo systemctl restart demo-api
   curl --fail http://127.0.0.1:8000/health
   ```

如果升级失败，恢复说明可以要求从备份恢复配置并重启服务：

```bash
sudo cp /etc/demo/config.json.bak /etc/demo/config.json
sudo systemctl restart demo-api
```

这些步骤是供维护者审阅和发布的文档示例，工作台不会根据 Git 提交推断配置迁移，也不会执行其中的命令。

### 按变更文件检查遗漏

确认版本范围并生成草稿后，左侧「版本内容」区域会出现「提交记录」和「变更文件」两个视图。切换到「变更文件」即可从真实 Git 版本范围读取文件列表，并按文件所在目录分组。每个文件下会列出修改它的提交、短哈希和提交摘要，展开「查看提交摘要」可以核对提交正文。

工具会读取仓库根目录的 `CHANGELOG.md`，查找与目标标签对应的版本条目。提交的完整哈希、短哈希或条目中的提交摘要匹配时，会标记为「已覆盖」；没有匹配的提交会标记为「未在当前版本条目中找到」。如果提交尚未纳入当前草稿，点击「一键加入草稿」即可把它加入右侧 Markdown 草稿并立即刷新预览。该操作只修改当前网页中的草稿状态，不会改写 Git 历史或 `CHANGELOG.md`。

例如，仓库已有 `v1.2.0` 和 `v1.3.0` 标签时，启动审阅页并选择这两个标签：

```bash
release-notes-studio web --repo ./my-project --port 8080
```

在页面中确认 `v1.2.0` → `v1.3.0` 的提交范围，点击「确认选择并生成草稿」，再切换「变更文件」。目录列表可以帮助发现只改动了某个模块、但还没有写入 `CHANGELOG.md` 或当前草稿的提交。加入遗漏提交后，再从右侧「生成 Release 草稿」导出最终 Markdown。

网页从 `--repo` 指定的仓库读取 Git 数据。点击「保存草稿」后，完整 Release 草稿的双受众正文保存在仓库内的 `.release-notes-studio/release-drafts/<范围哈希>-release.json`；升级指南单独按版本范围保存为同目录中的 `<范围哈希>.json`，再次选择相同仓库和范围可继续使用。网页中的图文草稿和图片保存在系统临时目录下的 `release-notes-studio/illustrated-bundle/`，不会写入项目仓库。命令行 `audiences` 工作区默认保存在仓库内的 `.release-notes-studio/audience-variants/<目标版本>/`。下载后的 Markdown 是普通文本文件，可继续用任意编辑器修改，再粘贴到项目发布页。

### 并排比较两个已保存版本

启动网页后，点击顶部的「版本时间线」进入已发布版本列表。时间线会合并本地 Git 标签与 `CHANGELOG.md` 条目；比较仅支持有已保存正文的 `CHANGELOG.md` 版本，列表中的 Git 标签若没有对应正文则不可选。在版本卡片上点击「设为旧版本」和「设为新版本」，或打开版本说明后使用同名按钮，再点击列表下方的「比较版本」。页面会分类展示新增、修改和移除的条目，并提供「查看某版本第 N 行」按钮跳回对应正文位置。比较结果同时显示 Markdown 预览，可点击「导出差异 Markdown」下载简体中文文件。

```bash
release-notes-studio web --repo ./my-project
```

## 自定义提交分类

默认按 Conventional Commits 类型分类：`feat` / `feature` 对应「新增功能」，`fix` / `bugfix` / `hotfix` 对应「修复」，`perf` 对应「性能优化」，`chore`、`refactor`、`docs`、`test`、`build`、`ci` 和 `style` 对应「维护」。无法识别的类型默认归入「其他变更」；没有类型前缀的中文提交仍会尝试按「修复」「新增」「支持」等关键词识别，未识别时归入「其他变更」，并保留在草稿中供人工审阅。自动分类不代表兼容性判断；破坏性变更需要在提交主题中用 `feat!:`、`fix(api)!:` 等显式标记，或在正文写 `BREAKING CHANGE:` / `BREAKING-CHANGE:`，网页编辑器也可勾选「破坏性变更」。如需覆盖默认分类或添加自定义分类，可使用 JSON 规则：

创建一个 UTF-8 JSON 规则文件，例如 `release-rules.json`：

```json
[
  {"pattern": "^feat(?:ure)?(?:\\([^)]*\\))?!?[:：]", "category": "新增功能"},
  {"pattern": "^(?:fix|bugfix|hotfix)(?:\\([^)]*\\))?!?[:：]", "category": "修复"},
  {"pattern": "^perf(?:\\([^)]*\\))?!?[:：]", "category": "性能优化"},
  {"pattern": "^(?:docs?|chore|refactor|test|build|ci|style)(?:\\([^)]*\\))?!?[:：]", "category": "维护"}
]
```

```bash
release-notes-studio generate v1.0.0 v1.1.0 --repo . \
  --rules release-rules.json -o RELEASE-v1.1.0.md
```

规则使用 Python 正则表达式，不区分大小写，对提交主题和正文匹配。**按数组顺序使用首条匹配规则**；没有命中自定义规则时继续应用上述内置分类。`generate` 与 `draft-range` 都可以通过 `--rules` 读取规则文件；`draft-range` 不指定 `--output` 时在终端预览，指定后导出 Markdown：

```bash
# 预览分类草稿
release-notes-studio draft-range v1.2.0 v1.3.0 --repo ./my-project \
  --rules release-rules.json

# 导出分类草稿
release-notes-studio draft-range v1.2.0 v1.3.0 --repo ./my-project \
  --rules release-rules.json --output RELEASE-v1.3.0.md
```

自定义分类会作为单独的 Markdown 小节导出。仓库附带可直接复制的 [规则示例](examples/rules.json)。可以运行 `python scripts/smoke_change_categories.py`，用真实临时 Git 仓库检查自动分类、未识别条目保留在草稿中，以及草稿预览和导出；脚本结束后会清理临时仓库，不修改当前仓库。

网页中展开「自定义提交分类规则」，把同样的 JSON 内容粘贴到「规则 JSON」后再读取提交。需要只调整一条提交时，直接修改该条目的分类即可。

## 实际使用示例

在另一个本地项目中生成草稿，不必切换目录：

```bash
release-notes-studio generate v2.0.0 v2.1.0 --repo ./my-project \
  --title "v2.1.0 发布说明" --exclude-other -o v2.1.0.md
release-notes-studio web --repo ./my-project --port 8080
```

除基本草稿外，已有命令还可处理常见发布文档：

| 需求 | 命令示例 |
| --- | --- |
| 生成带摘要、安装提示等字段的完整发布草稿 | `release-notes-studio release v1.0.0 v1.1.0 --repo . -o Release.md` |
| 从已保存草稿导出 GitHub Release 正文 | `release-notes-studio release-body v1.1.0 --draft-source drafts/release-v1.1.0.json -o github-release-v1.1.0.md` |
| 按 Git 版本范围整理升级概览 | `release-notes-studio upgrade v1.0.0 v1.1.0 --repo . -o 升级指南.md` |
| 预览并导出用户版和开发者版 | `release-notes-studio audiences v1.0.0 v1.1.0 --repo . --preview both --export-dir ./release-notes` |
| 预览更新日志条目 | `release-notes-studio changelog v1.0.0 v1.1.0 --repo .` |

### 合并多个组件的版本总览

客户端、服务端和命令行工具可以继续各自维护版本草稿，再把已经审阅过的草稿合并为一份总览。总览只读取来源文件，不会改写原始草稿；每个组件会保留名称、版本、原始条目和链接，并显示条目数量。

先按项目实际的版本范围分别导出三份草稿（下面的路径可以替换为已有草稿）：

```bash
mkdir -p drafts
release-notes-studio release v2.3.0 v2.4.0 --repo ./client \
  --project "客户端" --output drafts/client.md
release-notes-studio release v2.3.0 v2.4.0 --repo ./server \
  --project "服务端" --output drafts/server.md
release-notes-studio release v2.3.0 v2.4.0 --repo ./cli \
  --project "命令行工具" --output drafts/cli.md
```

使用 `overview` 指定草稿、显示名称和排列顺序。`--order` 使用从 `0` 开始的草稿序号，因此下面的 `1,0,2` 会把服务端放在最前面：

```bash
release-notes overview \
  drafts/client.md drafts/server.md drafts/cli.md \
  --component "客户端" \
  --component "服务端" \
  --component "命令行工具" \
  --order 1,0,2 \
  --title "产品 2.4.0 版本总览" \
  --date 2026-12-12 \
  --summary "客户端、服务端和命令行工具同步更新。" \
  --output 产品-2.4.0-总览.md
```

省略 `--output` 会把 Markdown 输出到终端，便于在流水线中继续处理。导出的结构以一级标题作为总览标题，每个组件使用二级标题，组件版本和条目数量位于标题下方；组件原有的分类条目及 `下载地址`、`文档地址` 等链接会原样保留。

也可以直接在网页中完成同一流程。先把 Markdown 或 JSON 草稿保存到项目的 `drafts/`、`release-drafts/` 或 `release-notes/` 目录，再运行 `release-notes-studio web --repo .` 并打开「组件版本总览」。页面会列出这些草稿；勾选要汇总的组件，为每份填写组件名称，并使用「上移」「下移」调整顺序，再编辑总览标题、发布日期和简短说明。点击「生成总览预览」核对二级标题、版本、条目数量和链接，最后使用「下载 Markdown」导出。网页保存和导出只产生总览文件，来源草稿保持不变；CLI 与网页使用相同的渲染格式，组件顺序和正文一致。仓库中提供了可直接运行的三份示例草稿（`examples/component-overview/client.md`、`server.md`、`cli.md`），它们包含版本、分类条目和下载/文档链接：

```bash
release-notes overview examples/component-overview/client.md \
  examples/component-overview/server.md examples/component-overview/cli.md \
  --component 客户端 --component 服务端 --component 命令行工具 \
  --order 1,0,2 --title "产品 2.4.0 版本总览" --date 2026-12-12 \
  --summary "三个组件同步更新。" --output 产品-2.4.0-总览.md
cat 产品-2.4.0-总览.md
```

这条命令会把服务端、客户端、命令行工具按 `1,0,2` 顺序输出；检查结果应包含三个二级组件标题、各自的版本和条目数量，并保留每份草稿中的下载和文档两个链接（总计六个）。

#### 网页端两份草稿冒烟验证

下面的步骤使用真实 Git 版本生成客户端和服务端草稿，适合在发布前检查网页流程（把版本引用换成两个仓库中实际存在的标签）：

```bash
mkdir -p drafts
release-notes release v2.3.0 v2.4.0 --repo ./client --project 客户端 \
  --download-url https://example.com/downloads/client-2.4.0 \
  --docs-url https://example.com/docs/client-2.4.0 --output drafts/client.md
release-notes release v2.3.0 v2.4.0 --repo ./server --project 服务端 \
  --download-url https://example.com/downloads/server-2.4.0 \
  --docs-url https://example.com/docs/server-2.4.0 --output drafts/server.md
release-notes-studio web --repo .
```

打开终端显示的地址，进入「组件版本总览」，勾选 `drafts/client.md` 和 `drafts/server.md`，把服务端点「上移」到客户端之前，填写总览标题、发布日期和说明，点击「生成总览预览」再点「下载 Markdown」。核对导出内容中的 `## 服务端`、`## 客户端`、两个 `组件版本`、条目数量及下载/文档链接；随后运行下面的 CLI 命令，顺序、条目和链接应与网页导出完全一致：

```bash
release-notes overview drafts/client.md drafts/server.md \
  --component 客户端 --component 服务端 --order 1,0 \
  --title "客户端与服务端 2.4.0 版本总览" --date 2026-12-12 \
  --summary "客户端与服务端同步更新。" --output drafts/cli-overview.md
```

网页和 CLI 都只读取 `drafts/client.md`、`drafts/server.md`；可以在导出前后比较两个来源文件的校验和，确认它们没有被总览流程覆盖。

`upgrade` 根据提交说明和文件差异整理新增功能、变化内容及升级注意事项，输出供维护者复核的概览。需要适用版本、准备事项、配置变更示例、有序操作步骤和恢复说明时，请在网页版本草稿中填写升级指南，该指南会随 Release Markdown 导出。`changelog` 加 `--write` 才会写入 `CHANGELOG.md`。`release` 支持 `--body-file` 使用已审阅的 Markdown，支持重复传入 `--commit` 只选取范围内的指定提交。其余参数可通过各命令的 `--help` 查看。

## 导出 GitHub Release 正文

需要直接生成适合粘贴到 GitHub Release 页面的精简正文时，可用 `github-release-draft`。它与 `release` 共用选项，但只输出标题、变更内容和升级提示；原有 `release` 命令仍生成包含发布日期、下载和文档等字段的完整草稿。两种命令都只读取本地 Git 历史并写入本地文件，不调用 GitHub API，不需要 GitHub 凭据或网络。

两个版本参数表示 Git 的 `起始标签..目标标签` 范围：不包含起始标签对应的提交，包含目标标签对应的提交。范围内没有变更时，工具会提示无变更并停止，不会生成空的 Release 草稿；请检查标签或选择正确的范围。

`release-body` 按版本读取已保存的 Release JSON 或 Markdown 草稿，原样导出其中已审阅的 Markdown。它不重新读取 Git、不重新生成说明，也不会调用 GitHub API。

```text
release-notes-studio release-body 版本 --draft-source 草稿文件或目录 \
  [--audience user|developer] [-o 正文文件]
```

如果使用 `github-release-draft` 保存了 JSON 草稿，之后也可以按版本重新导出其中已保存的正文：

```bash
release-notes-studio github-release-draft v1.2.0 v1.3.0 --repo . \
  --project "示例项目" \
  --installation "升级前请备份数据库。" \
  --draft-output drafts/release-v1.3.0.json \
  --output RELEASE-v1.3.0.md
release-notes-studio release-body v1.3.0 \
  --draft-source drafts/release-v1.3.0.json \
  --audience user --output RELEASE-v1.3.0.md
```

已有 `draft-range` 生成的提交范围 Markdown 时，可以先人工审阅这份文件，再把它作为 `release --body-file` 的变更正文，保存完整 JSON 草稿后使用同一导出命令：

```bash
release-notes-studio draft-range v1.2.0 v1.3.0 --repo . \
  --output drafts/changes-v1.3.0.md
release-notes-studio release v1.2.0 v1.3.0 --repo . \
  --body-file drafts/changes-v1.3.0.md \
  --draft-output drafts/release-v1.3.0.json \
  --output drafts/release-v1.3.0.md
```

`--draft-source` 必填，可以指定单份 JSON 或 Markdown 草稿，也可以指定保存草稿的目录。网页保存的完整 Release 草稿目录是 `.release-notes-studio/release-drafts`。版本号可以省略 `v` 前缀，也可以写成 `refs/tags/版本号`；导出时优先使用草稿中的实际标签，没有标签时使用 `v` 加版本号。`--audience user` 选择普通读者版，`--audience developer` 选择维护者版；需要继续修改时，先使用网页编辑器或 `release-edit` 保存修改，再运行 `release-body`。

省略 `--output`（或 `-o`）时，标准输出只有完整 Markdown，可直接重定向到文件；版本标签单独输出到标准错误，因此不会混入正文。例如：

```bash
release-notes-studio release-body v1.3.0 \
  --draft-source .release-notes-studio/release-drafts \
  --audience developer > RELEASE-v1.3.0.md
```

终端会另外显示 `版本标签：v1.3.0`。这里的版本标签用于确认本次正文对应的发布版本；命令不会创建或移动 Git 标签。找不到指定版本的草稿时，命令会显示中文错误并以状态码 `2` 退出，不会改用其他版本或生成新草稿。导出文件不能覆盖来源草稿。

审阅导出的 `RELEASE-v1.3.0.md` 后，即可复制到 GitHub Release 正文栏，或作为下文 `publish --body-file RELEASE-v1.3.0.md` 的输入。`release-body` 只导出正文，实际创建 GitHub Release 时仍需按发布流程确认仓库和本地标签。

## 发布为 GitHub Release

在网页中完成草稿编辑并生成发布核对版 Markdown 后，逐项确认所有发布核对项；核对完成后会显示「发布到 GitHub」区域。点击「读取仓库与本地标签」，默认从 `origin` 读取 GitHub 仓库，也可以填写 `所有者/仓库名`，再从本地标签列表选择目标标签。选择用户版或开发者版正文，以及「创建草稿 Release」或「正式发布」，点击「预览 GitHub Release」检查仓库、标签、标题、发布方式和完整 Markdown 正文。确认这些信息后勾选确认框并创建；成功时页面会显示 GitHub 返回的 Release 地址。

网页和命令行都使用已有 GitHub 凭据，不会把令牌写入项目文件。可先运行 `gh auth login` 登录 GitHub CLI，也可设置 `RELEASE_NOTES_GITHUB_TOKEN`、`GH_TOKEN`、`GITHUB_TOKEN` 或 `GITHUB_ACCESS_TOKEN` 环境变量。令牌需要对目标仓库有内容写入权限。若本地标签已存在于 GitHub，工具会核对标签指向的提交；两端提交不一致时不会创建 Release。

已有审阅好的 Markdown 文件时，也可以用 `publish` 命令发布。默认只创建草稿；加入 `--publish` 才会正式发布。运行前会预览内容并要求确认，`--yes` 可用于已确认内容的自动化流程：

```bash
release-notes-studio publish v1.3.0 --repo . \
  --repository octocat/Hello-World \
  --title "示例项目 v1.3.0" \
  --body-file RELEASE-v1.3.0.md
```

将 `--repository` 替换为目标仓库；若当前仓库的 `origin` 已指向 GitHub，可省略它。加入 `--publish` 会立即正式发布；省略 `--repository` 时也可通过 `GITHUB_REPOSITORY=所有者/仓库名` 指定仓库。网页和命令行创建成功后都会返回实际 Release 地址。

## 自带冒烟验证

安装后，在一个可写目录运行：

```bash
release-notes-studio smoke --repo .
```

命令会在指定目录下创建临时示例 Git 仓库，写入带标签的中文示例提交，通过真实 CLI 生成发布说明文件，并检查新增、修复、其他变更及版本范围是否正确。验证结束自动清理临时目录，成功时显示中文结果；失败时退出码非零。它不会在你的项目中创建提交或标签。

## 开发与验证

在源码根目录运行以下本地核心检查。它们也包含在 GitHub Actions 中；工作流还会运行其他专项验收命令，完整顺序见 [CI 工作流](.github/workflows/ci.yml)：

```bash
python -m pip install .
python -m compileall -q release_notes_studio tests
python -m unittest discover -s tests -v
release-notes-studio smoke --repo .
python scripts/smoke_github_release_body.py
```

测试使用真实临时 Git 仓库，覆盖提交解析、分类规则、Markdown 导出和本地 HTTP 流程。无需连接外部服务。未安装时，也可以使用 `python3 -m release_notes_studio` 代替入口命令，例如 `python3 -m release_notes_studio generate v1.0.0 v1.1.0 --repo .`。

`smoke_github_release_body.py` 使用临时 JSON 草稿调用 `release-body`，检查完整正文、版本标签、错误提示和来源草稿未被改动；无需 GitHub 凭据或网络。

完整 Release 草稿的生成、编辑和重新打开流程可单独验证：

```bash
python scripts/smoke_release_draft_edit.py
```

脚本使用真实临时 Git 仓库生成完整草稿，修改标题和正文、重排条目，再保存、重新打开并导出，检查人工编辑后的 Markdown 原文是否保持一致。验证在本地完成，不需要外部服务。

Release 模板的保存、列出、选择及标题占位符和分类顺序可单独验收：

```bash
python scripts/smoke_release_note_templates.py
```

两个已保存 Release 草稿的命令行对比流程可单独验证：

```bash
python scripts/smoke_release_draft_diff.py
```

提交范围草稿的标签读取、分类、完整提交引用和已有文件保护可单独验证：

```bash
python scripts/smoke_commit_range_draft.py
```

脚本会创建临时 Git 仓库和标签，通过真实 CLI 生成草稿，并检查合并条目保留所有来源提交、已有文件内容不变，以及空范围和无效引用的提示；运行后自动清理临时仓库。

两个附注标签生成草稿的专项验收可单独运行：

```bash
python scripts/smoke_tag_range_release_notes.py
```

脚本会创建真实临时 Git 仓库和附注标签，验证起始提交排除、目标提交包含、范围外提交排除、三类内容分类和完整提交哈希；还会检查起始标签无效、目标标签无效及空范围时的提示，确认这些情况不会生成草稿，运行后自动清理临时仓库。

多条功能记录合并、来源提交追溯，以及合并结果保存、重新打开并用于两种受众版本的流程可单独验证：

```bash
python scripts/smoke_editorial_entry_merge.py
```

该脚本使用临时 Git 仓库检查合并预览、取消和确认行为，并验证保存后重新打开的草稿仍保留合并条目及来源信息；不会改动当前项目仓库。

浏览器端到端冒烟脚本需要额外安装 Playwright，并确保系统已有可用的 Chromium。安装 Playwright 后运行：

```bash
python -m pip install playwright
mkdir -p .tmp
TMPDIR="$PWD/.tmp" python scripts/smoke_audience_release_preview.py
```

读者版本预览脚本会创建临时真实 Git 仓库并启动本地网页，检查普通读者精简版与维护者完整版的标题、条目和详略，验证手工编辑即时更新预览、保存后重新打开恢复受众选择，以及两版下载内容与当前 Markdown 一致。脚本同时检查浏览器错误和 HTTP 错误，结束后关闭服务并清理临时仓库与下载文件。

可通过 `PLAYWRIGHT_BROWSERS_PATH` 复用已有浏览器缓存，或通过 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指定已有 Chromium 可执行文件。若本机尚无 Chromium，可按 Playwright 官方安装说明安装浏览器；无需重复下载已经安装的浏览器。

增量检查与图文编辑的浏览器流程可另行运行：

```bash
python examples/draft_refresh/smoke.py
```

该脚本会创建临时真实 Git 仓库并启动本地网页，通过浏览器验证编辑、分类、隐藏、合并、选择新增提交、重复检查和 Markdown 下载；仓库与下载文件均保留在临时目录中，不会改动当前项目。

## 使用边界

草稿的依据是提交记录，提交信息不完整时需要人工补充。标签或历史缺失时，先在项目中取得所需 Git 历史；浅克隆可按项目需要获取标签和完整历史。Markdown 导出保留人工审阅步骤，适合发布前整理，不会替你判断哪些变更已经上线。

采用 [MIT 许可证](LICENSE)。
