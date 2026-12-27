import SwiftUI

@main
struct ChatSiftApp: App {
    @StateObject private var model = AppModel()
    /// 窗口关掉 / 隐藏后点 Dock 图标能回来，见 WindowReopener。
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    init() {
        if SelfCheck.runIfRequested() { exit(0) }
        if SelfCheck.runSmokeIfRequested() { exit(0) }
        if SelfCheck.runPlanIfRequested() { exit(0) }
        if SelfCheck.runModelIfRequested() { exit(0) }
        if SelfCheck.runVersionIfRequested() { exit(0) }
        if SelfCheck.runCLIIfRequested() { exit(0) }
        if SelfCheck.runUpdateIfRequested() { exit(0) }
        if SelfCheck.runUpdateUIIfRequested() { exit(0) }
        if SelfCheck.runLayoutIfRequested() { exit(0) }
        if SelfCheck.runIntegrationsIfRequested() { exit(0) }
        if SelfCheck.runGuideIfRequested() { exit(0) }
    }

    var body: some Scene {
        // 单实例 Window 场景：同一时刻只允许一扇主窗口，openWindow(id:) 也只把它找回 / 前置。
        Window("ChatSift", id: "main") {
            RootView()
                .environmentObject(model)
                .frame(minWidth: 940, minHeight: 620)
        }
        .defaultSize(width: 1100, height: 740)
        .windowToolbarStyle(.unified)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(after: .appInfo) {
                Button("检查更新…") { model.checkForUpdates(manual: true) }
            }
            CommandGroup(replacing: .appSettings) {
                Button("设置…") { model.openSection(.settings) }
                    .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(replacing: .help) {
                Button("新手指引") { model.presentGuide() }
                    .keyboardShortcut("?", modifiers: .command)
            }
            CommandMenu("视图") {
                Button("总览") { model.openSection(.dashboard) }
                    .keyboardShortcut("1", modifiers: .command)
                Button("总结") { model.openSection(.summarize) }
                    .keyboardShortcut("2", modifiers: .command)
                Button("定时任务") { model.openSection(.schedule) }
                    .keyboardShortcut("8", modifiers: .command)
                Button("活动") { model.openSection(.activity) }
                    .keyboardShortcut("3", modifiers: .command)
                Button("图谱") { model.openSection(.graph) }
                    .keyboardShortcut("4", modifiers: .command)
                Button("搜索") { model.openSection(.search) }
                    .keyboardShortcut("9", modifiers: .command)
                Button("快速搜索…") { model.openSection(.search) }
                    .keyboardShortcut("k", modifiers: .command)
                Divider()
                Button("体检") { model.openSection(.doctor) }
                    .keyboardShortcut("5", modifiers: .command)
                Button("CLI") { model.openSection(.cli) }
                    .keyboardShortcut("6", modifiers: .command)
                Button("集成") { model.openSection(.integrations) }
                    .keyboardShortcut("7", modifiers: .command)
                Divider()
                Button("刷新总览") { model.reload() }
                    .keyboardShortcut("r", modifiers: .command)
                Button("中断当前任务") { model.cancel() }
                    .keyboardShortcut(".", modifiers: .command)
                    .disabled(!model.isRunning)
            }
        }

        MenuBarExtra {
            MenuBarContent()
                .environmentObject(model)
        } label: {
            Image(nsImage: BrandMenuBarIcon.image)
                .accessibilityLabel("ChatSift")
        }
        .menuBarExtraStyle(.window)
    }
}
