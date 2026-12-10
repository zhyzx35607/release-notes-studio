# Release Notes Studio：Git 发布说明与 CHANGELOG 编辑器

Release Notes Studio 从本地 Git 历史整理发布说明和升级指南。选择两个版本后，维护者可以在同一批变更上生成面向用户和开发者的两份说明，并在网页中分别编辑、复制或导出 Markdown。

## 功能亮点

- 比较 Git 标签、分支或提交，读取版本范围内的提交与文件变更。
- 在发布说明审阅页切换“用户版”和“开发者版”：用户版突出新功能、体验变化和升级注意事项；开发者版保留模块、提交及技术细节。
- 两种视图分别保留人工编辑内容，并可单独复制或下载；版本号和发布日期会保留在稿件中。
- 通过命令行生成升级指南，也可在网页中审阅、复制和导出 Markdown。
- 读取现有 `CHANGELOG.md`，编辑版本日期与正文、调整条目顺序，并在写入前预览完整文件。
- 直接读取本地 Git 仓库，无需上传代码或连接外部服务。

## 环境要求与安装

- Python 3.10 或更高版本
- Git

运行时仅使用 Python 标准库。在项目目录安装命令行入口：

```bash
python3 -m pip install -e .
```

## 使用网页审阅两种版本说明

在目标 Git 仓库中启动工作台：

```bash
release-notes-studio web --repo /path/to/your/repository
```

也可以从本项目目录启动，并将当前目录作为目标仓库：

```bash
python3 -m release_notes_studio web --repo .
```

打开终端显示的本地地址，选择起始版本和目标版本并生成草稿。在结果区切换“用户版”或“开发者版”，直接编辑对应 Markdown；需要分享时使用“复制当前版本”或“下载当前版本”。两种稿件分别保留自己的编辑内容，以及版本号和发布日期。

工作台顶部的“打开升级指南”链接会进入原有升级指南页面，也可以直接访问地址后的 `/upgrade`。该页面保留 CHANGELOG 审阅入口：编辑当前版本的发布日期与正文、调整条目顺序、预览完整文件，再选择写入 `CHANGELOG.md`。

## 命令行生成升级指南

在目标 Git 仓库中比较两个版本并将指南打印到终端：

```bash
python3 -m release_notes_studio upgrade --repo . v1.0.0 v1.1.0
```

使用 `-o` 将结果保存为 Markdown 文件：

```bash
python3 -m release_notes_studio upgrade --repo . v1.0.0 v1.1.0 -o 升级指南.md
```

起始版本应早于目标版本。版本参数可以是仓库可解析的标签、分支或提交。

## 更新 CHANGELOG

先预览两个 Git 版本之间的变更如何合并到 `CHANGELOG.md`：

```bash
python3 -m release_notes_studio changelog v1.0.0 v1.1.0 --repo . --version 1.1.0 --date 2026-12-10
```

默认只输出合并后的完整 Markdown，不会修改文件。检查预览后，添加 `--write` 写入文件：

```bash
python3 -m release_notes_studio changelog v1.0.0 v1.1.0 --repo . --version 1.1.0 --date 2026-12-10 --write
```

省略 `--version` 时使用目标 Git 版本名，省略 `--date` 时使用当天日期。默认文件为仓库根目录下的 `CHANGELOG.md`，也可用 `--file docs/CHANGELOG.md` 指定其他路径。同名版本会更新日期和正文；新版本会插入已有版本之前，并保留其他历史内容。

## 命令帮助

```bash
python3 -m release_notes_studio --help
python3 -m release_notes_studio upgrade --help
python3 -m release_notes_studio changelog --help
python3 -m release_notes_studio web --help
```
