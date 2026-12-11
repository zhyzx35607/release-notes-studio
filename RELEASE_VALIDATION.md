# Release 草稿验证记录

验证日期为 2026-12-11。以下检查在本地完成，Release 导出使用一次性真实 Git 仓库。

## 自动化测试

- 执行 `python3 -m compileall -q release_notes_studio tests && python3 -m unittest discover -s tests -v`，23 项测试通过，耗时 158.167 秒，退出码为 0。
- 执行 `python3 -m unittest tests.test_release_draft_smoke tests.test_release_draft_web_smoke tests.test_github_release_publish_smoke -v`，5 项相关测试通过，耗时 28.466 秒，退出码为 0。

## 临时仓库 Release 导出

在临时仓库中创建 `v1.0.0` 和 `v1.1.0` 两个标签，并在两者之间提交一项新增功能和一项修复。实际使用的 CLI 命令如下。

```bash
repo_dir=$(mktemp -d /tmp/release-cli-validation.XXXXXX)
mkdir -p "$repo_dir/demo-release"
cd "$repo_dir/demo-release"
git init -q
git config user.name 'Release 验证者'
git config user.email 'release-validation@example.invalid'
printf '演示项目初始版本\n' > README.md
git add README.md
git commit -qm 'chore: 建立初始版本'
git tag v1.0.0
printf '演示项目初始版本\n支持安装脚本\n' > README.md
git commit -qam 'feat: 新增安装脚本'
printf '演示项目初始版本\n支持安装脚本\n修复升级提示\n' > README.md
git commit -qam 'fix: 修复升级提示'
git tag v1.1.0
output_path="$repo_dir/RELEASE-v1.1.0.md"
PYTHONPATH=/data/factory-workspaces/auto-20261210-release-notes-release-draft \
  python3 -m release_notes_studio release v1.0.0 v1.1.0 --repo "$PWD" \
  --project 'Demo Release' --date 2026-12-11 \
  --installation '升级前请备份数据。部署后运行 smoke 检查。' \
  --download-url 'https://downloads.example.invalid/demo/v1.1.0.tar.gz' \
  --docs-url 'https://docs.example.invalid/demo/upgrade/v1.1.0' \
  --thanks '感谢发布验证参与者。' --output "$output_path"
```

命令退出码为 0，导出的 Markdown 经断言核对包含版本标题、发布日期、安装与升级提示、新增及修复正文、下载地址和文档地址。命令输出 `PASS: release title/date/upgrade/body/download/docs validated`。临时 Release 文件位于 `/tmp/release-cli-validation.VxmAJR/RELEASE-v1.1.0.md`，未加入仓库。

## GitHub API 草稿发布烟测

2026-12-11 检查时，支持的 GitHub 凭据环境变量均未设置，`gh auth status --hostname github.com` 显示未登录，且未指定受控测试仓库。因此未调用 `scripts/github_release_api_smoke.py`，也未创建远程 Release 或标签。待执行环境通过 `gh auth login` 或安全凭据注入获得目标仓库的内容写入权限，并提供一次性测试仓库 `owner/repo` 后再运行。

烟测回读校验现已覆盖 API Release URL 中的目标仓库与 Release ID、标签、标题、正文和草稿状态。实际 API 创建、读取及清理结果尚未验证。

## 脱敏与密钥扫描

- 执行 `gitleaks detect --redact --no-banner --report-format json --report-path /tmp/release-notes-gitleaks-report-round2.json`，扫描 22 个提交，报告 findings 为 0，退出码为 0。
- 执行 `gitleaks detect --no-git --source . --redact`，工作树扫描结果为 `no leaks found`。
- 对临时导出的 Release Markdown 执行 Gitleaks 和 GitHub、云密钥及私钥格式扫描，均无命中。验证内容使用 `.invalid` 邮箱和 URL，不包含真实凭据或个人数据。
