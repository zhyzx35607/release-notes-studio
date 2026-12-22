# 标准 Git 撤销关系示例

此示例在本机创建合成 Git 仓库，并通过已安装的正式 `release-notes-studio generate` 命令导出 Markdown。`v1.0.0..v1.1.0` 包含原始提交及其标准撤销提交；`v1.2.0..v1.3.0` 只包含撤销提交，原始目标位于范围起点之前。创建和生成过程不会访问网络，也不会修改当前仓库。

在项目根目录运行以下命令：

```bash
演示目录="$(mktemp -d "${TMPDIR:-/tmp}/撤销关系示例-XXXXXX")"
演示仓库="$演示目录/repository"
python examples/reverted_changes/create_repo.py "$演示仓库"
release-notes-studio generate v1.0.0 v1.1.0 --repo "$演示仓库" \
  --title "示例项目 v1.1.0 发布说明" --output "$演示目录/范围内.md"
release-notes-studio generate v1.2.0 v1.3.0 --repo "$演示仓库" \
  --title "示例项目 v1.3.0 发布说明" --output "$演示目录/范围外.md"
```

命令输出会显示两份 Markdown 的实际路径。范围内文件保留 `feat: 新增批量导出` 和对应的标准撤销提交，二者各自带有来源提交链接。范围外文件只包含 `feat: 新增配置模板导入` 的撤销提交，并新增“撤销提交待人工审阅”段落，其中撤销提交带来源链接、目标以完整哈希标识；不会猜测目标标题，也不会断言最终代码状态。

演示脚本为本地合成仓库设置展示用的 GitHub `origin`，因此生成的短哈希会链接到 `https://github.com/example/reverted-changes-demo` 下对应提交。该地址仅演示链接格式，并非真实仓库；生成 Markdown 不会连接或验证它。没有可识别 `origin` 时，CLI 仍可生成 Markdown，只显示普通短哈希。

示例的普通提交主题、文件名和文件内容均为中文；标准 `git revert` 使用的 `Revert` 主题前缀和 `This reverts commit <完整哈希>.` 正文是 Git 撤销关联所需的元数据，保留其标准格式。关系只按完整哈希识别，不按标题推断。短哈希、缺少或歧义目标以及连续撤销都需要人工核对；确认撤销关系不代表相关改动后来没有被重新引入。
