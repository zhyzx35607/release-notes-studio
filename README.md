# Release Notes Studio：Git 版本升级指南

Release Notes Studio 是一款本地优先的 Git 发布说明工具。选择较早版本和较新版本后，它会读取两者之间的提交与文件变更，生成面向软件使用者的中文升级指南，并按「新增功能」「变化内容」「升级注意事项」分组，方便发布者审阅、复制或导出 Markdown。

## 功能亮点

- 比较 Git 标签、分支或提交，整理两个版本之间的变化。
- 生成中文升级指南，而非只输出提交记录列表。
- 通过命令行打印或导出 Markdown，也可在本地网页中预览、复制和导出。
- 直接读取本地 Git 仓库，无需上传代码或配置外部服务。

## 环境要求

- Python 3.10 或更高版本
- Git

本项目运行时仅使用 Python 标准库。克隆项目后安装命令行入口：

```bash
python3 -m pip install -e .
```

之后可在目标 Git 仓库目录中运行以下命令；也可以通过 `--repo` 指定仓库路径。

## 快速开始

在本地 Git 仓库中比较两个标签并生成指南：

```bash
python3 -m release_notes_studio upgrade --repo . v1.0.0 v1.1.0
```

命令会将中文 Markdown 输出到终端。也可以将结果保存到文件：

```bash
python3 -m release_notes_studio upgrade --repo . v1.0.0 v1.1.0 -o 升级指南.md
```

起始版本应早于目标版本；版本参数可以是仓库可解析的 Git 修订，例如标签名或提交哈希。

## 网页预览

在目标仓库中启动本地网页：

```bash
python3 -m release_notes_studio web --repo .
```

打开终端显示的本地地址，在页面中选择起始和目标版本并生成指南。页面按三个主题展示结果，可复制指南内容，或下载为 Markdown 文件。

## 命令帮助

查看可用命令及参数：

```bash
python3 -m release_notes_studio --help
python3 -m release_notes_studio upgrade --help
python3 -m release_notes_studio web --help
```
