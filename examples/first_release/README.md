# 本地首次体验

安装项目后，从任意目录复制运行下面的命令。它会按[示例历史](history.json)创建独立的临时 Git 仓库，通过正式 CLI 预览 `v1.0.0..v1.1.0` 并生成 `发布说明-v1.1.0.md`；不会修改你当前所在的仓库。

```bash
release-notes-studio demo
```

如果是在源码目录且已安装本项目，也可以运行 `python scripts/demo_release_notes.py`。

演示结束后会保留示例仓库和 Markdown，并打印实际路径。将下面的 `demo_dir` 替换为终端显示的“演示目录”值，即可查看提交历史、标签范围和生成结果：

```bash
demo_dir='/tmp/release-notes-demo-实际后缀'
demo_repo="$demo_dir/repository"
git -C "$demo_repo" log --graph --decorate --oneline --all
git -C "$demo_repo" log --reverse --format=%s v1.0.0..v1.1.0
cat "$demo_dir/发布说明-v1.1.0.md"
```

还可以在该示例仓库中单独运行范围检查和生成命令：

```bash
release-notes-studio compare v1.0.0 v1.1.0 --repo "$demo_repo"
release-notes-studio generate v1.0.0 v1.1.0 --repo "$demo_repo" \
  --output "$demo_dir/再次生成.md"
```

| 提交位置 | 提交主题 | 导出结果 |
| --- | --- | --- |
| `v1.0.0` | 初始化示例仓库 | 范围外 |
| 标签之间 | `feat: 新增提交筛选` | 新增功能 |
| 标签之间 | `fix: 支持含空格的路径` | 修复 |
| `v1.1.0` | `docs: 完善使用说明` | 维护 |
| `v1.1.0` 之后 | `feat: 后续版本内容` | 范围外 |

修复条目会保留变更文件路径 `docs/发布说明 草稿.md`，可用它核对中文字符和空格。

真实发布工作如果需要中断后恢复，请额外保存 `release --draft-output` 生成的 JSON 草稿；稍后可用 `release-edit` 和 `release-export` 继续处理，详见主 README 的“生成完整 Release 草稿”和“保存、编辑、检查和导出”。本地演示本身只生成 Markdown，不会创建发布草稿。
