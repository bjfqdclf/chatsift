# 知识库与 Wiki

[返回首页](../README.md)

## 知识库结构（LLM Wiki）

`sift init` 按 LLM Wiki 的标准布局建库：`raw/` 人类所有、`wiki/` 由 LLM 维护、
`outputs/` 放检查结果。三层所有权写死在文档和 `AGENTS.md` 里，agent 不该越界。

```text
<项目地址>/
└── chatsift-knowledge/            # 独立 Obsidian 库
    ├── raw/                       # 原始资料、每日总结与待办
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
