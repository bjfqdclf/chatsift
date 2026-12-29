import Foundation
import Testing
@testable import ChatSift

struct IntegrationTests {
    @Test func parsesSkillList() {
        let text = """
        sift-daily-digest\tv2.0.6\t合并当天总结
        sift-daily-summary\tv2.0.6\t总结今天
        broken line without tabs
        """
        let specs = IntegrationScanner.parseSkillList(text)
        #expect(specs.count == 2)
        #expect(specs[0].name == "sift-daily-digest")
        #expect(specs[0].version == "2.0.6")
        #expect(specs[1].name == "sift-daily-summary")
        #expect(specs[1].summary == "总结今天")
    }

    @Test func readsFrontmatterVersion() {
        let text = """
        ---
        name: sift-daily-summary
        version: "2.0.6"
        description: x
        ---

        正文
        """
        #expect(IntegrationScanner.frontmatterVersion(text) == "2.0.6")
        #expect(IntegrationScanner.frontmatterVersion("没有 frontmatter") == nil)
        #expect(IntegrationScanner.frontmatterVersion("---\nname: x\n---\n") == nil)
    }

    @Test func detectsHooksInJSON() {
        let claude = """
        {"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"/Users/me/.local/bin/sift hook --source claude"}]}]}}
        """
        #expect(IntegrationScanner.hookConfigured(inJSON: claude, event: "Stop"))
        #expect(!IntegrationScanner.hookConfigured(inJSON: claude, event: "AfterAgent"))

        let gemini = """
        {"hooks":{"AfterAgent":[{"matcher":"*","hooks":[{"name":"sift","type":"command","command":"/opt/homebrew/bin/sift hook"}]}]}}
        """
        #expect(IntegrationScanner.hookConfigured(inJSON: gemini, event: "AfterAgent"))

        let other = """
        {"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"echo done"}]}]}}
        """
        #expect(!IntegrationScanner.hookConfigured(inJSON: other, event: "Stop"))
        #expect(!IntegrationScanner.hookConfigured(inJSON: "not json", event: "Stop"))
    }

    @Test func detectsAntigravityHooksInNativeFormat() {
        let native = """
        {"my-linter":{"PostToolUse":[{"matcher":"run_command","hooks":[{"command":"node lint.js"}]}]},"sift":{"Stop":[{"type":"command","command":"/Users/me/.local/bin/sift hook --source antigravity","timeout":60}]}}
        """
        #expect(IntegrationScanner.antigravityHookConfigured(inJSON: native))
        #expect(!IntegrationScanner.hookConfigured(inJSON: native, event: "Stop"))
        let other = """
        {"sift":{"Stop":[{"type":"command","command":"echo done","timeout":60}]}}
        """
        #expect(!IntegrationScanner.antigravityHookConfigured(inJSON: other))
        #expect(!IntegrationScanner.antigravityHookConfigured(inJSON: "not json"))
    }

    @Test func antigravityPathsMatchCLI() {
        #expect(AgentSource.antigravity.title == "Antigravity")
        #expect(AgentSource.antigravity.hookConfigPath.path.hasSuffix("/.gemini/config/hooks.json"))
        #expect(AgentSource.antigravity.skillsRoot.path.hasSuffix("/.gemini/config/skills"))
        #expect(AgentSource.antigravity.mcpConfigPath.path.hasSuffix("/.gemini/config/mcp_config.json"))
        #expect(AgentSource.antigravity.hookEvent == "Stop")
        #expect(AgentSource.allCases.count == 5)
        #expect(AgentSource.allCases.last == .antigravity)
    }

    @Test func detectsCodexTrust() {
        let hooksPath = "/Users/me/.codex/hooks.json"
        let hooks = """
        {"hooks":{"Stop":[{"hooks":[{"type":"command","command":"/Users/me/.local/bin/sift hook --source codex"}]}]}}
        """
        let key = "\(hooksPath):stop:0:0"

        let trusted = """
        [hooks.state."\(key)"]
        trusted = true
        """
        #expect(IntegrationScanner.codexTrust(inTOML: trusted, hooksJSON: hooks, hooksPath: hooksPath) == .trusted([key]))
        #expect(IntegrationScanner.codexTrusted(inTOML: trusted, hooksJSON: hooks, hooksPath: hooksPath))

        let trustedHash = """
        [hooks.state."/Users/me/.codex/hooks.json:permission_request:0:0"]
        trusted_hash = "sha256:other"

        [hooks.state."\(key)"]
        trusted_hash = "sha256:feadd04e"
        """
        #expect(IntegrationScanner.codexTrusted(inTOML: trustedHash, hooksJSON: hooks, hooksPath: hooksPath))

        let otherOnly = """
        [hooks.state."/other/hooks.json:stop:0:0"]
        trusted = true
        """
        #expect(IntegrationScanner.codexTrust(inTOML: otherOnly, hooksJSON: hooks, hooksPath: hooksPath) == .untrusted)

        let siftFalse = """
        [hooks.state."other-tool"]
        trusted = true

        [hooks.state."\(key)"]
        trusted = false
        """
        #expect(IntegrationScanner.codexTrust(inTOML: siftFalse, hooksJSON: hooks, hooksPath: hooksPath) == .untrusted)
        #expect(!IntegrationScanner.codexTrusted(inTOML: siftFalse, hooksJSON: hooks, hooksPath: hooksPath))

        let nonBool = """
        [hooks.state."\(key)"]
        trusted = "yes"
        """
        if case .uncertain = IntegrationScanner.codexTrust(inTOML: nonBool, hooksJSON: hooks, hooksPath: hooksPath) {
            // expected
        } else {
            Issue.record("trusted 非布尔应判待确认")
        }

        let malformed = "[hooks.state.\"\(key)\"\ntrusted = true\n"
        if case .uncertain = IntegrationScanner.codexTrust(inTOML: malformed, hooksJSON: hooks, hooksPath: hooksPath) {
            // expected
        } else {
            Issue.record("坏 TOML 应判待确认")
        }

        if case .uncertain = IntegrationScanner.codexTrust(inTOML: trusted, hooksJSON: "{bad", hooksPath: hooksPath) {
            // expected
        } else {
            Issue.record("坏 hooks.json 应判待确认")
        }

        let noSift = """
        {"hooks":{"Stop":[{"hooks":[{"type":"command","command":"/usr/bin/other-tool"}]}]}}
        """
        if case .uncertain = IntegrationScanner.codexTrust(inTOML: trusted, hooksJSON: noSift, hooksPath: hooksPath) {
            // expected
        } else {
            Issue.record("没有 sift 条目应判待确认")
        }

        let legacy = """
        [hooks.state."abc"]
        trusted = true
        """
        if case .uncertain = IntegrationScanner.codexTrust(inTOML: legacy, hooksJSON: hooks, hooksPath: hooksPath) {
            // expected
        } else {
            Issue.record("不认识的旧 key 不应判已信任")
        }
    }

    @Test func detectsMultipleCodexSiftEntries() {
        let hooksPath = "/Users/me/.codex/hooks.json"
        let hooks = """
        {"hooks":{"Stop":[
          {"hooks":[{"type":"command","command":"/usr/bin/sift hook --source codex"}]},
          {"hooks":[{"type":"command","command":"/usr/bin/other-tool"}]},
          {"hooks":[{"type":"command","command":"/usr/bin/sift hook --source codex"}]}
        ]}}
        """
        let key0 = "\(hooksPath):stop:0:0"
        let key2 = "\(hooksPath):stop:2:0"
        let partial = """
        [hooks.state."\(key0)"]
        trusted = true

        [hooks.state."\(key2)"]
        trusted = false
        """
        #expect(IntegrationScanner.codexTrust(inTOML: partial, hooksJSON: hooks, hooksPath: hooksPath) == .untrusted)
        let full = """
        [hooks.state."\(key0)"]
        trusted = true

        [hooks.state."\(key2)"]
        trusted_hash = "sha256:ok"
        """
        #expect(IntegrationScanner.codexTrust(inTOML: full, hooksJSON: hooks, hooksPath: hooksPath) == .trusted([key0, key2]))
    }

    @Test func codexNeedsTrustSurfacesInCardState() {
        let card = AgentIntegration(
            source: .codex,
            hook: IntegrationItem(state: .needsTrust, detail: "无法确认 sift hook 是否已信任，请在 codex 中运行 /hooks 确认"),
            skills: SkillStatus(
                expected: [SkillSpec(name: "sift-daily-summary", version: "2.0.6", summary: "")],
                installed: ["sift-daily-summary"],
                outdated: [],
                missing: []
            ),
            mcp: IntegrationItem(state: .installed, detail: "ok")
        )
        #expect(card.state == .needsTrust)
        #expect(card.summary.contains("信任"))
        #expect(card.summary != "Hook、Skill、MCP 都已就绪")
    }

    @Test func detectsMCPRegistration() {
        let claude = """
        {"mcpServers":{"chatsift-wiki":{"type":"stdio","command":"sift","args":["mcp","serve"]}}}
        """
        #expect(IntegrationScanner.mcpConfigured(inJSON: claude, container: "mcpServers"))
        #expect(!IntegrationScanner.mcpConfigured(inJSON: claude, container: "mcp"))
        #expect(!IntegrationScanner.mcpConfigured(inJSON: #"{"mcpServers":{}}"#, container: "mcpServers"))

        let opencode = """
        {"mcp":{"chatsift-wiki":{"type":"local","command":["sift","mcp","serve"]}}}
        """
        #expect(IntegrationScanner.mcpConfigured(inJSON: opencode, container: "mcp"))

        let toml = """
        [mcp_servers.chatsift-wiki]
        command = "sift"
        """
        #expect(IntegrationScanner.mcpConfigured(inTOML: toml))
        #expect(!IntegrationScanner.mcpConfigured(inTOML: "[mcp_servers.other]\n"))
    }

    @Test func summarisesInstalledSkills() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("chatsift-integration-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: root) }

        let specs = [
            SkillSpec(name: "fresh", version: "1.0.0", summary: ""),
            SkillSpec(name: "stale", version: "2.0.0", summary: ""),
            SkillSpec(name: "absent", version: "1.0.0", summary: ""),
        ]

        for (name, version) in [("fresh", "1.0.0"), ("stale", "1.0.0")] {
            let dir = root.appendingPathComponent(name)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            try "---\nname: \(name)\nversion: \"\(version)\"\n---\n".write(
                to: dir.appendingPathComponent("SKILL.md"), atomically: true, encoding: .utf8
            )
        }

        let status = IntegrationScanner.skillStatus(for: .claude, expected: specs, root: root)
        #expect(status.installed == ["fresh", "stale"])
        #expect(status.outdated == ["stale"])
        #expect(status.missing == ["absent"])
        #expect(status.state == .outdated)
        #expect(status.text.contains("2/3"))

        let empty = IntegrationScanner.skillStatus(for: .claude, expected: specs, root: root.appendingPathComponent("none"))
        #expect(empty.state == .missing)
        #expect(empty.missing.count == 3)
    }

    @Test func quotesHookCommand() {
        #expect(IntegrationScanner.shellQuote("/usr/local/bin/sift") == "/usr/local/bin/sift")
        #expect(IntegrationScanner.shellQuote("/Users/me/My Apps/sift") == "'/Users/me/My Apps/sift'")
        #expect(IntegrationScanner.shellQuote("it's") == "'it'\\''s'")

        let binary = URL(fileURLWithPath: "/Users/me/My Apps/sift")
        #expect(IntegrationScanner.hookCommand(for: binary) == "'/Users/me/My Apps/sift' hook")
    }

    @Test func hookActivityMatchesSourceAndRereadsOnScan() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("chatsift-hook-activity-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let xdg = root.appendingPathComponent("xdg", isDirectory: true)
        let directory = SiftConfigDirectory(environment: ["XDG_CONFIG_HOME": xdg.path], homeDirectory: home)
        try FileManager.default.createDirectory(at: directory.chatsiftDirectory, withIntermediateDirectories: true)

        let now = try #require(HookStatus.parseDate("2026-12-29T16:40:12+08:00"))
        let oldAt = ISO8601DateFormatter().string(from: now.addingTimeInterval(-100 * 86400))
        let firstJSON = """
        {"version": 1, "entries": [
          {"at": "\(oldAt)", "source": "claude", "result": "written", "day": "2026-09-20"},
          {"at": "2026-12-29T16:39:00+08:00", "source": "claude", "result": "failed_write", "day": "2026-12-29"},
          {"at": "2026-12-29T16:40:00+08:00", "source": "codex", "result": "skipped_not_summary"},
          {"at": "2026-12-29T16:40:00+08:00", "source": "unknown", "result": "error"}
        ]}
        """
        try firstJSON.write(to: directory.hookStatusURL, atomically: true, encoding: .utf8)

        let scanned = IntegrationScanner.scan(expectedSkills: [], configDirectory: directory, now: now)
        let claude = try #require(scanned.first { $0.source == .claude })
        #expect(claude.hookActivity?.result == "failed_write")
        #expect(claude.hookActivity?.resultLabel == "写入失败")
        #expect(claude.hookActivity?.recentCount == 1)
        #expect(claude.hookActivity?.isFailure == true)

        let codex = try #require(scanned.first { $0.source == .codex })
        #expect(codex.hookActivity?.result == "skipped_not_summary")
        #expect(codex.hookActivity?.recentCount == 1)

        for source in [AgentSource.opencode, .gemini, .antigravity] {
            let item = try #require(scanned.first { $0.source == source })
            #expect(item.hookActivity == nil)
        }

        // 刷新（再次 scan）重新读取文件，而不是缓存旧结果
        let secondJSON = """
        {"version": 1, "entries": [
          {"at": "2026-12-29T16:40:10+08:00", "source": "codex", "result": "written", "day": "2026-12-29"}
        ]}
        """
        try secondJSON.write(to: directory.hookStatusURL, atomically: true, encoding: .utf8)
        let rescanned = IntegrationScanner.scan(expectedSkills: [], configDirectory: directory, now: now)
        let claudeAfter = try #require(rescanned.first { $0.source == .claude })
        #expect(claudeAfter.hookActivity == nil)
        let codexAfter = try #require(rescanned.first { $0.source == .codex })
        #expect(codexAfter.hookActivity?.result == "written")
        #expect(codexAfter.hookActivity?.resultLabel == "已写入")

        // 直接注入记录也按来源归属
        let injected = HookStatus(entries: [
            HookEntry(at: "2026-12-29T16:40:00+08:00", source: "gemini", result: "skipped_no_text", day: nil, project: nil)
        ])
        let injectedScan = IntegrationScanner.scan(expectedSkills: [], hookStatus: injected, now: now)
        let gemini = try #require(injectedScan.first { $0.source == .gemini })
        #expect(gemini.hookActivity?.result == "skipped_no_text")
        #expect(gemini.hookActivity?.recentCount == 1)
    }
}
