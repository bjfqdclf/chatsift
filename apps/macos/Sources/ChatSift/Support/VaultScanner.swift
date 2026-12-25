import Foundation

/// 扫知识库：定位根目录、今日笔记、各来源最近一篇。
enum VaultScanner {
    static func knowledgeRoot(env: [String: String]) -> URL? {
        if let home = env["SIFT_HOME"], !home.isEmpty {
            let root = URL(fileURLWithPath: (home as NSString).expandingTildeInPath)
            return root.appendingPathComponent("chatsift-knowledge")
        }
        if let vault = env["SIFT_VAULT"], !vault.isEmpty {
            return URL(fileURLWithPath: (vault as NSString).expandingTildeInPath)
        }
        return nil
    }

    /// 失败留档：`sift` 把报错原文追加到 `<知识库>/outputs/logs/<今天>.log`。
    static func runLogPath(env: [String: String]) -> URL? {
        guard let root = knowledgeRoot(env: env) else { return nil }
        return root
            .appendingPathComponent("outputs")
            .appendingPathComponent("logs")
            .appendingPathComponent("\(SiftDate.today).log")
    }

    /// 新布局 `raw/sessions/` 优先，旧布局 `Daily/` 兜底。
    static func dailyRoot(knowledgeRoot: URL) -> URL? {
        let fm = FileManager.default
        let sessions = knowledgeRoot.appendingPathComponent("raw/sessions")
        if fm.fileExists(atPath: sessions.path) { return sessions }
        let legacy = knowledgeRoot.appendingPathComponent("Daily")
        if fm.fileExists(atPath: legacy.path) { return legacy }
        return nil
    }

    /// 新布局 `raw/todo/` 优先，旧布局 `DailySiftTODO/` 兜底。
    static func todoRoot(knowledgeRoot: URL) -> URL? {
        let fm = FileManager.default
        let modern = knowledgeRoot.appendingPathComponent("raw/todo")
        if fm.fileExists(atPath: modern.path) { return modern }
        let legacy = knowledgeRoot.appendingPathComponent("DailySiftTODO")
        if fm.fileExists(atPath: legacy.path) { return legacy }
        return nil
    }

    /// 编译层目录：`SIFT_WIKI_DIR` > `wiki/` > `SiftWiki/`，只用于定位 `TODO.md` 总览页。
    static func wikiRoot(knowledgeRoot: URL, env: [String: String]) -> URL? {
        if let custom = env["SIFT_WIKI_DIR"], !custom.isEmpty {
            return URL(fileURLWithPath: (custom as NSString).expandingTildeInPath)
        }
        let fm = FileManager.default
        let modern = knowledgeRoot.appendingPathComponent("wiki")
        if fm.fileExists(atPath: modern.path) { return modern }
        let legacy = knowledgeRoot.appendingPathComponent("SiftWiki")
        if fm.fileExists(atPath: legacy.path) { return legacy }
        return nil
    }

    static func scan(env: [String: String]) -> VaultSnapshot {
        let today = SiftDate.today
        guard let root = knowledgeRoot(env: env) else {
            return VaultSnapshot(knowledgeRoot: nil, dailyRoot: nil, today: today)
        }
        let daily = dailyRoot(knowledgeRoot: root)
        var snapshot = VaultSnapshot(knowledgeRoot: root, dailyRoot: daily, today: today)
        if let todo = todoRoot(knowledgeRoot: root) {
            let wiki = wikiRoot(knowledgeRoot: root, env: env)
            snapshot.todoOverview = TodoScanner.scan(todoRoot: todo, wikiRoot: wiki, today: today)
        }
        guard let daily else { return snapshot }

        let fm = FileManager.default
        let todayDir = daily.appendingPathComponent(today)
        if let files = try? fm.contentsOfDirectory(at: todayDir, includingPropertiesForKeys: [.contentModificationDateKey, .fileSizeKey], options: [.skipsHiddenFiles]) {
            for file in files where file.pathExtension == "md" {
                guard let info = noteInfo(file, day: today), info.bytes > 0 else { continue }
                snapshot.todayNotes[file.deletingPathExtension().lastPathComponent] = info
            }
        }

        // 最近一篇：倒序遍历日期目录，取每个来源最新的文件；零字节与覆盖扫描统一口径不计。
        let dayDirs = ((try? fm.contentsOfDirectory(at: daily, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? [])
            .filter { $0.hasDirectoryPath }
            .sorted { $0.lastPathComponent > $1.lastPathComponent }
        var counted = 0
        for dir in dayDirs {
            let files = ((try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? [])
                .filter { $0.pathExtension == "md" }
            for file in files {
                let source = file.deletingPathExtension().lastPathComponent
                guard let info = noteInfo(file, day: dir.lastPathComponent), info.bytes > 0 else { continue }
                counted += 1
                if snapshot.latestNotes[source] == nil {
                    snapshot.latestNotes[source] = info
                }
            }
        }
        snapshot.totalNotes = counted
        return snapshot
    }

    /// 指定日期下已有的来源总结（来源名 → 文件），新布局 `raw/sessions/<day>/` 优先，旧布局 `Daily/` 兜底。
    /// 空文件不算有效总结，避免「之前跑空了也照样合并」。
    static func summaryNotes(day: String, env: [String: String]) -> [String: NoteInfo] {
        guard let root = knowledgeRoot(env: env),
              let daily = dailyRoot(knowledgeRoot: root) else { return [:] }
        let dir = daily.appendingPathComponent(day)
        let fm = FileManager.default
        guard let files = try? fm.contentsOfDirectory(
            at: dir,
            includingPropertiesForKeys: [.contentModificationDateKey, .fileSizeKey],
            options: [.skipsHiddenFiles]
        ) else { return [:] }
        var notes: [String: NoteInfo] = [:]
        for file in files where file.pathExtension == "md" {
            guard let info = noteInfo(file, day: day), info.bytes > 0 else { continue }
            notes[file.deletingPathExtension().lastPathComponent] = info
        }
        return notes
    }

    /// 指定日期的只读覆盖：只统计内置来源中 `bytes > 0` 的 `.md`，不读正文。
    /// 非法日期 / 缺根 / 目录或属性读取失败 → `.unavailable`；日期目录不存在 → `.loaded` 空集合。
    static func summaryCoverage(day: String, env: [String: String]) -> SummaryCoverageLoad {
        guard SummaryCoverageRules.isValidDay(day) else { return .unavailable }
        guard let root = knowledgeRoot(env: env),
              let daily = dailyRoot(knowledgeRoot: root) else { return .unavailable }
        let dir = daily.appendingPathComponent(day)
        let fm = FileManager.default
        let files: [URL]
        do {
            files = try fm.contentsOfDirectory(
                at: dir,
                includingPropertiesForKeys: [.contentModificationDateKey, .fileSizeKey],
                options: [.skipsHiddenFiles]
            )
        } catch {
            let ns = error as NSError
            let missingDir = (ns.domain == NSCocoaErrorDomain && ns.code == NSFileReadNoSuchFileError)
                || (ns.domain == NSPOSIXErrorDomain && ns.code == Int(ENOENT))
            if missingDir {
                return .loaded(SummaryDayCoverage(day: day))
            }
            return .unavailable
        }
        var notes: [AgentSource: NoteInfo] = [:]
        var customNotes: [String: NoteInfo] = [:]
        for file in files where file.pathExtension == "md" {
            let name = file.deletingPathExtension().lastPathComponent
            guard !name.isEmpty, !name.hasPrefix(".") else { continue }
            guard let info = noteInfo(file, day: day) else { return .unavailable }
            guard info.bytes > 0 else { continue }
            if let source = AgentSource(rawValue: name) {
                notes[source] = info
            } else {
                customNotes[name] = info
            }
        }
        return .loaded(SummaryDayCoverage(day: day, notes: notes, customNotes: customNotes))
    }

    /// 批量只读覆盖扫描；非法日期直接跳过、不拼路径。
    static func summaryCoverages(days: [String], env: [String: String]) -> [String: SummaryCoverageLoad] {
        var result: [String: SummaryCoverageLoad] = [:]
        for day in days where SummaryCoverageRules.isValidDay(day) {
            result[day] = summaryCoverage(day: day, env: env)
        }
        return result
    }

    static func noteInfo(_ url: URL, day: String) -> NoteInfo? {
        guard let values = try? url.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey]) else {
            return nil
        }
        return NoteInfo(
            url: url,
            modified: values.contentModificationDate ?? .distantPast,
            bytes: values.fileSize ?? 0,
            day: day
        )
    }
}
