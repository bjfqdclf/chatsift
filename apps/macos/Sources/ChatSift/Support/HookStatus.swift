import CoreFoundation
import Foundation

/// hook 运行记录（`hook-status.json`）的只读模型与宽松解析。
///
/// 与 Python `src/chatsift/hook_status.py` 保持同一 schema 与结果中文标签。
/// 文件缺失 / 坏 JSON / 字段缺失 / 未知 result / 未知字段都不会崩溃；
/// 损坏与非法条目用 `corrupt` 标记，客户端不写盘、不修改文件。
struct HookEntry: Equatable, Identifiable {
    let at: String
    let source: String
    let result: String
    let day: String?
    let project: String?

    var id: String { "\(at)|\(source)|\(result)|\(day ?? "")|\(project ?? "")" }
    var resultLabel: String { HookStatus.resultLabel(result) }
    var isFailure: Bool { result == "failed_write" || result == "error" }
}

struct HookStatus: Equatable {
    var version: Int = 1
    var entries: [HookEntry] = []
    var corrupt: Bool = false

    static let knownSources: [String] = [
        "claude", "codex", "opencode", "gemini", "antigravity"
    ]

    static let resultLabels: [String: String] = [
        "written": "已写入",
        "skipped_internal": "内部跳过",
        "skipped_no_text": "无文本",
        "skipped_not_summary": "非总结",
        "skipped_excluded": "排除跳过",
        "skipped_invalid_config": "配置无效",
        "failed_write": "写入失败",
        "error": "异常"
    ]

    static func resultLabel(_ result: String) -> String {
        resultLabels[result] ?? result
    }

    static func parseDate(_ raw: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        if let date = formatter.date(from: raw) { return date }
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.date(from: raw)
    }
}

enum HookStatusStore {
    /// 宽松读取记录文件；缺失等价于空记录，文件级损坏与非法条目用 `corrupt` 区分。
    static func load(url: URL) -> HookStatus {
        guard FileManager.default.fileExists(atPath: url.path) else {
            return HookStatus()
        }
        guard let data = try? Data(contentsOf: url), !data.isEmpty else {
            return HookStatus(entries: [], corrupt: true)
        }
        guard let object = try? JSONSerialization.jsonObject(with: data),
              let dictionary = object as? [String: Any] else {
            return HookStatus(entries: [], corrupt: true)
        }
        guard let rawVersion = dictionary["version"] as? NSNumber,
              CFGetTypeID(rawVersion) != CFBooleanGetTypeID(),
              rawVersion.intValue == 1,
              let rawEntries = dictionary["entries"] as? [Any] else {
            return HookStatus(entries: [], corrupt: true)
        }

        var entries: [HookEntry] = []
        var dropped = false
        for item in rawEntries {
            guard let entry = parseEntry(item) else {
                dropped = true
                continue
            }
            entries.append(entry)
        }
        return HookStatus(version: 1, entries: entries, corrupt: dropped)
    }

    private static func parseEntry(_ raw: Any) -> HookEntry? {
        guard let item = raw as? [String: Any],
              let at = item["at"] as? String, !at.trimmingCharacters(in: .whitespaces).isEmpty,
              let source = item["source"] as? String, !source.trimmingCharacters(in: .whitespaces).isEmpty,
              let result = item["result"] as? String,
              HookStatus.resultLabels[result] != nil else {
            return nil
        }
        let normalizedSource = HookStatus.knownSources.contains(source.lowercased())
            ? source.lowercased()
            : "unknown"
        let day: String?
        if let rawDay = item["day"] as? String, !rawDay.trimmingCharacters(in: .whitespaces).isEmpty {
            day = rawDay
        } else {
            day = nil
        }
        let project: String?
        if let rawProject = item["project"] as? String,
           !rawProject.trimmingCharacters(in: .whitespaces).isEmpty {
            project = rawProject
        } else {
            project = nil
        }
        return HookEntry(
            at: at,
            source: normalizedSource,
            result: result,
            day: day,
            project: project
        )
    }
}

/// 集成页每个来源的只读 hook 活动摘要。
struct HookActivity: Equatable {
    let at: String
    let result: String
    let resultLabel: String
    let recentCount: Int

    var isFailure: Bool { result == "failed_write" || result == "error" }
}

/// 把 hook 活动格式化为界面文案；抽成纯函数以便单测断言。
enum HookActivityPresentation {
    static func caption(for activity: HookActivity?, now: Date = Date()) -> String {
        guard let activity else { return "尚无触发记录" }
        return "最近触发：\(timeText(activity.at, now: now)) · \(activity.resultLabel)"
    }

    static func isFailure(_ activity: HookActivity?) -> Bool {
        activity?.isFailure ?? false
    }

    static func timeText(_ at: String, now: Date = Date()) -> String {
        guard let date = HookStatus.parseDate(at) else { return at }
        let elapsed = now.timeIntervalSince(date)
        if elapsed >= 0, elapsed < 60 { return "刚刚" }
        if elapsed >= 0, elapsed < 3600 { return "\(Int(elapsed / 60)) 分钟前" }
        if elapsed >= 0, elapsed < 86400 { return "\(Int(elapsed / 3600)) 小时前" }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        formatter.timeZone = .current
        return formatter.string(from: date)
    }
}
