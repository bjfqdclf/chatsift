import Combine
import Foundation

/// 一组聚合统计，对应 CLI `usage --json` 的 bucket 字段。
struct ModelUsageBucket: Equatable, Decodable {
    var calls: Int = 0
    var ok: Int = 0
    var error: Int = 0
    var unavailable: Int = 0
    var promptTokens: Int = 0
    var completionTokens: Int = 0
    var totalTokens: Int = 0

    enum CodingKeys: String, CodingKey {
        case calls
        case ok
        case error
        case unavailable
        case promptTokens = "prompt_tokens"
        case completionTokens = "completion_tokens"
        case totalTokens = "total_tokens"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        calls = max(0, try container.decodeIfPresent(Int.self, forKey: .calls) ?? 0)
        ok = max(0, try container.decodeIfPresent(Int.self, forKey: .ok) ?? 0)
        error = max(0, try container.decodeIfPresent(Int.self, forKey: .error) ?? 0)
        unavailable = max(0, try container.decodeIfPresent(Int.self, forKey: .unavailable) ?? 0)
        promptTokens = max(0, try container.decodeIfPresent(Int.self, forKey: .promptTokens) ?? 0)
        completionTokens = max(0, try container.decodeIfPresent(Int.self, forKey: .completionTokens) ?? 0)
        totalTokens = max(0, try container.decodeIfPresent(Int.self, forKey: .totalTokens) ?? 0)
    }

    /// 已返回真实用量的调用数（排除失败与未返回用量）。
    var countedCalls: Int { max(0, calls - error - unavailable) }
}

/// 一次模型调用的用量记录。
struct ModelUsageRecord: Identifiable, Equatable, Decodable {
    let timestamp: String
    let date: String
    let operation: String
    let model: String
    let status: String
    let promptTokens: Int?
    let completionTokens: Int?
    let totalTokens: Int?
    let durationMs: Int?
    var occurrence: Int = 0

    var id: String {
        "\(timestamp)|\(operation)|\(model)|\(status)|\(totalTokens ?? -1)|\(occurrence)"
    }

    enum CodingKeys: String, CodingKey {
        case timestamp
        case date
        case operation
        case model
        case status
        case promptTokens = "prompt_tokens"
        case completionTokens = "completion_tokens"
        case totalTokens = "total_tokens"
        case durationMs = "duration_ms"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        timestamp = try container.decodeIfPresent(String.self, forKey: .timestamp) ?? ""
        date = try container.decodeIfPresent(String.self, forKey: .date) ?? ""
        operation = try container.decodeIfPresent(String.self, forKey: .operation) ?? "unknown"
        model = try container.decodeIfPresent(String.self, forKey: .model) ?? ""
        status = try container.decodeIfPresent(String.self, forKey: .status) ?? "ok"
        promptTokens = Self.nonNegative(container, .promptTokens)
        completionTokens = Self.nonNegative(container, .completionTokens)
        totalTokens = Self.nonNegative(container, .totalTokens)
        durationMs = Self.nonNegative(container, .durationMs)
    }

    private static func nonNegative(_ container: KeyedDecodingContainer<CodingKeys>, _ key: CodingKeys) -> Int? {
        guard let value = try? container.decodeIfPresent(Int.self, forKey: key), value >= 0 else { return nil }
        return value
    }
}

/// 按操作 / 模型 / 日期聚合的一行。
struct ModelUsageBreakdownRow: Identifiable, Equatable {
    let key: String
    let title: String
    let bucket: ModelUsageBucket

    var id: String { key }
}

/// `sift usage --json` 的结构化结果。
struct ModelUsageResponse: Equatable {
    var days: Int
    var operation: String?
    var model: String?
    var totals: ModelUsageBucket
    var byOperation: [ModelUsageBreakdownRow]
    var byModel: [ModelUsageBreakdownRow]
    var byDate: [ModelUsageBreakdownRow]
    var records: [ModelUsageRecord]
}

enum ModelUsageStatus: String {
    case ok
    case error
    case unavailable
    case unknown

    init(raw: String) {
        switch raw.lowercased() {
        case "ok": self = .ok
        case "error": self = .error
        case "unavailable": self = .unavailable
        default: self = .unknown
        }
    }

    var title: String {
        switch self {
        case .ok: String(localized: "成功", bundle: AppLanguage.currentBundle)
        case .error: String(localized: "失败", bundle: AppLanguage.currentBundle)
        case .unavailable: String(localized: "用量未知", bundle: AppLanguage.currentBundle)
        case .unknown: String(localized: "未知", bundle: AppLanguage.currentBundle)
        }
    }
}

/// 纯逻辑：参数拼装、JSON 解析、格式化与错误摘要。
enum ModelUsageCLI {
    static let maxOutputBytes = 4 * 1024 * 1024
    static let maxMessageLength = 160
    static let defaultDays = 30
    static let defaultLimit = 100
    static let dayOptions: [Int] = [7, 30, 90, 0]

    static let missingCLIMessage = String(localized: "未找到 sift，请先在「设置」里指定路径", bundle: AppLanguage.currentBundle)
    static let unsupportedMessage = String(localized: "当前 sift CLI 不支持用量查询，请更新 CLI 后重试", bundle: AppLanguage.currentBundle)
    static let parseFailureMessage = String(localized: "用量数据解析失败，请更新 sift CLI 后重试", bundle: AppLanguage.currentBundle)
    static let timeoutMessage = String(localized: "加载模型用量超时", bundle: AppLanguage.currentBundle)
    static let oversizedMessage = String(localized: "用量结果过大，已中断", bundle: AppLanguage.currentBundle)

    static func arguments(
        days: Int = defaultDays,
        operation: String? = nil,
        model: String? = nil,
        limit: Int = defaultLimit
    ) -> [String] {
        var args = ["usage", "--json", "--days", String(max(0, days)), "--limit", String(max(0, limit))]
        if let operation, !operation.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            args += ["--operation", operation.trimmingCharacters(in: .whitespacesAndNewlines)]
        }
        if let model, !model.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            args += ["--model", model.trimmingCharacters(in: .whitespacesAndNewlines)]
        }
        return args
    }

    static func windowTitle(days: Int) -> String {
        days <= 0 ? String(localized: "全部时间", bundle: AppLanguage.currentBundle) : String(localized: "最近 \(days) 天", bundle: AppLanguage.currentBundle)
    }

    static func dayLabel(_ days: Int) -> String {
        days <= 0 ? String(localized: "全部", bundle: AppLanguage.currentBundle) : String(localized: "\(days) 天", bundle: AppLanguage.currentBundle)
    }

    private struct RawResponse: Decodable {
        let days: Int?
        let operation: String?
        let model: String?
        let totals: ModelUsageBucket
        let byOperation: [String: ModelUsageBucket]
        let byModel: [String: ModelUsageBucket]
        let byDate: [String: ModelUsageBucket]
        let records: [ModelUsageRecord]

        enum CodingKeys: String, CodingKey {
            case days
            case operation
            case model
            case totals
            case byOperation = "by_operation"
            case byModel = "by_model"
            case byDate = "by_date"
            case records
        }
    }

    /// 严格解析：顶层必须是对象，totals / 聚合字典 / 记录数组必须存在且类型正确；
    /// 未知字段忽略，损坏记录项使整份返回 nil。
    static func parse(_ stdout: String) -> ModelUsageResponse? {
        guard let object = extractJSONObject(from: stdout),
              let data = object.data(using: .utf8),
              let raw = try? JSONDecoder().decode(RawResponse.self, from: data) else {
            return nil
        }
        let records = raw.records.enumerated().map { index, record -> ModelUsageRecord in
            var copy = record
            copy.occurrence = index
            return copy
        }
        return ModelUsageResponse(
            days: max(0, raw.days ?? defaultDays),
            operation: raw.operation?.isEmpty == true ? nil : raw.operation,
            model: raw.model?.isEmpty == true ? nil : raw.model,
            totals: raw.totals,
            byOperation: rows(from: raw.byOperation, title: { $0.isEmpty ? String(localized: "（未记录）", bundle: AppLanguage.currentBundle) : $0 }),
            byModel: rows(from: raw.byModel, title: { $0.isEmpty ? String(localized: "（未记录）", bundle: AppLanguage.currentBundle) : $0 }),
            byDate: raw.byDate
                .map { ModelUsageBreakdownRow(key: $0.key, title: $0.key, bucket: $0.value) }
                .sorted { $0.key < $1.key },
            records: records
        )
    }

    private static func rows(
        from map: [String: ModelUsageBucket],
        title: (String) -> String
    ) -> [ModelUsageBreakdownRow] {
        map.map { ModelUsageBreakdownRow(key: $0.key, title: title($0.key), bucket: $0.value) }
            .sorted { lhs, rhs in
                if lhs.bucket.calls != rhs.bucket.calls { return lhs.bucket.calls > rhs.bucket.calls }
                return lhs.key.localizedStandardCompare(rhs.key) == .orderedAscending
            }
    }

    static func extractJSONObject(from text: String) -> String? {
        guard let first = text.firstIndex(of: "{"),
              let last = text.lastIndex(of: "}"),
              first < last else { return nil }
        return String(text[first...last])
    }

    // MARK: - 格式化

    static func tokenText(_ value: Int?) -> String {
        guard let value else { return String(localized: "用量未知", bundle: AppLanguage.currentBundle) }
        return group(max(0, value))
    }

    /// 固定逗号千分位，不依赖系统地区设置。
    static func group(_ value: Int) -> String {
        let digits = String(max(0, value))
        guard digits.count > 3 else { return digits }
        var result = ""
        for (offset, character) in digits.enumerated() {
            if offset > 0, (digits.count - offset) % 3 == 0 {
                result.append(",")
            }
            result.append(character)
        }
        return result
    }

    static func tokensText(_ value: Int?) -> String {
        guard let value else { return String(localized: "用量未知", bundle: AppLanguage.currentBundle) }
        return "\(tokenText(value)) tokens"
    }

    static func durationText(_ milliseconds: Int?) -> String {
        guard let milliseconds, milliseconds >= 0 else { return "—" }
        if milliseconds < 1000 { return "\(milliseconds) ms" }
        let seconds = Double(milliseconds) / 1000
        return String(format: "%.2f s", locale: Locale(identifier: "en_US_POSIX"), seconds)
    }

    static func callSummary(_ bucket: ModelUsageBucket) -> String {
        var parts = [String(localized: "\(bucket.calls) 次", bundle: AppLanguage.currentBundle)]
        if bucket.error > 0 { parts.append(String(localized: "失败 \(bucket.error)", bundle: AppLanguage.currentBundle)) }
        if bucket.unavailable > 0 { parts.append(String(localized: "用量未知 \(bucket.unavailable)", bundle: AppLanguage.currentBundle)) }
        return parts.joined(separator: " · ")
    }

    static func tokenBreakdown(_ bucket: ModelUsageBucket) -> String {
        String(localized: "输入 \(tokenText(bucket.promptTokens)) / 输出 \(tokenText(bucket.completionTokens))", bundle: AppLanguage.currentBundle)
    }

    static func timestampDisplay(_ raw: String) -> String {
        // 形如 2026-12-29T10:20:30+08:00，只展示日期与时分。
        guard raw.count >= 16 else { return raw }
        let datePart = raw.prefix(10)
        let timeStart = raw.index(raw.startIndex, offsetBy: 11)
        let timeEnd = raw.index(timeStart, offsetBy: 5, limitedBy: raw.endIndex) ?? raw.endIndex
        return "\(datePart) \(raw[timeStart..<timeEnd])"
    }

    static func statusTitle(_ raw: String) -> String {
        ModelUsageStatus(raw: raw).title
    }

    // MARK: - 错误摘要

    static func failureMessage(stderr: String, stdout: String = "", exitCode: Int32) -> String {
        let raw = [stderr, stdout]
            .compactMap { text in
                text.split(whereSeparator: \.isNewline)
                    .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
                    .first(where: { !$0.isEmpty })
            }
            .first
        let fallback = String(localized: "加载模型用量失败（\(ExitStatusPresentation.shortTitle(for: exitCode))）", bundle: AppLanguage.currentBundle)
        return clip(redactPaths(raw ?? fallback))
    }

    static func redactPaths(_ text: String) -> String {
        let pattern = "(?<![A-Za-z0-9_])/[^\\s\"'()\\[\\]{}<>，。；：,;:]+"
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return regex.stringByReplacingMatches(in: text, range: range, withTemplate: String(localized: "<路径>", bundle: AppLanguage.currentBundle))
    }

    static func clip(_ text: String, limit: Int = maxMessageLength) -> String {
        let single = text
            .split(whereSeparator: \.isNewline)
            .first.map(String.init)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard limit > 0 else { return "" }
        return single.count <= limit ? single : String(single.prefix(limit - 1)) + "…"
    }
}

/// 独立只读用量请求执行器抽象（与 Wiki 检查同构，测试可注入 fake）。
protocol ModelUsageProcessRunning: AnyObject {
    func start(
        binary: URL,
        arguments: [String],
        environment: [String: String],
        onStdout: @escaping (String) -> Void,
        onStderr: @escaping (String) -> Void,
        onExit: @escaping (Int32) -> Void
    ) throws
    func terminateAll()
}

extension WikiLintRunner: ModelUsageProcessRunning {}

enum ModelUsageState: Equatable {
    case idle
    case loading
    case loaded(ModelUsageResponse)
    case failed(String)

    var isLoading: Bool { self == .loading }

    var response: ModelUsageResponse? {
        if case let .loaded(response) = self { return response }
        return nil
    }

    var errorMessage: String? {
        if case let .failed(message) = self { return message }
        return nil
    }
}

/// 模型用量加载器：独立只读子进程，不占用主任务队列 / 公共操作锁，
/// 不写历史、日志或 UserDefaults。
@MainActor
final class ModelUsageStore: ObservableObject {
    @Published private(set) var state: ModelUsageState = .idle
    @Published var days: Int = ModelUsageCLI.defaultDays
    @Published var operation: String?
    @Published var model: String?
    /// 已知筛选选项；首次全量响应后填充，后续被筛掉也保留，避免筛选栏抖动。
    @Published private(set) var operationOptions: [String] = []
    @Published private(set) var modelOptions: [String] = []

    private var generation = 0
    private var timeoutTask: Task<Void, Never>?
    private var stdout = ""
    private var stderr = ""
    private var stdoutBytes = 0
    private var activeKey: String?

    var timeout: TimeInterval = 20
    var runner: ModelUsageProcessRunning = WikiLintRunner()

    struct RequestKey: Equatable {
        let days: Int
        let operation: String?
        let model: String?
    }

    var requestKey: RequestKey {
        RequestKey(days: days, operation: operation, model: model)
    }

    /// 加载用量；已有在途请求会被取消并丢弃旧代次回调。
    func load(binary: URL?, environment: [String: String]) {
        timeoutTask?.cancel()
        timeoutTask = nil
        generation += 1
        let generation = generation
        stdout = ""
        stderr = ""
        stdoutBytes = 0
        runner.terminateAll()
        guard let binary else {
            state = .failed(ModelUsageCLI.missingCLIMessage)
            return
        }
        activeKey = "\(generation)"
        state = .loading
        let args = ModelUsageCLI.arguments(
            days: days,
            operation: operation,
            model: model,
            limit: ModelUsageCLI.defaultLimit
        )
        do {
            try runner.start(
                binary: binary,
                arguments: args,
                environment: environment,
                onStdout: { [weak self] chunk in
                    self?.append(chunk, generation: generation)
                },
                onStderr: { [weak self] chunk in
                    guard let self, self.generation == generation else { return }
                    self.stderr += chunk
                    if self.stderr.count > 8_192 { self.stderr = String(self.stderr.suffix(8_192)) }
                },
                onExit: { [weak self] code in
                    self?.finish(generation: generation, exitCode: code)
                }
            )
        } catch {
            state = .failed(ModelUsageCLI.clip(String(localized: "无法启动用量查询：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)))
            return
        }
        let timeout = max(0.01, timeout)
        timeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.timeout(generation: generation)
        }
    }

    func cancel() {
        timeoutTask?.cancel()
        timeoutTask = nil
        generation += 1
        runner.terminateAll()
        stdout = ""
        stderr = ""
        stdoutBytes = 0
        if state.isLoading { state = .idle }
    }

    private func applyOptions(from response: ModelUsageResponse) {
        if operation == nil && model == nil {
            operationOptions = response.byOperation.map(\.key).filter { !$0.isEmpty }.sorted()
            modelOptions = response.byModel.map(\.key).filter { !$0.isEmpty }.sorted()
        }
        if let operation, !operation.isEmpty, !operationOptions.contains(operation) {
            operationOptions = (operationOptions + [operation]).sorted()
        }
        if let model, !model.isEmpty, !modelOptions.contains(model) {
            modelOptions = (modelOptions + [model]).sorted()
        }
    }

    private func append(_ chunk: String, generation: Int) {
        guard self.generation == generation, state.isLoading else { return }
        stdout += chunk
        stdoutBytes += chunk.utf8.count
        if stdoutBytes > ModelUsageCLI.maxOutputBytes {
            timeoutTask?.cancel()
            timeoutTask = nil
            self.generation += 1
            runner.terminateAll()
            stdout = ""
            stderr = ""
            stdoutBytes = 0
            state = .failed(ModelUsageCLI.oversizedMessage)
        }
    }

    private func timeout(generation: Int) {
        guard self.generation == generation, state.isLoading else { return }
        self.generation += 1
        timeoutTask = nil
        runner.terminateAll()
        stdout = ""
        stderr = ""
        stdoutBytes = 0
        state = .failed(ModelUsageCLI.timeoutMessage)
    }

    private func finish(generation: Int, exitCode: Int32) {
        guard self.generation == generation else { return }
        timeoutTask?.cancel()
        timeoutTask = nil
        let out = stdout
        let err = stderr
        stdout = ""
        stderr = ""
        stdoutBytes = 0
        activeKey = nil
        switch exitCode {
        case 0:
            if let response = ModelUsageCLI.parse(out) {
                applyOptions(from: response)
                state = .loaded(response)
            } else {
                state = .failed(ModelUsageCLI.parseFailureMessage)
            }
        case 2:
            state = .failed(ModelUsageCLI.unsupportedMessage)
        default:
            if let response = ModelUsageCLI.parse(out) {
                applyOptions(from: response)
                state = .loaded(response)
            } else {
                state = .failed(
                    ModelUsageCLI.failureMessage(stderr: err, stdout: out, exitCode: exitCode)
                )
            }
        }
    }
}
