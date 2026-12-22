# 首次生成发布说明

安装后，在产品仓库根目录运行以下命令。命令按示例历史创建临时 Git 仓库，通过正式 CLI 先预览 `v1.0.0..v1.1.0` 的提交，再用 `generate` 导出并展示 `发布说明-v1.1.0.md`。临时仓库和 Markdown 会保留，命令会打印两者的路径。[示例历史](history.json)

```bash
python scripts/demo_release_notes.py
```

已安装正式入口时，也可以从任意目录运行 `release-notes-studio demo`。

将 `demo_dir` 设为命令打印的演示目录，即可查看完整提交历史、标签范围和生成的 Markdown。

```bash
demo_dir='/tmp/release-notes-demo-…'
demo_repo="$demo_dir/repository"
git -C "$demo_repo" log --graph --decorate --oneline --all
git -C "$demo_repo" log --reverse --format=%s v1.0.0..v1.1.0
cat "$demo_dir/发布说明-v1.1.0.md"
```

| 提交位置 | 提交主题 | 导出结果 |
| --- | --- | --- |
| `v1.0.0` | 初始化示例仓库 | 范围外 |
| 标签之间 | `feat: 新增提交筛选` | 新增功能 |
| 标签之间 | `fix: 支持含空格的路径` | 修复 |
| `v1.1.0` | `docs: 完善使用说明` | 维护 |
| `v1.1.0` 之后 | `feat: 后续版本内容` | 范围外 |

修复条目会保留变更文件路径 `docs/发布说明 草稿.md`，可用它核对中文字符和空格。
