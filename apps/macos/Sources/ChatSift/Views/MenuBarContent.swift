import SwiftUI

struct MenuBarContent: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        if let task = model.runningTask {
            Text("正在跑：\(task)")
        } else if model.wikiState.url != nil {
            Text("图谱运行中")
        } else {
            Text("今天 · \(model.snapshot.today)")
        }
        Divider()

        Button("总结今天（\(model.orderedDefaults.map(\.title).joined(separator: "、"))）") { model.summarizeToday() }
            .disabled(model.isRunning || model.binaryURL == nil)

        if model.isRunning {
            Button(model.isCancelling ? "中断中…" : "中断当前任务") { model.cancel() }
                .disabled(model.isCancelling)
        } else {
            Button("体检") { model.doctor() }
                .disabled(model.binaryURL == nil)
        }

        Divider()

        Button("打开今日目录") { model.openTodayFolder() }
            .disabled(model.snapshot.dailyRoot == nil)
        ForEach(model.orderedDefaults) { source in
            if let today = model.snapshot.todayNote(source) {
                Button("打开今天的 \(source.title) 笔记") { model.openNote(today) }
            }
        }
        Button("打开知识库目录") { model.openKnowledgeRoot() }
            .disabled(model.snapshot.knowledgeRoot == nil)

        Divider()

        Button(model.wikiState.url == nil ? "启动图谱" : "查看图谱") {
            showMainWindow(.graph)
            if model.wikiState.url == nil { model.startWiki() }
        }
        .disabled(model.wikiState.isBusy)
        if model.wikiState.url != nil {
            Button("停止图谱") { model.stopWiki() }
        }

        Divider()

        Button("活动") { showMainWindow(.activity) }
        Button("打开主窗口") { showMainWindow(model.section) }

        Divider()

        Button(model.updateMenuTitle) { model.checkForUpdates(manual: true) }

        Text(versionLine)
            .font(.system(size: 11))

        Button("退出 ChatSift") { model.quit() }
            .keyboardShortcut("q")
    }

    /// 菜单里的一行版本号：客户端 + CLI，方便一眼确认和装的是不是同一版。
    private var versionLine: String {
        guard let cli = model.cliVersion else {
            return "ChatSift \(BuildInfo.display)"
        }
        return "ChatSift \(BuildInfo.display) · sift \(cli)"
    }

    private func showMainWindow(_ section: AppSection? = nil) {
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
        if let section { model.section = section }
    }
}
