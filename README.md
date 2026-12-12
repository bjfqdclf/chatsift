<div align="center">

<img src="docs/images/logo.svg" alt="ChatSift Logo" width="112" height="112">

# ChatSift · 筛知

**把每天和 AI 的对话整理成 Obsidian 笔记，让不同日期、不同工具里的经验按主题汇集到 Wiki。**

[![CI](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml/badge.svg)](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

[安装](#安装) · [首次配置](#首次配置) · [日常使用](#日常使用) · [更多文档](#更多文档)

</div>

ChatSift 是一款终端工具，支持 **Claude Code、Codex、OpenCode 和 Gemini CLI**。比如你上午用 Codex 排查了部署故障，下午用 Claude Code 验证了修复方案，晚上就可以把两边的结论和待办整理到一起。下次再遇到同类问题，可以直接从 Wiki 里的主题页回看处理步骤。

**推荐用 CLI 交互界面。** 首次配置和日常使用都只需在终端输入 `sift`。用 ↑ ↓ 选择，按 Enter 确认，按 `q` 退出。

| 交互界面（`sift`） | Wiki 图谱（`sift wiki serve`） |
| --- | --- |
| [![交互界面](docs/images/tui.png)](docs/images/tui.png) | [![Wiki 图谱](docs/images/graph.png)](docs/images/graph.png) |

## 安装

准备好 Python 3.12+、[uv](https://docs.astral.sh/uv/) 和至少一个已登录、可正常对话的 AI 命令行工具。在 macOS 或 Linux 终端运行：

```bash
uv tool install git+https://github.com/bjfqdclf/chatsift
sift
```

如果安装后找不到 `sift`，运行 `uv tool update-shell`，重新打开终端再试。

## 首次配置

1. **选择「一键配置」**。按提示填写项目地址。直接回车会在 `~/chatsift/chatsift-knowledge/` 建库。已有配置时会显示当前知识库路径。
2. **选择要接入的工具**。通常选「自动检测」即可。想让 AI 工具只读检索 Wiki，可以同时注册 `chatsift-wiki` MCP。核对计划后确认，ChatSift 会安装总结提示词（skill）和保存总结的钩子（hook），并自动体检。
3. **按需配置「设置 → 大模型接口」**。想用「一键总结」生成 Wiki，填入 OpenAI 兼容接口地址和 API Key，选择模型并确认连接测试成功。只写每日笔记可以跳过这一步。

使用 Codex 时，需在 Codex 的 `/hooks` 中手动信任 ChatSift hook，才能自动保存会话内生成的总结。随时可以在「设置 → 体检」检查配置。

## 日常使用

每天结束工作时，运行 `sift` 打开主菜单。

### 生成每日笔记和 Wiki（推荐）

1. 选 **「一键总结」**，用空格勾选当天用过的工具，按 Enter 确认，再选择日期。
2. ChatSift 依次调用各工具生成每日笔记，然后合并当天的总结、提取待办，最后按主题生成或更新 Wiki 页面。
3. 选 **「打开 Wiki 图谱」**，在本地网页中点击节点阅读笔记。也可以在 Obsidian 中将 `chatsift-knowledge/` 作为仓库打开。

### 只写每日笔记

选 **「总结今天」**，选择工具，完成后用 **「查看笔记」** 检查结果。想补记之前的对话，选「按日期总结」。

已有每日笔记时，可以直接选「汇总当天」，完成后按提示继续「编译 Wiki」。如果只有编译失败，单独重跑「编译 Wiki」即可。

| 想回看什么 | 在知识库里打开 |
| --- | --- |
| 某个工具当天的问答、命令和决策 | `raw/sessions/<日期>/<来源>.md` |
| 多个工具合并后的当日记录 | `wiki/sources/<日期>.md` |
| 当天提取的待办 | `raw/todo/<日期>.md` |
| 跨日期整理的知识和操作步骤 | `wiki/index.md` |

### 会读取哪些数据

- **从菜单发起总结**会读取所选工具在指定日期的本地会话记录，交给对应工具生成总结，消耗该工具的模型额度。同一天、同一来源再次总结会覆盖原笔记。
- **汇总和编译**会将笔记内容发送到你配置的模型接口，可能产生额外费用。
- **在 AI 会话中使用 `sift-daily-summary`** 时，ChatSift 的 hook 只保存符合格式的总结，不扫描历史会话。普通回复会被跳过。

## 更多文档

- [安装与配置](docs/setup.md) · 源码安装、更新、手动接入、故障排查与卸载
- [知识库与 Wiki](docs/wiki.md) · 目录结构、旧库迁移、导入 Markdown、图谱与 MCP
- [命令参考](docs/cli.md) · 脚本调用、总结格式、解析和自定义提示词
- [开发指南](docs/development.md) · 本地运行、测试和项目结构
- [macOS 客户端](apps/macos/README.md) · 原生 SwiftUI 窗口 + 菜单栏，包装 `sift` 命令（需 macOS 14+）
- [下载 macOS 客户端](https://github.com/bjfqdclf/chatsift/releases/latest) · `ChatSift-1.0.1.dmg`，拖进「应用程序」即可

[MIT](LICENSE) © 2026 Leianhua
