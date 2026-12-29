import Foundation
import Testing
@testable import ChatSift

@Suite("hook 运行记录解析与展示")
struct HookStatusTests {
    private func makeTempDir(_ label: String) throws -> URL {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftHookStatus-\(label)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        return root
    }

    @Test func loadsNormalEntriesAndIgnoresUnknownFields() throws {
        let root = try makeTempDir("normal")
        defer { try? FileManager.default.removeItem(at: root) }
        let url = root.appendingPathComponent("hook-status.json")
        let json = """
        {
          "version": 1,
          "entries": [
            {"at": "2026-12-29T16:40:12+08:00", "source": "claude", "result": "written", "day": "2026-12-29", "project": "3f9a1c2e", "extra": "ignored"},
            {"at": "2026-12-29T16:41:00+08:00", "source": "codex", "result": "skipped_not_summary"}
          ]
        }
        """
        try json.write(to: url, atomically: true, encoding: .utf8)
        let before = try Data(contentsOf: url)

        let status = HookStatusStore.load(url: url)
        #expect(!status.corrupt)
        #expect(status.version == 1)
        #expect(status.entries.count == 2)
        #expect(status.entries[0].source == "claude")
        #expect(status.entries[0].result == "written")
        #expect(status.entries[0].resultLabel == "已写入")
        #expect(status.entries[0].day == "2026-12-29")
        #expect(status.entries[0].project == "3f9a1c2e")
        #expect(status.entries[1].day == nil)
        #expect(status.entries[1].project == nil)
        #expect(try Data(contentsOf: url) == before)
    }

    @Test func missingFileIsEmptyAndNotCorrupt() throws {
        let root = try makeTempDir("missing")
        defer { try? FileManager.default.removeItem(at: root) }
        let status = HookStatusStore.load(url: root.appendingPathComponent("hook-status.json"))
        #expect(status == HookStatus(version: 1, entries: [], corrupt: false))
    }

    @Test func corruptFilesReturnEmptyWithFlag() throws {
        let root = try makeTempDir("corrupt")
        defer { try? FileManager.default.removeItem(at: root) }
        let url = root.appendingPathComponent("hook-status.json")
        let cases = [
            "{bad json",
            "[]",
            #"{"version": 2, "entries": []}"#,
            #"{"version": 1, "entries": {}}"#,
            #"{"version": 1, "entries": [{"source": "claude", "result": "written"}]}"#,
            #"{"version": 1, "entries": [{"at": "2026-12-29T16:40:12+08:00", "source": "claude", "result": "unknown_result"}]}"#
        ]
        for content in cases {
            try content.write(to: url, atomically: true, encoding: .utf8)
            let status = HookStatusStore.load(url: url)
            #expect(status.corrupt)
            #expect(status.entries.isEmpty)
        }
    }

    @Test func unknownSourceNormalizesToUnknown() throws {
        let root = try makeTempDir("source")
        defer { try? FileManager.default.removeItem(at: root) }
        let url = root.appendingPathComponent("hook-status.json")
        let json = """
        {"version": 1, "entries": [
          {"at": "2026-12-29T16:40:12+08:00", "source": "other-agent", "result": "error"}
        ]}
        """
        try json.write(to: url, atomically: true, encoding: .utf8)
        let status = HookStatusStore.load(url: url)
        #expect(!status.corrupt)
        #expect(status.entries.first?.source == "unknown")
    }

    @Test func resultLabelsMatchPython() {
        let expected: [(String, String)] = [
            ("written", "已写入"),
            ("skipped_internal", "内部跳过"),
            ("skipped_no_text", "无文本"),
            ("skipped_not_summary", "非总结"),
            ("skipped_excluded", "排除跳过"),
            ("skipped_invalid_config", "配置无效"),
            ("failed_write", "写入失败"),
            ("error", "异常")
        ]
        #expect(expected.count == HookStatus.resultLabels.count)
        for (key, label) in expected {
            #expect(HookStatus.resultLabel(key) == label)
        }
        #expect(HookStatus.resultLabel("other") == "other")
    }

    @Test func presentationCaptionAndWarnPredicate() throws {
        let now = try #require(HookStatus.parseDate("2026-12-29T16:40:12+08:00"))
        #expect(HookActivityPresentation.caption(for: nil, now: now) == "尚无触发记录")
        #expect(!HookActivityPresentation.isFailure(nil))

        let written = HookActivity(
            at: "2026-12-29T16:39:12+08:00",
            result: "written",
            resultLabel: "已写入",
            recentCount: 2
        )
        #expect(HookActivityPresentation.caption(for: written, now: now) == "最近触发：1 分钟前 · 已写入")
        #expect(!HookActivityPresentation.isFailure(written))

        let failed = HookActivity(
            at: "2026-12-29T16:40:12+08:00",
            result: "failed_write",
            resultLabel: "写入失败",
            recentCount: 1
        )
        #expect(HookActivityPresentation.caption(for: failed, now: now) == "最近触发：刚刚 · 写入失败")
        #expect(HookActivityPresentation.isFailure(failed))
        #expect(HookActivityPresentation.caption(for: failed, now: now.addingTimeInterval(7200))
            == "最近触发：2 小时前 · 写入失败")

        let errored = HookActivity(
            at: "2026-12-29T16:40:12+08:00",
            result: "error",
            resultLabel: "异常",
            recentCount: 1
        )
        #expect(HookActivityPresentation.isFailure(errored))

        let oldAt = ISO8601DateFormatter().string(from: now.addingTimeInterval(-4 * 86400))
        let old = HookActivity(at: oldAt, result: "skipped_no_text", resultLabel: "无文本", recentCount: 1)
        let caption = HookActivityPresentation.caption(for: old, now: now)
        #expect(caption.hasPrefix("最近触发："))
        #expect(caption.hasSuffix("· 无文本"))
        #expect(caption.range(of: #"\d{4}-\d{2}-\d{2} \d{2}:\d{2}"#, options: .regularExpression) != nil)
        #expect(!HookActivityPresentation.isStale(old, now: now))

        let stale = HookActivity(
            at: "2026-12-20T16:40:12+08:00",
            result: "written",
            resultLabel: "已写入",
            recentCount: 1
        )
        #expect(HookActivityPresentation.isStale(stale, now: now))
        let staleCaption = HookActivityPresentation.caption(for: stale, now: now)
        #expect(staleCaption.hasPrefix("最近触发："))
        #expect(staleCaption.hasSuffix("· 已写入 · 超过 7 天未触发"))
    }

    @Test func distributionOmitsZeroCountsAndKeepsFixedOrder() {
        let entries = [
            HookEntry(at: "2026-12-29T16:40:12+08:00", source: "claude", result: "error", day: nil, project: nil),
            HookEntry(at: "2026-12-29T16:41:12+08:00", source: "claude", result: "written", day: "2026-12-29", project: nil),
            HookEntry(at: "2026-12-29T16:42:12+08:00", source: "codex", result: "written", day: "2026-12-29", project: nil),
            HookEntry(at: "2026-12-29T16:43:12+08:00", source: "codex", result: "skipped_not_summary", day: nil, project: nil)
        ]
        let status = HookStatus(entries: entries)
        let distribution = status.distribution
        #expect(distribution.map(\.result) == ["written", "skipped_not_summary", "error"])
        #expect(distribution.map(\.count) == [2, 1, 1])
        #expect(distribution.map(\.label) == ["已写入", "非总结", "异常"])
        #expect(HookSummaryPresentation.caption(for: status) == "最近 4 条：已写入 2 · 非总结 1 · 异常 1")
    }

    @Test func summaryCaptionHandlesEmptyCorruptAndStale() throws {
        let empty = HookStatus()
        #expect(HookSummaryPresentation.caption(for: empty) == "暂无 hook 触发记录")
        let corrupt = HookStatus(entries: [], corrupt: true)
        #expect(HookSummaryPresentation.caption(for: corrupt)
            == "运行记录文件无法解析，可用 sift hook-status --clear 重建")
        #expect(HookSummaryPresentation.staleNotice(for: corrupt) == nil)

        let latest = HookEntry(at: "2026-12-29T16:40:12+08:00", source: "claude", result: "written", day: nil, project: nil)
        let fresh = HookStatus(entries: [latest])
        let now = try #require(HookStatus.parseDate("2026-12-29T18:00:00+08:00"))
        #expect(HookSummaryPresentation.staleNotice(for: fresh, now: now) == nil)
        let later = now.addingTimeInterval(8 * 86400)
        let notice = try #require(HookSummaryPresentation.staleNotice(for: fresh, now: later))
        #expect(notice.contains("超过 7 天"))
        #expect(notice.contains("hook 可能未生效"))
        let partial = HookStatus(entries: [latest], corrupt: true)
        #expect(HookSummaryPresentation.caption(for: partial)
            == "最近 1 条：已写入 1 · 有无法解析的记录")
    }
}

@MainActor
struct HookStatusClearModelTests {
    @Test func clearHookStatusInvokesCLI() throws {
        let suite = "ChatSiftHookStatusClearTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
        defer { defaults.removePersistentDomain(forName: suite) }

        let model = AppModel(defaults: defaults)
        var calls: [[String]] = []
        model.runProcessLauncher = { _, arguments, _, _, _ in
            calls.append(arguments)
        }
        model.clearHookStatus()
        #expect(calls == [["hook-status", "--clear"]])
        #expect(model.runningTask == "清空 hook 运行记录")
    }
}
