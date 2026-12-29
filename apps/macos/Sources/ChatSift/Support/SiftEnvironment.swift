import Foundation

/// 一个可总结的来源（与 `sift summarize --source` 支持的取值保持一致）。
enum AgentSource: String, CaseIterable, Identifiable {
    case claude
    case codex
    case opencode
    case gemini
    case antigravity

    var id: String { rawValue }

    var title: String {
        switch self {
        case .claude: "Claude Code"
        case .codex: "Codex"
        case .opencode: "OpenCode"
        case .gemini: "Gemini CLI"
        case .antigravity: "Antigravity"
        }
    }

    var symbol: String {
        switch self {
        case .claude: "asterisk"
        case .codex: "chevron.left.forwardslash.chevron.right"
        case .opencode: "terminal"
        case .gemini: "sparkles"
        case .antigravity: "paperplane"
        }
    }
}

/// 单个每日笔记的信息。
struct NoteInfo: Equatable {
    let url: URL
    let modified: Date
    let bytes: Int
    /// 所属日期目录（yyyy-MM-dd），即笔记对应的那一天。
    let day: String
}

/// 知识库快照：路径、今日笔记、最近笔记。
struct VaultSnapshot: Equatable {
    var knowledgeRoot: URL?
    var dailyRoot: URL?
    var today: String
    var todayNotes: [String: NoteInfo] = [:]
    var latestNotes: [String: NoteInfo] = [:]
    var totalNotes: Int = 0
    /// 最近 14 天未完成待办（只读扫描；待办目录缺失 / 列举失败时为 nil）。
    var todoOverview: TodoOverview? = nil

    var hasKnowledgeRoot: Bool { knowledgeRoot != nil }

    func todayNote(_ source: AgentSource) -> NoteInfo? { todayNotes[source.rawValue] }
    func latestNote(_ source: AgentSource) -> NoteInfo? { latestNotes[source.rawValue] }

    /// 指定来源今天的总结进度（总览页与菜单栏共用同一口径）。
    func todaySummaryProgress(for sources: [AgentSource]) -> (done: Int, total: Int) {
        let done = sources.filter { todayNote($0) != nil }.count
        return (done, sources.count)
    }
}

/// 从解析后的 `chatsift/.env` 与进程环境里解析配置。
enum SiftEnvironment {
    /// 由 `SiftConfigDirectory` 派生的 `.env` 路径；每次读取按当前进程环境计算。
    private static var envPath: URL { SiftConfigDirectory.current.envFileURL }

    /// 读 .env（KEY=VALUE），不做覆盖。
    static func fileValues() -> [String: String] {
        fileValues(at: envPath)
    }

    /// 同上，但按注入的配置目录读取（测试隔离用）。
    static func fileValues(directory: SiftConfigDirectory) -> [String: String] {
        fileValues(at: directory.envFileURL)
    }

    /// 同上，但读指定文件（自检用隔离目录验证落盘内容）。
    static func fileValues(at url: URL) -> [String: String] {
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return [:] }
        var result: [String: String] = [:]
        for rawLine in text.split(separator: "\n", omittingEmptySubsequences: false) {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            guard !line.isEmpty, !line.hasPrefix("#"), let eq = line.firstIndex(of: "=") else { continue }
            let key = String(line[line.startIndex..<eq]).trimmingCharacters(in: .whitespaces)
            var value = String(line[line.index(after: eq)...]).trimmingCharacters(in: .whitespaces)
            if value.count >= 2, value.hasPrefix("\""), value.hasSuffix("\"") {
                value = String(value.dropFirst().dropLast())
            } else if value.count >= 2, value.hasPrefix("'"), value.hasSuffix("'") {
                value = String(value.dropFirst().dropLast())
            }
            guard !key.isEmpty else { continue }
            result[key] = value
        }
        return result
    }

    /// 生效值：进程环境 > app 覆盖 > .env。
    static func resolved(
        overrides: [String: String],
        directory: SiftConfigDirectory = .current
    ) -> [String: String] {
        var merged = fileValues(directory: directory)
        for (key, value) in overrides where !value.isEmpty { merged[key] = value }
        for (key, value) in ProcessInfo.processInfo.environment where merged[key] == nil {
            merged[key] = value
        }
        return merged
    }

    /// XDG 配置文件路径，供「打开配置」用。
    static var configFilePath: URL { SiftConfigDirectory.current.envFileURL }

    /// 注入配置目录版本的 `.env` 路径（测试用）。
    static func configFilePath(in directory: SiftConfigDirectory) -> URL {
        directory.envFileURL
    }
}

/// `sift` 可执行文件的定位。
enum SiftLocator {
    private static let candidates = [
        "~/.local/share/uv/tools/chatsift/bin/sift",
        "~/.local/bin/sift",
        "/opt/homebrew/bin/sift",
        "/usr/local/bin/sift",
        "/usr/bin/sift",
    ]

    static func expand(_ path: String) -> URL {
        URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
    }

    static func isExecutable(_ url: URL) -> Bool {
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir)
            && !isDir.boolValue
            && FileManager.default.isExecutableFile(atPath: url.path)
    }

    /// 手动指定 > 环境变量 > 常见安装位置 > PATH。
    static func detect(manual: String?) -> URL? {
        if let manual, !manual.isEmpty {
            let url = expand(manual)
            if isExecutable(url) { return url }
        }
        if let env = ProcessInfo.processInfo.environment["CHATSIFT_BIN"], !env.isEmpty {
            let url = expand(env)
            if isExecutable(url) { return url }
        }
        for path in candidates {
            let url = expand(path)
            if isExecutable(url) { return url }
        }
        let searchPaths = (ProcessInfo.processInfo.environment["PATH"] ?? "")
            .split(separator: ":")
            .map(String.init)
        for dir in searchPaths {
            let url = URL(fileURLWithPath: dir).appendingPathComponent("sift")
            if isExecutable(url) { return url }
        }
        return nil
    }
}

/// 日期工具：CLI 默认按 Asia/Shanghai 算今天。
enum SiftDate {
    static let shanghai = TimeZone(identifier: "Asia/Shanghai") ?? .current

    static let dayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = shanghai
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }()

    static func day(for date: Date) -> String { dayFormatter.string(from: date) }
    static var today: String { day(for: Date()) }

    /// 按自然日偏移（-1 = 昨天），用上海时区的日历，避免跨时区算错天。
    static func offset(_ days: Int, from date: Date = Date()) -> Date {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = shanghai
        return calendar.date(byAdding: .day, value: days, to: date) ?? date
    }

    static let displayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.timeZone = shanghai
        formatter.dateFormat = String(localized: "M月d日 HH:mm", bundle: AppLanguage.currentBundle)
        return formatter
    }()
}
