import Foundation
import Testing
@testable import ChatSift

@Suite("凭据提示解析与展示")
@MainActor
struct SecretWarningNoticeTests {
    private let sentinel = "sk-proj-SentinelValue1234567890"

    @Test func parsesWarnLinesAndSummary() throws {
        let line = SecretWarningNotice.parse(
            line: "⚠️ 凭据提示：/tmp/vault/Daily/2026-11-30/claude.md:12 · openai_key"
        )
        #expect(line?.items.count == 1)
        #expect(line?.items.first?.file == "/tmp/vault/Daily/2026-11-30/claude.md")
        #expect(line?.items.first?.line == 12)
        #expect(line?.items.first?.kind == "openai_key")
        #expect(line?.totalCount == 1)
        #expect(line?.isRedacted == false)

        let notice = try #require(SecretWarningNotice.parse(lines: [
            "普通日志输出",
            "⚠️ 凭据提示：/tmp/a.md:2 · github_token",
            "⚠️ 凭据提示：/tmp/a.md:9 · unknown_kind",
            "提示：发现 3 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑",
        ]))
        #expect(notice.items.map(\.kind) == ["github_token", "unknown_kind"])
        #expect(notice.totalCount == 3)
        #expect(notice.suggestsRedact)
        #expect(notice.truncated == false)
        #expect(notice.caption() == "⚠️ 发现 3 处疑似凭据（未修改内容，可用 --redact-secrets 打码）")
        #expect(notice.accessibilityLabel()?.contains("不保证覆盖全部敏感内容") == true)

        // 未知类型宽松显示原文。
        #expect(notice.items.last?.kind == "unknown_kind")
    }

    @Test func parsesAnsiRedactedAndTruncated() throws {
        let notice = try #require(SecretWarningNotice.parse(lines: [
            "\u{001B}[33m⚠️ 凭据提示：/tmp/wiki/log.md:1 · openai_key\u{001B}[0m",
            "\u{001B}[33m已打码 51 处疑似凭据（[REDACTED:openai_key]）\u{001B}[0m（仅显示前 50 处）",
        ]))
        #expect(notice.isRedacted)
        #expect(notice.totalCount == 51)
        #expect(notice.truncated)
        #expect(notice.items.first?.file == "/tmp/wiki/log.md")
        #expect(notice.caption()?.hasPrefix("已打码 51 处疑似凭据") == true)
        #expect(notice.caption()?.contains("仅显示前 50 处") == true)
        #expect(notice.accessibilityLabel()?.contains("旧笔记与备份不会回溯清理") == true)

        let truncatedWarn = try #require(SecretWarningNotice.parse(lines: [
            "提示：发现 60 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑（仅显示前 50 处）",
        ]))
        #expect(truncatedWarn.truncated)
        #expect(truncatedWarn.totalCount == 60)
        #expect(truncatedWarn.caption()?.contains("仅显示前 50 处") == true)
    }

    @Test func unmatchedLinesReturnNil() {
        #expect(SecretWarningNotice.parse(line: "") == nil)
        #expect(SecretWarningNotice.parse(line: "普通日志输出") == nil)
        #expect(SecretWarningNotice.parse(line: "凭据提示：缺少分隔符") == nil)
        #expect(SecretWarningNotice.parse(line: "凭据提示：/tmp/a.md:not-a-line · openai_key") == nil)
        #expect(SecretWarningNotice.parse(lines: ["a", "b"]) == nil)
        #expect(SecretWarningNotice.parse(text: "nothing to see") == nil)
        #expect(SecretWarningNotice().caption() == nil)
        #expect(SecretWarningNotice().accessibilityLabel() == nil)
    }

    @Test func parsesJSONWarningsLenientlyAndIgnoresBadFields() throws {
        let json = """
        {
          "date": "2026-11-30",
          "secret_warnings": [
            {"file": "/tmp/wiki/concepts/a.md", "line": 4, "kind": "openai_key"},
            {"file": "/tmp/wiki/log.md", "line": 1, "kind": "bearer_token"},
            {"file": "/tmp/wiki/bad.md", "line": true, "kind": "openai_key"},
            {"file": "/tmp/wiki/bad.md", "line": "2", "kind": "openai_key"},
            {"file": 123, "line": 2, "kind": "openai_key"},
            {"file": "/tmp/wiki/bad.md", "line": 2, "kind": 7}
          ],
          "secret_warnings_truncated": false
        }
        """
        let notice = try #require(SecretWarningNotice.parseJSON(json))
        #expect(notice.items.count == 2)
        #expect(notice.items.map(\.file) == ["/tmp/wiki/concepts/a.md", "/tmp/wiki/log.md"])
        #expect(notice.totalCount == 2)
        #expect(notice.truncated == false)
        #expect(notice.isRedacted == false)

        let truncated = try #require(SecretWarningNotice.parseJSON("""
        {"secret_warnings":[{"file":"/tmp/a.md","line":1,"kind":"openai_key"}],"secret_warnings_truncated":true}
        """))
        #expect(truncated.truncated)

        // 类型错误 / 缺字段 / 空数组忽略。
        #expect(SecretWarningNotice.parseJSON(#"{"secret_warnings":[{"file":"/tmp/a","line":1}],"secret_warnings_truncated":true}"#) == nil)
        #expect(SecretWarningNotice.parseJSON(#"{"secret_warnings":"oops"}"#) == nil)
        #expect(SecretWarningNotice.parseJSON(#"{"secret_warnings":[{"file":"/tmp/a","line":1,"kind":"openai_key"}],"secret_warnings_truncated":"yes"}"#)?.truncated == false)
        #expect(SecretWarningNotice.parseJSON("{}") == nil)
        #expect(SecretWarningNotice.parseJSON("not json") == nil)

        // 文本行 + JSON 同一批命中只取最大计数，条目去重。
        let combined = try #require(SecretWarningNotice.parse(text: """
        ⚠️ 凭据提示：/tmp/a.md:1 · openai_key
        提示：发现 2 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑
        {"secret_warnings":[{"file":"/tmp/a.md","line":1,"kind":"openai_key"}],"secret_warnings_truncated":false}
        """))
        #expect(combined.totalCount == 2)
        #expect(combined.items.count == 1)
        #expect(combined.suggestsRedact)
        #expect(combined.caption()?.contains(sentinel) == false)
        #expect(combined.accessibilityLabel()?.contains(sentinel) == false)
    }

    @Test func appModelTracksWarningsAcrossPipelineAndClearsOnNewRunAndDateChange() throws {
        let harness = try makeHarness(sources: ["claude"])
        defer { harness.cleanup() }
        let model = harness.model

        harness.box.handler = { arguments in
            if arguments.first == "summarize" {
                return LaunchResult(
                    code: 0,
                    output: """
                    ⚠️ 凭据提示：/tmp/vault/Daily/2026-11-30/claude.md:8 · openai_key
                    提示：发现 2 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑
                    """
                )
            }
            if arguments.first == "digest" {
                return LaunchResult(
                    code: 0,
                    output: """
                    ⚠️ 凭据提示：/tmp/vault/DailySiftWiki/2026-11-30.md:3 · bearer_token
                    提示：发现 1 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑
                    """
                )
            }
            return LaunchResult(code: 0, output: nil)
        }

        model.runPipeline([.summarize, .digest])
        #expect(harness.box.calls.count == 1)

        var exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(model.secretWarningItems.count == 1)
        #expect(model.secretWarningCounts["openai_key"] == 1)
        #expect(model.secretWarningNotice?.totalCount == 2)
        #expect(model.secretWarningNotice?.caption()?.contains("发现 2 处疑似凭据") == true)

        // 队列继续到 digest，跨步骤累加计数但保留各自条目。
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(harness.box.calls.map(\.first) == ["summarize", "digest"])
        #expect(model.secretWarningItems.count == 2)
        #expect(model.secretWarningCounts["openai_key"] == 1)
        #expect(model.secretWarningCounts["bearer_token"] == 1)
        #expect(model.secretWarningNotice?.totalCount == 3)
        #expect(model.secretWarningNotice?.caption()?.contains("发现 3 处疑似凭据") == true)

        // 新运行先清空上一轮提示，不保留旧结果。
        harness.box.handler = { _ in LaunchResult(code: 0, output: "普通输出") }
        model.runPipeline([.summarize])
        #expect(model.secretWarningItems.isEmpty)
        #expect(model.secretWarningCounts.isEmpty)
        #expect(model.secretWarningNotice == nil)
        exit = harness.box.pendingExits.removeFirst()
        exit(0)

        // 跨日切换清空提示。
        harness.box.handler = { arguments in
            if arguments.first == "summarize" {
                return LaunchResult(
                    code: 0,
                    output: "⚠️ 凭据提示：/tmp/vault/Daily/2026-11-30/claude.md:8 · openai_key\n提示：发现 1 处疑似凭据\n"
                )
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline([.summarize])
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(model.secretWarningItems.count == 1)

        model.summarizeDate = SiftDate.offset(-1)
        #expect(model.secretWarningItems.isEmpty)
        #expect(model.secretWarningCounts.isEmpty)
        #expect(model.secretWarningNotice == nil)
    }

    @Test func appModelParsesIngestJSONWarningsAndRedactedCaption() throws {
        let harness = try makeHarness(sources: ["claude"])
        defer { harness.cleanup() }
        let model = harness.model

        let output = """
        {
          "root": "/tmp/kb/wiki",
          "dry_run": false,
          "pages": ["/tmp/kb/wiki/concepts/a.md"],
          "items": [{"source":"raw/a.md","title":"A","status":"new","pages":[],"log":"写入","error":""}],
          "secret_warnings": [
            {"file": "/tmp/kb/wiki/concepts/a.md", "line": 5, "kind": "openai_key"}
          ],
          "secret_warnings_truncated": false
        }
        """
        harness.box.handler = { _ in LaunchResult(code: 0, output: output) }
        model.run("摄入原文", arguments: ["ingest", "--json"])
        let exit = harness.box.pendingExits.removeFirst()
        exit(0)

        #expect(model.secretWarningItems.count == 1)
        #expect(model.secretWarningItems.first?.file == "/tmp/kb/wiki/concepts/a.md")
        #expect(model.secretWarningCounts["openai_key"] == 1)
        #expect(model.secretWarningNotice?.totalCount == 1)
        #expect(model.secretWarningNotice?.isRedacted == false)

        // redact 模式展示已打码计数；新运行前清空旧提示。
        harness.box.handler = { _ in
            LaunchResult(
                code: 0,
                output: """
                ⚠️ 凭据提示：/tmp/wiki/log.md:1 · openai_key
                已打码 1 处疑似凭据（[REDACTED:openai_key]）
                """
            )
        }
        model.run("合并今日汇总", arguments: ["digest", "--date", "2026-11-30"])
        let exit2 = harness.box.pendingExits.removeFirst()
        exit2(0)
        #expect(model.secretWarningItems.count == 1)
        #expect(model.secretWarningNotice?.isRedacted == true)
        #expect(model.secretWarningNotice?.caption() == "已打码 1 处疑似凭据")
        #expect(model.secretWarningNotice?.accessibilityLabel()?.contains("旧笔记与备份") == true)
    }

    @Test func appModelCancelClearsWarnings() throws {
        let harness = try makeHarness(sources: ["claude"])
        defer { harness.cleanup() }
        let model = harness.model

        harness.box.handler = { arguments in
            if arguments.first == "summarize" {
                return LaunchResult(
                    code: 0,
                    output: "⚠️ 凭据提示：/tmp/a.md:1 · openai_key\n提示：发现 1 处疑似凭据\n"
                )
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline([.summarize, .digest])
        let exit = harness.box.pendingExits.removeFirst()
        exit(0)
        // 汇总步骤正在运行，上一轮总结的凭据提示还在。
        #expect(model.isRunning)
        #expect(model.secretWarningItems.count == 1)
        model.cancel()
        #expect(model.secretWarningItems.isEmpty)
        #expect(model.secretWarningCounts.isEmpty)
        #expect(model.secretWarningNotice == nil)
        let exit2 = harness.box.pendingExits.removeFirst()
        exit2(0)
        #expect(model.secretWarningItems.isEmpty)
    }

    // MARK: - 测试脚手架

    private struct LaunchResult {
        var code: Int32
        var output: String?
    }

    private final class LauncherBox {
        var calls: [[String]] = []
        var handler: (([String]) -> LaunchResult)?
        var pendingExits: [(Int32) -> Void] = []
    }

    private struct Harness {
        let model: AppModel
        let sender: RecordingNotificationSender
        let box: LauncherBox
        let defaults: UserDefaults
        let suite: String
        let home: URL

        func cleanup() {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
    }

    private func makeHarness(sources: [String]) throws -> Harness {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
        defaults.set(sources, forKey: "defaultSources")
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftSecretWarningHome-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let model = AppModel(defaults: defaults, notificationCoordinator: coordinator)
        model.homeOverride = home.path
        let box = LauncherBox()
        model.runProcessLauncher = { _, arguments, _, onOutput, onExit in
            box.calls.append(arguments)
            let result = box.handler?(arguments) ?? LaunchResult(code: 0, output: nil)
            if let output = result.output { onOutput(output) }
            box.pendingExits.append(onExit)
        }
        return Harness(
            model: model,
            sender: sender,
            box: box,
            defaults: defaults,
            suite: suite,
            home: home
        )
    }
}
