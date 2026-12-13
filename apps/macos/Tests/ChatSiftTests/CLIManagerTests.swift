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

    @Test func comparesVersionsNumerically() {
        #expect(CLIManager.compareVersions("1.1.1", "2.0.0") == -1)
        #expect(CLIManager.compareVersions("2.0.0", "2.0.0") == 0)
        #expect(CLIManager.compareVersions("v2.0.1", "2.0.0") == 1)
        // 逐段比数字，1.10 比 1.9 新
        #expect(CLIManager.compareVersions("1.10.0", "1.9.0") == 1)
        #expect(CLIManager.compareVersions("1.1", "1.1.0") == 0)
        #expect(CLIManager.compareVersions("2.0.0-rc1", "2.0.0") == 0)
        #expect(CLIManager.compareVersions("abc", "1.0.0") == nil)
    }

    @Test func parsesLatestReleaseTag() {
        let json = Data(#"{"tag_name":"v2.0.0","name":"ChatSift 2.0.0"}"#.utf8)
        #expect(CLIManager.parseLatestTag(json) == "2.0.0")
        #expect(CLIManager.parseLatestTag(Data(#"{"tag_name":"2.0.0"}"#.utf8)) == "2.0.0")
        #expect(CLIManager.parseLatestTag(Data(#"{"message":"Not Found"}"#.utf8)) == nil)
        #expect(CLIManager.parseLatestTag(Data("not json".utf8)) == nil)
    }

    @Test func decidesWhetherCLIIsLatest() {
        // 客户端 2.0.0 + CLI 1.1.1 是最新的情况：只看 CLI 是否落后于 Release
        #expect(CLIManager.updateState(installed: "1.1.1", latest: "1.1.1") == .upToDate("1.1.1"))
        #expect(CLIManager.updateState(installed: "1.1.1", latest: "2.0.0") == .outdated("2.0.0"))
        #expect(CLIManager.updateState(installed: nil, latest: "2.0.0") == .failed("没读到已安装的版本"))
    }
}
