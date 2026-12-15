import Foundation
import Testing
@testable import ChatSift

struct ScheduleConfigTests {
    @Test func parseStatusHandlesConfiguredPayload() throws {
        let json = """
        {
          "configured": true,
          "enabled": true,
          "installed": true,
          "time": "08:05",
          "target": "yesterday",
          "sources": ["claude", "codex"],
          "model": "m",
          "pipeline": false,
          "next_run": "2026-12-16T08:05+08:00",
          "next_target": "2026-12-15",
          "platform": "launchd",
          "log_path": "/tmp/schedule.log"
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(state.configured)
        #expect(state.enabled)
        #expect(state.installed)
        #expect(state.isActive)
        #expect(state.time == "08:05")
        #expect(state.target == "yesterday")
        #expect(state.sources == [.claude, .codex])
        #expect(state.model == "m")
        #expect(state.pipeline == false)
        #expect(state.nextRun == "2026-12-16T08:05+08:00")
        #expect(state.nextTarget == "2026-12-15")
        #expect(state.platform == "launchd")
        #expect(state.logPath == "/tmp/schedule.log")
        #expect(state.error == nil)
    }

    @Test func parseStatusHandlesUnconfiguredAndInvalidJSON() throws {
        let state = try #require(ScheduleCLI.parseStatus(Data(#"{"configured": false, "platform": "launchd"}"#.utf8)))
        #expect(!state.configured)
        #expect(!state.isActive)
        #expect(state.time == "23:30")
        #expect(state.target == "today")
        #expect(state.sources.isEmpty)
        #expect(state.pipeline)

        let badTarget = try #require(ScheduleCLI.parseStatus(Data(#"{"configured": true, "target": "tomorrow"}"#.utf8)))
        #expect(badTarget.target == "today")

        #expect(ScheduleCLI.parseStatus(Data("不是 JSON".utf8)) == nil)
    }

    @Test func normalizeTime() {
        #expect(ScheduleCLI.normalizeTime("7:05") == "07:05")
        #expect(ScheduleCLI.normalizeTime(" 23:59 ") == "23:59")
        #expect(ScheduleCLI.normalizeTime("00:00") == "00:00")
        #expect(ScheduleCLI.normalizeTime("24:00") == nil)
        #expect(ScheduleCLI.normalizeTime("12:60") == nil)
        #expect(ScheduleCLI.normalizeTime("2300") == nil)
        #expect(ScheduleCLI.normalizeTime("ab:cd") == nil)
        #expect(ScheduleCLI.normalizeTime("") == nil)
    }

    @Test func setArgumentsMatchesCLI() {
        let args = ScheduleCLI.setArguments(
            time: "07:05",
            target: ScheduleCLI.yesterday,
            sources: [.claude, .codex],
            pipeline: false,
            model: " m1 "
        )
        #expect(args == [
            "schedule", "set",
            "--time", "07:05",
            "--target", "yesterday",
            "--sources", "claude,codex",
            "--model", "m1",
            "--only-summary",
        ])

        let defaults = ScheduleCLI.setArguments(
            time: "23:30",
            target: ScheduleCLI.today,
            sources: [.codex],
            pipeline: true,
            model: "   "
        )
        #expect(defaults == [
            "schedule", "set",
            "--time", "23:30",
            "--target", "today",
            "--sources", "codex",
        ])
    }

    @Test func loadReportsMissingBinary() {
        let state = ScheduleCLI.load(binary: nil, environment: [:])
        #expect(state.error == "找不到 sift 可执行文件")
        #expect(!state.configured)
    }

    @Test func sectionIsInSidebarWithShortcut() {
        #expect(AppSection.workspace.contains(.schedule))
        #expect(AppSection.schedule.title == "定时任务")
        #expect(AppSection.schedule.shortcutHint == "⌘8")
    }
}
