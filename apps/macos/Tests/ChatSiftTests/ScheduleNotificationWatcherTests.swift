import Foundation
import Testing
@testable import ChatSift

private final class ScheduleStateBox: @unchecked Sendable {
    private let lock = NSLock()
    private var state: ScheduleState

    init(_ state: ScheduleState) { self.state = state }

    func get() -> ScheduleState {
        lock.lock()
        defer { lock.unlock() }
        return state
    }

    func set(_ state: ScheduleState) {
        lock.lock()
        self.state = state
        lock.unlock()
    }
}

@Suite("定时通知监听与后台唤醒")
@MainActor
struct ScheduleNotificationWatcherTests {
    private func makeLastRun(
        finished: String,
        trigger: String = "scheduled",
        exitCode: Int = 0,
        errors: [String] = []
    ) -> ScheduleLastRun {
        ScheduleLastRun(
            version: 1,
            started_at: "2026-12-23T23:30:00+08:00",
            finished_at: finished,
            date: "2026-12-23",
            target: "2026-12-23",
            trigger: trigger,
            trigger_label: nil,
            exit_code: exitCode,
            sources: ["claude": exitCode == 0 ? "ok" : "failed"],
            digest_status: nil,
            compile_status: nil,
            errors: errors,
            conflicts: []
        )
    }

    private func record(
        state: String,
        autoAttempts: Int = 1,
        slotAt: String? = nil
    ) -> ScheduleRecord {
        ScheduleRecord(
            target: "2026-12-23",
            slot_at: slotAt ?? ISO8601DateFormatter().string(from: Date()),
            state: state,
            status: nil,
            status_label: nil,
            attempts: 1,
            auto_attempts: autoAttempts,
            started_at: nil,
            finished_at: nil,
            delay_seconds: nil,
            last_error: nil,
            retryable: true,
            history: nil,
            updated_at: nil
        )
    }

    private func writeLastRun(_ lastRun: ScheduleLastRun, to url: URL) throws {
        let data = try JSONEncoder().encode(lastRun)
        try data.write(to: url, options: .atomic)
    }

    private func makeModel(
        authorizerStatus: NotificationAuthorizationStatus = .authorized
    ) throws -> (
        AppModel,
        RecordingNotificationSender,
        FakeNotificationAuthorizer,
        UserDefaults,
        String,
        URL,
        URL
    ) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftWatcherHome-\(UUID().uuidString)", isDirectory: true)
        let config = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftWatcherConfig-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: config, withIntermediateDirectories: true)
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: authorizerStatus)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let model = AppModel(defaults: defaults, notificationCoordinator: coordinator)
        model.homeOverride = home.path
        return (model, sender, authorizer, defaults, suite, home, config)
    }

    private func waitUntil(_ condition: @escaping () -> Bool, attempts: Int = 400) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    @Test func startupWatermarkThenNewSummaryOnceAndCorruptFallback() async throws {
        let (model, sender, _, defaults, suite, home, config) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
            try? FileManager.default.removeItem(at: config)
        }
        let lastRunURL = config.appendingPathComponent("schedule-last-run.json")
        let old = makeLastRun(finished: "2026-12-23T23:35:00+08:00")
        try writeLastRun(old, to: lastRunURL)
        var state = ScheduleState()
        state.lastRunPath = lastRunURL.path
        state.lastRun = old
        let box = ScheduleStateBox(state)
        model.scheduleStatusProvider = { _, _ in box.get() }
        model.startNotificationServices()
        try await waitUntil { model.hasStartedScheduleWatcher }
        try await Task.sleep(nanoseconds: 80_000_000)
        #expect(sender.messages.isEmpty)

        // 同一摘要再次检查不触发。
        model.checkScheduleFileChange()
        try await Task.sleep(nanoseconds: 100_000_000)
        #expect(sender.messages.isEmpty)

        let fresh = makeLastRun(finished: "2026-12-23T23:40:00+08:00")
        try writeLastRun(fresh, to: lastRunURL)
        state.lastRun = fresh
        box.set(state)
        model.checkScheduleFileChange()
        try await waitUntil { sender.messages.count == 1 }
        #expect(sender.messages[0].title == "定时任务成功")
        #expect(sender.messages[0].destination == .schedule)
        #expect(sender.messages[0].body.contains("2026-12-23"))

        model.checkScheduleFileChange()
        try await Task.sleep(nanoseconds: 100_000_000)
        #expect(sender.messages.count == 1)

        // 损坏摘要走安全兜底文案，不崩溃。
        try Data("{not-json".utf8).write(to: lastRunURL, options: .atomic)
        model.checkScheduleFileChange()
        try await waitUntil { sender.messages.count == 2 }
        #expect(sender.messages[1].title == "定时任务已结束")
        #expect(sender.messages[1].destination == .schedule)

        // 文件消失不补造通知。
        try FileManager.default.removeItem(at: lastRunURL)
        model.checkScheduleFileChange()
        try await Task.sleep(nanoseconds: 100_000_000)
        #expect(sender.messages.count == 2)
    }

    @Test func retryPendingSuppressedThenFinalOnceAndURLDeduped() async throws {
        let (model, sender, _, defaults, suite, home, config) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
            try? FileManager.default.removeItem(at: config)
        }
        let lastRunURL = config.appendingPathComponent("schedule-last-run.json")
        let old = makeLastRun(finished: "2026-12-23T23:20:00+08:00")
        try writeLastRun(old, to: lastRunURL)
        var state = ScheduleState()
        state.lastRunPath = lastRunURL.path
        state.lastRun = old
        let box = ScheduleStateBox(state)
        model.scheduleStatusProvider = { _, _ in box.get() }
        model.startNotificationServices()
        try await waitUntil { model.hasStartedScheduleWatcher }
        try await Task.sleep(nanoseconds: 80_000_000)

        let failed = makeLastRun(
            finished: "2026-12-23T23:35:00+08:00",
            trigger: "scheduled",
            exitCode: 1,
            errors: ["Error: temporary"]
        )
        try writeLastRun(failed, to: lastRunURL)
        state.lastRun = failed
        state.records = [record(state: "failed", autoAttempts: 1)]
        box.set(state)
        model.checkScheduleFileChange()
        let failedFingerprint = try #require(ScheduleFingerprint.make(failed))
        try await waitUntil { model.notifications.deduper.isProcessed(failedFingerprint) }
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(sender.messages.isEmpty)

        let final = makeLastRun(finished: "2026-12-23T23:50:00+08:00", trigger: "retry", exitCode: 0)
        try writeLastRun(final, to: lastRunURL)
        state.lastRun = final
        state.records = [record(state: "ok", autoAttempts: 2)]
        box.set(state)
        model.checkScheduleFileChange()
        try await waitUntil { sender.messages.count == 1 }
        #expect(sender.messages[0].title == "定时任务成功")
        #expect(sender.messages[0].body.contains("自动重试"))

        // URL 唤醒与 watcher 同指纹只留存一条。
        let url = try #require(URL(string: "chatsift://schedule/result"))
        model.handleNotificationURL(url)
        try await Task.sleep(nanoseconds: 300_000_000)
        #expect(sender.messages.count == 1)

        // 手动重跑失败是新的独立执行。
        let manual = makeLastRun(
            finished: "2026-12-23T23:55:00+08:00",
            trigger: "manual",
            exitCode: 1,
            errors: ["Error: manual failed"]
        )
        try writeLastRun(manual, to: lastRunURL)
        state.lastRun = manual
        state.records = [record(state: "ok", autoAttempts: 2)]
        box.set(state)
        model.checkScheduleFileChange()
        try await waitUntil { sender.messages.count == 2 }
        #expect(sender.messages[1].title == "定时任务失败")
    }

    @Test func appTriggeredScheduleCommandsNotifyAndConfigCommandsStaySilent() async throws {
        let (model, sender, authorizer, defaults, suite, home, config) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
            try? FileManager.default.removeItem(at: config)
        }
        let lastRunURL = config.appendingPathComponent("schedule-last-run.json")
        let old = makeLastRun(finished: "2026-12-23T23:20:00+08:00")
        try writeLastRun(old, to: lastRunURL)
        var state = ScheduleState()
        state.lastRunPath = lastRunURL.path
        state.lastRun = old
        let box = ScheduleStateBox(state)
        model.scheduleStatusProvider = { _, _ in box.get() }
        model.refreshSchedule()
        try await waitUntil { model.scheduleState.lastRun == old }

        var scheduled: [ScheduleLastRun] = [
            makeLastRun(finished: "2026-12-23T23:35:00+08:00", trigger: "now", exitCode: 0),
            makeLastRun(finished: "2026-12-23T23:45:00+08:00", trigger: "now", exitCode: 1, errors: ["Error: second"]),
        ]
        var calls: [[String]] = []
        model.runProcessLauncher = { _, arguments, _, _, onExit in
            calls.append(arguments)
            if arguments.first == "schedule", arguments.dropFirst().first == "run" {
                if let next = scheduled.first {
                    scheduled.removeFirst()
                    try? self.writeLastRun(next, to: lastRunURL)
                    var updated = box.get()
                    updated.lastRun = next
                    box.set(updated)
                }
            }
            DispatchQueue.main.async { onExit(0) }
        }

        model.runScheduleNow()
        try await waitUntil { calls.count == 1 && !model.isRunning && sender.messages.count == 1 }
        #expect(calls[0] == ["schedule", "run", "--now"])
        #expect(sender.messages[0].title == "定时任务成功")
        #expect(sender.messages[0].destination == .schedule)

        model.runScheduleNow()
        try await waitUntil { calls.count == 2 && !model.isRunning && sender.messages.count == 2 }
        #expect(sender.messages[1].title == "定时任务失败")
        #expect(authorizer.requestCount == 0)

        model.run("停用定时任务", arguments: ["schedule", "disable"])
        try await waitUntil { calls.count == 3 && !model.isRunning }
        try await Task.sleep(nanoseconds: 150_000_000)
        #expect(sender.messages.count == 2)
    }

    @Test func appTriggeredFallbackUsesExitCodeWhenLastRunMissing() async throws {
        let (model, sender, _, defaults, suite, home, config) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
            try? FileManager.default.removeItem(at: config)
        }
        let missingURL = config.appendingPathComponent("schedule-last-run.json")
        var state = ScheduleState()
        state.lastRunPath = missingURL.path
        let box = ScheduleStateBox(state)
        model.scheduleStatusProvider = { _, _ in box.get() }
        var calls = 0
        model.runProcessLauncher = { _, _, _, _, onExit in
            calls += 1
            DispatchQueue.main.async { onExit(1) }
        }
        model.runScheduleNow()
        try await waitUntil { calls == 1 && !model.isRunning && sender.messages.count == 1 }
        #expect(sender.messages[0].title == "定时任务失败")
        #expect(sender.messages[0].body.contains("退出码 1"))
    }

    @Test func backgroundLaunchSendsWhenAuthorizedAndExitsWithoutAuthRequest() async throws {
        let (model, sender, authorizer, defaults, suite, home, config) = try makeModel()
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
            try? FileManager.default.removeItem(at: config)
        }
        let lastRunURL = config.appendingPathComponent("schedule-last-run.json")
        let fresh = makeLastRun(finished: "2026-12-23T23:40:00+08:00", trigger: "scheduled", exitCode: 0)
        try writeLastRun(fresh, to: lastRunURL)
        var state = ScheduleState()
        state.lastRunPath = lastRunURL.path
        state.lastRun = fresh
        let box = ScheduleStateBox(state)
        model.scheduleStatusProvider = { _, _ in box.get() }
        var exits = 0
        model.backgroundExitHandler = { exits += 1 }
        let url = try #require(URL(string: "chatsift://schedule/result"))
        model.handleBackgroundNotificationURL(url)
        try await waitUntil { exits == 1 }
        #expect(sender.messages.count == 1)
        #expect(sender.messages[0].title == "定时任务成功")
        #expect(authorizer.requestCount == 0)
        #expect(authorizer.statusQueries > 0)
        // 未初始化主窗口监听水位；同一摘要再次后台唤醒不再发。
        model.handleBackgroundNotificationURL(url)
        try await waitUntil { exits == 2 }
        #expect(sender.messages.count == 1)
    }

    @Test func backgroundLaunchDeniedOrDisabledExitsImmediatelyWithoutNotification() async throws {
        let (deniedModel, deniedSender, deniedAuthorizer, defaults1, suite1, home1, config1) =
            try makeModel(authorizerStatus: .denied)
        defer {
            defaults1.removePersistentDomain(forName: suite1)
            try? FileManager.default.removeItem(at: home1)
            try? FileManager.default.removeItem(at: config1)
        }
        let deniedURL = config1.appendingPathComponent("schedule-last-run.json")
        let fresh = makeLastRun(finished: "2026-12-23T23:40:00+08:00")
        try writeLastRun(fresh, to: deniedURL)
        var deniedState = ScheduleState()
        deniedState.lastRunPath = deniedURL.path
        deniedState.lastRun = fresh
        let deniedBox = ScheduleStateBox(deniedState)
        deniedModel.scheduleStatusProvider = { _, _ in deniedBox.get() }
        var deniedExits = 0
        deniedModel.backgroundExitHandler = { deniedExits += 1 }
        let url = try #require(URL(string: "chatsift://schedule/result"))
        deniedModel.handleBackgroundNotificationURL(url)
        try await waitUntil { deniedExits == 1 }
        #expect(deniedSender.messages.isEmpty)
        #expect(deniedAuthorizer.requestCount == 0)

        let (disabledModel, disabledSender, _, defaults2, suite2, home2, config2) = try makeModel()
        defer {
            defaults2.removePersistentDomain(forName: suite2)
            try? FileManager.default.removeItem(at: home2)
            try? FileManager.default.removeItem(at: config2)
        }
        let disabledURL = config2.appendingPathComponent("schedule-last-run.json")
        try writeLastRun(fresh, to: disabledURL)
        var disabledState = ScheduleState()
        disabledState.lastRunPath = disabledURL.path
        let disabledBox = ScheduleStateBox(disabledState)
        disabledModel.scheduleStatusProvider = { _, _ in disabledBox.get() }
        disabledModel.setNotificationsEnabled(false)
        var disabledExits = 0
        disabledModel.backgroundExitHandler = { disabledExits += 1 }
        disabledModel.handleBackgroundNotificationURL(url)
        try await waitUntil { disabledExits == 1 }
        #expect(disabledSender.messages.isEmpty)

        // 非法 URL 安全降级，不退出也不崩溃。
        let invalid = try #require(URL(string: "chatsift://wrong/result"))
        disabledModel.handleBackgroundNotificationURL(invalid)
        try await Task.sleep(nanoseconds: 80_000_000)
        #expect(disabledExits == 1)
    }
}
