# 撤销后重新恢复示例

这个本地合成仓库演示一项改动先被撤销、再通过撤销该撤销提交重新应用的过程。需要已安装项目 CLI、Python 和 Git；命令只在系统临时目录创建仓库，不访问网络，也不修改当前仓库。

在项目根目录运行：

```bash
demo_dir="$(mktemp -d "${TMPDIR:-/tmp}/撤销恢复示例-XXXXXX")"
demo_repo="$demo_dir/repository"
mkdir -p "$demo_repo"
git -C "$demo_repo" init -q
git -C "$demo_repo" config user.name "撤销恢复示例"
git -C "$demo_repo" config user.email "revert-reapply@example.invalid"

printf '基础说明。\n' > "$demo_repo/说明.md"
git -C "$demo_repo" add 说明.md
git -C "$demo_repo" commit -q -m "chore: 初始化示例仓库"
git -C "$demo_repo" tag v1.0.0

printf '批量导出功能。\n' > "$demo_repo/批量导出.md"
git -C "$demo_repo" add 批量导出.md
git -C "$demo_repo" commit -q -m "feat: 新增批量导出"
feature_commit="$(git -C "$demo_repo" rev-parse HEAD)"
git -C "$demo_repo" tag v1.1.0

git -C "$demo_repo" revert --no-edit "$feature_commit"
revert_commit="$(git -C "$demo_repo" rev-parse HEAD)"
git -C "$demo_repo" tag v1.2.0

git -C "$demo_repo" revert --no-edit "$revert_commit"
git -C "$demo_repo" tag v1.3.0

git -C "$demo_repo" log --reverse --format='%h %s' v1.0.0..v1.3.0
release-notes-studio generate v1.0.0 v1.3.0 --repo "$demo_repo" \
  --title "示例项目 v1.3.0 发布说明" --output "$demo_dir/发布说明-v1.3.0.md"
printf '演示仓库：%s\n发布说明：%s\n' "$demo_repo" "$demo_dir/发布说明-v1.3.0.md"
```

提交顺序是 `feat: 新增批量导出`、Git 生成的撤销提交、再撤销该撤销提交。第一条 `git revert` 明确撤销原始改动；第二条以第一条撤销提交的完整哈希为目标，重新应用原始改动。`v1.0.0..v1.3.0` 包含这三条提交，可用来核对撤销与恢复关系。输出文件保留在终端显示的临时目录中。

这里的“恢复”仅指这条标准 Git 撤销链所表达的重新应用关系，不证明最终文件内容与原始提交完全一致；相似标题、手工重做或缺少完整哈希都不能单独证明该关系。
