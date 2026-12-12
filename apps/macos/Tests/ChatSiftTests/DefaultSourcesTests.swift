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
}
