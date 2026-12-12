import Foundation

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

        print("sift        : \(binary?.path ?? "未找到")")
        print("SIFT_HOME   : \(env["SIFT_HOME"] ?? "—")")
        print("SIFT_VAULT  : \(env["SIFT_VAULT"] ?? "—")")
        print("知识库      : \(snapshot.knowledgeRoot?.path ?? "未解析")")
        print("每日笔记目录: \(snapshot.dailyRoot?.path ?? "未解析")")
        print("今天        : \(snapshot.today)")
        print("今日笔记    : \(snapshot.todayNotes.count) 篇 \(snapshot.todayNotes.keys.sorted())")
        print("笔记总数    : \(snapshot.totalNotes)")
        for source in AgentSource.allCases {
            let note = snapshot.latestNote(source)
            print("最近 \(source.rawValue.padding(toLength: 9, withPad: " ", startingAt: 0)): \(note.map { SelfCheck.stamp.string(from: $0.modified) + "  " + $0.url.lastPathComponent } ?? "—")")
        }
        return true
    }

    private static let stamp: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = SiftDate.shanghai
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter
    }()
}
