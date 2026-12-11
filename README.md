# Release Notes Studio（版本说明工作台）

Release Notes Studio 是一款本地运行的 Git 版本说明工具。选择起始版本和目标版本后，它会读取两者之间的提交与文件变更，整理中文升级指南和 Release 草稿，供维护者审阅、核对并发布。

## 功能

- 比较 Git 标签、分支或提交，按时间顺序查看版本间的变更。
- 选择连续 Git 版本范围，将其中各版本的重要变更按版本顺序整理为升级指南。
- 在网页中编辑、预览并导出简体中文 Markdown 升级指南，也可从命令行生成并保存。
- 根据版本变更生成 Release 标题、发布日期、摘要、变更正文和升级提示。
- 从同一 Git 版本范围生成用户版和开发者版说明；命令行与网页均支持分别编辑、预览和导出 Markdown。
- 填写下载地址、文档地址和致谢信息，预览、复制或导出完整 Markdown。
- 汇总当前版本范围内 Git 提交的真实作者、提交数量和变更文件，供维护者勾选贡献者、编辑展示名称并生成致谢 Markdown。
- 发布前逐项确认、隐藏或编辑变更摘要，查看待核对数量并导出最终 Markdown。
- 从已核对的版本草稿直接创建 GitHub Release 草稿或正式 Release，发布前可检查仓库、标签、标题和正文，成功后显示 Release 地址。
- 在本地网页中选择版本并审阅内容，也可通过命令行输出到终端或保存为文件。
- 版本说明生成和审阅直接读取本地 Git 仓库，不会上传源代码。发布时会向 GitHub 查询所选标签对应的提交，并发送标签、标题、说明正文和目标提交 SHA。

## 环境与安装

需要 Python 3.10 或更高版本以及 Git。项目运行时仅依赖 Python 标准库。在 Release Notes Studio 项目目录安装：

```bash
python3 -m pip install -e .
```

安装后可以在目标 Git 仓库目录中运行命令，也可以通过 `--repo` 指定仓库路径。

## 快速开始

### 启动网页工作台

在要审阅的 Git 仓库目录中运行：

```bash
release-notes-studio web --repo .
```

打开终端显示的本地地址，选择起始版本和目标版本。网页会先列出此范围内的候选提交，确认本次发布内容后，再生成并审阅升级指南或 Release 草稿。

### 筛选本次发布的提交

网页工作台解析版本范围后，会展示每条候选提交的摘要、短哈希、作者、提交时间和变更文件数量。展开“查看变更文件”可核对该提交修改的具体路径。可以按摘要、作者、时间、哈希或文件名搜索，逐条勾选本次发布实际包含的提交，也可以全选或反选。默认会选中范围内的所有提交；生成前可取消尚未上线、下一版本内容或仅用于内部维护的提交。

确认后，所选提交会直接驱动用户版、开发者版和 Release 草稿正文生成。变更文件审阅也只列出所选提交涉及的文件；未选提交不会进入本次说明正文或文件审阅范围。生成后，页面会显示本次采用和排除的提交数量，便于发布前复核。之后仍可编辑两种版本的 Markdown、逐项核对变更，并导出正文或继续创建 GitHub Release 草稿。

### 生成贡献者致谢

选择起止版本后，工作台会根据两个版本之间的真实 Git 提交整理作者、提交数量和涉及文件。维护者可在版本编辑页勾选需要致谢的贡献者，并编辑 Release 中显示的名称；未勾选的作者不会出现在致谢区。工作台会把已选作者整理成简洁的 Markdown「致谢」区，可在用户版或开发者版中预览、编辑和导出，也会随所选版本出现在 GitHub Release 发布前预览中。

致谢名单来自 Git 提交作者信息，反映的是提交范围，不会根据提交内容推测贡献者。需要感谢未出现在本次提交范围内的测试者或反馈者时，可继续在致谢编辑区手动补充。

### 生成连续升级指南

启动网页工作台：

```bash
release-notes-studio web --repo .
```

点击页面右上方的“打开升级指南”，选择连续版本范围的起始版本和目标版本，再点击“生成升级指南”。工作台会读取该范围的 Git 历史，并将范围内各个 Git 标签的变更分段整理，供团队按版本顺序查看和复核。

在“升级指南”编辑区可直接修改 Markdown，预览会随编辑内容实时更新。确认后可复制内容或点击“导出 Markdown”下载简体中文指南。

命令行也可以比较两个 Git 版本并在终端查看指南：

```bash
release-notes-studio upgrade --repo . v1.0.0 v1.1.0
```

导出为 Markdown 文件：

```bash
release-notes-studio upgrade --repo . v1.0.0 v1.1.0 -o 升级指南.md
```

起始版本应早于目标版本。命令行参数可以是仓库可解析的 Git 标签、分支或提交；网页工作台会按范围内的 Git 标签逐版本整理内容。

### 生成 Release 草稿

使用版本间的提交自动生成草稿，并填写发布所需链接和致谢：

```bash
release-notes-studio release --repo . v1.0.0 v1.1.0 \
  --project "示例项目" \
  --date 2026-12-10 \
  --download-url https://example.com/releases/v1.1.0 \
  --docs-url https://example.com/docs \
  --contributor-credits \
  --acknowledgements "感谢所有参与测试和反馈的用户。"
```

`--contributor-credits` 会按这两个 Git 版本之间的真实提交作者生成致谢；可与 `--acknowledgements`（别名 `--thanks`）同时使用，以补充其他致谢文案。命令默认把最终 Markdown 输出到终端，方便复制。使用 `-o` 保存为文件：

```bash
release-notes-studio release --repo . v1.0.0 v1.1.0 -o Release-v1.1.0.md
```

草稿默认根据版本变更生成标题、摘要、正文和升级提示。未填写下载或文档地址时会保留「待填写」占位。可用 `--title`、`--summary` 和 `--installation` 自定义标题、摘要及升级提示，也可用 `--body-file 已整理的变更.md` 将已有 Markdown 作为变更正文。省略 `--date` 时使用当天日期。

命令行也可按 Git 提交哈希限定发布范围。先查看两个版本之间的提交，再对要纳入的提交重复传入 `--commit`；指定的提交必须属于该版本范围：

```bash
git log --reverse --format='提交：%H%n作者：%an%n时间：%aI%n摘要：%s' --name-only v1.0.0..v1.1.0

release-notes-studio release --repo . v1.0.0 v1.1.0 \
  --commit 0123456789abcdef0123456789abcdef01234567 \
  --commit 89abcdef0123456789abcdef0123456789abcdef \
  -o Release-v1.1.0.md
```

`--commit` 可重复使用，参数填写完整提交哈希；没有传入时仍按整个版本范围生成草稿。需要逐条查看并勾选作者、时间和变更文件时，可使用上方的网页工作台。

### 同一版本维护用户版和开发者版

网页工作台和命令行都可以从同一版本范围生成两份说明。用户版突出功能变化和使用影响，开发者版保留提交、模块、文件及技术信息；版本范围和来源相同，两份 Markdown 可分别编辑。

#### 命令行维护和导出

在 Git 仓库目录中运行以下命令，生成并预览两份版本说明：

```bash
release-notes-studio audiences v1.0.0 v1.1.0 --repo . --preview both
```

默认工作区位于 `.release-notes-studio/audience-variants/v1.1.0/`，其中 `user.md` 和 `developer.md` 是可编辑、可直接交付的 Markdown 稿件，`draft.json` 保存共享版本信息和上次生成稿。也可以用 `--workspace drafts/v1.1.0` 指定工作区。重复运行会读取已保存的稿件；缺失的那一版会自动补生成。

可用 `--preview user` 或 `--preview developer` 单独预览一版；省略 `--preview` 时命令会显示稿件保存位置。添加 `--edit` 后，命令会按顺序用 `VISUAL` 或 `EDITOR` 环境变量指定的编辑器打开 `user.md` 和 `developer.md`。例如，预览并把当前稿件复制到交付目录：

```bash
release-notes-studio audiences v1.0.0 v1.1.0 --repo . \
  --preview both \
  --export-dir dist/v1.1.0
```

`--export-dir` 会将当前两份 Markdown 导出为该目录下的 `user.md` 和 `developer.md`。如只需在后续流程中使用，可直接读取工作区内的 Markdown。

调整版本范围或提交后，添加 `--regenerate` 重新生成两版。命令会与上次生成稿比较：未编辑的一版使用新内容，已编辑的一版保留手工修改；因此可以更新版本信息，同时继续维护各自的定制文案。

#### 网页工作台

运行 `release-notes-studio web --repo .`，选择起始版本和目标版本并生成草稿后，在右侧 Markdown 编辑区切换“用户版”或“开发者版”。版本号、日期和提交来源共用，正文分别保存。编辑时可在两个受众按钮间切换正文与预览，修改会自动保存到当前本地仓库对应的草稿。重新打开工作台后会恢复两版内容。点击“复制当前版本”复制所选受众的 Markdown，点击“下载当前版本”导出对应 `.md` 文件。需要包含效果截图时，“下载 ZIP 图文包”也会使用当前选中的正文。

两版正文共用同一组已选变更。调整标签范围或已选提交后，先点击“重新生成两版”更新内容，再分别检查和编辑。

### 按时间线浏览已发布版本

在目标 Git 仓库启动网页工作台后，打开页面顶部的“版本时间线”（也可访问同一工作台的 `/timeline`）。时间线按发布时间展示仓库已有的版本说明，可按版本号或日期筛选；每条记录会标明版本对应的 Git 标签或提交范围，便于定位源码变更。

选择一个版本可打开详情，并在用户版与开发者版说明之间切换。详情页的“下载 Markdown”会导出当前受众对应的说明文件。若时间线中缺少某个版本，请先确认该版本已记录在仓库现有版本说明数据中，并且对应 Git 标签或提交仍可读取。

## 添加截图并导出图文发布包

启动本地网页工作台并生成 Release 草稿后，可在“变更正文”编辑区选择插入位置，上传本地截图并填写图片说明。截图会出现在所选位置，预览中显示真实图片；需要调整时可替换或移除图片。草稿刷新后仍会保留图片、位置和说明。系统会为每张上传图片生成唯一文件名。

例如，新增功能介绍可以包含截图和说明：

```markdown
## 批量导出

![批量导出界面](images/0123456789abcdef0123456789abcdef.png)

选择多个版本后，可一次性下载完整的 Markdown 发布说明。
```

完成编辑后，下载图文发布包 ZIP。包内包含 Markdown、`images/` 图片目录和离线预览页。将 ZIP 解压到其他目录后，直接打开离线预览页即可查看图片；Markdown 使用包内图片的相对路径，可随整个目录一同迁移。原有 Markdown 导出仍可用于只需文本的场景。

## 审阅并发布 GitHub Release

1. 在目标仓库运行 `release-notes-studio web --repo .`，选择版本并生成 Release 草稿。
2. 在 Markdown 编辑区选择用户版或开发者版并编辑正文，再逐项核对变更。全部确认后生成核对版 Markdown。切换受众版本后需重新生成核对版。
3. 在草稿页面的 GitHub Release 区域选择本地 Git 标签、发布方式和要发布的正文版本。用户版适合面向产品用户发布，开发者版可包含技术细节、升级提示和兼容性说明。
4. 点击“预览 GitHub Release”，检查页面显示的仓库、标签、标题、受众版本和将发布的正文，再确认并创建。发布正文来自所选受众版本的编辑内容。成功后页面会显示 GitHub Release 的实际地址。

网页会从当前仓库的 GitHub 远程地址识别发布仓库。认证可使用 GitHub CLI 已登录的凭据，或设置 `RELEASE_NOTES_GITHUB_TOKEN`、`GH_TOKEN`、`GITHUB_TOKEN` 或 `GITHUB_ACCESS_TOKEN` 环境变量。令牌需要对目标仓库有创建 Release 的权限。不要把令牌写入命令行参数或提交到仓库。

可以在专用的可写测试仓库中运行真实 API 冒烟验证。先运行 `gh auth login --hostname github.com`，或在当前 shell 中设置上述令牌环境变量。`--repo` 必须是测试仓库的本地检出，且其 `HEAD` 提交已存在于 GitHub 测试仓库中；脚本会使用明确指定的 `owner/name` 创建临时标签和草稿 Release，读取并核对标题、正文及草稿状态，然后删除 Release 和标签。它会将不含凭据的验证与清理结果保存为 JSON：

```bash
python scripts/github_release_api_smoke.py \
  --repo /path/to/test-repository \
  --repository owner/name \
  --record github-release-api-smoke-result.json
```

只对专用测试仓库运行此脚本。验证失败或清理未完成时，命令会返回非零状态，并在结果文件中记录验证状态。

也可以用命令行发布已保存的说明正文。默认创建 GitHub 草稿，使用 `--publish` 正式发布：

```bash
release-notes-studio publish v1.1.0 --repo . \
  --title "示例项目 v1.1.0 发布说明" \
  --body-file Release-v1.1.0.md
```

命令会先显示仓库、标签、标题、发布方式和正文预览，并等待交互确认。若仓库没有 GitHub `origin` 远端，可用 `--repository 所有者/仓库名` 指定发布仓库。自动化调用可在检查传入的内容后追加 `--yes` 确认执行。

### 发布前逐项核对

网页的“发布核对”区域可在导出前逐条整理 Release 草稿：

1. 查看待核对数量，逐项确认已经检查过的变更。
2. 编辑不够清楚的摘要，或隐藏不应出现在最终发布说明中的项目。
3. 将遗漏的改动作为手工条目补充，再编辑摘要并确认。
4. 生成核对版 Markdown，并在 GitHub Release 区域检查预览后发布。

最终说明只包含已确认且未隐藏的条目，并使用编辑后的摘要。隐藏条目不会自动标记为已确认，因此待核对数量仍会提醒你处理这些条目。核对只影响当前页面中的发布草稿，不会改写 Git 历史或仓库文件。

### 变更文件与 CHANGELOG

生成草稿后可切换到“变更文件”视图，按目录查看两个版本间实际修改的文件及关联提交摘要。页面会标记当前版本的 CHANGELOG 条目已覆盖的提交。发现尚未覆盖的提交时，可直接加入当前 Release 草稿，再到编辑区确认变更说明。

命令行也可以预览或更新 CHANGELOG 条目：

```bash
release-notes-studio changelog --repo . v1.0.0 v1.1.0
release-notes-studio changelog --repo . v1.0.0 v1.1.0 --write
```

默认仅输出预览。使用 `--write` 才会写入 CHANGELOG 文件。

### 将版本说明草稿整理为标准 CHANGELOG

`changelog` 命令读取起始版本和目标版本之间的真实 Git 提交与文件变化，把当前版本整理成 Keep a Changelog 风格的 Markdown 条目。标题使用 `## [版本号] - YYYY-MM-DD`，正文按新增、变更和修复分类，历史版本会继续保留在同一个文件中。

先预览生成结果，确认版本号、发布日期和分类内容：

```bash
release-notes-studio changelog \
  --repo . \
  --version 1.1.0 \
  --date 2026-12-10 \
  v1.0.0 v1.1.0
```

预览结果不会修改仓库文件。确认无误后加入 `--write`，默认写入仓库根目录的 `CHANGELOG.md`：

```bash
release-notes-studio changelog \
  --repo . \
  --version 1.1.0 \
  --date 2026-12-10 \
  --write \
  v1.0.0 v1.1.0
```

也可以通过 `--file docs/CHANGELOG.md` 指定保存路径。重复生成同一版本时会更新该版本条目并保留其他版本，便于发布前反复预览和修订。

生成条目的结构示例：

```markdown
## [1.1.0] - 2026-12-10

### Added

- 新增可供用户使用的功能。

### Changed

- 调整已有行为或使用方式。

### Fixed

- 修复影响用户的缺陷。
```

版本参数可以使用 Git 标签、分支或提交。起始版本应早于目标版本，日期必须使用 `YYYY-MM-DD` 格式。

如果手头已有多个版本说明草稿，可直接使用 `changelog-export` 批量转换。草稿可以是 Markdown 或 JSON 文件，也可以传入包含这些文件的目录；每个草稿需要提供版本号、发布日期以及新增、变更或修复条目。

```bash
# 先在终端预览两个版本的合并结果
release-notes-studio changelog-export drafts/v1.1.0.md drafts/v1.0.0.json

# 确认后保存为 CHANGELOG.md
release-notes-studio changelog-export drafts/ --output CHANGELOG.md
```

生成器会按版本号和发布日期倒序排列条目，统一输出 `Added`、`Changed`、`Fixed` 等 Keep a Changelog 分类。`--output` 指定文件时会创建缺少的父目录；省略该选项只输出预览，不会写入文件。

## 命令帮助

查看所有命令及参数：

```bash
release-notes-studio --help
release-notes-studio upgrade --help
release-notes-studio release --help
release-notes-studio publish --help
release-notes-studio web --help
release-notes-studio audiences --help
```

也可以不安装入口命令，改用 Python 模块形式运行，例如：

```bash
python3 -m release_notes_studio web --repo .
python3 -m release_notes_studio release --repo . v1.0.0 v1.1.0
```
