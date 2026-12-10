# Release Notes Studio 发布说明工作台

Release Notes Studio 从 Git 标签之间的提交记录生成发布说明草稿。它提供命令行生成和本地网页审阅，方便在导出 Markdown 前筛选提交、调整分类并编辑内容。

## 功能

- 按起止 Git 标签读取提交，并按 Git 历史顺序展示。
- 默认将提交归入“新增功能”“修复”或“其他变更”。
- 使用正则表达式自定义分类规则。
- 在本地网页中搜索、筛选、勾选提交，修改分类和补充说明，预览并下载 Markdown。
- 使用 Python 标准库运行，无需安装第三方运行依赖。

## 安装

需要 Python 3.10 或更新版本，以及 Git。执行一条命令即可从 GitHub 安装：

```bash
python3 -m pip install "git+https://github.com/zhyzx35607/release-notes-studio.git"
```

安装后可在任意本地 Git 仓库目录运行 `release-notes-studio`。开发本项目时，也可以在源码目录执行 `python3 -m pip install -e .`。

## 命令行生成

例如，按 `v1.0.0` 到 `v1.1.0` 的提交生成草稿：

```bash
cd /path/to/your-project
release-notes-studio generate \
  --repo . \
  --from v1.0.0 \
  --to v1.1.0 \
  --title "版本 1.1.0" \
  --output RELEASE_NOTES.md
```

`--output` 路径相对于当前目录。生成的 Markdown 按分类分组，并为每项附上短提交哈希。若不指定 `--title`，工具会根据目标标签生成标题。

### 自定义分类规则

将规则保存为 JSON 数组，按顺序匹配提交标题和正文，首条命中规则生效。未命中时使用内置分类规则。

```json
[
  {"pattern": "^feat(?:\\([^)]*\\))?:", "category": "新增功能"},
  {"pattern": "^fix(?:\\([^)]*\\))?:", "category": "问题修复"},
  {"pattern": "^docs:", "category": "文档"}
]
```

指定规则文件生成：

```bash
release-notes-studio generate \
  --repo . --from v1.0.0 --to v1.1.0 \
  --rules .release-notes-rules.json \
  --output RELEASE_NOTES.md
```

规则类别可以使用自定义名称。规则匹配使用 Python 正则表达式。

## 网页审阅与导出

在目标仓库启动本地网页服务：

```bash
cd /path/to/your-project
release-notes-studio web --repo .
```

打开命令行显示的本地地址，在页面选择起止标签并生成草稿。页面支持按关键词和分类筛选提交、勾选是否纳入发布说明、编辑每条提交的标题和补充说明、逐条调整分类、编辑发布标题与补充说明、预览结果并下载 Markdown。展开自定义规则区域可输入有序 JSON 规则和分类列表。

## 冒烟验证

```bash
release-notes-studio smoke --repo .
```

该命令会在临时目录创建示例 Git 仓库，生成发布说明并检查预期变更，完成后清理临时文件。
