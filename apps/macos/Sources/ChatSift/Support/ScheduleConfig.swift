import Foundation

struct ScheduleAttempt: Codable, Equatable {
    var started_at: String?
    var finished_at: String?
    var trigger: String?
    var exit_code: Int?
    var errors: [String]?
    var digest_status: String?
    var compile_status: String?
    /// 复用来源列表（原样保留后端 `reused_sources` 顺序）。
    ///
    /// 容错解码：缺字段 / `null` / 非数组降级为 `nil`；数组内非字符串元素忽略，
    /// 过滤后为空数组时保留 `[]`（区分「显式为空」与「字段缺失」）。
    /// 自定义 `init(from:)` 放在 extension，保留原有成员构造方式。
    var reused_sources: [String]?
}

extension ScheduleAttempt {
    private enum CodingKeys: String, CodingKey {
        case started_at, finished_at, trigger, exit_code, errors
        case digest_status, compile_status, reused_sources
    }

    private struct ReusedSourceElement: Decodable {
        let value: String?

        init(from decoder: Decoder) throws {
            let container = try decoder.singleValueContainer()
            value = try? container.decode(String.self)
        }
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        started_at = try container.decodeIfPresent(String.self, forKey: .started_at)
        finished_at = try container.decodeIfPresent(String.self, forKey: .finished_at)
        trigger = try container.decodeIfPresent(String.self, forKey: .trigger)
        exit_code = try container.decodeIfPresent(Int.self, forKey: .exit_code)
        errors = try container.decodeIfPresent([String].self, forKey: .errors)
        digest_status = try container.decodeIfPresent(String.self, forKey: .digest_status)
        compile_status = try container.decodeIfPresent(String.self, forKey: .compile_status)
        if let elements = try? container.decodeIfPresent([ReusedSourceElement].self, forKey: .reused_sources) {
            reused_sources = elements.compactMap(\.value)
        } else {
            reused_sources = nil
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(started_at, forKey: .started_at)
        try container.encodeIfPresent(finished_at, forKey: .finished_at)
        try container.encodeIfPresent(trigger, forKey: .trigger)
        try container.encodeIfPresent(exit_code, forKey: .exit_code)
        try container.encodeIfPresent(errors, forKey: .errors)
        try container.encodeIfPresent(digest_status, forKey: .digest_status)
        try container.encodeIfPresent(compile_status, forKey: .compile_status)
        try container.encodeIfPresent(reused_sources, forKey: .reused_sources)
    }
}

struct ScheduleFreshRetryConfirmation: Equatable {
    var target: String
    var reusedSources: [String]
    /// 按当前定时任务来源配置预计会重新调用的来源（展示数量 / 列表，不改变调用范围）。
    var expectedSources: [String] = []

    var alertTitle: String { String(localized: "强制全新重跑 \(target)？", bundle: AppLanguage.currentBundle) }
    var confirmLabel: String { String(localized: "仍要全新重跑", bundle: AppLanguage.currentBundle) }
    var cancelLabel: String { String(localized: "取消", bundle: AppLanguage.currentBundle) }
    var message: String {
        ScheduleRetryUI.freshRetryMessage(
            target: target,
            reusedSources: reusedSources,
            expectedSources: expectedSources
        )
    }
}

/// 定时任务重跑相关的纯函数：版本门控、旧 CLI 拒绝判定、复用来源与确认文案。
enum ScheduleRetryUI {
    static let minimumFreshCLIVersion = "2.0.6"
    static let oldCLIHint = String(localized: "当前 sift CLI 版本较旧，请更新后使用强制全新重跑", bundle: AppLanguage.currentBundle)
    static let unsupportedFreshHint = String(localized: "当前 sift CLI 不支持强制全新重跑，请更新 CLI 后重试", bundle: AppLanguage.currentBundle)
    static let forceFreshEntryTitle = String(localized: "强制全新重跑…", bundle: AppLanguage.currentBundle)
    static let defaultReuseAccessibilityLabel = String(localized: "重新运行（默认复用已成功来源）", bundle: AppLanguage.currentBundle)
    static let forceFreshAccessibilityLabel = String(localized: "强制全新重跑（重新调用所有来源）", bundle: AppLanguage.currentBundle)
    static let forceFreshHelp = String(localized: "强制全新重跑：重新生成所有来源的总结、重新调用 agent / 模型，耗时与额度高于默认复用（需确认）", bundle: AppLanguage.currentBundle)

    /// 已知 CLI 版本可解析且 `< 2.0.6` 时判定不支持 `--fresh`；版本未知 / 无法解析时允许尝试。
    static func isFreshRetrySupported(cliVersion: String?) -> Bool {
        guard let cliVersion,
              let order = CLIManager.compareVersions(cliVersion, minimumFreshCLIVersion)
        else { return true }
        return order >= 0
    }

    static func freshRetryHelp(cliVersion: String?) -> String {
        isFreshRetrySupported(cliVersion: cliVersion) ? forceFreshHelp : oldCLIHint
    }

    static func canStartFreshRetry(
        isRunning: Bool,
        hasBinary: Bool,
        isCheckingPreflight: Bool,
        cliVersion: String?
    ) -> Bool {
        !isRunning && hasBinary && !isCheckingPreflight && isFreshRetrySupported(cliVersion: cliVersion)
    }

    /// 旧 CLI 收到 `--fresh` 时 argparse 以退出码 2 拒绝；普通失败返回 false。
    static func isUnsupportedFreshCLI(exitCode: Int32, stdout: String = "", stderr: String = "") -> Bool {
        guard exitCode == 2 else { return false }
        let text = (stdout + "\n" + stderr).lowercased()
        return text.contains("unrecognized arguments")
            || text.contains("invalid choice")
            || text.contains("usage:")
            || text.contains("error: argument")
            || text.contains("--fresh")
    }

    static func isUnsupportedFreshCLI(exitCode: Int32, output: String) -> Bool {
        isUnsupportedFreshCLI(exitCode: exitCode, stdout: output, stderr: "")
    }

    /// 展示层来源名归一化：去首尾空白、过滤空串并保持首次出现顺序去重。
    static func cleanedSourceNames(_ sources: [String]) -> [String] {
        var seen = Set<String>()
        return sources.compactMap { raw in
            let name = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !name.isEmpty, seen.insert(name).inserted else { return nil }
            return name
        }
    }

    /// attempt 复用标注：按 JSON 原顺序展示，空 / nil 返回 nil；空白名称 trim 后过滤。
    static func attemptReuseLabel(_ sources: [String]?) -> String? {
        let names = cleanedSourceNames(sources ?? [])
        guard !names.isEmpty else { return nil }
        return String(localized: "复用 \(names.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
    }

    /// 单次 attempt 行文本；复用来源为空或缺失时保持原有格式、不追加任何推断。
    static func attemptRowText(
        index: Int,
        when: String,
        finish: String,
        trigger: String,
        outcome: String,
        reusedSources: [String]?
    ) -> String {
        let base = String(localized: "第 \(index) 次 · \(when) ～ \(finish) · \(trigger) · \(outcome)", bundle: AppLanguage.currentBundle)
        guard let reuse = attemptReuseLabel(reusedSources) else { return base }
        return base + " · " + reuse
    }

    /// 成功记录未展开 attempt 行时的复用摘要：取最新 attempt 的 `reused_sources`。
    static func latestAttemptReuseLabel(_ history: [ScheduleAttempt]?) -> String? {
        attemptReuseLabel(history?.last?.reused_sources)
    }

    /// 最近一次执行的复用来源：新后端优先读取 `last_run.reused_sources`，
    /// 旧 state / 旧 CLI 缺字段时从 `last_run.sources` 值为 `reused` 的来源按 key 排序派生；
    /// 名称做 trim 并过滤空白项。
    static func lastRunReusedSources(_ lastRun: ScheduleLastRun?) -> [String] {
        if let explicit = lastRun?.reused_sources {
            return cleanedSourceNames(explicit).sorted()
        }
        guard let sources = lastRun?.sources else { return [] }
        let keys = sources.filter { $0.value == "reused" }.map(\.key)
        return cleanedSourceNames(keys).sorted()
    }

    /// 「最近一次执行」摘要的复用提示；无 `reused` 来源时不显示。
    static func lastRunReusedLabel(_ lastRun: ScheduleLastRun?) -> String? {
        let names = lastRunReusedSources(lastRun)
        guard !names.isEmpty else { return nil }
        return String(localized: "上次复用：\(names.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
    }

    static func freshRetryMessage(
        target: String,
        reusedSources: [String]?,
        expectedSources: [String] = []
    ) -> String {
        var lines = [
            String(localized: "将重新生成所有来源的总结、重新调用 agent / 模型，耗时与额度高于默认复用；自动重试仍复用已成功来源。", bundle: AppLanguage.currentBundle)
        ]
        let expected = cleanedSourceNames(expectedSources)
        if !expected.isEmpty {
            lines.append(String(localized: "预计重新调用 \(expected.count) 个来源：\(expected.joined(separator: "、"))。", bundle: AppLanguage.currentBundle))
        }
        let names = cleanedSourceNames(reusedSources ?? [])
        if !names.isEmpty {
            lines.append(String(localized: "上次复用来源：\(names.joined(separator: "、"))。", bundle: AppLanguage.currentBundle))
        }
        lines.append(String(localized: "目标日期：\(target)。", bundle: AppLanguage.currentBundle))
        return lines.joined(separator: "\n")
    }
}

struct ScheduleLastRun: Codable, Equatable {
    var version: Int?
    var started_at: String?
    var finished_at: String?
    var date: String?
    var target: String?
    var trigger: String?
    var trigger_label: String?
    var exit_code: Int?
    var sources: [String: String]?
    /// 新后端直接输出的复用来源；旧 state / 旧 CLI 缺字段时为 nil，回退从 `sources` 派生。
    var reused_sources: [String]? = nil
    var digest_status: String?
    var compile_status: String?
    var errors: [String]?
    var conflicts: [String]?
}

struct SchedulePreflightIssue: Codable, Equatable {
    var code: String
    var message: String
    var hint: String
}

struct SchedulePreflightResult: Equatable {
    var ok: Bool
    var sources: [String]
    var pipeline: Bool
    var issues: [SchedulePreflightIssue]
}

struct SchedulePreflightFailure: Error, Equatable {
    var message: String
}

struct ScheduleRecord: Codable, Equatable, Identifiable {
    var target: String
    var slot_at: String?
    var state: String?
    var status: String?
    var status_label: String?
    var attempts: Int?
    var auto_attempts: Int?
    var started_at: String?
    var finished_at: String?
    var delay_seconds: Int?
    var last_error: String?
    var retryable: Bool?
    var history: [ScheduleAttempt]?
    var updated_at: String?

    var id: String { target }
}

/// 执行记录卡片的展示规则：区分「到点启动」与「补偿 / 重试」，避免把冷启动耗时当成重试延迟。
enum ScheduleRecordUI {
    /// 到点触发后不足 1 分钟的偏差视为 CLI 冷启动耗时，不叫「延迟」。
    static let startupGraceSeconds = 60

    /// 补跑 / 自动重试 / 手动重跑属于对原定时间的补偿；到点执行与立即运行不是。
    static func isCompensation(trigger: String?) -> Bool {
        switch trigger {
        case "catchup", "retry", "manual": return true
        default: return false
        }
    }

    static func startedLabel(trigger: String?) -> String {
        isCompensation(trigger: trigger) ? String(localized: "实际补偿", bundle: AppLanguage.currentBundle) : String(localized: "实际开始", bundle: AppLanguage.currentBundle)
    }

    /// nil 表示不显示；准点触发的分钟级启动耗时显示为「启动耗时」，真正的延后才显示「延迟」。
    static func delayText(seconds: Int?, trigger: String?) -> String? {
        guard let seconds, seconds > 0 else { return nil }
        let duration = formatDuration(seconds)
        if !isCompensation(trigger: trigger), seconds < startupGraceSeconds {
            return String(localized: "启动耗时 \(duration)", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "延迟 \(duration)", bundle: AppLanguage.currentBundle)
    }

    static func delayHelp(seconds: Int?, trigger: String?) -> String {
        if let seconds, seconds > 0, !isCompensation(trigger: trigger), seconds < startupGraceSeconds {
            return String(localized: "到点触发后 CLI 启动耗时（Python 解释器与配置加载），不是重试", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "实际开始时间晚于原定时间", bundle: AppLanguage.currentBundle)
    }

    static func attemptsText(attempts: Int?, autoAttempts: Int?) -> String {
        String(localized: "执行 \(attempts ?? 0) 次（自动触发 \(autoAttempts ?? 0) 次）", bundle: AppLanguage.currentBundle)
    }

    static func formatDuration(_ seconds: Int) -> String {
        if seconds >= 86400 {
            let days = seconds / 86400
            let hours = (seconds % 86400) / 3600
            return String(localized: "\(days) 天 \(hours) 小时", bundle: AppLanguage.currentBundle)
        }
        if seconds >= 3600 {
            return String(localized: "\(seconds / 3600) 小时 \((seconds % 3600) / 60) 分钟", bundle: AppLanguage.currentBundle)
        }
        if seconds >= 60 {
            return String(localized: "\(seconds / 60) 分钟", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "\(seconds) 秒", bundle: AppLanguage.currentBundle)
    }
}

/// 立即运行（`schedule run --now`）的独立记录，不参与自动补跑 / 重试计划。
struct ScheduleManualRecord: Codable, Equatable, Identifiable {
    var id: String
    var target: String
    var started_at: String?
    var finished_at: String?
    var trigger: String?
    var exit_code: Int?
    var sources: [String: String]?
    var digest_status: String?
    var compile_status: String?
    var errors: [String]?
    var conflicts: [String]?
    var dry_run: Bool?

    private enum CodingKeys: String, CodingKey {
        case id, target, started_at, finished_at, trigger, exit_code
        case sources, digest_status, compile_status, errors, conflicts, dry_run
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        target = try container.decodeIfPresent(String.self, forKey: .target) ?? ""
        started_at = try container.decodeIfPresent(String.self, forKey: .started_at)
        finished_at = try container.decodeIfPresent(String.self, forKey: .finished_at)
        trigger = try container.decodeIfPresent(String.self, forKey: .trigger)
        exit_code = try container.decodeIfPresent(Int.self, forKey: .exit_code)
        sources = try container.decodeIfPresent([String: String].self, forKey: .sources)
        digest_status = try container.decodeIfPresent(String.self, forKey: .digest_status)
        compile_status = try container.decodeIfPresent(String.self, forKey: .compile_status)
        errors = try container.decodeIfPresent([String].self, forKey: .errors)
        conflicts = try container.decodeIfPresent([String].self, forKey: .conflicts)
        dry_run = try container.decodeIfPresent(Bool.self, forKey: .dry_run)
    }

    var resolvedExitCode: Int { exit_code ?? 1 }
    var isFailed: Bool { resolvedExitCode != 0 }
    var statusLabel: String {
        isFailed ? ExitStatusPresentation.shortTitle(for: Int32(clamping: resolvedExitCode)) : String(localized: "成功", bundle: AppLanguage.currentBundle)
    }
}

/// 定时任务的状态与命令拼装。
///
/// 真正的读写与系统调度都由 CLI（`sift schedule show --json` / `set` / `disable` / `remove`）
/// 负责，客户端只解析 JSON、收集输入并原样转交，不复制时间或调度逻辑。
struct ScheduleState: Equatable {
    var configured = false
    var enabled = false
    var installed = false
    var catchUpInstalled = false
    var time = "23:30"
    var target = "today"
    var sources: [AgentSource] = []
    var pipeline = true
    var model = ""
    var nextRun: String?
    var nextTarget: String?
    var platform = ""
    var logPath = ""
    var statePath = ""
    var lastRunPath: String?
    var lastRun: ScheduleLastRun?
    var records: [ScheduleRecord] = []
    var manualRecords: [ScheduleManualRecord] = []
    var preflight: [SchedulePreflightIssue] = []
    var error: String?

    /// 界面状态：已启用且系统调度就位才视为真正在运行。
    var isActive: Bool { configured && enabled && installed }

    /// 对比草稿与已保存配置是否一致（时间按归一化结果比对）。
    ///
    /// 定时任务来源由 CLI 独立保存，只读展示、不在客户端草稿里编辑；
    /// 来源与「常用设置默认来源」不同不算未保存修改。
    func matchesDraft(
        time: String,
        target: String,
        pipeline: Bool
    ) -> Bool {
        guard configured else { return false }
        let normalizedDraft = ScheduleCLI.normalizeTime(time)
        let normalizedSaved = ScheduleCLI.normalizeTime(self.time) ?? self.time
        return normalizedDraft == normalizedSaved
            && target == self.target
            && pipeline == self.pipeline
    }
}

enum ScheduleCLI {
    static let today = "today"
    static let yesterday = "yesterday"

    private struct Payload: Codable {
        var configured: Bool?
        var enabled: Bool?
        var installed: Bool?
        var time: String?
        var target: String?
        var sources: [String]?
        var model: String?
        var pipeline: Bool?
        var next_run: String?
        var next_target: String?
        var platform: String?
        var log_path: String?
        var state_path: String?
        var last_run_path: String?
        var last_run: ScheduleLastRun?
        var catch_up_installed: Bool?
        var records: [ScheduleRecord]?
        var manual_records: [ScheduleManualRecord]?
        var preflight: [SchedulePreflightIssue]?
        var error: String?
    }

    /// 按 `AgentSource.allCases` 的稳定顺序归一化来源列表，避免仅顺序不同被误判为不同配置。
    static func orderedSources(_ sources: [AgentSource]) -> [AgentSource] {
        AgentSource.allCases.filter { sources.contains($0) }
    }

    /// 解析 `sift schedule show --json` 的输出；不是 JSON 时返回 nil。
    static func parseStatus(_ data: Data) -> ScheduleState? {
        guard let payload = try? JSONDecoder().decode(Payload.self, from: data) else { return nil }
        var state = ScheduleState()
        state.configured = payload.configured ?? false
        state.enabled = payload.enabled ?? false
        state.installed = payload.installed ?? false
        if let time = payload.time, !time.isEmpty { state.time = time }
        if let target = payload.target, target == today || target == yesterday {
            state.target = target
        }
        state.sources = (payload.sources ?? []).compactMap(AgentSource.init(rawValue:))
        state.pipeline = payload.pipeline ?? true
        state.model = payload.model ?? ""
        state.nextRun = payload.next_run
        state.nextTarget = payload.next_target
        state.platform = payload.platform ?? ""
        state.logPath = payload.log_path ?? ""
        state.statePath = payload.state_path ?? ""
        state.lastRunPath = payload.last_run_path
        state.lastRun = payload.last_run
        state.catchUpInstalled = payload.catch_up_installed ?? false
        state.records = payload.records ?? []
        var seenManualIDs = Set<String>()
        state.manualRecords = (payload.manual_records ?? []).enumerated().compactMap { index, record in
            var item = record
            if item.id.isEmpty {
                item.id = "manual-\(index)-\(item.target)"
            }
            guard seenManualIDs.insert(item.id).inserted else { return nil }
            return item
        }
        state.preflight = payload.preflight ?? []
        state.error = payload.error
        return state
    }

    /// 解析 `sift schedule preflight --json`；缺少 `ok` 或不是 JSON 时返回 nil。
    static func parsePreflight(_ data: Data) -> SchedulePreflightResult? {
        struct Payload: Codable {
            var ok: Bool?
            var sources: [String]?
            var pipeline: Bool?
            var issues: [SchedulePreflightIssue]?
        }
        guard let payload = try? JSONDecoder().decode(Payload.self, from: data),
              let ok = payload.ok
        else { return nil }
        return SchedulePreflightResult(
            ok: ok,
            sources: payload.sources ?? [],
            pipeline: payload.pipeline ?? true,
            issues: payload.issues ?? []
        )
    }

    /// 拼出 `sift schedule preflight --sources … [--only-summary] --json` 的参数。
    static func preflightArguments(sources: [AgentSource], pipeline: Bool) -> [String] {
        var arguments = ["schedule", "preflight"]
        if !sources.isEmpty {
            arguments += ["--sources", sources.map(\.rawValue).joined(separator: ",")]
        }
        if !pipeline { arguments.append("--only-summary") }
        arguments.append("--json")
        return arguments
    }

    /// 拼出 `sift schedule enable` 的参数；`yes` 用于确认带缺失项继续。
    static func enableArguments(yes: Bool = false) -> [String] {
        var arguments = ["schedule", "enable"]
        if yes { arguments.append("--yes") }
        return arguments
    }

    /// 只读跑一次 `sift schedule preflight` 并解析结果。
    static func preflight(
        binary: URL?,
        arguments: [String],
        environment: [String: String]
    ) -> Result<SchedulePreflightResult, SchedulePreflightFailure> {
        guard let binary else {
            return .failure(SchedulePreflightFailure(message: String(localized: "找不到 sift 可执行文件", bundle: AppLanguage.currentBundle)))
        }
        let process = Process()
        process.executableURL = binary
        process.arguments = arguments
        var env = environment
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        let outPipe = Pipe()
        let errPipe = Pipe()
        process.standardOutput = outPipe
        process.standardError = errPipe
        do {
            try process.run()
        } catch {
            return .failure(SchedulePreflightFailure(message: String(localized: "无法运行 sift：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)))
        }
        let outData = outPipe.fileHandleForReading.readDataToEndOfFile()
        let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        if process.terminationStatus != 0 {
            let text = String(decoding: errData, as: UTF8.self)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            let message = text.isEmpty
                ? String(localized: "启用前检查失败（\(ExitStatusPresentation.shortTitle(for: process.terminationStatus))）", bundle: AppLanguage.currentBundle)
                : text
            return .failure(SchedulePreflightFailure(message: message))
        }
        guard let result = parsePreflight(outData) else {
            return .failure(SchedulePreflightFailure(message: String(localized: "启用前检查返回的不是合法 JSON，请更新 sift CLI 后重试", bundle: AppLanguage.currentBundle)))
        }
        return .success(result)
    }

    /// 拼出 `sift schedule retry <日期>` 的参数；`fresh` 为 true 时追加 `--fresh` 强制全新重跑。
    static func retryArguments(target: String, fresh: Bool = false) -> [String] {
        fresh ? ["schedule", "retry", target, "--fresh"] : ["schedule", "retry", target]
    }

    /// 解析 `HH:MM`（兼容中文全角冒号）；格式/范围不对返回 nil。
    static func parseTime(_ raw: String) -> (hour: Int, minute: Int)? {
        let normalized = raw
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "：", with: ":")
        let parts = normalized.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2,
              !parts[0].isEmpty, !parts[1].isEmpty,
              parts[0].allSatisfy(\.isNumber), parts[1].allSatisfy(\.isNumber),
              let hour = Int(parts[0]), let minute = Int(parts[1]),
              (0...23).contains(hour), (0...59).contains(minute)
        else { return nil }
        return (hour, minute)
    }

    /// 归一化 `HH:MM`；格式/范围不对返回 nil。
    static func normalizeTime(_ raw: String) -> String? {
        guard let parsed = parseTime(raw) else { return nil }
        return formatTime(hour: parsed.hour, minute: parsed.minute)
    }

    static func formatTime(hour: Int, minute: Int) -> String {
        String(format: "%02d:%02d", max(0, min(23, hour)), max(0, min(59, minute)))
    }

    /// 供 `DatePicker` 使用的固定 `Asia/Shanghai` 日历，避免跟随系统时区导致墙钟时间漂移。
    static var shanghaiCalendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Shanghai") ?? .current
        return calendar
    }

    /// 把 `HH:MM` 转成上海时区的当天参考时间，供 `DatePicker` 绑定。
    static func pickerDate(from time: String, fallback: String = "23:30") -> Date {
        let parsed = parseTime(time) ?? parseTime(fallback) ?? (23, 30)
        var components = shanghaiCalendar.dateComponents([.year, .month, .day], from: Date())
        components.hour = parsed.hour
        components.minute = parsed.minute
        components.second = 0
        return shanghaiCalendar.date(from: components) ?? Date()
    }

    /// 从 `DatePicker` 的值提取上海时区的 `HH:MM`。
    static func timeString(from date: Date) -> String {
        let components = shanghaiCalendar.dateComponents([.hour, .minute], from: date)
        return formatTime(hour: components.hour ?? 0, minute: components.minute ?? 0)
    }

    /// 读取定时任务日志末尾若干行（只读），文件不存在或为空时返回 nil。
    static func readRecentLog(path: String, maxLines: Int = 60) -> String? {
        guard !path.isEmpty else { return nil }
        let url = URL(fileURLWithPath: path)
        guard FileManager.default.fileExists(atPath: url.path),
              let content = try? String(contentsOf: url, encoding: .utf8)
        else { return nil }
        let trimmed = content.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        let lines = trimmed.components(separatedBy: .newlines)
        let tail = lines.count > maxLines ? Array(lines.suffix(maxLines)) : lines
        return tail.joined(separator: "\n")
    }

    /// 拼出 `sift schedule set …` 的参数。
    static func setArguments(
        time: String,
        target: String,
        sources: [AgentSource],
        pipeline: Bool,
        model: String,
        yes: Bool = false
    ) -> [String] {
        var arguments = ["schedule", "set", "--time", time, "--target", target]
        if !sources.isEmpty {
            arguments += ["--sources", sources.map(\.rawValue).joined(separator: ",")]
        }
        let trimmed = model.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty { arguments += ["--model", trimmed] }
        if !pipeline { arguments.append("--only-summary") }
        if yes { arguments.append("--yes") }
        return arguments
    }

    /// 同步读一次状态；失败时带回 error，界面仍可显示配置/安装失败原因。
    static func load(binary: URL?, environment: [String: String]) -> ScheduleState {
        guard let binary else {
            var state = ScheduleState()
            state.error = String(localized: "找不到 sift 可执行文件", bundle: AppLanguage.currentBundle)
            return state
        }
        let process = Process()
        process.executableURL = binary
        process.arguments = ["schedule", "show", "--json"]
        var env = environment
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        do {
            try process.run()
        } catch {
            var state = ScheduleState()
            state.error = String(localized: "读取定时任务失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)
            return state
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            var state = ScheduleState()
            let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            state.error = text.isEmpty ? String(localized: "读取定时任务失败（\(ExitStatusPresentation.shortTitle(for: process.terminationStatus))）", bundle: AppLanguage.currentBundle) : text
            return state
        }
        return parseStatus(data) ?? {
            var state = ScheduleState()
            state.error = String(localized: "定时任务状态不是合法 JSON", bundle: AppLanguage.currentBundle)
            return state
        }()
    }
}
