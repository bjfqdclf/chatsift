# 开发指南

[返回首页](../README.md)

## 本地开发

在仓库根目录运行 `uv sync`，再用 `uv run sift` 启动交互界面。

```bash
uv run pytest                 # 单元测试
./scripts/test-hook.sh        # 一键自检：核心链路走一遍，用临时库，不碰真实配置
./scripts/test-install.sh     # 安装脚本自检：装到临时目录，不碰真实 ~/.local
uv build                      # 打包，验证 skill 资产是否随 wheel 一起发布
```

目录结构：

```text
apps/macos/           # 原生 SwiftUI 客户端（窗口 + 菜单栏，包装 sift 命令）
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

## macOS 客户端

原生 SwiftUI 客户端在 `apps/macos/`，只包装 `sift` 命令，不复制业务逻辑。要求 macOS 14+ 与 Xcode 命令行工具（Swift 6）。

```bash
cd apps/macos
./scripts/build-app.sh                  # 产出 dist/ChatSift.app（ad-hoc 签名）
CHATSIFT_SELFCHECK=1 dist/ChatSift.app/Contents/MacOS/ChatSift   # 配置 / 路径自检
CHATSIFT_SMOKE=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # 真跑一次 sift doctor，验证子进程链路
CHATSIFT_PLAN=1 dist/ChatSift.app/Contents/MacOS/ChatSift        # 打印总结页流水线会执行的命令
CHATSIFT_MODEL=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # 在隔离 XDG 目录验证 model set / clear
```

细节见 [`apps/macos/README.md`](../apps/macos/README.md)。

## 开发日志

每个版本一个文件，写在 `docs/devlog/v<版本>.md`（例如 `docs/devlog/v1.0.0.md`），整版按时间顺序追加记录：做了什么、为什么、涉及的文件与命令、遗留待办。约定细节见根目录 `AGENTS.md`。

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
