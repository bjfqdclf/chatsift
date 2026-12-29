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
        let _ = model.appLanguage
        // 单实例 Window 场景：同一时刻只允许一扇主窗口，openWindow(id:) 也只把它找回 / 前置。
        Window("ChatSift", id: "main") {
            RootView()
                .environmentObject(model)
                .environment(\.locale, model.appLocale)
                .frame(minWidth: 940, minHeight: 620)
        }
        .defaultSize(width: 1100, height: 740)
        .windowToolbarStyle(.unified)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(after: .appInfo) {
                Button(String(localized: "检查更新…", bundle: AppLanguage.currentBundle)) { model.checkForUpdates(manual: true) }
            }
            CommandGroup(replacing: .appSettings) {
                Button(String(localized: "设置…", bundle: AppLanguage.currentBundle)) { model.openSection(.settings) }
                    .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(replacing: .help) {
                Button(String(localized: "新手指引", bundle: AppLanguage.currentBundle)) { model.presentGuide() }
                    .keyboardShortcut("?", modifiers: .command)
            }
            CommandMenu(String(localized: "视图", bundle: AppLanguage.currentBundle)) {
                Button(String(localized: "总览", bundle: AppLanguage.currentBundle)) { model.openSection(.dashboard) }
                    .keyboardShortcut("1", modifiers: .command)
                Button(String(localized: "总结", bundle: AppLanguage.currentBundle)) { model.openSection(.summarize) }
                    .keyboardShortcut("2", modifiers: .command)
                Button(String(localized: "定时任务", bundle: AppLanguage.currentBundle)) { model.openSection(.schedule) }
                    .keyboardShortcut("8", modifiers: .command)
                Button(String(localized: "活动", bundle: AppLanguage.currentBundle)) { model.openSection(.activity) }
                    .keyboardShortcut("3", modifiers: .command)
                Button(String(localized: "图谱", bundle: AppLanguage.currentBundle)) { model.openSection(.graph) }
                    .keyboardShortcut("4", modifiers: .command)
                Button(String(localized: "搜索", bundle: AppLanguage.currentBundle)) { model.openSection(.search) }
                    .keyboardShortcut("9", modifiers: .command)
                Button(String(localized: "快速搜索…", bundle: AppLanguage.currentBundle)) { model.openSection(.search) }
                    .keyboardShortcut("k", modifiers: .command)
                Divider()
                Button(String(localized: "体检", bundle: AppLanguage.currentBundle)) { model.openSection(.doctor) }
                    .keyboardShortcut("5", modifiers: .command)
                Button(String(localized: "CLI", bundle: AppLanguage.currentBundle)) { model.openSection(.cli) }
                    .keyboardShortcut("6", modifiers: .command)
                Button(String(localized: "集成", bundle: AppLanguage.currentBundle)) { model.openSection(.integrations) }
                    .keyboardShortcut("7", modifiers: .command)
                Divider()
                Button(String(localized: "刷新总览", bundle: AppLanguage.currentBundle)) { model.reload() }
                    .keyboardShortcut("r", modifiers: .command)
                Button(String(localized: "中断当前任务", bundle: AppLanguage.currentBundle)) { model.cancel() }
                    .keyboardShortcut(".", modifiers: .command)
                    .disabled(!model.isRunning)
            }
        }

        MenuBarExtra {
            MenuBarContent()
                .environmentObject(model)
                .environment(\.locale, model.appLocale)
        } label: {
            Image(nsImage: BrandMenuBarIcon.image)
                .accessibilityLabel("ChatSift")
        }
        .menuBarExtraStyle(.window)
    }
}
