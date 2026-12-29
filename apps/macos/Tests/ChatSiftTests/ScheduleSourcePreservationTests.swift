import Foundation
import Testing
@testable import ChatSift

@MainActor
struct ScheduleSourcePreservationTests {
    private func makeModel(defaults sources: [String] = ["claude", "codex"]) throws -> (AppModel, UserDefaults, String) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set(sources, forKey: "defaultSources")
        return (AppModel(defaults: defaults), defaults, suite)
    }

    private func configuredState(
        time: String = "23:30",
        target: String = "today",
        pipeline: Bool = true,
        sources: [AgentSource]
    ) -> ScheduleState {
        var state = ScheduleState()
        state.configured = true
        state.enabled = true
        state.installed = true
        state.time = time
        state.target = target
        state.pipeline = pipeline
        state.sources = sources
        return state
    }

    private func loadState(_ state: ScheduleState, into model: AppModel) async throws {
        model.scheduleStatusProvider = { _, _ in state }
        model.refreshSchedule()
        for _ in 0..<2000 where model.scheduleState != state {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        #expect(model.scheduleState == state)
    }

    private func waitUntil(_ condition: () -> Bool) async throws {
        for _ in 0..<2000 where !condition() {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    @Test func independentSavedSourcesAreNotDirtyDraft() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        try await loadState(configuredState(sources: [.claude]), into: model)

        #expect(model.scheduleSavedSources == [.claude])
        #expect(model.scheduleEffectiveSources == [.claude])
        #expect(model.scheduleSourcesDrifted)
        #expect(!model.scheduleHasUnsavedChanges)

        model.scheduleTime = "22:00"
        #expect(model.scheduleHasUnsavedChanges)
    }

    @Test func sourceOrderAndEqualityDoNotReportDrift() async throws {
        let (model, defaults, suite) = try makeModel(defaults: ["claude", "codex"])
        defer { defaults.removePersistentDomain(forName: suite) }
        try await loadState(configuredState(sources: [.codex, .claude]), into: model)

        #expect(model.scheduleSavedSources == [.claude, .codex])
        #expect(!model.scheduleSourcesDrifted)
        #expect(!model.scheduleHasUnsavedChanges)
    }

    @Test func savePreservesSavedSourcesAndPreflightUsesThem() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        try await loadState(configuredState(sources: [.claude]), into: model)

        var seenPreflight: [String] = []
        var launched: [(String, [String])] = []
        model.schedulePreflightProvider = { _, arguments, _ in
            seenPreflight = arguments
            return .success(SchedulePreflightResult(ok: true, sources: ["claude"], pipeline: true, issues: []))
        }
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }
        model.scheduleTime = "22:00"

        model.saveSchedule()
        try await waitUntil { !launched.isEmpty }

        #expect(seenPreflight == ScheduleCLI.preflightArguments(sources: [.claude], pipeline: true))
        #expect(launched.count == 1)
        #expect(launched[0].1 == ScheduleCLI.setArguments(
            time: "22:00",
            target: ScheduleCLI.today,
            sources: [.claude],
            pipeline: true,
            model: ""
        ))
        #expect(launched[0].1.contains("--sources"))
        #expect(launched[0].1.firstIndex(of: "--sources").map { launched[0].1[$0 + 1] } == "claude")
    }

    @Test func unconfiguredAndEmptySourceFallbackToDefaults() async throws {
        let (model, defaults, suite) = try makeModel(defaults: ["claude"])
        defer { defaults.removePersistentDomain(forName: suite) }

        var seenPreflight: [String] = []
        var launched: [(String, [String])] = []
        model.schedulePreflightProvider = { _, arguments, _ in
            seenPreflight = arguments
            return .success(SchedulePreflightResult(ok: true, sources: ["claude"], pipeline: true, issues: []))
        }
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }

        model.saveSchedule()
        try await waitUntil { launched.count == 1 }
        #expect(seenPreflight == ScheduleCLI.preflightArguments(sources: [.claude], pipeline: true))
        #expect(launched[0].1.firstIndex(of: "--sources").map { launched[0].1[$0 + 1] } == "claude")

        launched.removeAll()
        try await loadState(configuredState(sources: []), into: model)
        #expect(model.scheduleEffectiveSources == [.claude])
        #expect(!model.scheduleSourcesDrifted)
        model.saveSchedule()
        try await waitUntil { launched.count == 1 }
        #expect(launched[0].1.firstIndex(of: "--sources").map { launched[0].1[$0 + 1] } == "claude")
    }

    @Test func enableUsesSavedSourcesAndKeepsThem() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        var state = configuredState(sources: [.claude])
        state.enabled = false
        state.installed = false
        try await loadState(state, into: model)

        var seenPreflight: [String] = []
        var launched: [(String, [String])] = []
        model.schedulePreflightProvider = { _, arguments, _ in
            seenPreflight = arguments
            return .success(SchedulePreflightResult(ok: true, sources: ["claude"], pipeline: true, issues: []))
        }
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }

        model.enableSchedule()
        try await waitUntil { !launched.isEmpty }

        #expect(seenPreflight == ScheduleCLI.preflightArguments(sources: [.claude], pipeline: true))
        #expect(launched.count == 1)
        #expect(launched[0].1 == ["schedule", "enable"])
        model.scheduleStatusProvider = { _, _ in state }
        model.refreshSchedule()
        try await waitUntil { model.scheduleState == state }
        #expect(model.scheduleSavedSources == [.claude])
    }

    @Test func syncRequiresConfirmationAndUsesDefaultsAfterConfirm() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        try await loadState(configuredState(sources: [.claude]), into: model)

        var seenPreflight: [String] = []
        var launched: [(String, [String])] = []
        model.schedulePreflightProvider = { _, arguments, _ in
            seenPreflight = arguments
            return .success(SchedulePreflightResult(ok: true, sources: ["claude", "codex"], pipeline: true, issues: []))
        }
        model.scheduleCommandLauncher = { launched.append(($0, $1)) }

        model.syncScheduleSourcesToDefaults()
        let pending = try #require(model.scheduleSyncConfirmation)
        #expect(pending.currentSources == [.claude])
        #expect(pending.defaultSources == [.claude, .codex])
        #expect(pending.message.contains("Claude Code"))
        #expect(pending.message.contains("Codex"))
        #expect(launched.isEmpty)

        model.cancelScheduleSourcesSyncToDefaults()
        #expect(model.scheduleSyncConfirmation == nil)
        #expect(launched.isEmpty)
        #expect(model.logs.contains { $0.text.contains("已取消同步") })

        model.syncScheduleSourcesToDefaults()
        model.confirmScheduleSourcesSyncToDefaults()
        #expect(model.scheduleSyncConfirmation == nil)
        try await waitUntil { !launched.isEmpty }

        #expect(seenPreflight == ScheduleCLI.preflightArguments(sources: [.claude, .codex], pipeline: true))
        #expect(launched.count == 1)
        #expect(launched[0].1 == ScheduleCLI.setArguments(
            time: "23:30",
            target: ScheduleCLI.today,
            sources: [.claude, .codex],
            pipeline: true,
            model: ""
        ))

        // 同步保存成功后刷新状态，来源与默认一致，不再提示独立来源。
        try await loadState(configuredState(sources: [.claude, .codex]), into: model)
        #expect(!model.scheduleSourcesDrifted)
        #expect(!model.scheduleHasUnsavedChanges)
    }

    @Test func syncIsNoOpWhenSourcesAlreadyMatchDefaults() async throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        try await loadState(configuredState(sources: [.claude, .codex]), into: model)

        model.syncScheduleSourcesToDefaults()
        #expect(model.scheduleSyncConfirmation == nil)
    }
}
