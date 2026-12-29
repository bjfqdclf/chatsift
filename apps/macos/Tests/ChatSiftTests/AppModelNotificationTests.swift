import Foundation
import Testing
@testable import ChatSift

@Suite("长任务通知接线")
@MainActor
struct LongTaskNotificationTests {
    private struct LaunchResult {
        var code: Int32
        var output: String?
    }

    private final class LauncherBox {
        var calls: [[String]] = []
        var handler: (([String]) -> LaunchResult)?
        var pendingExit: ((Int32) -> Void)?
    }

    private func makeModel(sources: [String] = ["claude"]) throws -> (
        AppModel,
        RecordingNotificationSender,
        FakeNotificationAuthorizer,
        LauncherBox,
        UserDefaults,
        String,
        URL
    ) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
        defaults.set(sources, forKey: "defaultSources")
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftHome-\(UUID().uuidString)", isDirectory: true)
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
            if box.pendingExit != nil {
                box.pendingExit = onExit
            } else {
                DispatchQueue.main.async { onExit(result.code) }
            }
        }
        return (model, sender, authorizer, box, defaults, suite, home)
    }

    private func waitUntil(_ condition: @escaping () -> Bool, attempts: Int = 2000) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    @Test func singleSourceFourAttemptsSuccessSendsOneNotification() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { arguments in
            if arguments.first == "summarize" {
                let attempt = box.calls.filter { $0.first == "summarize" }.count
                return LaunchResult(code: attempt < 4 ? 2 : 0, output: attempt < 4 ? "Error: transient\n" : nil)
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline([.summarize])
        try await waitUntil { box.calls.count == 4 && !model.isRunning && sender.messages.count == 1 }
        #expect(box.calls.count == 4)
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "总结来源成功")
        #expect(sender.messages[0].destination == .activity)
        #expect(sender.messages[0].body.contains(SiftDate.today))
    }

    @Test func singleSourceFourAttemptsFailureSendsOneSanitizedNotification() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { _ in
            LaunchResult(
                code: 2,
                output: "Error: /Users/alice/secret-note.md sk-live-123456 failed\n"
            )
        }
        model.runPipeline([.summarize])
        try await waitUntil { box.calls.count == 4 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(box.calls.count == 4)
        #expect(sender.messages.count == 1)
        let message = sender.messages[0]
        #expect(message.title == "总结来源失败")
        #expect(message.destination == .activity)
        #expect(!message.body.contains("/Users/alice"))
        #expect(!message.body.contains("secret-note.md"))
        #expect(!message.body.contains("sk-live-123456"))
        #expect(message.body.contains("本地文件"))
    }

    @Test func multiSourceEmptyAndSuccessWithDigestCompileSendsOne() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel(sources: ["claude", "codex"])
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { arguments in
            if arguments.first == "summarize", let index = arguments.firstIndex(of: "--source") {
                return LaunchResult(code: arguments[index + 1] == "claude" ? 3 : 0, output: nil)
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline(PipelineStep.allCases)
        try await waitUntil { box.calls.count == 4 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(box.calls.map(\.first) == ["summarize", "summarize", "digest", "compile"])
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "运行全部成功")
        #expect(sender.messages[0].body.contains("1 个来源为空已跳过"))
    }

    @Test func allEmptySourcesSkipDownstreamSendsDescriptiveNotification() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel(sources: ["claude", "codex"])
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { _ in LaunchResult(code: PipelineExit.emptySource, output: nil) }
        model.runPipeline(PipelineStep.allCases)
        try await waitUntil { box.calls.count == 2 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(box.calls.count == 2)
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "运行全部已跳过")
        #expect(sender.messages[0].body.contains("所有来源均为空"))
        #expect(sender.messages[0].destination == .activity)
    }

    @Test func partialSourceFailureCompletesFlowWithPartialFailure() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel(sources: ["claude", "codex"])
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { arguments in
            if arguments.first == "summarize", let index = arguments.firstIndex(of: "--source") {
                if arguments[index + 1] == "claude" {
                    return LaunchResult(code: 2, output: "Error: claude failed\n")
                }
                return LaunchResult(code: 0, output: nil)
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline(PipelineStep.allCases)
        try await waitUntil { box.calls.count == 7 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(box.calls.count == 7)
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "运行全部部分失败")
        #expect(sender.messages[0].body.contains("部分来源失败"))
        #expect(sender.messages[0].body.contains("Claude Code"))
    }

    @Test func summaryConflictSendsConflictNotificationOnce() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { _ in LaunchResult(code: PipelineExit.summaryConflict, output: "笔记被修改\n") }
        model.runPipeline([.summarize])
        try await waitUntil { box.calls.count == 1 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "总结来源冲突")
        #expect(sender.messages[0].body.contains("冲突"))
    }

    @Test func digestConflictTextMapsToConflictNotification() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { arguments in
            if arguments.first == "digest" {
                return LaunchResult(code: 2, output: "Error: 生成期间笔记被修改，已暂停写入\n")
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline([.summarize, .digest])
        try await waitUntil { box.calls.count == 2 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "运行全部冲突")
        #expect(sender.messages[0].body.contains("冲突"))
    }

    @Test func operationBusyAndCancelSendNothing() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { _ in LaunchResult(code: PipelineExit.operationBusy, output: "busy\n") }
        model.runPipeline([.summarize])
        try await waitUntil { !model.isRunning && box.calls.count == 1 }
        try await Task.sleep(nanoseconds: 80_000_000)
        #expect(sender.messages.isEmpty)

        // 取消路径同样不发通知。
        box.calls.removeAll()
        box.pendingExit = { _ in }
        box.handler = { _ in LaunchResult(code: 130, output: nil) }
        model.runPipeline([.summarize])
        try await waitUntil { box.pendingExit != nil && model.isRunning }
        model.cancel()
        let exit = try #require(box.pendingExit)
        exit(130)
        try await waitUntil { !model.isRunning }
        try await Task.sleep(nanoseconds: 80_000_000)
        #expect(sender.messages.isEmpty)
    }

    @Test func digestDirectFailureSanitizesOutputAndKeepsSingleNotification() async throws {
        let (model, sender, _, box, defaults, suite, home) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
        box.handler = { _ in
            LaunchResult(code: 2, output: "Error: token=abc123 /Users/alice/a.md failed\n")
        }
        model.digestToday()
        try await waitUntil { box.calls.count == 1 && !model.isRunning && sender.messages.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "合并汇总失败")
        #expect(!sender.messages[0].body.contains("/Users/alice"))
        #expect(!sender.messages[0].body.contains("abc123"))
        #expect(sender.messages[0].body.contains("本地文件"))
    }

    @Test func startupDoesNotRequestAuthorizationAndToggleDoes() throws {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .notDetermined, grant: false)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let model = AppModel(defaults: defaults, notificationCoordinator: coordinator)
        model.refreshNotificationAuthorization()
        #expect(authorizer.requestCount == 0)
        #expect(model.notificationsEnabled)

        model.setNotificationsEnabled(true)
        #expect(authorizer.requestCount == 1)
        #expect(model.notificationAuthorizationStatus == .denied)
        #expect(model.notificationsEnabled)
        model.setNotificationsEnabled(false)
        #expect(authorizer.requestCount == 1)
        #expect(!model.notificationsEnabled)
        #expect(defaults.object(forKey: "notificationsEnabled") as? Bool == false)
    }
}
