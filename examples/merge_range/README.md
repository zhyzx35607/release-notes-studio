# 合并历史中的版本范围

此示例展示 `v1.0.0..v1.1.0` 如何覆盖主线提交、功能分支提交和最终合并提交。范围起点的提交被排除，目标标签所指的合并提交被包含。合并提交正文会保留在只读预览中，便于核对来源说明。[历史结构](history.json)

运行冒烟脚本会创建临时合并历史，并在临时虚拟环境中安装当前检出后验证预览与 Markdown 草稿生成。

```bash
python scripts/smoke_release_merge_range.py
```

需要保留脱敏后的实跑日志、预览 JSON、生成的 Markdown 和提交范围核验结果时，可指定产物目录：

```bash
python scripts/smoke_release_merge_range.py --artifact-dir evidence/release-merge-range
```

在包含此类合并历史的 Git 仓库目录中，也可以直接运行预览和草稿生成命令。

```bash
release-notes-studio draft-range v1.0.0 v1.1.0 --repo /path/to/repository --preview
release-notes-studio draft-range v1.0.0 v1.1.0 --repo /path/to/repository --output 发布说明-v1.1.0.md
```

`scripts/smoke_release_merge_range.py` 会在临时目录创建此类历史，在临时虚拟环境中安装当前检出的项目，并用其中生成的 `release-notes-studio` 命令运行预览和草稿生成。脚本检查每条范围内提交只出现一次，也检查起始标签提交和目标标签之后的提交均未进入预览或 Markdown。
