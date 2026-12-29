import Darwin
import Foundation
import Testing
@testable import ChatSift

@Suite("总结页覆盖与缺失来源")
@MainActor
struct SummaryCoverageTests {
    private enum Layout {
        case sessions
        case legacy
    }

    private struct TempVault {
        let root: URL
        let knowledge: URL
        let sessions: URL

        init(createSessions: Bool = true) throws {
            root = FileManager.default.temporaryDirectory
                .appendingPathComponent("ChatSiftCoverageVault-\(UUID().uuidString)", isDirectory: true)
            knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
            sessions = knowledge.appendingPathComponent("raw/sessions", isDirectory: true)
            try FileManager.default.createDirectory(at: knowledge, withIntermediateDirectories: true)
            if createSessions {
                try FileManager.default.createDirectory(at: sessions, withIntermediateDirectories: true)
            }
        }

        var env: [String: String] { ["SIFT_HOME": root.path] }

        @discardableResult
        func write(_ day: String, _ source: String, bytes: Int = 16, layout: Layout = .sessions) throws -> URL {
            let base: URL
            switch layout {
            case .sessions:
                base = sessions
            case .legacy:
                base = knowledge.appendingPathComponent("Daily", isDirectory: true)
            }
            let dir = base.appendingPathComponent(day, isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let url = dir.appendingPathComponent("\(source).md")
            let data = bytes > 0 ? Data(repeating: 0x61, count: bytes) : Data()
            try data.write(to: url)
            return url
        }

        func writeFile(_ relativePath: String, bytes: Int = 8) throws -> URL {
            let url = knowledge.appendingPathComponent(relativePath)
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try Data(repeating: 0x62, count: bytes).write(to: url)
            return url
        }

        func remove() {
            try? FileManager.default.removeItem(at: root)
        }
    }

    private final class LaunchBox: @unchecked Sendable {
        var calls: [[String]] = []
        var hold = false
        var pendingExit: ((Int32) -> Void)?
        var pendingOutput: ((String) -> Void)?
    }

    private final class LoaderLog: @unchecked Sendable {
        private let lock = NSLock()
        private var recorded: [String] = []

        func record(_ day: String) {
            lock.lock()
            recorded.append(day)
            lock.unlock()
        }

        var days: [String] {
            lock.lock()
            defer { lock.unlock() }
            return recorded
        }

        var count: Int { days.count }
    }

    private final class SlowLoader: @unchecked Sendable {
        private let lock = NSLock()
        private var recorded: [String] = []
        let slowDay: String
        let started = DispatchSemaphore(value: 0)
        let release = DispatchSemaphore(value: 0)

        init(slowDay: String) {
            self.slowDay = slowDay
        }

        var days: [String] {
            lock.lock()
            defer { lock.unlock() }
            return recorded
        }

        func load(day: String) -> SummaryCoverageLoad {
            lock.lock()
            recorded.append(day)
            lock.unlock()
            if day == slowDay {
                started.signal()
                release.wait()
                let info = NoteInfo(
                    url: URL(fileURLWithPath: "/tmp/\(day)/claude.md"),
                    modified: Date(),
                    bytes: 12,
                    day: day
                )
                return .loaded(SummaryDayCoverage(day: day, notes: [.claude: info]))
            }
            return .loaded(SummaryDayCoverage(day: day))
        }
    }

    private struct ModelHarness {
        let model: AppModel
        let defaults: UserDefaults
        let suite: String
        let box: LaunchBox
        let tempHome: URL?

        func cleanup() {
            defaults.removePersistentDomain(forName: suite)
            if let tempHome {
                try? FileManager.default.removeItem(at: tempHome)
            }
        }
    }

    private func makeModel(
        vault: TempVault? = nil,
        defaultSources: [String]? = nil,
        loader: @escaping (String, [String: String]) -> SummaryCoverageLoad
    ) throws -> ModelHarness {
        let suite = "ChatSiftCoverageTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defaults.set("/usr/bin/true", forKey: "siftBinaryPath")
        if let defaultSources {
            defaults.set(defaultSources, forKey: "defaultSources")
        }
        var tempHome: URL?
        if let vault {
            defaults.set(vault.root.path, forKey: "siftHomeOverride")
        } else {
            let url = FileManager.default.temporaryDirectory
                .appendingPathComponent("ChatSiftCoverageHome-\(UUID().uuidString)", isDirectory: true)
            try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
            defaults.set(url.path, forKey: "siftHomeOverride")
            tempHome = url
        }
        let sender = RecordingNotificationSender()
        let authorizer = FakeNotificationAuthorizer(status: .authorized)
        let coordinator = NotificationCoordinator(
            sender: sender,
            authorizer: authorizer,
            defaults: defaults,
            isEnabled: true,
            preferenceFileURL: nil
        )
        let model = AppModel(
            defaults: defaults,
            notificationCoordinator: coordinator,
            summaryCoverageLoader: loader
        )
        let box = LaunchBox()
        model.runProcessLauncher = { _, arguments, _, onOutput, onExit in
            box.calls.append(arguments)
            if box.hold {
                box.pendingExit = onExit
                box.pendingOutput = onOutput
            } else {
                DispatchQueue.main.async { onExit(0) }
            }
        }
        return ModelHarness(
            model: model,
            defaults: defaults,
            suite: suite,
            box: box,
            tempHome: tempHome
        )
    }

    private func date(forDay day: String) throws -> Date {
        try #require(SiftDate.dayFormatter.date(from: day))
    }

    private func samePath(_ a: URL?, _ b: URL) -> Bool {
        guard let a else { return false }
        return a.resolvingSymlinksInPath().standardizedFileURL.path
            == b.resolvingSymlinksInPath().standardizedFileURL.path
    }

    private func waitUntil(_ condition: @escaping () -> Bool, attempts: Int = 2000) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        Issue.record("等待条件超时")
    }

    private func waitSemaphore(_ semaphore: DispatchSemaphore, timeout: DispatchTime) -> DispatchTimeoutResult {
        semaphore.wait(timeout: timeout)
    }

    private func treeState(_ root: URL) -> [String: String] {
        let fm = FileManager.default
        guard let enumerator = fm.enumerator(
            at: root,
            includingPropertiesForKeys: [.isRegularFileKey, .fileSizeKey, .contentModificationDateKey]
        ) else { return [:] }
        var state: [String: String] = [:]
        for case let url as URL in enumerator {
            let values = try? url.resourceValues(forKeys: [.isRegularFileKey])
            guard values?.isRegularFile == true else { continue }
            let attrs = try? fm.attributesOfItem(atPath: url.path)
            let size = (attrs?[.size] as? NSNumber)?.intValue ?? -1
            let mtime = (attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? -1
            let bytes = (try? Data(contentsOf: url))?.base64EncodedString() ?? ""
            let key = url.path.replacingOccurrences(of: root.path, with: "")
            state[key] = "\(size)|\(mtime)|\(bytes)"
        }
        return state
    }

    private func allRuleTexts() -> [String] {
        let note = NoteInfo(
            url: URL(fileURLWithPath: "/tmp/2026-12-25/claude.md"),
            modified: Date(),
            bytes: 12,
            day: "2026-12-25"
        )
        let partial = SummaryDayCoverage(day: "2026-12-25", notes: [.claude: note])
        let full = SummaryDayCoverage(day: "2026-12-25", notes: [
            .claude: note, .codex: note, .opencode: note, .gemini: note, .antigravity: note,
        ])
        var texts: [String] = []
        for load in [SummaryCoverageLoad.loading, .unavailable, .loaded(partial), .loaded(full)] {
            for source in AgentSource.allCases {
                texts.append(SummaryCoverageRules.statusText(for: load, source: source))
            }
            texts.append(SummaryCoverageRules.missingButtonTitle(load: load))
            texts.append(SummaryCoverageRules.missingButtonHelp(load: load, selectedDayRunning: false))
            texts.append(SummaryCoverageRules.missingButtonHelp(load: load, selectedDayRunning: true))
            if let reason = SummaryCoverageRules.missingButtonDisabledReason(load: load, selectedDayRunning: false) {
                texts.append(reason)
            }
            if let reason = SummaryCoverageRules.missingButtonDisabledReason(load: load, selectedDayRunning: true) {
                texts.append(reason)
            }
            texts.append(SummaryCoverageRules.dayStatus(
                load: load,
                day: "2026-12-25",
                today: "2026-12-25",
                selection: [.claude, .codex],
                selectedDayRunning: false
            ))
            texts.append(SummaryCoverageRules.dayStatus(
                load: load,
                day: "2026-12-24",
                today: "2026-12-25",
                selection: [.claude],
                selectedDayRunning: true
            ))
        }
        for source in AgentSource.allCases {
            texts.append(SummaryCoverageRules.openAccessibilityLabel(source: source, day: "2026-12-25"))
        }
        texts.append(SummaryCoverageRules.openButtonTitle)
        texts.append(SummaryCoverageRules.runningNotice)
        texts.append(SummaryCoverageRules.calendarAccessibilityLabel(day: "2026-12-25", hasCoverage: true))
        texts.append(SummaryCoverageRules.calendarAccessibilityLabel(day: "2026-12-25", hasCoverage: false))
        texts.append(SummaryCoverageRules.missingButtonTitle(missingCount: 3))
        texts.append(SummaryCoverageRules.missingButtonTitle(missingCount: 0))
        texts.append(SummaryCoverageRules.refreshButtonTitle)
        texts.append(SummaryCoverageRules.refreshButtonHelp)
        texts.append(SummaryCoverageRules.autoRefreshCaption)
        texts.append(SummaryCoverageRules.missingRunButtonTitle)
        texts.append(SummaryCoverageRules.defaultOnlyToggleTitle)
        texts.append(SummaryCoverageRules.missingRunConfirmationMessage(missing: [.codex, .opencode]))
        texts.append(SummaryCoverageRules.missingScopeCaption(defaultSources: [.claude], onlyDefaults: true))
        texts.append(SummaryCoverageRules.missingScopeCaption(defaultSources: [.claude], onlyDefaults: false))
        texts.append(SummaryCoverageRules.calendarAccessibilityLabel(day: "2026-12-25", load: .loaded(partial)))
        if let help = SummaryCoverageRules.calendarHelp(day: "2026-12-25", load: .loaded(partial)) {
            texts.append(help)
        }
        texts.append(SummaryCoverageRules.customSourceAccessibilityLabel(name: "custom", day: "2026-12-25"))
        texts.append(SummaryCoverageRules.customOpenAccessibilityLabel(name: "custom", day: "2026-12-25"))
        texts.append(SummaryCoverageRules.noteMetaText(for: note, characterCount: 7))
        texts.append(SummaryCoverageRules.noteMetaText(for: note, characterCount: nil))
        for load in [SummaryCoverageLoad.loading, .unavailable, .loaded(partial), .loaded(full)] {
            texts.append(SummaryCoverageRules.missingButtonHelp(
                load: load, selectedDayRunning: false,
                candidates: [.claude, .codex], onlyDefaults: true
            ))
            if let reason = SummaryCoverageRules.missingButtonDisabledReason(
                load: load, selectedDayRunning: false,
                candidates: [.claude, .codex], onlyDefaults: true
            ) {
                texts.append(reason)
            }
            for running in [false, true] {
                for anyRunning in [false, true] {
                    for hasBinary in [false, true] {
                        if let reason = SummaryCoverageRules.missingRunButtonDisabledReason(
                            load: load, selectedDayRunning: running,
                            anyRunning: anyRunning, hasBinary: hasBinary
                        ) {
                            texts.append(reason)
                        }
                        texts.append(SummaryCoverageRules.missingRunButtonHelp(
                            load: load, selectedDayRunning: running,
                            anyRunning: anyRunning, hasBinary: hasBinary
                        ))
                    }
                }
            }
        }
        return texts
    }

    // MARK: - FR-01 / FR-05 / FR-07 扫描

    @Test func fr01FixtureCoverageModelSelectionAndReadOnly() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day1 = "2026-12-20"
        let day2 = "2026-12-21"
        let day3 = "2026-12-22"
        let missingDay = "2026-12-05"
        let claudeURL = try vault.write(day1, "claude", bytes: 20)
        for source in AgentSource.allCases {
            try vault.write(day2, source.rawValue, bytes: 24)
        }
        try vault.write(day3, "claude", bytes: 0)
        try vault.write(day3, "custom", bytes: 30)

        let before = treeState(vault.root)

        let load1 = VaultScanner.summaryCoverage(day: day1, env: vault.env)
        let coverage1 = try #require(load1.coverage)
        #expect(coverage1.day == day1)
        #expect(coverage1.coveredCount == 1)
        #expect(coverage1.hasNote(.claude))
        #expect(samePath(coverage1.note(for: .claude)?.url, claudeURL))
        #expect(coverage1.note(for: .codex) == nil)
        #expect(coverage1.missingSources() == [.codex, .opencode, .gemini, .antigravity])
        #expect(coverage1.coveredDays() == [day1])

        let coverage2 = try #require(VaultScanner.summaryCoverage(day: day2, env: vault.env).coverage)
        #expect(coverage2.coveredCount == 5)
        #expect(coverage2.missingSources() == [])

        let coverage3 = try #require(VaultScanner.summaryCoverage(day: day3, env: vault.env).coverage)
        #expect(coverage3.coveredCount == 0)
        #expect(coverage3.missingSources() == [.claude, .codex, .opencode, .gemini, .antigravity])
        #expect(coverage3.note(for: .claude) == nil)

        let missingLoad = VaultScanner.summaryCoverage(day: missingDay, env: vault.env)
        let missingCoverage = try #require(missingLoad.coverage)
        #expect(missingCoverage.coveredCount == 0)
        #expect(missingCoverage.missingSources() == AgentSource.allCases)
        #expect(VaultScanner.summaryCoverage(day: day1, env: [:]) == .unavailable)
        #expect(VaultScanner.summaryCoverage(day: day1, env: ["SIFT_VAULT": vault.root.appendingPathComponent("nope").path]) == .unavailable)

        let batch = VaultScanner.summaryCoverages(
            days: [day1, day2, day3, missingDay, "../2026-12-25"],
            env: vault.env
        )
        #expect(batch.count == 4)
        #expect(SummaryCoverageRules.calendarCoveredDays(from: batch) == [day1, day2])

        // 既有 summaryNotes 口径不变：自定义来源仍被它返回，零字节被跳过。
        #expect(VaultScanner.summaryNotes(day: day1, env: vault.env).keys.sorted() == ["claude"])
        #expect(VaultScanner.summaryNotes(day: day3, env: vault.env).keys.sorted() == ["custom"])

        var loaderCalls = 0
        let harness = try makeModel(vault: vault, defaultSources: ["claude", "codex"], loader: { day, env in
            loaderCalls += 1
            return VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        let initialSelection = model.summarizeSelection
        let initialDefaults = model.defaultSources

        model.summarizeDate = try date(forDay: day1)
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        let modelCoverage1 = try #require(model.summaryCoverage.coverage)
        #expect(modelCoverage1.coveredCount == 1)
        #expect(modelCoverage1.missingSources() == [.codex, .opencode, .gemini, .antigravity])
        #expect(model.summarizeSelection == initialSelection)
        #expect(harness.box.calls.isEmpty)

        model.summarizeDate = try date(forDay: day2)
        try await waitUntil { model.summaryCoverage.coverage?.day == day2 }
        #expect(model.summaryCoverage.coverage?.coveredCount == 5)
        #expect(model.summarizeSelection == initialSelection)

        model.summarizeDate = try date(forDay: day3)
        try await waitUntil { model.summaryCoverage.coverage?.day == day3 }
        #expect(model.summaryCoverage.coverage?.coveredCount == 0)
        #expect(model.summarizeSelection == initialSelection)
        #expect(model.defaultSources == initialDefaults)
        #expect(loaderCalls >= 3)

        let after = treeState(vault.root)
        #expect(after == before)
        #expect(harness.box.calls.isEmpty)
    }

    @Test func fr07OldLayoutPriorityInvalidDatesIgnoredFilesAndUnreadable() throws {
        // 旧布局兜底
        let legacyVault = try TempVault(createSessions: false)
        defer { legacyVault.remove() }
        let legacyDay = "2026-12-10"
        let legacyURL = try legacyVault.write(legacyDay, "claude", bytes: 18, layout: .legacy)
        let legacyCoverage = try #require(VaultScanner.summaryCoverage(day: legacyDay, env: legacyVault.env).coverage)
        #expect(legacyCoverage.coveredCount == 1)
        #expect(samePath(legacyCoverage.note(for: .claude)?.url, legacyURL))
        #expect(VaultScanner.summaryNotes(day: legacyDay, env: legacyVault.env).keys.sorted() == ["claude"])

        // raw/sessions 存在时优先于 Daily
        let priorityVault = try TempVault()
        defer { priorityVault.remove() }
        let priorityDay = "2026-12-11"
        try priorityVault.write(priorityDay, "claude", bytes: 18, layout: .legacy)
        try priorityVault.write(priorityDay, "codex", bytes: 18, layout: .sessions)
        let priorityCoverage = try #require(VaultScanner.summaryCoverage(day: priorityDay, env: priorityVault.env).coverage)
        #expect(priorityCoverage.hasNote(.codex))
        #expect(!priorityCoverage.hasNote(.claude))
        #expect(priorityCoverage.coveredCount == 1)
        #expect(VaultScanner.summaryNotes(day: priorityDay, env: priorityVault.env).keys.sorted() == ["codex"])

        // 非法日期不拼路径、不扫描
        let invalidDays = ["", "../2026-12-25", "2026-12-25/..", "2026-02-30", "2026-13-01", "2026-2-5", "2026-12-25 "]
        for day in invalidDays {
            #expect(VaultScanner.summaryCoverage(day: day, env: priorityVault.env) == .unavailable)
        }
        #expect(VaultScanner.summaryCoverages(days: invalidDays, env: priorityVault.env).isEmpty)

        // 隐藏 / 非 md / 大写扩展名 / 自定义 / 零字节 / 畸形名称忽略
        let ignoredVault = try TempVault()
        defer { ignoredVault.remove() }
        let ignoredDay = "2026-12-12"
        _ = try ignoredVault.write(ignoredDay, ".claude", bytes: 10)
        _ = try ignoredVault.write(ignoredDay, "codex", bytes: 0)
        _ = try ignoredVault.write(ignoredDay, "custom", bytes: 10)
        _ = try ignoredVault.write(ignoredDay, "gemini", bytes: 10)
        let txtURL = ignoredVault.sessions.appendingPathComponent(ignoredDay).appendingPathComponent("claude.txt")
        try Data(repeating: 0x61, count: 10).write(to: txtURL)
        let upperURL = ignoredVault.sessions.appendingPathComponent(ignoredDay).appendingPathComponent("opencode.MD")
        try Data(repeating: 0x61, count: 10).write(to: upperURL)
        let malformedURL = ignoredVault.sessions.appendingPathComponent(ignoredDay).appendingPathComponent("坏 名称?.md")
        try Data(repeating: 0x61, count: 5).write(to: malformedURL)
        let ignoredCoverage = try #require(VaultScanner.summaryCoverage(day: ignoredDay, env: ignoredVault.env).coverage)
        #expect(ignoredCoverage.coveredCount == 1)
        #expect(ignoredCoverage.hasNote(.gemini))
        #expect(ignoredCoverage.missingSources() == [.claude, .codex, .opencode, .antigravity])

        // 不可读目录 → .unavailable（非 root 环境）
        if geteuid() != 0 {
            let unreadableVault = try TempVault()
            defer { unreadableVault.remove() }
            let blockedDay = "2026-12-13"
            let dir = unreadableVault.sessions.appendingPathComponent(blockedDay, isDirectory: true)
            _ = try unreadableVault.write(blockedDay, "claude", bytes: 10)
            try FileManager.default.setAttributes([.posixPermissions: 0o000], ofItemAtPath: dir.path)
            defer { try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: dir.path) }
            #expect(VaultScanner.summaryCoverage(day: blockedDay, env: unreadableVault.env) == .unavailable)
        }

        // 缺知识库根 / 空 env
        #expect(VaultScanner.summaryCoverage(day: legacyDay, env: [:]) == .unavailable)
        #expect(VaultScanner.summaryCoverage(day: legacyDay, env: ["SIFT_HOME": ""]) == .unavailable)
    }

    // MARK: - FR-02 / FR-04 / FR-08 文案、状态与打开

    @Test func fr02fr08RulesCopyAndAccessibility() {
        let note = NoteInfo(
            url: URL(fileURLWithPath: "/tmp/2026-12-25/claude.md"),
            modified: Date(),
            bytes: 12,
            day: "2026-12-25"
        )
        let partial = SummaryDayCoverage(day: "2026-12-25", notes: [.claude: note])
        #expect(SummaryCoverageRules.statusText(for: .loading, source: .claude) == "检查中…")
        #expect(SummaryCoverageRules.statusText(for: .unavailable, source: .claude) == "无法检查")
        #expect(SummaryCoverageRules.statusText(for: .loaded(partial), source: .claude) == "已有笔记")
        #expect(SummaryCoverageRules.statusText(for: .loaded(partial), source: .codex) == "暂无笔记")
        #expect(SummaryCoverageRules.statusText(for: .loading, source: .codex) != "暂无笔记")

        #expect(SummaryCoverageRules.missingButtonTitle(missingCount: 3) == "只选缺失来源（3）")
        #expect(SummaryCoverageRules.missingButtonTitle(missingCount: 0) == "只选缺失来源")
        let help = SummaryCoverageRules.missingButtonHelp(load: .loaded(partial), selectedDayRunning: false)
        #expect(help.contains("只勾选缺失的 4 个来源并替换当前勾选"))
        #expect(help.contains("不会自动运行"))
        #expect(help.contains("Codex"))
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: .loading, selectedDayRunning: false) != nil)
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: .unavailable, selectedDayRunning: false) != nil)
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: .loaded(partial), selectedDayRunning: false) == nil)
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: .loaded(partial), selectedDayRunning: true) != nil)
        let full = SummaryDayCoverage(day: "2026-12-25", notes: [
            .claude: note, .codex: note, .opencode: note, .gemini: note, .antigravity: note,
        ])
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: .loaded(full), selectedDayRunning: false) != nil)
        #expect(SummaryCoverageRules.openAccessibilityLabel(source: .claude, day: "2026-12-25") == "打开 Claude Code 的 2026-12-25 笔记")
        #expect(SummaryCoverageRules.openButtonTitle == "打开")
        #expect(SummaryCoverageRules.runningNotice == "运行中，完成后自动刷新")
        #expect(SummaryCoverageRules.calendarAccessibilityLabel(day: "2026-12-25", hasCoverage: true).contains("已有笔记"))
        #expect(SummaryCoverageRules.calendarAccessibilityLabel(day: "2026-12-25", hasCoverage: false) == "2026-12-25")

        let texts = allRuleTexts()
        for text in texts {
            #expect(!text.contains("成功"), "规则文案不应出现成功：\(text)")
            #expect(!text.contains("失败"), "规则文案不应出现失败：\(text)")
            #expect(!text.contains("已总结"), "规则文案不应出现已总结：\(text)")
        }

        let unavailableStatus = SummaryCoverageRules.dayStatus(
            load: .unavailable,
            day: "2026-12-25",
            today: "2026-12-25",
            selection: [.claude],
            selectedDayRunning: false
        )
        #expect(unavailableStatus.contains("无法检查"))
        #expect(unavailableStatus.contains("覆盖前自动备份"))
        #expect(!unavailableStatus.contains("暂无笔记"))

        let loadingStatus = SummaryCoverageRules.dayStatus(
            load: .loading,
            day: "2026-12-25",
            today: "2026-12-25",
            selection: [.claude],
            selectedDayRunning: false
        )
        #expect(loadingStatus.contains("正在检查"))
        #expect(!loadingStatus.contains("暂无笔记"))

        let historyStatus = SummaryCoverageRules.dayStatus(
            load: .loaded(partial),
            day: "2026-12-24",
            today: "2026-12-25",
            selection: [.claude],
            selectedDayRunning: false
        )
        #expect(historyStatus.contains("所选日期已有 1/5"))
        #expect(historyStatus.contains("缺失来源"))
        #expect(historyStatus.contains("Codex"))
        #expect(historyStatus.contains("覆盖前自动备份"))
        #expect(historyStatus.contains("生成期间手改"))

        let todayStatus = SummaryCoverageRules.dayStatus(
            load: .loaded(partial),
            day: "2026-12-25",
            today: "2026-12-25",
            selection: [.claude],
            selectedDayRunning: true
        )
        #expect(todayStatus.contains("今天已生成 1/5"))
        #expect(todayStatus.contains("重新总结会覆盖所选来源的同名笔记"))
        #expect(todayStatus.contains("运行中，完成后自动刷新"))

        let fullStatus = SummaryCoverageRules.dayStatus(
            load: .loaded(full),
            day: "2026-12-24",
            today: "2026-12-25",
            selection: [.claude],
            selectedDayRunning: false
        )
        #expect(fullStatus.contains("无缺失来源"))
        #expect(DS.Layout.contentMaxWidth == 880)
    }

    @Test func fr04OpenNoteUsesScannedURLAndDeletedFileRefreshesToNoNote() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day = "2026-12-18"
        let claudeURL = try vault.write(day, "claude", bytes: 22)
        let harness = try makeModel(vault: vault, loader: { day, env in
            VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        var opened: [URL] = []
        model.noteOpener = { opened.append($0) }

        model.summarizeDate = try date(forDay: day)
        try await waitUntil { model.summaryCoverage.coverage?.day == day }
        let coverage = try #require(model.summaryCoverage.coverage)
        let note = try #require(coverage.note(for: .claude))
        #expect(note.url.path == claudeURL.path || samePath(note.url, claudeURL))
        #expect(coverage.note(for: .codex) == nil)

        model.openNote(note)
        model.openNote(nil)
        #expect(opened.count == 1)
        #expect(samePath(opened.first, claudeURL))
        #expect(harness.box.calls.isEmpty)

        let selectionBefore = model.summarizeSelection
        try FileManager.default.removeItem(at: claudeURL)
        model.reloadSummaryCoverage()
        try await waitUntil { model.summaryCoverage.coverage?.day == day && model.summaryCoverage.coverage?.coveredCount == 0 }
        #expect(SummaryCoverageRules.statusText(for: model.summaryCoverage, source: .claude) == "暂无笔记")
        #expect(model.summarizeSelection == selectionBefore)
        #expect(harness.box.calls.isEmpty)
    }

    // MARK: - FR-03 选择缺失来源

    @Test func fr03ApplyMissingReplacementAndDisabledStates() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day1 = "2026-12-20"
        let day2 = "2026-12-21"
        try vault.write(day1, "claude", bytes: 20)
        for source in AgentSource.allCases {
            try vault.write(day2, source.rawValue, bytes: 20)
        }

        let harness = try makeModel(vault: vault, defaultSources: ["claude"], loader: { day, env in
            VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        model.summarizeDate = try date(forDay: day1)
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }

        model.summarizeSelection = [.claude]
        #expect(model.applyMissingSummarySources() == true)
        #expect(model.summarizeSelection == [.codex, .opencode, .gemini, .antigravity])
        #expect(!model.summarizeSelection.contains(.claude))
        #expect(model.defaultSources == [.claude])
        #expect(model.orderedSelection == [.codex, .opencode, .gemini, .antigravity])
        #expect(model.plannedText(for: try date(forDay: day1)).contains("--source codex"))
        #expect(model.plannedText(for: try date(forDay: day1)).contains("--source opencode"))
        #expect(model.plannedText(for: try date(forDay: day1)).contains("--source gemini"))
        #expect(harness.box.calls.isEmpty)
        #expect(model.applyMissingSummarySources() == false)
        #expect(model.summarizeSelection == [.codex, .opencode, .gemini, .antigravity])

        // 替换语义：已有勾选不是缺失集合时也直接替换
        model.summarizeSelection = [.claude, .codex]
        #expect(model.applyMissingSummarySources() == true)
        #expect(model.summarizeSelection == [.codex, .opencode, .gemini, .antigravity])

        // 全有 → 禁用、点击无变化
        model.summarizeDate = try date(forDay: day2)
        try await waitUntil { model.summaryCoverage.coverage?.day == day2 }
        model.summarizeSelection = [.claude]
        let fullReason = SummaryCoverageRules.missingButtonDisabledReason(load: model.summaryCoverage, selectedDayRunning: false)
        #expect(fullReason != nil)
        #expect(model.applyMissingSummarySources() == false)
        #expect(model.summarizeSelection == [.claude])
        #expect(model.defaultSources == [.claude])

        // 不可用 → 禁用、不改选
        model.summaryCoverageLoader = { _, _ in .unavailable }
        model.reloadSummaryCoverage()
        try await waitUntil { model.summaryCoverage == .unavailable }
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: model.summaryCoverage, selectedDayRunning: false) != nil)
        #expect(model.applyMissingSummarySources() == false)
        #expect(model.summarizeSelection == [.claude])

        // 加载中 → 禁用、不改选（阻塞加载器保持 .loading）
        let loadingStarted = DispatchSemaphore(value: 0)
        let loadingRelease = DispatchSemaphore(value: 0)
        let loadingVault = try TempVault()
        defer { loadingVault.remove() }
        let loadingHarness = try makeModel(vault: loadingVault, defaultSources: ["claude"], loader: { _, _ in
            loadingStarted.signal()
            loadingRelease.wait()
            return .loaded(SummaryDayCoverage(day: day1, notes: [:]))
        })
        defer {
            loadingRelease.signal()
            loadingHarness.cleanup()
        }
        let loadingModel = loadingHarness.model
        loadingModel.summarizeDate = try date(forDay: day1)
        try await waitUntil { loadingModel.summaryCoverage == .loading }
        #expect(waitSemaphore(loadingStarted, timeout: .now() + 2) == .success)
        #expect(SummaryCoverageRules.missingButtonDisabledReason(load: loadingModel.summaryCoverage, selectedDayRunning: false) != nil)
        loadingModel.summarizeSelection = [.claude]
        #expect(loadingModel.applyMissingSummarySources() == false)
        #expect(loadingModel.summarizeSelection == [.claude])
        #expect(loadingHarness.box.calls.isEmpty)

        // 运行中（queueDay == 选中日）禁用、不改选；完成后 reload 再刷新可改选
        model.summaryCoverageLoader = { day, env in VaultScanner.summaryCoverage(day: day, env: env) }
        model.summarizeDate = try date(forDay: day1)
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        model.summarizeSelection = [.claude]
        harness.box.hold = true
        model.runPipeline([.summarize])
        #expect(model.isRunning)
        #expect(model.summaryCoverageDayIsRunning)
        #expect(harness.box.calls.count == 1)
        let runningReason = SummaryCoverageRules.missingButtonDisabledReason(load: model.summaryCoverage, selectedDayRunning: true)
        #expect(runningReason?.contains("运行中") == true || runningReason?.contains("完成后自动刷新") == true)
        #expect(model.applyMissingSummarySources() == false)
        #expect(model.summarizeSelection == [.claude])
        #expect(harness.box.calls.count == 1)
        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        #expect(harness.box.calls.count == 1)
        #expect(model.applyMissingSummarySources() == true)
        #expect(model.summarizeSelection == [.codex, .opencode, .gemini, .antigravity])
        #expect(harness.box.calls.count == 1)
    }

    // MARK: - FR-05 月历与月份边界

    @Test func fr05CalendarCoverageAndShanghaiBoundaries() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day1 = "2026-12-20"
        let day2 = "2026-12-21"
        let day3 = "2026-12-22"
        let day4 = "2026-12-23"
        try vault.write(day1, "claude", bytes: 10)
        try vault.write(day2, "claude", bytes: 0)
        try vault.write(day3, "custom", bytes: 10)
        for source in AgentSource.allCases {
            try vault.write(day4, source.rawValue, bytes: 10)
        }
        let loads = VaultScanner.summaryCoverages(days: [day1, day2, day3, day4, "../bad"], env: vault.env)
        #expect(loads[day2]?.coverage?.coveredCount == 0)
        #expect(loads[day3]?.coverage?.coveredCount == 0)
        #expect(SummaryCoverageRules.calendarCoveredDays(from: loads) == [day1, day4])
        #expect(SummaryCoverageRules.coveredDays(from: loads) == [day1, day4])

        let unavailableLoads: [String: SummaryCoverageLoad] = [
            day1: .unavailable, day2: .loading, day3: .loaded(SummaryDayCoverage(day: day3, notes: [:])),
        ]
        #expect(SummaryCoverageRules.calendarCoveredDays(from: unavailableLoads).isEmpty)

        let dec2026 = SummaryCoverageRules.daysInMonth(year: 2026, month: 12)
        #expect(dec2026.count == 31)
        #expect(dec2026.first == "2026-12-01")
        #expect(dec2026.last == "2026-12-31")
        let jan2027 = SummaryCoverageRules.daysInMonth(year: 2027, month: 1)
        #expect(jan2027.count == 31)
        #expect(jan2027.first == "2027-01-01")
        let feb2024 = SummaryCoverageRules.daysInMonth(year: 2024, month: 2)
        #expect(feb2024.count == 29)
        #expect(feb2024.contains("2024-02-29"))
        let feb2025 = SummaryCoverageRules.daysInMonth(year: 2025, month: 2)
        #expect(feb2025.count == 28)
        #expect(!feb2025.contains("2025-02-29"))
        #expect(SummaryCoverageRules.isValidDay("2024-02-29"))
        #expect(!SummaryCoverageRules.isValidDay("2025-02-29"))

        let formatter = ISO8601DateFormatter()
        let shanghaiNewYear = try #require(formatter.date(from: "2026-12-31T16:30:00Z"))
        #expect(SiftDate.day(for: shanghaiNewYear) == "2027-01-01")
        let shanghaiLate = try #require(formatter.date(from: "2027-01-31T15:59:00Z"))
        #expect(SiftDate.day(for: shanghaiLate) == "2027-01-31")
        let shanghaiNext = try #require(formatter.date(from: "2027-01-31T16:00:00Z"))
        #expect(SiftDate.day(for: shanghaiNext) == "2027-02-01")
        #expect(SummaryCoverageRules.daysInMonth(year: 2026, month: 0).isEmpty)
        #expect(SummaryCoverageRules.daysInMonth(year: 2026, month: 13).isEmpty)

        let log = LoaderLog()
        let harness = try makeModel(vault: vault, loader: { day, env in
            log.record(day)
            return VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let covered = await harness.model.refreshSummaryMonthCoverage(days: [day1, day2, day3, day4, "", "../bad"])
        #expect(covered == [day1, day4])
        #expect(Set([day1, day2, day3, day4]).isSubset(of: Set(log.days)))
        #expect(!log.days.contains(""))
        #expect(!log.days.contains("../bad"))
        #expect(harness.box.calls.isEmpty)

        let unavailableHarness = try makeModel(vault: vault, loader: { _, _ in .unavailable })
        defer { unavailableHarness.cleanup() }
        let empty = await unavailableHarness.model.refreshSummaryMonthCoverage(days: [day1, day4])
        #expect(empty.isEmpty)
        #expect(unavailableHarness.box.calls.isEmpty)
    }

    // MARK: - FR-06 刷新、缓存失效与旧代次

    @Test func fr06ReloadInvalidatesCacheAndStaleGenerationIsDiscarded() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day = "2026-12-19"
        try vault.write(day, "custom", bytes: 10)
        let log = LoaderLog()
        let harness = try makeModel(vault: vault, defaultSources: ["claude"], loader: { day, env in
            log.record(day)
            return VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        model.summarizeDate = try date(forDay: day)
        try await waitUntil { model.summaryCoverage.coverage?.day == day }
        #expect(model.summaryCoverage.coverage?.coveredCount == 0)
        #expect(SummaryCoverageRules.statusText(for: model.summaryCoverage, source: .claude) == "暂无笔记")
        let callsBefore = log.count
        let selectionBefore = model.summarizeSelection

        try vault.write(day, "claude", bytes: 12)
        model.reload()
        try await waitUntil { model.summaryCoverage.coverage?.day == day && model.summaryCoverage.coverage?.coveredCount == 1 }
        #expect(log.count > callsBefore)
        #expect(SummaryCoverageRules.statusText(for: model.summaryCoverage, source: .claude) == "已有笔记")
        #expect(model.summarizeSelection == selectionBefore)
        #expect(harness.box.calls.isEmpty)

        // refresh 无失效也重扫并更新
        try vault.write(day, "codex", bytes: 12)
        let callsBeforeRefresh = log.count
        model.refreshSummaryCoverage()
        try await waitUntil { model.summaryCoverage.coverage?.day == day && model.summaryCoverage.coverage?.coveredCount == 2 }
        #expect(log.count > callsBeforeRefresh)
        #expect(harness.box.calls.isEmpty)

        // 旧日期慢请求晚到不能覆盖新日期
        let staleDay = "2026-12-01"
        let freshDay = "2026-12-02"
        let slow = SlowLoader(slowDay: staleDay)
        let raceHarness = try makeModel(vault: vault, loader: { day, _ in slow.load(day: day) })
        defer {
            slow.release.signal()
            raceHarness.cleanup()
        }
        let raceModel = raceHarness.model
        raceModel.summarizeDate = try date(forDay: staleDay)
        #expect(waitSemaphore(slow.started, timeout: .now() + 3) == .success)
        raceModel.summarizeDate = try date(forDay: freshDay)
        try await waitUntil { raceModel.summaryCoverage.coverage?.day == freshDay }
        slow.release.signal()
        try await Task.sleep(nanoseconds: 150_000_000)
        #expect(raceModel.summaryCoverage.coverage?.day == freshDay)
        #expect(raceModel.summaryCoverage.coverage?.coveredCount == 0)
        #expect(raceHarness.box.calls.isEmpty)
    }

    @Test func fr06CommandCompletionRescansWithoutExtraCLI() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day = "2026-12-17"
        try vault.write(day, "custom", bytes: 10)
        let harness = try makeModel(vault: vault, defaultSources: ["claude"], loader: { day, env in
            VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        model.summarizeDate = try date(forDay: day)
        try await waitUntil { model.summaryCoverage.coverage?.day == day }
        #expect(model.summaryCoverage.coverage?.coveredCount == 0)

        harness.box.hold = true
        model.runPipeline([.summarize])
        #expect(model.isRunning)
        #expect(harness.box.calls.count == 1)
        try vault.write(day, "claude", bytes: 12)
        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
        try await waitUntil { model.summaryCoverage.coverage?.day == day && model.summaryCoverage.coverage?.coveredCount == 1 }
        #expect(harness.box.calls.count == 1)
        #expect(model.summarizeSelection == [.claude])
    }

    // MARK: - FR-09 只读边界、无新配置、既有选择行为

    @Test func fr09ReadOnlyBoundariesNoNewDefaultsAndNoCLI() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day1 = "2026-12-20"
        let day2 = "2026-12-21"
        try vault.write(day1, "claude", bytes: 18)
        try vault.write(day2, "custom", bytes: 12)
        try vault.write(day2, "codex", bytes: 0)
        let before = treeState(vault.root)

        let harness = try makeModel(vault: vault, defaultSources: ["claude", "codex"], loader: { day, env in
            VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        let suiteKeys = { () -> Set<String> in
            guard let domain = harness.defaults.persistentDomain(forName: harness.suite) else { return [] }
            return Set(domain.keys)
        }
        let defaultsBefore = suiteKeys()
        let selectionBefore = model.summarizeSelection
        let defaultsSources = model.defaultSources

        model.summarizeDate = try date(forDay: day1)
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        model.refreshSummaryCoverage()
        model.reloadSummaryCoverage()
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        model.summarizeDate = try date(forDay: day2)
        try await waitUntil { model.summaryCoverage.coverage?.day == day2 }
        _ = await model.refreshSummaryMonthCoverage(days: [day1, day2, "bad", "../2026-12-25"])
        var opened: [URL] = []
        model.noteOpener = { opened.append($0) }
        model.openNote(model.summaryCoverage.coverage?.note(for: .claude))
        model.openNote(nil)
        #expect(opened.isEmpty)

        model.summarizeDate = try date(forDay: day1)
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        model.summarizeSelection = [.claude]
        #expect(model.applyMissingSummarySources() == true)
        #expect(model.summarizeSelection == [.codex, .opencode, .gemini, .antigravity])
        #expect(model.defaultSources == defaultsSources)
        #expect(model.summarizeSelection != selectionBefore)

        model.reload()
        try await waitUntil { model.summaryCoverage.coverage?.day == day1 }
        #expect(harness.box.calls.isEmpty)

        let after = treeState(vault.root)
        #expect(after == before)
        let defaultsAfter = suiteKeys()
        #expect(defaultsAfter == defaultsBefore)
        #expect(defaultsAfter.filter { $0.lowercased().contains("coverage") }.isEmpty)
        #expect(harness.box.calls.isEmpty)
    }

    // MARK: - P1 后续增强

    @Test func p1CustomSourcesWordCountAndUnifiedZeroByteSnapshot() throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let today = SiftDate.today
        let yesterday = SiftDate.day(for: SiftDate.offset(-1))
        let claudeURL = try vault.write(today, "claude", bytes: 10)
        try Data("hello 世界\n".utf8).write(to: claudeURL)
        _ = try vault.write(today, "codex", bytes: 0)
        let customURL = try vault.write(today, "custom", bytes: 8)
        try vault.write(yesterday, "claude", bytes: 14)
        try vault.write(yesterday, "gemini", bytes: 0)

        let load = VaultScanner.summaryCoverage(day: today, env: vault.env)
        let coverage = try #require(load.coverage)
        #expect(coverage.coveredCount == 1)
        #expect(coverage.missingSources() == [.codex, .opencode, .gemini, .antigravity])
        #expect(coverage.customNotes.keys.sorted() == ["custom"])
        #expect(coverage.sortedCustomNotes.map(\.name) == ["custom"])
        #expect(samePath(coverage.customNotes["custom"]?.url, customURL))
        #expect(SummaryCoverageRules.noteCharacterCount(at: claudeURL) == 7)
        #expect(SummaryCoverageRules.noteCharacterCount(at: URL(fileURLWithPath: "/nonexistent-note-\(UUID())")) == nil)

        let fixedNote = NoteInfo(
            url: claudeURL,
            modified: Date(timeIntervalSince1970: 0),
            bytes: 13,
            day: "2026-12-25"
        )
        let meta = SummaryCoverageRules.noteMetaText(for: fixedNote, characterCount: 7)
        #expect(meta.contains("1月1日 08:00"))
        #expect(meta.contains("7 字"))
        #expect(SummaryCoverageRules.noteMetaText(for: fixedNote, characterCount: nil).contains("13 字节"))
        #expect(SummaryCoverageRules.customSourceAccessibilityLabel(name: "custom", day: today) == "自定义来源 custom，已有笔记，\(today)")
        #expect(SummaryCoverageRules.customOpenAccessibilityLabel(name: "custom", day: today) == "打开 custom 的 \(today) 笔记")
        let customDayStatus = SummaryCoverageRules.dayStatus(
            load: load, day: today, today: today, selection: [.claude], selectedDayRunning: false
        )
        #expect(customDayStatus.contains("另有 1 个自定义来源笔记"))

        // 总览快照与覆盖扫描统一零字节口径：零字节不进入 todayNotes / latestNotes / totalNotes。
        let snapshot = VaultScanner.scan(env: vault.env)
        #expect(Set(snapshot.todayNotes.keys) == ["claude", "custom"])
        #expect(snapshot.todayNote(.claude)?.bytes == 13)
        #expect(snapshot.todayNote(.codex) == nil)
        #expect(snapshot.totalNotes == 3)
        #expect(snapshot.latestNotes["claude"]?.day == today)
        #expect(snapshot.latestNotes["codex"] == nil)
        #expect(snapshot.latestNotes["gemini"] == nil)
        #expect(snapshot.latestNotes["custom"] != nil)
    }

    @Test func p1CalendarMarkersHoverSourceListAndMonthLoads() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let dayPartial = "2026-12-20"
        let dayComplete = "2026-12-21"
        let dayCustom = "2026-12-22"
        let dayZero = "2026-12-23"
        try vault.write(dayPartial, "claude", bytes: 10)
        try vault.write(dayPartial, "custom", bytes: 6)
        for source in AgentSource.allCases {
            try vault.write(dayComplete, source.rawValue, bytes: 12)
        }
        try vault.write(dayCustom, "custom", bytes: 6)
        try vault.write(dayZero, "claude", bytes: 0)

        let loads = VaultScanner.summaryCoverages(
            days: [dayPartial, dayComplete, dayCustom, dayZero],
            env: vault.env
        )
        let partialLoad = try #require(loads[dayPartial])
        let completeLoad = try #require(loads[dayComplete])
        let customLoad = try #require(loads[dayCustom])
        let zeroLoad = try #require(loads[dayZero])
        #expect(SummaryCoverageRules.calendarMarker(for: partialLoad) == .partial)
        #expect(SummaryCoverageRules.calendarMarker(for: completeLoad) == .complete)
        #expect(SummaryCoverageRules.calendarMarker(for: customLoad) == .none)
        #expect(SummaryCoverageRules.calendarMarker(for: zeroLoad) == .none)
        #expect(SummaryCoverageRules.calendarMarker(for: .loading) == .none)
        #expect(SummaryCoverageRules.calendarMarker(for: .unavailable) == .none)

        let partialHelp = try #require(SummaryCoverageRules.calendarHelp(day: dayPartial, load: partialLoad))
        #expect(partialHelp.contains("已有笔记 1/5"))
        #expect(partialHelp.contains("Claude Code"))
        #expect(partialHelp.contains("缺失来源"))
        #expect(partialHelp.contains("Codex"))
        #expect(partialHelp.contains("自定义来源：custom"))
        let completeHelp = try #require(SummaryCoverageRules.calendarHelp(day: dayComplete, load: completeLoad))
        #expect(completeHelp.contains("五个内置来源齐全"))
        #expect(SummaryCoverageRules.calendarHelp(day: dayCustom, load: customLoad) == nil)
        #expect(SummaryCoverageRules.calendarHelp(day: dayZero, load: zeroLoad) == nil)

        let partialA11y = SummaryCoverageRules.calendarAccessibilityLabel(day: dayPartial, load: partialLoad)
        #expect(partialA11y.contains("已有笔记 1/5"))
        #expect(partialA11y.contains("Claude Code"))
        #expect(SummaryCoverageRules.calendarAccessibilityLabel(day: dayPartial, load: .unavailable) == dayPartial)

        let harness = try makeModel(vault: vault, loader: { day, env in
            VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let monthLoads = await harness.model.refreshSummaryMonthLoads(
            days: [dayPartial, dayComplete, dayCustom, dayZero, "", "../bad"]
        )
        #expect(Set(monthLoads.keys) == [dayPartial, dayComplete, dayCustom, dayZero])
        #expect(SummaryCoverageRules.calendarMarker(for: monthLoads[dayPartial] ?? .unavailable) == .partial)
        #expect(SummaryCoverageRules.calendarMarker(for: monthLoads[dayComplete] ?? .unavailable) == .complete)
        #expect(SummaryCoverageRules.calendarMarker(for: monthLoads[dayCustom] ?? .unavailable) == .none)
        #expect(harness.box.calls.isEmpty)

        let unavailableHarness = try makeModel(vault: vault, loader: { _, _ in .unavailable })
        defer { unavailableHarness.cleanup() }
        let unavailableLoads = await unavailableHarness.model.refreshSummaryMonthLoads(days: [dayPartial])
        #expect(unavailableLoads[dayPartial] == .unavailable)
        #expect(await unavailableHarness.model.refreshSummaryMonthCoverage(days: [dayPartial]).isEmpty)
        #expect(unavailableHarness.box.calls.isEmpty)
    }

    @Test func p1DefaultOnlyScopeAndMissingRunConfirmation() async throws {
        let vault = try TempVault()
        defer { vault.remove() }
        let day = "2026-12-20"
        try vault.write(day, "claude", bytes: 10)
        try vault.write(day, "codex", bytes: 10)

        let harness = try makeModel(vault: vault, defaultSources: ["claude", "gemini"], loader: { day, env in
            VaultScanner.summaryCoverage(day: day, env: env)
        })
        defer { harness.cleanup() }
        let model = harness.model
        #expect(model.missingSourcesOnlyDefaults == false)
        model.summarizeDate = try date(forDay: day)
        try await waitUntil { model.summaryCoverage.coverage?.day == day }
        let load = model.summaryCoverage
        #expect(model.missingSourceCandidates == AgentSource.allCases)
        #expect(model.missingSummarySources(for: load) == [.opencode, .gemini, .antigravity])
        model.summarizeSelection = [.claude, .gemini]
        #expect(model.applyMissingSummarySources() == true)
        #expect(model.summarizeSelection == [.opencode, .gemini, .antigravity])
        #expect(model.defaultSources == [.claude, .gemini])

        // 开启仅默认来源：候选收敛到默认来源，界面文案与持久化同步。
        model.missingSourcesOnlyDefaults = true
        #expect(harness.defaults.bool(forKey: "missingSourcesOnlyDefaults"))
        #expect(model.missingSourceCandidates == [.claude, .gemini])
        #expect(model.missingSummarySources(for: load) == [.gemini])
        #expect(SummaryCoverageRules.missingButtonDisabledReason(
            load: load, selectedDayRunning: false,
            candidates: model.missingSourceCandidates, onlyDefaults: true
        ) == nil)
        model.summarizeSelection = [.claude]
        #expect(model.applyMissingSummarySources() == true)
        #expect(model.summarizeSelection == [.gemini])
        let scopeCaption = SummaryCoverageRules.missingScopeCaption(
            defaultSources: model.orderedDefaults, onlyDefaults: true
        )
        #expect(scopeCaption.contains("仅默认来源"))
        #expect(scopeCaption.contains("Gemini CLI"))
        #expect(SummaryCoverageRules.missingSources(in: load, candidates: [.claude, .codex]).isEmpty)
        let defaultDisabled = SummaryCoverageRules.missingButtonDisabledReason(
            load: load, selectedDayRunning: false,
            candidates: [.claude, .codex], onlyDefaults: true
        )
        #expect(defaultDisabled?.contains("默认来源没有缺失") == true)

        // 一键只选缺失并运行：需二次确认文案，确认后仅启动总结来源，不含后续步骤。
        #expect(SummaryCoverageRules.missingRunButtonDisabledReason(
            load: load, selectedDayRunning: false, anyRunning: true, hasBinary: true,
            candidates: [.claude, .gemini], onlyDefaults: true
        ) != nil)
        #expect(SummaryCoverageRules.missingRunButtonDisabledReason(
            load: load, selectedDayRunning: false, anyRunning: false, hasBinary: false,
            candidates: [.claude, .gemini], onlyDefaults: true
        ) != nil)
        #expect(SummaryCoverageRules.missingRunButtonDisabledReason(
            load: load, selectedDayRunning: false, anyRunning: false, hasBinary: true,
            candidates: [.claude, .gemini], onlyDefaults: true
        ) == nil)
        let confirmation = SummaryCoverageRules.missingRunConfirmationMessage(missing: [.codex, .opencode])
        #expect(confirmation.contains("1. 总结来源"))
        #expect(confirmation.contains("不会运行合并汇总"))
        #expect(confirmation.contains("Codex"))
        #expect(confirmation.contains("OpenCode"))

        model.missingSourcesOnlyDefaults = false
        model.summarizeSelection = [.claude]
        let binaryReady = try #require(model.binaryURL)
        #expect(FileManager.default.isExecutableFile(atPath: binaryReady.path))
        harness.box.hold = true
        #expect(model.applyMissingSummarySourcesAndRun() == true)
        #expect(model.summarizeSelection == [.opencode, .gemini, .antigravity])
        #expect(model.section == .activity)
        #expect(harness.box.calls.count == 1)
        let firstArgs = try #require(harness.box.calls.first)
        #expect(firstArgs.contains("summarize"))
        #expect(firstArgs.contains("opencode") || firstArgs.contains("gemini"))
        #expect(!firstArgs.contains("claude"))
        #expect(!firstArgs.contains("codex"))
        #expect(!firstArgs.contains("digest"))
        #expect(!firstArgs.contains("compile"))
        #expect(model.applyMissingSummarySourcesAndRun() == false)
        #expect(model.applyMissingSummarySources() == false)
        #expect(harness.box.calls.count == 1)

        harness.box.pendingExit?(0)
        try await waitUntil { harness.box.calls.count == 2 }
        let secondArgs = try #require(harness.box.calls.last)
        #expect(secondArgs.contains("summarize"))
        #expect(!secondArgs.contains("claude"))
        #expect(!secondArgs.contains("codex"))
        harness.box.pendingExit?(0)
        try await waitUntil { harness.box.calls.count == 3 }
        let thirdArgs = try #require(harness.box.calls.last)
        #expect(thirdArgs.contains("summarize"))
        #expect(!thirdArgs.contains("claude"))
        #expect(!thirdArgs.contains("codex"))
        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
        #expect(harness.box.calls.count == 3)
        #expect(harness.box.calls.allSatisfy { $0.contains("summarize") })
        #expect(!harness.box.calls.contains { $0.contains("digest") || $0.contains("compile") || $0.contains("ingest") })
    }

    @Test func p1RefreshAndAutoRefreshRules() {
        #expect(SummaryCoverageRules.refreshButtonTitle == "刷新覆盖")
        #expect(SummaryCoverageRules.refreshButtonHelp.contains("只读"))
        #expect(SummaryCoverageRules.refreshButtonHelp.contains("60 秒"))
        #expect(SummaryCoverageRules.refreshButtonHelp.contains("不会自动运行"))
        #expect(SummaryCoverageRules.autoRefreshIntervalSeconds == 60)
        #expect(SummaryCoverageRules.autoRefreshCaption.contains("60 秒"))
        #expect(SummaryCoverageRules.missingRunButtonTitle == "只选缺失并运行…")
        #expect(SummaryCoverageRules.defaultOnlyToggleTitle == "仅默认来源")
    }
}
