# 标准 Git 撤销关系示例

此示例在本机创建合成 Git 仓库，并通过正式的 `release-notes-studio generate` 命令导出 Markdown。创建和生成过程只使用这个临时仓库，不会修改当前仓库。

示例包含三个结果。

- `v1.0.0..v1.1.0` 中的 `fix: 修复导出空目录提示` 是普通变更，会留在常规分类中。
- 同一范围中的 `feat: 新增批量导出` 已被标准 `git revert` 撤销。原始提交和撤销提交会从常规分类移到 `## 已撤销变更`，该段落列出两条提交的主题、正文或撤销原因，以及各自的来源链接。
- `v1.2.0..v1.3.0` 中只有 `feat: 新增配置模板导入` 的撤销提交，原始提交在范围起点之前。撤销提交按原有方式保留，并新增 `## 撤销提交待人工审阅`，其中列出撤销目标的完整哈希和撤销提交来源链接。

在项目根目录运行以下命令：

```bash
演示目录="$(mktemp -d "${TMPDIR:-/tmp}/撤销关系示例-XXXXXX")"
演示仓库="$演示目录/repository"
python examples/reverted_changes/create_repo.py "$演示仓库"
release-notes-studio generate v1.0.0 v1.1.0 --repo "$演示仓库" \
  --output "$演示目录/范围内.md"
release-notes-studio generate v1.2.0 v1.3.0 --repo "$演示仓库" \
  --output "$演示目录/范围外.md"
```

也可以把范围和路径替换为自己的值，命令格式如下：

```bash
release-notes-studio generate START_REF TARGET_REF --repo PATH --output release-notes.md
```

示例脚本为本地合成仓库设置展示用的 `origin`，因此输出中的提交短哈希会带来源链接。生成 Markdown 不会连接或验证远程地址。没有可识别 `origin` 时，命令仍可生成 Markdown，只显示普通短哈希。

示例的普通提交主题、文件名和文件内容均为中文。标准 `git revert` 使用的 `Revert` 主题前缀和 `This reverts commit <完整哈希>.` 正文是 Git 撤销关联所需的元数据，保留其标准格式。关系只按完整哈希识别，不按标题推断。范围外、连续撤销、合并提交或其他无法确认的关系会保留原有渲染并要求人工审阅；确认撤销关系不代表相关改动后来没有被重新引入。
