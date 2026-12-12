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

    static func scan(env: [String: String]) -> VaultSnapshot {
        let today = SiftDate.today
        guard let root = knowledgeRoot(env: env) else {
            return VaultSnapshot(knowledgeRoot: nil, dailyRoot: nil, today: today)
        }
        let daily = dailyRoot(knowledgeRoot: root)
        var snapshot = VaultSnapshot(knowledgeRoot: root, dailyRoot: daily, today: today)
        guard let daily else { return snapshot }

        let fm = FileManager.default
        let todayDir = daily.appendingPathComponent(today)
        if let files = try? fm.contentsOfDirectory(at: todayDir, includingPropertiesForKeys: [.contentModificationDateKey, .fileSizeKey], options: [.skipsHiddenFiles]) {
            for file in files where file.pathExtension == "md" {
                if let info = noteInfo(file, day: today) {
                    snapshot.todayNotes[file.deletingPathExtension().lastPathComponent] = info
                }
            }
        }

        // 最近一篇：倒序遍历日期目录，取每个来源最新的文件
        let dayDirs = ((try? fm.contentsOfDirectory(at: daily, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? [])
            .filter { $0.hasDirectoryPath }
            .sorted { $0.lastPathComponent > $1.lastPathComponent }
        var counted = 0
        for dir in dayDirs {
            let files = ((try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? [])
                .filter { $0.pathExtension == "md" }
            counted += files.count
            for file in files {
                let source = file.deletingPathExtension().lastPathComponent
                guard snapshot.latestNotes[source] == nil,
                      let info = noteInfo(file, day: dir.lastPathComponent) else { continue }
                snapshot.latestNotes[source] = info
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

    private static func noteInfo(_ url: URL, day: String) -> NoteInfo? {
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
