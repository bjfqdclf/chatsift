import Foundation
import Testing
@testable import ChatSift

struct CLIManagerTests {
    @Test func parsesUVVersion() {
        #expect(CLIManager.parseUVVersion("uv 0.11.21 (Homebrew 2026-06-11 aarch64-apple-darwin)\n") == "0.11.21")
        #expect(CLIManager.parseUVVersion("0.11.21") == "0.11.21")
        #expect(CLIManager.parseUVVersion("") == nil)
        #expect(CLIManager.parseUVVersion("\n \n") == nil)
    }

    @Test func parsesInstalledToolVersion() {
        #expect(CLIManager.parseToolVersion("chatsift v1.1.1\n- sift\n") == "1.1.1")
        #expect(CLIManager.parseToolVersion("other v0.1.0\n- other\n") == nil)
        #expect(CLIManager.parseToolVersion("") == nil)
        // 只写了包名、没写版本时不能瞎猜
        #expect(CLIManager.parseToolVersion("chatsift\n- sift\n") == nil)
    }

    @Test func buildsToolCommands() {
        #expect(CLIManager.installArguments(source: .github)
                == ["tool", "install", "--force", CLIManager.packageSpec])
        let local = URL(fileURLWithPath: "/tmp/chatsift")
        #expect(CLIManager.installArguments(source: .local(local))
                == ["tool", "install", "--force", "/tmp/chatsift"])
        #expect(CLIManager.arguments(for: .update, source: .github) == ["tool", "upgrade", "chatsift"])
        #expect(CLIManager.arguments(for: .uninstall, source: .github) == ["tool", "uninstall", "chatsift"])
    }

    @Test func previewStaysCopyable() {
        #expect(CLIManager.commandPreview(["tool", "upgrade", "chatsift"]) == "uv tool upgrade chatsift")
        #expect(CLIManager.commandPreview(["tool"], uv: "/opt/homebrew/bin/uv") == "/opt/homebrew/bin/uv tool")
    }
}
