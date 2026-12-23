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
          "log_path": "/tmp/schedule.log",
          "archived_records": [
            {
              "target": "2026-12-01",
              "state": "missed_window",
              "archived_at": "2026-12-22T10:00:00+08:00",
              "archive_reason": "schedule_remove",
              "unknown": true
            }
          ]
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
        #expect(state.manualRecords.isEmpty)
        #expect(state.error == nil)
    }

    @Test func parseStatusReadsManualRecordsAndToleratesMissingOrDuplicates() throws {
        let json = """
        {
          "configured": true,
          "enabled": true,
          "installed": true,
          "manual_records": [
            {
              "id": "now-20261220-080000",
              "target": "2026-12-20",
              "started_at": "2026-12-20T08:00:00+08:00",
              "finished_at": "2026-12-20T08:01:00+08:00",
              "trigger": "now",
              "exit_code": 0,
              "sources": {"claude": "ok"},
              "digest_status": "ok",
              "compile_status": "ok",
              "errors": [],
              "conflicts": [],
              "dry_run": false
            },
            {
              "id": "now-20261221-080000",
              "target": "2026-12-21",
              "started_at": "2026-12-21T08:00:00+08:00",
              "finished_at": "2026-12-21T08:01:00+08:00",
              "trigger": "now",
              "exit_code": 1,
              "sources": {"claude": "failed"},
              "digest_status": "failed",
              "compile_status": "skipped",
              "errors": ["claude: 模型不可用"],
              "conflicts": ["compile: concepts/a.md（已修改）"],
              "dry_run": false
            },
            {
              "id": "now-20261221-080000",
              "target": "2026-12-21",
              "started_at": "2026-12-21T09:00:00+08:00",
              "exit_code": 0
            },
            {
              "target": "2026-12-22",
              "started_at": "2026-12-22T08:00:00+08:00",
              "exit_code": 0
            }
          ]
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(state.manualRecords.count == 3)
        let success = state.manualRecords[0]
        #expect(success.id == "now-20261220-080000")
        #expect(success.target == "2026-12-20")
        #expect(success.trigger == "now")
        #expect(success.sources == ["claude": "ok"])
        #expect(success.digest_status == "ok")
        #expect(success.compile_status == "ok")
        #expect(success.isFailed == false)
        #expect(success.statusLabel == "成功")
        let failed = state.manualRecords[1]
        #expect(failed.id == "now-20261221-080000")
        #expect(failed.resolvedExitCode == 1)
        #expect(failed.isFailed == true)
        #expect(failed.statusLabel == "失败（退出码 1）")
        #expect(failed.errors == ["claude: 模型不可用"])
        #expect(failed.conflicts == ["compile: concepts/a.md（已修改）"])
        #expect(failed.started_at == "2026-12-21T08:00:00+08:00")
        #expect(failed.finished_at == "2026-12-21T08:01:00+08:00")
        let fallback = state.manualRecords[2]
        #expect(fallback.id == "manual-3-2026-12-22")
        #expect(fallback.target == "2026-12-22")
        #expect(fallback.exit_code == 0)
    }

    @Test func parseStatusReadsExecutionRecords() throws {
        let json = """
        {
          "configured": true,
          "enabled": true,
          "installed": true,
          "catch_up_installed": true,
          "state_path": "/tmp/schedule-state.json",
          "records": [
            {
              "target": "2026-12-19",
              "slot_at": "2026-12-19T23:30:00+08:00",
              "state": "failed",
              "status": "failed_retry_exhausted",
              "status_label": "失败（自动重试已用尽）",
              "attempts": 2,
              "auto_attempts": 2,
              "started_at": "2026-12-20T08:15:00+08:00",
              "finished_at": "2026-12-20T08:16:00+08:00",
              "delay_seconds": 31500,
              "last_error": "digest: 模型不可用",
              "retryable": true,
              "history": [
                {
                  "started_at": "2026-12-20T08:00:00+08:00",
                  "finished_at": "2026-12-20T08:04:00+08:00",
                  "trigger": "catchup",
                  "exit_code": 1,
                  "errors": ["digest: 模型不可用"]
                },
                {
                  "started_at": "2026-12-20T08:15:00+08:00",
                  "finished_at": "2026-12-20T08:16:00+08:00",
                  "trigger": "retry",
                  "exit_code": 1,
                  "sources": {"claude": "reused", "codex": "failed"},
                  "reused_sources": ["claude"],
                  "errors": ["codex: 超时"]
                }
              ]
            }
          ]
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(state.catchUpInstalled)
        #expect(state.statePath == "/tmp/schedule-state.json")
        let record = try #require(state.records.first)
        #expect(record.id == "2026-12-19")
        #expect(record.status == "failed_retry_exhausted")
        #expect(record.attempts == 2)
        #expect(record.auto_attempts == 2)
        #expect(record.retryable == true)
        #expect(record.last_error == "digest: 模型不可用")
        #expect(record.delay_seconds == 31500)
        #expect(record.history?.first?.exit_code == 1)
        #expect(record.history?.count == 2)
        #expect(record.history?.last?.trigger == "retry")
        #expect(record.history?.last?.exit_code == 1)
        #expect(ScheduleCLI.retryArguments(target: "2026-12-19") == ["schedule", "retry", "2026-12-19"])
    }

    @Test func parseStatusReadsLastRunSummary() throws {
        let json = """
        {
          "configured": true,
          "enabled": true,
          "installed": true,
          "last_run_path": "/tmp/schedule-last-run.json",
          "last_run": {
            "version": 1,
            "started_at": "2026-12-22T10:36:00+08:00",
            "finished_at": "2026-12-22T10:37:00+08:00",
            "date": "2026-12-21",
            "target": "today",
            "trigger": "now",
            "trigger_label": "立即运行",
            "exit_code": 1,
            "sources": {"claude": "failed", "codex": "ok"},
            "digest_status": "failed",
            "compile_status": "skipped",
            "errors": ["claude: 模型不可用"],
            "conflicts": ["compile: concepts/a.md（已修改）"]
          }
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(state.lastRunPath == "/tmp/schedule-last-run.json")
        let last = try #require(state.lastRun)
        #expect(last.version == 1)
        #expect(last.started_at == "2026-12-22T10:36:00+08:00")
        #expect(last.finished_at == "2026-12-22T10:37:00+08:00")
        #expect(last.date == "2026-12-21")
        #expect(last.target == "today")
        #expect(last.trigger == "now")
        #expect(last.trigger_label == "立即运行")
        #expect(last.exit_code == 1)
        #expect(last.sources == ["claude": "failed", "codex": "ok"])
        #expect(last.digest_status == "failed")
        #expect(last.compile_status == "skipped")
        #expect(last.errors == ["claude: 模型不可用"])
        #expect(last.conflicts == ["compile: concepts/a.md（已修改）"])
    }

    @Test func parseStatusSupportsMissingAndPartialLastRun() throws {
        let legacy = try #require(ScheduleCLI.parseStatus(Data(#"{"configured": true, "enabled": true}"#.utf8)))
        #expect(legacy.lastRun == nil)
        #expect(legacy.lastRunPath == nil)

        let nullSummary = try #require(ScheduleCLI.parseStatus(Data(#"{"configured": true, "last_run": null, "last_run_path": "/tmp/last.json"}"#.utf8)))
        #expect(nullSummary.lastRun == nil)
        #expect(nullSummary.lastRunPath == "/tmp/last.json")

        let partial = try #require(ScheduleCLI.parseStatus(Data(#"{"configured": true, "last_run": {"date": "2026-12-22", "exit_code": 0, "unknown": "ignored"}}"#.utf8)))
        let last = try #require(partial.lastRun)
        #expect(last.date == "2026-12-22")
        #expect(last.exit_code == 0)
        #expect(last.trigger_label == nil)
        #expect(last.errors == nil)
        #expect(last.conflicts == nil)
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
        #expect(ScheduleCLI.normalizeTime("10：30") == "10:30")
        #expect(ScheduleCLI.normalizeTime("00:00") == "00:00")
        #expect(ScheduleCLI.normalizeTime("24:00") == nil)
        #expect(ScheduleCLI.normalizeTime("12:60") == nil)
        #expect(ScheduleCLI.normalizeTime("2300") == nil)
        #expect(ScheduleCLI.normalizeTime("ab:cd") == nil)
        #expect(ScheduleCLI.normalizeTime("") == nil)
    }

    @Test func pickerDateRoundTripsInShanghaiTimeZone() {
        for sample in ["00:00", "09:05", "10:30", "23:59"] {
            let date = ScheduleCLI.pickerDate(from: sample)
            #expect(ScheduleCLI.timeString(from: date) == sample)
        }
    }

    @Test func matchesDraftIgnoresSavedSources() {
        var state = ScheduleState()
        state.configured = true
        state.time = "10:30"
        state.target = ScheduleCLI.yesterday
        state.pipeline = true
        state.sources = [.claude, .codex]

        #expect(state.matchesDraft(time: "10:30", target: ScheduleCLI.yesterday, pipeline: true))
        #expect(state.matchesDraft(time: "10：30", target: ScheduleCLI.yesterday, pipeline: true))
        #expect(!state.matchesDraft(time: "10:31", target: ScheduleCLI.yesterday, pipeline: true))
        #expect(!state.matchesDraft(time: "10:30", target: ScheduleCLI.today, pipeline: true))
        #expect(!state.matchesDraft(time: "10:30", target: ScheduleCLI.yesterday, pipeline: false))

        state.configured = false
        #expect(!state.matchesDraft(time: "10:30", target: ScheduleCLI.yesterday, pipeline: true))
    }

    @Test func orderedSourcesUsesStableCaseOrder() {
        #expect(ScheduleCLI.orderedSources([.gemini, .codex, .claude]) == [.claude, .codex, .gemini])
        #expect(ScheduleCLI.orderedSources([.codex, .codex]) == [.codex])
        #expect(ScheduleCLI.orderedSources([]).isEmpty)
    }

    @Test func readRecentLogTrimsAndHandlesMissingFiles() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("chatsift-schedule-test-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }

        let missing = dir.appendingPathComponent("missing.log").path
        #expect(ScheduleCLI.readRecentLog(path: missing) == nil)
        #expect(ScheduleCLI.readRecentLog(path: "") == nil)

        let logURL = dir.appendingPathComponent("schedule.log")
        try "   \n ".write(to: logURL, atomically: true, encoding: .utf8)
        #expect(ScheduleCLI.readRecentLog(path: logURL.path) == nil)

        let lines = (1...10).map { "line \($0)" }.joined(separator: "\n")
        try lines.write(to: logURL, atomically: true, encoding: .utf8)
        #expect(ScheduleCLI.readRecentLog(path: logURL.path, maxLines: 3) == "line 8\nline 9\nline 10")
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

    @Test func parseStatusReadsPreflightIssues() throws {
        let json = """
        {
          "configured": true,
          "enabled": true,
          "installed": true,
          "preflight": [
            {
              "code": "missing_agent",
              "message": "来源 Claude Code（claude）命令不可用",
              "hint": "先安装 Claude Code"
            }
          ]
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(state.preflight.count == 1)
        #expect(state.preflight[0].code == "missing_agent")
        #expect(state.preflight[0].message.contains("Claude Code"))
        #expect(state.preflight[0].hint == "先安装 Claude Code")

        let legacy = try #require(ScheduleCLI.parseStatus(Data(#"{"configured": true, "enabled": true}"#.utf8)))
        #expect(legacy.preflight.isEmpty)
    }

    @Test func parsePreflightPayload() throws {
        let json = """
        {
          "ok": false,
          "sources": ["claude"],
          "pipeline": true,
          "issues": [
            {
              "code": "missing_api",
              "message": "汇总模型接口没配齐：缺模型",
              "hint": "运行 sift model set 补齐"
            }
          ]
        }
        """
        let result = try #require(ScheduleCLI.parsePreflight(Data(json.utf8)))
        #expect(!result.ok)
        #expect(result.sources == ["claude"])
        #expect(result.pipeline)
        #expect(result.issues.count == 1)
        #expect(result.issues[0].code == "missing_api")

        let ok = try #require(ScheduleCLI.parsePreflight(Data(#"{"ok": true, "issues": []}"#.utf8)))
        #expect(ok.ok)
        #expect(ok.issues.isEmpty)
        #expect(ScheduleCLI.parsePreflight(Data(#"{"issues": []}"#.utf8)) == nil)
        #expect(ScheduleCLI.parsePreflight(Data("not json".utf8)) == nil)
    }

    @Test func preflightAndYesArgumentsMatchCLI() {
        #expect(ScheduleCLI.preflightArguments(sources: [.claude, .codex], pipeline: true) == [
            "schedule", "preflight", "--sources", "claude,codex", "--json",
        ])
        #expect(ScheduleCLI.preflightArguments(sources: [.codex], pipeline: false) == [
            "schedule", "preflight", "--sources", "codex", "--only-summary", "--json",
        ])
        #expect(ScheduleCLI.setArguments(
            time: "23:30",
            target: ScheduleCLI.today,
            sources: [.codex],
            pipeline: false,
            model: "",
            yes: true
        ) == [
            "schedule", "set",
            "--time", "23:30",
            "--target", "today",
            "--sources", "codex",
            "--only-summary",
            "--yes",
        ])
        #expect(ScheduleCLI.enableArguments() == ["schedule", "enable"])
        #expect(ScheduleCLI.enableArguments(yes: true) == ["schedule", "enable", "--yes"])
    }
}
