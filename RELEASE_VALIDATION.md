# Release 草稿验证记录

## 2026-12-21 第三轮：离线 HTML 导出 CI 与断网复核

- 本轮可确认的失败复现基线提交为 `a04076117248707d1a79389bc36130bda5f437b7`（即本轮开工 HEAD）；它是本地烟测失败所处的提交，不冒充 GitHub Actions 的失败运行 SHA。该提交新增的离线 HTML 烟测尚未加入 `.github/workflows/ci.yml`，因此当时不能称为该工作流中的失败步骤。历史 Actions 运行链接、运行 SHA 和远端首个异常仍无法由现有凭据核实，沿用本文件 Round 2 的查询限制记录。
- 本地失败复现命令：`python scripts/smoke_offline_release_html.py`。在失败运行的 Playwright 环境中，正式网页 API 已成功上传两张图片并返回 ZIP，ZIP 已解压和移动；第一个有效异常发生在 `playwright.chromium.launch()`：Playwright 要求 `/.cache/ms-playwright/chromium-1259/chrome-linux64/chrome`，该可执行文件不存在。原始日志保存在 `evidence/round-3-offline-html/baseline-failure.log`。证据将根因定位为 Playwright 安装与运行时使用的浏览器目录不一致；现有记录不足以再归因具体的 `HOME` 设置。问题不在 ZIP 生成、HTML 导出或相对图片路径。
- 原失败运行的 `exit-code.txt` 后续成功写入 `1`，所以该日志没有发生“退出码证据保存失败”，不能把后者当成原始首错。本轮脚本现在在主日志中标记“首个有效异常”，并单独标记后续 `exit-code.txt` 写入异常；新增回归测试同时注入验收异常和退出码保存异常，确认两者均报告且前者不被覆盖。
- 修复差异：`.github/workflows/ci.yml` 固定 `PLAYWRIGHT_BROWSERS_PATH` 到仓库 `.tmp/playwright-browsers`，安装与执行共享该路径；同一工作流的 Chromium 安装之后新增 `python scripts/smoke_offline_release_html.py`。浏览器烟测在打开 `file://` 之前执行 `context.set_offline(True)`，记录并断言断网期间 HTTP(S) 请求数为 0。README 的 CI 本地复现环境和命令清单同步更新。既有 `tests/test_illustrated_bundle_smoke.py` 只校验 API/ZIP 内容，不启动浏览器、不迁移后渲染页面，也不模拟断网；新 smoke 补上这条用户“收到文件即可阅读”的端到端边界。
- 正式入口复核产物、实际导出的 `preview.html` 与 ZIP、Playwright 实际截图、断网日志、元数据和退出码保存在 `evidence/round-3-offline-html/`。该目录只用于展示本地候选代码的真实页面结果，不代表历史 Actions 日志。
- 本轮按更新后的 `.github/workflows/ci.yml` `run` 步骤顺序本地复验，记录命令序列与逐条结果于 `evidence/round-3-offline-html/ci-local-replay/`；提交前另做脱敏/密钥扫描和 diff 检查。只有命令结果全部为 0 才记录全绿。

## 2026-12-21 第四轮：修复浏览器路径失配并完成真实离线验收

- 基线失败提交仍为 `a04076117248707d1a79389bc36130bda5f437b7`；复现命令为 `python scripts/smoke_offline_release_html.py`。正式网页入口已经完成图片上传、ZIP 导出、解压和目录移动，首个有效异常是 Playwright 启动浏览器时引用了不存在的默认可执行文件，后续产物保存失败不能替代这个首错。
- 修复集中在 `scripts/smoke_offline_release_html.py`：显式校验 `PLAYWRIGHT_CHROMIUM_EXECUTABLE`，优先使用有效的 Playwright 默认路径，否则从 `PLAYWRIGHT_BROWSERS_PATH` 及默认缓存根目录发现可执行的 Chromium；找不到时明确失败。原有断网、中文内容、章节、图片尺寸、页面错误、控制台错误、失败请求和 HTTP(S) 请求断言全部保留。
- 回归测试覆盖显式路径优先、缓存发现、缺失浏览器报错以及显式无效路径不回退。真实 smoke 通过正式网页 API 上传图片并导出 ZIP，停止服务后移动发布包，再以断网的 `file://` 页面核对中文标题、章节、图片说明、图片尺寸和零 HTTP(S) 请求；截图、ZIP、HTML、JSON 元数据、运行日志与退出码保存在 `evidence/round-4-offline-html/` 下的运行目录中。
- 本轮验证结果只描述当前候选提交的本地复现，不冒充历史 GitHub Actions 运行结果。最终提交仍需使用完整提交 SHA 查询 `gh run list`，若无权限取得运行记录则如实保留该限制。

## 2026-12-20 第二轮：网页预览与下载失败步骤追溯

- 核对对象为候选提交 `dc3d1ec7eaa58ed4174ee4e13b6d286aaa959894`（`feat(standalone_products): [CI全绿修复与深度重规划] 修通真实 Git 到网页预览和下载的失败步骤`）。完整文件清单是 `README.md`（修改）和 `scripts/smoke_release_web_download_recovery.py`（新增）；该提交没有修改 `.github/workflows/ci.yml`，也没有把烟测接入 CI。README 只记录手动安装/运行方式；脚本创建临时真实 Git 标签范围，经正式网页入口生成预览并下载校验。可核验的不一致原因仅限于：提交标题称“修通失败步骤”，实际交付没有改变 CI 执行路径，也没有附目标运行记录或失败日志，因此工作记录的修复结论超出提交内容所能证明的范围；不能推断作者动机或历史故障根因。
- 当时工作流只在推送 `main` 或向 `main` 发起 PR 时触发，且没有调用该新烟测。目标失败运行 URL：未能取得（不是确认不存在）；目标 CI 关联提交的完整 SHA：未能取得，`dc3d1ec7eaa58ed4174ee4e13b6d286aaa959894` 仅是候选提交 SHA，不冒充 CI 运行 SHA；失败步骤、该运行实际执行的原始命令和首个有效异常：均未能取得。不能从 YAML 推断这些历史事实，历史 CI 根因仍阻塞，待提供可访问 Actions 运行链接或日志后核对。
- 查询阻塞可复现：`gh auth status` 报告未登录；`gh run list --repo zhyzx35607/release-notes-studio --commit dc3d1ec7eaa58ed4174ee4e13b6d286aaa959894 --limit 20` 因未配置 GitHub CLI 凭据无法查询；匿名 Actions REST 查询返回 HTTP 403，响应为 API rate limit exceeded。公开提交页可读不等于能访问 Actions 运行日志。
- 本轮在后续工作树中把烟测接入 CI，并在原 Release smoke 之前新增 `if: always()` 原始附件上传步骤。工作流的既有 Python 安装、语法检查、164 项测试和既有 smoke 命令都保留，未删改或放宽；新增的浏览器命令为 `python scripts/smoke_release_web_download_recovery.py`。这只能证明本轮实现通过本地复验，不补成历史失败运行证据。
- 本地复验环境为 Python 3.12.3。首次在系统 Python 执行原样 `python -m pip install .` 被 PEP 668 拒绝（`externally-managed-environment`）；随后改在仓库 `.tmp/ci-local-venv` 虚拟环境中，按 `.github/workflows/ci.yml` 的 `run` 步骤原顺序完整重跑，命令清单见 `evidence/round-2-release-web-download/ci-local-replay/workflow-command-sequence.txt`，完整输出见 `evidence/round-2-release-web-download/ci-local-replay/workflow-commands-venv.log`。164 项单测通过，CI 中其余 Python/CLI/smoke 命令以及 Playwright/Chromium 安装和新增浏览器烟测均退出码为 0；复验结束标记为 `2026-12-20T18:01:28Z`。首个系统 Python 安装错误原始输出保存在 `workflow-commands-host-python.log`，它不是目标历史 CI 异常。
- 真实网页验收原始附件已复制到 `evidence/round-2-release-web-download/real-git-web-preview-download/`：包含临时仓库 bundle、完整 4 提交历史、页面截图、预览 Markdown、浏览器实际下载并重新读取的 Markdown、服务日志、运行日志、退出码和 JSON 元数据。`v1.0..v1.1` 只包含 `fc14e2cf1a17ed9f8dd03ad3f6a6fc1bf019f6b8` 与 `2d3891dc3b2ca396180da1fcf2084ad969342d49`，排除之后的范围外文档提交；中文内容断言通过，预览和下载 SHA-256 均为 `0cfa71e12d784aa115dcb3a74edf3ea1eecce5c6efc4c6f37cb8d9f7bbdeb74e`。烟测元数据记录了源提交及当时工作树非干净状态，未伪装成干净 checkout。

## 2026-12-20 第三轮：恢复 CI 原始范围并复验

- 按本轮评审恢复 `.github/workflows/ci.yml` 到本轮开始前的父提交版本；保留既有语法检查、完整单测、Chromium 准备和所有既有 smoke 要求，不把新增网页下载烟测或附件上传接入 CI。没有收到修改只读范围的授权。
- 历史失败运行 URL、运行关联 SHA、失败步骤、实际命令和首个异常仍未取得；Round 2 中记录的 `gh` 未认证及匿名 Actions API 403 阻塞仍有效。任何新的本地全绿只说明当前候选提交通过，不用于推断或宣称已定位、修复历史异常。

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
