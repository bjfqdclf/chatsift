import Foundation
import Testing
@testable import ChatSift

private func agentStatus(
    _ agent: String,
    label: String,
    state: String,
    old: String?,
    expected: String,
    path: String = "/tmp/config",
    error: String? = nil,
    mismatchedKeys: [String]? = nil,
    registered: Bool? = nil
) -> McpPathAgentStatus {
    let keys = mismatchedKeys ?? (state == "stale" ? ["SIFT_HOME"] : [])
    let configured: [String: String]? = {
        if state == "stale", let old { return ["SIFT_HOME": old] }
        if state == "missing_env" { return [:] }
        if state == "stale" { return nil }
        return nil
    }()
    return McpPathAgentStatus(
        agent: agent,
        label: label,
        path: path,
        registered: registered ?? !["not_registered"].contains(state),
        expected: state == "not_registered" ? expected.isEmpty ? [:] : ["SIFT_HOME": expected] : ["SIFT_HOME": expected],
        configured: configured,
        state: state,
        error: error,
        mismatchedKeys: keys,
        current: state == "stale" ? ["SIFT_HOME": old] : nil,
        cannotCompare: expected.isEmpty
    )
}

private func makeCheck(
    expected: String = "/new/home",
    agents: [McpPathAgentStatus]
) -> McpPathCheck {
    let expectedEnv = expected.isEmpty ? [:] : ["SIFT_HOME": expected]
    var stale: [String] = []
    for item in agents where item.expected.isEmpty && !expected.isEmpty {
        stale.append(item.agent)
    }
    for item in agents where item.state == "stale" {
        if !stale.contains(item.agent) { stale.append(item.agent) }
    }
    return McpPathCheck(expected: expectedEnv, agents: agents, stale: stale)
}

private func makeStaleClaudeCheck(_ home: String) -> McpPathCheck {
    makeCheck(expected: home, agents: [
        agentStatus(
            "claude",
            label: "Claude Code",
            state: "stale",
            old: "/old/home",
            expected: home,
            path: "/Users/me/.claude.json"
        ),
        agentStatus("codex", label: "Codex", state: "ok", old: nil, expected: home, path: "/Users/me/.codex/config.toml"),
        agentStatus("opencode", label: "OpenCode", state: "not_registered", old: nil, expected: home),
        agentStatus("gemini", label: "Gemini CLI", state: "ok", old: nil, expected: home),
        agentStatus(
            "antigravity",
            label: "Antigravity",
            state: "ok",
            old: nil,
            expected: home,
            path: "/Users/me/.gemini/config/mcp_config.json"
        ),
    ])
}

private func makeOkCheck(_ home: String) -> McpPathCheck {
    makeCheck(expected: home, agents: AgentSource.allCases.map { source in
        agentStatus(
            source.rawValue,
            label: source.title,
            state: "ok",
            old: nil,
            expected: home
        )
    })
}

struct McpPathParsingTests {
    @Test func decodesStatusJSONWithAllStates() throws {
        let json = """
        {
          "expected": {"SIFT_HOME": "/new/home"},
          "stale": ["claude"],
          "agents": [
            {
              "agent": "claude",
              "label": "Claude Code",
              "path": "/Users/me/.claude.json",
              "registered": true,
              "expected": {"SIFT_HOME": "/new/home"},
              "configured": {"SIFT_HOME": "/old/home"},
              "state": "stale",
              "error": null,
              "mismatched_keys": ["SIFT_HOME"],
              "current": {"SIFT_HOME": "/old/home", "SIFT_VAULT": null},
              "cannot_compare": false
            },
            {
              "agent": "codex",
              "label": "Codex",
              "path": "/Users/me/.codex/config.toml",
              "registered": true,
              "expected": {"SIFT_HOME": "/new/home"},
              "configured": {},
              "state": "missing_env",
              "error": null,
              "mismatched_keys": [],
              "current": {},
              "cannot_compare": false
            },
            {
              "agent": "opencode",
              "label": "OpenCode",
              "path": "/Users/me/.config/opencode/opencode.json",
              "registered": false,
              "expected": {"SIFT_HOME": "/new/home"},
              "configured": null,
              "state": "not_registered",
              "error": "配置文件不存在",
              "mismatched_keys": [],
              "current": {},
              "cannot_compare": false
            },
            {
              "agent": "gemini",
              "label": "Gemini CLI",
              "path": "/Users/me/.gemini/settings.json",
              "registered": false,
              "expected": {"SIFT_HOME": "/new/home"},
              "configured": null,
              "state": "unreadable",
              "error": "不是合法 JSON",
              "mismatched_keys": [],
              "current": {},
              "cannot_compare": false
            }
          ]
        }
        """
        let check = try #require(McpPathCheck.parse(json))
        #expect(check.expected == ["SIFT_HOME": "/new/home"])
        #expect(check.stale == ["claude"])
        #expect(check.agents.count == 4)
        let claude = check.agents[0]
        #expect(claude.state == "stale")
        #expect(claude.mismatchedKeys == ["SIFT_HOME"])
        #expect(claude.oldValue(for: "SIFT_HOME") == "/old/home")
        #expect(claude.pathChangeDescription.contains("MCP 仍指向旧库"))
        #expect(claude.pathChangeDescription.contains("/old/home"))
        #expect(claude.pathChangeDescription.contains("/new/home"))
        #expect(check.agents[1].isMissingEnv)
        #expect(check.agents[1].pathChangeDescription.contains("未绑定"))
        #expect(check.agents[2].state == "not_registered")
        #expect(check.agents[3].isUnreadable)
        #expect(check.syncTargets.map(\.agent) == ["claude", "codex"])
        #expect(check.affectedLabels == "Claude Code、Codex")
        #expect(check.unreadableAgents.map(\.agent) == ["gemini"])
    }

    @Test func rejectsBrokenJSON() {
        #expect(McpPathCheck.parse("{不是 JSON") == nil)
        #expect(McpPathCheck.parse("{\"expected\":{}}") == nil)
    }

    @Test func cannotCompareNeverReportsStale() {
        let agents = AgentSource.allCases.map { source in
            agentStatus(
                source.rawValue,
                label: source.title,
                state: "ok",
                old: nil,
                expected: ""
            ).withCannotCompare()
        }
        let check = McpPathCheck(expected: [:], agents: agents, stale: [])
        #expect(check.cannotCompare)
        #expect(check.syncTargets.isEmpty)
        #expect(!check.needsSync)
    }

    @Test func detectsOldCLIStatusOutput() {
        #expect(McpPathCheck.looksUnsupported("sift mcp: error: argument action: invalid choice: 'status'"))
        #expect(McpPathCheck.looksUnsupported("Unknown command: status"))
        #expect(!McpPathCheck.looksUnsupported("permission denied"))
    }

    @Test func mergesPathCheckIntoIntegrationRows() {
        let installed = AgentIntegration(
            source: .claude,
            hook: IntegrationItem(state: .installed, detail: "/h"),
            skills: SkillStatus(
                expected: [SkillSpec(name: "x", version: "2.0.6", summary: "")],
                installed: ["x"],
                outdated: [],
                missing: []
            ),
            mcp: IntegrationItem(state: .installed, detail: "/Users/me/.claude.json")
        )
        let stale = makeCheck(agents: [
            agentStatus("claude", label: "Claude Code", state: "stale", old: "/old/home", expected: "/new/home")
        ])
        let merged = stale.merged(into: [installed])
        #expect(merged[0].mcp.state == .outdated)
        #expect(merged[0].mcp.state != .installed)
        #expect(merged[0].mcp.pathWarning?.contains("MCP 仍指向旧库") == true)
        #expect(merged[0].readyCount == 2)
        #expect(merged[0].state == .outdated)
        #expect(merged[0].summary != "Hook、Skill、MCP 都已就绪")

        let missing = makeCheck(agents: [
            agentStatus("claude", label: "Claude Code", state: "missing_env", old: nil, expected: "/new/home")
        ])
        let mergedMissing = missing.merged(into: [installed])
        #expect(mergedMissing[0].mcp.state == .outdated)
        #expect(mergedMissing[0].mcp.pathWarning?.contains("未绑定") == true)

        let unreadable = makeCheck(agents: [
            agentStatus(
                "claude",
                label: "Claude Code",
                state: "unreadable",
                old: nil,
                expected: "/new/home",
                error: "不是合法 JSON"
            )
        ])
        let mergedBroken = unreadable.merged(into: [installed])
        #expect(mergedBroken[0].mcp.state == .broken)
        #expect(mergedBroken[0].mcp.pathWarning == "不是合法 JSON")
    }
}

private extension McpPathAgentStatus {
    func withCannotCompare() -> McpPathAgentStatus {
        McpPathAgentStatus(
            agent: agent,
            label: label,
            path: path,
            registered: registered,
            expected: [:],
            configured: configured,
            state: state,
            error: error,
            mismatchedKeys: [],
            current: nil,
            cannotCompare: true
        )
    }
}

private final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    func set() {
        lock.lock()
        value = true
        lock.unlock()
    }
    func get() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

private final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0
    func next() -> Int {
        lock.lock()
        defer { lock.unlock() }
        value += 1
        return value
    }
    func current() -> Int {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

@MainActor
struct McpPathModelTests {
    private func makeModel() throws -> (AppModel, UserDefaults, String) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        return (AppModel(defaults: defaults), defaults, suite)
    }

    private func waitUntil(_ condition: @escaping () -> Bool) async {
        for _ in 0..<1200 {
            if condition() { return }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    @Test func newLibraryShowsWarningWithoutWritingOrLaunchingInstall() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let launched = Counter()
        model.mcpSyncLauncher = { _, _ in _ = launched.next() }
        model.mcpPathStatusProvider = { _, env in
            .success(makeStaleClaudeCheck(env["SIFT_HOME"] ?? ""))
        }

        model.applyHomeOverride("/new/home")
        await waitUntil { model.mcpPathSyncPending && !model.mcpPathCheckLoading }

        #expect(model.mcpPathCheck?.stale == ["claude"])
        #expect(model.mcpPathSyncPending)
        #expect(model.mcpPathSyncPending)
        #expect(model.mcpPathCheck?.affectedLabels == "Claude Code")
        #expect(model.mcpPathSyncConfirmation == nil)
        #expect(launched.current() == 0)
        #expect(!model.logs.contains { $0.text.contains("mcp install") })
    }

    @Test func switchingBackToSyncedDirectoryClearsWarning() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        model.mcpPathStatusProvider = { _, env in
            let home = env["SIFT_HOME"] ?? ""
            if home == "/new/home" {
                return .success(makeStaleClaudeCheck(home))
            }
            return .success(makeOkCheck(home))
        }

        model.applyHomeOverride("/new/home")
        await waitUntil { model.mcpPathSyncPending && !model.mcpPathCheckLoading }
        #expect(model.mcpPathSyncPending)

        model.applyHomeOverride("/synced/home")
        await waitUntil { !model.mcpPathSyncPending && !model.mcpPathCheckLoading }

        #expect(model.mcpPathCheck?.stale.isEmpty == true)
        #expect(model.mcpPathCheck?.expected["SIFT_HOME"] == "/synced/home")
    }

    @Test func discardsOldSessionResponseOnRapidSwitch() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let firstStarted = Flag()
        let releaseFirst = DispatchSemaphore(value: 0)
        let calls = Counter()
        model.mcpPathStatusProvider = { _, env in
            let home = env["SIFT_HOME"] ?? ""
            let call = calls.next()
            if call == 1 {
                firstStarted.set()
                releaseFirst.wait()
                return .success(makeStaleClaudeCheck(home))
            }
            return .success(makeOkCheck(home))
        }

        model.applyHomeOverride("/old/home")
        await waitUntil { firstStarted.get() }
        model.applyHomeOverride("/fresh/home")
        await waitUntil { !model.mcpPathCheckLoading && model.mcpPathCheck?.expected["SIFT_HOME"] == "/fresh/home" }
        releaseFirst.signal()
        try await Task.sleep(nanoseconds: 80_000_000)

        #expect(model.mcpPathCheck?.expected["SIFT_HOME"] == "/fresh/home")
        #expect(model.mcpPathCheck?.stale.isEmpty == true)
        #expect(!model.mcpPathSyncPending)
    }

    @Test func deferKeepsWarningAndDoesNotPersistIgnore() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let launched = Counter()
        model.mcpSyncLauncher = { _, _ in _ = launched.next() }
        model.mcpPathStatusProvider = { _, env in
            .success(makeStaleClaudeCheck(env["SIFT_HOME"] ?? ""))
        }

        model.applyHomeOverride("/new/home")
        await waitUntil { model.mcpPathSyncPending && !model.mcpPathCheckLoading }
        model.requestMCPSync()
        #expect(model.mcpPathSyncConfirmation?.targets.map(\.agent) == ["claude"])

        model.deferMCPSync()
        #expect(model.mcpPathSyncConfirmation == nil)
        #expect(model.mcpPathSyncDeferred)
        #expect(model.mcpPathSyncPending)
        #expect(model.mcpPathCheck?.needsSync == true)
        #expect(launched.current() == 0)

        model.refreshMCPPathStatus()
        await waitUntil { !model.mcpPathCheckLoading && model.mcpPathCheck?.stale == ["claude"] }
        #expect(model.mcpPathSyncPending)
        #expect(model.mcpPathSyncDeferred)

        // 用户主动再点「立即同步」仍可打开确认框。
        model.requestMCPSync()
        #expect(model.mcpPathSyncConfirmation != nil)
        #expect(launched.current() == 0)
    }

    @Test func confirmationOnlyTargetsStaleAndMissingEnvWithCurrentEnv() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        final class Capture: @unchecked Sendable {
            var items: [(title: String, arguments: [String])] = []
            var env: [String: String] = [:]
        }
        let capture = Capture()
        model.mcpSyncLauncher = { items, env in
            capture.items = items
            capture.env = env
        }
        let check = makeCheck(expected: "/new/home", agents: [
            agentStatus("claude", label: "Claude Code", state: "stale", old: "/old", expected: "/new/home", path: "/c/.claude.json"),
            agentStatus("codex", label: "Codex", state: "ok", old: nil, expected: "/new/home"),
            agentStatus("opencode", label: "OpenCode", state: "missing_env", old: nil, expected: "/new/home", path: "/o/opencode.json"),
            agentStatus("gemini", label: "Gemini CLI", state: "not_registered", old: nil, expected: "/new/home"),
        ])
        model.mcpPathStatusProvider = { _, _ in .success(check) }

        model.applyHomeOverride("/new/home")
        await waitUntil { model.mcpPathSyncPending && !model.mcpPathCheckLoading }
        model.requestMCPSync()
        let confirmation = try #require(model.mcpPathSyncConfirmation)
        #expect(confirmation.targets.map(\.agent) == ["claude", "opencode"])
        #expect(confirmation.message.contains("Claude Code"))
        #expect(confirmation.message.contains("/c/.claude.json"))
        #expect(confirmation.message.contains("/old → /new/home"))
        #expect(confirmation.message.contains("未绑定当前库路径"))
        #expect(confirmation.message.contains(".codex-backups/"))
        #expect(confirmation.message.contains("不改全局配置"))
        #expect(confirmation.message.contains("重启"))

        model.confirmMCPSync()
        #expect(model.mcpPathSyncConfirmation == nil)
        #expect(capture.items.map(\.arguments) == [
            ["mcp", "install", "--agent", "claude"],
            ["mcp", "install", "--agent", "opencode"],
        ])
        #expect(!capture.items.contains { $0.arguments.contains("codex") || $0.arguments.contains("gemini") })
        #expect(!capture.items.contains { $0.arguments.contains("--force") })
        #expect(capture.env["SIFT_HOME"] == "/new/home")
    }

    @Test func successRefreshesAndClearsWarning() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let stale = makeCheck(expected: "/new/home", agents: [
            agentStatus("claude", label: "Claude Code", state: "stale", old: "/old", expected: "/new/home", path: "/c/.claude.json")
        ])
        let ok = makeOkCheck("/new/home")
        let synced = Counter()
        model.mcpSyncLauncher = { _, _ in }
        model.mcpPathStatusProvider = { _, _ in
            if synced.current() == 0 { return .success(stale) }
            return .success(ok)
        }
        model.applyHomeOverride("/new/home")
        await waitUntil { model.mcpPathSyncPending && !model.mcpPathCheckLoading }
        model.requestMCPSync()
        model.confirmMCPSync()
        _ = synced.next()
        model.completeCommand(
            command: "mcp",
            arguments: ["mcp", "install", "--agent", "claude"],
            code: 0,
            tail: ["已写入"]
        )
        await waitUntil { !model.mcpPathSyncPending && !model.mcpPathCheckLoading }

        #expect(model.mcpPathCheck?.stale.isEmpty == true)
        #expect(!model.mcpPathSyncPending)
        #expect(model.mcpPathSyncFailure == nil)
        #expect(model.mcpPathSyncConfirmation == nil)
    }

    @Test func failureKeepsWarningRetryAndReportsTail() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let claudeDone = Flag()
        let initial = makeCheck(expected: "/new/home", agents: [
            agentStatus("claude", label: "Claude Code", state: "stale", old: "/old", expected: "/new/home", path: "/c/.claude.json"),
            agentStatus("codex", label: "Codex", state: "stale", old: "/old", expected: "/new/home", path: "/codex/config.toml"),
        ])
        let afterClaude = makeCheck(expected: "/new/home", agents: [
            agentStatus("claude", label: "Claude Code", state: "ok", old: nil, expected: "/new/home", path: "/c/.claude.json"),
            agentStatus("codex", label: "Codex", state: "stale", old: "/old", expected: "/new/home", path: "/codex/config.toml"),
        ])
        model.mcpSyncLauncher = { _, _ in }
        model.mcpPathStatusProvider = { _, _ in
            .success(claudeDone.get() ? afterClaude : initial)
        }
        model.applyHomeOverride("/new/home")
        await waitUntil { model.mcpPathSyncPending && !model.mcpPathCheckLoading }
        model.requestMCPSync()
        model.confirmMCPSync()

        claudeDone.set()
        model.completeCommand(
            command: "mcp",
            arguments: ["mcp", "install", "--agent", "claude"],
            code: 0,
            tail: ["已写入"]
        )
        await waitUntil { !model.mcpPathCheckLoading && model.mcpPathCheck?.stale == ["codex"] }
        model.completeCommand(
            command: "mcp",
            arguments: ["mcp", "install", "--agent", "codex"],
            code: 1,
            tail: ["第一行", "Permission denied", "配置未写入"]
        )

        let failure = try #require(model.mcpPathSyncFailure)
        #expect(failure.agent == "codex")
        #expect(failure.label == "Codex")
        #expect(failure.path == "/codex/config.toml")
        #expect(failure.message.contains("执行失败"))
        #expect(!failure.message.contains("退出码"))
        #expect(failure.message.contains("Permission denied"))
        #expect(model.mcpPathSyncPending)
        #expect(model.mcpPathCheck?.stale == ["codex"])

        // 刷新仍保留失败提示与警告，不静默清空。
        model.refreshMCPPathStatus()
        await waitUntil { !model.mcpPathCheckLoading }
        #expect(model.mcpPathSyncFailure == failure)
        #expect(model.mcpPathSyncPending)

        model.requestMCPSync()
        #expect(model.mcpPathSyncConfirmation?.targets.map(\.agent) == ["codex"])
    }

    @Test func completeCommandRefreshesAfterIntegrationSuccessOnly() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let calls = Counter()
        model.mcpPathStatusProvider = { _, env in
            _ = calls.next()
            return .success(makeOkCheck(env["SIFT_HOME"] ?? ""))
        }

        model.completeCommand(command: "digest", arguments: ["digest"], code: 0, tail: [])
        try await Task.sleep(nanoseconds: 80_000_000)
        #expect(calls.current() == 0)

        model.completeCommand(command: "mcp", arguments: ["mcp", "install", "--agent", "claude"], code: 0, tail: [])
        await waitUntil { calls.current() > 0 }
        let afterMCP = calls.current()
        #expect(afterMCP > 0)

        model.completeCommand(command: "setup-hooks", arguments: ["setup-hooks"], code: 0, tail: [])
        await waitUntil { calls.current() > afterMCP }
        let afterHooks = calls.current()
        #expect(afterHooks > afterMCP)

        model.completeCommand(command: "setup-skills", arguments: ["setup-skills"], code: 0, tail: [])
        await waitUntil { calls.current() > afterHooks }
        #expect(calls.current() > afterHooks)

        model.completeCommand(command: "mcp", arguments: ["mcp", "install"], code: 1, tail: [])
        try await Task.sleep(nanoseconds: 80_000_000)
    }

    @Test func oldCLIAndFailureDegradeWithoutCrash() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        model.mcpPathStatusProvider = { _, _ in .failure(.unsupportedStatus) }
        model.applyHomeOverride("/new/home")
        await waitUntil { !model.mcpPathCheckLoading && model.mcpPathCheckUnsupported }

        #expect(model.mcpPathCheckUnsupported)
        #expect(model.mcpPathCheckError == nil)
        #expect(!model.mcpPathSyncPending)
        #expect(model.mcpPathCheck == nil)

        model.mcpPathStatusProvider = { _, _ in .failure(.unavailable("permission denied")) }
        model.refreshMCPPathStatus()
        await waitUntil { !model.mcpPathCheckLoading && model.mcpPathCheckError == "permission denied" }
        #expect(model.mcpPathCheckError == "permission denied")
        #expect(!model.mcpPathCheckUnsupported)
    }
}
