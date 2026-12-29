import Foundation

/// 体检结果的结构化版本：把 CLI 的 `✅ 标题 / 缩进详情` 解析成行，页面不用再读裸日志。
struct DoctorCheck: Identifiable, Equatable {
    enum Level { case ok, warn, fail }
    let id = UUID()
    var level: Level
    var title: String
    var detail: String = ""
}

enum DoctorParser {
    /// 识别以 ✅ / ⚠️ / ❌ 开头的一行；返回等级与去掉符号的标题。
    static func parseHeader(_ line: String) -> (DoctorCheck.Level, String)? {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        let levels: [(String, DoctorCheck.Level)] = [
            ("✅", .ok),
            ("⚠️", .warn),
            ("⚠", .warn),
            ("❌", .fail),
        ]
        for (symbol, level) in levels where trimmed.hasPrefix(symbol) {
            var title = trimmed.dropFirst(symbol.count)
            title = title.drop(while: { $0 == " " || $0 == "\t" })
            guard !title.isEmpty else { return nil }
            return (level, String(title))
        }
        return nil
    }

    /// 详情行是缩进的普通文本。
    static func isDetail(_ line: String) -> Bool {
        line.hasPrefix("   ") && !line.trimmingCharacters(in: .whitespaces).isEmpty
    }
}

/// 一次运行的记录，用于「活动」页回看。
struct RunRecord: Identifiable, Equatable {
    let id = UUID()
    let title: String
    let command: String
    let startedAt: Date
    let duration: TimeInterval
    let exitCode: Int32
    let cancelled: Bool
    let tail: [String]

    var succeeded: Bool { exitCode == 0 && !cancelled }

    var statusText: String {
        if cancelled { return String(localized: "已中断", bundle: AppLanguage.currentBundle) }
        return ExitStatusPresentation.shortTitle(for: exitCode)
    }
}
