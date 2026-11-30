# ChatSift（筛知）

把每天和 AI 工具的对话，沉淀成 Obsidian 笔记。

不扫盘、不 load 会话文件——借各 agent 工具的 hooks，用提示词让 agent **自己总结当天内容**，chatsift 只负责把总结写入同一个 Obsidian 库。

## 原理

```text
用户在 agent 里说「总结今天」（提示词来自 sift prompt）
        ↓
agent 输出结构化总结（八板块 + YAML frontmatter，schema 2）
        ↓  Stop hook 触发
sift hook 捕获总结 → 写入 Obsidian Daily/YYYY-MM-DD-<来源>.md
```

## 使用

```bash
uv sync

# 指定笔记输出的 Obsidian 库（或写入 .env，见 .env.example）
export SIFT_VAULT="/path/to/your/obsidian/vault"

# 1. 生成「总结今天」提示词，粘贴给 agent
uv run sift prompt --source claude --date 2026-11-30

# 2. 把 sift hook 配置为 agent 的 Stop hook，捕获总结并写入 Obsidian
uv run sift setup-hooks
```

## 结构化输出（schema 2）

总结不是给人看的散文，而是**可解析的当日数据**：固定八个板块，一行一条，字段用全角竖线 `｜` 分隔。

| 板块 | 字段 | 用途 |
|------|------|------|
| 今日完成 | 完成 / 产出 / 验证 | 当天做完的事 |
| 问题与答案 | 问 / 答 / 依据 / 标签 | 知识库最小单元 |
| 学到的知识点 | 概念 / 解释 / 例 | 概念沉淀 |
| 技能与套路 | 技能 / 适用 / 步骤 / 产出 | 可复用流程 |
| 代码 / 命令 / 配置 | 用途 / 位置 + 围栏代码块 | 逐字保留的原文 |
| 结论与决策 | 决策 / 原因 / 影响 | 定下来的事 |
| 待办 | `[ ] 事项｜来源｜优先级` | Obsidian 任务格式，可勾选 |
| 未解决 / 待确认 | 问题 / 卡点 / 下一步 | 只有问题、没有答案 |

frontmatter 额外提供 `schema`、`kind`、`tags`、`projects`，Obsidian 里可直接用 Dataview 做聚合。

```bash
# 把笔记解析回结构化数据（建索引、检索、生成待办都能用）
uv run sift parse --date 2026-12-01 --source claude        # 摘要视图
uv run sift parse --date 2026-12-01 --source claude --json # 完整 JSON
uv run sift parse path/to/note.md --json | jq '.qa'
```

## 提示词即 skill

提示词不是散落的 `.md`，而是按 skill 组织，便于升级与拆解：

```text
src/chatsift/skills/sift-daily-summary/
├── SKILL.md                        # 入口：frontmatter + 流程，用 {{include 相对路径}} 组合片段
└── fragments/
    ├── rules.md                    # 通用规则（时区、不编造、语言、代码逐字、字段分隔约定）
    ├── output.md                   # 输出契约（frontmatter、标题唯一、字段写法）
    └── sections/
        ├── 01-done.md              # 今日完成
        ├── 02-qa.md                # 问题与答案
        ├── 03-knowledge.md         # 学到的知识点
        ├── 04-skills.md            # 技能与套路
        ├── 05-code.md              # 代码 / 命令 / 配置
        ├── 06-decisions.md         # 结论与决策
        ├── 07-todos.md             # 待办
        └── 08-pending.md           # 未解决 / 待确认
```

改一个板块只改对应片段；要加板块就新建片段并在 `SKILL.md` 里 `{{include}}` 一行。片段只能引用 skill 目录内的文件，越界或循环引用会直接报错。

```bash
# 查看内置 skill
uv run sift skills list
uv run sift skills show sift-daily-summary

# 渲染成提示词（粘贴模式：日期/来源替换成具体值）
uv run sift prompt --source claude --date 2026-11-30

# 安装成 agent 可直接调用的 skill（安装模式：日期/来源保留为「今天」「本来源名」）
uv run sift setup-skills --dry-run
uv run sift setup-skills
```

安装后即可在 agent 里用 `/sift-daily-summary` 触发当天总结，不用再手动粘提示词。

### 接入 hook（一键配置）

```bash
# 预览将写入的配置（不写盘）
uv run sift setup-hooks --dry-run

# 一键把 sift hook 配置到 Claude Code + Codex 的 Stop hook（自动合并，不覆盖已有配置，写前自动备份）
uv run sift setup-hooks

# 只配置某个 agent / 移除
uv run sift setup-hooks --claude
uv run sift setup-hooks --remove
```

`sift setup-hooks` 会：
- 把 `sift hook` 追加到 `~/.claude/settings.json` 和 `~/.codex/hooks.json` 的 `Stop` 事件，保留已有 hook。
- 写盘前备份原文件到同目录 `.codex-backups/`（保留最近 20 份）。

> 注意：Codex 的 hook 有信任机制，写入后需在下次启动 `codex` 时于 `/hooks` 界面信任 sift hook 才会执行。

`sift hook` 只在收到「当日总结」（含 `date:` frontmatter 与五板块标题之一）时才写入，其余回复静默跳过。

## 测试

```bash
# 一键自检：从头跑一遍核心流程（用临时库，不碰真实库/配置）
./scripts/test-hook.sh

# 只跑单元测试
uv run pytest
```

## 文档

项目文档放在 Obsidian 库中（本仓库之外），入口见 `<SIFT_VAULT>/00-项目总览.md`，含架构设计、数据源调研与开发计划。
