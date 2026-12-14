import Foundation
import Testing
@testable import ChatSift

/// 客户端自更新与「客户端 + CLI」双线检查的纯逻辑测试。
///
/// 不碰网络、不建 AppModel：解析、版本比较、安装目标、提醒策略都能单独钉住，
/// 真下载与替换只留给 `CHATSIFT_UPDATE=1` 自检去跑。
struct AppUpdateTests {
    private func releaseJSON(asset: Bool) -> Data {
        let assets = asset
            ? #"[{"name":"ChatSift-2.0.2.dmg","browser_download_url":"https://example.com/ChatSift-2.0.2.dmg"}]"#
            : "[]"
        return Data("""
        {
          "tag_name": "v2.0.2",
          "html_url": "https://github.com/bjfqdclf/chatsift/releases/tag/v2.0.2",
          "assets": \(assets)
        }
        """.utf8)
    }

    @Test func parsesVersionAndDMGAsset() throws {
        let release = try #require(CLIManager.parseLatestRelease(releaseJSON(asset: true)))
        #expect(release.version == "2.0.2")
        #expect(release.dmgURL?.lastPathComponent == "ChatSift-2.0.2.dmg")
        #expect(release.pageURL?.absoluteString.hasSuffix("/v2.0.2") == true)
    }

    /// 老 Release 只挂源码包：不算失败，退到下载页。
    @Test func releaseWithoutDMGStillParses() throws {
        let release = try #require(CLIManager.parseLatestRelease(releaseJSON(asset: false)))
        #expect(release.version == "2.0.2")
        #expect(release.dmgURL == nil)
    }

    @Test func ignoresUnparsableRelease() {
        #expect(CLIManager.parseLatestRelease(Data(#"{}</a>"#.utf8)) == nil)
        #expect(CLIManager.parseLatestRelease(Data(#"{"tag_name":""}"#.utf8)) == nil)
    }

    /// 正常装在「应用程序」里就原地替换。
    @Test func installTargetStaysNextToRunningBundle() {
        let bundle = URL(fileURLWithPath: "/Applications/ChatSift.app")
        #expect(AppUpdater.installTarget(bundle: bundle).path == bundle.path)
    }

    /// 从只读镜像里运行时原地写不进去，改为装到「应用程序」。
    @Test func installTargetMovesOutOfReadOnlyVolume() {
        let bundle = URL(fileURLWithPath: "/Volumes/ChatSift 2.0.2/ChatSift.app")
        let target = AppUpdater.installTarget(bundle: bundle)
        #expect(target.path == "/Applications/ChatSift.app")
    }

    @Test func acceptsOnlyPlainVersionStrings() {
        #expect(AppUpdater.isValidVersion("2.0.2"))
        #expect(AppUpdater.isValidVersion("1.10.0-beta.1"))
        #expect(!AppUpdater.isValidVersion(""))
        #expect(!AppUpdater.isValidVersion("../2.0.2"))
        #expect(!AppUpdater.isValidVersion("2.0.2; rm -rf /"))
        #expect(!AppUpdater.isValidVersion("v2.0.2"))
        #expect(!AppUpdater.isValidVersion(String(repeating: "9", count: 40)))
    }

    /// 脚本必须在校验版本之后才动旧的 bundle，并且失败能回滚 —— 自动更新最怕半途而废。
    @Test func updateScriptVerifiesBeforeSwapping() throws {
        let script = AppUpdater.scriptText
        #expect(script.contains("hdiutil attach"))
        #expect(script.contains("CFBundleShortVersionString"))
        #expect(script.contains("ditto"))
        #expect(script.contains("mv \"$OLD\" \"$TARGET\""))
        #expect(script.contains("xattr -dr com.apple.quarantine"))
        let versionCheck = try #require(script.range(of: "CFBundleShortVersionString"))
        let swap = try #require(script.range(of: "mv \"$TARGET\" \"$OLD\""))
        #expect(versionCheck.lowerBound < swap.lowerBound)
    }

    /// bash 在 UTF-8 locale 下会把紧跟变量的多字节字符算进变量名：
    /// `$EXPECT（` 会被当成没定义过的 `$EXPECT（`，脚本第一行就 `unbound variable`。
    /// 所以变量后面挨着中文时必须写 `${...}`。
    @Test func scriptNeverGluesVariableToWideCharacters() throws {
        let risky = try Regex(#"\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7F]"#)
        #expect(AppUpdater.scriptText.firstMatch(of: risky) == nil)
    }

    /// 自动检查同一版本只提醒一次；点过「跳过」以后彻底静默；手动检查照旧。
    @Test func promptPolicyRespectsSkipAndRepeat() {
        #expect(UpdatePolicy.shouldPrompt(manual: false, release: "2.0.2", skippedVersion: nil, promptedVersion: nil))
        #expect(!UpdatePolicy.shouldPrompt(manual: false, release: "2.0.2", skippedVersion: nil, promptedVersion: "2.0.2"))
        #expect(!UpdatePolicy.shouldPrompt(manual: false, release: "2.0.2", skippedVersion: "2.0.2", promptedVersion: nil))
        // 换了一个更新的版本，之前跳过的是旧版本，仍然要提醒。
        #expect(UpdatePolicy.shouldPrompt(manual: false, release: "2.0.3", skippedVersion: "2.0.2", promptedVersion: "2.0.2"))
        #expect(UpdatePolicy.shouldPrompt(manual: true, release: "2.0.2", skippedVersion: "2.0.2", promptedVersion: "2.0.2"))
    }

    /// 客户端与 CLI 各自比各自已装的版本：只有落后的那一侧带「可更新到」。
    @Test func promptListsOnlyTheOutdatedSide() {
        let release = LatestRelease(version: "2.0.2", dmgURL: nil, pageURL: nil)
        let prompt = UpdatePrompt(
            release: release,
            appVersion: CLIManager.updateState(installed: "2.0.0", latest: release.version).availableVersion,
            cliVersion: CLIManager.updateState(installed: "2.0.2", latest: release.version).availableVersion
        )
        #expect(prompt.appVersion == "2.0.2")
        #expect(prompt.cliVersion == nil)
        #expect(prompt.hasUpdate)

        let fresh = UpdatePrompt(
            release: release,
            appVersion: CLIManager.updateState(installed: "2.0.2", latest: release.version).availableVersion,
            cliVersion: CLIManager.updateState(installed: "2.0.5", latest: release.version).availableVersion
        )
        #expect(!fresh.hasUpdate)
    }

    @Test func phaseTracksBusyAndFailure() {
        #expect(!AppUpdatePhase.idle.isBusy)
        #expect(AppUpdatePhase.downloading.isBusy)
        #expect(AppUpdatePhase.preparing.isBusy)
        #expect(!AppUpdatePhase.failed("磁盘满了").isBusy)
        #expect(AppUpdatePhase.failed("磁盘满了").failure == "磁盘满了")
        #expect(AppUpdatePhase.idle.failure == nil)
    }

    /// API 被限流时的兜底：网页 `/releases/latest` 会跳到 `/releases/tag/v2.0.2`。
    @Test func readsVersionFromReleaseTagURL() {
        func version(_ path: String) -> String? {
            CLIManager.parseVersion(fromReleaseURL: URL(string: "https://github.com\(path)")!)
        }
        #expect(version("/bjfqdclf/chatsift/releases/tag/v2.0.2") == "2.0.2")
        #expect(version("/bjfqdclf/chatsift/releases/tag/2.0.2") == "2.0.2")
        #expect(version("/bjfqdclf/chatsift/releases") == nil)
        #expect(version("/bjfqdclf/chatsift/releases/tag/") == nil)
        #expect(version("/bjfqdclf/chatsift/releases/tag/v2.0.2-beta.1") == "2.0.2-beta.1")
    }

    /// 没有 API 时按发版约定拼附件地址；版本号不合法就不拼。
    @Test func buildsDownloadURLFromVersion() {
        let url = CLIManager.downloadURL(version: "2.0.2")
        #expect(url?.absoluteString == "https://github.com/bjfqdclf/chatsift/releases/download/v2.0.2/ChatSift-2.0.2.dmg")
        #expect(CLIManager.downloadURL(version: "") == nil)
        #expect(CLIManager.downloadURL(version: "../2.0.2") == nil)
    }
}

/// 需要拦网络的两条：都挂在已有的 serialized 套件上，避免与别处的 StubURLProtocol 抢 handler。
extension CLIUpdateCheckTests {
    /// 403 要能说清是「限流」，并且两条路都失败时把原因一起带出来，不能只丢一句 GitHub 返回。
    @Test func reportsRateLimitWithFallbackReason() async {
        StubURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 403, httpVersion: nil, headerFields: nil
            )!
            return (response, Data(#"{"message":"API rate limit exceeded"}"#.utf8))
        }
        let result = await CLIManager.fetchLatestRelease(session: StubURLProtocol.makeSession())
        guard case let .failure(reason) = result else {
            Issue.record("403 不该被当成成功")
            return
        }
        #expect(reason.contains("限流"))
        #expect(reason.contains("网页"))
    }

    /// 接口正常时不该多打一次网页请求：handler 只记住调用次数。
    @Test func usesAPIWhenItWorks() async {
        let calls = Counter()
        StubURLProtocol.handler = { request in
            calls.value += 1
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil
            )!
            return (response, Data(#"{"tag_name":"v2.0.2","assets":[]}"#.utf8))
        }
        let result = await CLIManager.fetchLatestRelease(session: StubURLProtocol.makeSession())
        #expect(result == .success(LatestRelease(version: "2.0.2", dmgURL: nil, pageURL: nil)))
        #expect(calls.value == 1)
    }
}

/// 跨线程/多次回调里数请求次数用。
private final class Counter: @unchecked Sendable {
    var value = 0
}
