import Foundation
import Testing
@testable import ChatSift

@Suite("通知核心与文案")
@MainActor
struct NotificationCoreTests {
    private func sampleLastRun(
        started: String? = "2026-12-23T23:30:00+08:00",
        finished: String? = "2026-12-23T23:35:00+08:00",
        date: String? = "2026-12-23",
        target: String? = "2026-12-23",
        trigger: String? = "scheduled",
        triggerLabel: String? = "到点执行",
        exitCode: Int? = 0,
        sources: [String: String]? = ["claude": "ok"],
        digestStatus: String? = "ok",
        compileStatus: String? = "ok",
        errors: [String]? = [],
        conflicts: [String]? = []
    ) -> ScheduleLastRun {
        ScheduleLastRun(
            version: 1,
            started_at: started,
            finished_at: finished,
            date: date,
            target: target,
            trigger: trigger,
            trigger_label: triggerLabel,
            exit_code: exitCode,
            sources: sources,
            digest_status: digestStatus,
            compile_status: compileStatus,
            errors: errors,
            conflicts: conflicts
        )
    }

    // MARK: 脱敏

    @Test func sanitizerStripsPathsSecretsAndControls() {
        let raw = """
        Error: 写笔记失败 /Users/alice/Secret Notes/日记.md
        file:///Users/alice/notes/secret.md
        sk-proj-abc123456 Bearer eyJhbGciOi.payload
        https://user:pass@example.com/path?api_key=sec123&token=tok456
        api_key=plainkey token=plaintoken
        \u{0007} emoji 😀 保留
        """
        let output = NotificationSanitizer.sanitize(raw, maxLength: 500)
        #expect(!output.isEmpty)
        #expect(!output.contains("/Users/alice"))
        #expect(!output.contains("Secret Notes"))
        #expect(!output.contains("日记.md"))
        #expect(!output.contains("secret.md"))
        #expect(!output.contains("Notes/"))
        #expect(!output.contains("sk-proj"))
        #expect(!output.contains("eyJhbGciOi"))
        #expect(!output.contains("payload"))
        #expect(!output.contains("sec123"))
        #expect(!output.contains("tok456"))
        #expect(!output.contains("plainkey"))
        #expect(!output.contains("plaintoken"))
        #expect(!output.contains("user:pass"))
        #expect(output.contains("本地文件"))
        #expect(output.contains("已隐藏"))
        #expect(output.contains("😀"))
        #expect(!output.contains("\n"))
        #expect(!output.unicodeScalars.contains { $0.value < 0x20 || (0x7F...0x9F).contains($0.value) })
    }

    @Test func sanitizerTruncatesLongTextAndHandlesEmpty() {
        let long = String(repeating: "错", count: 300)
        let output = NotificationSanitizer.sanitize(long, maxLength: 120)
        #expect(output.count == 121)
        #expect(output.hasSuffix("…"))
        #expect(NotificationSanitizer.sanitize("   \n\t ") == "")
        #expect(NotificationSanitizer.sanitize(nil) == "")
    }

    // MARK: 长任务文案

    @Test func longTaskSuccessAndPartialFailure() throws {
        let success = try #require(NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(),
            title: "运行全部",
            day: "2026-12-23",
            status: .success,
            emptySources: ["Codex"]
        )))
        #expect(success.title == "运行全部成功")
        #expect(success.destination == .activity)
        #expect(success.body.contains("2026-12-23"))
        #expect(success.body.contains("1 个来源为空已跳过"))
        #expect(success.body.contains("点击查看活动页"))

        let partial = try #require(NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(),
            title: "运行全部",
            day: "2026-12-23",
            status: .partialFailure,
            failedSources: ["Claude Code"],
            emptySources: ["Gemini CLI"]
        )))
        #expect(partial.title == "运行全部部分失败")
        #expect(partial.body.contains("部分来源失败"))
        #expect(partial.body.contains("Claude Code"))
    }

    @Test func longTaskEmptyConflictCancelledBusyAndFallback() throws {
        let empty = NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(), title: "总结来源", day: "2026-12-23", status: .allEmpty
        ))
        #expect(empty?.title == "总结来源已跳过")
        #expect(empty?.body.contains("所有来源均为空") == true)

        let conflict = NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(),
            title: "运行全部",
            day: "2026-12-23",
            status: .conflict,
            errorLine: "生成期间笔记被修改",
            conflictCount: 2
        ))
        #expect(conflict?.title == "运行全部冲突")
        #expect(conflict?.body.contains("冲突 2 个") == true)

        let cancelled = NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(), title: "总结来源", day: nil, status: .cancelled
        ))
        let busy = NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(), title: "总结来源", day: nil, status: .busy
        ))
        #expect(cancelled == nil)
        #expect(busy == nil)

        let fallback = try #require(NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(),
            title: "合并汇总",
            day: nil,
            status: .failure,
            exitCode: nil,
            errorLine: "   \n\t "
        )))
        #expect(fallback.title == "合并汇总失败")
        #expect(fallback.body.contains(NotificationSanitizer.genericFailureBody))
    }

    @Test func longTaskFailureSanitizesPathAndSecret() throws {
        let message = try #require(NotificationMessageBuilder.longTask(TaskNotificationSummary(
            batchID: UUID(),
            title: "合并汇总",
            day: "2026-12-23",
            status: .failure,
            exitCode: 2,
            errorLine: "Error: /Users/alice/secret-note.md token=abc123 failed"
        )))
        let body = message.body
        #expect(!body.contains("/Users/alice"))
        #expect(!body.contains("abc123"))
        #expect(!body.contains("secret-note.md"))
        #expect(body.contains("本地文件"))
        #expect(body.contains("点击查看活动页"))
        #expect(body.count <= 141)
    }

    // MARK: 定时任务文案

    @Test func scheduleSuccessFailureConflictAndFallback() {
        let success = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: sampleLastRun(),
            exitCode: 0,
            fingerprint: "fp1"
        ))
        #expect(success?.title == "定时任务成功")
        #expect(success?.destination == .schedule)
        #expect(success?.body.contains("2026-12-23") == true)
        #expect(success?.body.contains("到点执行") == true)
        #expect(success?.body.contains("执行成功") == true)
        #expect(success?.body.contains("点击查看定时任务") == true)

        let failure = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: sampleLastRun(
                trigger: "catchup",
                triggerLabel: "自动补跑",
                exitCode: 1,
                errors: ["Error: /Users/alice/vault/secret.md api_key=sk-abc123"]
            ),
            fingerprint: "fp2"
        ))
        #expect(failure?.title == "定时任务失败")
        #expect(failure?.body.contains("自动补跑") == true)
        #expect(failure?.body.contains("本地文件") == true)
        #expect(failure?.body.contains("/Users/alice") != true)
        #expect(failure?.body.contains("abc123") != true)

        let conflict = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: sampleLastRun(
                exitCode: 4,
                errors: ["写盘冲突"],
                conflicts: ["每日笔记被修改", "索引被修改"]
            ),
            fingerprint: "fp3"
        ))
        #expect(conflict?.title == "定时任务冲突")
        #expect(conflict?.body.contains("冲突 2 个") == true)

        let fallbackSuccess = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: nil,
            exitCode: 0,
            fingerprint: "fp4",
            fallbackTriggerLabel: "立即运行",
            fallbackDate: "2026-12-23"
        ))
        #expect(fallbackSuccess?.title == "定时任务成功")
        #expect(fallbackSuccess?.body.contains("立即运行") == true)

        let fallbackFailure = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: nil,
            exitCode: 2,
            fingerprint: "fp5"
        ))
        #expect(fallbackFailure?.title == "定时任务失败")
        #expect(fallbackFailure?.body.contains("参数或用法有误") == true)

        let corrupt = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: nil,
            exitCode: nil,
            fingerprint: "fp6"
        ))
        #expect(corrupt?.title == "定时任务已结束")
        #expect(corrupt?.body.contains("点击查看定时任务") == true)
    }

    // MARK: 指纹 / 去重 / 重试策略

    @Test func fingerprintIsStableAndChangesWithFinishedAt() {
        let first = sampleLastRun(finished: "2026-12-23T23:35:00+08:00")
        let same = sampleLastRun(finished: "2026-12-23T23:35:00+08:00")
        let next = sampleLastRun(finished: "2026-12-23T23:36:00+08:00")
        #expect(ScheduleFingerprint.make(first) != nil)
        #expect(ScheduleFingerprint.make(first) == ScheduleFingerprint.make(same))
        #expect(ScheduleFingerprint.make(first) != ScheduleFingerprint.make(next))
        #expect(ScheduleFingerprint.make(ScheduleLastRun()) == nil)
        #expect(ScheduleFingerprint.make(rawData: Data("corrupt".utf8)).hasPrefix("raw-"))
    }

    @Test func deduperPersistsAndFallsBackToMemoryOnWriteFailure() {
        final class MemoryStore: FingerprintPersisting {
            var value: String?
            func load() -> String? { value }
            func save(_ fingerprint: String) throws { value = fingerprint }
        }
        final class FailingStore: FingerprintPersisting {
            var loadValue: String?
            var saves = 0
            func load() -> String? { loadValue }
            func save(_ fingerprint: String) throws {
                saves += 1
                throw NSError(domain: "test", code: 1)
            }
        }

        let store = MemoryStore()
        let deduper = ScheduleFingerprintDeduper(store: store)
        #expect(!deduper.isProcessed("a"))
        deduper.markProcessed("a")
        #expect(deduper.isProcessed("a"))
        #expect(store.value == "a")
        let restored = ScheduleFingerprintDeduper(store: store)
        #expect(restored.isProcessed("a"))

        let failing = FailingStore()
        let resilient = ScheduleFingerprintDeduper(store: failing)
        resilient.markProcessed("b")
        #expect(resilient.isProcessed("b"))
        #expect(failing.saves == 1)
        resilient.markProcessed("b")
        #expect(failing.saves == 1)
    }

    @Test func retryPolicySuppressesOnlyPendingAutoFailure() {
        let now = ISO8601DateFormatter().string(from: Date())
        func state(
            stateValue: String? = "failed",
            autoAttempts: Int = 1,
            slotAt: String? = nil
        ) -> ScheduleState {
            var value = ScheduleState()
            value.records = [ScheduleRecord(
                target: "2026-12-23",
                slot_at: slotAt ?? now,
                state: stateValue,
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
            )]
            return value
        }
        let failure = sampleLastRun(trigger: "scheduled", exitCode: 1)
        #expect(ScheduleRetryPolicy.isRetryPending(lastRun: failure, state: state()))
        #expect(ScheduleRetryPolicy.isRetryPending(lastRun: failure, state: state(autoAttempts: 2)) == false)
        #expect(ScheduleRetryPolicy.isRetryPending(lastRun: failure, state: state(stateValue: "ok")) == false)
        #expect(ScheduleRetryPolicy.isRetryPending(lastRun: failure, state: nil) == false)
        let oldSlot = ISO8601DateFormatter().string(from: Date().addingTimeInterval(-4 * 86400))
        #expect(ScheduleRetryPolicy.isRetryPending(lastRun: failure, state: state(slotAt: oldSlot)) == false)
        #expect(ScheduleRetryPolicy.isRetryPending(
            lastRun: sampleLastRun(trigger: "scheduled", exitCode: 0),
            state: state()
        ) == false)
        #expect(ScheduleRetryPolicy.isRetryPending(
            lastRun: sampleLastRun(trigger: "manual", exitCode: 1),
            state: state()
        ) == false)
        #expect(ScheduleRetryPolicy.isRetryPending(
            lastRun: sampleLastRun(trigger: "retry", exitCode: 1),
            state: state()
        ))
    }

    @Test func conflictClassifierAndFirstError() {
        #expect(TaskOutcomeClassifier.isConflict(exitCode: PipelineExit.summaryConflict, outputLines: []))
        #expect(TaskOutcomeClassifier.isConflict(exitCode: 2, outputLines: ["Error: 生成期间笔记被修改"]))
        #expect(TaskOutcomeClassifier.isConflict(exitCode: 2, outputLines: ["Error: network timeout"]) == false)
        #expect(TaskOutcomeClassifier.firstErrorLine(in: ["$ sift digest", "正常输出", "Error: boom"]) == "Error: boom")
        #expect(TaskOutcomeClassifier.firstErrorLine(in: ["normal"]) == nil)
    }

    @Test func sharedPreferenceFileAtomicAndPrivate() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftNotify-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let url = root.appendingPathComponent("notifications.json")
        #expect(NotificationPreferenceFile.write(enabled: true, to: url))
        let data = try Data(contentsOf: url)
        let object = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        #expect(object["version"] as? Int == 1)
        #expect(object["enabled"] as? Bool == true)
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        let permissions = (attributes[.posixPermissions] as? NSNumber)?.intValue ?? 0
        #expect(permissions & 0o777 == 0o600)

        #expect(NotificationPreferenceFile.write(enabled: false, to: url))
        let updated = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any]
        #expect(updated?["enabled"] as? Bool == false)
        let after = try FileManager.default.attributesOfItem(atPath: url.path)
        #expect(((after[.posixPermissions] as? NSNumber)?.intValue ?? 0) & 0o777 == 0o600)

        let blocker = root.appendingPathComponent("blocker")
        try Data("x".utf8).write(to: blocker)
        #expect(NotificationPreferenceFile.write(enabled: true, to: blocker.appendingPathComponent("notifications.json")) == false)
    }

    @Test func wakeURLValidation() throws {
        #expect(ScheduleWakeURL.matches(try #require(URL(string: "chatsift://schedule/result"))))
        #expect(ScheduleWakeURL.matches(try #require(URL(string: "ChatSift://schedule/result"))))
        #expect(ScheduleWakeURL.matches(try #require(URL(string: "chatsift://schedule/other"))) == false)
        #expect(ScheduleWakeURL.matches(try #require(URL(string: "chatsift://activity/result"))) == false)
    }
}
