import CryptoKit
import Foundation

// MARK: - 通知模型与可注入协议

enum NotificationDestination: String, Equatable {
    case schedule
    case activity
    case todo

    static let userInfoKey = "destination"

    init?(userInfo: [AnyHashable: Any]) {
        guard let raw = userInfo[Self.userInfoKey] as? String else { return nil }
        self.init(rawValue: raw)
    }
}

struct NotificationMessage: Equatable {
    let identifier: String
    let title: String
    let body: String
    let destination: NotificationDestination

    var userInfo: [String: String] {
        [NotificationDestination.userInfoKey: destination.rawValue]
    }
}

enum NotificationAuthorizationStatus: Equatable {
    case notDetermined
    case denied
    case authorized
    case provisional
    case ephemeral
    case unknown

    var canSend: Bool {
        self == .authorized || self == .provisional || self == .ephemeral
    }
}

/// 发送本地通知的最小抽象；测试使用 fake，真实实现只在 App bundle 内启用。
protocol NotificationSending {
    func send(_ message: NotificationMessage, completion: @escaping () -> Void)
}

/// 权限查询 / 请求的最小抽象；测试使用 fake authorizer。
protocol NotificationAuthorizationProviding {
    func authorizationStatus(completion: @escaping (NotificationAuthorizationStatus) -> Void)
    func requestAuthorization(completion: @escaping (Bool) -> Void)
}

final class NoopNotificationSender: NotificationSending {
    func send(_ message: NotificationMessage, completion: @escaping () -> Void) {
        completion()
    }
}

final class NoopNotificationAuthorizer: NotificationAuthorizationProviding {
    var status: NotificationAuthorizationStatus = .notDetermined

    func authorizationStatus(completion: @escaping (NotificationAuthorizationStatus) -> Void) {
        completion(status)
    }

    func requestAuthorization(completion: @escaping (Bool) -> Void) {
        completion(false)
    }
}

// MARK: - 隐私脱敏

enum NotificationSanitizer {
    static let maxSummaryLength = 120
    static let genericFailureBody = String(localized: "任务未完成，打开查看详情", bundle: AppLanguage.currentBundle)

    private static let pathPattern = try! NSRegularExpression(
        // 绝对路径允许包含空格（如 "Secret Notes"），一直吃到换行 / 引号 / 常见句读，避免残留敏感文件名。
        pattern: #"(?i)(?:file://[^"'<>，。；：、）)\]\n\r]+|(?:~|/(?:Users|private|var|tmp|Volumes|Library|Applications|System|opt|etc|usr|bin|sbin|dev|cores|home)/)[^"'<>，。；：、）)\]\n\r]*)"#
    )
    private static let skPattern = try! NSRegularExpression(
        pattern: #"(?i)\b(?:sk-[A-Za-z0-9_\-]{3,}|gh[pousr]_[A-Za-z0-9_]{3,}|github_pat_[A-Za-z0-9_]{3,}|xox[baprs]-[A-Za-z0-9_\-]{3,})"#
    )
    private static let bearerPattern = try! NSRegularExpression(
        pattern: #"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]+"#
    )
    private static let assignmentPattern = try! NSRegularExpression(
        pattern: #"(?i)\b(api[_-]?key|access[_-]?token|token|secret|password|passwd|authorization)\b\s*[:=]\s*["']?[^\s"'&,;，；\]]+"#
    )
    private static let querySecretPattern = try! NSRegularExpression(
        pattern: #"(?i)([?&](?:api[_-]?key|token|key|access_token)=)[^&\s]+"#
    )
    private static let urlUserInfoPattern = try! NSRegularExpression(
        pattern: #"(?i)(https?://)[^/@\s]+@"#
    )
    private static let multiSpacePattern = try! NSRegularExpression(pattern: #"\s+"#)

    /// 压缩空白、移除控制字符、替换本地路径与凭据并限制长度；空结果返回空串由调用方回退。
    static func sanitize(_ raw: String?, maxLength: Int = maxSummaryLength) -> String {
        guard let raw, !raw.isEmpty else { return "" }
        var text = String(String.UnicodeScalarView(raw.unicodeScalars.map { scalar -> Unicode.Scalar in
            if scalar == "\n" || scalar == "\r" {
                // 保留换行作为路径 / 文本边界，最后再统一压成空格。
                return "\n"
            }
            if scalar.value < 0x20 || (0x7F...0x9F).contains(scalar.value) {
                return " "
            }
            return scalar
        }))
        let localFile = String(localized: "本地文件", bundle: AppLanguage.currentBundle)
        let redacted = String(localized: "[已隐藏]", bundle: AppLanguage.currentBundle)
        text = replace(pathPattern, in: text, with: localFile)
        text = replace(skPattern, in: text, with: redacted)
        text = replace(bearerPattern, in: text, with: "Bearer \(redacted)")
        text = replace(urlUserInfoPattern, in: text, with: "$1\(redacted)@")
        text = replace(assignmentPattern, in: text, with: "$1=\(redacted)")
        text = replace(querySecretPattern, in: text, with: "$1\(redacted)")
        text = replace(multiSpacePattern, in: text, with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        // 去掉因路径替换留下的重复占位符
        let duplicatedLocalFile = "\(localFile) \(localFile)"
        while text.contains(duplicatedLocalFile) {
            text = text.replacingOccurrences(of: duplicatedLocalFile, with: localFile)
        }
        guard !text.isEmpty else { return "" }
        if text.count > maxLength {
            text = String(text.prefix(maxLength)) + "…"
        }
        return text
    }

    private static func replace(_ regex: NSRegularExpression, in text: String, with template: String) -> String {
        let range = NSRange(text.startIndex..., in: text)
        return regex.stringByReplacingMatches(in: text, options: [], range: range, withTemplate: template)
    }
}

// MARK: - 定时摘要指纹与去重

enum ScheduleFingerprint {
    /// 用现有稳定字段规范化后计算指纹；不新增 / 不修改 last_run 字段。
    static func canonical(_ lastRun: ScheduleLastRun) -> String? {
        let started = lastRun.started_at ?? ""
        let finished = lastRun.finished_at ?? ""
        let day = lastRun.date ?? ""
        let trigger = lastRun.trigger ?? ""
        let exit = lastRun.exit_code.map(String.init) ?? ""
        let essential = [started, finished, day, trigger, exit].contains { !$0.isEmpty }
        guard essential else { return nil }
        let sources = (lastRun.sources ?? [:])
            .sorted { $0.key < $1.key }
            .map { "\($0.key)=\($0.value)" }
            .joined(separator: ",")
        let conflictsCount = (lastRun.conflicts ?? []).filter { !$0.isEmpty }.count
        let fields: [String: String] = [
            "started_at": started,
            "finished_at": finished,
            "date": day,
            "target": lastRun.target ?? "",
            "trigger": trigger,
            "exit_code": exit,
            "digest_status": lastRun.digest_status ?? "",
            "compile_status": lastRun.compile_status ?? "",
            "sources": sources,
            "conflicts": String(conflictsCount),
        ]
        return fields.keys.sorted().map { "\($0)=\(fields[$0] ?? "")" }.joined(separator: "|")
    }

    static func make(_ lastRun: ScheduleLastRun) -> String? {
        guard let canonical = canonical(lastRun) else { return nil }
        return sha256(canonical)
    }

    static func make(rawData: Data) -> String {
        "raw-" + sha256(data: rawData)
    }

    private static func sha256(_ text: String) -> String {
        sha256(data: Data(text.utf8))
    }

    private static func sha256(data: Data) -> String {
        let digest = SHA256.hash(data: data)
        return digest.map { String(format: "%02x", $0) }.joined()
    }
}

protocol FingerprintPersisting {
    func load() -> String?
    func save(_ fingerprint: String) throws
}

struct UserDefaultsFingerprintStore: FingerprintPersisting {
    let defaults: UserDefaults
    let key: String

    init(defaults: UserDefaults, key: String = ScheduleFingerprintDeduper.defaultsKey) {
        self.defaults = defaults
        self.key = key
    }

    func load() -> String? {
        defaults.string(forKey: key)
    }

    func save(_ fingerprint: String) throws {
        defaults.set(fingerprint, forKey: key)
    }
}

/// 定时摘要去重：进程内集合 + 单个持久化水位；持久化失败只保留内存去重。
final class ScheduleFingerprintDeduper {
    static let defaultsKey = "lastProcessedScheduleFingerprint"

    private var processed: Set<String> = []
    private var ordered: [String] = []
    private let store: FingerprintPersisting

    init(store: FingerprintPersisting) {
        self.store = store
        if let persisted = store.load(), !persisted.isEmpty {
            processed.insert(persisted)
            ordered.append(persisted)
        }
    }

    var latest: String? { ordered.last }

    func isProcessed(_ fingerprint: String) -> Bool {
        processed.contains(fingerprint)
    }

    func markProcessed(_ fingerprint: String) {
        guard processed.insert(fingerprint).inserted else { return }
        ordered.append(fingerprint)
        if ordered.count > 64 {
            let removed = Array(ordered.prefix(ordered.count - 64))
            ordered.removeFirst(ordered.count - 64)
            for item in removed { processed.remove(item) }
        }
        // 持久化写失败只保留内存去重，不影响已经登记的指纹。
        try? store.save(fingerprint)
    }
}

// MARK: - 通知文案构建

enum TaskNotificationStatus: String, Equatable {
    case success
    case partialFailure
    case failure
    case conflict
    case allEmpty
    case cancelled
    case busy

    var suppressesNotification: Bool {
        self == .cancelled || self == .busy
    }
}

struct TaskNotificationSummary: Equatable {
    var batchID: UUID
    var title: String
    var day: String?
    var status: TaskNotificationStatus
    var exitCode: Int32?
    var errorLine: String?
    var failedSources: [String] = []
    var emptySources: [String] = []
    var conflictCount: Int = 0
}

struct ScheduleNotificationInput: Equatable {
    var lastRun: ScheduleLastRun?
    var exitCode: Int?
    var fingerprint: String?
    var fallbackTriggerLabel: String?
    var fallbackDate: String?
}

enum NotificationMessageBuilder {
    static let activityHint = String(localized: "点击查看活动页", bundle: AppLanguage.currentBundle)
    static let scheduleHint = String(localized: "点击查看定时任务", bundle: AppLanguage.currentBundle)

    static func longTask(_ summary: TaskNotificationSummary) -> NotificationMessage? {
        guard !summary.status.suppressesNotification else { return nil }
        let name = NotificationSanitizer.sanitize(summary.title, maxLength: 40)
        let safeName = name.isEmpty ? String(localized: "任务", bundle: AppLanguage.currentBundle) : name
        let title: String
        switch summary.status {
        case .success: title = String(localized: "\(safeName)成功", bundle: AppLanguage.currentBundle)
        case .partialFailure: title = String(localized: "\(safeName)部分失败", bundle: AppLanguage.currentBundle)
        case .failure: title = String(localized: "\(safeName)失败", bundle: AppLanguage.currentBundle)
        case .conflict: title = String(localized: "\(safeName)冲突", bundle: AppLanguage.currentBundle)
        case .allEmpty: title = String(localized: "\(safeName)已跳过", bundle: AppLanguage.currentBundle)
        case .cancelled, .busy: return nil
        }
        var parts: [String] = []
        if let day = summary.day, !day.isEmpty {
            let safeDay = NotificationSanitizer.sanitize(day, maxLength: 20)
            if !safeDay.isEmpty { parts.append(String(localized: "目标 \(safeDay)", bundle: AppLanguage.currentBundle)) }
        }
        switch summary.status {
        case .success:
            if !summary.emptySources.isEmpty {
                parts.append(String(localized: "完成（\(summary.emptySources.count) 个来源为空已跳过）", bundle: AppLanguage.currentBundle))
            } else {
                parts.append(String(localized: "全部完成", bundle: AppLanguage.currentBundle))
            }
        case .partialFailure:
            let failed = summary.failedSources.joined(separator: "、")
            parts.append(failed.isEmpty ? String(localized: "部分来源失败", bundle: AppLanguage.currentBundle) : String(localized: "部分来源失败（\(failed)）", bundle: AppLanguage.currentBundle))
        case .failure:
            let error = NotificationSanitizer.sanitize(summary.errorLine, maxLength: 80)
            if !error.isEmpty {
                parts.append(error)
            } else if let code = summary.exitCode, code != 0 {
                parts.append(ExitStatusPresentation.fallbackReason(for: Int32(code)))
            } else {
                parts.append(NotificationSanitizer.genericFailureBody)
            }
        case .conflict:
            let count = max(1, summary.conflictCount)
            let error = NotificationSanitizer.sanitize(summary.errorLine, maxLength: 80)
            parts.append(error.isEmpty ? String(localized: "发现 \(count) 个冲突", bundle: AppLanguage.currentBundle) : String(localized: "冲突 \(count) 个：\(error)", bundle: AppLanguage.currentBundle))
        case .allEmpty:
            parts.append(String(localized: "所有来源均为空，已跳过后续步骤", bundle: AppLanguage.currentBundle))
        case .cancelled, .busy:
            return nil
        }
        parts.append(activityHint)
        let body = parts.filter { !$0.isEmpty }.joined(separator: " · ")
        let safeBody = NotificationSanitizer.sanitize(body, maxLength: 140)
        guard !safeBody.isEmpty else { return nil }
        return NotificationMessage(
            identifier: "longtask-\(summary.batchID.uuidString)-\(summary.status.rawValue)",
            title: title,
            body: safeBody,
            destination: .activity
        )
    }

    /// 待办提醒：只在存在未完成待办时调用；只报数量，不放待办正文，避免通知泄露隐私。
    static func todoReminder(day: String, openCount: Int, highCount: Int) -> NotificationMessage? {
        guard openCount > 0 else { return nil }
        let safeDay = NotificationSanitizer.sanitize(day, maxLength: 20)
        let title = NotificationSanitizer.sanitize(String(localized: "未完成待办 \(openCount) 条", bundle: AppLanguage.currentBundle), maxLength: 60)
        var parts: [String] = []
        if !safeDay.isEmpty { parts.append(safeDay) }
        if highCount > 0 { parts.append(String(localized: "高优先级 \(highCount) 条", bundle: AppLanguage.currentBundle)) }
        parts.append(String(localized: "点击查看总览", bundle: AppLanguage.currentBundle))
        let body = NotificationSanitizer.sanitize(
            parts.joined(separator: " · "),
            maxLength: 140
        )
        guard !title.isEmpty, !body.isEmpty else { return nil }
        return NotificationMessage(
            identifier: "todo-\(safeDay)-\(openCount)-\(highCount)",
            title: title,
            body: body,
            destination: .todo
        )
    }

    static func schedule(_ input: ScheduleNotificationInput) -> NotificationMessage? {
        enum Outcome { case success, conflict, failure, finished }
        let lastRun = input.lastRun
        let code = lastRun?.exit_code ?? input.exitCode
        let conflicts = (lastRun?.conflicts ?? []).map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        let errors = (lastRun?.errors ?? []).map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        let conflictText = !conflicts.isEmpty
            || code == 4
            || TaskOutcomeClassifier.containsConflictText(errors)
        let outcome: Outcome
        if conflictText {
            outcome = .conflict
        } else if let code {
            outcome = code == 0 ? .success : .failure
        } else if !errors.isEmpty {
            outcome = .failure
        } else {
            outcome = .finished
        }
        var parts: [String] = []
        let date = lastRun?.date ?? input.fallbackDate
        if let date, !date.isEmpty {
            let safeDate = NotificationSanitizer.sanitize(date, maxLength: 20)
            if !safeDate.isEmpty { parts.append(String(localized: "目标 \(safeDate)", bundle: AppLanguage.currentBundle)) }
        }
        let trigger = scheduleTriggerLabel(lastRun: lastRun, fallback: input.fallbackTriggerLabel)
        if !trigger.isEmpty { parts.append(trigger) }
        switch outcome {
        case .success:
            parts.append(String(localized: "执行成功", bundle: AppLanguage.currentBundle))
        case .conflict:
            let conflictSample = conflicts.first ?? errors.first
            let safeConflict = NotificationSanitizer.sanitize(conflictSample, maxLength: 80)
            let count = max(1, conflicts.count)
            if safeConflict.isEmpty {
                parts.append(String(localized: "发现 \(count) 个冲突", bundle: AppLanguage.currentBundle))
            } else {
                parts.append(String(localized: "冲突 \(count) 个：\(safeConflict)", bundle: AppLanguage.currentBundle))
            }
        case .failure:
            let safeError = NotificationSanitizer.sanitize(errors.first, maxLength: 80)
            if !safeError.isEmpty {
                parts.append(safeError)
            } else if let code, code != 0 {
                parts.append(ExitStatusPresentation.fallbackReason(for: Int32(code)))
            } else {
                parts.append(NotificationSanitizer.genericFailureBody)
            }
        case .finished:
            let safeError = NotificationSanitizer.sanitize(errors.first, maxLength: 80)
            if !safeError.isEmpty {
                parts.append(safeError)
            } else {
                parts.append(NotificationSanitizer.genericFailureBody)
            }
        }
        if outcome == .failure || outcome == .conflict {
            parts.append(String(localized: "可点击打开并重跑", bundle: AppLanguage.currentBundle))
        }
        parts.append(scheduleHint)
        let body = NotificationSanitizer.sanitize(parts.joined(separator: " · "), maxLength: 140)
        guard !body.isEmpty else { return nil }
        let identifierPart = input.fingerprint ?? "unknown"
        let title: String
        switch outcome {
        case .success: title = String(localized: "定时任务成功", bundle: AppLanguage.currentBundle)
        case .conflict: title = String(localized: "定时任务冲突", bundle: AppLanguage.currentBundle)
        case .failure: title = String(localized: "定时任务失败", bundle: AppLanguage.currentBundle)
        case .finished: title = String(localized: "定时任务已结束", bundle: AppLanguage.currentBundle)
        }
        return NotificationMessage(
            identifier: "schedule-\(identifierPart)",
            title: title,
            body: body,
            destination: .schedule
        )
    }

    private static func scheduleTriggerLabel(lastRun: ScheduleLastRun?, fallback: String?) -> String {
        if let label = lastRun?.trigger_label, !label.isEmpty { return label }
        if let fallback, !fallback.isEmpty { return fallback }
        guard let trigger = lastRun?.trigger, !trigger.isEmpty else { return "" }
        switch trigger {
        case "scheduled": return String(localized: "到点执行", bundle: AppLanguage.currentBundle)
        case "catchup": return String(localized: "自动补跑", bundle: AppLanguage.currentBundle)
        case "retry": return String(localized: "自动重试", bundle: AppLanguage.currentBundle)
        case "manual": return String(localized: "手动重跑", bundle: AppLanguage.currentBundle)
        case "now": return String(localized: "立即运行", bundle: AppLanguage.currentBundle)
        default: return trigger
        }
    }
}

// MARK: - 终态与冲突判定

enum TaskOutcomeClassifier {
    private static let conflictKeywords = ["冲突", "conflict", "生成期间笔记被修改", "笔记被修改"]

    static func containsConflictText(_ lines: [String]) -> Bool {
        for line in lines {
            let lower = line.lowercased()
            if conflictKeywords.contains(where: { lower.contains($0) }) { return true }
        }
        return false
    }

    static func isConflict(exitCode: Int32, outputLines: [String]) -> Bool {
        if exitCode == PipelineExit.summaryConflict { return true }
        return containsConflictText(outputLines)
    }

    /// 从输出尾部找第一条像错误的安全摘要行；不把整段日志交给通知。
    static func firstErrorLine(in lines: [String]) -> String? {
        let keywords = ["error", "错误", "失败", "exception", "traceback", "err:", "fatal", "modify", "冲突", "修改"]
        for raw in lines {
            let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty, !line.hasPrefix("$") else { continue }
            let lower = line.lowercased()
            if keywords.contains(where: { lower.contains($0) }) {
                return line
            }
        }
        return nil
    }
}

enum ScheduleRetryPolicy {
    static let autoAttemptsMax = 2
    static let catchUpWindowDays = 3

    /// 自动调度触发失败且目标记录仍为 failed_retry_pending 时暂不通知。
    /// 记录缺失 / 解析失败时不抑制（按只发一次保守处理）。
    static func isRetryPending(lastRun: ScheduleLastRun, state: ScheduleState?) -> Bool {
        guard let trigger = lastRun.trigger,
              ["scheduled", "catchup", "retry"].contains(trigger)
        else { return false }
        guard let exitCode = lastRun.exit_code, exitCode != 0 else { return false }
        guard let state, let target = lastRun.date, !target.isEmpty,
              let record = state.records.first(where: { $0.target == target })
        else { return false }
        guard record.state == "failed" else { return false }
        if (record.auto_attempts ?? 0) >= autoAttemptsMax { return false }
        if let slot = parseISO(record.slot_at),
           let cutoff = Calendar(identifier: .gregorian).date(byAdding: .day, value: -catchUpWindowDays, to: Date()),
           slot < cutoff {
            return false
        }
        return true
    }

    private static func parseISO(_ raw: String?) -> Date? {
        guard let raw, !raw.isEmpty else { return nil }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        if let date = formatter.date(from: raw) { return date }
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.date(from: raw)
    }
}

// MARK: - 通知偏好共享文件

enum NotificationPreferenceFile {
    static var defaultURL: URL { SiftConfigDirectory.current.notificationsFileURL }

    /// 按注入的环境与主目录解析默认路径（测试用，避免触碰真实目录）。
    static func resolvedURL(environment: [String: String], homeDirectory: URL) -> URL {
        SiftConfigDirectory(environment: environment, homeDirectory: homeDirectory).notificationsFileURL
    }

    static func payload(enabled: Bool) -> Data {
        Data("{\n  \"version\": 1,\n  \"enabled\": \(enabled ? "true" : "false")\n}\n".utf8)
    }

    /// 原子写入共享偏好；权限 0600；任何失败都静默忽略。
    @discardableResult
    static func write(enabled: Bool, to url: URL = defaultURL) -> Bool {
        let fileManager = FileManager.default
        do {
            try fileManager.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            let data = payload(enabled: enabled)
            let tmp = url.deletingLastPathComponent()
                .appendingPathComponent(".notifications.\(UUID().uuidString).tmp")
            try data.write(to: tmp, options: .atomic)
            try fileManager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tmp.path)
            if fileManager.fileExists(atPath: url.path) {
                _ = try fileManager.replaceItemAt(url, withItemAt: tmp)
            } else {
                try fileManager.moveItem(at: tmp, to: url)
            }
            try? fileManager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
            return true
        } catch {
            return false
        }
    }
}
