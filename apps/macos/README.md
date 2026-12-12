# ChatSift for macOS

原生 SwiftUI 客户端：窗口 + 菜单栏常驻，业务全部交给 `sift` 命令行，不重复实现总结 / 编译 / 体检逻辑。

## 能做什么

| 页面 | 内容 |
| --- | --- |
| 总览 | 知识库路径、今日各来源笔记、笔记总数、各来源最近一篇、快捷一条龙 |
| 总结 | 选来源 / 日期 / 模型，跑 `sift summarize`，日志实时滚动，可中断 |
| 图谱 | 拉起 `sift wiki serve --no-open`，内嵌 WKWebView 看图谱，可停止 / 外部浏览器打开 |
| 体检 | 跑 `sift doctor`，直接给出 `sift setup` / `setup-hooks` / `setup-skills` 修复入口 |
| 设置 | sift 路径探测与手动指定、SIFT_HOME 覆盖、默认来源、图谱端口、只读环境视图 |

菜单栏：一键总结今天、体检、打开今日目录 / 今日笔记 / 知识库、启停图谱、退出。

## 构建与运行

```bash
cd apps/macos
./scripts/build-app.sh            # 默认 release，产出 dist/ChatSift.app
open dist/ChatSift.app
```

调试版：`./scripts/build-app.sh debug`；只想编译：`swift build`。

要求 macOS 14+、Xcode 命令行工具（Swift 6）。构建脚本会用 ad-hoc 签名，不需要开发者证书；沙箱环境里签名失败会自动跳过，仍可运行。

## 无界面自检

```bash
CHATSIFT_SELFCHECK=1 dist/ChatSift.app/Contents/MacOS/ChatSift
```

打印探测到的 `sift` 路径、`SIFT_HOME` / `SIFT_VAULT`、解析出的知识库与笔记计数，用来判断「找不到 sift」「知识库为空」这类问题，不启动 GUI。

## 设计约定

- **只包装 CLI**：任何写盘、调模型、建库的动作都走 `sift` 子进程，app 里不做业务实现；改逻辑只改 Python 一处。
- **不改用户配置**：`SIFT_HOME` 覆盖只作为环境变量传给子进程，不会改写 `~/.config/chatsift/.env`。
- **读操作走原生**：知识库扫描（今日笔记、最近笔记、计数）用 FileManager 直接读，启动即渲染，不等待子进程。
- **进程生命周期**：图谱服务随页面退出而停止；退出 app 时终止所有子进程。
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

## 已知限制

- 只支持 macOS 14 及以上；未做 Universal 双架构打包（默认本机架构）。
- 尚未接入「模型接口配置」的图形化编辑，仍用 `sift model set`。
- 未做 App Store 沙箱化，因为需要 `Process` 执行 `sift`。
