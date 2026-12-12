# 安装与配置

[返回首页](../README.md)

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

在源码目录中，`./scripts/install.sh` 会拉取最新代码、安装全局命令并校验版本。

| 场景 | 命令 |
|------|------|
| 安装 / 更新 | `./scripts/install.sh` |
| 正在改代码，不想被 pull 覆盖 | `./scripts/install.sh --no-pull` |
| 只想要仓库环境（不装全局） | `uv sync` + `uv run sift ...` |
| 卸载 | `uv tool uninstall chatsift` |

> 脚本按「总是拉最新」设计：工作区有未提交改动会直接停下并列出文件，不会悄悄合并。
> `uv` 的默认 `~/.local/bin` 通常在 PATH 里；不在的话把
> `export PATH="$HOME/.local/bin:$PATH"` 加进 `~/.zshrc`（脚本也会提示）。

## 一键配置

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

## 手动配置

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

## 支持的工具

| 工具 | hook | skill | 状态 |
|------|------|-------|------|
| Claude Code | `~/.claude/settings.json` | `~/.claude/skills/` | ✅ 已验证 |
| Codex | `~/.codex/hooks.json` | `~/.codex/skills/` | ✅ 已验证（需手动信任 hook） |
| OpenCode | `~/.config/opencode/plugins/chatsift-hook.js` | `~/.config/opencode/skills/` | ✅ 已验证（插件监听 `session.idle`） |
| Gemini CLI | `~/.gemini/settings.json`（`hooks.AfterAgent`） | `~/.gemini/skills/` | ✅ 格式已按 CLI 文档对齐 |
| 其他（Cursor …） | — | — | 计划中，格式识别是通用的 |

## 交互界面设置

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
自己做，配好的模型用于「汇总当天」「编译 Wiki」命令 `sift ingest`这三条链路。

「卸载 sift」只清掉 sift 写进 agent 配置的东西（hook + skill），**不删笔记、不删配置**，
想重新用回来点一次「配置 hook」「配置 skill」即可。要把命令本身也卸掉，它会提示你运行：

```bash
uv tool uninstall chatsift
```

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
只有「汇总当天」「编译 Wiki」命令 `sift ingest`会调用你在 `sift model` 里配置的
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
因为当天总结刻意交给 agent 自己做：调用会使用对应工具的模型额度。你配的接口用于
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
