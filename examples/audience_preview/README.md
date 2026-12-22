# 读者类型预览示例

本地生成一个仅含合成代码和合成 Git 历史的示例仓库，不访问网络，也不读取当前项目的 Git 历史。仓库包括 `v1.0.0` 基线、一个用户功能提交和一个只应出现在开发者版中的内部重构提交。

```bash
python examples/audience_preview/create_repo.py /tmp/audience-preview-repo
release-notes-studio release v1.0.0 v1.1.0 \
  --repo /tmp/audience-preview-repo --audience user \
  --output /tmp/audience-preview-user.md --preview
release-notes-studio release v1.0.0 v1.1.0 \
  --repo /tmp/audience-preview-repo --audience developer \
  --output /tmp/audience-preview-developer.md --preview
```

`release --audience user|developer` 直接从所选 Git 提交生成精简版 Markdown。该模式不包含完整 Release 摘要、安装说明等元数据，因而不能与 `--body-file`、`--template`、完整草稿元数据选项或 `--draft-output` 混用；省略 `--output` 时 Markdown 输出到终端。
