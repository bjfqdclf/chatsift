import Foundation
import Testing
@testable import ChatSift

struct IntegrationTests {
    @Test func parsesSkillList() {
        let text = """
        sift-daily-digest\tv1.0.0\t合并当天总结
        sift-daily-summary\tv2.0.3\t总结今天
        broken line without tabs
        """
        let specs = IntegrationScanner.parseSkillList(text)
        #expect(specs.count == 2)
        #expect(specs[0].name == "sift-daily-digest")
        #expect(specs[0].version == "1.0.0")
        #expect(specs[1].name == "sift-daily-summary")
        #expect(specs[1].summary == "总结今天")
    }

    @Test func readsFrontmatterVersion() {
        let text = """
        ---
        name: sift-daily-summary
        version: "2.0.3"
        description: x
        ---

        正文
        """
        #expect(IntegrationScanner.frontmatterVersion(text) == "2.0.3")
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

    @Test func detectsCodexTrust() {
        #expect(IntegrationScanner.codexTrusted(inTOML: "[hooks.state.\"abc\"]\ntrusted = true\n"))
        #expect(!IntegrationScanner.codexTrusted(inTOML: "[mcp_servers.chatsift-wiki]\nurl = \"x\"\n"))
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
}
