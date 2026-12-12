# ChatSift for macOS

原生 SwiftUI 客户端：窗口 + 菜单栏常驻，业务全部交给 `sift` 命令行，不重复实现总结 / 编译 / 体检逻辑。

下载安装包：[ChatSift-1.0.0.dmg](https://github.com/bjfqdclf/chatsift/releases/latest)（约 0.6 MB，ad-hoc 签名，首次打开需右键 →「打开」或 `xattr -dr com.apple.quarantine /Applications/ChatSift.app`）。

## 能做什么

| 页面 | 内容 |
| --- | --- |
| 总览 | 今日完成度 / 笔记总数 / 最近一份三块统计，今日各来源列表，流水线（汇总 → 编译 → 图谱），知识库，最近一篇 |
| 总结 | 先选日期，再**多选来源**（胶囊开关 / 全选 / 清空），模型可留空；流水线分三步（总结 → 合并汇总 → 编译 Wiki），每步可单独跑，也可一键跑完，队列显示第 n/m 步 |
| 活动 | 当前任务的阶段进度 + 已用时间 + 中断，完整日志，最近 20 次运行的历史与输出尾部 |
| 图谱 | 拉起 `sift wiki serve --no-open`，内嵌 WKWebView 看图谱，可停止 / 外部浏览器打开 |
| 体检 | 跑 `sift doctor`，把输出解析成通过 / 提醒 / 失败三组结果，附 `setup` / `setup-hooks` / `setup-skills` 修复入口与原始输出开关 |
| 设置 | 原生分组表单：sift 路径探测、**接入模型（地址 / API Key / 模型名，可编辑、拉列表、保存并测试、清除）**、SIFT_HOME 覆盖、默认来源、图谱端口、只读环境视图 |

菜单栏：实时状态（正在跑 / 图谱运行中 / 今日日期）、总结今天、中断、体检、打开今日目录 / 今日笔记 / 知识库、启停图谱、退出。

## 进度与中断

- 长任务的阶段是显式渲染的：`summarize` 为 读素材 → 拼提示词 → 跑 agent → 写笔记，`digest` / `compile` / `ingest` / `setup` 各有自己的阶段；匹配不到阶段时退化为转圈 + 已用时间 + 最后一行输出，不做假百分比。
- 中断作用于**整棵进程树**：`sift` 会再拉起 agent 子进程，所以先对父进程和所有子孙发 SIGINT，2.5 秒未退出升级 SIGTERM，再 5 秒 SIGKILL；中断后该次运行在历史里标记为「已中断」。
- 流水线（总结页）：步骤摊平成命令后**串行入队**，总结一步按「每个来源一条」展开；某一步退出码非 0 或被中断，剩余步骤直接跳过并在日志里说明原因，不会静默继续。多选来源的顺序按 `AgentSource.allCases`，不随 Set 哈希漂移。
- 接入模型（设置页）：地址 / Key / 模型名三项直接编辑，保存交给 `sift model set`（先备份 `.env`、写 0600、再真调一次对话接口）；Key 通过**子进程环境变量**传入，不出现在命令行参数里，界面上默认打码。
- 快捷键：`⌘.` 中断当前任务，`⌘1`–`⌘5` 切换页面。

## 构建与运行

```bash
cd apps/macos
./scripts/build-app.sh            # 默认 release，产出 dist/ChatSift.app
open dist/ChatSift.app
```

调试版：`./scripts/build-app.sh debug`；只想编译：`swift build`。

打包 DMG：

```bash
./scripts/build-dmg.sh            # 产出 dist/ChatSift-<版本>.dmg，末尾打印体积与 SHA-256
```

镜像里放了 `ChatSift.app`、`安装说明.txt`，正常桌面会话下还会带一个 `Applications` 快捷方式（沙箱没有 DiskArbitration，会自动降级成 `makehybrid` 路径，此时没有快捷方式）。版本号取自 `Resources/Info.plist` 的 `CFBundleShortVersionString`。

要求 macOS 14+、Xcode 命令行工具（Swift 6）。构建脚本会用 ad-hoc 签名，不需要开发者证书；沙箱环境里签名失败会自动跳过，仍可运行。

## 发布

1. 改版本号：`Resources/Info.plist` 的 `CFBundleShortVersionString`（目前 1.0.0）。
2. 写一版说明：`docs/release/v<版本>.md`。
3. 打包并上传：

```bash
./scripts/build-dmg.sh release
gh release create v1.0.0 "dist/ChatSift-1.0.0.dmg" \
  --title "ChatSift 1.0.0" \
  --notes-file ../../docs/release/v1.0.0.md
```

`dist/` 在 `.gitignore` 里，DMG 不进仓库，只挂在 release 附件上。

## 无界面自检

```bash
CHATSIFT_SELFCHECK=1 dist/ChatSift.app/Contents/MacOS/ChatSift   # 配置与路径
CHATSIFT_SMOKE=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # 真跑一次 sift doctor
CHATSIFT_PLAN=1 dist/ChatSift.app/Contents/MacOS/ChatSift        # 打印流水线会执行的命令
CHATSIFT_MODEL=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # 在隔离目录验证 model set/clear
```

`SELFCHECK` 打印探测到的 `sift` 路径、`SIFT_HOME` / `SIFT_VAULT`、知识库与笔记计数；`SMOKE` 会真的启动子进程跑 `sift doctor`，打印退出码和解析出的检查项，用来验证「子进程 + 流式输出 + 结果解析」整条链路。两者都不启动 GUI。

## 设计约定

- **只包装 CLI**：任何写盘、调模型、建库的动作都走 `sift` 子进程，app 里不做业务实现；改逻辑只改 Python 一处。
- **不改用户配置**：`SIFT_HOME` 覆盖只作为环境变量传给子进程，不会改写 `~/.config/chatsift/.env`。
- **读操作走原生**：知识库扫描（今日笔记、最近笔记、计数）用 FileManager 直接读，启动即渲染，不等待子进程。
- **进程生命周期**：图谱服务随页面退出而停止；退出 app 时终止所有子进程（含 agent 孙进程）。
- **ATS**：`Info.plist` 只放开 `NSAllowsLocalNetworking`，用于加载本机图谱服务。

## 目录

```text
apps/macos/
├── Package.swift
├── Resources/Info.plist
├── scripts/build-app.sh
└── Sources/ChatSift/
    ├── ChatSiftApp.swift        # @main：WindowGroup + MenuBarExtra + 菜单命令
    ├── AppModel.swift           # 状态、设置持久化、子进程调度、图谱生命周期
    ├── Support/
    │   ├── SiftEnvironment.swift  # 来源枚举、.env 解析、sift 定位、日期
    │   ├── VaultScanner.swift     # 知识库扫描（今日 / 最近 / 计数）
    │   ├── SiftRunner.swift       # Process + Pipe，输出流式回调
    │   └── SelfCheck.swift        # 无 GUI 自检
    └── Views/                     # 总览 / 总结 / 图谱 / 体检 / 设置 / 菜单栏 / 日志
```

## 设计约定

界面按 [emilkowalski/skills](https://github.com/emilkowalski/skills) 的 `apple-design` + `emil-design-eng` 重做过一轮，规则集中在 `Design/DesignSystem.swift`，新页面只从那里取令牌：

- **材质分层**：侧边栏 `.ultraThinMaterial`，内容区窗口背景，卡片半透明 + 柔和阴影 + 极轻描边，不用重边框分区。
- **反馈优先**：所有可点元素用 `PressableStyle`，按下立即 `scale(0.97)`（120ms ease-out），悬浮只改背景不改布局。
- **动效克制**：键盘触发的动作一律不做动画；其余状态变化用临界阻尼弹簧 `response 0.34 / damping 1`，并遵守 `accessibilityReduceMotion`。
- **排版**：系统字体；大字收紧字距（`tracking(-0.7)`），正文接近 0；数字等宽；层级靠字重 + 字号 + 留白，而不是彩色块。
- **颜色语义**：绿 / 橙 / 红只出现在 `StatusDot`，文字永远是 primary / secondary / tertiary。
- **留白尺度**：4 / 8 / 12 / 16 / 24 / 32，卡片内边距统一 16。

改界面时先看 `DesignSystem.swift`，不要在页面里写魔法数字。

## 已知限制

- 只支持 macOS 14 及以上；未做 Universal 双架构打包（默认本机架构）。
- 尚未接入「模型接口配置」的图形化编辑，仍用 `sift model set`。
- 未做 App Store 沙箱化，因为需要 `Process` 执行 `sift`。
