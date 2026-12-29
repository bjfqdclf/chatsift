import Foundation

/// Wiki 两阶段 AI 操作的类型：修复页面 / 合并近义重复。
enum WikiFixOperation: String, Equatable {
    case fix
    case dedupe

    var title: String {
        switch self {
        case .fix: String(localized: "修复", bundle: AppLanguage.currentBundle)
        case .dedupe: String(localized: "合并重复", bundle: AppLanguage.currentBundle)
        }
    }

    var command: String { rawValue }
}

/// 计划里单个页面的 lint 问题摘要。
struct WikiFixIssue: Equatable, Decodable {
    let level: String
    let code: String
    let message: String

    enum CodingKeys: String, CodingKey {
        case level
        case code
        case message
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        level = try container.decodeIfPresent(String.self, forKey: .level) ?? "warn"
        code = try container.decodeIfPresent(String.self, forKey: .code) ?? ""
        message = try container.decodeIfPresent(String.self, forKey: .message) ?? ""
    }
}

/// 计划中拟写入（或合并 / 改写）的页面。
struct WikiFixUpdate: Identifiable, Equatable, Decodable {
    let path: String
    let action: String
    let summary: String
    let issues: [WikiFixIssue]
    let afterContent: String
    let beforeSha256: String

    var id: String { "\(path)|\(action)" }

    enum CodingKeys: String, CodingKey {
        case path
        case action
        case summary
        case issues
        case afterContent = "after_content"
        case beforeSha256 = "before_sha256"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        path = try container.decodeIfPresent(String.self, forKey: .path) ?? ""
        action = try container.decodeIfPresent(String.self, forKey: .action) ?? "fix"
        summary = try container.decodeIfPresent(String.self, forKey: .summary) ?? ""
        issues = try container.decodeIfPresent([WikiFixIssue].self, forKey: .issues) ?? []
        afterContent = try container.decodeIfPresent(String.self, forKey: .afterContent) ?? ""
        beforeSha256 = try container.decodeIfPresent(String.self, forKey: .beforeSha256) ?? ""
    }

    var actionTitle: String {
        switch action {
        case "merge": String(localized: "合并", bundle: AppLanguage.currentBundle)
        case "link": String(localized: "入链改写", bundle: AppLanguage.currentBundle)
        default: String(localized: "修复", bundle: AppLanguage.currentBundle)
        }
    }
}

/// 计划中拟删除的被合并页面。
struct WikiFixDelete: Identifiable, Equatable, Decodable {
    let path: String
    let beforeSha256: String

    var id: String { path }

    enum CodingKeys: String, CodingKey {
        case path
        case beforeSha256 = "before_sha256"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        path = try container.decodeIfPresent(String.self, forKey: .path) ?? ""
        beforeSha256 = try container.decodeIfPresent(String.self, forKey: .beforeSha256) ?? ""
    }
}

/// 应用计划前的哈希保护项（入链页等）。
struct WikiFixGuard: Equatable, Decodable {
    let path: String
    let beforeSha256: String

    enum CodingKeys: String, CodingKey {
        case path
        case beforeSha256 = "before_sha256"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        path = try container.decodeIfPresent(String.self, forKey: .path) ?? ""
        beforeSha256 = try container.decodeIfPresent(String.self, forKey: .beforeSha256) ?? ""
    }
}

/// `sift wiki fix|dedupe --plan --json` 生成的计划。
struct WikiFixPlan: Equatable, Decodable {
    let id: String
    let operation: String
    let createdAt: String
    let root: String
    let model: String
    let updates: [WikiFixUpdate]
    let deletes: [WikiFixDelete]
    let guards: [WikiFixGuard]
    let planPath: String

    enum CodingKeys: String, CodingKey {
        case id
        case operation
        case createdAt = "created_at"
        case root
        case model
        case updates
        case deletes
        case guards
        case planPath = "plan_path"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        operation = try container.decodeIfPresent(String.self, forKey: .operation) ?? ""
        createdAt = try container.decodeIfPresent(String.self, forKey: .createdAt) ?? ""
        root = try container.decodeIfPresent(String.self, forKey: .root) ?? ""
        model = try container.decodeIfPresent(String.self, forKey: .model) ?? ""
        updates = try container.decodeIfPresent([WikiFixUpdate].self, forKey: .updates) ?? []
        deletes = try container.decodeIfPresent([WikiFixDelete].self, forKey: .deletes) ?? []
        guards = try container.decodeIfPresent([WikiFixGuard].self, forKey: .guards) ?? []
        planPath = try container.decodeIfPresent(String.self, forKey: .planPath) ?? ""
    }
}

/// `--apply` 成功后的结构化结果。
struct WikiFixApplyResult: Equatable, Decodable {
    let planId: String
    let operation: String
    let updated: [String]
    let deleted: [String]
    let backups: String

    enum CodingKeys: String, CodingKey {
        case planId = "plan_id"
        case operation
        case updated
        case deleted
        case backups
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        planId = try container.decodeIfPresent(String.self, forKey: .planId) ?? ""
        operation = try container.decodeIfPresent(String.self, forKey: .operation) ?? ""
        updated = try container.decodeIfPresent([String].self, forKey: .updated) ?? []
        deleted = try container.decodeIfPresent([String].self, forKey: .deleted) ?? []
        backups = try container.decodeIfPresent(String.self, forKey: .backups) ?? ""
    }
}

/// CLI 失败时输出的结构化错误（冲突时带 conflicts 列表）。
struct WikiFixFailurePayload: Decodable {
    let error: String?
    let conflicts: [String]?
}

enum WikiFlowFailureKind: Equatable {
    case conflict
    case busy
    case unsupported
    case timeout
    case generic
}

struct WikiFlowFailure: Equatable {
    let message: String
    let conflicts: [String]
    let kind: WikiFlowFailureKind

    init(message: String, conflicts: [String] = [], kind: WikiFlowFailureKind = .generic) {
        self.message = message
        self.conflicts = conflicts
        self.kind = kind
    }

    var isRetryable: Bool {
        kind != .unsupported
    }
}

/// 用户指定的近义页面配对；nil 表示自动查找候选。
struct WikiDedupePair: Equatable {
    var left: String?
    var right: String?
}

/// 两阶段流程状态：生成计划 → 预览 → 应用。
enum WikiFlowPhase: Equatable {
    case idle
    case planning
    case ready(WikiFixPlan)
    case applying(WikiFixPlan)
    case applied(WikiFixApplyResult)
    case failed(WikiFlowFailure)

    var isBusy: Bool {
        switch self {
        case .planning, .applying: true
        default: false
        }
    }

    var plan: WikiFixPlan? {
        switch self {
        case let .ready(plan), let .applying(plan): plan
        default: nil
        }
    }

    var failure: WikiFlowFailure? {
        if case let .failed(failure) = self { return failure }
        return nil
    }
}

/// 纯逻辑：参数、JSON 解析、摘要与失败分类。
enum WikiFixCLI {
    static let maxOutputBytes = 16 * 1024 * 1024
    static let maxMessageLength = 160

    static let missingCLIMessage = String(localized: "未找到 sift，请先在「设置」里指定路径", bundle: AppLanguage.currentBundle)
    static let missingKnowledgeRootMessage = String(localized: "未找到知识库，请先在「设置」里指定项目地址", bundle: AppLanguage.currentBundle)
    static let missingWikiRootMessage = String(localized: "未找到 Wiki 目录，知识库可能尚未编译或 wiki 目录不存在", bundle: AppLanguage.currentBundle)
    static let planParseFailureMessage = String(localized: "计划数据解析失败，请更新 sift CLI 后重试", bundle: AppLanguage.currentBundle)
    static let applyParseFailureMessage = String(localized: "应用结果解析失败，请查看日志或重新检查 Wiki", bundle: AppLanguage.currentBundle)
    static let timeoutMessage = String(localized: "模型操作超时，计划未生成", bundle: AppLanguage.currentBundle)
    static let applyTimeoutMessage = String(localized: "应用计划超时，请重新检查 Wiki 状态", bundle: AppLanguage.currentBundle)
    static let oversizedMessage = String(localized: "模型返回内容过大，已中断", bundle: AppLanguage.currentBundle)
    static let unsupportedMessage = String(localized: "当前 sift CLI 不支持该操作，请更新 CLI 后重试", bundle: AppLanguage.currentBundle)
    static let busyMessage = String(localized: "已有任务正在运行，请稍后再试", bundle: AppLanguage.currentBundle)
    static let conflictFallbackMessage = String(localized: "应用计划前发现页面已被改动或删除，已中止（未写盘，请重新生成计划）", bundle: AppLanguage.currentBundle)

    static func fixPlanArguments(pages: [String] = [], model: String? = nil) -> [String] {
        var args = ["wiki", "fix", "--plan", "--json"]
        for page in pages where !page.isEmpty {
            args += ["--page", page]
        }
        if let model, !model.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            args += ["--model", model.trimmingCharacters(in: .whitespacesAndNewlines)]
        }
        return args
    }

    static func fixApplyArguments(planID: String) -> [String] {
        ["wiki", "fix", "--apply", planID, "--json"]
    }

    static func dedupePlanArguments(left: String? = nil, right: String? = nil, model: String? = nil) -> [String] {
        var args = ["wiki", "dedupe", "--plan", "--json"]
        if let left, let right, !left.isEmpty, !right.isEmpty {
            args += ["--left", left, "--right", right]
        }
        if let model, !model.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            args += ["--model", model.trimmingCharacters(in: .whitespacesAndNewlines)]
        }
        return args
    }

    static func dedupeApplyArguments(planID: String) -> [String] {
        ["wiki", "dedupe", "--apply", planID, "--json"]
    }

    static func extractJSONObject(from text: String) -> String? {
        guard let first = text.firstIndex(of: "{"),
              let last = text.lastIndex(of: "}"),
              first < last else { return nil }
        return String(text[first...last])
    }

    static func parsePlan(_ stdout: String, expectedOperation: WikiFixOperation) -> WikiFixPlan? {
        guard let object = extractJSONObject(from: stdout),
              let data = object.data(using: .utf8),
              let plan = try? JSONDecoder().decode(WikiFixPlan.self, from: data) else {
            return nil
        }
        guard !plan.id.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              plan.operation == expectedOperation.command,
              plan.updates.allSatisfy({ !$0.path.isEmpty }) else {
            return nil
        }
        return plan
    }

    static func parseApplyResult(_ stdout: String) -> WikiFixApplyResult? {
        guard let object = extractJSONObject(from: stdout),
              let data = object.data(using: .utf8),
              let result = try? JSONDecoder().decode(WikiFixApplyResult.self, from: data) else {
            return nil
        }
        guard !result.updated.isEmpty || !result.deleted.isEmpty else { return nil }
        return result
    }

    static let progressPrefixes = ["[修复", "[合并", "[模型输出"]

    /// CLI 进度行（`--progress` / `SIFT_WIKI_PROGRESS` 打到 stderr）：更新界面进度，不算失败原因。
    static func progressText(from line: String) -> String? {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              progressPrefixes.contains(where: { trimmed.hasPrefix($0) }) else { return nil }
        return trimmed
    }

    static func isProgressLine(_ line: String) -> Bool {
        progressText(from: line) != nil
    }

    static func failureMessage(stderr: String, stdout: String = "", exitCode: Int32) -> String {
        if let payload = parseFailurePayload(stdout), let message = payload.error, !message.isEmpty {
            return clip(redactPaths(message))
        }
        let lines = [stderr, stdout]
            .flatMap { $0.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespacesAndNewlines) } }
            .filter {
                !$0.isEmpty
                    && !$0.hasPrefix("报错原文已写入 ")
                    && !$0.hasPrefix("{\"")
                    && !isProgressLine($0)
            }
        if let first = lines.first {
            return clip(redactPaths(first))
        }
        return String(localized: "操作未完成（\(ExitStatusPresentation.shortTitle(for: exitCode))）", bundle: AppLanguage.currentBundle)
    }

    static func failure(
        stderr: String,
        stdout: String = "",
        exitCode: Int32
    ) -> WikiFlowFailure {
        switch exitCode {
        case 5:
            return WikiFlowFailure(message: busyMessage, kind: .busy)
        case 2:
            return WikiFlowFailure(message: unsupportedMessage, kind: .unsupported)
        case 4:
            let payload = parseFailurePayload(stdout)
            let conflicts = payload?.conflicts ?? []
            let message = payload?.error.flatMap { $0.isEmpty ? nil : clip(redactPaths($0)) }
                ?? conflictFallbackMessage
            return WikiFlowFailure(message: message, conflicts: conflicts, kind: .conflict)
        default:
            return WikiFlowFailure(
                message: failureMessage(stderr: stderr, stdout: stdout, exitCode: exitCode),
                kind: .generic
            )
        }
    }

    static func parseFailurePayload(_ stdout: String) -> WikiFixFailurePayload? {
        guard let object = extractJSONObject(from: stdout),
              let data = object.data(using: .utf8) else { return nil }
        return try? JSONDecoder().decode(WikiFixFailurePayload.self, from: data)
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
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .first(where: { !$0.isEmpty }) ?? ""
        guard limit > 0 else { return "" }
        return single.count <= limit ? single : String(single.prefix(limit - 1)) + "…"
    }

    // MARK: - 摘要文案

    static func fixPlanSummary(_ plan: WikiFixPlan) -> String {
        String(localized: "将修复 \(plan.updates.count) 页", bundle: AppLanguage.currentBundle)
    }

    static func dedupePlanSummary(_ plan: WikiFixPlan) -> String {
        let mergeCount = plan.updates.filter { $0.action == "merge" }.count
        let linkCount = plan.updates.filter { $0.action == "link" }.count
        var parts = [String(localized: "合并 \(max(mergeCount, plan.deletes.count)) 对", bundle: AppLanguage.currentBundle)]
        if !plan.deletes.isEmpty { parts.append(String(localized: "删除 \(plan.deletes.count) 页", bundle: AppLanguage.currentBundle)) }
        if linkCount > 0 { parts.append(String(localized: "改写 \(linkCount) 页入链", bundle: AppLanguage.currentBundle)) }
        if mergeCount > plan.deletes.count { parts.append(String(localized: "更新 \(max(0, mergeCount - plan.deletes.count)) 页", bundle: AppLanguage.currentBundle)) }
        return parts.joined(separator: " · ")
    }

    static func applySummary(_ result: WikiFixApplyResult) -> String {
        var parts = [String(localized: "更新 \(result.updated.count) 页", bundle: AppLanguage.currentBundle)]
        if !result.deleted.isEmpty { parts.append(String(localized: "删除 \(result.deleted.count) 页", bundle: AppLanguage.currentBundle)) }
        return parts.joined(separator: "，")
    }
}
