# 按版本和分类筛选更新日志

本示例展示如何从现有 CHANGELOG 中选择一个包含端点的版本范围，并只保留指定分类。版本范围遵循文件当前从上到下的排列顺序；版本名需要与标题对应，开头的 `v` 可省略。`--section` 可以重复指定；不指定分类时保留范围内的全部内容。

```bash
release-notes-studio changelog-filter \
  --file examples/section_filter/CHANGELOG.md \
  --from-version 2.0.0 --to-version v1.5.0 \
  --section Added --section Fixed \
  --output /tmp/filtered-release-notes.md
```

也可以省略 `--output`，直接在终端预览。支持 `Added`、`Changed`、`Fixed`、`Deprecated`、`Removed`、`Security` 及常见中文别名。没有匹配内容时会显示提示，并且不会创建或覆盖导出文件。

`CHANGELOG.md` 是输入，`filtered.md` 是上述命令对应的预期结果。
