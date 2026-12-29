import Foundation
import Testing
@testable import ChatSift

@Suite("本地会话排除提示")
@MainActor
struct ExclusionNoticeTests {
    @Test func parsesCountLinesStageLinesAndExcludedAll() {
        let cliLine = SummaryExclusionNotice.parse(line: "排除：2 个会话（命中本地排除规则）")
        #expect(cliLine?.count == 2)
        #expect(cliLine?.excludedAll == false)
        #expect(cliLine?.source == nil)

        let ansiLine = SummaryExclusionNotice.parse(
            line: "\u{001B}[36m排除：5 个会话（命中本地排除规则）\u{001B}[0m"
        )
        #expect(ansiLine?.count == 5)
        #expect(ansiLine?.excludedAll == false)

        let stageLine = SummaryExclusionNotice.parse(
            line: "素材：claude · 2026-11-30 · 1 个会话文件 · 用户 2 条 / 助手 3 条 · 2 字符 · 排除 3 个会话"
        )
        #expect(stageLine?.count == 3)
        #expect(stageLine?.excludedAll == false)
        #expect(stageLine?.source == .claude)

        let allLine = SummaryExclusionNotice.parse(
            line: "2026-11-30 的 claude 会话全部命中本地排除规则（2 个），未调用模型"
        )
        #expect(allLine?.count == 2)
        #expect(allLine?.excludedAll == true)
        #expect(allLine?.source == .claude)

        let allWithoutCount = SummaryExclusionNotice.parse(line: "来源全部命中本地排除规则")
        #expect(allWithoutCount?.count == nil)
        #expect(allWithoutCount?.excludedAll == true)

        let aggregated = SummaryExclusionNotice.parse(
            lines: ["无关输出", "素材：codex · 2026-11-30 · 排除 4 个会话"],
            defaultSource: .codex
        )
        #expect(aggregated?.count == 4)
        #expect(aggregated?.source == .codex)
        #expect(aggregated?.excludedAll == false)

        let defaulted = SummaryExclusionNotice.parse(
            lines: ["排除：1 个会话（命中本地排除规则）"],
            defaultSource: .gemini
        )
        #expect(defaulted?.count == 1)
        #expect(defaulted?.source == .gemini)
    }

    @Test func unmatchedAndUntrustedLinesReturnNil() {
        #expect(SummaryExclusionNotice.parse(line: "") == nil)
        #expect(SummaryExclusionNotice.parse(line: "普通日志输出") == nil)
        #expect(SummaryExclusionNotice.parse(line: "排除：两个会话") == nil)
        #expect(SummaryExclusionNotice.parse(line: "排除：0 个会话")?.count == 0)
        #expect(SummaryExclusionNotice.parse(line: String(repeating: "排除", count: 1000)) == nil)
        #expect(SummaryExclusionNotice.parse(line: "排除：999999999999999999999999 个会话") == nil)
        #expect(SummaryExclusionNotice.parse(lines: ["a", "b"], defaultSource: .claude) == nil)
    }

    @Test func captionOrdersSourcesAndMarksAllExcluded() {
        #expect(SummaryExclusionNotice.caption(counts: [:], excludedAll: []) == nil)
        #expect(SummaryExclusionNotice.accessibilityLabel(counts: [:], excludedAll: []) == nil)

        let caption = SummaryExclusionNotice.caption(
            counts: [.codex: 1, .claude: 2],
            excludedAll: []
        )
        #expect(caption == "本次运行已按排除规则跳过：claude 2 个会话、codex 1 个会话")

        let allCaption = SummaryExclusionNotice.caption(
            counts: [.claude: 2],
            excludedAll: [.claude]
        )
        #expect(allCaption?.contains("来源已按排除规则跳过") == true)
        #expect(allCaption?.contains("2 个会话") == true)

        let withoutCount = SummaryExclusionNotice.caption(
            counts: [:],
            excludedAll: [.codex]
        )
        #expect(withoutCount == "本次运行已按排除规则跳过：codex 来源已按排除规则跳过")

        let label = SummaryExclusionNotice.accessibilityLabel(
            counts: [.codex: 1, .claude: 2],
            excludedAll: []
        )
        #expect(label?.contains(caption ?? "") == true)
        #expect(label?.contains("不会发送给模型或写入每日笔记") == true)
    }

    @Test func appModelTracksPartialExclusionUntilQueueEndsOrDateChanges() throws {
        let harness = try makeHarness(sources: ["claude", "codex"])
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { arguments in
            if arguments.first == "summarize",
               let index = arguments.firstIndex(of: "--source"),
               arguments[index + 1] == "claude" {
                return LaunchResult(
                    code: 0,
                    output: "素材：claude · 2026-11-30 · 排除 2 个会话\n排除：2 个会话（命中本地排除规则）\n"
                )
            }
            return LaunchResult(code: 0, output: nil)
        }

        model.runPipeline([.summarize])
        #expect(harness.box.calls.count == 1)
        #expect(harness.box.pendingExits.count == 1)

        var exit = harness.box.pendingExits.removeFirst()
        exit(0)
        // claude 完成后队列还有 codex，提示先保留并归属到 claude。
        #expect(harness.box.calls.count == 2)
        #expect(model.summarizeExcludedCounts[.claude] == 2)
        #expect(model.summarizeExcludedCounts[.codex] == nil)
        #expect(model.summarizeExcludedAll.isEmpty)
        #expect(model.summarizeExcludedCounts.count == 1)

        // 队尾清空。
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(model.summarizeExcludedCounts.isEmpty)
        #expect(model.summarizeExcludedAll.isEmpty)
        #expect(!model.isRunning)

        // 切换日期也清空上次命中提示。
        harness.box.handler = { arguments in
            if arguments.first == "summarize",
               let index = arguments.firstIndex(of: "--source"),
               arguments[index + 1] == "claude" {
                return LaunchResult(code: 0, output: "排除：3 个会话（命中本地排除规则）\n")
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline([.summarize])
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(model.summarizeExcludedCounts[.claude] == 3)
        model.summarizeDate = SiftDate.offset(-1)
        #expect(model.summarizeExcludedCounts.isEmpty)
        #expect(model.summarizeExcludedAll.isEmpty)
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(!model.isRunning)
    }

    @Test func appModelExitCode3AllExcludedRecordsEmptyAndClearsOnAbort() async throws {
        let harness = try makeHarness(sources: ["claude", "codex"])
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { arguments in
            if arguments.first == "summarize",
               let index = arguments.firstIndex(of: "--source") {
                if arguments[index + 1] == "claude" {
                    return LaunchResult(
                        code: PipelineExit.emptySource,
                        output: "2026-11-30 的 claude 会话全部命中本地排除规则（2 个），未调用模型\n"
                    )
                }
                return LaunchResult(
                    code: PipelineExit.emptySource,
                    output: "2026-11-30 没有找到 codex 的对话记录，换个来源或日期试试\n"
                )
            }
            return LaunchResult(code: 0, output: nil)
        }

        model.runPipeline(PipelineStep.allCases)
        #expect(harness.box.calls.count == 1)

        var exit = harness.box.pendingExits.removeFirst()
        exit(PipelineExit.emptySource)

        // 退出码 3 且全部命中：不重试，继续下一个来源；中间态记录全部跳过与计数。
        #expect(harness.box.calls.count == 2)
        #expect(model.summarizeExcludedCounts[.claude] == 2)
        #expect(model.summarizeExcludedAll == [.claude])
        #expect(model.logs.contains { $0.text.contains("Claude Code：全部会话命中本地排除规则，已跳过") })

        exit = harness.box.pendingExits.removeFirst()
        exit(PipelineExit.emptySource)

        // 两个来源都为空：按原有 allEmpty 路径跳过后续步骤，同时清空排除提示。
        #expect(harness.box.calls.count == 2)
        #expect(model.summarizeExcludedCounts.isEmpty)
        #expect(model.summarizeExcludedAll.isEmpty)
        #expect(!model.isRunning)

        try await waitUntil { harness.sender.messages.count == 1 }
        #expect(harness.sender.messages[0].title == "运行全部已跳过")
        #expect(harness.sender.messages[0].body.contains("所有来源均为空"))
    }

    @Test func appModelAllExcludedSourceCountsAsEmptyInMixedRun() async throws {
        let harness = try makeHarness(sources: ["claude", "codex"])
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { arguments in
            if arguments.first == "summarize",
               let index = arguments.firstIndex(of: "--source"),
               arguments[index + 1] == "claude" {
                return LaunchResult(
                    code: PipelineExit.emptySource,
                    output: "2026-11-30 的 claude 会话全部命中本地排除规则（1 个），未调用模型\n"
                )
            }
            return LaunchResult(code: 0, output: nil)
        }

        model.runPipeline(PipelineStep.allCases)
        var exit = harness.box.pendingExits.removeFirst()
        exit(PipelineExit.emptySource)
        #expect(model.summarizeExcludedAll == [.claude])
        #expect(model.summarizeExcludedCounts[.claude] == 1)

        // codex 成功 → 继续 digest / compile，说明 claude 记为 empty 而非 failed。
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(harness.box.calls.map(\.first) == ["summarize", "summarize", "digest"])
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(harness.box.calls.map(\.first) == ["summarize", "summarize", "digest", "compile"])
        exit = harness.box.pendingExits.removeFirst()
        exit(0)
        #expect(model.summarizeExcludedCounts.isEmpty)
        #expect(model.summarizeExcludedAll.isEmpty)

        try await waitUntil { harness.sender.messages.count == 1 }
        #expect(harness.sender.messages[0].title == "运行全部成功")
        #expect(harness.sender.messages[0].body.contains("1 个来源为空已跳过"))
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
            .appendingPathComponent("ChatSiftExclusionHome-\(UUID().uuidString)", isDirectory: true)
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

    private func waitUntil(_ condition: @escaping () -> Bool, attempts: Int = 2000) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
    }
}
