import Foundation
import Testing
@testable import ChatSift

final class RecordingNotificationSender: NotificationSending {
    var messages: [NotificationMessage] = []
    var failCompletions = false

    func send(_ message: NotificationMessage, completion: @escaping () -> Void) {
        messages.append(message)
        if !failCompletions { completion() }
    }
}

final class FakeNotificationAuthorizer: NotificationAuthorizationProviding {
    var status: NotificationAuthorizationStatus
    var grant: Bool
    var statusQueries = 0
    var requestCount = 0

    init(status: NotificationAuthorizationStatus = .notDetermined, grant: Bool = true) {
        self.status = status
        self.grant = grant
    }

    func authorizationStatus(completion: @escaping (NotificationAuthorizationStatus) -> Void) {
        statusQueries += 1
        completion(status)
    }

    func requestAuthorization(completion: @escaping (Bool) -> Void) {
        requestCount += 1
        status = grant ? .authorized : .denied
        completion(grant)
    }
}

private func makeDefaults() throws -> (UserDefaults, String) {
    let suite = "ChatSiftTests.\(UUID())"
    let defaults = try #require(UserDefaults(suiteName: suite))
    defaults.removePersistentDomain(forName: suite)
    return (defaults, suite)
}

private func makeLastRun(
    finished: String = "2026-12-23T23:35:00+08:00",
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

@Suite("通知协调器")
@MainActor
struct NotificationCoordinatorTests {
    @Test func authorizationRequestedOnlyByForegroundPreparation() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .notDetermined, grant: true)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        #expect(authorizer.requestCount == 0)
        #expect(authorizer.statusQueries == 0)

        coordinator.setEnabled(false)
        coordinator.setEnabled(true)
        #expect(authorizer.requestCount == 0)

        coordinator.prepareForegroundAuthorizationIfNeeded()
        #expect(authorizer.requestCount == 1)
        #expect(authorizer.status == .authorized)
        #expect(coordinator.authorizationStatus == .authorized)

        coordinator.prepareForegroundAuthorizationIfNeeded()
        #expect(authorizer.requestCount == 1)
    }

    @Test func deniedAuthorizationDoesNotRequestAgainAndNeverSends() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .denied, grant: false)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        coordinator.prepareForegroundAuthorizationIfNeeded()
        #expect(authorizer.requestCount == 0)
        coordinator.sendLongTask(TaskNotificationSummary(
            batchID: UUID(), title: "总结来源", day: "2026-12-23", status: .success
        ))
        #expect(sender.messages.isEmpty)
    }

    @Test func disabledSwitchStopsLongAndScheduleNotifications() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        coordinator.setEnabled(false)
        #expect(!defaults.bool(forKey: NotificationCoordinator.enabledDefaultsKey))
        coordinator.sendLongTask(TaskNotificationSummary(
            batchID: UUID(), title: "总结来源", day: "2026-12-23", status: .success
        ))
        coordinator.processScheduleResult(
            lastRun: makeLastRun(),
            rawData: nil,
            origin: .watcher
        )
        #expect(sender.messages.isEmpty)
        #expect(authorizer.requestCount == 0)
    }

    @Test func scheduleFingerprintDedupesAcrossWatcherURLAndRestart() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let lastRun = makeLastRun()
        coordinator.processScheduleResult(lastRun: lastRun, rawData: nil, origin: .watcher)
        coordinator.processScheduleResult(lastRun: lastRun, rawData: nil, origin: .urlSignal)
        coordinator.processScheduleResult(lastRun: lastRun, rawData: nil, origin: .appTrigger)
        #expect(sender.messages.count == 1)
        #expect(sender.messages.first?.destination == .schedule)

        // 进程重启：同一指纹重读不再发送。
        let reloadedSender = RecordingNotificationSender()
        let reloadedAuthorizer = FakeNotificationAuthorizer(status: .authorized)
        let restarted = NotificationCoordinator(
            sender: reloadedSender,
            authorizer: reloadedAuthorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        restarted.processScheduleResult(lastRun: lastRun, rawData: nil, origin: .urlSignal)
        #expect(reloadedSender.messages.isEmpty)

        // 不同 finished_at 视为新执行。
        restarted.processScheduleResult(
            lastRun: makeLastRun(finished: "2026-12-23T23:40:00+08:00"),
            rawData: nil,
            origin: .watcher
        )
        #expect(reloadedSender.messages.count == 1)
    }

    @Test func startupWatermarkDoesNotBackfillOldSummary() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let old = makeLastRun()
        coordinator.initializeScheduleWatermark(lastRun: old, rawData: nil)
        coordinator.processScheduleResult(lastRun: old, rawData: nil, origin: .watcher)
        #expect(sender.messages.isEmpty)
        coordinator.processScheduleResult(
            lastRun: makeLastRun(finished: "2026-12-23T23:36:00+08:00"),
            rawData: nil,
            origin: .watcher
        )
        #expect(sender.messages.count == 1)
    }

    @Test func retryPendingSuppressesFirstFailureThenNotifiesFinalResultOnce() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let failed = makeLastRun(exitCode: 1, errors: ["Error: /Users/alice/secret.md"])
        coordinator.processScheduleResult(
            lastRun: failed,
            rawData: nil,
            origin: .watcher,
            retryPendingCheck: { _ in true }
        )
        #expect(sender.messages.isEmpty)
        // 同一失败事件再次从 URL / 刷新到达也不重复；记录查询失败保守只发一次。
        coordinator.processScheduleResult(
            lastRun: failed,
            rawData: nil,
            origin: .urlSignal,
            retryPendingCheck: { _ in false }
        )
        #expect(sender.messages.isEmpty)

        let final = makeLastRun(
            finished: "2026-12-23T23:47:00+08:00",
            trigger: "retry",
            exitCode: 0
        )
        coordinator.processScheduleResult(lastRun: final, rawData: nil, origin: .watcher)
        #expect(sender.messages.count == 1)
        #expect(sender.messages.first?.title == "定时任务成功")
        #expect(sender.messages.first?.body.contains("自动重试") == true)
    }

    @Test func appTriggeredScheduleCommandNotifiesEachRunOnce() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        coordinator.processScheduleResult(
            lastRun: nil,
            rawData: Data("broken".utf8),
            exitCode: 0,
            origin: .appTrigger,
            fallbackFingerprint: "manual-run-1"
        )
        #expect(sender.messages.count == 1)
        #expect(sender.messages.first?.title == "定时任务成功")
        coordinator.processScheduleResult(
            lastRun: nil,
            rawData: Data("broken".utf8),
            exitCode: 1,
            origin: .appTrigger,
            fallbackFingerprint: "manual-run-2"
        )
        #expect(sender.messages.count == 2)
        #expect(sender.messages.last?.title == "定时任务失败")
        // 同一手动运行重复投递只发一次。
        coordinator.processScheduleResult(
            lastRun: nil,
            rawData: Data("broken".utf8),
            exitCode: 1,
            origin: .appTrigger,
            fallbackFingerprint: "manual-run-2"
        )
        #expect(sender.messages.count == 2)
    }

    @Test func corruptRawDataFallbackAndWriteFailureStillDedupesInMemory() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        final class FailingStore: FingerprintPersisting {
            var saves = 0
            func load() -> String? { nil }
            func save(_ fingerprint: String) throws {
                saves += 1
                throw NSError(domain: "test", code: 1)
            }
        }
        let store = FailingStore()
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil,
            deduper: ScheduleFingerprintDeduper(store: store)
        )
        let raw = Data("{not-json".utf8)
        coordinator.processScheduleResult(lastRun: nil, rawData: raw, exitCode: nil, origin: .watcher)
        coordinator.processScheduleResult(lastRun: nil, rawData: raw, exitCode: nil, origin: .urlSignal)
        #expect(sender.messages.count == 1)
        #expect(sender.messages.first?.title == "定时任务已结束")
        #expect(store.saves == 1)
    }

    @Test func preferenceMirrorWritesSharedFileAndSurvivesFailure() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftCoordinator-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let preferenceURL = root.appendingPathComponent("notifications.json")
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: preferenceURL
        )
        coordinator.setEnabled(false)
        let data = try Data(contentsOf: preferenceURL)
        let json = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        #expect(json["enabled"] as? Bool == false)
        #expect(((try FileManager.default.attributesOfItem(atPath: preferenceURL.path)[.posixPermissions] as? NSNumber)?.intValue ?? 0) & 0o777 == 0o600)

        let blocker = root.appendingPathComponent("blocker")
        try Data("x".utf8).write(to: blocker)
        let broken = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: blocker.appendingPathComponent("notifications.json")
        )
        broken.setEnabled(false)
        #expect(broken.isEnabled == false)
        #expect(defaults.object(forKey: NotificationCoordinator.enabledDefaultsKey) as? Bool == false)
    }

    @Test func failedSendCompletesSilentlyWithoutCrash() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        let sender = RecordingNotificationSender()
        sender.failCompletions = true
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        coordinator.sendLongTask(TaskNotificationSummary(
            batchID: UUID(), title: "总结来源", day: "2026-12-23", status: .success
        ))
        #expect(sender.messages.count == 1)
        #expect(authorizer.requestCount == 0)
    }

    // MARK: 点击路由

    @Test func destinationRoutesScheduleActivityPendingAndDismiss() throws {
        let (defaults, suite) = try makeDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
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
        let previousBackground = AppDelegate.isBackgroundNotificationLaunch
        AppDelegate.isBackgroundNotificationLaunch = false
        NotificationRouting.resetForTesting()
        defer {
            NotificationRouting.resetForTesting()
            AppDelegate.isBackgroundNotificationLaunch = previousBackground
            WindowReopener.mainWindow = nil
            WindowReopener.openMain = nil
        }
        WindowReopener.mainWindow = nil
        WindowReopener.openMain = {}

        // 模型未就绪：先待路由，绑定后执行一次。
        NotificationRouting.handleClick(destination: .schedule)
        NotificationRouting.bind(model)
        #expect(model.section == .schedule)

        model.section = .dashboard
        NotificationRouting.handleClick(destination: .activity)
        #expect(model.section == .activity)

        model.section = .doctor
        NotificationRouting.handleDismiss()
        #expect(model.section == .doctor)

        #expect(NotificationDestination(userInfo: ["destination": "bogus"]) == nil)
        #expect(NotificationDestination(userInfo: [:]) == nil)
        NotificationRouting.handleClick(destination: nil)
        #expect(model.section == .doctor)

        let valid = NotificationDestination(userInfo: ["destination": "schedule"])
        #expect(valid == .schedule)
    }
}
