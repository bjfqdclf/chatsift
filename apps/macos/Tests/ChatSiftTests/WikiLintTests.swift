import Darwin
import Foundation
import Testing
@testable import ChatSift

private final class FakeWikiLintRunner: WikiLintProcessRunning {
    struct Start {
        var binary: URL
        var arguments: [String]
        var environment: [String: String]
        var onStdout: (String) -> Void
        var onStderr: (String) -> Void
        var onExit: (Int32) -> Void
    }

    var starts: [Start] = []
    var terminateCount = 0
    var startError: Error?

    func start(
        binary: URL,
        arguments: [String],
        environment: [String: String],
        onStdout: @escaping (String) -> Void,
        onStderr: @escaping (String) -> Void,
        onExit: @escaping (Int32) -> Void
    ) throws {
        if let startError { throw startError }
        starts.append(Start(
            binary: binary,
            arguments: arguments,
            environment: environment,
            onStdout: onStdout,
            onStderr: onStderr,
            onExit: onExit
        ))
    }

    func terminateAll() {
        terminateCount += 1
    }
}

private final class URLRecorder {
    var urls: [URL] = []
    func record(_ url: URL) { urls.append(url) }
}

private final class TextRecorder {
    var texts: [String] = []
    func record(_ text: String) { texts.append(text) }
}

@Suite("Wiki 检查")
@MainActor
struct WikiLintTests {
    private final class LauncherBox {
        var calls: [[String]] = []
        var handler: (([String]) -> (Int32, String?, Bool))?
        var pendingExit: ((Int32) -> Void)?
    }

    private struct Harness {
        var model: AppModel
        var runner: FakeWikiLintRunner
        var sender: RecordingNotificationSender
        var defaults: UserDefaults
        var suite: String
        var home: URL
        var knowledgeRoot: URL
        var wikiRoot: URL
        var opener: URLRecorder
        var revealer: URLRecorder
        var reportOpener: URLRecorder
        var box: LauncherBox

        func cleanup() {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
    }

    private func makeHarness(binary: String? = "/usr/bin/true", createWiki: Bool = true) throws -> Harness {
        let suite = "ChatSiftWikiLintTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftWikiLintHome-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        let knowledge = home.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        try FileManager.default.createDirectory(at: knowledge, withIntermediateDirectories: true)
        let wiki = knowledge.appendingPathComponent("wiki", isDirectory: true)
        if createWiki {
            try FileManager.default.createDirectory(at: wiki, withIntermediateDirectories: true)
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
        let model = AppModel(defaults: defaults, notificationCoordinator: coordinator)
        model.homeOverride = home.path
        model.binaryResolver = { _ in binary.map { URL(fileURLWithPath: $0) } }
        model.reload(scanVault: false)
        let fake = FakeWikiLintRunner()
        model.wikiLintRunner = fake
        model.wikiLintTimeout = 2
        let opener = URLRecorder()
        let revealer = URLRecorder()
        let reportOpener = URLRecorder()
        model.wikiLintOpener = { opener.record($0) }
        model.wikiLintRevealer = { revealer.record($0) }
        model.wikiLintReportOpener = { reportOpener.record($0) }
        let box = LauncherBox()
        model.runProcessLauncher = { _, arguments, _, onOutput, onExit in
            box.calls.append(arguments)
            let result = box.handler?(arguments) ?? (0, nil, false)
            if let output = result.1 { onOutput(output) }
            if result.2 {
                box.pendingExit = onExit
            } else {
                DispatchQueue.main.async { onExit(result.0) }
            }
        }
        return Harness(
            model: model,
            runner: fake,
            sender: sender,
            defaults: defaults,
            suite: suite,
            home: home,
            knowledgeRoot: knowledge,
            wikiRoot: wiki,
            opener: opener,
            revealer: revealer,
            reportOpener: reportOpener,
            box: box
        )
    }

    private func waitUntil(attempts: Int = 400, _ condition: @escaping () -> Bool) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        Issue.record("等待条件超时")
    }

    private func issueJSON(level: String, code: String, page: String, message: String) -> String {
        """
        {"level":"\(level)","code":"\(code)","page":"\(page)","message":"\(message)"}
        """
    }

    private func lintJSON(
        pages: Int = 6,
        counts: (error: Int, warn: Int, info: Int) = (1, 1, 1),
        issues: [String] = [],
        extraTop: String = ""
    ) -> String {
        let items = issues.joined(separator: ",")
        let extra = extraTop.isEmpty ? "" : ",\(extraTop)"
        return """
        {"root":"/Users/me/knowledge/wiki","pages":\(pages),"counts":{"error":\(counts.error),"warn":\(counts.warn),"info":\(counts.info)},"issues":[\(items)],"path":"/Users/me/knowledge/outputs/lint.md"\(extra)}
        """
    }

    private func lintJSONWithNear(
        pages: Int = 6,
        counts: (error: Int, warn: Int, info: Int) = (1, 2, 2),
        issues: [String] = [],
        nearRaw: String
    ) -> String {
        lintJSON(
            pages: pages,
            counts: counts,
            issues: issues,
            extraTop: "\"near_duplicates\":\(nearRaw)"
        )
    }

    private func nearEntryJSON(
        left: String = "concepts/a.md",
        right: String = "concepts/b.md",
        leftTitle: String = "Alpha",
        rightTitle: String = "Beta",
        score: Double = 0.8123,
        signalsJSON: String = """
        {"shared_tags":["tag-a","tag-b"],"shared_sources":["s1"],"title_overlap":["alpha"],"body_overlap":0.5,"shared_links":["x"]}
        """
    ) -> String {
        """
        {"left":"\(left)","right":"\(right)","left_title":"\(leftTitle)","right_title":"\(rightTitle)","score":\(score),"signals":\(signalsJSON)}
        """
    }

    private func sampleResponse() -> LintResponse {
        let json = lintJSON(
            pages: 6,
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "error", code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title"),
                issueJSON(level: "warn", code: "link.dangling", page: "concepts/a.md", message: "悬空链接 [[missing]]"),
                issueJSON(level: "warn", code: "heading.duplicate", page: "concepts/a.md", message: "重复标题「概述」"),
                issueJSON(level: "info", code: "page.orphan", page: "concepts/orphan.md", message: "孤岛页：没有入链"),
                issueJSON(level: "info", code: "todo.expired", page: "TODO.md", message: "过期待办：2026-01-01"),
            ]
        )
        return WikiLintCLI.parse(json)!
    }

    // MARK: - 模型与解析

    @Test func parseAcceptsMixedLevelsUnknownFieldsAndSurroundingLogs() throws {
        let json = lintJSON(
            pages: 6,
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "error", code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title"),
                issueJSON(level: "warn", code: "link.dangling", page: "concepts/a.md", message: "悬空链接 [[missing]]"),
                issueJSON(level: "warn", code: "heading.duplicate", page: "concepts/a.md", message: "重复标题「概述」"),
                issueJSON(level: "info", code: "page.orphan", page: "concepts/orphan.md", message: "孤岛页：没有入链"),
                issueJSON(level: "info", code: "todo.expired", page: "TODO.md", message: "过期待办：2026-01-01"),
            ],
            extraTop: "\"near_duplicates\":[],\"future\":{\"nested\":[1,2]},\"unknown\":true"
        )
        let mixed = "process log {not json}\nwarning: scanning\n\(json)\ntrailing log\n"
        // 任务约定：提取首个 `{` 到最后一个 `}`（外层日志不含花括号）。
        let clean = "process log\nwarning: scanning\n\(json)\ntrailing log\n"
        #expect(WikiLintCLI.parse(clean) != nil)
        #expect(WikiLintCLI.parse(mixed) == nil)
        // 以方括号开头的普通过程日志仍可解析。
        #expect(WikiLintCLI.parse("[scan] starting\n\(json)\n") != nil)

        let response = try #require(WikiLintCLI.parse(clean))
        #expect(response.pages == 6)
        #expect(response.counts == LintCounts(error: 1, warn: 2, info: 2))
        #expect(response.issues.count == 5)
        #expect(response.issues[0].level == .error)
        #expect(response.issues[0].level.label == "错误")
        #expect(response.issues[0].code == "frontmatter.title")
        #expect(response.issues[0].page == "concepts/bad.md")
        #expect(response.issues[0].message == "frontmatter 缺少 title")
        #expect(response.issues[1].level.label == "警告")
        #expect(response.issues[1].page == "concepts/a.md")
        #expect(response.issues[3].level.label == "提示")
        #expect(response.issues[3].page == "concepts/orphan.md")
        #expect(response.issues[4].page == "TODO.md")
        #expect(LintLevel.allCases == [.error, .warn, .info])

        let withEmptyIssues = try #require(WikiLintCLI.parse(lintJSON(pages: 3, counts: (0, 0, 0), issues: [])))
        #expect(withEmptyIssues.pages == 3)
        #expect(withEmptyIssues.issues.isEmpty)
        #expect(WikiLintCLI.emptyMessage(for: withEmptyIssues) == WikiLintCLI.noIssuesMessage)
        let zeroPages = try #require(WikiLintCLI.parse(lintJSON(pages: 0, counts: (0, 0, 0), issues: [])))
        #expect(WikiLintCLI.emptyMessage(for: zeroPages) == WikiLintCLI.emptyPagesMessage)
        #expect(WikiLintCLI.emptyMessage(for: response) == nil)
    }

    @Test func parseRejectsMalformedPayloadsStrictly() {
        let invalid: [String] = [
            "",
            "not json",
            "{\"pages\":1}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0}}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0},\"issues\":[]}",
            "{\"pages\":-1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[]}",
            "{\"pages\":1,\"counts\":{\"error\":-1,\"warn\":0,\"info\":0},\"issues\":[]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":-1,\"info\":0},\"issues\":[]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":-1},\"issues\":[]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":{}}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"fatal\",\"code\":\"c\",\"page\":\"p\",\"message\":\"m\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"page\":\"p\",\"message\":\"m\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"code\":\"\",\"page\":\"p\",\"message\":\"m\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"code\":\"c\",\"page\":\" \",\"message\":\"m\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"code\":\"c\",\"page\":\"p\",\"message\":\"\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"code\":123,\"page\":\"p\",\"message\":\"m\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"code\":\"c\",\"page\":null,\"message\":\"m\"}]}",
            "{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[{\"level\":\"error\",\"code\":\"c\",\"page\":\"p\",\"message\":[]}]}",
            "[{\"pages\":1,\"counts\":{\"error\":0,\"warn\":0,\"info\":0},\"issues\":[]}]",
        ]
        for input in invalid {
            #expect(WikiLintCLI.parse(input) == nil, "应当拒绝：\(input)")
        }
        // 一条非法 issue 使整份返回 nil，不做半截展示。
        let partial = lintJSON(
            pages: 2,
            counts: (1, 0, 0),
            issues: [
                issueJSON(level: "error", code: "ok", page: "a.md", message: "ok"),
                issueJSON(level: "bogus", code: "bad", page: "b.md", message: "bad"),
            ]
        )
        #expect(WikiLintCLI.parse(partial) == nil)
    }

    @Test func parseRecomputesCountsFromIssuesAndIDsAreUnique() throws {
        let json = lintJSON(
            pages: 4,
            counts: (9, 0, 0),
            issues: [
                issueJSON(level: "warn", code: "same", page: "a.md", message: "同页同 code"),
                issueJSON(level: "warn", code: "same", page: "a.md", message: "同页同 code"),
                issueJSON(level: "error", code: "err", page: "b.md", message: "错误"),
                issueJSON(level: "info", code: "todo", page: "TODO.md", message: "提示"),
            ]
        )
        let response = try #require(WikiLintCLI.parse(json))
        #expect(response.counts == LintCounts(error: 1, warn: 2, info: 1))
        #expect(WikiLintCLI.displayCounts(for: response) == LintCounts(error: 1, warn: 2, info: 1))
        #expect(response.counts.total == 4)
        #expect(Set(response.issues.map(\.id)).count == 4)
        #expect(response.issues[0].id != response.issues[1].id)
        let summary = WikiLintCLI.summaryText(pages: response.pages, counts: WikiLintCLI.displayCounts(for: response))
        #expect(summary == "检查 4 页 · 1 错误 · 2 警告 · 1 提示")
    }

    @Test func groupingFilteringPaginationAndZeroCountRules() throws {
        let issues = [
            LintIssue(level: .info, code: "i1", page: "i.md", message: "info 1", occurrence: 0),
            LintIssue(level: .error, code: "e1", page: "e.md", message: "error 1", occurrence: 1),
            LintIssue(level: .warn, code: "w1", page: "w.md", message: "warn 1", occurrence: 2),
            LintIssue(level: .error, code: "e2", page: "e2.md", message: "error 2", occurrence: 3),
            LintIssue(level: .warn, code: "w2", page: "w2.md", message: "warn 2", occurrence: 4),
            LintIssue(level: .info, code: "i2", page: "i2.md", message: "info 2", occurrence: 5),
        ]
        let ordered = WikiLintCLI.orderedIssues(issues)
        #expect(ordered.map(\.code) == ["e1", "e2", "w1", "w2", "i1", "i2"])
        let errorsOnly = WikiLintCLI.orderedIssues(issues, level: .error)
        #expect(errorsOnly.map(\.code) == ["e1", "e2"])
        let groups = WikiLintCLI.visibleGroups(issues, limit: 100)
        #expect(groups.map(\.level) == [.error, .warn, .info])
        #expect(groups.map { $0.issues.map(\.code) } == [["e1", "e2"], ["w1", "w2"], ["i1", "i2"]])

        let counts = WikiLintCLI.counts(for: issues)
        #expect(counts == LintCounts(error: 2, warn: 2, info: 2))
        #expect(counts.count(for: .error) == 2)
        #expect(counts.count(for: .warn) == 2)
        #expect(counts.count(for: .info) == 2)
        #expect(LintCounts(issues: []).count(for: .error) == 0)

        // 121 条夹具：默认 100，显示更多 +100 到 121，筛选切换重置 100。
        var many: [LintIssue] = []
        for index in 0..<121 {
            let level: LintLevel
            if index < 50 { level = .error }
            else if index < 90 { level = .warn }
            else { level = .info }
            many.append(LintIssue(
                level: level,
                code: "code-\(index)",
                page: String(format: "pages/%03d.md", index),
                message: "问题 \(index)",
                occurrence: index
            ))
        }
        #expect(WikiLintCLI.visibleIssues(many).count == 100)
        #expect(WikiLintCLI.visibleIssues(many).first?.code == "code-0")
        // error 50 条 + warn 40 条 + info 前 10 条共享 100 条上限。
        #expect(WikiLintCLI.visibleIssues(many).last?.code == "code-99")
        let enlarged = WikiLintCLI.nextLimit(WikiLintCLI.pageSize)
        #expect(enlarged == 200)
        #expect(WikiLintCLI.visibleIssues(many, limit: enlarged).count == 121)
        #expect(WikiLintCLI.visibleIssues(many, limit: WikiLintCLI.nextLimit(100)).count == 121)
        #expect(WikiLintCLI.remainingCount(total: 121, shown: 100) == 21)
        #expect(WikiLintCLI.remainingCount(total: 121, shown: 200) == 0)
        #expect(WikiLintCLI.visibleIssues(many, level: .warn, limit: 100).count == 40)
        #expect(WikiLintCLI.visibleIssues(many, level: .warn, limit: 100).allSatisfy { $0.level == .warn })
        // 切换筛选后调用方把 limit 重置为 pageSize。
        #expect(WikiLintCLI.visibleIssues(many, level: .error, limit: WikiLintCLI.pageSize).count == 50)
        // 级别为 0 时没有分组可展示。
        let onlyErrors = many.filter { $0.level == .error }
        #expect(WikiLintCLI.visibleGroups(onlyErrors, level: .warn).isEmpty)
        #expect(WikiLintCLI.visibleGroups(onlyErrors, limit: 100).map(\.level) == [.error])

        #expect(WikiLintCLI.copyablePagePath("concepts/a.md") == "concepts/a.md")
        #expect(WikiLintCLI.copyablePagePath("") == nil)
        #expect(WikiLintCLI.copyablePagePath("   ") == nil)
        #expect(WikiLintCLI.copyablePagePath("/etc/hosts") == nil)
    }

    @Test func resolvePageEnforcesBoundariesAndFileType() throws {
        let base = FileManager.default.temporaryDirectory
            .appendingPathComponent("WikiLintResolve-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: base) }
        let wiki = base.appendingPathComponent("wiki", isDirectory: true)
        let concepts = wiki.appendingPathComponent("concepts", isDirectory: true)
        try FileManager.default.createDirectory(at: concepts, withIntermediateDirectories: true)
        try "A".write(to: wiki.appendingPathComponent("TODO.md"), atomically: true, encoding: .utf8)
        try "A".write(to: concepts.appendingPathComponent("a.md"), atomically: true, encoding: .utf8)
        let outside = base.appendingPathComponent("outside.md")
        try "OUT".write(to: outside, atomically: true, encoding: .utf8)
        try FileManager.default.createSymbolicLink(
            at: wiki.appendingPathComponent("escape.md"),
            withDestinationURL: outside
        )
        try FileManager.default.createSymbolicLink(
            at: wiki.appendingPathComponent("inside-link.md"),
            withDestinationURL: concepts.appendingPathComponent("a.md")
        )
        try FileManager.default.createDirectory(at: wiki.appendingPathComponent("dir"), withIntermediateDirectories: true)
        let resolvedWiki = wiki.resolvingSymlinksInPath().standardizedFileURL

        let a = try #require(WikiLintCLI.resolvePage("concepts/a.md", wikiRoot: wiki))
        #expect(a.path == resolvedWiki.appendingPathComponent("concepts/a.md").path)
        let todo = try #require(WikiLintCLI.resolvePage("TODO.md", wikiRoot: wiki))
        #expect(todo.path == resolvedWiki.appendingPathComponent("TODO.md").path)
        let insideLink = try #require(WikiLintCLI.resolvePage("inside-link.md", wikiRoot: wiki))
        #expect(insideLink.path == resolvedWiki.appendingPathComponent("concepts/a.md").path)

        let fifo = wiki.appendingPathComponent("pipe")
        #expect(fifo.path.withCString { mkfifo($0, 0o600) } == 0)

        let rejected: [String] = [
            "",
            "/etc/hosts",
            "/Users/me/knowledge/wiki/concepts/a.md",
            "../outside.md",
            "concepts/../../outside.md",
            "escape.md",
            "dir",
            "missing.md",
            "concepts/",
            "pipe",
        ]
        for path in rejected {
            #expect(WikiLintCLI.resolvePage(path, wikiRoot: wiki) == nil, "应当拒绝：\(path)")
        }
        // 根不存在 / 不是目录也拒绝。
        #expect(WikiLintCLI.resolvePage("TODO.md", wikiRoot: base.appendingPathComponent("nope")) == nil)
        #expect(WikiLintCLI.resolvePage("TODO.md", wikiRoot: outside) == nil)
    }

    // MARK: - AppModel 状态机

    @Test func checkWikiUsesExactArgumentsEnvironmentAndNoMainQueueSideEffects() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let logsBefore = model.logs.count
        let historyBefore = model.history.count
        let checksBefore = model.doctorChecks
        let defaultsBefore = harness.defaults.persistentDomain(forName: harness.suite) ?? [:]
        #expect(!model.isRunning)
        #expect(model.wikiLintState == .idle)

        model.checkWiki()
        #expect(model.wikiLintState == .loading)
        #expect(!model.isRunning)
        #expect(model.progress == nil)
        #expect(harness.runner.starts.count == 1)
        let start = try #require(harness.runner.starts.first)
        #expect(start.arguments == ["wiki", "lint", "--json", "--dry-run"])
        #expect(start.binary.path == "/usr/bin/true")
        #expect(start.environment["SIFT_HOME"] == harness.home.path)
        #expect(start.environment["NO_COLOR"] == "1")
        #expect(start.environment["TERM"] == "dumb")
        #expect(start.environment["PYTHONUNBUFFERED"] == "1")
        #expect(start.environment["CHATSIFT_NO_MACOS_NOTIFY_WAKE"] == "1")
        #expect(start.environment["PATH"]?.isEmpty == false)
        #expect(harness.box.calls.isEmpty)
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)
        #expect(model.doctorChecks == checksBefore)
        #expect(harness.sender.messages.isEmpty)
        #expect((harness.defaults.persistentDomain(forName: harness.suite) ?? [:]) as NSDictionary == defaultsBefore as NSDictionary)

        // 加载中重复点击不产生第二次 start。
        model.checkWiki()
        #expect(harness.runner.starts.count == 1)
        #expect(model.wikiLintState == .loading)

        let json = lintJSON(
            pages: 6,
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "error", code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title"),
                issueJSON(level: "warn", code: "link.dangling", page: "concepts/a.md", message: "悬空链接 [[missing]]"),
                issueJSON(level: "warn", code: "heading.duplicate", page: "concepts/a.md", message: "重复标题「概述」"),
                issueJSON(level: "info", code: "page.orphan", page: "concepts/orphan.md", message: "孤岛页：没有入链"),
                issueJSON(level: "info", code: "todo.expired", page: "TODO.md", message: "过期待办：2026-01-01"),
            ]
        )
        start.onStdout("warning: progress\n" + json + "\n")
        start.onExit(0)
        guard case let .loaded(response) = model.wikiLintState else {
            Issue.record("应进入 loaded")
            return
        }
        #expect(response.pages == 6)
        #expect(response.counts == LintCounts(error: 1, warn: 2, info: 2))
        #expect(!model.isRunning)
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)
        #expect(model.doctorChecks == checksBefore)
        #expect(harness.sender.messages.isEmpty)
        #expect((harness.defaults.persistentDomain(forName: harness.suite) ?? [:]) as NSDictionary == defaultsBefore as NSDictionary)
    }

    @Test func missingBinaryOrRootsFailWithoutStarting() throws {
        let noBinary = try makeHarness(binary: nil)
        defer { noBinary.cleanup() }
        noBinary.model.checkWiki()
        #expect(noBinary.runner.starts.isEmpty)
        guard case let .failed(message) = noBinary.model.wikiLintState else {
            Issue.record("缺二进制应 failed")
            return
        }
        #expect(message == WikiLintCLI.missingCLIMessage)

        let noKnowledge = try makeHarness(createWiki: false)
        defer { noKnowledge.cleanup() }
        try FileManager.default.removeItem(at: noKnowledge.knowledgeRoot)
        noKnowledge.model.checkWiki()
        #expect(noKnowledge.runner.starts.isEmpty)
        guard case let .failed(message2) = noKnowledge.model.wikiLintState else {
            Issue.record("缺知识库应 failed")
            return
        }
        #expect(message2 == WikiLintCLI.missingKnowledgeRootMessage)

        let noWiki = try makeHarness(createWiki: false)
        defer { noWiki.cleanup() }
        noWiki.model.checkWiki()
        #expect(noWiki.runner.starts.isEmpty)
        guard case let .failed(message3) = noWiki.model.wikiLintState else {
            Issue.record("缺 Wiki 根应 failed")
            return
        }
        #expect(message3 == WikiLintCLI.missingWikiRootMessage)

        // 旧布局 SiftWiki/ 也能定位。
        let legacy = try makeHarness(createWiki: false)
        defer { legacy.cleanup() }
        try FileManager.default.createDirectory(
            at: legacy.knowledgeRoot.appendingPathComponent("SiftWiki", isDirectory: true),
            withIntermediateDirectories: true
        )
        legacy.model.checkWiki()
        #expect(legacy.runner.starts.count == 1)
        #expect(legacy.model.wikiLintState == .loading)
    }

    @Test func exitCodeClassificationAndStartFailure() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let json = lintJSON(
            pages: 2,
            counts: (1, 0, 0),
            issues: [issueJSON(level: "error", code: "frontmatter.title", page: "bad.md", message: "缺少 title")]
        )

        // 退出码 1 + 完整 JSON → loaded，error 计数保留。
        model.checkWiki()
        var start = try #require(harness.runner.starts.last)
        start.onStdout(json)
        start.onExit(1)
        guard case let .loaded(response) = model.wikiLintState else {
            Issue.record("退出码 1 + JSON 应 loaded")
            return
        }
        #expect(response.counts.error == 1)
        #expect(response.issues.first?.code == "frontmatter.title")

        // 退出码 2 → fallback。
        model.checkWiki()
        start = try #require(harness.runner.starts.last)
        start.onStderr("usage: sift wiki lint ...\nsift: error: unrecognized arguments: --json\n")
        start.onExit(2)
        #expect(model.wikiLintState == .fallback(WikiLintCLI.fallbackMessage))

        // 退出码 0 + 非 JSON → fallback。
        model.checkWiki()
        start = try #require(harness.runner.starts.last)
        start.onStdout("plain text report only\n")
        start.onExit(0)
        #expect(model.wikiLintState == .fallback(WikiLintCLI.fallbackMessage))

        // 退出码 0 + 空输出 → fallback。
        model.checkWiki()
        start = try #require(harness.runner.starts.last)
        start.onExit(0)
        #expect(model.wikiLintState == .fallback(WikiLintCLI.fallbackMessage))

        // 其他非 0/1 且非 JSON → failed（单行裁剪、无绝对路径 / 多行 stderr）。
        model.checkWiki()
        start = try #require(harness.runner.starts.last)
        start.onStderr("Error: 配置损坏 at /Users/me/private/secret.txt\nsecond line should not leak\n")
        start.onExit(3)
        guard case let .failed(failure) = model.wikiLintState else {
            Issue.record("非 0/1 应 failed")
            return
        }
        #expect(!failure.contains("\n"))
        #expect(failure.count <= 160)
        #expect(!failure.contains("/Users/me/private"))
        #expect(!failure.contains("second line"))
        #expect(failure.contains("配置损坏"))

        // 启动抛 NSError → failed 单行摘要（含前缀、路径脱敏、总长 ≤160）。
        harness.runner.startError = NSError(
            domain: "WikiLintTests",
            code: 7,
            userInfo: [NSLocalizedDescriptionKey: "launch failed at /Users/me/private/secret\nadditional detail \(String(repeating: "x", count: 300))"]
        )
        model.checkWiki()
        guard case let .failed(launchFailure) = model.wikiLintState else {
            Issue.record("启动失败应 failed")
            return
        }
        #expect(launchFailure.contains("无法启动检查"))
        #expect(!launchFailure.contains("\n"))
        #expect(!launchFailure.contains("/Users/me/private"))
        #expect(launchFailure.count <= 160)
        harness.runner.startError = nil
    }

    @Test func timeoutOversizedOutputAndLateCallbacksAreIgnored() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model

        // 超时 → failed("检查超时") 且 terminate 被调用，迟到回调不改状态。
        model.wikiLintTimeout = 0.05
        model.checkWiki()
        let timedOut = try #require(harness.runner.starts.last)
        let beforeTimeout = harness.runner.terminateCount
        try await waitUntil {
            if case let .failed(message) = model.wikiLintState {
                return message == WikiLintCLI.timeoutMessage
            }
            return false
        }
        #expect(harness.runner.terminateCount > beforeTimeout)
        timedOut.onStdout(lintJSON(pages: 1, counts: (0, 0, 0), issues: []))
        timedOut.onExit(0)
        #expect(model.wikiLintState == .failed(WikiLintCLI.timeoutMessage))
        #expect(!model.isRunning)

        // stdout 超过 8 MiB → 终止并 failed("检查结果过大，已中断")，迟到 exit 被忽略。
        model.wikiLintTimeout = 5
        model.checkWiki()
        let oversized = try #require(harness.runner.starts.last)
        let beforeOversize = harness.runner.terminateCount
        let halfSize = WikiLintCLI.maxOutputBytes / 2
        oversized.onStdout(String(repeating: "a", count: halfSize))
        #expect(model.wikiLintState == .loading)
        oversized.onStdout(String(repeating: "b", count: halfSize + 1))
        #expect(harness.runner.terminateCount > beforeOversize)
        #expect(model.wikiLintState == .failed(WikiLintCLI.oversizedMessage))
        oversized.onStdout("late")
        oversized.onExit(0)
        #expect(model.wikiLintState == .failed(WikiLintCLI.oversizedMessage))

        // 重新检查取消旧进程；旧代次 stdout / exit 被丢弃。
        model.checkWiki()
        let first = try #require(harness.runner.starts.last)
        first.onStdout(lintJSON(pages: 1, counts: (0, 0, 0), issues: []))
        first.onExit(0)
        guard case .loaded = model.wikiLintState else {
            Issue.record("应先加载成功")
            return
        }
        let beforeRecheck = harness.runner.terminateCount
        model.checkWiki()
        #expect(harness.runner.terminateCount > beforeRecheck)
        #expect(model.wikiLintState == .loading)
        let second = try #require(harness.runner.starts.last)
        #expect(harness.runner.starts.count >= 2)
        first.onStdout(lintJSON(pages: 9, counts: (9, 0, 0), issues: []))
        first.onExit(0)
        #expect(model.wikiLintState == .loading)
        let newJSON = lintJSON(
            pages: 1,
            counts: (0, 0, 0),
            issues: []
        )
        second.onStdout(newJSON)
        second.onExit(0)
        guard case let .loaded(response) = model.wikiLintState else {
            Issue.record("新代次应 loaded")
            return
        }
        #expect(response.pages == 1)
    }

    @Test func reloadRootBinaryAndCancelResetWhileSectionSwitchPreservesResult() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let json = lintJSON(
            pages: 2,
            counts: (0, 1, 0),
            issues: [issueJSON(level: "warn", code: "link.dangling", page: "a.md", message: "悬空链接")]
        )
        model.checkWiki()
        var start = try #require(harness.runner.starts.last)
        start.onStdout(json)
        start.onExit(0)
        #expect(model.wikiLintState.response != nil)

        // 仅切换页面保留结果，不自动发起进程。
        let startsBeforeSection = harness.runner.starts.count
        model.section = .settings
        model.section = .doctor
        #expect(model.wikiLintState.response != nil)
        #expect(harness.runner.starts.count == startsBeforeSection)

        // cancelWikiLint 终止并回到 idle。
        let beforeCancel = harness.runner.terminateCount
        model.cancelWikiLint()
        #expect(harness.runner.terminateCount > beforeCancel)
        #expect(model.wikiLintState == .idle)
        #expect(model.wikiLintOpenNotice == nil)

        // reload() 清理 loaded 状态。
        model.checkWiki()
        start = try #require(harness.runner.starts.last)
        start.onStdout(json)
        start.onExit(0)
        #expect(model.wikiLintState.response != nil)
        model.reload(scanVault: false)
        #expect(model.wikiLintState == .idle)

        // 加载中通过 applyHomeOverride 切根：终止旧进程、回到 idle、旧回调丢弃。
        model.checkWiki()
        let stale = try #require(harness.runner.starts.last)
        let beforeRootChange = harness.runner.terminateCount
        let newHome = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftWikiLintNewHome-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(
            at: newHome.appendingPathComponent("chatsift-knowledge/wiki", isDirectory: true),
            withIntermediateDirectories: true
        )
        defer { try? FileManager.default.removeItem(at: newHome) }
        model.applyHomeOverride(newHome.path)
        #expect(harness.runner.terminateCount > beforeRootChange)
        #expect(model.wikiLintState == .idle)
        stale.onStdout(json)
        stale.onExit(0)
        #expect(model.wikiLintState == .idle)

        // 二进制变化经由 reload 清理并终止在途进程。
        model.checkWiki()
        #expect(model.wikiLintState == .loading)
        let beforeBinary = harness.runner.terminateCount
        model.binaryResolver = { _ in URL(fileURLWithPath: "/bin/echo") }
        model.reload(scanVault: false)
        #expect(model.binaryURL?.path == "/bin/echo")
        #expect(harness.runner.terminateCount > beforeBinary)
        #expect(model.wikiLintState == .idle)
    }

    @Test func openRevealCopyAndReportPathsUseInjectedActionsAndCurrentRoot() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let concepts = harness.wikiRoot.appendingPathComponent("concepts", isDirectory: true)
        try FileManager.default.createDirectory(at: concepts, withIntermediateDirectories: true)
        let pageA = concepts.appendingPathComponent("a.md")
        try "A".write(to: pageA, atomically: true, encoding: .utf8)
        let todo = harness.wikiRoot.appendingPathComponent("TODO.md")
        try "TODO".write(to: todo, atomically: true, encoding: .utf8)
        let outside = harness.home.appendingPathComponent("outside.md")
        try "OUT".write(to: outside, atomically: true, encoding: .utf8)
        try FileManager.default.createSymbolicLink(
            at: harness.wikiRoot.appendingPathComponent("escape.md"),
            withDestinationURL: outside
        )
        try FileManager.default.createDirectory(
            at: harness.wikiRoot.appendingPathComponent("dir"),
            withIntermediateDirectories: true
        )
        let resolvedWiki = harness.wikiRoot.resolvingSymlinksInPath().standardizedFileURL

        let validA = LintIssue(level: .warn, code: "link.dangling", page: "concepts/a.md", message: "悬空链接")
        model.openWikiLintIssue(validA)
        #expect(harness.opener.urls.count == 1)
        #expect(harness.opener.urls.last?.path == resolvedWiki.appendingPathComponent("concepts/a.md").path)
        #expect(model.wikiLintOpenNotice == nil)

        let validTodo = LintIssue(level: .info, code: "todo.expired", page: "TODO.md", message: "过期待办")
        model.revealWikiLintIssue(validTodo)
        #expect(harness.revealer.urls.count == 1)
        #expect(harness.revealer.urls.last?.path == resolvedWiki.appendingPathComponent("TODO.md").path)

        // 非法 / 越界 / 目录 / 不存在：不调用 opener / revealer，写入 notice，不写日志 / 通知。
        let logsBeforeInvalid = model.logs.count
        let notificationsBeforeInvalid = harness.sender.messages.count
        let invalidPages = ["../outside.md", "/etc/hosts", "escape.md", "dir", "missing.md", ""]
        for page in invalidPages {
            model.openWikiLintIssue(LintIssue(level: .warn, code: "x", page: page, message: "越界"))
            #expect(harness.opener.urls.count == 1)
            #expect(model.wikiLintOpenNotice == WikiLintCLI.rejectedPathHint)
            model.revealWikiLintIssue(LintIssue(level: .warn, code: "x", page: page, message: "越界"))
            #expect(harness.revealer.urls.count == 1)
            #expect(model.wikiLintOpenNotice == WikiLintCLI.rejectedPathHint)
        }
        #expect(model.logs.count == logsBeforeInvalid)
        #expect(harness.sender.messages.count == notificationsBeforeInvalid)
        #expect(!WikiLintCLI.rejectedPathHint.contains("/"))
        // 成功定位清除 notice。
        model.openWikiLintIssue(validA)
        #expect(harness.opener.urls.count == 2)
        #expect(model.wikiLintOpenNotice == nil)

        // 路径文案不含绝对路径；打开报告按知识库根拼接，不信任 JSON path、不读正文、不改 state。
        let report = harness.knowledgeRoot.appendingPathComponent("outputs").appendingPathComponent("lint.md")
        try FileManager.default.createDirectory(at: report.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data([0xFF, 0xFE, 0x00]).write(to: report)
        let json = lintJSON(
            pages: 1,
            counts: (0, 0, 1),
            issues: [issueJSON(level: "info", code: "todo.expired", page: "TODO.md", message: "过期待办")]
        )
        model.checkWiki()
        let start = try #require(harness.runner.starts.last)
        start.onStdout(json)
        start.onExit(0)
        guard case let .loaded(responseBefore) = model.wikiLintState else {
            Issue.record("应 loaded")
            return
        }
        model.openWikiLintReport()
        #expect(harness.reportOpener.urls.count == 1)
        #expect(harness.reportOpener.urls.last?.path == report.path)
        #expect(harness.reportOpener.urls.last?.path.contains("/tmp/evil") == false)
        #expect(model.wikiLintState == .loaded(responseBefore))
        #expect(model.wikiLintOpenNotice == nil)

        // 报告缺失：不调用 reportOpener，设置提示，state 不变。
        try FileManager.default.removeItem(at: report)
        model.openWikiLintReport()
        #expect(harness.reportOpener.urls.count == 1)
        #expect(model.wikiLintOpenNotice == WikiLintCLI.missingReportHint)
        #expect(model.wikiLintState == .loaded(responseBefore))
    }

    @Test func fallbackLogButtonCallsLegacyWikiLintAndMainQueueBusyKeepsNotice() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model

        // 主任务队列正常执行 sift wiki lint（原「Wiki 体检」行为不变）。
        model.wikiLint()
        #expect(harness.box.calls == [["wiki", "lint"]])
        #expect(harness.runner.starts.isEmpty)
        try await waitUntil { !model.isRunning }
        #expect(model.logs.contains { $0.text.contains("$ sift wiki lint") })
        #expect(model.history.first?.command == "wiki")

        // 主任务忙时沿用既有占用提示，不启动额外结构化检查。
        harness.box.calls.removeAll()
        harness.box.handler = { _ in (0, nil, true) }
        model.run("其他长任务", arguments: ["doctor"])
        #expect(model.isRunning)
        let startsBefore = harness.runner.starts.count
        let logsBefore = model.logs.count
        model.wikiLint()
        #expect(model.runningTask == "其他长任务")
        #expect(harness.box.calls == [["doctor"]])
        #expect(harness.runner.starts.count == startsBefore)
        #expect(model.logs.count > logsBefore)
        #expect(model.logs.contains { $0.text.contains("还有一条命令在跑") })
        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
    }

    @Test func mainTaskRunningAllowsIndependentCheckAndDoesNotPolluteState() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { _ in (0, nil, true) }
        model.run("其他长任务", arguments: ["doctor"])
        #expect(model.isRunning)
        #expect(model.runningTask == "其他长任务")
        let logsBefore = model.logs.count
        let historyBefore = model.history.count
        let checksBefore = model.doctorChecks

        model.checkWiki()
        #expect(harness.runner.starts.count == 1)
        #expect(model.wikiLintState == .loading)
        #expect(model.isRunning)
        #expect(model.progress?.command == "doctor")
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)
        #expect(model.doctorChecks == checksBefore)
        #expect(harness.sender.messages.isEmpty)

        let start = try #require(harness.runner.starts.last)
        start.onStdout(lintJSON(pages: 1, counts: (0, 0, 1), issues: [
            issueJSON(level: "info", code: "page.orphan", page: "a.md", message: "孤岛页")
        ]))
        start.onExit(0)
        guard case .loaded = model.wikiLintState else {
            Issue.record("结构化检查应 loaded")
            return
        }
        #expect(model.isRunning)
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)
        #expect(model.doctorChecks == checksBefore)
        #expect(harness.sender.messages.isEmpty)

        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
    }

    @Test func parseNearDuplicatesStrictlyAndFormatsSignals() throws {
        let withNear = lintJSONWithNear(
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "warn", code: "link.dangling", page: "concepts/a.md", message: "悬空链接"),
            ],
            nearRaw: "[\(nearEntryJSON()),\(nearEntryJSON(left: "concepts/c.md", right: "concepts/d.md", leftTitle: "Gamma", rightTitle: "Delta", score: 0.5, signalsJSON: "{\"shared_tags\":[],\"shared_sources\":[],\"title_overlap\":[],\"body_overlap\":0.0,\"shared_links\":[]}"))]"
        )
        let response = try #require(WikiLintCLI.parse(withNear))
        let items = try #require(response.nearDuplicates)
        #expect(items.count == 2)
        #expect(response.pages == 6)
        #expect(response.issues.count == 1)
        #expect(response.issues[0].code == "link.dangling")
        let first = items[0]
        #expect(first.left == "concepts/a.md")
        #expect(first.right == "concepts/b.md")
        #expect(first.leftTitle == "Alpha")
        #expect(first.rightTitle == "Beta")
        #expect(first.leftDisplayTitle == "Alpha")
        #expect(first.rightDisplayTitle == "Beta")
        #expect(first.score == 0.8123)
        #expect(first.scoreText == "0.81")
        #expect(first.signals.summary == "共享标签 tag-a、tag-b；共同来源 s1；标题词重合 alpha；正文重合度 0.50；共同双链 x")
        #expect(first.id != items[1].id)
        #expect(items[1].signals.summary == "无明显依据")
        #expect(items[1].scoreText == "0.50")

        // 未带 near_duplicates、为空数组、或显式 null 的区分。
        let plain = try #require(WikiLintCLI.parse(lintJSON(pages: 3, counts: (0, 0, 0), issues: [])))
        #expect(plain.nearDuplicates == nil)
        let empty = try #require(WikiLintCLI.parse(lintJSONWithNear(pages: 3, counts: (0, 0, 0), nearRaw: "[]")))
        #expect(empty.nearDuplicates == [])
        let nullNear = try #require(WikiLintCLI.parse(lintJSONWithNear(pages: 3, counts: (0, 0, 0), nearRaw: "null")))
        #expect(nullNear.nearDuplicates == nil)

        // 非法 near_duplicates 整份返回 nil（不展示半截结果）。
        let malformed: [String] = [
            "{}",
            "not-array",
            "[\(nearEntryJSON(left: ""))]",
            "[\(nearEntryJSON(right: "  "))]",
            "[\(nearEntryJSON(score: -1))]",
            "[{\"left\":\"a.md\",\"right\":\"b.md\",\"left_title\":\"A\",\"right_title\":\"B\",\"score\":0.5}]",
            "[{\"left\":\"a.md\",\"right\":\"b.md\",\"left_title\":\"A\",\"right_title\":\"B\",\"score\":\"high\",\"signals\":{\"shared_tags\":[],\"shared_sources\":[],\"title_overlap\":[],\"body_overlap\":0,\"shared_links\":[]}}]",
            "[{\"left\":\"a.md\",\"right\":\"b.md\",\"left_title\":\"A\",\"right_title\":\"B\",\"score\":0.5,\"signals\":{\"shared_tags\":\"x\",\"shared_sources\":[],\"title_overlap\":[],\"body_overlap\":0,\"shared_links\":[]}}]",
            "[\(nearEntryJSON(signalsJSON: "{\"shared_tags\":[],\"shared_sources\":[],\"title_overlap\":[],\"body_overlap\":-0.1,\"shared_links\":[]}"))]",
            "[\(nearEntryJSON(signalsJSON: "{\"shared_tags\":[],\"shared_sources\":[],\"title_overlap\":[],\"body_overlap\":0,\"shared_links\":[1]}"))]",
        ]
        for raw in malformed {
            let json = lintJSONWithNear(counts: (0, 0, 0), nearRaw: raw)
            #expect(WikiLintCLI.parse(json) == nil, "应当拒绝 near_duplicates=\(raw)")
        }
    }

    @Test func codeAndKeywordFilteringAndMarkdownExport() throws {
        let issues = [
            LintIssue(level: .error, code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title", occurrence: 0),
            LintIssue(level: .warn, code: "link.dangling", page: "concepts/a.md", message: "悬空链接 [[missing]]", occurrence: 1),
            LintIssue(level: .warn, code: "heading.duplicate", page: "concepts/a.md", message: "重复标题「概述」", occurrence: 2),
            LintIssue(level: .info, code: "page.orphan", page: "concepts/orphan.md", message: "孤岛页：没有入链", occurrence: 3),
            LintIssue(level: .info, code: "todo.expired", page: "TODO.md", message: "过期待办：2026-01-01", occurrence: 4),
        ]
        let counts = LintCounts(issues: issues)

        // code 与关键词（含大小写、多 token、页面路径与说明）均可命中。
        #expect(WikiLintCLI.orderedIssues(issues, query: "LINK").map(\.code) == ["link.dangling"])
        #expect(WikiLintCLI.orderedIssues(issues, query: "concepts/a.md").map(\.code) == ["link.dangling", "heading.duplicate"])
        #expect(WikiLintCLI.orderedIssues(issues, query: "link missing").map(\.code) == ["link.dangling"])
        #expect(WikiLintCLI.orderedIssues(issues, query: "frontmatter TITLE").map(\.code) == ["frontmatter.title"])
        #expect(WikiLintCLI.orderedIssues(issues, query: "   ").count == 5)
        #expect(WikiLintCLI.orderedIssues(issues, query: "no-such-token").isEmpty)
        #expect(WikiLintCLI.orderedIssues(issues, level: .warn, query: "重复").map(\.code) == ["heading.duplicate"])
        #expect(WikiLintCLI.orderedIssues(issues, level: .error, query: "link").isEmpty)
        #expect(WikiLintCLI.issueMatches(issues[3], query: "孤岛") == true)
        #expect(WikiLintCLI.issueMatches(issues[3], query: "page.orphan") == true)

        // 过滤后仍按 level 顺序分组并共享分页上限；计数仍可用全量统计。
        #expect(WikiLintCLI.visibleGroups(issues, query: "concepts/a").map(\.level) == [.warn])
        #expect(WikiLintCLI.visibleGroups(issues, query: "concepts/a").first?.issues.count == 2)
        #expect(WikiLintCLI.visibleIssues(issues, limit: 1, query: "concepts/a").count == 1)
        #expect(WikiLintCLI.visibleIssues(issues, limit: 1, query: "concepts/a").first?.code == "link.dangling")
        #expect(counts == LintCounts(error: 1, warn: 2, info: 2))

        // Markdown 导出：标题、全量摘要、筛选说明、分组、相对路径与 code，不含绝对路径。
        let allMarkdown = WikiLintCLI.markdownIssueList(pages: 6, counts: counts, issues: WikiLintCLI.orderedIssues(issues))
        #expect(allMarkdown.hasPrefix("# Wiki 检查问题清单\n"))
        #expect(allMarkdown.contains("检查 6 页 · 1 错误 · 2 警告 · 2 提示"))
        #expect(allMarkdown.contains("共 5 条"))
        #expect(allMarkdown.contains("## 错误（1）"))
        #expect(allMarkdown.contains("## 警告（2）"))
        #expect(allMarkdown.contains("## 提示（2）"))
        #expect(allMarkdown.contains("- `concepts/bad.md` — frontmatter 缺少 title（`frontmatter.title`）"))
        #expect(!allMarkdown.contains("/Users/"))

        let filtered = WikiLintCLI.orderedIssues(issues, level: .warn, query: "link")
        let filteredMarkdown = WikiLintCLI.markdownIssueList(
            pages: 6,
            counts: counts,
            issues: filtered,
            level: .warn,
            query: "link"
        )
        #expect(filteredMarkdown.contains("筛选：级别：警告；关键词：link"))
        #expect(filteredMarkdown.contains("共 1 条"))
        #expect(filteredMarkdown.contains("## 警告（1）"))
        #expect(filteredMarkdown.contains("`concepts/a.md`"))
        #expect(!filteredMarkdown.contains("frontmatter.title"))
        #expect(!filteredMarkdown.contains("heading.duplicate"))

        let emptyMarkdown = WikiLintCLI.markdownIssueList(pages: 6, counts: counts, issues: [], query: "no-match")
        #expect(emptyMarkdown.contains("共 0 条"))
        #expect(emptyMarkdown.contains("没有匹配的问题"))

        // 行内换行与反引号转义，保持列表结构稳定。
        let tricky = LintIssue(level: .warn, code: "c`d", page: "a`b.md", message: "第一行\n第二行", occurrence: 0)
        let escaped = WikiLintCLI.markdownIssueList(pages: 1, counts: LintCounts(warn: 1), issues: [tricky])
        #expect(escaped.contains("`a\\`b.md` — 第一行 第二行（`c\\`d`）"))

        // 近义重复候选分页与摘要。
        var manyNear: [LintNearDuplicate] = []
        for index in 0..<121 {
            manyNear.append(LintNearDuplicate(
                left: "pages/l-\(index).md",
                right: "pages/r-\(index).md",
                leftTitle: "L\(index)",
                rightTitle: "R\(index)",
                score: 0.5,
                signals: LintSignals(sharedTags: [], sharedSources: [], titleOverlap: [], bodyOverlap: 0, sharedLinks: []),
                occurrence: index
            ))
        }
        #expect(WikiLintCLI.visibleNearDuplicates(manyNear).count == 100)
        #expect(WikiLintCLI.visibleNearDuplicates(manyNear, limit: WikiLintCLI.nextLimit(100)).count == 121)
        #expect(WikiLintCLI.remainingCount(total: manyNear.count, shown: 100) == 21)
        #expect(WikiLintCLI.nearDuplicatesSummary([]) == "未发现近义重复候选")
        #expect(WikiLintCLI.nearDuplicatesSummary(manyNear) == "发现 121 对近义重复候选")
        #expect(Set(manyNear.map(\.id)).count == 121)
        #expect(WikiLintCLI.nearDuplicatesArguments == ["wiki", "lint", "--json", "--dry-run", "--near-duplicates"])
    }

    @Test func nearDuplicatesRequestUsesExplicitFlagAndKeepsMainResult() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        #expect(model.wikiLintNearDuplicatesState == .idle)

        // 主结果未加载时不能请求近义重复。
        model.checkWikiNearDuplicates()
        #expect(harness.runner.starts.isEmpty)
        #expect(model.wikiLintNearDuplicatesState == .idle)

        model.checkWiki()
        let mainStart = try #require(harness.runner.starts.last)
        let mainJSON = lintJSON(
            pages: 6,
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "error", code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title"),
                issueJSON(level: "warn", code: "link.dangling", page: "concepts/a.md", message: "悬空链接 [[missing]]"),
                issueJSON(level: "warn", code: "heading.duplicate", page: "concepts/a.md", message: "重复标题「概述」"),
                issueJSON(level: "info", code: "page.orphan", page: "concepts/orphan.md", message: "孤岛页：没有入链"),
                issueJSON(level: "info", code: "todo.expired", page: "TODO.md", message: "过期待办：2026-01-01"),
            ]
        )
        mainStart.onStdout(mainJSON)
        mainStart.onExit(1)
        guard case let .loaded(mainResponse) = model.wikiLintState else {
            Issue.record("主检查应 loaded")
            return
        }
        let logsBefore = model.logs.count
        let historyBefore = model.history.count
        let defaultsBefore = harness.defaults.persistentDomain(forName: harness.suite) ?? [:]

        // 显式开启：带 --near-duplicates 的第二次只读请求，保留主结果，不写日志 / 历史 / UserDefaults。
        model.checkWikiNearDuplicates()
        #expect(model.wikiLintNearDuplicatesState == .loading)
        #expect(model.wikiLintState == .loaded(mainResponse))
        #expect(model.wikiLintState.response?.nearDuplicates == nil)
        let nearStart = try #require(harness.runner.starts.last)
        #expect(nearStart.arguments == ["wiki", "lint", "--json", "--dry-run", "--near-duplicates"])
        #expect(nearStart.binary.path == "/usr/bin/true")
        #expect(nearStart.environment["SIFT_HOME"] == harness.home.path)
        #expect(nearStart.environment["NO_COLOR"] == "1")
        #expect(harness.box.calls.isEmpty)
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)
        let startsWhileLoading = harness.runner.starts.count
        model.checkWikiNearDuplicates()
        #expect(harness.runner.starts.count == startsWhileLoading)
        #expect(model.wikiLintNearDuplicatesState == .loading)

        let nearJSON = lintJSONWithNear(
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "error", code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title"),
            ],
            nearRaw: "[\(nearEntryJSON())]"
        )
        nearStart.onStdout(nearJSON)
        nearStart.onExit(1)
        guard case let .loaded(items) = model.wikiLintNearDuplicatesState else {
            Issue.record("近义重复应 loaded")
            return
        }
        #expect(items.count == 1)
        #expect(items[0].left == "concepts/a.md")
        #expect(items[0].right == "concepts/b.md")
        #expect(items[0].signals.summary.contains("共享标签"))
        #expect(model.wikiLintState == .loaded(mainResponse))
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)
        #expect((harness.defaults.persistentDomain(forName: harness.suite) ?? [:]) as NSDictionary == defaultsBefore as NSDictionary)
        #expect(harness.sender.messages.isEmpty)

        // 退出码 2 / 缺少 near_duplicates / 非 JSON → failed，主结果仍保留。
        model.checkWikiNearDuplicates()
        var start = try #require(harness.runner.starts.last)
        start.onStderr("usage: sift wiki lint ...\n")
        start.onExit(2)
        #expect(model.wikiLintNearDuplicatesState == .failed(WikiLintCLI.nearDuplicatesFallbackMessage))
        #expect(model.wikiLintState == .loaded(mainResponse))

        model.checkWikiNearDuplicates()
        start = try #require(harness.runner.starts.last)
        start.onStdout(mainJSON)
        start.onExit(0)
        #expect(model.wikiLintNearDuplicatesState == .failed(WikiLintCLI.nearDuplicatesFallbackMessage))
        #expect(model.wikiLintState == .loaded(mainResponse))

        // 超时 → 仅近义重复状态失败，主结果保留。
        model.wikiLintTimeout = 0.05
        model.checkWikiNearDuplicates()
        let timedOut = try #require(harness.runner.starts.last)
        let beforeTimeoutTerminate = harness.runner.terminateCount
        try await waitUntil {
            if case let .failed(message) = model.wikiLintNearDuplicatesState {
                return message == WikiLintCLI.timeoutMessage
            }
            return false
        }
        #expect(harness.runner.terminateCount > beforeTimeoutTerminate)
        #expect(model.wikiLintState == .loaded(mainResponse))
        timedOut.onStdout(lintJSONWithNear(nearRaw: "[\(nearEntryJSON())]"))
        timedOut.onExit(0)
        #expect(model.wikiLintNearDuplicatesState == .failed(WikiLintCLI.timeoutMessage))
        #expect(model.wikiLintState == .loaded(mainResponse))

        // 超大输出 → 仅近义重复状态失败，主结果保留。
        model.wikiLintTimeout = 5
        model.checkWikiNearDuplicates()
        let oversized = try #require(harness.runner.starts.last)
        let half = WikiLintCLI.maxOutputBytes / 2
        oversized.onStdout(String(repeating: "a", count: half))
        #expect(model.wikiLintNearDuplicatesState == .loading)
        oversized.onStdout(String(repeating: "b", count: half + 1))
        #expect(model.wikiLintNearDuplicatesState == .failed(WikiLintCLI.oversizedMessage))
        #expect(model.wikiLintState == .loaded(mainResponse))
        oversized.onExit(0)
        #expect(model.wikiLintNearDuplicatesState == .failed(WikiLintCLI.oversizedMessage))

        // 取消近义重复请求保留主结果；迟到回调被丢弃；清空开关回到 idle。
        model.checkWikiNearDuplicates()
        let cancelledStart = try #require(harness.runner.starts.last)
        let beforeCancel = harness.runner.terminateCount
        model.cancelWikiLintNearDuplicates()
        #expect(harness.runner.terminateCount > beforeCancel)
        #expect(model.wikiLintNearDuplicatesState == .idle)
        #expect(model.wikiLintState == .loaded(mainResponse))
        cancelledStart.onStdout(nearJSON)
        cancelledStart.onExit(0)
        #expect(model.wikiLintNearDuplicatesState == .idle)
        #expect(model.wikiLintState == .loaded(mainResponse))

        model.checkWikiNearDuplicates()
        let clearStart = try #require(harness.runner.starts.last)
        model.clearWikiLintNearDuplicates()
        #expect(model.wikiLintNearDuplicatesState == .idle)
        #expect(model.wikiLintState == .loaded(mainResponse))
        clearStart.onStdout(nearJSON)
        clearStart.onExit(0)
        #expect(model.wikiLintNearDuplicatesState == .idle)

        // 重新检查主结果会取消在途近义重复并清空近义重复结果。
        model.wikiLintTimeout = 2
        model.checkWikiNearDuplicates()
        let inFlight = try #require(harness.runner.starts.last)
        let beforeMainRecheck = harness.runner.terminateCount
        let startsBeforeRecheck = harness.runner.starts.count
        model.checkWiki()
        #expect(harness.runner.terminateCount > beforeMainRecheck)
        #expect(harness.runner.starts.count == startsBeforeRecheck + 1)
        #expect(model.wikiLintNearDuplicatesState == .idle)
        #expect(model.wikiLintState == .loading)
        #expect(harness.runner.starts.last?.arguments == WikiLintCLI.arguments)
        inFlight.onStdout(nearJSON)
        inFlight.onExit(0)
        #expect(model.wikiLintNearDuplicatesState == .idle)
        #expect(model.wikiLintState == .loading)

        // reload 同时清空主结果与近义重复状态。
        let refreshed = try #require(harness.runner.starts.last)
        refreshed.onStdout(mainJSON)
        refreshed.onExit(0)
        model.checkWikiNearDuplicates()
        let nearForReload = try #require(harness.runner.starts.last)
        nearForReload.onStdout(nearJSON)
        nearForReload.onExit(0)
        guard case .loaded = model.wikiLintNearDuplicatesState else {
            Issue.record("reload 前应 loaded")
            return
        }
        model.reload(scanVault: false)
        #expect(model.wikiLintState == .idle)
        #expect(model.wikiLintNearDuplicatesState == .idle)
    }

    @Test func sharedPageSafetyCopyMarkdownAndNearDuplicateOpening() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let concepts = harness.wikiRoot.appendingPathComponent("concepts", isDirectory: true)
        try FileManager.default.createDirectory(at: concepts, withIntermediateDirectories: true)
        let pageA = concepts.appendingPathComponent("a.md")
        try "A".write(to: pageA, atomically: true, encoding: .utf8)
        let pageB = concepts.appendingPathComponent("b.md")
        try "B".write(to: pageB, atomically: true, encoding: .utf8)
        try FileManager.default.createDirectory(at: harness.wikiRoot.appendingPathComponent("dir"), withIntermediateDirectories: true)
        let outside = harness.home.appendingPathComponent("outside.md")
        try "OUT".write(to: outside, atomically: true, encoding: .utf8)
        try FileManager.default.createSymbolicLink(
            at: harness.wikiRoot.appendingPathComponent("escape.md"),
            withDestinationURL: outside
        )
        let resolvedWiki = harness.wikiRoot.resolvingSymlinksInPath().standardizedFileURL
        let pasteboard = TextRecorder()
        model.wikiLintPasteboard = { pasteboard.record($0) }

        // 近义重复候选复用同一路径边界校验。
        model.openWikiLintPage("concepts/a.md")
        #expect(harness.opener.urls.count == 1)
        #expect(harness.opener.urls.last?.path == resolvedWiki.appendingPathComponent("concepts/a.md").path)
        #expect(model.wikiLintOpenNotice == nil)
        model.revealWikiLintPage("concepts/b.md")
        #expect(harness.revealer.urls.count == 1)
        #expect(harness.revealer.urls.last?.path == resolvedWiki.appendingPathComponent("concepts/b.md").path)
        model.copyWikiLintPath("concepts/b.md")
        #expect(pasteboard.texts == ["concepts/b.md"])
        for bad in ["../outside.md", "/etc/hosts", "escape.md", "dir", "missing.md", ""] {
            model.openWikiLintPage(bad)
            #expect(harness.opener.urls.count == 1)
            #expect(model.wikiLintOpenNotice == WikiLintCLI.rejectedPathHint)
            model.revealWikiLintPage(bad)
            #expect(harness.revealer.urls.count == 1)
            #expect(model.wikiLintOpenNotice == WikiLintCLI.rejectedPathHint)
        }
        pasteboard.texts.removeAll()
        model.copyWikiLintPath("")
        model.copyWikiLintPath("/etc/hosts")
        #expect(pasteboard.texts.isEmpty)

        // 复制当前筛选为 Markdown：仅命中筛选的条目，不写回主状态。
        let json = lintJSON(
            pages: 6,
            counts: (1, 2, 2),
            issues: [
                issueJSON(level: "error", code: "frontmatter.title", page: "concepts/bad.md", message: "frontmatter 缺少 title"),
                issueJSON(level: "warn", code: "link.dangling", page: "concepts/a.md", message: "悬空链接 [[missing]]"),
                issueJSON(level: "warn", code: "heading.duplicate", page: "concepts/a.md", message: "重复标题「概述」"),
                issueJSON(level: "info", code: "page.orphan", page: "concepts/orphan.md", message: "孤岛页：没有入链"),
                issueJSON(level: "info", code: "todo.expired", page: "TODO.md", message: "过期待办：2026-01-01"),
            ]
        )
        model.checkWiki()
        let start = try #require(harness.runner.starts.last)
        start.onStdout(json)
        start.onExit(1)
        guard case let .loaded(responseBefore) = model.wikiLintState else {
            Issue.record("应 loaded")
            return
        }
        pasteboard.texts.removeAll()
        model.copyWikiLintMarkdown(level: .warn, query: "link")
        #expect(pasteboard.texts.count == 1)
        let markdown = try #require(pasteboard.texts.first)
        #expect(markdown.contains("筛选：级别：警告；关键词：link"))
        #expect(markdown.contains("共 1 条"))
        #expect(markdown.contains("- `concepts/a.md` — 悬空链接 [[missing]]（`link.dangling`）"))
        #expect(!markdown.contains("concepts/bad.md"))
        #expect(!markdown.contains("/Users/"))

        pasteboard.texts.removeAll()
        model.copyWikiLintMarkdown(level: .error, query: "不存在")
        #expect(pasteboard.texts.isEmpty)
        model.copyWikiLintMarkdown(level: nil, query: "concepts/a")
        #expect(pasteboard.texts.count == 1)
        #expect(try #require(pasteboard.texts.first).contains("共 2 条"))
        #expect(model.wikiLintState == .loaded(responseBefore))
    }

    @Test func compileCompletionAutoRefreshesLoadedCheckOnly() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { _ in (0, nil, false) }

        // 未加载结构化结果时编译成功不自动发起检查。
        model.compileWiki()
        try await waitUntil { !model.isRunning && harness.box.calls == [["compile"]] }
        #expect(harness.runner.starts.isEmpty)
        #expect(model.wikiLintState == .idle)

        // 已加载后编译成功自动重新检查（参数保持标准只读参数，不带 --near-duplicates）。
        model.checkWiki()
        let initial = try #require(harness.runner.starts.last)
        initial.onStdout(lintJSON(pages: 6, counts: (0, 1, 0), issues: [
            issueJSON(level: "warn", code: "link.dangling", page: "a.md", message: "悬空链接"),
        ]))
        initial.onExit(0)
        #expect(model.wikiLintState.isLoaded)
        let startsBefore = harness.runner.starts.count
        model.compileWiki()
        #expect(harness.box.calls.last == ["compile"])
        try await waitUntil { harness.runner.starts.count == startsBefore + 1 }
        let refreshed = try #require(harness.runner.starts.last)
        #expect(refreshed.arguments == WikiLintCLI.arguments)
        #expect(model.wikiLintState == .loading)
        let refreshedJSON = lintJSON(pages: 7, counts: (0, 0, 0), issues: [])
        refreshed.onStdout(refreshedJSON)
        refreshed.onExit(0)
        guard case let .loaded(response) = model.wikiLintState else {
            Issue.record("刷新后应 loaded")
            return
        }
        #expect(response.pages == 7)
        try await waitUntil { !model.isRunning }

        // 编译失败不自动刷新，且保留/清空行为不误触发。
        model.checkWiki()
        let loaded = try #require(harness.runner.starts.last)
        loaded.onStdout(lintJSON(pages: 3, counts: (0, 0, 0), issues: []))
        loaded.onExit(0)
        #expect(model.wikiLintState.isLoaded)
        harness.box.handler = { _ in (1, "compile failed", false) }
        let startsBeforeFailure = harness.runner.starts.count
        model.compileWiki()
        try await waitUntil { !model.isRunning }
        #expect(harness.runner.starts.count == startsBeforeFailure)
        #expect(model.wikiLintState == .idle)
    }

    @Test func generateReportRequiresExplicitCallOpensOnlyOnSuccessAndClearsFlag() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let report = harness.knowledgeRoot.appendingPathComponent("outputs").appendingPathComponent("lint.md")
        let outputs = report.deletingLastPathComponent()

        // 主任务忙时不排队、不设置待打开标记。
        harness.box.handler = { _ in (0, nil, true) }
        model.run("其他长任务", arguments: ["doctor"])
        let busyLogs = model.logs.count
        model.generateWikiLintReport()
        #expect(harness.box.calls == [["doctor"]])
        #expect(model.logs.count > busyLogs)
        #expect(model.logs.contains { $0.text.contains("还有一条命令在跑") })
        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
        #expect(harness.reportOpener.urls.isEmpty)

        // 成功：生成写入 outputs/lint.md 后自动打开。
        harness.box.calls.removeAll()
        harness.box.handler = { arguments in
            if arguments == ["wiki", "lint"] {
                try? FileManager.default.createDirectory(at: outputs, withIntermediateDirectories: true)
                try? "report".write(to: report, atomically: true, encoding: .utf8)
                return (0, "done", true)
            }
            return (0, nil, false)
        }
        model.generateWikiLintReport()
        #expect(harness.box.calls == [["wiki", "lint"]])
        #expect(harness.reportOpener.urls.isEmpty)
        harness.box.pendingExit?(0)
        try await waitUntil { harness.reportOpener.urls.count == 1 }
        #expect(harness.reportOpener.urls.last?.path == report.path)
        try await waitUntil { !model.isRunning }

        // 标记已清除：后续原「Wiki 体检」成功不会自动再次打开。
        harness.box.handler = { _ in (0, nil, false) }
        model.wikiLint()
        try await waitUntil { !model.isRunning }
        #expect(harness.reportOpener.urls.count == 1)

        // 失败：不打开报告，并清除标记；之后原「Wiki 体检」成功也不会自动打开。
        try FileManager.default.removeItem(at: report)
        harness.box.handler = { _ in (1, "lint failed", true) }
        model.generateWikiLintReport()
        #expect(model.isRunning)
        harness.box.pendingExit?(1)
        try await waitUntil { !model.isRunning }
        #expect(harness.reportOpener.urls.count == 1)

        try FileManager.default.createDirectory(at: outputs, withIntermediateDirectories: true)
        try "report".write(to: report, atomically: true, encoding: .utf8)
        harness.box.handler = { _ in (0, nil, false) }
        model.wikiLint()
        try await waitUntil { !model.isRunning }
        #expect(harness.reportOpener.urls.count == 1)
        #expect(model.logs.contains { $0.text.contains("sift wiki lint") })
    }

    @Test func doctorParserAndDoctorChecksRegression() async throws {
        #expect(DoctorParser.parseHeader("✅ 知识库正常")?.0 == .ok)
        #expect(DoctorParser.parseHeader("✅ 知识库正常")?.1 == "知识库正常")
        #expect(DoctorParser.parseHeader("⚠️ 模型未配置")?.0 == .warn)
        #expect(DoctorParser.parseHeader("⚠ 缺少 Hook")?.0 == .warn)
        #expect(DoctorParser.parseHeader("❌ 找不到知识库")?.0 == .fail)
        #expect(DoctorParser.parseHeader("✅ 会话排除规则：未配置（默认不生效）")?.0 == .ok)
        #expect(DoctorParser.parseHeader("✅ 会话排除规则：2 条生效")?.0 == .ok)
        #expect(DoctorParser.parseHeader("⚠️ 会话排除配置无效（已阻止总结与 hook 写盘）")?.0 == .warn)
        #expect(DoctorParser.parseHeader("✅ hook 运行记录：暂无触发记录")?.0 == .ok)
        #expect(DoctorParser.parseHeader("✅ hook 运行记录：最近写入 2026-12-29 16:40:12（claude）")?.0 == .ok)
        #expect(DoctorParser.parseHeader("✅ hook 运行记录：最近 2026-12-29 16:40:12 · claude · 已写入")?.0 == .ok)
        #expect(DoctorParser.parseHeader("⚠️ 最近一次 hook 触发失败（claude 写入失败）")?.0 == .warn)
        #expect(DoctorParser.parseHeader("⚠️ hook 运行记录文件损坏（不影响 hook 运行）")?.0 == .warn)
        #expect(DoctorParser.parseHeader("普通文本") == nil)
        #expect(DoctorParser.isDetail("   详情一行"))
        #expect(!DoctorParser.isDetail("普通文本"))

        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let output = """
        ❌ 找不到知识库
           在设置中指定 sift 路径
        ⚠️ 模型未配置
           缺少 API Key
        ✅ Hook 已安装

        """
        harness.box.handler = { _ in (0, output, false) }
        model.doctor()
        #expect(model.doctorChecks.map(\.level) == [.fail, .warn, .ok])
        #expect(model.doctorChecks[0].title == "找不到知识库")
        #expect(model.doctorChecks[0].detail == "在设置中指定 sift 路径")
        #expect(model.doctorChecks[1].title == "模型未配置")
        #expect(model.doctorChecks[1].detail == "缺少 API Key")
        #expect(model.doctorChecks[2].title == "Hook 已安装")
        try await waitUntil { !model.isRunning }
    }

    // MARK: - 视图辅助 / 真实 runner 约定

    @Test func realRunnerProtocolSharesStreamBufferAndArgumentsContract() {
        #expect(WikiLintCLI.arguments == ["wiki", "lint", "--json", "--dry-run"])
        #expect(WikiLintCLI.reportArguments == ["wiki", "lint"])
        #expect(WikiLintCLI.pageSize == 100)
        #expect(WikiLintCLI.maxOutputBytes == 8 * 1024 * 1024)
        #expect(WikiLintCLI.fallbackMessage == "当前 sift CLI 不支持结构化 Wiki 检查，可改用日志方式")
        #expect(WikiLintCLI.rejectedPathHint == "该页面不在 Wiki 目录下或已不存在，已忽略")
        #expect(WikiLintCLI.missingReportHint == "还没有 outputs/lint.md，可先用「Wiki 体检」生成完整报告")
        #expect(WikiLintCLI.oversizedMessage == "检查结果过大，已中断")
        #expect(WikiLintCLI.timeoutMessage == "检查超时")
        let runner = WikiLintRunner()
        runner.terminateAll()
        #expect(FileManager.default.temporaryDirectory.path.isEmpty == false)
    }
}
