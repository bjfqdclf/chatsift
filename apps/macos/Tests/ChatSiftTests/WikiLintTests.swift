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

    @Test func doctorParserAndDoctorChecksRegression() async throws {
        #expect(DoctorParser.parseHeader("✅ 知识库正常")?.0 == .ok)
        #expect(DoctorParser.parseHeader("✅ 知识库正常")?.1 == "知识库正常")
        #expect(DoctorParser.parseHeader("⚠️ 模型未配置")?.0 == .warn)
        #expect(DoctorParser.parseHeader("⚠ 缺少 Hook")?.0 == .warn)
        #expect(DoctorParser.parseHeader("❌ 找不到知识库")?.0 == .fail)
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
