import Foundation

// MARK: - 各 agent 的配置落点

/// Hook 的形态：JSON 配置里的 Stop / AfterAgent 条目，或 OpenCode 的自动加载 plugin。
enum HookStyle {
    case json
    case plugin
}

extension AgentSource {
    private static var home: URL { FileManager.default.homeDirectoryForCurrentUser }

    /// Hook 写在哪：Claude / Gemini 是 settings.json，Codex 是 hooks.json，OpenCode 是 plugin。
    var hookConfigPath: URL {
        switch self {
        case .claude: Self.home.appendingPathComponent(".claude/settings.json")
        case .codex: Self.home.appendingPathComponent(".codex/hooks.json")
        case .opencode: Self.home.appendingPathComponent(".config/opencode/plugins/chatsift-hook.js")
        case .gemini: Self.home.appendingPathComponent(".gemini/settings.json")
        }
    }

    /// Claude / Codex 用 Stop，Gemini 用 AfterAgent；OpenCode 不看事件。
    var hookEvent: String { self == .gemini ? "AfterAgent" : "Stop" }

    var hookStyle: HookStyle { self == .opencode ? .plugin : .json }

    var skillsRoot: URL {
        switch self {
        case .claude: Self.home.appendingPathComponent(".claude/skills")
        case .codex: Self.home.appendingPathComponent(".codex/skills")
        case .opencode: Self.home.appendingPathComponent(".config/opencode/skills")
        case .gemini: Self.home.appendingPathComponent(".gemini/skills")
        }
    }

    /// MCP 配置的落点：Claude 在 ~/.claude.json，其余在各自 settings / config 里。
    var mcpConfigPath: URL {
        switch self {
        case .claude: Self.home.appendingPathComponent(".claude.json")
        case .codex: Self.home.appendingPathComponent(".codex/config.toml")
        case .opencode: Self.home.appendingPathComponent(".config/opencode/opencode.json")
        case .gemini: Self.home.appendingPathComponent(".gemini/settings.json")
        }
    }

    /// OpenCode 的 MCP 放在 `mcp` 下，其余放在 `mcpServers` 下。
    var mcpContainer: String { self == .opencode ? "mcp" : "mcpServers" }

    /// `sift setup-hooks` / `setup-skills` 用的开关。
    var cliFlag: String { "--\(rawValue)" }
}

// MARK: - 状态

enum IntegrationState: Equatable {
    case installed
    case outdated
    case needsTrust
    case missing
    case broken
}

/// Hook / MCP 这种「一项装没装」的配置。
struct IntegrationItem: Equatable {
    var state: IntegrationState = .missing
    var detail: String = ""

    var isConfigured: Bool { state == .installed || state == .needsTrust }
}

/// 一个内置 skill 的「应该是什么样」：名字、版本、说明。
struct SkillSpec: Equatable, Identifiable {
    var id: String { name }
    let name: String
    let version: String
    let summary: String
}

/// 某个 agent 下所有内置 skill 的安装情况。
struct SkillStatus: Equatable {
    var expected: [SkillSpec] = []
    var installed: [String] = []
    var outdated: [String] = []
    var missing: [String] = []

    var hasAny: Bool { !installed.isEmpty }

    var state: IntegrationState {
        if expected.isEmpty { return .missing }
        if installed.isEmpty { return .missing }
        if !outdated.isEmpty || !missing.isEmpty { return .outdated }
        return .installed
    }

    var text: String {
        if expected.isEmpty { return "读不到内置 Skill" }
        if installed.isEmpty { return "未安装" }
        if outdated.isEmpty && missing.isEmpty { return "\(installed.count)/\(expected.count) 已安装" }
        var parts = ["\(installed.count)/\(expected.count) 已安装"]
        if !outdated.isEmpty { parts.append("\(outdated.count) 个待更新") }
        if !missing.isEmpty { parts.append("\(missing.count) 个未安装") }
        return parts.joined(separator: " · ")
    }

    var note: String {
        if !outdated.isEmpty { return "待更新：" + outdated.joined(separator: "、") }
        if !missing.isEmpty { return "未安装：" + missing.joined(separator: "、") }
        if expected.isEmpty { return "需要 sift CLI 才能列出内置 Skill" }
        return expected.map { "\($0.name) v\($0.version)" }.joined(separator: " · ")
    }
}

/// 一个 agent 的三项配置：Hook、Skill、MCP。
struct AgentIntegration: Identifiable, Equatable {
    var source: AgentSource
    var hook: IntegrationItem
    var skills: SkillStatus
    var mcp: IntegrationItem

    var id: String { source.rawValue }

    var readyCount: Int {
        var count = 0
        if hook.state == .installed { count += 1 }
        if skills.state == .installed { count += 1 }
        if mcp.state == .installed { count += 1 }
        return count
    }

    var state: IntegrationState {
        if hook.state == .broken || mcp.state == .broken { return .broken }
        if readyCount == 3 { return .installed }
        if readyCount == 0 && !skills.hasAny { return .missing }
        return .outdated
    }

    var summary: String {
        switch state {
        case .installed: "Hook、Skill、MCP 都已就绪"
        case .outdated: "\(readyCount)/3 项已就绪"
        case .needsTrust: "Hook 已写入，等待 Codex 信任"
        case .missing: "还没有配置"
        case .broken: "有配置文件读不出来"
        }
    }
}

// MARK: - 扫描

/// 只读地检查各 agent 的 hook / skill / mcp 配置，不写盘。
///
/// 判断逻辑与 CLI 的 `sift doctor` 保持一致：hook 看配置里有没有 sift 命令，
/// skill 看版本是否与内置版本一致，MCP 看配置里有没有 `chatsift-wiki`。
enum IntegrationScanner {
    static let mcpServerName = "chatsift-wiki"

    static func scan(expectedSkills: [SkillSpec]) -> [AgentIntegration] {
        AgentSource.allCases.map { source in
            AgentIntegration(
                source: source,
                hook: hookItem(for: source),
                skills: skillStatus(for: source, expected: expectedSkills),
                mcp: mcpItem(for: source)
            )
        }
    }

    // MARK: Hook

    static func hookItem(for source: AgentSource) -> IntegrationItem {
        let path = source.hookConfigPath
        guard let text = readText(path) else {
            return IntegrationItem(state: .missing, detail: path.path)
        }

        switch source.hookStyle {
        case .plugin:
            let ok = text.contains("sift")
            return IntegrationItem(state: ok ? .installed : .missing, detail: path.path)
        case .json:
            guard jsonObject(text) != nil else {
                return IntegrationItem(state: .broken, detail: "\(path.path) 不是合法 JSON")
            }
            guard hookConfigured(inJSON: text, event: source.hookEvent) else {
                return IntegrationItem(state: .missing, detail: path.path)
            }
            if source == .codex {
                let config = source.mcpConfigPath
                guard let trust = readText(config) else {
                    return IntegrationItem(state: .needsTrust, detail: "未找到 \(config.path)，重启 codex 后在 /hooks 里信任")
                }
                guard codexTrusted(inTOML: trust) else {
                    return IntegrationItem(state: .needsTrust, detail: "重启 codex 后在 /hooks 里信任 sift hook")
                }
            }
            return IntegrationItem(state: .installed, detail: path.path)
        }
    }

    /// JSON 配置里 `hooks.<event>` 是否有包含 `sift ... hook` 的条目。
    static func hookConfigured(inJSON text: String, event: String) -> Bool {
        guard let object = jsonObject(text),
              let hooks = object["hooks"] as? [String: Any],
              let entries = hooks[event] as? [[String: Any]] else { return false }
        return entries.contains { entry in
            guard let items = entry["hooks"] as? [[String: Any]] else { return false }
            return items.contains { item in
                let command = item["command"] as? String ?? ""
                return command.contains("sift") && command.contains("hook")
            }
        }
    }

    /// Codex 的 hook 要人工信任，config.toml 里出现 `[hooks.state.*]` 才算信任过。
    static func codexTrusted(inTOML text: String) -> Bool {
        text.split(separator: "\n").contains { line in
            line.trimmingCharacters(in: .whitespaces).hasPrefix("[hooks.state.")
        }
    }

    // MARK: MCP

    static func mcpItem(for source: AgentSource) -> IntegrationItem {
        let path = source.mcpConfigPath
        guard let text = readText(path) else {
            return IntegrationItem(state: .missing, detail: path.path)
        }
        if source == .codex {
            return IntegrationItem(
                state: mcpConfigured(inTOML: text) ? .installed : .missing,
                detail: path.path
            )
        }
        guard jsonObject(text) != nil else {
            return IntegrationItem(state: .broken, detail: "\(path.path) 不是合法 JSON")
        }
        return IntegrationItem(
            state: mcpConfigured(inJSON: text, container: source.mcpContainer) ? .installed : .missing,
            detail: path.path
        )
    }

    static func mcpConfigured(inJSON text: String, container: String, name: String = mcpServerName) -> Bool {
        guard let object = jsonObject(text),
              let servers = object[container] as? [String: Any] else { return false }
        return servers[name] != nil
    }

    /// TOML 不做完整解析，只看表头；`[mcp_servers.chatsift-wiki]` 存在即可。
    static func mcpConfigured(inTOML text: String, name: String = mcpServerName) -> Bool {
        text.split(separator: "\n").contains { line in
            line.trimmingCharacters(in: .whitespaces) == "[mcp_servers.\(name)]"
        }
    }

    // MARK: Skill

    static func skillStatus(
        for source: AgentSource,
        expected: [SkillSpec],
        root: URL? = nil
    ) -> SkillStatus {
        var status = SkillStatus(expected: expected)
        let base = root ?? source.skillsRoot
        for spec in expected {
            let file = base.appendingPathComponent(spec.name).appendingPathComponent("SKILL.md")
            guard let text = readText(file) else {
                status.missing.append(spec.name)
                continue
            }
            status.installed.append(spec.name)
            if frontmatterVersion(text) != spec.version {
                status.outdated.append(spec.name)
            }
        }
        return status
    }

    /// `sift skills list` 每行是 `name\tv1.0.0\t说明`。
    static func parseSkillList(_ text: String) -> [SkillSpec] {
        text.split(separator: "\n").compactMap { raw in
            let parts = raw.split(separator: "\t", maxSplits: 2, omittingEmptySubsequences: false)
            guard parts.count >= 2 else { return nil }
            let name = parts[0].trimmingCharacters(in: .whitespaces)
            var version = parts[1].trimmingCharacters(in: .whitespaces)
            if version.hasPrefix("v") { version.removeFirst() }
            guard !name.isEmpty, !version.isEmpty else { return nil }
            let summary = parts.count > 2 ? String(parts[2]).trimmingCharacters(in: .whitespaces) : ""
            return SkillSpec(name: name, version: version, summary: summary)
        }
    }

    /// 从 SKILL.md 的 frontmatter 里取 `version:`，去掉引号。
    static func frontmatterVersion(_ text: String) -> String? {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false)
        guard lines.first?.trimmingCharacters(in: .whitespaces) == "---" else { return nil }
        for raw in lines.dropFirst() {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line == "---" { break }
            guard line.hasPrefix("version:") else { continue }
            let value = line.dropFirst("version:".count)
                .trimmingCharacters(in: .whitespaces)
                .trimmingCharacters(in: CharacterSet(charactersIn: "\"'"))
            return value.isEmpty ? nil : value
        }
        return nil
    }

    /// 跑一次 `sift skills list`，取内置 skill 的名字与版本。
    ///
    /// 会阻塞到子进程退出，只能在后台线程调用。
    static func fetchSkillSpecs(binary: URL, environment: [String: String]) -> [SkillSpec] {
        guard let text = capture(binary: binary, arguments: ["skills", "list"], environment: environment) else {
            return []
        }
        return parseSkillList(text)
    }

    // MARK: Hook 命令

    /// 写进 hook 配置的命令：锁定 app 正在用的这个 sift，避免 PATH 里找不到时退化成 `uv run`。
    static func hookCommand(for binary: URL) -> String {
        shellQuote(binary.path) + " hook"
    }

    static func shellQuote(_ value: String) -> String {
        let safe = CharacterSet(charactersIn:
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@%_+=:,./-")
        if !value.isEmpty, value.unicodeScalars.allSatisfy({ safe.contains($0) }) {
            return value
        }
        return "'" + value.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    // MARK: 小工具

    private static func readText(_ url: URL) -> String? {
        try? String(contentsOf: url, encoding: .utf8)
    }

    private static func jsonObject(_ text: String) -> [String: Any]? {
        guard let data = text.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        return object
    }

    private static func capture(
        binary: URL,
        arguments: [String],
        environment: [String: String]
    ) -> String? {
        let process = Process()
        process.executableURL = binary
        process.arguments = arguments
        var env = environment
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        guard (try? process.run()) != nil else { return nil }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { return nil }
        return String(decoding: data, as: UTF8.self)
    }
}
