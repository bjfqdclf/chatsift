import SwiftUI

@main
struct ChatSiftApp: App {
    @StateObject private var model = AppModel()

    init() {
        if SelfCheck.runIfRequested() { exit(0) }
    }

    var body: some Scene {
        WindowGroup("ChatSift", id: "main") {
            RootView()
                .environmentObject(model)
                .frame(minWidth: 920, minHeight: 600)
        }
        .defaultSize(width: 1080, height: 720)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(replacing: .appSettings) {
                Button("设置…") { model.section = .settings }
                    .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(after: .toolbar) {
                Button("刷新总览") { model.reload() }
                    .keyboardShortcut("r", modifiers: .command)
                Button("立即体检") { model.section = .doctor; model.doctor() }
                    .keyboardShortcut("d", modifiers: [.command, .shift])
            }
        }

        MenuBarExtra("ChatSift", systemImage: "square.stack.3d.up.fill") {
            MenuBarContent()
                .environmentObject(model)
        }
        .menuBarExtraStyle(.menu)
    }
}
