import Foundation
import Testing
@testable import ChatSift

@MainActor
struct SchedulePreflightTests {
    private func makeModel() throws -> (AppModel, UserDefaults, String) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set(["claude"], forKey: "defaultSources")
        return (AppModel(defaults: defaults), defaults, suite)
    }

    private let issue = SchedulePreflightIssue(
        code: "missing_api",
        message: "汇总模型接口没配齐：缺模型",
        hint: "运行 sift model set 补齐"
    )

    @Test func saveConfirmationCanCancelAndConfirmWithYes() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        var launched: [(String, [String])] = []
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }
        let base = ["schedule", "set", "--time", "23:30", "--target", "today", "--sources", "claude"]
        let result = SchedulePreflightResult(
            ok: false,
            sources: ["claude"],
            pipeline: true,
            issues: [issue]
        )

        model.finishSchedulePreflight(.success(result), action: .save, baseArguments: base)
        let pending = try #require(model.schedulePendingConfirmation)
        #expect(pending.action == .save)
        #expect(pending.confirmLabel == "仍要保存")
        #expect(pending.runTitle == "设置定时任务")
        #expect(pending.argumentsWithYes == base + ["--yes"])
        #expect(pending.message.contains("缺模型"))
        #expect(pending.message.contains("运行 sift model set 补齐"))
        #expect(launched.isEmpty)

        model.cancelSchedulePendingConfirmation()
        #expect(model.schedulePendingConfirmation == nil)
        #expect(launched.isEmpty)
        #expect(model.logs.contains { $0.text.contains("已取消") })

        model.finishSchedulePreflight(.success(result), action: .save, baseArguments: base)
        #expect(model.schedulePendingConfirmation != nil)
        model.confirmSchedulePendingConfirmation()
        #expect(model.schedulePendingConfirmation == nil)
        #expect(launched.count == 1)
        #expect(launched[0].0 == "设置定时任务")
        #expect(launched[0].1 == base + ["--yes"])
    }

    @Test func enableConfirmationUsesEnableWording() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        var launched: [(String, [String])] = []
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }
        let base = ScheduleCLI.enableArguments()
        let result = SchedulePreflightResult(
            ok: false,
            sources: ["claude"],
            pipeline: true,
            issues: [issue]
        )

        model.finishSchedulePreflight(.success(result), action: .enable, baseArguments: base)
        let pending = try #require(model.schedulePendingConfirmation)
        #expect(pending.confirmLabel == "仍要启用")
        #expect(pending.runTitle == "启用定时任务")
        #expect(pending.argumentsWithYes == ["schedule", "enable", "--yes"])
        model.confirmSchedulePendingConfirmation()
        #expect(launched.count == 1)
        #expect(launched[0].0 == "启用定时任务")
        #expect(launched[0].1 == ["schedule", "enable", "--yes"])
    }

    @Test func passingPreflightRunsOriginalCommandWithoutYes() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        var launched: [(String, [String])] = []
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }
        let base = ["schedule", "set", "--time", "23:30"]
        let result = SchedulePreflightResult(ok: true, sources: ["claude"], pipeline: true, issues: [])

        model.finishSchedulePreflight(.success(result), action: .save, baseArguments: base)
        #expect(model.schedulePendingConfirmation == nil)
        #expect(launched.count == 1)
        #expect(launched[0].0 == "设置定时任务")
        #expect(launched[0].1 == base)
        #expect(!launched[0].1.contains("--yes"))
    }

    @Test func failedPreflightStopsSaveAndReportsError() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        var launched: [(String, [String])] = []
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }
        let failure = SchedulePreflightFailure(message: "启用前检查返回的不是合法 JSON")

        model.finishSchedulePreflight(
            .failure(failure),
            action: .save,
            baseArguments: ["schedule", "set", "--time", "23:30"]
        )
        #expect(model.schedulePendingConfirmation == nil)
        #expect(launched.isEmpty)
        #expect(model.logs.contains {
            $0.text.contains("启用前检查失败") && $0.text.contains("不是合法 JSON")
        })
    }

    @Test func saveScheduleRunsPreflightAndBuildsYesArgumentsOnConfirm() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        var seenArguments: [String] = []
        var launched: [(String, [String])] = []
        let capture = issue
        model.schedulePreflightProvider = { _, arguments, _ in
            seenArguments = arguments
            return .success(SchedulePreflightResult(
                ok: false,
                sources: ["claude"],
                pipeline: true,
                issues: [capture]
            ))
        }
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }
        model.scheduleTime = "23:30"
        model.scheduleTarget = ScheduleCLI.today
        model.schedulePipeline = true
        model.summarizeModel = ""

        model.saveSchedule()
        for _ in 0..<100 where model.schedulePendingConfirmation == nil {
            try await Task.sleep(nanoseconds: 10_000_000)
        }

        #expect(seenArguments == ScheduleCLI.preflightArguments(sources: [.claude], pipeline: true))
        let pending = try #require(model.schedulePendingConfirmation)
        #expect(pending.action == .save)
        #expect(launched.isEmpty)

        model.confirmSchedulePendingConfirmation()
        #expect(launched.count == 1)
        #expect(launched[0].0 == "设置定时任务")
        #expect(launched[0].1.first == "schedule")
        #expect(launched[0].1.dropFirst().first == "set")
        #expect(launched[0].1.last == "--yes")
    }
}
