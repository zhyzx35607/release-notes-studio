# Release Notes Studio：Git 版本说明与发布草稿

Release Notes Studio 是一款本地运行的 Git 发布说明工具。选择起始版本和目标版本后，它会读取两者之间的提交与文件变更，整理中文升级指南；也可以把变更内容组装成可直接审阅和发布的 Release 草稿。

## 功能

- 比较 Git 标签、分支或提交，按时间顺序查看版本间的变更。
- 生成分为「新增功能」「变化内容」「升级注意事项」的中文升级指南。
- 根据版本变更生成 Release 标题、发布日期、摘要、变更正文和升级提示。
- 填写下载地址、文档地址和致谢信息，预览、复制或导出完整 Markdown。
- 发布前逐项确认、隐藏或编辑变更摘要，查看待核对数量并导出最终 Markdown。
- 在本地网页中选择版本、审阅内容；也可通过命令行输出到终端或保存为文件。
- 直接读取本地 Git 仓库，无需上传代码或配置外部服务。

## 环境与安装

需要 Python 3.10 或更高版本以及 Git。项目运行时仅依赖 Python 标准库。在项目目录执行：

```bash
python3 -m pip install -e .
```

安装后可在目标 Git 仓库目录中使用命令；也可以通过 `--repo` 指定仓库路径。

## 快速开始

### 生成升级指南

比较两个 Git 标签并在终端查看指南：

```bash
release-notes-studio upgrade --repo . v1.0.0 v1.1.0
```

也可以导出为 Markdown 文件：

```bash
release-notes-studio upgrade --repo . v1.0.0 v1.1.0 -o 升级指南.md
```

起始版本应早于目标版本。版本参数可以是仓库可解析的 Git 标签、分支或提交。

### 生成 Release 草稿

使用版本间的提交自动生成完整草稿，并填写发布所需链接和致谢：

```bash
release-notes-studio release --repo . v1.0.0 v1.1.0 \
  --project "示例项目" \
  --date 2026-12-10 \
  --download-url https://example.com/releases/v1.1.0 \
  --docs-url https://example.com/docs \
  --acknowledgements "感谢所有参与测试和反馈的用户。"
```

命令默认把最终 Markdown 输出到终端，方便复制。使用 `-o` 保存为文件：

```bash
release-notes-studio release --repo . v1.0.0 v1.1.0 -o Release-v1.1.0.md
```

草稿默认根据版本变更生成标题、摘要、正文和升级提示；未填写下载或文档地址时会保留「待填写」占位。可用 `--title`、`--summary` 和 `--installation` 自定义发布标题、摘要及升级提示，也可用 `--body-file 已整理的变更.md` 将已有 Markdown 作为变更正文。省略 `--date` 时使用当天日期。

### 网页审阅与导出

在目标 Git 仓库启动本地网页：

```bash
release-notes-studio web --repo .
```

打开终端显示的本地地址，在页面中选择起始版本与目标版本，生成并审阅升级指南或 Release 草稿。Release 草稿支持编辑发布信息与链接，页面会显示最终 Markdown，可复制到剪贴板或导出为 `.md` 文件。

生成草稿后可切换到“变更文件”视图，按目录查看两个版本间实际修改的文件及关联提交摘要。页面会标记当前版本的 CHANGELOG 条目已覆盖的提交；检查到尚未覆盖的提交时，可直接加入当前 Release 草稿，再到编辑区确认变更说明。

### 发布前逐项核对

网页的“发布核对”区域可以在导出前逐条整理 Release 草稿。启动工作台后选择要发布的起始和目标版本并生成草稿，再展开核对列表：

1. 查看待核对数量，逐项确认已经检查过的变更；
2. 编辑不够清楚的摘要，或隐藏不应出现在最终发布说明中的项目；
3. 将遗漏的改动作为手工条目补充，再编辑摘要并确认；
4. 导出核对后的 Markdown，作为最终发布说明。

导出内容只包含已确认且未隐藏的条目，并使用编辑后的摘要。隐藏条目不会自动标记为已确认，因此待核对数量仍会提醒你处理这些条目。核对只影响当前页面中的发布草稿，不会改写 Git 历史或仓库文件。

## 命令帮助

查看所有命令及参数：

```bash
release-notes-studio --help
release-notes-studio upgrade --help
release-notes-studio release --help
release-notes-studio web --help
```

也可以不安装入口命令，改用 Python 模块形式运行，例如：

```bash
python3 -m release_notes_studio release --repo . v1.0.0 v1.1.0
```
