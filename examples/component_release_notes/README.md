# 按顶层目录分组件生成发布说明

此示例在本机创建仅包含合成内容的 Git 仓库，然后使用正式 `generate` 命令按顶层目录分组导出发布说明。`client/` 和 `server/` 是两个示例组件；更新根目录 `README.md` 的提交归入“仓库根目录”，同时修改 `client/` 与 `server/` 的提交会分别出现在两个组件组中。示例创建及导出不会访问网络，也不会修改当前项目仓库。

在项目根目录运行：

```bash
演示目录="$(mktemp -d "${TMPDIR:?请先设置 TMPDIR}/component-release-notes-XXXXXX")"
演示仓库="$演示目录/repository"
python examples/component_release_notes/create_repo.py "$演示仓库"
release-notes-studio generate v1.0 v1.1 \
  --repo "$演示仓库" \
  --group-by-component \
  --output "$演示目录/发布说明.md"
```

预期分组包括 `client`、`server` 和“仓库根目录”。“修复共享请求协议”会同时出现在 `client` 与 `server` 组；它仍是一条完整提交，不会拆成两条。工具以每个变更文件路径的首段识别组件，因此实际项目应将顶层目录视作分组边界。若提交没有可用的文件信息，则归入“未归类组件”。

示例仓库配置了展示用的 GitHub `origin`，生成条目中的短哈希会链接到对应提交的完整来源地址。远程地址是虚构的 `example` 地址，链接只用于演示格式，生成过程不会连接或验证远程；没有可识别的 GitHub `origin` 时，条目仍会显示普通短哈希并正常导出。
