import Foundation
import Testing
@testable import ChatSift

@MainActor
struct DefaultSourcesTests {
    @Test func legacySelectionAndRestart() throws {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set("codex", forKey: "defaultSource")
        let model = AppModel(defaults: defaults)
        #expect(model.defaultSources == [.codex])
        model.toggleDefaultSource(.codex)
        #expect(model.defaultSources == [.codex])
        model.toggleDefaultSource(.gemini)
        model.toggleDefaultSource(.claude)
        #expect(model.summarizeSelection == model.defaultSources)
        let restored = AppModel(defaults: defaults)
        #expect(restored.orderedDefaults == [.claude, .codex, .gemini])
        #expect(restored.summarizeSelection == restored.defaultSources)
        #expect(restored.plannedCommands(for: .summarize, date: Date()).map { $0.arguments[2] } == ["claude", "codex", "gemini"])
    }

    @Test func antigravityDefaultSourcePersists() throws {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = AppModel(defaults: defaults)
        model.toggleDefaultSource(.antigravity)
        #expect(model.orderedDefaults == [.claude, .antigravity])
        let restored = AppModel(defaults: defaults)
        #expect(restored.defaultSources == [.claude, .antigravity])
        #expect(restored.plannedCommands(for: .summarize, date: Date()).map { $0.arguments[2] } == ["claude", "antigravity"])
    }

    @Test func temporarySelectionAndInvalidValues() throws {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(["unknown"], forKey: "defaultSources")
        let model = AppModel(defaults: defaults)
        #expect(model.defaultSources == [.claude])
        model.summarizeSelection = [.opencode]
        model.toggleDefaultSource(.codex)
        model.toggleDefaultSource(.claude)
        #expect(model.summarizeSelection == [.opencode])
        #expect(model.orderedDefaults == [.codex])
        #expect(AppModel(defaults: defaults).summarizeSelection == [.codex])
    }

    @Test func todaySummaryProgressUsesSelectedDefaults() {
        let note = NoteInfo(
            url: URL(fileURLWithPath: "/tmp/2026-12-22/claude.md"),
            modified: Date(),
            bytes: 12,
            day: "2026-12-22"
        )
        let snapshot = VaultSnapshot(
            knowledgeRoot: nil,
            dailyRoot: nil,
            today: "2026-12-22",
            todayNotes: ["claude": note]
        )

        let progress = snapshot.todaySummaryProgress(for: [.claude, .codex])
        #expect(progress.done == 1)
        #expect(progress.total == 2)
        #expect(snapshot.todaySummaryProgress(for: [.codex]).done == 0)
        #expect(snapshot.todaySummaryProgress(for: [.codex]).total == 1)
        #expect(snapshot.todaySummaryProgress(for: []).done == 0)
        #expect(snapshot.todaySummaryProgress(for: []).total == 0)
    }
}
