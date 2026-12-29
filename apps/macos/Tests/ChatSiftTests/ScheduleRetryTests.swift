import Foundation
import Testing
@testable import ChatSift

@MainActor
struct ScheduleRetryTests {
    private struct FakeCLIResult {
        var code: Int32
        var output: String?
    }

    private final class LauncherBox {
        var calls = 0
        var argumentsList: [[String]] = []
        var handler: (([String]) -> FakeCLIResult)?
        var hold = false
        var pendingExit: ((Int32) -> Void)?
    }

    private final class CounterBox: @unchecked Sendable {
        private let lock = NSLock()
        private var value = 0

        func increment() {
            lock.lock()
            value += 1
            lock.unlock()
        }

        var count: Int {
            lock.lock()
            defer { lock.unlock() }
            return value
        }
    }

    private final class StateBox: @unchecked Sendable {
        private let lock = NSLock()
        private var value: ScheduleState

        init(_ value: ScheduleState) {
            self.value = value
        }

        func get() -> ScheduleState {
            lock.lock()
            defer { lock.unlock() }
            return value
        }

        func set(_ next: ScheduleState) {
            lock.lock()
            value = next
            lock.unlock()
        }
    }

    private struct Harness {
        var model: AppModel
        var defaults: UserDefaults
        var suite: String
        var home: URL
        var box: LauncherBox
        var authorizer: FakeNotificationAuthorizer
        var statusLoads: CounterBox
        var stateBox: StateBox
    }

    private func writeFakeCLI(version: String?, in directory: URL) throws -> URL {
        let url = directory.appendingPathComponent("sift-\(UUID().uuidString)")
        let body: String
        if let version {
            body = """
            #!/bin/sh
            if [ "$1" = "--version" ]; then
              echo "sift \(version)"
              exit 0
            fi
            exit 0
            """
        } else {
            body = "#!/bin/sh\nexit 1\n"
        }
        try body.write(to: url, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes(
            [.posixPermissions: 0o755],
            ofItemAtPath: url.path
        )
        return url
    }

    private func makeHarness(
        cliVersion: String? = "2.1.0",
        state: ScheduleState = ScheduleState(),
        authorizerStatus: NotificationAuthorizationStatus = .notDetermined
    ) async throws -> Harness {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftRetryTests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        let script = try writeFakeCLI(version: cliVersion, in: home)
        defaults.set(script.path, forKey: "siftBinaryPath")
        defaults.set(["claude"], forKey: "defaultSources")

        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: authorizerStatus, grant: true)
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
            box.calls += 1
            box.argumentsList.append(arguments)
            let result = box.handler?(arguments) ?? FakeCLIResult(code: 0, output: nil)
            if let output = result.output { onOutput(output) }
            if box.hold {
                box.pendingExit = onExit
            } else {
                DispatchQueue.main.async { onExit(result.code) }
            }
        }
        let statusLoads = CounterBox()
        let stateBox = StateBox(state)
        model.scheduleStatusProvider = { _, _ in
            statusLoads.increment()
            return stateBox.get()
        }
        // 等一次版本探测完成，避免旧版本用例读到 nil / 新版本用例读到未完成状态。
        if cliVersion != nil {
            for _ in 0..<1500 where model.cliVersion != cliVersion {
                try await Task.sleep(nanoseconds: 10_000_000)
            }
        }
        return Harness(
            model: model,
            defaults: defaults,
            suite: suite,
            home: home,
            box: box,
            authorizer: authorizer,
            statusLoads: statusLoads,
            stateBox: stateBox
        )
    }

    private func cleanup(_ harness: Harness) {
        harness.defaults.removePersistentDomain(forName: harness.suite)
        try? FileManager.default.removeItem(at: harness.home)
    }

    private func waitUntil(_ condition: @escaping () -> Bool, attempts: Int = 1200) async throws {
        for _ in 0..<attempts where !condition() {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        #expect(condition())
    }

    private func failedState(
        lastSources: [String: String]? = ["claude": "reused", "codex": "failed"]
    ) -> ScheduleState {
        var state = ScheduleState()
        state.configured = true
        state.enabled = true
        state.installed = true
        state.time = "23:30"
        state.target = ScheduleCLI.today
        state.sources = [.claude, .codex]
        var last = ScheduleLastRun()
        last.version = 1
        last.date = "2026-12-21"
        last.target = "today"
        last.trigger = "retry"
        last.exit_code = 1
        last.sources = lastSources
        last.errors = ["codex: 超时"]
        state.lastRun = last
        var record = ScheduleRecord(
            target: "2026-12-21",
            slot_at: nil,
            state: nil,
            status: "failed_retry_exhausted",
            status_label: "失败",
            attempts: 1,
            auto_attempts: 1,
            started_at: nil,
            finished_at: nil,
            delay_seconds: nil,
            last_error: "codex: 超时",
            retryable: true,
            history: nil,
            updated_at: nil
        )
        record.last_error = "codex: 超时"
        state.records = [record]
        return state
    }

    @Test func defaultRetryUsesNoFreshAndKeepsTitleNotificationAndRefresh() async throws {
        let state = failedState()
        let harness = try await makeHarness(state: state, authorizerStatus: .notDetermined)
        defer { cleanup(harness) }
        let model = harness.model
        let box = harness.box
        box.handler = { _ in FakeCLIResult(code: 0, output: "done\n") }

        model.runScheduleRetry("2026-12-19")
        #expect(box.calls == 1)
        #expect((box.argumentsList.first ?? []) == ["schedule", "retry", "2026-12-19"])
        #expect(!(box.argumentsList.first ?? []).contains("--fresh"))
        #expect(model.runningTask == "重跑定时任务 2026-12-19")
        #expect(model.isRunning)

        try await waitUntil { !model.isRunning && harness.statusLoads.count >= 1 }
        #expect(box.calls == 1)
        #expect(model.history.first?.title == "重跑定时任务 2026-12-19")
        #expect(model.history.first?.command == "schedule")
        #expect(harness.authorizer.requestCount == 1)
    }

    @Test func freshRetryRequestOnlyEntersConfirmationCancelsCleanlyAndConfirmsOnce() async throws {
        let state = failedState()
        let harness = try await makeHarness(state: state)
        defer { cleanup(harness) }
        let model = harness.model
        let box = harness.box
        model.refreshSchedule()
        try await waitUntil { model.scheduleState == state }
        box.handler = { _ in FakeCLIResult(code: 0, output: "fresh done\n") }

        model.requestScheduleFreshRetry("2026-12-21")
        let pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.target == "2026-12-21")
        #expect(pending.reusedSources == ["claude"])
        #expect(pending.expectedSources == ["claude", "codex"])
        #expect(pending.message.contains("预计重新调用 2 个来源：claude、codex。"))
        #expect(pending.message.contains("重新生成所有来源的总结"))
        #expect(pending.message.contains("重新调用 agent / 模型"))
        #expect(pending.message.contains("耗时与额度高于默认复用"))
        #expect(pending.message.contains("自动重试仍复用已成功来源"))
        #expect(pending.message.contains("上次复用来源：claude"))
        #expect(box.calls == 0)
        #expect(!model.isRunning)

        // 重复点击次要入口不会发起命令也不会叠加确认。
        model.requestScheduleFreshRetry("2026-12-21")
        #expect(model.scheduleFreshRetryConfirmation == pending)
        #expect(box.calls == 0)

        let stateBeforeCancel = model.scheduleState
        let logCountBeforeCancel = model.logs.count
        model.cancelScheduleFreshRetry()
        #expect(model.scheduleFreshRetryConfirmation == nil)
        #expect(box.calls == 0)
        #expect(model.scheduleState == stateBeforeCancel)
        #expect(model.logs.count == logCountBeforeCancel)

        // 再次进入确认态并确认：只发起一次含 --fresh 的命令。
        model.requestScheduleFreshRetry("2026-12-21")
        #expect(model.scheduleFreshRetryConfirmation != nil)
        let loadsBefore = harness.statusLoads.count
        model.confirmScheduleFreshRetry()
        #expect(model.scheduleFreshRetryConfirmation == nil)
        #expect(box.calls == 1)
        #expect((box.argumentsList.first ?? []) == ["schedule", "retry", "2026-12-21", "--fresh"])
        #expect(model.runningTask == "重跑定时任务 2026-12-21")

        // 重复确认 / 重复点击不会并发发起第二条命令。
        model.confirmScheduleFreshRetry()
        model.requestScheduleFreshRetry("2026-12-21")
        #expect(box.calls == 1)
        #expect(model.scheduleFreshRetryConfirmation == nil)

        try await waitUntil { !model.isRunning && harness.statusLoads.count > loadsBefore }
        #expect(box.calls == 1)
        #expect(model.history.first?.title == "重跑定时任务 2026-12-21")
        #expect(harness.authorizer.requestCount == 1)
    }

    @Test func freshRetryDisabledForMissingBinaryRunningAndKnownOldCLI() async throws {
        // 无 CLI：禁用且不进入确认态。
        let missing = try await makeHarness(state: failedState())
        defer { cleanup(missing) }
        missing.model.binaryResolver = { _ in nil }
        missing.model.reload(scanVault: false)
        #expect(missing.model.binaryURL == nil)
        #expect(!missing.model.canRequestScheduleFreshRetry)
        missing.model.requestScheduleFreshRetry("2026-12-21")
        #expect(missing.model.scheduleFreshRetryConfirmation == nil)
        #expect(missing.box.calls == 0)

        // 运行中：禁用；默认重跑可发起（不含 --fresh），运行期间强制重跑入口不可用。
        let running = try await makeHarness(state: failedState())
        defer { cleanup(running) }
        running.box.hold = true
        running.model.runScheduleRetry("2026-12-21")
        #expect(running.box.calls == 1)
        #expect(running.model.isRunning)
        #expect(!running.model.canRequestScheduleFreshRetry)
        running.model.requestScheduleFreshRetry("2026-12-21")
        #expect(running.model.scheduleFreshRetryConfirmation == nil)
        #expect(running.box.calls == 1)
        running.box.pendingExit?(0)

        // 已知旧 CLI（< 2.0.6）：强制入口禁用并提示更新，默认重跑仍可用且不含 --fresh。
        let old = try await makeHarness(cliVersion: "2.0.5", state: failedState())
        defer { cleanup(old) }
        old.model.refreshSchedule()
        try await waitUntil { old.model.scheduleState.lastRun != nil }
        #expect(old.model.cliVersion == "2.0.5")
        #expect(!old.model.scheduleFreshRetrySupported)
        #expect(!old.model.canRequestScheduleFreshRetry)
        #expect(ScheduleRetryUI.freshRetryHelp(cliVersion: old.model.cliVersion)
            == "当前 sift CLI 版本较旧，请更新后使用强制全新重跑")

        old.model.requestScheduleFreshRetry("2026-12-21")
        #expect(old.model.scheduleFreshRetryConfirmation == nil)
        #expect(old.box.calls == 0)
        #expect(old.model.logs.contains { $0.text.contains("当前 sift CLI 版本较旧，请更新后使用强制全新重跑") })

        old.model.runScheduleRetry("2026-12-21", fresh: true)
        #expect(old.box.calls == 0)
        #expect(old.model.logs.filter { $0.text.contains("当前 sift CLI 版本较旧") }.count >= 2)

        let oldLoadsBefore = old.statusLoads.count
        old.model.runScheduleRetry("2026-12-21")
        #expect(old.box.calls == 1)
        #expect((old.box.argumentsList.first ?? []) == ["schedule", "retry", "2026-12-21"])
        #expect(!(old.box.argumentsList.first ?? []).contains("--fresh"))
        try await waitUntil { !old.model.isRunning && old.statusLoads.count > oldLoadsBefore }
    }

    @Test func unknownVersionAllowsFreshAttemptAndDetectsOldCLIArgparseRejection() async throws {
        let state = failedState()
        let harness = try await makeHarness(cliVersion: nil, state: state)
        defer { cleanup(harness) }
        let model = harness.model
        let box = harness.box
        model.refreshSchedule()
        try await waitUntil { model.scheduleState == state }
        #expect(model.cliVersion == nil)
        #expect(model.canRequestScheduleFreshRetry)

        box.handler = { _ in
            FakeCLIResult(
                code: 2,
                output: "usage: sift schedule retry ...\nsift: error: unrecognized arguments: --fresh\n"
            )
        }
        let stateBefore = model.scheduleState
        let loadsBefore = harness.statusLoads.count
        model.requestScheduleFreshRetry("2026-12-21")
        let pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.reusedSources == ["claude"])
        model.confirmScheduleFreshRetry()
        #expect(box.calls == 1)
        #expect((box.argumentsList.first ?? []) == ["schedule", "retry", "2026-12-21", "--fresh"])

        try await waitUntil { !model.isRunning && harness.statusLoads.count > loadsBefore }
        #expect(box.calls == 1)
        // 原错误输出保留，同时追加升级提示；CLI 参数解析阶段退出，不改动执行记录。
        #expect(model.logs.contains { $0.text.contains("unrecognized arguments: --fresh") })
        #expect(model.logs.contains { $0.text.contains("当前 sift CLI 不支持强制全新重跑，请更新 CLI 后重试") })
        #expect(model.scheduleState.records == stateBefore.records)
        #expect(model.scheduleState.lastRun == stateBefore.lastRun)
    }

    @Test func ordinaryFreshFailureDoesNotAppendUnsupportedCLIHint() async throws {
        let harness = try await makeHarness(cliVersion: "2.1.0", state: failedState())
        defer { cleanup(harness) }
        let model = harness.model
        let box = harness.box
        model.refreshSchedule()
        try await waitUntil { model.scheduleState.lastRun != nil }
        box.handler = { _ in FakeCLIResult(code: 2, output: "Error: codex 超时\n") }

        let loadsBefore = harness.statusLoads.count
        model.runScheduleRetry("2026-12-21", fresh: true)
        try await waitUntil { !model.isRunning && harness.statusLoads.count > loadsBefore }
        #expect(box.calls == 1)
        #expect((box.argumentsList.first ?? []) == ["schedule", "retry", "2026-12-21", "--fresh"])
        #expect(model.logs.contains { $0.text.contains("Error: codex 超时") })
        #expect(!model.logs.contains { $0.text.contains("当前 sift CLI 不支持强制全新重跑") })
    }

    @Test func freshRetryWritebackUpdatesAttemptReuseLabelsAndLastRunSummary() async throws {
        func parse(_ json: String) throws -> ScheduleState {
            try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        }
        let initialJSON = """
        {
          "configured": true, "enabled": true, "installed": true,
          "last_run": {"exit_code": 1, "date": "2026-12-21", "sources": {"claude": "reused", "codex": "failed"}},
          "records": [{
            "target": "2026-12-21", "status": "failed", "retryable": true,
            "history": [{
              "started_at": "2026-12-21T08:00:00+08:00",
              "finished_at": "2026-12-21T08:04:00+08:00",
              "trigger": "catchup", "exit_code": 1,
              "errors": ["codex: 超时"], "reused_sources": ["codex"]
            }]
          }]
        }
        """
        let defaultWritebackJSON = """
        {
          "configured": true, "enabled": true, "installed": true,
          "last_run": {"exit_code": 1, "date": "2026-12-21", "sources": {"claude": "reused", "codex": "ok"}},
          "records": [{
            "target": "2026-12-21", "status": "ok", "retryable": false,
            "history": [{
              "started_at": "2026-12-21T08:00:00+08:00",
              "finished_at": "2026-12-21T08:04:00+08:00",
              "trigger": "catchup", "exit_code": 1,
              "errors": ["codex: 超时"], "reused_sources": ["codex"]
            }, {
              "started_at": "2026-12-21T08:10:00+08:00",
              "finished_at": "2026-12-21T08:11:00+08:00",
              "trigger": "retry", "exit_code": 0, "reused_sources": ["claude"]
            }]
          }]
        }
        """
        let freshWritebackJSON = """
        {
          "configured": true, "enabled": true, "installed": true,
          "last_run": {"exit_code": 0, "date": "2026-12-21", "sources": {"claude": "ok", "codex": "ok"}},
          "records": [{
            "target": "2026-12-21", "status": "ok", "retryable": false,
            "history": [{
              "started_at": "2026-12-21T08:00:00+08:00",
              "finished_at": "2026-12-21T08:04:00+08:00",
              "trigger": "catchup", "exit_code": 1,
              "errors": ["codex: 超时"], "reused_sources": ["codex"]
            }, {
              "started_at": "2026-12-21T08:10:00+08:00",
              "finished_at": "2026-12-21T08:11:00+08:00",
              "trigger": "retry", "exit_code": 0, "reused_sources": ["claude"]
            }, {
              "started_at": "2026-12-21T08:20:00+08:00",
              "finished_at": "2026-12-21T08:25:00+08:00",
              "trigger": "retry", "exit_code": 0, "reused_sources": []
            }]
          }]
        }
        """
        let initialState = try parse(initialJSON)
        let harness = try await makeHarness(cliVersion: "2.1.0", state: initialState)
        defer { cleanup(harness) }
        let model = harness.model
        let box = harness.box
        model.refreshSchedule()
        try await waitUntil { model.scheduleState == initialState }

        let defaultState = try parse(defaultWritebackJSON)
        let freshState = try parse(freshWritebackJSON)
        box.handler = { arguments in
            harness.stateBox.set(arguments.contains("--fresh") ? freshState : defaultState)
            return FakeCLIResult(code: 0, output: "ok\n")
        }

        // 默认重跑：无 --fresh，写回新 attempt 带复用来源与「上次复用」摘要。
        let loadsBeforeDefault = harness.statusLoads.count
        model.runScheduleRetry("2026-12-21")
        #expect(box.argumentsList.last == ["schedule", "retry", "2026-12-21"])
        try await waitUntil {
            !model.isRunning
                && harness.statusLoads.count > loadsBeforeDefault
                && model.scheduleState.records.first?.history?.count == 2
        }
        let defaultHistory = try #require(model.scheduleState.records.first?.history)
        #expect(defaultHistory[0].reused_sources == ["codex"])
        #expect(defaultHistory[1].reused_sources == ["claude"])
        #expect(ScheduleRetryUI.attemptReuseLabel(defaultHistory[1].reused_sources) == "复用 claude")
        #expect(ScheduleRetryUI.lastRunReusedLabel(model.scheduleState.lastRun) == "上次复用：claude")

        // 强制全新重跑：确认后仅一次含 --fresh，写回新 attempt 无复用标注且摘要不再显示「上次复用」。
        let loadsBeforeFresh = harness.statusLoads.count
        model.requestScheduleFreshRetry("2026-12-21")
        #expect(model.scheduleFreshRetryConfirmation?.reusedSources == ["claude"])
        model.confirmScheduleFreshRetry()
        #expect(box.argumentsList.last == ["schedule", "retry", "2026-12-21", "--fresh"])
        try await waitUntil {
            !model.isRunning
                && harness.statusLoads.count > loadsBeforeFresh
                && model.scheduleState.records.first?.history?.count == 3
        }
        let freshHistory = try #require(model.scheduleState.records.first?.history)
        #expect(freshHistory.count == 3)
        #expect(freshHistory[0].reused_sources == ["codex"])
        #expect(freshHistory[1].reused_sources == ["claude"])
        #expect(freshHistory[2].reused_sources == [])
        #expect(ScheduleRetryUI.attemptReuseLabel(freshHistory[2].reused_sources) == nil)
        let freshAttemptRow = ScheduleRetryUI.attemptRowText(
            index: 3,
            when: "2026-12-21 08:20:00",
            finish: "2026-12-21 08:25:00",
            trigger: "自动重试",
            outcome: "成功",
            reusedSources: freshHistory[2].reused_sources
        )
        #expect(!freshAttemptRow.contains("复用"))
        #expect(ScheduleRetryUI.lastRunReusedLabel(model.scheduleState.lastRun) == nil)
    }

    @Test func freshRetryConfirmationUsesTargetRecordSourcesAndFallsBackToLastRun() async throws {
        var state = failedState(lastSources: ["claude": "reused", "codex": "failed"])
        var older = ScheduleRecord(
            target: "2026-12-20",
            slot_at: nil,
            state: nil,
            status: "failed_retry_exhausted",
            status_label: "失败",
            attempts: 2,
            auto_attempts: 1,
            started_at: nil,
            finished_at: nil,
            delay_seconds: nil,
            last_error: "gemini: 超时",
            retryable: true,
            history: [
                ScheduleAttempt(
                    started_at: nil, finished_at: nil, trigger: "catchup", exit_code: 1,
                    errors: ["gemini: 超时"], digest_status: nil, compile_status: nil,
                    reused_sources: ["claude"]
                ),
                ScheduleAttempt(
                    started_at: nil, finished_at: nil, trigger: "retry", exit_code: 1,
                    errors: ["gemini: 超时"], digest_status: nil, compile_status: nil,
                    reused_sources: ["gemini", "claude"]
                ),
            ],
            updated_at: nil
        )
        older.last_error = "gemini: 超时"
        var latest = ScheduleRecord(
            target: "2026-12-21",
            slot_at: nil,
            state: nil,
            status: "failed_retry_exhausted",
            status_label: "失败",
            attempts: 1,
            auto_attempts: 1,
            started_at: nil,
            finished_at: nil,
            delay_seconds: nil,
            last_error: "codex: 超时",
            retryable: true,
            history: [
                ScheduleAttempt(
                    started_at: nil, finished_at: nil, trigger: "catchup", exit_code: 1,
                    errors: ["codex: 超时"], digest_status: nil, compile_status: nil,
                    reused_sources: ["claude"]
                ),
            ],
            updated_at: nil
        )
        latest.last_error = "codex: 超时"
        state.records = [older, latest]

        let harness = try await makeHarness(cliVersion: "2.1.0", state: state)
        defer { cleanup(harness) }
        let model = harness.model
        let box = harness.box
        model.refreshSchedule()
        try await waitUntil { model.scheduleState == state }

        // 历史记录入口传入该记录最新 attempt 的 reused_sources：不串用全局 last_run / 其他 target。
        let record = try #require(model.scheduleState.records.first { $0.target == "2026-12-20" })
        model.requestScheduleFreshRetry("2026-12-20", reusedSources: record.history?.last?.reused_sources)
        var pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.target == "2026-12-20")
        #expect(pending.reusedSources == ["gemini", "claude"])
        #expect(pending.expectedSources == ["claude", "codex"])
        #expect(pending.message.contains("预计重新调用 2 个来源：claude、codex。"))
        #expect(pending.message.contains("上次复用来源：gemini、claude。"))
        #expect(pending.message.contains("目标日期：2026-12-20。"))
        #expect(!pending.message.contains("上次复用来源：claude。"))
        #expect(box.calls == 0)
        model.cancelScheduleFreshRetry()

        // 显式传入预计调用来源时按其展示（trim 过滤空白）；不影响来源配置或调用范围。
        model.requestScheduleFreshRetry(
            "2026-12-20",
            reusedSources: ["gemini"],
            expectedSources: [" codex ", "", "gemini", "codex"]
        )
        pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.expectedSources == [" codex ", "", "gemini", "codex"])
        #expect(pending.message.contains("预计重新调用 2 个来源：codex、gemini。"))
        model.cancelScheduleFreshRetry()

        // 旧调用兼容：不传 reusedSources 时回退 last_run 派生（最近一次执行入口行为不变）。
        model.requestScheduleFreshRetry("2026-12-21")
        pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.reusedSources == ["claude"])
        #expect(pending.message.contains("上次复用来源：claude。"))
        #expect(box.calls == 0)
        model.cancelScheduleFreshRetry()

        // 对应记录最新 attempt 无复用来源（显式 []）时不回退全局 last_run，避免误导。
        model.requestScheduleFreshRetry("2026-12-19", reusedSources: [])
        pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.reusedSources.isEmpty)
        #expect(!pending.message.contains("上次复用来源"))
        #expect(box.calls == 0)
        model.cancelScheduleFreshRetry()

        // 空白来源同样在确认文案中 trim 过滤；确认后只发一次含 --fresh 的命令。
        box.handler = { _ in FakeCLIResult(code: 0, output: "fresh done\n") }
        let loadsBefore = harness.statusLoads.count
        model.requestScheduleFreshRetry("2026-12-20", reusedSources: [" ", " gemini "])
        pending = try #require(model.scheduleFreshRetryConfirmation)
        #expect(pending.message.contains("上次复用来源：gemini。"))
        model.confirmScheduleFreshRetry()
        #expect(box.calls == 1)
        #expect(box.argumentsList.first == ["schedule", "retry", "2026-12-20", "--fresh"])
        try await waitUntil { !model.isRunning && harness.statusLoads.count > loadsBefore }
    }
}
