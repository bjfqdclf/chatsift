# 命令参考

[返回首页](../README.md)

| 命令 | 作用 |
|------|------|
| `sift` / `sift ui` | 进交互式界面（不带子命令时默认进入） |
| `sift --version` | 打印版本号 |
| `sift summarize [--source <名>] [--date <日期>] [--model] [--timeout] [--no-write]` | 立即总结：读当天会话 → 调 agent → 写笔记，带进度 |
| `sift setup [--home <目录>] [--migrate] [--agents <名>] [--claude\|--codex\|--opencode\|--gemini] [--no-hooks] [--no-skills] [--with-mcp] [--yes] [--dry-run]` | 一键配置：建库 + 装 hook + 装 skill + 体检（幂等，自动检测已装 agent） |
| `sift digest [--date <日期>] [--force] [--dry-run] [--model] [--timeout] [--json]` | 合并当天多来源总结 → `wiki/sources/` + `raw/todo/` |
| `sift compile [--date <日期>] [--force] [--dry-run] [--model] [--timeout] [--json]` | 把当天 `wiki/sources/` 编译成 `wiki/` 知识页 |
| `sift ingest [<路径> ...] [--force] [--dry-run] [--model] [--timeout] [--json]` | 把 `raw/` 里的 Markdown 摄入成 `wiki/` 页面 |
| `sift pipeline [--date <日期>] [--force] [--skip-digest] [--skip-compile] [--model] [--timeout] [--json]` | 一条龙：汇总 + 编译 |
| `sift mcp install [--agent <名>] [--transport stdio\|http] [--url] [--dry-run] [--remove]` | 把 `chatsift-wiki` MCP 服务注册进各 agent（写前备份） |
| `sift mcp print [--agent <名>] [--transport stdio\|http] [--url]` | 只打印各家 MCP 配置片段，不写盘 |
| `sift mcp serve [--transport stdio\|http] [--host] [--port] [--path]` | 启动 MCP 服务；stdio 由 agent 拉起，http 监听端口 |
| `sift wiki link [--dry-run] [--remove] [--json]` | 按共享标签 / 双链 / 同来源自动补「相关页面」（写前备份） |
| `sift wiki map [--output] [--dry-run]` | 生成 `wiki/map.md`：Mermaid 结构图 + 按标签 + 孤岛 |
| `sift wiki lint [--output] [--dry-run] [--json] [--strict]` | 静态检查页面，报告写到 `outputs/lint.md`；有错误退出码非 0 |
| `sift wiki serve [--host] [--port] [--no-open]` | 启动交互式图谱（本地网页，只读）；端口默认读 `SIFT_WEB_PORT`（8766），被占用自动后移 |
| `sift prompt --source <名> [--date <日期>] [--skill <名>]` | 渲染某天的总结提示词，供粘贴给 agent |
| `sift doctor` | 体检：库路径、hook、skill 状态；有 fail 时退出码非 0 |
| `sift hook [--source <名>]` | 作为 agent 的 Stop / AfterAgent hook：识别并写入总结 |
| `sift setup-hooks [--claude] [--codex] [--opencode] [--gemini] [--dry-run] [--remove]` | 把 hook 合并进 agent 配置（含备份） |
| `sift setup-skills [--claude] [--codex] [--opencode] [--gemini] [--dry-run] [--remove]` | 把 skill 安装到 agent 的 skills 目录 |
| `sift skills list` | 列出内置 skill |
| `sift skills show <名>` | 打印某个 skill 渲染后的完整内容 |
| `sift parse <路径> [--date] [--source] [--json]` | 把笔记解析回结构化数据 |
| `sift init [--home <目录>] [--kb <目录>] [--migrate] [--dry-run]` | 建标准知识库 `chatsift-knowledge/`，可选迁移旧布局 |
| `sift migrate [--dry-run]` | 把旧版扁平笔记（`<日期>-<来源>.md`）搬进按日期分文件夹的布局 |
| `sift model [show]` | 显示 OpenAI 兼容接口的地址 / Key（掩码）/ 模型 |
| `sift model list [--base-url] [--api-key]` | 拉取接口支持的模型列表 |
| `sift model set [--base-url] [--api-key] [--model]` | 保存接口配置；省略 `--model` 时交互选择；保存后自动测一次连接 |
| `sift model test [--base-url] [--api-key] [--model]` | 用已保存的配置真调一次对话接口，失败退出码非 0 |
| `sift model clear` | 删除已保存的接口配置（其他配置保留） |

在仓库里用 `uv run sift ...`；也可以用 `uv tool install .` 装成全局命令后直接用 `sift ...`。

## 失败留档

任何子命令非 0 退出（`summarize` 的「空来源」退出码 3 除外）都会把报错原文追加到
`<知识库>/outputs/logs/<当天>.log`，并在 stderr 末尾点一句路径：

```text
## 2026-12-13 00:21:07 +0800 · sift digest --date 2026-12-12 · exit 1
  调用大模型失败：连不上 https://…：nodename nor servname provided, or not known
```

- 一条失败一段，带时间、完整命令行与退出码；未预期异常还会附上 traceback 缩进行。
- `--api-key` 的值写入前自动掩码；日志只增不改，单文件超过 256 KB 时只保留后一半。
- 没配知识库（`SIFT_HOME` / `SIFT_VAULT` 都缺）时退回 `~/.config/chatsift/logs/`，保证「没配置」这件事也查得到。

桌面端某一步失败时，活动页日志里同样会出现一行 `完整报错：<路径>`。

## 立即总结

默认链路是「agent 自己总结，hook 只负责落盘」——不读会话文件、不跑 LLM。想在终端里
一把跑完（不想切到 agent 里说那句话），用 `sift summarize`：

```bash
sift summarize --source claude            # 今天，Claude Code
sift summarize --source codex --date 2026-11-30
sift summarize --source opencode          # 用 OpenCode 跑
sift summarize --source gemini            # 用 Gemini CLI 跑
sift summarize --source claude --model haiku --timeout 600
sift summarize --source codex --no-write  # 只跑一遍不写盘，调提示词时用
```

它会依次做四件事，并把每一步打在屏幕上：

1. **读素材**：按时间戳提取当天该 agent 的会话记录，去掉系统注入与附件占位，按消息 id 去重，
   单条截断（用户 1200 字 / 助手 500 字），总量超过 10 万字符停止；
2. **拼提示词**：内置 skill 正文 + 当天素材；
3. **调 agent**：`claude -p`（默认 `sonnet`）、`codex exec`（默认用 `config.toml` 的模型）、
   `opencode run --format json --agent plan`、`gemini -p ... --output-format json --approval-mode plan`；
   `claude` / `codex` 的提示词走 stdin，`opencode` / `gemini` 走位置参数；
4. **校验并落盘**：去掉整体包裹的代码围栏、补齐 frontmatter 结束符、校正 `date` / `source`，
   确认是总结才写入每日笔记（新布局 `raw/sessions/<日期>/<来源>.md`，旧布局 `Daily/<日期>/<来源>.md`），
   否则把原文存到临时文件并报错。

模型可以用环境变量改，不必每次带参数：`SIFT_CLAUDE_MODEL` / `SIFT_CODEX_MODEL` /
`SIFT_OPENCODE_MODEL` / `SIFT_GEMINI_MODEL`。

> ⚠️ 立即总结是**唯一会读会话文件**的路径（必须把当天对话喂给新会话）。日常的 hook 链路
> 依然不扫盘。两条路写的是同一个文件，重复跑就是覆盖，后写的生效。

## 补跑历史日期

某天漏了，或者想把旧格式的笔记重跑成 schema 2：

1. 从会话记录里提取「用户输入 + 助手文字回复」，丢弃工具调用与工具输出；
2. 用 `sift prompt --date <那一天> --source <来源>` 渲染当天的提示词；
3. 把素材拼在提示词后面交给 agent，生成完成后 Stop hook 会自动覆盖同名笔记。

> 素材体量请控制在 **10 万字符以内**：保留用户原话，助手回复可以截到 500 字/条。实测超过 15 万字符时，模型容易在超时前生成不完。

## 工作原理

```text
┌──────────────────────────────────────────────────────────────┐
│  Claude Code / Codex / OpenCode / Gemini CLI 会话            │
│                                                              │
│   用户：总结今天        ← 提示词来自 sift prompt             │
│        │                   或 /sift-daily-summary 斜杠命令   │
│        ▼                                                     │
│   agent 用自己的模型输出结构化总结（八板块 + YAML）          │
└────────────────────────────┬─────────────────────────────────┘
                             │ hook：Stop / AfterAgent / session.idle
                             ▼
┌──────────────────────────────────────────────────────────────┐
│  sift hook                                                   │
│                                                              │
│   不是总结？ ── 静默退出，零副作用                           │
│   是总结？   ── 补齐 frontmatter → 写入 Obsidian             │
│                  raw/sessions/YYYY-MM-DD/<来源>.md           │
└──────────────────────────────────────────────────────────────┘
```

五条原则决定了它的形状：

| 原则 | 含义 |
|------|------|
| **靠格式识别，不靠指令** | hook 每轮都触发，只有同时含 `date:` frontmatter 和板块标题的回复才落盘，其余静默跳过 |
| **agent 写内容，ChatSift 写文件** | agent 只输出文字，不碰文件系统；写入由 hook 脚本完成，路径与覆盖策略只有一个实现 |
| **同一天同来源后写覆盖** | 重跑、修正都不会堆出重复笔记 |
| **一天一个文件夹** | `raw/sessions/<日期>/<来源>.md`（旧布局 `Daily/<日期>/<来源>.md`），按天归档，翻起来不混在一起 |
| **被动链路不扫盘** | 只有用户主动要求「立即总结」时才读会话文件，日常不产生额外调用 |

## 输出格式

笔记是「人可读的日记 + 机器可解析的数据」二合一。正文固定八个板块：

| 板块 | 条目格式 | 用途 |
|------|---------|------|
| 今日完成 | `完成：<做了什么>｜产出：<文件/结果>｜验证：<怎么确认>` | 当天真正做完的事 |
| 问题与答案 | `问：…` + 缩进子行 `答：…｜依据：…｜标签：#…` | 知识库最小单元 |
| 学到的知识点 | `概念：…｜解释：…｜例：…` | 概念沉淀 |
| 技能与套路 | `技能：…｜适用：…｜步骤：1) 2) 3)｜产出：…` | 可复用的流程 |
| 代码 / 命令 / 配置 | `用途：…｜位置：…` + 围栏代码块 | 逐字保留的原文 |
| 结论与决策 | `决策：…｜原因：…｜影响：…` | 定下来的事 |
| 待办 | `- [ ] 事项｜来源：…｜优先级：高/中/低` | Obsidian 任务，可勾选 |
| 未解决 / 待确认 | `问题：…｜卡点：…｜下一步：…` | 只有问题、没有答案 |

几条硬约定，都是为了让解析不出错：

- 一条事实只占一行，以 `- ` 开头，字段用全角竖线 `｜` 分隔；
- 没有内容的字段整段省略，不写「无」「空」「略」；整节没有内容才写一行「无」；
- 问答用两空格缩进的子行承载答案，保证一条问答不会被字段切分打散；
- 禁止 Markdown 表格。

真实笔记长这样：

```markdown
---
date: 2026-11-30
source: claude
schema: 2
kind: daily-summary
tags:
  - ios
  - git
projects:
  - CollectBox
---

## 今日完成

- 完成：合并 feature-1.05 到 feature-1.06｜产出：提交 e9a3a44｜验证：编译通过，双推成功

## 问题与答案

- 问：project.pbxproj 是跟着 git 走的吗
  答：是，属于版本控制内容，不需要额外备份。
  依据：对话
  标签：#ios #git

## 待办

- [ ] 真机验证全屏图片浏览的手感｜来源：功能刚合入未上真机｜优先级：高
```

## 解析与二次处理

笔记是给未来用的，所以能被脚本消费：

```bash
# 摘要视图
uv run sift parse --date 2026-11-30 --source claude
# 2026-11-30 · claude · schema 2 · claude.md
#   条目：done=12  qa=6  knowledge=4  skills=4  code_snippets=2 …
#   待办：
#     [ ] 真机验证全屏图片浏览的手感

# 完整 JSON，接 jq / 自己的脚本
uv run sift parse --date 2026-11-30 --source claude --json | jq '.qa[]'

# 也能直接读任意路径
uv run sift parse path/to/note.md --json
```

frontmatter 里的 `tags`、`projects`、`date`、`source` 都很适合在 Obsidian 里用 Dataview 聚合，例如列出某个项目所有未完成的待办。

## 自定义提示词

提示词不是一个大文件，而是按 skill 拆开的：

```text
src/chatsift/skills/sift-daily-summary/
├── SKILL.md                    # 入口：frontmatter + 流程，用 {{include 相对路径}} 组合片段
└── fragments/
    ├── rules.md                # 通用规则（时区、不编造、语言、代码逐字、字段分隔约定）
    ├── output.md               # 输出契约（frontmatter、标题唯一、字段写法）
    └── sections/
        ├── 01-done.md          # 今日完成
        ├── 02-qa.md            # 问题与答案
        ├── 03-knowledge.md     # 学到的知识点
        ├── 04-skills.md        # 技能与套路
        ├── 05-code.md          # 代码 / 命令 / 配置
        ├── 06-decisions.md     # 结论与决策
        ├── 07-todos.md         # 待办
        └── 08-pending.md       # 未解决 / 待确认
```

- 改某个板块：只改 `fragments/sections/` 里对应文件；
- 加板块：新建片段，在 `SKILL.md` 里加一行 `{{include}}`；
- 换整体语气：只改 `rules.md` / `output.md`，板块要求不动。

片段只能引用 skill 目录内的文件，越界路径和循环引用会直接报错。改完重新安装即可：

```bash
uv run sift setup-skills
```

两种渲染模式共用同一份片段：`sift prompt` 把日期/来源替换成具体值（粘贴模式），`setup-skills` 保留为「今天」「本来源名」交给 agent 运行时填充（安装模式）。
