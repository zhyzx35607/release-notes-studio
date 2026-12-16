# Release 草稿验证记录

## 2026-12-16 开工前双单放行登记（Round 2/3）

- 任务单：当前会话的任务指令为 mission「从同一版本草稿导出完整版与用户精简版」（Round 2/3），明确要求完成真实临时 Git 仓库与页面验收、运行工作流命令、执行脱敏检查、以简体中文提交，并推送指定分支。该指令授权本轮仓库内实现、验证、提交及指定分支推送。
- 评审单：当前会话附带的 Reviewer feedback 要求补充开工前双单记录和日志矛盾说明；用真实页面完成草稿创建、用户条目选择、保存重开、双 Markdown 预览与导出；核验来源关联、完整版内容、破坏性变更及迁移说明保护；提交截图、独立记录及实际烟测结果。
- 双单核验：上述任务单和评审单是本轮可核验的两项任务输入，均在本次工作开始前提供。仓库及当前工作区未发现独立外部审批表、审批编号、签名或审批人信息；本记录不将任务指令冒充组织级签批，也不补造审批人。若“双单”特指会话外的两张正式审批单，则其凭据未提供，不能声称已取得该类审批。
- 开工基线：分支 `ai/auto-20261222-release-notes-audience-editions`，HEAD `4dc9729`（`feat(standalone_products): 从同一版本草稿导出完整版与用户精简版`）；开工检查时工作树干净，`origin/ai/auto-20261222-release-notes-audience-editions` 与 HEAD 一致。
- 范围与边界：本轮只在一次性本地 Git 仓库验证页面生命周期，不调用 GitHub Release API、不创建远端标签；提交截图、验收记录、必要的验证脚本和本日志后，仅按任务指令推送上述分支。

## 2026-12-15 第三轮：真实 Git 草稿生命周期回归

- 修复 `tests/test_release_draft_web_smoke.py` 中与当前标题「⚠️ 破坏性变更与迁移步骤」不一致的旧断言；同一真实 Git 临时仓库烟测现覆盖提交正文、标题和参考链接编辑，POST 保存、GET 重开、双受众导出、取消一个破坏性变更标记，以及取消全部标记后的无破坏性变更场景。
- 按 `.github/workflows/ci.yml` 原顺序执行 `python -m pip install .`、`python -m compileall -q release_notes_studio tests`、`python -m unittest discover -s tests -v`、`release-notes overview --help`、`release-notes-studio smoke --repo .` 和 `python scripts/smoke_release_draft_edit.py`；完整测试套件 78 项通过，所有命令退出码均为 0。
- 真实 `release-export` CLI 对保存后重开的用户版和开发者版草稿分别导出，并与 Web 预览逐字节一致；既有分支比较、预发布标签和参考链接断言继续通过。
- 执行 `gitleaks detect --redact --no-banner --report-format json --report-path /tmp/release-notes-gitleaks-round3.json`（22 个提交）及 `gitleaks detect --no-git --source . --redact`，均无密钥发现。

## 2026-12-13 第二轮：增量刷新浏览器烟测

- 将浏览器烟测中的人工编辑标题设为「人工润色：凭据异常场景的安全兜底」，并断言刷新后页面字段仍保留该标题、Markdown 包含人工标题且不再包含原始提交标题。
- 在临时虚拟环境中执行 `.github/workflows/ci.yml` 全部命令：`python -m pip install .`、`python -m compileall -q release_notes_studio tests`、`python -m unittest discover -s tests -v`、`release-notes overview --help`、`release-notes-studio smoke --repo .`，全部退出码为 0；完整测试套件 45 项通过。
- 使用系统 Playwright 与 Chromium 执行 `PYTHONPATH="$PWD" python3 examples/draft_refresh/smoke.py`，退出码为 0。脚本在 `/data/factory-tmp/auto-20261215-release-draft-incremental-refresh/draft-refresh-smoke-wmp2k45s` 创建临时真实 Git 仓库；两次刷新后人工标题、分类、隐藏状态和合并选项均保持，Markdown 隐藏条目仍未公开、重复标题仍合并、只含已勾选的新提交，且下载内容与预览一致。浏览器控制台、页面异常和 HTTP 5xx 均为零。
- 执行 `gitleaks detect --redact --no-banner --report-format json --report-path /tmp/release-notes-gitleaks-incremental-refresh-round2-final.json` 检查提交历史，以及 `gitleaks detect --no-git --source . --redact` 检查工作树，均无密钥发现。

## 2026-12-12 第二轮：参考链接生命周期 Web 烟测

- 扩展 `tests/test_release_draft_web_smoke.py`，启动真实 `release_notes_studio web` 服务并经 HTTP 入口创建草稿、逐步添加多个参考链接、编辑 issue 标题和地址、删除临时链接；分别检查草稿 Markdown 和预览中的可点击标题/地址，并断言旧地址及已删除链接不再出现。
- 执行 `.github/workflows/ci.yml` 中全部命令：`python -m pip install .`、`python -m compileall -q release_notes_studio tests`、`python -m unittest discover -s tests -v`、`release-notes overview --help`、`release-notes-studio smoke --repo .`，均退出码为 0；完整测试套件 39 项通过。
- 执行 `gitleaks detect --redact --no-banner --report-format json` 检查提交历史，以及 `gitleaks detect --no-git --source . --redact` 检查工作树，均无密钥发现。

验证日期为 2026-12-11。以下检查在本地完成，Release 导出使用一次性真实 Git 仓库。

## 自动化测试

- 执行 `python3 -m compileall -q release_notes_studio tests && python3 -m unittest discover -s tests -v`，26 项测试通过，耗时 237.6 秒，退出码为 0。
- 执行 `python3 -m unittest tests.test_github_release_publish_smoke -v`，6 项 GitHub Release 烟测相关测试通过，退出码为 0；其中覆盖创建响应中断后的安全恢复清理和回读不匹配时保留远端对象。
- 执行 `python3 -m release_notes_studio smoke --repo .`，项目自带冒烟验证通过，退出码为 0；临时 Git 仓库已清理。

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

2026-12-11 本轮检查时，`RELEASE_NOTES_GITHUB_TOKEN`、`GH_TOKEN`、`GITHUB_TOKEN` 和 `GITHUB_ACCESS_TOKEN` 均未设置，`gh auth status --hostname github.com` 显示未登录，也未提供明确获准用于创建和删除临时对象的测试仓库。因此没有调用 `scripts/github_release_api_smoke.py`，没有创建远端 Release 或标签，也没有远端清理操作可供确认。待通过安全凭据配置获得目标仓库写权限，并明确指定受控测试仓库 `owner/repo` 后再执行真实 API 烟测；凭据值不应写入项目或聊天记录。

烟测脚本已预检随机标签是否已存在；创建请求响应中断时，会按标签找回可能已创建的 Release，只有仓库、标签、标题、正文和草稿状态均与本次请求一致才会删除。清理标签前会确认 Release 已不存在，并核对标签指向本地 HEAD。相关恢复和不匹配保护由本地测试覆盖；实际 API 创建、读取及远端清理结果尚未验证。

## 脱敏与密钥扫描

- 执行 `gitleaks detect --redact --no-banner --report-format json --report-path /tmp/release-notes-gitleaks-report-round3.json`，扫描提交历史，报告 findings 为 0，退出码为 0。
- 执行 `gitleaks detect --no-git --source . --redact`，工作树扫描结果为 `no leaks found`。
- 真实 GitHub API 烟测未运行，因此没有生成包含仓库、标签、标题、标记或 Release ID 的原始结果文件。
- 对临时导出的 Release Markdown 执行 Gitleaks 和 GitHub、云密钥及私钥格式扫描，均无命中。验证内容使用 `.invalid` 邮箱和 URL，不包含真实凭据或个人数据。
