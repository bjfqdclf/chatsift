import AppKit
import Foundation
import SwiftUI

/// 无 GUI 的自检：验证可执行文件定位、配置解析、知识库扫描是否正常。
/// 用法：`CHATSIFT_SELFCHECK=1 ChatSift.app/Contents/MacOS/ChatSift`
enum SelfCheck {
    static func runIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_SELFCHECK"] == "1" else { return false }
        let defaults = UserDefaults.standard
        let manual = defaults.string(forKey: "siftBinaryPath")
        var overrides: [String: String] = [:]
        if let home = defaults.string(forKey: "siftHomeOverride"), !home.isEmpty {
            overrides["SIFT_HOME"] = home
        }
        let env = SiftEnvironment.resolved(overrides: overrides)
        let binary = SiftLocator.detect(manual: manual)
        let snapshot = VaultScanner.scan(env: env)

        let configDirectory = SiftConfigDirectory.current
        print("配置目录    : \(configDirectory.chatsiftDirectory.path)（\(configDirectory.sourceLabel)）")
        print(".env 路径   : \(configDirectory.envFileURL.path)")
        print("通知偏好    : \(configDirectory.notificationsFileURL.path)")
        print("定时摘要    : \(configDirectory.scheduleLastRunURL.path)")
        print("排除规则    : \(configDirectory.exclusionsFileURL.path)")
        if let warning = configDirectory.xdgConfigHomeWarning {
            print("配置提示    : \(warning)")
        }
        print("sift        : \(binary?.path ?? "未找到")")
        print("SIFT_HOME   : \(env["SIFT_HOME"] ?? "—")")
        print("SIFT_VAULT  : \(env["SIFT_VAULT"] ?? "—")")
        print("知识库      : \(snapshot.knowledgeRoot?.path ?? "未解析")")
        print("每日笔记目录: \(snapshot.dailyRoot?.path ?? "未解析")")
        print("失败留档    : \(VaultScanner.runLogPath(env: env)?.path ?? "未解析")")
        print("今天        : \(snapshot.today)")
        print("今日笔记    : \(snapshot.todayNotes.count) 篇 \(snapshot.todayNotes.keys.sorted())")
        print("笔记总数    : \(snapshot.totalNotes)")
        for source in AgentSource.allCases {
            let note = snapshot.latestNote(source)
            print("最近 \(source.rawValue.padding(toLength: 9, withPad: " ", startingAt: 0)): \(note.map { SelfCheck.stamp.string(from: $0.modified) + "  " + $0.url.lastPathComponent } ?? "—")")
        }
        return true
    }

    /// 版本自检：客户端版本来自 Info.plist，CLI 版本真的跑一次 `sift --version`。
    static func runVersionIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_VERSION"] == "1" else { return false }
        let binary = SiftLocator.detect(manual: UserDefaults.standard.string(forKey: "siftBinaryPath"))
        print("客户端  : ChatSift \(BuildInfo.display)")
        print("sift    : \(binary?.path ?? "未找到")")
        print("CLI 版本: \(BuildInfo.siftVersion(at: binary) ?? "未读到")")
        return true
    }

    /// 模型配置自检：在隔离的 XDG 目录里走一遍 `model set` / `model clear`，
    /// 验证「环境变量传 Key → CLI 写 .env（0600、带备份）→ 清除」整条链路，
    /// 不碰用户真实的 ~/.config/chatsift/.env。
    static func runModelIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_MODEL"] == "1" else { return false }
        guard let binary = SiftLocator.detect(manual: nil) else {
            print("找不到 sift 可执行文件")
            return true
        }

        let saved = ModelConfigStore.load()
        print("当前 .env：")
        print("  地址：\(saved.baseURL.isEmpty ? "（未设置）" : saved.baseURL)")
        print("  Key ：\(saved.maskedKey)")
        print("  模型：\(saved.model.isEmpty ? "（未设置）" : saved.model)")

        let temp = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("chatsift-model-selfcheck-\(UUID().uuidString)")
        let configHome = temp.appendingPathComponent("config")
        let envFile = configHome.appendingPathComponent("chatsift/.env")
        defer { try? FileManager.default.removeItem(at: temp) }

        var env = SiftEnvironment.resolved(overrides: [:])
        env["XDG_CONFIG_HOME"] = configHome.path
        env["SIFT_API_BASE_URL"] = "http://127.0.0.1:9/v1"
        env["SIFT_API_KEY"] = "sk-selfcheck-0123456789"
        env["SIFT_API_MODEL"] = "selfcheck-model"
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"

        func runModel(_ arguments: [String]) -> String {
            let proc = Process()
            proc.executableURL = binary
            proc.arguments = arguments
            proc.environment = env
            let pipe = Pipe()
            proc.standardOutput = pipe
            proc.standardError = pipe
            proc.standardInput = FileHandle.nullDevice
            guard (try? proc.run()) != nil else { return "（启动失败）" }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            proc.waitUntilExit()
            print("  exit \(proc.terminationStatus)")
            return String(decoding: data, as: UTF8.self)
        }

        print("隔离目录：\(temp.path)")
        print("model set（跳过连接测试）：")
        print(runModel(["model", "set", "--skip-test", "--model", "selfcheck-model"]))
        if let attrs = try? FileManager.default.attributesOfItem(atPath: envFile.path) {
            let box = (attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
            print("  写入权限：\(String(box, radix: 8))（期望 600）")
            print("  文件存在：是")
        } else {
            print("  文件存在：否 —— 环境变量没有传进去")
        }
        let written = SiftEnvironment.fileValues(at: envFile)
        print("  落盘地址：\(written["SIFT_API_BASE_URL"] ?? "—")")
        print("  落盘 Key ：\(ModelConfig(apiKey: written["SIFT_API_KEY"] ?? "").maskedKey)")
        print("  落盘模型：\(written["SIFT_API_MODEL"] ?? "—")")

        print("model clear：")
        print(runModel(["model", "clear"]))
        let cleared = SiftEnvironment.fileValues(at: envFile)
        print("  剩余接口键：\([ModelConfigStore.baseURLKey, ModelConfigStore.apiKeyKey, ModelConfigStore.modelKey].filter { cleared[$0] != nil })")
        return true
    }

    /// 打印流水线计划：验证「多选来源 + 步骤」展开成命令的顺序与参数。
    static func runPlanIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_PLAN"] == "1" else { return false }
        let date = SiftDate.offset(0)
        let sources = AgentSource.allCases
        let commands = PipelinePlan.commands(
            steps: PipelineStep.allCases,
            date: date,
            sources: sources,
            model: ""
        )
        print("日期：\(SiftDate.day(for: date))")
        print("来源：\(sources.map(\.title).joined(separator: "、"))")
        print("一键展开为 \(commands.count) 条命令：")
        for (index, command) in commands.enumerated() {
            print("  \(index + 1). sift " + command.arguments.joined(separator: " "))
        }
        let single = PipelinePlan.commands(steps: [.digest], date: date, sources: [], model: "")
        print("只跑第 2 步：\(single.map { "sift " + $0.arguments.joined(separator: " ") }.joined())")
        let empty = PipelinePlan.commands(steps: [.summarize], date: date, sources: [], model: "")
        print("没选来源时第 1 步命令数：\(empty.count)")
        return true
    }

    /// 无 GUI 端到端自检：真的跑一次 `sift doctor`，验证子进程、流式输出与结果解析。
    static func runSmokeIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_SMOKE"] == "1" else { return false }
        guard let binary = SiftLocator.detect(manual: nil) else {
            print("找不到 sift 可执行文件")
            return true
        }
        print("跑 \(binary.path) doctor …")
        let proc = Process()
        proc.executableURL = binary
        proc.arguments = ["doctor"]
        var env = SiftEnvironment.resolved(overrides: [:])
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        proc.environment = env
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = pipe
        guard (try? proc.run()) != nil else {
            print("启动失败")
            return true
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()

        let text = String(decoding: data, as: UTF8.self)
        var checks: [DoctorCheck] = []
        for line in text.split(separator: "\n", omittingEmptySubsequences: false).map(String.init) {
            if let (level, title) = DoctorParser.parseHeader(line) {
                checks.append(DoctorCheck(level: level, title: title))
            } else if DoctorParser.isDetail(line), !checks.isEmpty, var last = checks.last {
                let detail = line.trimmingCharacters(in: .whitespaces)
                last.detail = last.detail.isEmpty ? detail : last.detail + " " + detail
                checks[checks.count - 1] = last
            }
        }

        print("退出码：\(proc.terminationStatus)")
        print("解析到 \(checks.count) 条检查：")
        for check in checks {
            let label: String
            switch check.level {
            case .ok: label = "通过"
            case .warn: label = "提醒"
            case .fail: label = "失败"
            }
            let detail = check.detail.isEmpty ? "" : " — \(check.detail)"
            print("  [\(label)] \(check.title)\(detail)")
        }
        return true
    }

    /// CLI 管理自检：只读地查 uv、uv 版本、uv tool 里登记的 chatsift，并打印三条命令。
    /// 用法：`CHATSIFT_CLI=1 ChatSift.app/Contents/MacOS/ChatSift`
    static func runCLIIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_CLI"] == "1" else { return false }
        let uv = CLIManager.locateUV(manual: UserDefaults.standard.string(forKey: "uvBinaryPath"))
        print("uv       : \(uv?.path ?? "未找到")")
        if let uv {
            let version = CLIManager.capture(["--version"], uv: uv)
            print("uv 版本  : \(CLIManager.parseUVVersion(version.text) ?? "未读到")")
            let list = CLIManager.capture(["tool", "list"], uv: uv)
            print("tool 列表: \(list.text.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.joined(separator: " | "))")
            print("记录版本 : \(CLIManager.parseToolVersion(list.text) ?? "未安装")")
        }
        print("sift     : \(SiftLocator.detect(manual: UserDefaults.standard.string(forKey: "siftBinaryPath"))?.path ?? "未找到")")
        for action in CLIAction.allCases {
            print("\(action.title)     : \(CLIManager.commandPreview(CLIManager.arguments(for: action, source: .github)))")
        }

        // 顺便查一次最新 Release（失败就打印原因），验证「版本比对」这条链路。
        let installed = BuildInfo.siftVersion(
            at: SiftLocator.detect(manual: UserDefaults.standard.string(forKey: "siftBinaryPath"))
        )
        let semaphore = DispatchSemaphore(value: 0)
        let box = ResultBox()
        Task {
            box.value = await CLIManager.fetchLatestVersion()
            semaphore.signal()
        }
        _ = semaphore.wait(timeout: .now() + 12)
        switch box.value {
        case let .success(latest):
            print("最新版本 : \(latest)")
            switch CLIManager.updateState(installed: installed, latest: latest) {
            case let .upToDate(version): print("检查结果 : 已是最新（\(version)）")
            case let .outdated(version): print("检查结果 : 可更新到 \(version)")
            case let .failed(reason): print("检查结果 : 无法判断（\(reason)）")
            case .idle, .checking: print("检查结果 : 未完成")
            }
        case let .failure(reason):
            print("最新版本 : 查询失败（\(reason)）")
        case nil:
            print("最新版本 : 查询超时")
        }
        return true
    }

    /// 更新自检：查一次最新 Release，打印客户端 / CLI 的比较结果与一键更新的前置条件。
    /// 用法：`CHATSIFT_UPDATE=1 ChatSift.app/Contents/MacOS/ChatSift`
    static func runUpdateIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_UPDATE"] == "1" else { return false }
        let binary = SiftLocator.detect(manual: UserDefaults.standard.string(forKey: "siftBinaryPath"))
        let cli = BuildInfo.siftVersion(at: binary)
        print("客户端版本: \(BuildInfo.display)")
        print("CLI 版本  : \(cli ?? "未读到")")

        let semaphore = DispatchSemaphore(value: 0)
        let box = ReleaseBox()
        Task {
            box.value = await CLIManager.fetchLatestRelease()
            semaphore.signal()
        }
        _ = semaphore.wait(timeout: .now() + 12)
        switch box.value {
        case let .success(release):
            print("最新版本  : \(release.version)")
            print("DMG 附件  : \(release.dmgURL?.lastPathComponent ?? "无（只能走下载页）")")
            print("Release 页: \(release.pageURL?.absoluteString ?? "—")")
            printState("客户端", CLIManager.updateState(installed: BuildInfo.shortVersion, latest: release.version))
            printState("sift CLI", CLIManager.updateState(installed: cli, latest: release.version))
        case let .failure(reason):
            print("最新版本  : 查询失败（\(reason)）")
        case nil:
            print("最新版本  : 查询超时")
        }

        let target = AppUpdater.installTarget()
        print("安装目标  : \(target.path)")
        print("可原地替换: \(AppUpdater.canReplaceInPlace(target: target) ? "是" : "否（会退回下载页）")")
        print("缓存目录  : \(AppUpdater.updatesDirectory().path)")
        print("更新日志  : \(AppUpdater.logURL.path)")
        let script = AppUpdater.scriptText
        let markers = ["hdiutil attach", "CFBundleShortVersionString", "ditto", "mv \"$TARGET\""]
        print("更新脚本  : \(script.split(separator: "\n").count) 行；关键步骤 \(markers.filter { script.contains($0) }.count)/\(markers.count)")
        let defaults = UserDefaults.standard
        print("跳过的版本: \(defaults.string(forKey: "skippedUpdateVersion") ?? "—")")
        print("已提醒版本: \(defaults.string(forKey: "promptedUpdateVersion") ?? "—")")
        return true
    }

    private static func printState(_ name: String, _ state: VersionCheck) {
        switch state {
        case let .upToDate(version): print("\(name)：已是最新（\(version)）")
        case let .outdated(version): print("\(name)：可更新到 \(version)")
        case let .failed(reason): print("\(name)：无法判断（\(reason)）")
        case .idle, .checking: print("\(name)：未完成")
        }
    }

    /// 更新卡片自检：离屏渲染「有更新 / 下载中 / 失败」三种状态，验证排版不打架。
    /// 用法：`CHATSIFT_UPDATE_UI=1 ChatSift.app/Contents/MacOS/ChatSift`
    @MainActor
    static func runUpdateUIIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_UPDATE_UI"] == "1" else { return false }
        // stdout 是块缓冲的，渲染崩了什么都看不到；打点走 stderr。
        func trace(_ text: String) { FileHandle.standardError.write(Data((text + "\n").utf8)) }
        trace("更新卡片自检：创建模型")
        let model = AppModel()
        model.previewUpdatePrompt()
        let states: [(name: String, phase: AppUpdatePhase)] = [
            ("ready", .idle),
            ("downloading", .downloading),
            ("failed", .failed("下载安装包失败：请求超时")),
        ]
        for state in states {
            trace("更新卡片自检：渲染 \(state.name)")
            model.previewUpdatePrompt(phase: state.phase)
            let renderer = ImageRenderer(content: UpdatePromptView().environmentObject(model))
            renderer.scale = 2
            guard let image = renderer.nsImage,
                  let tiff = image.tiffRepresentation,
                  let bitmap = NSBitmapImageRep(data: tiff),
                  let png = bitmap.representation(using: .png, properties: [:]) else {
                print("\(state.name)：渲染失败")
                continue
            }
            let url = FileManager.default.temporaryDirectory
                .appendingPathComponent("chatsift-update-\(state.name).png")
            do {
                try png.write(to: url)
                print("\(state.name)：\(url.path)（\(Int(image.size.width))×\(Int(image.size.height))）")
            } catch {
                print("\(state.name)：写入失败 \(error.localizedDescription)")
            }
        }
        return true
    }

    /// 布局自检：离屏开一扇窗，把每一页按固定宽度塞进去，打印滚动视图与内容的实际宽度。
    /// 用法：`CHATSIFT_LAYOUT=1 ChatSift.app/Contents/MacOS/ChatSift 1200`
    /// 用来查「页面右侧一大块空白」到底是内容被限宽，还是滚动视图本身没铺满。
    @MainActor
    static func runLayoutIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_LAYOUT"] == "1" else { return false }
        func trace(_ text: String) { FileHandle.standardError.write(Data((text + "\n").utf8)) }
        let width = Double(ProcessInfo.processInfo.environment["CHATSIFT_LAYOUT_WIDTH"] ?? "") ?? 1200
        let height = 800.0
        let model = AppModel()
        let pages: [(String, AnyView)] = [
            ("总结", AnyView(SummarizeView())),
            ("总览", AnyView(DashboardView())),
            ("活动", AnyView(ActivityView())),
            ("CLI", AnyView(CLIView())),
            ("设置", AnyView(SettingsView())),
        ]
        for (name, page) in pages {
            let host = NSHostingView(rootView: page.environmentObject(model))
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                styleMask: [.titled], backing: .buffered, defer: false
            )
            window.contentView = host
            window.layoutIfNeeded()
            host.layoutSubtreeIfNeeded()
            let scrolls = scrollViews(in: host)
            trace("\(name)：窗口 \(Int(width)) | hosting \(Int(host.frame.width)) | 滚动视图 \(scrolls.count) 个")
            for (index, scroll) in scrolls.enumerated() {
                let doc = scroll.documentView?.frame.width ?? -1
                trace(String(
                    format: "   [%d] scroll x=%.0f w=%.0f | document w=%.0f | insets l=%.0f r=%.0f",
                    index, scroll.frame.minX, scroll.frame.width, doc,
                    scroll.contentInsets.left, scroll.contentInsets.right
                ))
            }
            if let tiff = host.bitmapImageRepForCachingDisplay(in: host.bounds) {
                host.cacheDisplay(in: host.bounds, to: tiff)
                if let png = tiff.representation(using: .png, properties: [:]) {
                    let url = FileManager.default.temporaryDirectory
                        .appendingPathComponent("chatsift-layout-\(name).png")
                    try? png.write(to: url)
                    trace("   截图：\(url.path)")
                }
            }
            window.contentView = nil
        }
        return true
    }

    /// 从 NSView 树里捞出所有 NSScrollView（SwiftUI 的 ScrollView 底下就是它）。
    @MainActor
    private static func scrollViews(in root: NSView) -> [NSScrollView] {
        var found: [NSScrollView] = []
        func walk(_ view: NSView) {
            if let scroll = view as? NSScrollView { found.append(scroll) }
            for child in view.subviews { walk(child) }
        }
        walk(root)
        return found
    }

    /// Agent 集成自检：只读地检查 5 个 agent 的 hook / skill / mcp 状态。
    /// 用法：`CHATSIFT_INTEGRATIONS=1 ChatSift.app/Contents/MacOS/ChatSift`
    static func runIntegrationsIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_INTEGRATIONS"] == "1" else { return false }
        let binary = SiftLocator.detect(manual: UserDefaults.standard.string(forKey: "siftBinaryPath"))
        let specs = binary.map {
            IntegrationScanner.fetchSkillSpecs(binary: $0, environment: ProcessInfo.processInfo.environment)
        } ?? []
        let skills = specs.map { "\($0.name) v\($0.version)" }.joined(separator: " · ")
        print("内置 Skill: \(skills.isEmpty ? "未读到" : skills)")
        for item in IntegrationScanner.scan(expectedSkills: specs) {
            print("\(item.source.title): Hook \(stateText(item.hook.state)) | Skill \(item.skills.text) | MCP \(stateText(item.mcp.state))")
            if item.hook.state == .needsTrust {
                print("  信任: \(item.hook.detail)")
            }
        }
        return true
    }

    /// 新手指引自检：把 5 个步骤离屏渲染成 PNG，方便在没有显示服务的环境里核对排版。
    /// 用法：`CHATSIFT_GUIDE=1 ChatSift.app/Contents/MacOS/ChatSift`
    @MainActor
    static func runGuideIfRequested() -> Bool {
        guard ProcessInfo.processInfo.environment["CHATSIFT_GUIDE"] == "1" else { return false }
        // 用 stderr 打点：渲染一旦失败，至少能看出卡在哪一步（stdout 是块缓冲的）。
        func trace(_ text: String) {
            FileHandle.standardError.write(Data((text + "\n").utf8))
        }
        trace("指引自检：创建模型")
        let model = AppModel()
        model.presentGuide()
        // 版本、集成状态是后台任务填的，转一圈主线程把它们收回来再截图。
        RunLoop.main.run(until: Date().addingTimeInterval(1.5))
        trace("指引自检：开始渲染 \(GuideStep.count) 步")
        for step in GuideStep.allCases {
            model.jumpToGuideStep(step)
            trace("指引自检：渲染 \(step.title)")
            let renderer = ImageRenderer(content: GuideView().environmentObject(model))
            renderer.scale = 2
            guard let image = renderer.nsImage,
                  let tiff = image.tiffRepresentation,
                  let bitmap = NSBitmapImageRep(data: tiff),
                  let png = bitmap.representation(using: .png, properties: [:]) else {
                print("\(step.title)：渲染失败")
                continue
            }
            let url = FileManager.default.temporaryDirectory
                .appendingPathComponent("chatsift-guide-\(step.rawValue + 1)-\(step.shortTitle).png")
            do {
                try png.write(to: url)
                print("\(step.title)：\(url.path)（\(Int(image.size.width))×\(Int(image.size.height))）")
            } catch {
                print("\(step.title)：写入失败 \(error.localizedDescription)")
            }
        }

        // 浮层整体（遮罩 + 卡片 + 投影）单独渲染一张，确认圆角和阴影没被裁掉。
        model.jumpToGuideStep(.model)
        trace("指引自检：渲染完整浮层")
        let overlay = ImageRenderer(
            content: GuideOverlay()
                .environmentObject(model)
                .frame(width: 900, height: 600)
                .background(Color(nsColor: .windowBackgroundColor))
        )
        overlay.scale = 2
        if let image = overlay.nsImage,
           let tiff = image.tiffRepresentation,
           let bitmap = NSBitmapImageRep(data: tiff),
           let png = bitmap.representation(using: .png, properties: [:]) {
            let url = FileManager.default.temporaryDirectory
                .appendingPathComponent("chatsift-guide-overlay.png")
            try? png.write(to: url)
            print("指引浮层：\(url.path)（\(Int(image.size.width))×\(Int(image.size.height))）")
        }
        return true
    }

    private static func stateText(_ state: IntegrationState) -> String {
        switch state {
        case .installed: "已配置"
        case .outdated: "待更新"
        case .needsTrust: "待信任"
        case .missing: "未配置"
        case .broken: "读取失败"
        }
    }

    /// 跨线程收一次结果用的小盒子。
    private final class ResultBox: @unchecked Sendable {
        var value: LatestVersionResult?
    }

    /// 同上，给「更新自检」收 Release 结果。
    private final class ReleaseBox: @unchecked Sendable {
        var value: LatestReleaseResult?
    }

    private static let stamp: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = SiftDate.shanghai
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter
    }()
}
