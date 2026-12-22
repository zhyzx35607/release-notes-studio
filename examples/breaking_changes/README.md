# 破坏性变更发布说明

此示例在本机创建仅包含合成内容的 Git 仓库，然后用正式 `generate` 命令展示破坏性变更的识别、终端预览和 Markdown 导出。它不会访问网络，也不会修改当前项目仓库。

在项目根目录运行：

```bash
演示目录="$(mktemp -d "${TMPDIR:-/tmp}/breaking-changes-XXXXXX")"
演示仓库="$演示目录/repository"
python examples/breaking_changes/create_repo.py "$演示仓库"

release-notes-studio generate v1.0 v1.1 --repo "$演示仓库"

release-notes-studio generate v1.0 v1.1 \
  --repo "$演示仓库" \
  --output "$演示目录/发布说明.md"
```

合成仓库包含两种破坏性变更标记：提交主题 `feat(api)!:` 中的 `!`，以及提交正文行首的 `BREAKING CHANGE:`。两条提交都会出现在发布说明顶部的“升级注意事项”中；若提交正文还包含迁移说明，工具会原样整理供维护者审阅，不会验证迁移步骤是否完整或正确。

普通变更条目会显示提交短哈希。仓库配置了展示用的 GitHub `origin`，因此短哈希会链接到提交来源；来源地址使用虚构的 `example` 仓库，只用于演示链接格式，生成过程不会连接或验证它。没有可识别的 GitHub `origin` 时仍会生成说明，但条目只显示普通短哈希。

主题标记的提交没有正文时，升级注意事项会显示主题作为原始提示；正文标记的提交会显示其原始正文。实际短哈希取决于本机生成的 Git 提交，因此这里不固定哈希值或完整导出内容。
