<div align="center">

<img src="images/logo.svg" alt="ChatSift Logo" width="112" height="112">

# ChatSift · 筛知

**把每天和 AI 的对话整理成 Obsidian 笔记，让不同日期、不同工具里的经验按主题汇集到 Wiki。**

[![CI](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml/badge.svg)](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

[English](README.md) · **简体中文**

[官网](https://sift.bjfqdclf.cn) · [下载 macOS 客户端](#macos-客户端推荐) · [安装 CLI](#安装-cli) · [首次配置](#首次配置) · [日常使用](#日常使用) · [更多文档](#更多文档)

</div>

ChatSift 由**一个终端工具**和一个 **macOS 原生客户端**组成，两者共用同一套 `sift` 命令，支持 **Claude Code、Codex、OpenCode、Gemini CLI 和 Antigravity**。比如你上午用 Codex 排查了部署故障，下午用 Claude Code 验证了修复方案，晚上就可以把两边的结论和待办整理到一起。下次再遇到同类问题，可以直接从 Wiki 里的主题页回看处理步骤。

## macOS 客户端（推荐）

**用 macOS 就直接装客户端**，不用先开终端：下载 `.dmg` → 拖进「应用程序」 → 打开后跟着首次启动的「新手指引」点几下，CLI、Agent 接入、大模型和知识库都在弹窗里装好，之后每天点一下「运行全部」即可。

- 下载：[sift.bjfqdclf.cn/dmg](https://sift.bjfqdclf.cn/dmg)（约 2.3 MB，需 macOS 14+）
- 官网与文档：[sift.bjfqdclf.cn](https://sift.bjfqdclf.cn) · [客户端文档](https://sift.bjfqdclf.cn/docs/macos.html)
- ad-hoc 签名，首次打开若被 Gatekeeper 拦下：右键 →「打开」，或 `xattr -dr com.apple.quarantine /Applications/ChatSift.app`

客户端只负责界面与编排：原生窗口 + 菜单栏常驻，业务始终交给本机 `sift` 子进程，所以笔记格式、命令行为和终端完全一致。2.0 新增了 **CLI 管理页**（装 / 更新 / 卸载，并判断是不是最新）、**集成页**（Hook / Skill / MCP 按 agent 可视化安装与移除）、**新手指引**（首启六步，能当场装好），2.0.2 补上了**更新检查**（客户端与 CLI 定期查最新 Release，有新版就弹窗，客户端可一键更新并自动重启），再加上原有的总览、总结、活动、图谱、体检、设置；侧边栏新增「定时任务」页，与终端「设置 → 定时任务」都能按每天设定时间自动总结（当天或前一天），由系统调度器（launchd / cron）触发；2.1.0 新增**搜索**页（⌘9），可只读检索 Wiki 页面与每日笔记（来源页 / 会话 / 待办），支持关键词高亮、范围切换、方向键选中后回车打开 / 点击打开原笔记与在 Finder 中显示，同一能力也提供 `sift search` 命令行入口；「总结」页新增**摄入原文**卡片，只读预览 `raw/` 下待摄入的 Markdown，确认后经任务队列逐篇摄入成 Wiki 页面并展示逐篇结果，默认不并入「运行全部」（可在卡片开启）。

Linux 或者更喜欢终端的话，往下走 CLI 路线，功能完全一样。

## 安装 CLI

准备好 Python 3.12+、[uv](https://docs.astral.sh/uv/) 和至少一个已登录、可正常对话的 AI 命令行工具。在 macOS 或 Linux 终端运行：

```bash
uv tool install git+https://github.com/bjfqdclf/chatsift
sift
```

如果安装后找不到 `sift`，运行 `uv tool update-shell`，重新打开终端再试。

装好之后 `sift` 就是全部功能的入口：↑ ↓ 选择，Enter 确认，`q` 退出。

| 交互界面（`sift`） | Wiki 图谱（`sift wiki serve`） |
| --- | --- |
| [![交互界面](images/tui.png)](images/tui.png) | [![Wiki 图谱](images/graph.png)](images/graph.png) |

## 首次配置

客户端首次打开会自动弹出「新手指引」，六步里能当场装 CLI、接 Agent、填大模型、选知识库，跟着点完就等价于下面三步。纯终端用户按顺序操作即可。

1. **选择「一键配置」**。按提示填写项目地址。直接回车会在 `~/chatsift/chatsift-knowledge/` 建库。已有配置时会显示当前知识库路径。
2. **选择要接入的工具**。通常选「自动检测」即可。想让 AI 工具只读检索 Wiki 与每日笔记（会话 / 日汇总 / 待办），可以同时注册 `chatsift-wiki` MCP。核对计划后确认，ChatSift 会安装总结提示词（skill）和保存总结的钩子（hook），并自动体检。
3. **按需配置「设置 → 大模型接口」**。想用「一键总结」生成 Wiki，填入 OpenAI 兼容接口地址和 API Key，选择模型并确认连接测试成功。只写每日笔记可以跳过这一步。

之后如果更换知识库目录，已注册的 Agent MCP 仍会指向旧库。客户端会在换库后只读检查各 Agent 的 MCP 路径并显示「MCP 仍指向旧库」提示，由你点「立即同步」确认后再调用 `sift mcp install --agent <id>` 重新注册 `chatsift-wiki`（写前备份到同目录 `.codex-backups/`，保留第三方 MCP 条目、不改全局配置；客户端本身不会自动改写任何配置或 `.env`）。终端可用 `sift mcp status --json` 查看同样的只读检查结果。

使用 Codex 时，需在 Codex 的 `/hooks` 中手动信任 ChatSift hook，才能自动保存会话内生成的总结。`sift doctor` 与客户端集成页只把 `hooks.json` 中 sift Stop 条目对应到 `config.toml` 的 `[hooks.state.*]` 记录（`trusted = true` 或 `trusted_hash`）时才判为已信任；只信任其他 hook、sift 记录为 `trusted = false` 或无法确认时都会提示运行 `/hooks`，不会误报就绪。随时可以在「设置 → 体检」检查配置。

## 日常使用

每天结束工作时，运行 `sift` 打开主菜单；装了客户端的话，直接点「运行全部」（⌘↩）即可，下面这些步骤会在客户端里依次排队执行。

### 生成每日笔记和 Wiki（推荐）

1. 选 **「一键总结」**，用空格勾选当天用过的工具，按 Enter 确认，再选择日期。
2. ChatSift 依次调用各工具生成每日笔记，然后合并当天的总结、提取待办，最后按主题生成或更新 Wiki 页面。
3. 选 **「打开 Wiki 图谱」**，在本地网页中点击节点阅读笔记。也可以在 Obsidian 中将 `chatsift-knowledge/` 作为仓库打开。图谱打开时显示「加载中…」，节点超过 200 页时自动改用空间网格降载，布局稳定或达到迭代上限后停止重绘，拖拽、筛选、缩放与调整窗口时再按需唤醒；大图筛选只重新排布当前可见节点，清空筛选后恢复全图。

### 搜索历史记录

在客户端按 `⌘9` 进入「搜索」页，或终端运行：

```bash
sift search "git worktree"              # 全部：Wiki 页面 + 每日笔记
sift search "待办" --scope daily        # 只看每日笔记（来源页 / 会话 / 待办）
sift search "配置" --scope wiki --json  # 只搜编译页，JSON 输出
```

### 摄入 raw/ 原文

把想沉淀的文章、剪藏或笔记放进知识库 `raw/articles/`、`raw/clippings/`、`raw/notes/`、`raw/personal/` 下的 Markdown，然后在客户端「总结」页的「摄入原文」卡片里：

1. 首次进入自动只读预览（也可点「刷新预览」重新扫描），不调模型、不写盘；预览默认全选全部待摄入原文（含超出 50 条未显示的项），可按篇勾选或取消，未变化项不可勾选。提供「全选待摄入」「清空」「仅选新增」；按篇单选最多 300 篇（超限会保持原选择并提示），全选待摄入不受此限制。
2. 有待摄入的原文且已选至少 1 篇时点「摄入 N 篇原文」（N 为已选数；全选时 N 为待摄入总数）；确认面板列出已选 / 未选待摄入 / 未变化数量与隐藏项已选情况。确认后经现有任务队列执行：全选待摄入仍走不带路径的 `sift ingest --json`，严格子集只把所选原文的绝对路径按预览顺序传给 `sift ingest --json <路径...>`；未选原文留在 `raw/`。活动页显示写入 / 跳过 / 失败摘要，完成后卡片结果区可直接打开生成页面或在 Finder 中显示。若所选文件在预览后被删除 / 改名或不是 Markdown，该项记为失败原因，其余所选继续。
3. 旧版 CLI 未在 JSON 中返回 `path` 字段时，卡片降级为现有全量模式并提示更新 CLI（不提供可操作的按篇复选框，仍按 `sift ingest --json` 摄入全部待摄入项）。
4. 需要的话可勾选卡片上的「运行全部时包含原文摄入」（默认关闭），之后「运行全部」会在总结 → 汇总 → 编译后追加一次 `sift ingest --json`（不受按篇选择影响）；也可以直接在终端运行 `sift ingest --dry-run` / `sift ingest`。

原文只读，`raw/` 不会被修改、移动或删除；详情见 [知识库与 Wiki](https://sift.bjfqdclf.cn/docs/wiki.html#ingest)。

搜索只读本地知识库，不调用模型 / agent、不联网、不写盘；不会把 `raw/articles` 等资料目录、`.backups/` 或隐藏文件纳入结果。详见 [命令参考](https://sift.bjfqdclf.cn/docs/cli.html#search) 与 [知识库文档](https://sift.bjfqdclf.cn/docs/wiki.html#search)。

### 只写每日笔记

选 **「总结今天」**，选择工具，完成后用 **「查看笔记」** 检查结果。想补记之前的对话，选「按日期总结」。

已有每日笔记时，可以直接选「汇总当天」，完成后按提示继续「编译 Wiki」。如果只有编译失败，单独重跑「编译 Wiki」即可。

想每天固定时间自动跑完总结、汇总和编译，可以配置定时任务：终端运行 `sift schedule set --time 23:30 --target today`（每天 23:30 总结当天），或 `sift schedule set --time 00:30 --target yesterday`（每天 00:30 总结前一天）；也可以在交互界面或客户端的「定时任务」页里设置。保存或启用前会自动检查所选来源的 agent 命令行是否存在，以及需要汇总 / 编译时模型接口是否配齐；缺失项会列出修复提示，确认后才能继续（脚本可加 `--yes`，仅总结用 `--only-summary`）。电脑休眠、关机错过准点会在最近 3 天内自动补跑，失败最多自动重试 1 次；执行记录、失败原因与补偿时间可在「定时任务 → 执行记录」或 `sift schedule history` 查看，错过窗口或重试仍失败的记录可一键重跑。详情见 [命令参考](https://sift.bjfqdclf.cn/docs/cli.html#schedule)。

| 想回看什么 | 在知识库里打开 |
| --- | --- |
| 某个工具当天的问答、命令和决策 | `raw/sessions/<日期>/<来源>.md` |
| 多个工具合并后的当日记录 | `wiki/sources/<日期>.md` |
| 当天提取的待办 | `raw/todo/<日期>.md` |
| 跨日期整理的知识和操作步骤 | `wiki/index.md` |

### 会读取哪些数据

- **从菜单发起总结**会读取所选工具在指定日期的本地会话记录，交给对应工具生成总结，消耗该工具的模型额度。同一天、同一来源再次总结会覆盖原笔记：覆盖前自动把旧笔记备份到数据根 `.backups/daily/`（保留最近 20 份）并原子替换；等待生成期间如果手改了同名笔记，会暂停写入并提示，不会覆盖你的改动（终端可用 `sift summarize --force` 确认覆盖）。hook 写入同一路径时也会先备份再原子替换。
- **汇总和编译**会将笔记内容发送到你配置的模型接口，可能产生额外费用。
- **在 AI 会话中使用 `sift-daily-summary`** 时，ChatSift 的 hook 只保存符合格式的总结，不扫描历史会话。普通回复会被跳过。

- **写入前凭据提示（本地、只提示不阻断）**：`sift summarize`、`sift hook`、`sift digest`、`sift compile`、`sift ingest` 与 `sift pipeline` 在把本次模型生成内容写入知识库前，会在本地内存按高置信特征扫描疑似凭据（API Key、GitHub / Slack Token、AWS / Google Key、Bearer Token、私钥块、长凭据赋值）。默认 `warn` 只把脱敏提示（路径、行号、类型，不含原值）输出到 stderr，**不修改写入内容、不阻断写入、不改变退出码**；`--json` 仅在命中时增加 `secret_warnings` / `secret_warnings_truncated` 字段。需要打码时显式传 `--redact-secrets`，本次写入会把命中片段替换为 `[REDACTED:<类型>]`；传 `--allow-secrets` 可跳过扫描与提示。检测只在本地进行，不调用模型、不联网、不输出原始凭据值；仅基于高置信特征，**不保证覆盖全部敏感内容**，也不会回溯清理已写入的旧笔记、旧备份或模型侧已见内容。`--no-write` / `--dry-run`、仅项目元数据刷新、skipped 分支与派生 / 索引文件不在扫描范围；macOS 客户端只解析并展示提示，不会自动加 `--redact-secrets`。详见[命令参考](docs/cli.md#写入前凭据扫描)。

- **本地会话排除规则（可选）**：默认不生效；不创建 `exclusions.json` 时总结与 hook 行为与旧版本一致。需要按项目或路径排除敏感会话时，手工创建 `~/.config/chatsift/exclusions.json`（遵循 `XDG_CONFIG_HOME`），例如：

  ```json
  {
    "version": 1,
    "rules": [
      {"source": "claude", "kind": "project", "value": "~/dev/client-a"},
      {"source": "codex", "kind": "project", "value": "/Users/me/work/**"},
      {"kind": "session", "value": "~/.claude/projects/-Users-me-client-a/*.jsonl"},
      {"source": "antigravity"}
    ]
  }
  ```

  规则只看来源、项目路径与会话路径（不扫描会话正文、不做内容级脱敏）；命中规则的会话不会进入总结提示词、不会发送给模型，也不会被 hook 自动写入每日笔记。配置文件写坏或含非法规则时会安全失败：总结报错停止，hook 拒绝写盘并在 stderr 提示，`sift doctor` 显示 WARN。OpenCode 需要重新运行 `sift setup-hooks --opencode` 以让插件传递 `cwd`，旧插件仍支持来源级规则；Antigravity 在 collect 侧没有项目元数据，只能按来源级或会话路径规则排除。删除规则文件或把 `rules` 清空即可恢复。完整字段与匹配语义见 [命令参考](docs/cli.md#会话排除规则)。

- **本地 hook 运行记录（诊断用）**：每次 `sift hook` 触发都会在同目录 `hook-status.json`（默认 `~/.config/chatsift/hook-status.json`，遵循 `XDG_CONFIG_HOME`，权限 `0600`、原子写、仅本机不同步）追加一条短记录，保存时间、来源与结果（已写入 / 内部跳过 / 无文本 / 非总结 / 排除跳过 / 配置无效 / 写入失败 / 异常）以及可选的写入日期与项目路径 8 位 SHA-256 短哈希；不保存回复正文、提示词、会话 ID、原始路径或项目名。最多保留最近 50 条（单来源 20 条、30 天内），记录失败完全静默，不影响 hook 输出与退出码。用 `sift hook-status` 查看（支持 `--json`、`--since`、`--source`、`--result`、`--follow`、`--export <路径|->`、`--audit`），`sift hook-status --clear` 清空；在环境变量或 `~/.config/chatsift/.env` 里设 `SIFT_HOOK_STATUS=0` 可关闭。`sift doctor` 也会汇总最近一次 hook 结果（最近为写入失败 / 异常时提示 WARN，支持 `--json`），macOS 集成页顶部显示原因分布汇总并只读显示各来源最近一次触发（超过 7 天未触发提醒）；「清空运行记录」经确认后调用 `sift hook-status --clear`，客户端不直接写配置目录。

## 更多文档

- [官网 sift.bjfqdclf.cn](https://sift.bjfqdclf.cn) · 特性总览、双端协同说明与完整文档中心
- [文档中心](https://sift.bjfqdclf.cn/docs/) · [安装与配置](https://sift.bjfqdclf.cn/docs/setup.html) · [知识库与 Wiki](https://sift.bjfqdclf.cn/docs/wiki.html) · [命令参考](https://sift.bjfqdclf.cn/docs/cli.html) · [macOS 客户端](https://sift.bjfqdclf.cn/docs/macos.html)
- [macOS 客户端源码说明](apps/macos/README.zh-CN.md) · 原生 SwiftUI 窗口 + 菜单栏，包装 `sift` 命令，内置 CLI 安装 / 更新、Hook / Skill / MCP 集成与首次启动的新手指引（需 macOS 14+）
- [下载 macOS 客户端](https://sift.bjfqdclf.cn/dmg) · 当前版本 `ChatSift-2.1.4.dmg`，拖进「应用程序」即可；历史版本在 [Releases](https://github.com/bjfqdclf/chatsift/releases)

[MIT](LICENSE) © 2026 Leianhua
