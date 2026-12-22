# 同一范围导出多种格式

此示例创建仅含合成内容的本地 Git 仓库：`v1.0` 是基线，`v1.0..v1.1` 包含“新增批量导出”和“校验导出目标路径”两个提交。仓库配置了展示用的 GitHub `origin`，让两种输出都能显示指向同一来源提交的链接；它是虚构地址，生成过程不访问网络。

在项目根目录运行：

```bash
演示目录="$(mktemp -d "${TMPDIR:?请先设置 TMPDIR}/多格式发布说明-XXXXXX")"
演示仓库="$演示目录/repository"
python examples/multi_format_release/create_repo.py "$演示仓库"
release-notes-studio multi-format v1.0 v1.1 \
  --repo "$演示仓库" \
  --markdown-output "$演示目录/发布说明.md"
```

一次 `multi-format` 调用读取同一个 `v1.0..v1.1` 提交范围，将终端摘要打印到标准输出，并将 Markdown 写入 `发布说明.md`。两份结果中的提交应一致，来源链接也应指向相同的 Git 提交；输出文件保存在命令打印的演示目录中。
