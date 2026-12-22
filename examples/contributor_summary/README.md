# 按作者汇总版本贡献

此示例创建仅含合成内容的本地 Git 仓库。`v1.0.0` 的基线提交不在范围内，`v1.1.0` 的目标提交在范围内；目标版本之后的提交也不计入摘要。范围内共有 4 条提交：王明 2 条、陈青 1 条、李白 1 条。示例使用虚构作者和 `example.invalid` 邮箱，不包含个人或项目数据。

在项目根目录运行：

```bash
示例目录="$(mktemp -d "${TMPDIR:-/tmp}/贡献者摘要示例-XXXXXX")"
仓库="$示例目录/repository"
python examples/contributor_summary/create_repo.py "$仓库"
release-notes-studio contributor-summary v1.0.0 v1.1.0 \
  --repo "$仓库" \
  --markdown-output "$示例目录/贡献者摘要.md"
cat "$示例目录/贡献者摘要.md"
```

终端摘要和 Markdown 都对应 `v1.0.0..v1.1.0`，按作者显示提交数，并保留提交哈希供审阅。终端摘要的预期计数为：

```text
提交总数：4；贡献者：3

王明（2 次提交）
李白（1 次提交）
陈青（1 次提交）
```

可用 Git 原始范围核对每位作者、提交主题及完整哈希；下面的命令会按旧到新列出 4 条范围内提交：

```bash
git -C "$仓库" log --reverse --format='%H %an %s' v1.0.0..v1.1.0
```

该命令的预期明细如下；完整哈希可直接用于 `git show <哈希>`：

```text
d038b35b0c359ac1529d62a8bd9090afd68c484e 王明 新增用户导出功能
3ccb98a6ad5f6be99ebc783577a4093a140edc91 陈青 修复导出文件名检查
d839459344906b064ea86472bcad4006e994fdb2 王明 补充导出操作说明
88ff9a334a60dc292c0b7441cc5227d6962c1f44 李白 优化下载提示信息
```

示例脚本固定合成提交时间和身份，因此重复创建时提交哈希保持稳定。所有合成提交主题均为简体中文。
