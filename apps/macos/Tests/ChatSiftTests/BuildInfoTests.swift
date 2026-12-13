import Foundation
import Testing
@testable import ChatSift

struct BuildInfoTests {
    @Test func parsesSiftVersionOutput() {
        #expect(BuildInfo.parseVersion("sift 1.1.0\n") == "1.1.0")
        #expect(BuildInfo.parseVersion("sift 1.1.0") == "1.1.0")
        #expect(BuildInfo.parseVersion("1.1.0\n") == "1.1.0")
        #expect(BuildInfo.parseVersion("\n  sift 1.1.0  \n第二行\n") == "1.1.0")
        #expect(BuildInfo.parseVersion("") == nil)
        #expect(BuildInfo.parseVersion("\n \n") == nil)
    }

    @Test func clientVersionComesFromInfoPlist() {
        // 测试 bundle 里没有 CFBundleShortVersionString 时退回占位符，不会崩
        #expect(!BuildInfo.shortVersion.isEmpty)
        #expect(BuildInfo.display.hasPrefix(BuildInfo.shortVersion))
    }
}
