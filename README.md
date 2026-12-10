<div align="center">

# ChatSift · 筛知

**把每天和 AI 的对话，沉淀成可检索的 Obsidian 知识库。**

总结链路不扫盘、不读会话文件、不额外调用大模型 —— 借 agent 自己的 hook 与提示词，让 agent 自己总结，ChatSift 只负责落盘；汇总 / 编译 / 摄入再用你在 `sift model` 里配置的接口。

[![CI](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml/badge.svg)](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

[界面](#界面) · [为什么](#为什么) · [特性](#特性) · [工作原理](#工作原理) · [安装](#安装) · [快速开始](#快速开始) · [编译](#编译sift-compile) · [接入 agent](#接入-agentmcp) · [命令参考](#命令参考) · [输出格式](#输出格式) · [常见问题](#常见问题)

</div>

---

## 界面

| 交互界面（`sift`） | Wiki 图谱（`sift wiki serve`） |
| --- | --- |
| [![交互界面](docs/images/tui.png)](docs/images/tui.png) | [![Wiki 图谱](docs/images/graph.png)](docs/images/graph.png) |

菜单里的每一项都能用键盘上下选、回车执行；图谱是本地网页，零前端依赖，点节点就能读整页原文。

## 为什么

每天和 AI 的对话里藏着大量可复用的东西：踩过的坑、查清楚的命令、定下来的方案、答应自己要跟进的事。但它们散落在各个工具的会话记录里，过两天就再也找不到了。

常见的做法有两种，都不太理想：

- **让工具扫盘采集**：把会话文件全量读一遍。文件可能有几十上百 MB，慢，而且读完之后还是需要 LLM 再总结一遍。
- **人肉记笔记**：靠自觉，通常坚持不过三天。

ChatSift 走第三条路：**在对话结束的那一刻，让 agent 顺手把今天总结掉**。总结由 agent 自己的模型产出（上下文最全、质量最好），ChatSift 只做两件事 —— 给它一份严格的输出契约，以及把产物写进 Obsidian。

## 特性

- **总结不额外调模型**：当天总结由 agent 自己的模型产出，用的是你已经在付的那次会话，ChatSift 不再起第二个模型。
- **Wiki 编译走你自备的接口**：`digest` / `compile` / `ingest` 调用 `sift model` 配置的 OpenAI 兼容 API —— 官方、中转或本地 Ollama 都行，用哪个模型、花多少成本由你定。
- **不扫盘**：不遍历、不加载会话文件，只在 Stop / AfterAgent / session.idle 事件里读 agent 主动交过来的那句总结。
- **结构化而非散文**：固定八个板块、一行一条、字段名固定，既能人读，也能被脚本解析。
- **一处沉淀，多工具汇聚**：Claude Code、Codex、OpenCode、Gemini CLI 的总结写进同一个 Obsidian 库，按日期归档成 `raw/sessions/<日期>/<来源>.md`。
- **提示词即 skill**：提示词按 `SKILL.md` + 片段组织，改一个板块只动一个文件，也能一键装进 agent 当斜杠命令用。
- **配置幂等**：`setup-hooks` / `setup-skills` 自动合并进已有配置，不覆盖第三方 hook，写盘前备份。
- **可补跑**：某天漏了或格式旧了，拿当天真实记录重跑即可，不需要重新对话。
- **Wiki 也能给 agent 用**：`sift mcp install` 把 `wiki/` 以只读 MCP 服务接进四个 agent，检索 / 读页 / 双链查询都在本机完成。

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

## 安装

需要 Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)（macOS：`brew install uv`）。

```bash
git clone https://github.com/bjfqdclf/chatsift.git
cd chatsift
./scripts/install.sh
```

不想 clone 也可以直接从仓库装：

```bash
uv tool install git+https://github.com/bjfqdclf/chatsift
```

一行搞定：拉最新代码 → 装成全局命令 → 校验版本。之后再也不用记安装参数。

```text
→ git pull --ff-only
Already up to date.
→ uv tool install --force .
Installed 1 executable: sift

✅ sift 0.1.0
   命令：/Users/you/.local/bin/sift

下一步：
  sift doctor   体检（库路径 / agent / hook / skill）
  sift          交互界面
```

| 场景 | 命令 |
|------|------|
| 安装 / 更新 | `./scripts/install.sh` |
| 正在改代码，不想被 pull 覆盖 | `./scripts/install.sh --no-pull` |
| 只想要仓库环境（不装全局） | `uv sync` + `uv run sift ...` |
| 卸载 | `uv tool uninstall chatsift` |

> 脚本按「总是拉最新」设计：工作区有未提交改动会直接停下并列出文件，不会悄悄合并。
> `uv` 的默认 `~/.local/bin` 通常在 PATH 里；不在的话把
> `export PATH="$HOME/.local/bin:$PATH"` 加进 `~/.zshrc`（脚本也会提示）。

## 快速开始

### 0. 一条命令全配好（推荐）

刚装好 sift 不用分别记 `init` / `setup-hooks` / `setup-skills`：

```bash
sift setup --dry-run    # 先看计划，不写盘
sift setup              # 建库 + 装 hook + 装 skill，最后自动体检
```

- 还没配置知识库时，问你项目地址（默认 `~/chatsift`），在其下建 `chatsift-knowledge/`；
- 只配置本机真的装了命令行的 agent；也可以用 `--agents claude,codex` 指定；
- 每一步都幂等：重复跑只补缺，不覆盖已有配置，写前照常备份；
- 已经有知识库时直接跑 `sift setup` 即可，它只补 hook / skill，不动库；
- 加 `--with-mcp` 顺手注册 `chatsift-wiki` MCP，让 agent 只读检索 `wiki/`。

交互界面里也有同样的入口：`sift` → 第一项「一键配置」。

下面是手动分步版本，排错或想精细控制时用。

### 1. 建知识库 / 指向它

推荐一条命令建标准结构（项目地址下固定生成 `chatsift-knowledge/`，是独立 Obsidian 库）：

```bash
uv run sift init --home ~/项目/chatsift --dry-run   # 先看清单
uv run sift init --home ~/项目/chatsift --migrate   # 建库 + 把旧的 Daily / SiftWiki 搬进去
```

它会写用户级配置 `~/.config/chatsift/.env`（写前备份），所以任何目录都能读到。
已经有旧库、只想要兼容模式？直接写：

```bash
mkdir -p ~/.config/chatsift
echo 'SIFT_VAULT="$HOME/Documents/我的知识库"' > ~/.config/chatsift/.env
```

读取优先级：**环境变量 > 项目 `.env` > `~/.config/chatsift/.env`**；
路径解析优先级：**`SIFT_KB_DIR` > `SIFT_HOME/chatsift-knowledge` > `SIFT_VAULT`**。
图谱网页端口用 `SIFT_WEB_PORT`（默认 8766），也可以在交互界面「设置 → Web 端口」里改。

### 2. 配置 hook（让 agent 的总结能落盘）

```bash
uv run sift setup-hooks --dry-run   # 先看清楚会改什么
uv run sift setup-hooks             # 写入 Claude Code / Codex / OpenCode / Gemini CLI
```

它会自动合并进已有配置、保留第三方 hook、写前备份。

> **Codex 用户注意**：Codex 的 hook 有信任机制，首次写入后需要重启 `codex`，在 `/hooks` 界面里信任 sift hook，否则不会执行。
>
> **OpenCode 用户注意**：OpenCode 没有 shell hook，`setup-hooks` 会在 `~/.config/opencode/plugins/chatsift-hook.js`
> 写一个自动加载的插件，监听 `session.idle`，把最后一轮助手回复交给 `sift hook`。
>
> **Gemini CLI 用户注意**：hook 写在 `~/.gemini/settings.json` 的 `hooks.AfterAgent`，和已有 hook 合并。

### 3. 安装 skill（省掉手动粘提示词）

```bash
uv run sift setup-skills            # 默认装到四个 agent
uv run sift setup-skills --opencode --gemini   # 也可以只装其中几个
```

装完就可以直接在 agent 里输入：

```
/sift-daily-summary
```

生成完的总结会在会话结束时自动落到知识库的 `raw/sessions/<日期>/<来源>.md`
（旧布局仍是 `Daily/<日期>/<来源>.md`），一天一个文件夹，比如：

```text
raw/sessions/
├── 2026-12-01/
│   ├── claude.md
│   └── codex.md
└── 2026-12-02/
    └── claude.md
```

> 更早的版本用扁平命名 `Daily/2026-12-01-claude.md`。读取（查看笔记、解析、体检）两种都认；
> 想把扁平的搬进按日期分文件夹的布局，跑一次 `sift migrate`（先加 `--dry-run` 看清单）。

### 不想装 skill？也可以手动粘

```bash
uv run sift prompt --source claude            # 默认今天
uv run sift prompt --source codex --date 2026-11-30
```

把输出复制给 agent，再让它「按上面格式总结今天的对话」。

## 知识库结构（LLM Wiki）

`sift init` 按 LLM Wiki 的标准布局建库：`raw/` 人类所有、`wiki/` 由 LLM 维护、
`outputs/` 放检查结果。三层所有权写死在文档和 `AGENTS.md` 里，agent 不该越界。

```text
<项目地址>/
└── chatsift-knowledge/            # 独立 Obsidian 库
    ├── raw/                       # 人类所有，sift 只读
    │   ├── articles/ clippings/ images/ pdfs/ notes/ personal/
    │   ├── sessions/<日期>/<来源>.md   # 原 Daily/
    │   └── todo/<日期>.md              # 原 DailySiftTODO/
    ├── wiki/                      # sift 所有
    │   ├── index.md               # 全量目录
    │   ├── overview.md            # 概览：页数 / 标签 / 孤岛
    │   ├── QUESTIONS.md           # 从 todo 的「未解决」聚合
    │   ├── sources/               # 一天一个来源页（原 DailySiftWiki/）
    │   ├── concepts/              # 概念页：可复用的机制 / 方法 / 术语
    │   ├── entities/              # 实体页：人 / 工具 / 公司 / 产品 / 论文
    │   ├── skills/                # 流程页：能照着做的步骤 / 命令 / 配置
    │   ├── synthesis/             # 合成页：跨来源的比较 / 结论 / 时间线
    │   ├── templates/             # 页面骨架
    │   └── map.md                 # Mermaid 结构图
    ├── outputs/                   # lint / query 结果
    ├── scripts/                   # 薄封装：lint.sh / wiki-lint.sh / reindex.sh
    ├── AGENTS.md  CLAUDE.md       # 行为契约（托管块可升级）
    └── README.md
```

| 操作 | 现在的入口 | 说明 |
| --- | --- | --- |
| Ingest | agent hook → `raw/sessions/`；`sift ingest` → `raw/articles` 等 | 会话总结落盘；raw 原文摄入成 wiki 页面，`raw/` 不可变 |
| Compile | `sift compile` | 来源页 → 概念 / 实体 / 技能 / 合成页，收尾自动补关系与图谱 |
| Query | `sift mcp serve` / `sift wiki serve` | 只读 `wiki/` |
| Lint | `sift doctor` + `sift wiki lint` | 环境是否可用；页面结构是否健康（报告落 `outputs/lint.md`） |

### 从旧布局迁移

| 旧位置 | 新位置 |
| --- | --- |
| `Daily/<日期>/<来源>.md` | `raw/sessions/<日期>/<来源>.md` |
| `DailySiftWiki/<日期>.md` | `wiki/sources/<日期>.md` |
| `DailySiftTODO/<日期>.md` | `raw/todo/<日期>.md` |
| `SiftWiki/concepts/`、`skills/` | `wiki/concepts/`、`wiki/skills/` |
| `SiftWiki/index.md`、`log.md`、`map.md`、`.state.json`、`.backups/` | `wiki/` 下同名 |
| 旧库 `.obsidian/` | 复制到 `chatsift-knowledge/.obsidian/`（旧库保留） |

`sift init --migrate --dry-run` 先打印清单；真正搬之前会把旧内容备份到
旧库根的 `.chatsift-migrate-backups/<时间戳>/`，目标已存在的文件一律跳过不覆盖。
搬完会自动重建 `index.md`、`overview.md`、`QUESTIONS.md`、`map.md`，并提示重跑
`sift mcp install` —— MCP 配置里的库路径是**快照**，换目录后必须重装。

> 只是想兼容旧用法？什么都不用改：没有 `SIFT_HOME` 时仍然读 `SIFT_VAULT`，
> 目录继续是 `Daily/` + `SiftWiki/`。`sift doctor` 会显示当前实际布局。

## 交互式界面

记不住参数不用查文档，直接跑 `sift`（不带子命令）：

```bash
sift
```

```text
ChatSift · 筛知
每天和 AI 的对话，沉淀成 Obsidian 笔记

 ❯ 一键配置             刚装好 sift？建库、装 hook 和 skill 一步到位
   一键总结             选 agent 和日期，总结后自动汇总并生成 Wiki 页面
   总结今天             直接调 agent 跑完并写入笔记，带进度
   按日期总结           补某一天漏掉的总结（同样直接跑）
   汇总当天             把各 agent 的总结合并成来源页与待办
   编译 Wiki            把来源页编译成按概念组织的 wiki 页面
   生成提示词           只渲染提示词，自己粘贴给 agent
   查看笔记             浏览已落盘的每日总结
   打开 Wiki 图谱       后台起本地网页并自动打开浏览器
   解析笔记             还原成结构化数据（摘要 / JSON）
   设置                 笔记库路径、hook、skill、大模型接口、Web 端口、体检
   退出

 ↑↓ 选择 · Enter 确认 · q 退出
```

| 菜单 | 实际做的事 |
|------|-----------|
| 一键配置 | 建库 → 装 hook → 装 skill → 体检；已在用旧配置时只补 hook / skill，不动库 |
| 一键总结 | 选 agent + 日期 → 逐个跑总结 → 自动汇总当天 → 自动编译 `wiki/` |
| 总结今天 | 选 agent → 读当天会话 → 调 agent 总结 → 写入笔记，全程显示进度 |
| 按日期总结 | 同上，日期可选「今天 / 昨天 / 手动输入」 |
| 汇总当天 | 选日期 → 合并多来源 → `wiki/sources/` + `raw/todo/`，可接着编译 |
| 编译 Wiki | 选日期 → 把 `wiki/sources/` 编译成 `wiki/` 概念页 |
| 生成提示词 | 选来源 + 日期 → 渲染提示词并复制到剪贴板（不调 agent） |
| 查看笔记 | 列出已落盘的每日总结，选中后用 `$PAGER` / `less` 打开 |
| 打开 Wiki 图谱 | 后台启动 `sift wiki serve`（端口读 `SIFT_WEB_PORT`）并打开浏览器；再次选中只重新打开页面，不会重复起服务 |
| 解析笔记 | 选中一篇 → 打印条目统计与待办，可选输出完整 JSON |
| 设置 | 二级菜单：笔记库路径 / 配置 hook / 配置 skill / 大模型接口 / Web 端口 / 体检 |

「设置」是二级菜单，抬头会显示当前知识库从哪来：

```text
设置
知识库：/Users/you/项目/chatsift/chatsift-knowledge（/Users/you/.config/chatsift/.env） · Web 端口：8766（未设置）

 ❯ 笔记库路径           Obsidian 库放哪，写进 ~/.config/chatsift/.env
   配置 hook            让总结自动落盘：安装 / 移除 / 预览
   配置 skill           装提示词：安装 / 移除 / 预览
   大模型接口           OpenAI 兼容：自动拉模型列表并选一个
   Web 端口             图谱网页端口，写进 ~/.config/chatsift/.env
   体检                 库目录、agent、hook、skill 的当前状态
   卸载 sift            移除 hook 与 skill，笔记和配置都保留
   返回                 回到主菜单

 ↑↓ 选择 · Enter 确认 · q 退出
```

| 设置项 | 实际做的事 |
|--------|-----------|
| 笔记库路径 | 输入新路径（不存在可代建）→ 写进 `~/.config/chatsift/.env`（新布局写 `SIFT_KB_DIR`），写前自动备份 |
| 配置 hook | 选操作（安装 / 移除 / 预览）→ 选 agent → 合并写入并备份 |
| 配置 skill | 同上，对象是提示词 skill |
| 大模型接口 | 填 OpenAI 兼容的地址与 Key → 自动 `GET {base}/models` 拉列表 → 选一个模型存进 `.env` → 立刻调一次对话接口测试连接 |
| Web 端口 | 输入 1–65535 → 写进 `~/.config/chatsift/.env`；正在运行的图谱服务会停掉，下次打开用新端口 |
| 体检 | 一次性检查库路径、agent 命令行、hook、skill、大模型接口、MCP、图谱、笔记布局 |
| 卸载 sift | 二次确认后移除四个 agent 的 hook 与 skill，**笔记和配置不动** |

修改 hook / skill 配置前会先备份；改「笔记库路径」同样先备份 `.env`
（放在同目录的 `.codex-backups/`，只留最近 20 份）。「大模型接口」写的也是这个
`.env`，权限 0600，界面上 Key 只显示头尾（`sk-…abcd`）。

接口地址填 OpenAI 兼容的基址即可（`https://api.openai.com/v1`，或兼容该协议的
网关）；结尾多写 `/models`、`/chat/completions` 会自动去掉。拉不到模型列表时
可以手动输入模型名。保存后会立刻发一次最小的对话请求（`max_tokens=1`）验证连接：
成功显示「连接成功：模型 可用（x.x 秒）」，失败显示「连接失败：原因」，两种情况
都会回到设置菜单；失败不会丢掉已经保存的配置，可以改完再测。当天总结仍由各 agent
自己做，配好的模型用于「汇总当天」「编译 Wiki」「摄入 raw/」这三条链路。

「卸载 sift」只清掉 sift 写进 agent 配置的东西（hook + skill），**不删笔记、不删配置**，
想重新用回来点一次「配置 hook」「配置 skill」即可。要把命令本身也卸掉，它会提示你运行：

```bash
uv tool uninstall chatsift
```

「总结今天」的进度长这样（终端里是原地刷新的转圈，不是刷屏）：

```text
读取 claude 在 2026-12-01 的会话记录…
素材：claude · 2026-12-01 · 14 个会话文件 · 用户 56 条 / 助手 139 条 · 45,362 字符
提示词：48,019 字符
启动 Claude Code（sonnet）…
  ⠹ 生成中… 34s · 已收到 16,474 字符
已写入 /path/to/chatsift-knowledge/raw/sessions/2026-12-01/claude.md
完成：82.7 秒 · 8,523 字符 · 8 个板块

  笔记：/path/to/chatsift-knowledge/raw/sessions/2026-12-01/claude.md
  条目：done=9  qa=5  knowledge=7  skills=3  code_snippets=4  decisions=5  todos=5  pending=3
```

「汇总当天」「编译 Wiki」也会显示进度。它们调的是模型接口（没有流式输出），所以转圈
只报耗时，阶段日志照常打：

```text
读笔记：3 份（claude、codex、opencode）
  ⠼ 合并中… 41s
拆分 WIKI / TODO 两段，写盘…

  Wiki：<知识库>/wiki/sources/2026-11-30.md
  TODO：<知识库>/raw/todo/2026-11-30.md
  来源：claude、codex、opencode
接着编译进 Wiki 吗？ [Y/n]
```

```text
读条目：9,214 字符 · 现有 3 页 · 相关 2 页
  ⠦ 编译中… 28s
校验通过：3 页，备份旧版本并写盘…
已写入 3 页，索引已刷新

  页面：3
    <知识库>/wiki/skills/git-dual-push.md
```

`Ctrl-C` 随时可中断；写盘是最后一步，中断时原文和已有页面都不会被改动。

体检也能单独跑，适合脚本判断（有 `fail` 时退出码非 0）：

```bash
sift doctor
# ✅ 知识库可用：/path/to/chatsift-knowledge
# ✅ Claude Code hook 已配置
# ⚠️  Codex hook 尚未信任
```

> 管道、CI 等非终端环境会自动退化成编号选择；`sift` 不带参数且没有终端时直接打印帮助，不会卡住。

**退出规则**：菜单里按 `q` 退出；确认提示（`现在打开这篇笔记吗？` 之类）是**单键**——
`y` / `n` / 回车即生效，按 `q` 同样直接退出。日期输入框里打 `q` 回车也是退出。
动作执行中（比如 agent 正在总结）按的键不算数，跑完会清掉，不会一回到菜单就意外退出。
动作结束自动回到菜单，不再问「回到菜单？」。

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

## 支持的工具

| 工具 | hook | skill | 状态 |
|------|------|-------|------|
| Claude Code | `~/.claude/settings.json` | `~/.claude/skills/` | ✅ 已验证 |
| Codex | `~/.codex/hooks.json` | `~/.codex/skills/` | ✅ 已验证（需手动信任 hook） |
| OpenCode | `~/.config/opencode/plugins/chatsift-hook.js` | `~/.config/opencode/skills/` | ✅ 已验证（插件监听 `session.idle`） |
| Gemini CLI | `~/.gemini/settings.json`（`hooks.AfterAgent`） | `~/.gemini/skills/` | ✅ 格式已按 CLI 文档对齐 |
| 其他（Cursor …） | — | — | 计划中，格式识别是通用的 |

## 汇总（sift digest）

各 agent 的总结落盘后，用 `sift digest` 把它们合并成两份，存进两个文件夹：

```text
<知识库>/
├── wiki/sources/2026-11-30.md     # 问答 / 知识点 / 技能 / 代码 / 决策
└── raw/todo/2026-11-30.md         # 今日完成 / 待办 / 未解决
```

> 下面用 `<知识库>` 指 `$SIFT_HOME/chatsift-knowledge/`；旧布局（只配了 `SIFT_VAULT`）
> 则是 Obsidian 库根，文件名仍是 `DailySiftWiki/`、`DailySiftTODO/`、`SiftWiki/`。

```bash
sift digest --date 2026-11-30           # 合并当天所有来源
sift digest --date 2026-11-30 --dry-run # 只看提示词，不调模型
sift digest --date 2026-11-30 --force   # 输入没变也强制重跑
```

- 用的是 `sift model` 配好的 OpenAI 兼容模型，不依赖 agent 命令行；
- **混合喂法**：`今日完成` 保留原文，其余板块先解析成结构化条目再喂，省 token 且好去重；
- 输入没变时自动跳过（frontmatter 里的 `input_hash`），`--force` 可强制重跑；
- 同一天重复跑覆盖写入，不会堆重复笔记。

## 编译（sift compile）

汇总还是按天切，`sift compile` 把当天的知识条目编译成按概念组织的页面：

```text
<知识库>/
├── wiki/sources/2026-11-30.md           # 输入：按天切的条目
└── wiki/                                # 输出：按主题切
    ├── concepts/chatsift-hook-driven-summary.md
    ├── entities/anthropic.md
    ├── skills/git-dual-push.md
    ├── synthesis/ios-vs-android.md
    ├── log.md                           # 每次编译追加一行
    └── .backups/20261204-231300/        # 覆盖前的旧版本
```

```bash
sift compile --date 2026-11-30           # 编译当天
sift compile --date 2026-11-30 --dry-run # 只看提示词，不调模型
sift compile --date 2026-11-30 --force   # 输入没变也强制重跑
```

> 用 `sift init` 建的新布局里，上面两个目录分别落在
> `chatsift-knowledge/wiki/sources/` 和 `chatsift-knowledge/wiki/`，命令和参数完全一样。

一条龙：

```bash
sift pipeline --date 2026-11-30           # 先汇总，再编译
sift pipeline --date 2026-11-30 --skip-compile  # 只汇总
sift pipeline --date 2026-11-30 --skip-digest   # 只编译
```

交互界面（`sift` 不带子命令）里对应「汇总当天」「编译 Wiki」两项，汇总完会问要不要接着编译。

- 只吃 `今日完成` 以外的板块（问答 / 知识点 / 技能 / 代码 / 决策），待办留在 `raw/todo/`（旧布局 `DailySiftTODO/`）；
- 输出是 JSON：整页重写的文件内容 + 一行变更日志，程序校验路径与 frontmatter 后写盘；
- 页面只能落在 `concepts/`、`entities/`、`skills/`、`synthesis/`，`..`、绝对路径、超大页面一律拒绝；
- 拿不准建哪种页时：能抽象复用 → 概念；指向具体对象 → 实体；能照着做 → 流程；跨来源结论 → 合成；
- 覆盖前把旧版本备份到 `wiki/.backups/<时间戳>/`，只保留最近 20 份；
- 输入没变时跳过（`wiki/.state.json` 记 hash），`--force` 可强制重跑；
- 现有页面清单超过 200 页时按当天标签 / 标题相关度截断，页数少时行为不变。

## 摄入 raw/（sift ingest）

`raw/articles/`、`raw/clippings/`、`raw/notes/`、`raw/personal/` 里你自己保存的 Markdown，
可以交给模型读一遍，抽成 wiki 页面：

```bash
sift ingest --dry-run              # 列出会摄入哪些原文，不调模型
sift ingest                        # 摄入 raw/ 下四个资料目录的全部 Markdown
sift ingest raw/articles/xxx.md    # 只摄入一篇
sift ingest --force                # 内容没变也重跑
```

- 只认 Markdown；`raw/sessions/` 和 `raw/todo/` 不参与（它们走 `digest → compile`）；
- 一次最多新建 3 页、更新 5 页；没有可复用信息就返回空结果；
- `sources` 写原文相对路径（如 `raw/articles/xxx.md`），可追溯；
- 每篇原文的 hash 记在 `wiki/.state.json`，没改过就跳过；
- 原文只读：`sift ingest` 从不修改、移动或删除 `raw/` 里的文件。

## 检查（sift wiki lint）

`doctor` 检查环境，`wiki lint` 检查页面本身：

```bash
sift wiki lint              # 报告写到 outputs/lint.md
sift wiki lint --dry-run    # 只打印，不写盘
sift wiki lint --json       # 给脚本 / CI 用
sift wiki lint --strict     # 有警告也返回非零退出码
```

- **错误**：frontmatter 缺 `title` / `type` / `updated`，或 `type` 不在四种页面里；
- **警告**：悬空双链、重复标题、`sources` 为空、文件名不规范、wiki 下放错目录；
- **提示**：孤岛页、超过 180 天没更新；
- 有错误时退出码为 1，可直接接进 git hook 或 CI。

## 接入 agent（MCP）

`wiki/` 编译页可以只读地暴露成 MCP 服务 `chatsift-wiki`，Claude Code、Codex、OpenCode、Gemini CLI 都能直接检索：

```bash
sift mcp install                 # 合并进四家的 MCP 配置（写前备份）
sift mcp install --dry-run       # 只看看会改哪些文件
sift mcp install --agent codex --agent gemini   # 只配某几家
sift mcp install --remove        # 只删自己的条目，第三方配置保留
sift mcp print                   # 不写盘，直接打印配置片段
```

装完重启 agent 即生效。服务是**只读**的：不写笔记、不调模型，「沉淀」仍走 `digest → compile`。

| 工具 | 作用 |
|------|------|
| `wiki_search` | 关键词 / 标签 / 类型检索，返回相对路径、标签、更新日期与命中片段 |
| `wiki_read` | 读整页 Markdown，路径支持 `concepts/x.md`、`x`、`[[x]]` |
| `wiki_list` | 列出全部页面，可按 concept / entity / skill / synthesis 或标签过滤 |
| `wiki_links` | 出链、反链与来源日页，顺着知识脉络扩展 |
| `wiki_recent` | 最近 N 天更新的页面 |

默认用 stdio（agent 自己拉起进程，零运维）。需要远程或多客户端共享时再起 HTTP：

```bash
sift mcp serve --transport http --port 8765                     # → http://127.0.0.1:8765/mcp
sift mcp install --transport http --url http://127.0.0.1:8765/mcp
```

HTTP 默认只绑 `127.0.0.1`：服务只读但没有鉴权，不要直接暴露到公网。所有 MCP 配置写前都会备份到同目录 `.codex-backups/`，`sift doctor` 会显示各 agent 的注册状态。

### 让 agent「想得起」查 wiki（skill）

光注册 MCP 还不够：模型不一定知道什么时候该调这些工具。`sift setup-skills` 会一并装上 `sift-wiki-lookup`，
它的 `description` 写明「回答技术问题、排查报错、给配置前先检索 SiftWiki」，正文则规定「第一步必须调 `wiki_search`」：

- skill 是提示词，不是硬触发；命中与否仍由模型判断，但比 MCP 工具描述更容易被想起；
- `description` 写「什么时候用」，`when_to_use` 补触发短语（Claude Code 会把两者拼进技能清单）；
- `allowed-tools` 预授权了五个 wiki 工具，Claude Code 不会为每次检索弹权限确认（其余 agent 忽略该字段）；
- 要求 100% 必触发时只能用 hook 注入上下文，skill 做不到。

想覆盖更多场景，直接改 `src/chatsift/skills/sift-wiki-lookup/SKILL.md` 的 `description` 再跑一次 `sift setup-skills`。

## 可视化 Wiki

`wiki/` 提供两种看法：库内一张 Obsidian / GitHub 直接渲染的结构图，库外一个可搜索、可点开的交互式网页。两者共用同一套关系数据，不调模型、不引入向量库。

### 先补「边」

页面之间的边来自三种可解释的关系：

| 边 | 来源 | 权重 |
| --- | --- | --- |
| 双链 | 正文里的 `[[页面]]` | 6 |
| 同标签 | frontmatter `tags` 交集 | 每个 3 |
| 同来源 | 同一篇来源页（`wiki/sources/<日期>.md`） | 2（只作加分） |

```bash
sift wiki link --dry-run   # 先看会改哪些页
sift wiki link             # 写入「相关页面」标记块（写前备份，最多留 20 份）
sift wiki link --remove    # 只删自动写的块，手工内容保留
```

- 只维护 `<!-- sift:related:start -->` / `<!-- sift:related:end -->` 之间的内容，带标记块之外的文字一律不碰；
- 页面里已有手工写的 `## 相关页面`（没有标记块）时整页跳过，不会被覆盖；
- 幂等：没有变化就不写盘；`sift compile` 收尾会自动跑一遍，编译后关系不会丢。

### 库内：`wiki/map.md`

```bash
sift wiki map              # Mermaid 结构图 + 按标签 + 孤岛页面
sift wiki map --dry-run    # 只打印
sift wiki map --output /tmp/map.md
```

- Mermaid `flowchart` 按概念 / 实体 / 技能 / 合成分组，显式双链画线，Obsidian 阅读视图和 GitHub 都能直接渲染；
- 标签 → 页面清单，方便从标签侧浏览；
- 单独列出「孤岛页面」，提醒哪些页还没有任何关系；
- `sift compile` 每次写盘后自动重写，`sift doctor` 会检查它是否存在、关系块是否落后。

### 库外：`sift wiki serve`

```bash
sift wiki serve                  # http://127.0.0.1:8766/（端口读 SIFT_WEB_PORT）
sift wiki serve --port 8800 --no-open
```

- 端口默认 8766，可以在 `~/.config/chatsift/.env` 里设 `SIFT_WEB_PORT`，或在交互界面「设置 → Web 端口」里改；
- 单文件网页，零前端依赖、离线可用：canvas 力导向图，节点按类型着色、按度数变大；
- 双链 / 同标签 / 同来源三类边可单独开关；
- 搜索标题 / 标签 / 路径，按类型和标签筛选，拖拽、滚轮缩放、点击节点读整页原文，`[[双链]]` 可继续跳转；
- 端点只有三个：`/`（页面）、`/api/graph`（实时图数据）、`/api/page?path=`（单页原文），只读且只接受索引里真实存在的路径；
- 默认只绑 `127.0.0.1`，端口被占用会自动往后找；`--no-open` 不自动开浏览器。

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

## 命令参考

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

## 补跑历史日期

某天漏了，或者想把旧格式的笔记重跑成 schema 2：

1. 从会话记录里提取「用户输入 + 助手文字回复」，丢弃工具调用与工具输出；
2. 用 `sift prompt --date <那一天> --source <来源>` 渲染当天的提示词；
3. 把素材拼在提示词后面交给 agent，生成完成后 Stop hook 会自动覆盖同名笔记。

> 素材体量请控制在 **10 万字符以内**：保留用户原话，助手回复可以截到 500 字/条。实测超过 15 万字符时，模型容易在超时前生成不完。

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

## 开发

```bash
uv run pytest                 # 单元测试
./scripts/test-hook.sh        # 一键自检：核心链路走一遍，用临时库，不碰真实配置
./scripts/test-install.sh     # 安装脚本自检：装到临时目录，不碰真实 ~/.local
uv build                      # 打包，验证 skill 资产是否随 wheel 一起发布
```

目录结构：

```text
src/chatsift/
├── cli.py            # 命令入口：summarize / prompt / hook / setup-* / skills / parse / doctor / ui
├── config.py         # 唯一读配置的地方：环境变量 / 项目 .env / ~/.config/chatsift/.env
├── schemas.py        # 数据契约（schema 2 的八个板块）
├── hook.py           # 识别总结、提取文本、补齐 frontmatter
├── hook_setup.py     # hook 合并写入（备份 + 幂等）
├── skills.py         # skill 加载 / 片段展开 / 渲染 / 安装
├── parse.py          # 笔记 → 结构化对象
├── collect.py        # 从会话文件按日期提取素材（仅「立即总结」用）
├── summarize.py      # 立即总结：读素材 → 调 agent → 校验 → 写笔记
├── digest.py         # 多来源汇总 → wiki/sources + raw/todo
├── compile.py        # 来源页 → 概念 / 实体 / 技能 / 合成页
├── ingest.py         # raw/ 原文 → wiki 页面
├── vault.py          # 每日笔记 / 汇总 / 编译页的路径与写入
├── kb.py             # 建标准知识库、迁移旧布局、生成索引与图谱
├── setup.py          # 一键配置（建库 + hook + skill + 体检）
├── api.py            # OpenAI 兼容接口：配置读取、/models 拉取、连接测试
├── mcp_server.py     # chatsift-wiki MCP 服务（只读）
├── mcp_install.py    # 把 MCP 注册进各 agent
├── wiki_index.py     # wiki 页面索引与关系
├── wiki_link.py      # 「相关页面」关系块
├── wiki_map.py       # wiki/map.md
├── wiki_view.py      # sift wiki serve 本地网页
├── lint.py           # sift wiki lint
├── progress.py       # 终端进度：阶段日志 + 原地刷新的转圈
├── status.py         # 体检：只读检查库路径 / agent / hook / skill / 接口
├── tui.py            # 交互式界面（方向键菜单，非 TTY 退化为编号）
└── skills/           # 提示词资产（见上一节）
```

`tests/test_contract.py` 校验片段标题与 `schemas.SECTION_FIELDS` 完全一致，防止提示词和解析器各改一半。

## Roadmap

- [x] hook 驱动、agent 自总结
- [x] 提示词 skill 化（入口 + 片段）
- [x] schema 2 结构化输出 + `sift parse`
- [x] 交互式界面 + `sift doctor` 体检
- [x] `sift summarize`：终端里直接调 agent 跑完并写笔记（带进度）
- [x] 笔记按日期分文件夹（新布局 `raw/sessions/<日期>/<来源>.md`，旧布局 `Daily/<日期>/<来源>.md`）+ `sift migrate` 迁移扁平命名
- [x] OpenAI 兼容模型配置：地址 / Key / 自动拉取模型列表并选择 / 保存后测试连接
- [x] `sift mcp`：把 `wiki/` 以只读 MCP 服务接入 Claude Code / Codex / OpenCode / Gemini
- [x] 标准 LLM Wiki 布局：`raw/` → `wiki/`（concepts / entities / skills / synthesis）+ `outputs/`
- [x] `sift ingest`：把 `raw/` 的 Markdown 摄入成 wiki 页面
- [x] `sift wiki lint`：静态检查并输出 `outputs/lint.md`
- [x] 多来源同日汇总：`sift digest` 合并成来源页与待办
- [ ] `sift index`：扫每日笔记（`raw/sessions/` 或 `Daily/`）建问答与技能索引，支持关键词 / 标签检索
- [ ] 更多来源：Cursor

## 常见问题

**会不会重复写？**
同一天同一来源覆盖写入，后写生效。路径是 `raw/sessions/<日期>/<来源>.md`（旧布局
`Daily/<日期>/<来源>.md`），所以同一天多个 agent 各写各的文件，不会互相覆盖。

**旧版笔记会被自动搬走吗？**
不会自动动你的文件。扁平命名搬进日期文件夹用 `sift migrate --dry-run` 先看清单；从旧布局
（`Daily/` + `SiftWiki/`）升级到标准知识库用 `sift init --migrate --dry-run`。确认后去掉
`--dry-run` 再执行，目标已存在时会保留旧文件不覆盖。

**每条回复都会触发吗？会不会刷屏？**
会触发，但不是总结就静默退出（stdout 保持空，不干扰 agent）。判断依据是 `date:` frontmatter + 板块标题。

**需要额外配置 API Key 吗？**
当天总结不需要。总结用的是 agent 自己的模型，`sift summarize` 只是把提示词交给
`claude` / `codex` / `opencode` / `gemini` 命令行，用的还是你已登录的凭据。
只有「汇总当天」「编译 Wiki」「摄入 raw/」会调用你在 `sift model` 里配置的
OpenAI 兼容接口，那三项需要地址 / Key / 模型。

**「总结今天」跑很久是什么情况？**
素材大、输出长，几分钟是正常的（实测 4.5 万字符素材约 80 秒）。默认超时 900 秒，可用 `--timeout` 调；
超时会把子进程杀掉，不会写出半成品笔记。

**立即总结会不会把刚写的笔记又读进去？**
不会。`codex exec` 用 `--ephemeral`，不落自己的会话文件；`opencode` 的总结会话标题固定为
`sift-summarize`，采集时跳过；`gemini` 的提示词末尾带内部标记，采集时整段跳过。
再按时段与消息 id 去重，重复跑结果稳定。

**一个来源都没检测到 / 提示「没有找到 claude 命令」？**
界面只会列出装了命令行的 agent。装好 `claude`、`codex`、`opencode` 或 `gemini` 后重开 `sift`；
不装也能用「生成提示词」把提示词复制到任意 agent 里自己粘。

**全局安装后 `sift doctor` 说「项目地址未设置」？**
配置只从项目 `.env` 和 `~/.config/chatsift/.env` 读，不读当前目录的 `.env`。
最快的方式是跑 `sift` → 「设置」→「笔记库路径」，填一个路径就会写进用户级配置（写前自动备份）；
也可以直接 `sift init --home <项目目录>`，它会写 `SIFT_HOME`。

**改了库路径，但好像没生效？**
环境变量优先级最高。如果你在 shell 里 `export SIFT_HOME=...` 或 `export SIFT_VAULT=...` 了，
那个值会盖过配置文件；`sift` 的设置页会显示当前值「来自哪儿」，来自「环境变量」时就说明是这种情况。

**配了大模型接口，为什么当天总结还是 claude / codex / opencode / gemini 做的？**
因为当天总结刻意交给 agent 自己做：它上下文最全，也不额外花钱。你配的接口用于
`digest`（汇总多来源）/ `compile`（编译 wiki）/ `ingest`（摄入 raw/）这三条链路。
也可以不走界面，直接存配置：

```bash
sift model set --base-url https://api.openai.com/v1 --api-key sk-... # 会拉列表让你选模型，保存后自动测试
sift model test   # 用已保存的配置再测一次连接（失败退出码非 0）
sift model list   # 只看有哪些模型
sift model        # 看当前配置（Key 只显示头尾）
sift model clear  # 删掉这三项
```

**笔记必须放 iCloud 里的 Obsidian 库吗？**
不必。`sift init --home <项目地址>` 会把知识库建在 `<项目地址>/chatsift-knowledge/`，
也可以用 `SIFT_KB_DIR` 直接指向任意目录；只要 Obsidian 能打开它即可。

**Codex 那边没反应？**
先确认在 `/hooks` 界面信任了 sift hook —— Codex 的信任是人工的。

**OpenCode 那边没反应？**
确认 `~/.config/opencode/plugins/chatsift-hook.js` 存在且 `sift doctor` 显示已配置；
插件在每轮 `session.idle` 时调用 `sift hook`，标题以 `sift-summarize` 开头的会跳过（避免自我污染）。

**Gemini CLI 那边没反应？**
确认 `~/.gemini/settings.json` 的 `hooks.AfterAgent` 里有 sift 条目（`sift doctor` 会检查）；
Gemini 的 hook 超时单位是毫秒，默认给了 60 秒。若 CLI 本身报账号/客户端错误，hook 自然也不会触发。

## 文档

更细的设计文档（架构、数据源调研、决策记录、开发日志）是作者自己的 Obsidian 笔记，不随仓库发布；仓库内的 `README.md` 与各模块 docstring 是公开契约。

## License

[MIT](LICENSE) © 2026 Leianhua
