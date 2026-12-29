import Foundation

/// `sift mcp status --json` 的一个 agent 结果。
struct McpPathAgentStatus: Codable, Equatable, Identifiable, Sendable {
    let agent: String
    let label: String
    let path: String
    let registered: Bool
    let expected: [String: String]
    let configured: [String: String]?
    let state: String
    let error: String?
    let mismatchedKeys: [String]
    let current: [String: String?]?
    let cannotCompare: Bool

    var id: String { agent }

    enum CodingKeys: String, CodingKey {
        case agent, label, path, registered, expected, configured, state, error
        case mismatchedKeys = "mismatched_keys"
        case current
        case cannotCompare = "cannot_compare"
    }

    init(
        agent: String,
        label: String,
        path: String,
        registered: Bool,
        expected: [String: String],
        configured: [String: String]?,
        state: String,
        error: String? = nil,
        mismatchedKeys: [String] = [],
        current: [String: String?]? = nil,
        cannotCompare: Bool = false
    ) {
        self.agent = agent
        self.label = label
        self.path = path
        self.registered = registered
        self.expected = expected
        self.configured = configured
        self.state = state
        self.error = error
        self.mismatchedKeys = mismatchedKeys
        self.current = current
        self.cannotCompare = cannotCompare
    }

    var isStale: Bool { state == "stale" }
    var isMissingEnv: Bool { state == "missing_env" }
    var isUnreadable: Bool { state == "unreadable" }
    var needsSync: Bool { isStale || isMissingEnv }

    /// 当前值：优先用 configured，current 只作补充（旧 CLI / 缺键时可能为 null）。
    func oldValue(for key: String) -> String? {
        if let value = configured?[key], !value.isEmpty { return value }
        if let value = current?[key] ?? nil, !value.isEmpty { return value }
        return nil
    }

    /// 集成页与确认框里的一行差异说明。
    var pathChangeDescription: String {
        if isMissingEnv {
            if expected.isEmpty || expected.keys.contains(where: { $0.isEmpty }) {
                return String(localized: "MCP 未绑定当前库路径", bundle: AppLanguage.currentBundle)
            }
            let expectedText = expected
                .sorted { $0.key < $1.key }
                .map { "\($0.key)=\($0.value)" }
                .joined(separator: "、")
            return String(localized: "MCP 未绑定当前库路径（期望 \(expectedText)）", bundle: AppLanguage.currentBundle)
        }
        guard isStale else { return "" }
        let keys = mismatchedKeys.isEmpty ? expected.keys.sorted() : mismatchedKeys
        let parts = keys.map { key -> String in
            let old = oldValue(for: key) ?? String(localized: "（未设置）", bundle: AppLanguage.currentBundle)
            let new = expected[key] ?? String(localized: "（未设置）", bundle: AppLanguage.currentBundle)
            return "\(key)：\(old) → \(new)"
        }
        if parts.isEmpty {
            return String(localized: "MCP 仍指向旧库", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "MCP 仍指向旧库（\(parts.joined(separator: "；"))）", bundle: AppLanguage.currentBundle)
    }

    /// 确认框里紧凑的旧 → 新路径摘要。
    var compactPathChange: String {
        if isMissingEnv {
            let expectedText = expected
                .sorted { $0.key < $1.key }
                .map { "\($0.key)=\($0.value)" }
                .joined(separator: "、")
            return expectedText.isEmpty ? String(localized: "未绑定当前库路径", bundle: AppLanguage.currentBundle) : String(localized: "未绑定 → \(expectedText)", bundle: AppLanguage.currentBundle)
        }
        let keys = mismatchedKeys.isEmpty ? expected.keys.sorted() : mismatchedKeys
        let parts = keys.map { key -> String in
            let old = oldValue(for: key) ?? String(localized: "未设置", bundle: AppLanguage.currentBundle)
            let new = expected[key] ?? String(localized: "未设置", bundle: AppLanguage.currentBundle)
            return "\(old) → \(new)"
        }
        return parts.isEmpty ? String(localized: "旧路径 → 当前库路径", bundle: AppLanguage.currentBundle) : parts.joined(separator: "；")
    }
}

/// `sift mcp status --json` 的顶层结构。
struct McpPathCheck: Codable, Equatable, Sendable {
    let expected: [String: String]
    let agents: [McpPathAgentStatus]
    let stale: [String]

    var cannotCompare: Bool { expected.isEmpty }

    /// 需要用户确认同步的项：只包含 stale / missing_env，不包含 unreadable 与未注册。
    var syncTargets: [McpPathAgentStatus] {
        guard !cannotCompare else { return [] }
        return agents.filter(\.needsSync)
    }

    var needsSync: Bool { !syncTargets.isEmpty }
    var unreadableAgents: [McpPathAgentStatus] { agents.filter(\.isUnreadable) }

    var affectedLabels: String {
        syncTargets.map(\.label).joined(separator: "、")
    }

    var normalCount: Int {
        agents.filter { $0.state == "ok" }.count
    }

    func agentStatus(for source: AgentSource) -> McpPathAgentStatus? {
        agents.first { $0.agent == source.rawValue }
    }

    /// 解析 `sift mcp status --json` 的文本；非法 JSON / 缺字段返回 nil。
    static func parse(_ text: String) -> McpPathCheck? {
        guard let data = text.data(using: .utf8) else { return nil }
        return try? JSONDecoder().decode(McpPathCheck.self, from: data)
    }

    /// 只读取当前进程环境里的库路径快照键，用于绑定响应所属的知识库。
    static let libraryKeys = ["SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"]

    static func libraryEnvironment(from env: [String: String]) -> [String: String] {
        var result: [String: String] = [:]
        for key in libraryKeys {
            if let value = env[key], !value.isEmpty { result[key] = value }
        }
        return result
    }

    /// 旧版 CLI 不认识 `mcp status` 时 argparse 的报错。
    static func looksUnsupported(_ text: String) -> Bool {
        let lower = text.lowercased()
        if lower.contains("invalid choice") && lower.contains("status") { return true }
        if lower.contains("unknown command") || lower.contains("no such command") { return true }
        if lower.contains("unrecognized arguments") && lower.contains("status") { return true }
        return false
    }

    /// 把路径检查结果合并进集成页展示：过期 / 未绑定不再显示为单纯「已注册」。
    func merged(into items: [AgentIntegration]) -> [AgentIntegration] {
        items.map { item in
            guard let status = agentStatus(for: item.source) else { return item }
            var copy = item
            if status.needsSync {
                copy.mcp.state = .outdated
                copy.mcp.pathWarning = status.pathChangeDescription
                copy.mcp.detail = "\(item.mcp.detail) · \(status.pathChangeDescription)"
            } else if status.isUnreadable {
                copy.mcp.state = .broken
                copy.mcp.pathWarning = status.error ?? String(localized: "配置无法读取：\(status.path)", bundle: AppLanguage.currentBundle)
                copy.mcp.detail = status.error ?? String(localized: "\(status.path) 无法读取", bundle: AppLanguage.currentBundle)
            }
            return copy
        }
    }
}

/// 路径检查失败的降级信息。
struct McpPathCheckFailure: Error, Equatable, Sendable {
    let message: String
    let unsupported: Bool

    static func unavailable(_ message: String) -> McpPathCheckFailure {
        McpPathCheckFailure(message: message, unsupported: false)
    }

    static let unsupportedStatus = McpPathCheckFailure(
        message: String(localized: "当前 sift 不支持 MCP 路径检查，请升级 CLI 或运行 sift mcp install", bundle: AppLanguage.currentBundle),
        unsupported: true
    )
}

/// 确认框里的一项：受影响 Agent + 配置路径 + 旧 → 新。
struct McpPathSyncTarget: Identifiable, Equatable, Sendable {
    var id: String { agent }
    let agent: String
    let label: String
    let path: String
    let state: String
    let change: String

    init(_ status: McpPathAgentStatus) {
        agent = status.agent
        label = status.label
        path = status.path
        state = status.state
        change = status.compactPathChange
    }
}

struct McpPathSyncConfirmation: Identifiable, Equatable, Sendable {
    let id = UUID()
    let targets: [McpPathSyncTarget]
    let expected: [String: String]

    init(targets: [McpPathAgentStatus], expected: [String: String]) {
        self.targets = targets.map(McpPathSyncTarget.init)
        self.expected = expected
    }

    var message: String {
        var lines: [String] = []
        for target in targets {
            lines.append("· \(target.label)：\(target.path)")
            if target.state == "missing_env" {
                lines.append(String(localized: "  \(target.change)；未绑定当前库路径（可能为 HTTP 或手工配置），同步后将改写为标准 stdio 并写入新库 env", bundle: AppLanguage.currentBundle))
            } else {
                lines.append("  \(target.change)")
            }
        }
        lines.append("")
        lines.append(String(localized: "会重新注册 chatsift-wiki，保留其他 MCP 服务，写前备份到 .codex-backups/；将使用当前 App 的新库路径，不改全局配置。", bundle: AppLanguage.currentBundle))
        lines.append(String(localized: "同步完成后请重启对应 Agent，让新的 MCP 配置生效。", bundle: AppLanguage.currentBundle))
        return lines.joined(separator: "\n")
    }
}

struct McpPathSyncFailure: Equatable, Sendable {
    let agent: String
    let label: String
    let path: String
    let message: String
}

// MARK: - 子进程查询

enum McpPathStatusLoader {
    static func load(
        binary: URL?,
        environment: [String: String]
    ) -> Result<McpPathCheck, McpPathCheckFailure> {
        guard let binary else {
            return .failure(.unavailable(String(localized: "找不到 sift 可执行文件，请先在 CLI 页指定或安装 sift", bundle: AppLanguage.currentBundle)))
        }
        let process = Process()
        process.executableURL = binary
        process.arguments = ["mcp", "status", "--json"]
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
            return .failure(.unavailable(String(localized: "启动 sift 失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)))
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        let text = String(decoding: data, as: UTF8.self)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if process.terminationStatus != 0 {
            if McpPathCheck.looksUnsupported(text) {
                return .failure(.unsupportedStatus)
            }
            let reason = text.isEmpty ? ExitStatusPresentation.shortTitle(for: process.terminationStatus) : text
            return .failure(.unavailable(reason))
        }
        guard let check = McpPathCheck.parse(text) else {
            return .failure(.unavailable(String(localized: "sift mcp status 返回的不是合法 JSON", bundle: AppLanguage.currentBundle)))
        }
        return .success(check)
    }
}
