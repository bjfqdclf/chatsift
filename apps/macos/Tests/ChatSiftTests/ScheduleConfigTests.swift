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

    @Test func recordUILabelsDistinguishStartupFromCompensation() {
        #expect(ScheduleRecordUI.startedLabel(trigger: "scheduled") == "实际开始")
        #expect(ScheduleRecordUI.startedLabel(trigger: "now") == "实际开始")
        #expect(ScheduleRecordUI.startedLabel(trigger: nil) == "实际开始")
        #expect(ScheduleRecordUI.startedLabel(trigger: "catchup") == "实际补偿")
        #expect(ScheduleRecordUI.startedLabel(trigger: "retry") == "实际补偿")
        #expect(ScheduleRecordUI.startedLabel(trigger: "manual") == "实际补偿")

        #expect(ScheduleRecordUI.delayText(seconds: nil, trigger: "scheduled") == nil)
        #expect(ScheduleRecordUI.delayText(seconds: 0, trigger: "retry") == nil)
        #expect(ScheduleRecordUI.delayText(seconds: 5, trigger: "scheduled") == "启动耗时 5 秒")
        #expect(ScheduleRecordUI.delayText(seconds: 59, trigger: nil) == "启动耗时 59 秒")
        #expect(ScheduleRecordUI.delayText(seconds: 60, trigger: "scheduled") == "延迟 1 分钟")
        #expect(ScheduleRecordUI.delayText(seconds: 330, trigger: "scheduled") == "延迟 5 分钟")
        #expect(ScheduleRecordUI.delayText(seconds: 5, trigger: "catchup") == "延迟 5 秒")
        #expect(ScheduleRecordUI.delayText(seconds: 31500, trigger: "retry") == "延迟 8 小时 45 分钟")
        #expect(ScheduleRecordUI.delayText(seconds: 93600, trigger: "manual") == "延迟 1 天 2 小时")

        #expect(ScheduleRecordUI.attemptsText(attempts: 1, autoAttempts: 1) == "执行 1 次（自动触发 1 次）")
        #expect(ScheduleRecordUI.attemptsText(attempts: 2, autoAttempts: 2) == "执行 2 次（自动触发 2 次）")
        #expect(ScheduleRecordUI.delayHelp(seconds: 5, trigger: "scheduled").contains("启动耗时"))
        #expect(!ScheduleRecordUI.delayHelp(seconds: 5, trigger: "scheduled").contains("重试延迟"))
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

    @Test func reuseSourcesDecodeTolerantlyWithoutBreakingParseStatus() throws {
        let json = """
        {
          "configured": true,
          "enabled": true,
          "installed": true,
          "records": [
            {
              "target": "2026-12-19",
              "status": "failed",
              "retryable": true,
              "history": [
                {
                  "started_at": "2026-12-20T08:00:00+08:00",
                  "trigger": "retry",
                  "exit_code": 1,
                  "errors": ["codex: 超时"],
                  "reused_sources": ["claude"]
                },
                {
                  "started_at": "2026-12-20T08:10:00+08:00",
                  "trigger": "catchup",
                  "exit_code": 1
                },
                {
                  "trigger": "retry",
                  "exit_code": 0,
                  "reused_sources": null
                },
                {
                  "trigger": "retry",
                  "exit_code": 1,
                  "reused_sources": "claude"
                },
                {
                  "trigger": "retry",
                  "exit_code": 1,
                  "reused_sources": 42
                },
                {
                  "trigger": "retry",
                  "exit_code": 1,
                  "reused_sources": {"claude": "reused"}
                },
                {
                  "trigger": "retry",
                  "exit_code": 1,
                  "reused_sources": [1, "claude", true, "codex", null, ["nested"]],
                  "errors": ["codex: 超时"]
                },
                {
                  "trigger": "retry",
                  "exit_code": 0,
                  "reused_sources": []
                }
              ]
            },
            {
              "target": "2026-12-20",
              "status": "ok",
              "history": [
                {
                  "started_at": "2026-12-21T08:00:00+08:00",
                  "trigger": "scheduled",
                  "exit_code": 0,
                  "reused_sources": ["codex", "claude"]
                }
              ]
            }
          ]
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        let history = try #require(state.records.first?.history)
        #expect(history.count == 8)

        #expect(history[0].reused_sources == ["claude"])
        #expect(history[0].trigger == "retry")
        #expect(history[0].exit_code == 1)
        #expect(history[0].errors == ["codex: 超时"])

        #expect(history[1].reused_sources == nil)
        #expect(history[1].trigger == "catchup")
        #expect(history[1].exit_code == 1)

        #expect(history[2].reused_sources == nil)
        #expect(history[2].exit_code == 0)

        #expect(history[3].reused_sources == nil)
        #expect(history[3].exit_code == 1)

        #expect(history[4].reused_sources == nil)
        #expect(history[5].reused_sources == nil)

        #expect(history[6].reused_sources == ["claude", "codex"])
        #expect(history[6].exit_code == 1)
        #expect(history[6].errors == ["codex: 超时"])

        #expect(history[7].reused_sources == [])
        #expect(history[7].exit_code == 0)

        let second = try #require(state.records.last?.history?.first)
        #expect(second.reused_sources == ["codex", "claude"])

        // 兼容原有成员构造方式（自定义 init(from:) 放在 extension）。
        let constructed = ScheduleAttempt(
            started_at: nil,
            finished_at: nil,
            trigger: "retry",
            exit_code: 0,
            errors: nil,
            digest_status: nil,
            compile_status: nil,
            reused_sources: ["claude"]
        )
        #expect(constructed.reused_sources == ["claude"])

        // 旧 state / 旧 attempt 缺字段仍可正常解析。
        let legacy = try #require(ScheduleCLI.parseStatus(Data("""
        {"configured": true, "records": [{"target": "2026-12-01", "history": [{"trigger": "scheduled", "exit_code": 0}]}]}
        """.utf8)))
        #expect(legacy.records.first?.history?.first?.reused_sources == nil)
        #expect(legacy.records.first?.history?.first?.trigger == "scheduled")
    }

    @Test func retryArgumentsDefaultReuseAndFreshFlag() {
        #expect(ScheduleCLI.retryArguments(target: "2026-12-19") == ["schedule", "retry", "2026-12-19"])
        #expect(ScheduleCLI.retryArguments(target: "2026-12-19", fresh: false) == ["schedule", "retry", "2026-12-19"])
        #expect(ScheduleCLI.retryArguments(target: "2026-12-19", fresh: true) == [
            "schedule", "retry", "2026-12-19", "--fresh",
        ])
        #expect(!ScheduleCLI.retryArguments(target: "2026-12-19").contains("--fresh"))
    }

    @Test func freshRetryVersionGateAndDisabledStates() {
        #expect(!ScheduleRetryUI.isFreshRetrySupported(cliVersion: "2.0.5"))
        #expect(!ScheduleRetryUI.isFreshRetrySupported(cliVersion: "1.9.9"))
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: "2.0.6"))
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: "v2.0.6"))
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: "2.0.6-rc1"))
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: "2.1.0"))
        // 版本未知 / 无法解析时允许尝试。
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: nil))
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: "unknown"))
        #expect(ScheduleRetryUI.isFreshRetrySupported(cliVersion: ""))

        #expect(ScheduleRetryUI.freshRetryHelp(cliVersion: "2.0.5") == "当前 sift CLI 版本较旧，请更新后使用强制全新重跑")
        #expect(ScheduleRetryUI.freshRetryHelp(cliVersion: "2.1.0").contains("重新生成所有来源"))
        #expect(ScheduleRetryUI.freshRetryHelp(cliVersion: nil).contains("重新生成所有来源"))

        #expect(ScheduleRetryUI.canStartFreshRetry(
            isRunning: false, hasBinary: true, isCheckingPreflight: false, cliVersion: "2.1.0"
        ))
        #expect(!ScheduleRetryUI.canStartFreshRetry(
            isRunning: true, hasBinary: true, isCheckingPreflight: false, cliVersion: "2.1.0"
        ))
        #expect(!ScheduleRetryUI.canStartFreshRetry(
            isRunning: false, hasBinary: false, isCheckingPreflight: false, cliVersion: "2.1.0"
        ))
        #expect(!ScheduleRetryUI.canStartFreshRetry(
            isRunning: false, hasBinary: true, isCheckingPreflight: true, cliVersion: "2.1.0"
        ))
        #expect(!ScheduleRetryUI.canStartFreshRetry(
            isRunning: false, hasBinary: true, isCheckingPreflight: false, cliVersion: "2.0.5"
        ))
        // 未知版本允许尝试。
        #expect(ScheduleRetryUI.canStartFreshRetry(
            isRunning: false, hasBinary: true, isCheckingPreflight: false, cliVersion: nil
        ))
    }

    @Test func unsupportedFreshCLIDetectionMatchesExitCodeTwoAndArgparseFeatures() {
        #expect(ScheduleRetryUI.isUnsupportedFreshCLI(
            exitCode: 2,
            stderr: "usage: sift schedule retry ...\nsift: error: unrecognized arguments: --fresh\n"
        ))
        #expect(ScheduleRetryUI.isUnsupportedFreshCLI(
            exitCode: 2,
            stdout: "usage: sift schedule retry [--fresh]",
            stderr: "sift: error: unrecognized arguments: --fresh"
        ))
        #expect(ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 2, output: "unrecognized arguments: --fresh"))
        #expect(ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 2, output: "error: argument --fresh: invalid choice"))
        #expect(ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 2, output: "Usage: sift ...\n"))
        #expect(!ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 1, output: "unrecognized arguments: --fresh"))
        #expect(!ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 2, output: "Error: codex 超时"))
        #expect(!ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 2, output: ""))
        #expect(!ScheduleRetryUI.isUnsupportedFreshCLI(exitCode: 0, output: "ok"))
    }

    @Test func attemptRowReuseLabelPreservesOrderAndHidesEmptyOrMissing() throws {
        #expect(ScheduleRetryUI.attemptReuseLabel(["claude", "codex"]) == "复用 claude、codex")
        #expect(ScheduleRetryUI.attemptReuseLabel(["codex", "claude"]) == "复用 codex、claude")
        #expect(ScheduleRetryUI.attemptReuseLabel(["claude"]) == "复用 claude")
        #expect(ScheduleRetryUI.attemptReuseLabel(nil) == nil)
        #expect(ScheduleRetryUI.attemptReuseLabel([]) == nil)
        #expect(ScheduleRetryUI.attemptReuseLabel([""]) == nil)

        let withReuse = ScheduleRetryUI.attemptRowText(
            index: 2,
            when: "2026-12-20 08:15:00",
            finish: "2026-12-20 08:16:00",
            trigger: "自动重试",
            outcome: "codex: 超时",
            reusedSources: ["claude", "codex"]
        )
        #expect(withReuse == "第 2 次 · 2026-12-20 08:15:00 ～ 2026-12-20 08:16:00 · 自动重试 · codex: 超时 · 复用 claude、codex")
        #expect(withReuse.contains("复用 claude、codex"))

        let empty = ScheduleRetryUI.attemptRowText(
            index: 1, when: "a", finish: "b", trigger: "到点执行", outcome: "失败", reusedSources: []
        )
        #expect(empty == "第 1 次 · a ～ b · 到点执行 · 失败")
        #expect(!empty.contains("复用"))
        #expect(!empty.contains("全部"))

        let missing = ScheduleRetryUI.attemptRowText(
            index: 1, when: "a", finish: "b", trigger: "到点执行", outcome: "失败", reusedSources: nil
        )
        #expect(missing == empty)
        #expect(!missing.contains("复用"))

        // 多次 attempt 各自标注互不串用。
        let attempts = [
            ScheduleAttempt(started_at: nil, finished_at: nil, trigger: "catchup", exit_code: 1,
                            errors: ["codex: 超时"], digest_status: nil, compile_status: nil,
                            reused_sources: ["claude"]),
            ScheduleAttempt(started_at: nil, finished_at: nil, trigger: "retry", exit_code: 0,
                            errors: nil, digest_status: nil, compile_status: nil,
                            reused_sources: []),
            ScheduleAttempt(started_at: nil, finished_at: nil, trigger: "retry", exit_code: 1,
                            errors: ["codex: 超时"], digest_status: nil, compile_status: nil,
                            reused_sources: ["codex"]),
        ]
        let labels = attempts.map { ScheduleRetryUI.attemptReuseLabel($0.reused_sources) }
        #expect(labels[0] == "复用 claude")
        #expect(labels[1] == nil)
        #expect(labels[2] == "复用 codex")
    }

    @Test func lastRunReusedSummaryOnlyDerivesFromReusedSources() throws {
        var last = ScheduleLastRun(
            version: 1,
            started_at: nil,
            finished_at: nil,
            date: "2026-12-21",
            target: "today",
            trigger: "now",
            trigger_label: nil,
            exit_code: 1,
            sources: ["claude": "reused", "codex": "failed"],
            digest_status: nil,
            compile_status: nil,
            errors: nil,
            conflicts: nil
        )
        #expect(ScheduleRetryUI.lastRunReusedSources(last) == ["claude"])
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == "上次复用：claude")

        last.sources = ["codex": "reused", "claude": "reused", "gemini": "ok"]
        #expect(ScheduleRetryUI.lastRunReusedSources(last) == ["claude", "codex"])
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == "上次复用：claude、codex")

        last.sources = ["claude": "ok", "codex": "failed"]
        #expect(ScheduleRetryUI.lastRunReusedSources(last).isEmpty)
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == nil)

        last.sources = [:]
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == nil)

        last.sources = nil
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == nil)
        #expect(ScheduleRetryUI.lastRunReusedLabel(nil) == nil)

        // 异常 / 未归一化状态值不推断为 reused。
        last.sources = ["claude": "REUSED", "codex": "", "gemini": "skipped"]
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == nil)

        // 从 JSON 解析后的 last_run 同样只从 reused 派生。
        let json = """
        {
          "configured": true,
          "last_run": {"exit_code": 1, "sources": {"codex": "reused", "claude": "failed"}}
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(ScheduleRetryUI.lastRunReusedLabel(state.lastRun) == "上次复用：codex")
    }

    @Test func freshRetryConfirmationMessageAndAccessibilityLabels() throws {
        let message = ScheduleRetryUI.freshRetryMessage(
            target: "2026-12-21",
            reusedSources: ["claude", "codex"]
        )
        #expect(message.contains("重新生成所有来源的总结"))
        #expect(message.contains("重新调用 agent / 模型"))
        #expect(message.contains("耗时与额度高于默认复用"))
        #expect(message.contains("自动重试仍复用已成功来源"))
        #expect(message.contains("上次复用来源：claude、codex"))
        #expect(message.contains("2026-12-21"))

        let noKnown = ScheduleRetryUI.freshRetryMessage(target: "2026-12-21", reusedSources: [])
        #expect(noKnown.contains("耗时与额度高于默认复用"))
        #expect(!noKnown.contains("上次复用来源"))

        let confirmation = ScheduleFreshRetryConfirmation(target: "2026-12-21", reusedSources: ["claude"])
        #expect(confirmation.alertTitle.contains("2026-12-21"))
        #expect(confirmation.confirmLabel == "仍要全新重跑")
        #expect(confirmation.message.contains("上次复用来源：claude"))

        #expect(ScheduleRetryUI.defaultReuseAccessibilityLabel.contains("默认复用"))
        #expect(ScheduleRetryUI.forceFreshAccessibilityLabel.contains("重新调用所有来源"))
        #expect(ScheduleRetryUI.defaultReuseAccessibilityLabel != ScheduleRetryUI.forceFreshAccessibilityLabel)
        #expect(ScheduleRetryUI.forceFreshEntryTitle == "强制全新重跑…")
        #expect(ScheduleRetryUI.freshRetryHelp(cliVersion: "2.0.5").contains("更新"))
    }

    @Test func blankReusedSourcesAreTrimmedAndFiltered() throws {
        // attempt 标注：trim 并过滤空串 / 纯空白，保留原顺序。
        #expect(ScheduleRetryUI.attemptReuseLabel([" claude ", "", "   ", "codex\t"]) == "复用 claude、codex")
        #expect(ScheduleRetryUI.attemptReuseLabel(["", "  ", "\n"]) == nil)
        #expect(ScheduleRetryUI.cleanedSourceNames([" claude", "claude ", "  ", "codex"]) == ["claude", "codex"])

        let row = ScheduleRetryUI.attemptRowText(
            index: 1,
            when: "a",
            finish: "b",
            trigger: "重试",
            outcome: "失败",
            reusedSources: ["  ", " gemini "]
        )
        #expect(row == "第 1 次 · a ～ b · 重试 · 失败 · 复用 gemini")

        let blankRow = ScheduleRetryUI.attemptRowText(
            index: 1, when: "a", finish: "b", trigger: "重试", outcome: "失败", reusedSources: [" ", ""]
        )
        #expect(blankRow == "第 1 次 · a ～ b · 重试 · 失败")
        #expect(!blankRow.contains("复用"))

        // 最近一次执行摘要：key trim 后过滤空白并排序。
        var last = ScheduleLastRun()
        last.sources = [" claude ": "reused", "   ": "reused", "codex": "reused", "gemini": "failed"]
        #expect(ScheduleRetryUI.lastRunReusedSources(last) == ["claude", "codex"])
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == "上次复用：claude、codex")

        last.sources = ["   ": "reused", "\t": "reused"]
        #expect(ScheduleRetryUI.lastRunReusedSources(last).isEmpty)
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == nil)

        // 确认文案：trim 并过滤空白来源，全空白时不出现「上次复用来源」。
        let message = ScheduleRetryUI.freshRetryMessage(
            target: "2026-12-21",
            reusedSources: [" claude ", "", "  ", "codex"]
        )
        #expect(message.contains("上次复用来源：claude、codex。"))
        #expect(!message.contains("上次复用来源：、"))

        let blankMessage = ScheduleRetryUI.freshRetryMessage(
            target: "2026-12-21",
            reusedSources: [" ", ""]
        )
        #expect(!blankMessage.contains("上次复用来源"))
        #expect(blankMessage.contains("目标日期：2026-12-21。"))
    }

    @Test func freshRetryConfirmationShowsExpectedSourcesAndSuccessReuseSummary() throws {
        // 确认文案：显示预计重新调用的来源数量 / 列表，trim 过滤空白并保序去重。
        let message = ScheduleRetryUI.freshRetryMessage(
            target: "2026-12-21",
            reusedSources: ["claude"],
            expectedSources: [" codex ", "", "claude", "codex"]
        )
        #expect(message.contains("预计重新调用 2 个来源：codex、claude。"))
        #expect(message.contains("上次复用来源：claude。"))

        let noExpected = ScheduleRetryUI.freshRetryMessage(
            target: "2026-12-21", reusedSources: [], expectedSources: [" ", ""]
        )
        #expect(!noExpected.contains("预计重新调用"))
        #expect(!noExpected.contains("上次复用来源"))

        let confirmation = ScheduleFreshRetryConfirmation(
            target: "2026-12-21",
            reusedSources: ["claude"],
            expectedSources: ["claude", "codex"]
        )
        #expect(confirmation.expectedSources == ["claude", "codex"])
        #expect(confirmation.message.contains("预计重新调用 2 个来源：claude、codex。"))

        // 成功记录单条 attempt 未展开时，用最新 attempt 的 reused_sources 展示复用摘要。
        let successHistory = [
            ScheduleAttempt(
                started_at: nil, finished_at: nil, trigger: "retry", exit_code: 0,
                errors: nil, digest_status: nil, compile_status: nil,
                reused_sources: [" claude ", "", "codex"]
            )
        ]
        #expect(ScheduleRetryUI.latestAttemptReuseLabel(successHistory) == "复用 claude、codex")
        #expect(ScheduleRetryUI.latestAttemptReuseLabel([]) == nil)
        #expect(ScheduleRetryUI.latestAttemptReuseLabel(nil) == nil)
        let freshSuccess = [
            ScheduleAttempt(
                started_at: nil, finished_at: nil, trigger: "retry", exit_code: 0,
                errors: nil, digest_status: nil, compile_status: nil,
                reused_sources: []
            )
        ]
        #expect(ScheduleRetryUI.latestAttemptReuseLabel(freshSuccess) == nil)

        // 新后端 last_run 直接输出 reused_sources；显式字段优先，
        // 旧 state 缺字段时继续从 sources 的 reused 派生；成功记录也展示「上次复用」。
        var last = ScheduleLastRun()
        last.exit_code = 0
        last.reused_sources = [" codex ", "claude", ""]
        last.sources = ["gemini": "reused"]
        #expect(ScheduleRetryUI.lastRunReusedSources(last) == ["claude", "codex"])
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == "上次复用：claude、codex")

        last.reused_sources = []
        #expect(ScheduleRetryUI.lastRunReusedSources(last).isEmpty)
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == nil)

        last.reused_sources = nil
        last.sources = ["claude": "reused", "codex": "ok"]
        #expect(ScheduleRetryUI.lastRunReusedLabel(last) == "上次复用：claude")

        let json = """
        {
          "configured": true,
          "last_run": {
            "exit_code": 0,
            "sources": {"claude": "reused", "codex": "ok"},
            "reused_sources": ["claude"]
          }
        }
        """
        let state = try #require(ScheduleCLI.parseStatus(Data(json.utf8)))
        #expect(state.lastRun?.reused_sources == ["claude"])
        #expect(ScheduleRetryUI.lastRunReusedLabel(state.lastRun) == "上次复用：claude")
    }
}
