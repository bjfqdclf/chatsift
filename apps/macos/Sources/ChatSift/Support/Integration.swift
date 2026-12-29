import Foundation

// MARK: - 各 agent 的配置落点

/// Hook 的形态：JSON 配置里的 Stop / AfterAgent 条目、OpenCode 的自动加载 plugin，
/// 或 Antigravity 的原生 `{hook名: {Stop: [...]}}` 映射。
enum HookStyle {
    case json
    case plugin
    case antigravity
}

extension AgentSource {
    private static var home: URL { FileManager.default.homeDirectoryForCurrentUser }

    /// Hook 写在哪：Claude / Gemini 是 settings.json，Codex 是 hooks.json，
    /// Antigravity 是原生 hooks.json，OpenCode 是 plugin。
    var hookConfigPath: URL {
        switch self {
        case .claude: Self.home.appendingPathComponent(".claude/settings.json")
        case .codex: Self.home.appendingPathComponent(".codex/hooks.json")
        case .opencode: Self.home.appendingPathComponent(".config/opencode/plugins/chatsift-hook.js")
        case .gemini: Self.home.appendingPathComponent(".gemini/settings.json")
        case .antigravity: Self.home.appendingPathComponent(".gemini/config/hooks.json")
        }
    }

    /// Claude / Codex / Antigravity 用 Stop，Gemini 用 AfterAgent；OpenCode 不看事件。
    var hookEvent: String { self == .gemini ? "AfterAgent" : "Stop" }

    var hookStyle: HookStyle {
        switch self {
        case .opencode: .plugin
        case .antigravity: .antigravity
        default: .json
        }
    }

    var skillsRoot: URL {
        switch self {
        case .claude: Self.home.appendingPathComponent(".claude/skills")
        case .codex: Self.home.appendingPathComponent(".codex/skills")
        case .opencode: Self.home.appendingPathComponent(".config/opencode/skills")
        case .gemini: Self.home.appendingPathComponent(".gemini/skills")
        case .antigravity: Self.home.appendingPathComponent(".gemini/config/skills")
        }
    }

    /// MCP 配置的落点：Claude 在 ~/.claude.json，其余在各自 settings / config 里。
    var mcpConfigPath: URL {
        switch self {
        case .claude: Self.home.appendingPathComponent(".claude.json")
        case .codex: Self.home.appendingPathComponent(".codex/config.toml")
        case .opencode: Self.home.appendingPathComponent(".config/opencode/opencode.json")
        case .gemini: Self.home.appendingPathComponent(".gemini/settings.json")
        case .antigravity: Self.home.appendingPathComponent(".gemini/config/mcp_config.json")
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

/// Codex 对 sift hook 的信任判定结果。
enum CodexHookTrust: Equatable {
    case trusted([String])
    case untrusted
    case uncertain(String)

    var isTrusted: Bool {
        if case .trusted(_) = self { return true }
        return false
    }
}

/// Hook / MCP 这种「一项装没装」的配置。
struct IntegrationItem: Equatable {
    var state: IntegrationState = .missing
    var detail: String = ""
    /// 路径检查合并出来的过期 / 未绑定 / 不可读提示（非持久化展示字段）。
    var pathWarning: String? = nil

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
        if expected.isEmpty { return String(localized: "读不到内置 Skill", bundle: AppLanguage.currentBundle) }
        if installed.isEmpty { return String(localized: "未安装", bundle: AppLanguage.currentBundle) }
        if outdated.isEmpty && missing.isEmpty { return String(localized: "\(installed.count)/\(expected.count) 已安装", bundle: AppLanguage.currentBundle) }
        var parts = [String(localized: "\(installed.count)/\(expected.count) 已安装", bundle: AppLanguage.currentBundle)]
        if !outdated.isEmpty { parts.append(String(localized: "\(outdated.count) 个待更新", bundle: AppLanguage.currentBundle)) }
        if !missing.isEmpty { parts.append(String(localized: "\(missing.count) 个未安装", bundle: AppLanguage.currentBundle)) }
        return parts.joined(separator: " · ")
    }

    var note: String {
        if !outdated.isEmpty { return String(localized: "待更新：\(outdated.joined(separator: "、"))", bundle: AppLanguage.currentBundle) }
        if !missing.isEmpty { return String(localized: "未安装：\(missing.joined(separator: "、"))", bundle: AppLanguage.currentBundle) }
        if expected.isEmpty { return String(localized: "需要 sift CLI 才能列出内置 Skill", bundle: AppLanguage.currentBundle) }
        return expected.map { "\($0.name) v\($0.version)" }.joined(separator: " · ")
    }
}

/// 一个 agent 的三项配置：Hook、Skill、MCP。
struct AgentIntegration: Identifiable, Equatable {
    var source: AgentSource
    var hook: IntegrationItem
    var skills: SkillStatus
    var mcp: IntegrationItem
    /// 最近一条 hook 触发摘要（只读，缺失为 nil）。
    var hookActivity: HookActivity? = nil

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
        if hook.state == .needsTrust { return .needsTrust }
        if readyCount == 0 && !skills.hasAny { return .missing }
        return .outdated
    }

    var summary: String {
        switch state {
        case .installed: String(localized: "Hook、Skill、MCP 都已就绪", bundle: AppLanguage.currentBundle)
        case .outdated: String(localized: "\(readyCount)/3 项已就绪", bundle: AppLanguage.currentBundle)
        case .needsTrust: String(localized: "Hook 已写入，等待 Codex 信任", bundle: AppLanguage.currentBundle)
        case .missing: String(localized: "还没有配置", bundle: AppLanguage.currentBundle)
        case .broken: String(localized: "有配置文件读不出来", bundle: AppLanguage.currentBundle)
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

    static func scan(
        expectedSkills: [SkillSpec],
        configDirectory: SiftConfigDirectory = .current,
        hookStatus: HookStatus? = nil,
        now: Date = Date()
    ) -> [AgentIntegration] {
        let status = hookStatus ?? HookStatusStore.load(url: configDirectory.hookStatusURL)
        return AgentSource.allCases.map { source in
            AgentIntegration(
                source: source,
                hook: hookItem(for: source),
                skills: skillStatus(for: source, expected: expectedSkills),
                mcp: mcpItem(for: source),
                hookActivity: hookActivity(for: source, in: status, now: now)
            )
        }
    }

    /// 只匹配已知来源，取最近一条并统计近 90 天条数；没有记录返回 nil。
    static func hookActivity(
        for source: AgentSource,
        in status: HookStatus,
        now: Date = Date()
    ) -> HookActivity? {
        let matching = status.entries.filter { $0.source == source.rawValue }
        guard let last = matching.last else { return nil }
        let cutoff = now.addingTimeInterval(-90 * 24 * 60 * 60)
        let recentCount = matching.filter { entry in
            guard let date = HookStatus.parseDate(entry.at) else { return false }
            return date >= cutoff
        }.count
        return HookActivity(
            at: last.at,
            result: last.result,
            resultLabel: last.resultLabel,
            recentCount: recentCount
        )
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
        case .antigravity:
            guard jsonObject(text) != nil else {
                return IntegrationItem(state: .broken, detail: String(localized: "\(path.path) 不是合法 JSON", bundle: AppLanguage.currentBundle))
            }
            guard antigravityHookConfigured(inJSON: text) else {
                return IntegrationItem(state: .missing, detail: path.path)
            }
            return IntegrationItem(state: .installed, detail: path.path)
        case .json:
            guard jsonObject(text) != nil else {
                return IntegrationItem(state: .broken, detail: String(localized: "\(path.path) 不是合法 JSON", bundle: AppLanguage.currentBundle))
            }
            guard hookConfigured(inJSON: text, event: source.hookEvent) else {
                return IntegrationItem(state: .missing, detail: path.path)
            }
            if source == .codex {
                let config = source.mcpConfigPath
                guard let trust = readText(config) else {
                    return IntegrationItem(state: .needsTrust, detail: String(localized: "未找到 \(config.path)，重启 codex 后在 /hooks 里信任", bundle: AppLanguage.currentBundle))
                }
                switch codexTrust(inTOML: trust, hooksJSON: text, hooksPath: path.path) {
                case .trusted:
                    break
                case .untrusted:
                    return IntegrationItem(
                        state: .needsTrust,
                        detail: String(localized: "已写入，尚未信任：重启 codex 后在 /hooks 里信任 sift hook", bundle: AppLanguage.currentBundle)
                    )
                case let .uncertain(reason):
                    return IntegrationItem(
                        state: .needsTrust,
                        detail: String(localized: "无法确认 sift hook 是否已信任（\(reason)），请在 codex 中运行 /hooks 确认", bundle: AppLanguage.currentBundle)
                    )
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

    /// Antigravity 原生 hooks.json：顶层「hook 名 → 事件」映射，Stop 直接列 handler。
    static func antigravityHookConfigured(inJSON text: String) -> Bool {
        guard let object = jsonObject(text) else { return false }
        for case let definition as [String: Any] in object.values {
            guard let handlers = definition["Stop"] as? [[String: Any]] else { continue }
            if handlers.contains(where: { handler in
                let command = handler["command"] as? String ?? ""
                return command.contains("sift") && command.contains("hook")
            }) {
                return true
            }
        }
        return false
    }

    /// Codex 的 hook 要人工在 /hooks 信任。`config.toml` 的
    /// `[hooks.state."<hooks.json 路径>:<event>:<outer>:<inner>"]` 与 hooks.json 的
    /// Stop 条目位置对应；只认 sift 条目自己的记录，字段异常或冲突时保守判待确认。
    static func codexTrust(inTOML text: String, hooksJSON: String, hooksPath: String) -> CodexHookTrust {
        guard let slots = codexSiftSlots(inHooksJSON: hooksJSON) else {
            return .uncertain(String(localized: "hooks.json 无法解析", bundle: AppLanguage.currentBundle))
        }
        guard !slots.isEmpty else {
            return .uncertain(String(localized: "hooks.json 里没有 sift Stop hook", bundle: AppLanguage.currentBundle))
        }
        let state = parseCodexHookState(inTOML: text)
        if state.globalMalformed {
            return .uncertain(String(localized: "hooks.state 解析失败", bundle: AppLanguage.currentBundle))
        }
        var paths: [String] = []
        let expanded = (hooksPath as NSString).expandingTildeInPath
        let resolved = URL(fileURLWithPath: expanded).resolvingSymlinksInPath().path
        for candidate in [hooksPath, expanded, resolved] where !candidate.isEmpty && !paths.contains(candidate) {
            paths.append(candidate)
        }
        let recognizedKey = state.tables.keys.contains { looksLikeCodexStateKey($0) }
        var trustedKeys: [String] = []
        var sawUntrusted = false
        for slot in slots {
            let keys = paths.map { "\($0):stop:\(slot.outer):\(slot.inner)" }
            var values: [String: CodexStateTrust] = [:]
            for key in keys {
                if state.malformedTables.contains(key) {
                    values[key] = .uncertain
                } else if let fields = state.tables[key] {
                    values[key] = trustValue(from: fields)
                }
            }
            if values.isEmpty {
                if !state.tables.isEmpty && !recognizedKey {
                    return .uncertain(String(localized: "未识别到 sift hook 的信任记录", bundle: AppLanguage.currentBundle))
                }
                sawUntrusted = true
                continue
            }
            let all = Array(values.values)
            if all.contains(.uncertain) || (all.contains(.trusted) && all.contains(.untrusted)) {
                return .uncertain(String(localized: "hooks.state 中 sift hook 的信任记录异常或冲突", bundle: AppLanguage.currentBundle))
            }
            if all.contains(.untrusted) {
                sawUntrusted = true
            } else {
                trustedKeys.append(contentsOf: values.keys.sorted())
            }
        }
        if sawUntrusted { return .untrusted }
        return .trusted(trustedKeys.sorted())
    }

    static func codexTrusted(inTOML text: String, hooksJSON: String, hooksPath: String) -> Bool {
        codexTrust(inTOML: text, hooksJSON: hooksJSON, hooksPath: hooksPath).isTrusted
    }

    static func codexSiftSlots(inHooksJSON text: String) -> [(outer: Int, inner: Int)]? {
        guard let data = text.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let hooks = object["hooks"] as? [String: Any],
              let stop = hooks["Stop"] as? [[String: Any]] else { return nil }
        var slots: [(outer: Int, inner: Int)] = []
        for (outer, entry) in stop.enumerated() {
            guard let items = entry["hooks"] as? [[String: Any]] else { continue }
            for (inner, item) in items.enumerated() {
                let command = item["command"] as? String ?? ""
                if command.contains("sift") && command.contains("hook") {
                    slots.append((outer: outer, inner: inner))
                }
            }
        }
        return slots
    }

    private enum CodexStateValue: Equatable {
        case bool(Bool)
        case string(String)
    }

    private enum CodexStateTrust: Equatable {
        case trusted
        case untrusted
        case uncertain
    }

    private struct CodexStateParseResult {
        var tables: [String: [String: CodexStateValue]] = [:]
        var malformedTables: Set<String> = []
        var globalMalformed = false
    }

    private static func trustValue(from fields: [String: CodexStateValue]) -> CodexStateTrust {
        var values = Set<Bool>()
        var sawAny = false
        if let raw = fields["trusted"] {
            guard case let .bool(value) = raw else { return .uncertain }
            values.insert(value)
            sawAny = true
        }
        if let raw = fields["trusted_hash"] {
            guard case let .string(value) = raw,
                  !value.trimmingCharacters(in: .whitespaces).isEmpty else { return .uncertain }
            values.insert(true)
            sawAny = true
        }
        guard sawAny else { return .uncertain }
        if values.count > 1 { return .uncertain }
        return values.first == true ? .trusted : .untrusted
    }

    private static func looksLikeCodexStateKey(_ key: String) -> Bool {
        key.range(of: #":([a-z_]+):\d+:\d+$"#, options: .regularExpression) != nil
    }

    private static func stripTOMLLineComment(_ line: String) -> String {
        var result = ""
        var quote: Character?
        var escaped = false
        for character in line {
            if let active = quote {
                result.append(character)
                if active == "\"" && escaped {
                    escaped = false
                } else if active == "\"" && character == "\\" {
                    escaped = true
                } else if character == active {
                    quote = nil
                }
            } else {
                if character == "#" { break }
                if character == "\"" || character == "'" { quote = character }
                result.append(character)
            }
        }
        return result
    }

    private static func parseTOMLKey(_ raw: String) -> String? {
        let chars = Array(raw)
        var index = 0
        var parts: [String] = []
        func skipWhitespace() {
            while index < chars.count, chars[index].isWhitespace { index += 1 }
        }
        while index < chars.count {
            skipWhitespace()
            guard index < chars.count else { return nil }
            let first = chars[index]
            if first == "\"" || first == "'" {
                let quote = first
                index += 1
                var value = ""
                var closed = false
                while index < chars.count {
                    let character = chars[index]
                    if quote == "\"" && character == "\\" {
                        index += 1
                        guard index < chars.count else { return nil }
                        switch chars[index] {
                        case "\"": value.append("\"")
                        case "\\": value.append("\\")
                        case "n": value.append("\n")
                        case "t": value.append("\t")
                        case "r": value.append("\r")
                        default: return nil
                        }
                        index += 1
                        continue
                    }
                    if character == quote {
                        index += 1
                        closed = true
                        break
                    }
                    value.append(character)
                    index += 1
                }
                guard closed else { return nil }
                parts.append(value)
            } else {
                var value = ""
                while index < chars.count, chars[index] != ".", !chars[index].isWhitespace {
                    let character = chars[index]
                    guard character.isLetter || character.isNumber || character == "_" || character == "-" else {
                        return nil
                    }
                    value.append(character)
                    index += 1
                }
                guard !value.isEmpty else { return nil }
                parts.append(value)
            }
            skipWhitespace()
            if index < chars.count {
                guard chars[index] == "." else { return nil }
                index += 1
                skipWhitespace()
                guard index < chars.count else { return nil }
            }
        }
        return parts.isEmpty ? nil : parts.joined(separator: ".")
    }

    private static func parseTOMLStringValue(_ raw: String) -> String? {
        let trimmed = raw.trimmingCharacters(in: .whitespaces)
        guard trimmed.count >= 2, let first = trimmed.first, let last = trimmed.last else { return nil }
        if first == "'" && last == "'" {
            return String(trimmed.dropFirst().dropLast())
        }
        guard first == "\"", last == "\"" else { return nil }
        let inner = Array(trimmed.dropFirst().dropLast())
        var index = 0
        var value = ""
        while index < inner.count {
            let character = inner[index]
            if character == "\\" {
                index += 1
                guard index < inner.count else { return nil }
                switch inner[index] {
                case "\"": value.append("\"")
                case "\\": value.append("\\")
                case "n": value.append("\n")
                case "t": value.append("\t")
                case "r": value.append("\r")
                default: return nil
                }
            } else if character == "\"" {
                return nil
            } else {
                value.append(character)
            }
            index += 1
        }
        return value
    }

    private static func parseCodexHookState(inTOML text: String) -> CodexStateParseResult {
        var result = CodexStateParseResult()
        var currentKey: String?
        for rawLine in text.split(separator: "\n", omittingEmptySubsequences: false) {
            let line = stripTOMLLineComment(String(rawLine))
                .trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            if line.hasPrefix("[") {
                currentKey = nil
                if line.hasPrefix("[[") {
                    if line.contains("hooks.state") { result.globalMalformed = true }
                    continue
                }
                guard line.hasSuffix("]") else {
                    if line.contains("hooks.state") { result.globalMalformed = true }
                    continue
                }
                let inner = String(line.dropFirst().dropLast()).trimmingCharacters(in: .whitespaces)
                if inner == "hooks.state" { continue }
                if inner.hasPrefix("hooks.state.") {
                    let rawKey = String(inner.dropFirst("hooks.state.".count))
                    guard let key = parseTOMLKey(rawKey), !key.isEmpty else {
                        result.globalMalformed = true
                        continue
                    }
                    if result.tables[key] != nil {
                        result.malformedTables.insert(key)
                    } else {
                        result.tables[key] = [:]
                    }
                    currentKey = key
                }
                continue
            }
            guard let key = currentKey else { continue }
            if line.contains("\"\"\"") || line.contains("'''") {
                result.malformedTables.insert(key)
                continue
            }
            guard let equal = line.firstIndex(of: "=") else {
                result.malformedTables.insert(key)
                continue
            }
            let rawName = String(line[..<equal]).trimmingCharacters(in: .whitespaces)
            let rawValue = String(line[line.index(after: equal)...]).trimmingCharacters(in: .whitespaces)
            guard let name = parseTOMLKey(rawName), !name.isEmpty else {
                result.malformedTables.insert(key)
                continue
            }
            if name == "trusted" {
                guard result.tables[key]?["trusted"] == nil else {
                    result.malformedTables.insert(key)
                    continue
                }
                if rawValue == "true" {
                    result.tables[key]?["trusted"] = .bool(true)
                } else if rawValue == "false" {
                    result.tables[key]?["trusted"] = .bool(false)
                } else {
                    result.malformedTables.insert(key)
                }
            } else if name == "trusted_hash" {
                guard result.tables[key]?["trusted_hash"] == nil else {
                    result.malformedTables.insert(key)
                    continue
                }
                if let value = parseTOMLStringValue(rawValue) {
                    result.tables[key]?["trusted_hash"] = .string(value)
                } else {
                    result.malformedTables.insert(key)
                }
            }
        }
        return result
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
            return IntegrationItem(state: .broken, detail: String(localized: "\(path.path) 不是合法 JSON", bundle: AppLanguage.currentBundle))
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
