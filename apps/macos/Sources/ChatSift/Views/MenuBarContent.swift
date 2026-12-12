import SwiftUI

struct MenuBarContent: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        if let task = model.runningTask {
            Text("正在跑：\(task)")
            Divider()
        }

        Button("总结今天 · \(model.summarizeSource.title)") {
            model.summarizeToday()
        }
        .disabled(model.isRunning || model.binaryURL == nil)

        Button("体检") { model.doctor() }
            .disabled(model.isRunning || model.binaryURL == nil)

        Divider()

        Button("打开今日目录") { model.openTodayFolder() }
            .disabled(model.snapshot.dailyRoot == nil)

        if let today = model.snapshot.todayNote(model.summarizeSource) {
            Button("打开今天的 \(model.summarizeSource.title) 笔记") {
                model.openNote(today)
            }
        }

        Button("打开知识库目录") { model.openKnowledgeRoot() }
            .disabled(model.snapshot.knowledgeRoot == nil)

        Divider()

        Button(model.wikiState.url == nil ? "启动图谱" : "打开图谱窗口") {
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
            model.section = .graph
            model.startWiki()
        }
        .disabled(model.wikiState.isBusy)

        if model.wikiState.url != nil {
            Button("停止图谱") { model.stopWiki() }
        }

        Divider()

        Button("主窗口") {
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
        }

        Button("退出 ChatSift") { model.quit() }
            .keyboardShortcut("q")
    }
}
