import Foundation
import Testing
@testable import ChatSift

private final class FakeSearchRunner: SearchProcessRunning {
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

    func start(
        binary: URL,
        arguments: [String],
        environment: [String: String],
        onStdout: @escaping (String) -> Void,
        onStderr: @escaping (String) -> Void,
        onExit: @escaping (Int32) -> Void
    ) throws {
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

@Suite("本地搜索")
@MainActor
struct SearchTests {
    private func makeModel(binary: String? = "/usr/bin/true") throws -> (
        AppModel, FakeSearchRunner, UserDefaults, String, URL
    ) {
        let suite = "ChatSiftSearchTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        if let binary {
            defaults.set(binary, forKey: "siftBinaryPath")
        }
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftSearchHome-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        let model = AppModel(defaults: defaults)
        model.homeOverride = home.path
        let fake = FakeSearchRunner()
        model.searchRunner = fake
        model.searchDebounce = 0.01
        model.searchTimeout = 2
        return (model, fake, defaults, suite, home)
    }

    private func cleanup(_ defaults: UserDefaults, _ suite: String, _ home: URL) {
        defaults.removePersistentDomain(forName: suite)
        try? FileManager.default.removeItem(at: home)
    }

    private func waitUntil(
        attempts: Int = 400,
        _ condition: @escaping () -> Bool
    ) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        Issue.record("等待条件超时")
    }

    private func successJSON(query: String = "git", title: String = "Git") -> String {
        let hits = """
        [{"scope":"wiki","path":"/tmp/a.md","title":"\(title)","kind":"concept","source":"","day":"","updated":"2026-12-05","score":6,"snippet":"用 git 管理分支"}]
        """
        return """
        {"query":"\(query)","scope":"all","hits":\(hits),"truncated":false}
        """
    }

    // MARK: - 纯逻辑

    @Test func decodeResponseWithDefaultsAndKindLabels() throws {
        let json = """
        {
          "query": "git",
          "scope": "all",
          "hits": [
            {
              "scope": "daily",
              "path": "/tmp/2026-12-01-codex.md",
              "title": "Codex 会话",
              "kind": "session",
              "source": "codex",
              "day": "2026-12-01",
              "updated": "2026-12-02",
              "score": 8,
              "snippet": "讨论了 git worktree"
            }
          ]
        }
        """
        let response = try #require(SearchCLI.parseResponse(Data(json.utf8)))
        #expect(response.query == "git")
        #expect(response.scope == "all")
        #expect(response.truncated == false)
        #expect(response.hits.count == 1)
        let hit = try #require(response.hits.first)
        #expect(hit.id == "/tmp/2026-12-01-codex.md")
        #expect(hit.kind == "session")
        #expect(hit.source == "codex")
        #expect(hit.day == "2026-12-01")

        #expect(SearchKind.label(for: "concept") == "概念")
        #expect(SearchKind.label(for: "entity") == "实体")
        #expect(SearchKind.label(for: "skill") == "技能")
        #expect(SearchKind.label(for: "synthesis") == "合成")
        #expect(SearchKind.label(for: "session") == "每日笔记")
        #expect(SearchKind.label(for: "todo") == "待办")
        #expect(SearchKind.label(for: "daily-source") == "日汇总")
        #expect(SearchKind.label(for: "unknown") == "其他")

        #expect(SearchCLI.parseResponse(Data("not json".utf8)) == nil)
    }

    @Test func decodeResponseIgnoresUnknownFieldsAndRejectsMissingFields() throws {
        let json = """
        {
          "query": "git",
          "scope": "wiki",
          "extra": {"nested": [1, 2, 3]},
          "hits": [
            {
              "scope": "wiki",
              "path": "/tmp/a.md",
              "title": "Git",
              "kind": "concept",
              "source": "",
              "day": "",
              "updated": "2026-12-05",
              "score": 6,
              "snippet": "git",
              "unknownField": true
            }
          ],
          "truncated": true
        }
        """
        let response = try #require(SearchCLI.parseResponse(Data(json.utf8)))
        #expect(response.truncated == true)
        #expect(response.hits.count == 1)

        let missing = """
        {"query":"git","scope":"all","hits":[{"scope":"wiki","path":"/tmp/a.md","title":"Git"}]}
        """
        #expect(SearchCLI.parseResponse(Data(missing.utf8)) == nil)

        let missingTop = """
        {"query":"git","scope":"all"}
        """
        #expect(SearchCLI.parseResponse(Data(missingTop.utf8)) == nil)
    }

    @Test func argumentsMatchCLIContract() {
        #expect(SearchScope.all.rawValue == "all")
        #expect(SearchScope.wiki.rawValue == "wiki")
        #expect(SearchScope.daily.rawValue == "daily")
        #expect(SearchScope.all.title == "全部")
        #expect(SearchScope.wiki.title == "Wiki")
        #expect(SearchScope.daily.title == "每日笔记")
        #expect(
            SearchCLI.arguments(scope: .wiki, query: "-dash 词")
                == ["search", "--json", "--scope", "wiki", "--limit", "20", "--", "-dash 词"]
        )
    }

    @Test func errorMessageIsSingleLineAndTruncated() {
        let long = String(repeating: "错", count: 300)
        let message = SearchCLI.errorMessage(stderr: "\n  first \(long)  \nsecond line\n", exitCode: 2)
        #expect(message.contains("first"))
        #expect(message.contains("…"))
        #expect(!message.contains("second line"))
        #expect(!message.contains("\n"))
        #expect(message.count <= 170)

        let fallback = SearchCLI.errorMessage(stderr: "", stdout: "", exitCode: 5)
        #expect(fallback.contains("5"))
    }

    @Test func highlightNeedlesIncludeCJKBigrams() {
        let needles = SearchHighlight.needles(for: "git 搜索")
        #expect(needles.contains("git"))
        #expect(needles.contains("搜索"))
        #expect(needles.filter { $0 == "搜索" }.count == 1)
        #expect(SearchHighlight.needles(for: "   ").isEmpty)
    }

    @Test func selectionMoveClampsAtEdges() {
        #expect(SearchSelection.initialIndex(count: 0) == nil)
        #expect(SearchSelection.initialIndex(count: 3) == 0)
        #expect(SearchSelection.move(current: nil, delta: 1, count: 0) == nil)
        #expect(SearchSelection.move(current: nil, delta: 1, count: 3) == 0)
        #expect(SearchSelection.move(current: nil, delta: -1, count: 3) == 2)
        #expect(SearchSelection.move(current: 1, delta: 1, count: 3) == 2)
        #expect(SearchSelection.move(current: 2, delta: 1, count: 3) == 2)
        #expect(SearchSelection.move(current: 0, delta: -1, count: 3) == 0)
        #expect(SearchSelection.move(current: 9, delta: 1, count: 3) == 0)
    }

    @Test func sectionIsInSidebarWithShortcut() {
        #expect(AppSection.workspace.contains(.search))
        #expect(AppSection.search.title == "搜索")
        #expect(AppSection.search.shortcutHint == "⌘9")
        #expect(AppSection.search.symbol == "magnifyingglass")
        #expect(AppSection.maintenance.contains(.search) == false)
    }

    // MARK: - AppModel 行为

    @Test func debounceThenLoadAndKeepMainQueueIdle() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 0.06
        model.searchQuery = "git"
        #expect(fake.starts.isEmpty)
        #expect(model.searchState == .loading)

        try await waitUntil { fake.starts.count == 1 }
        #expect(model.searchState == .loading)
        let start = fake.starts[0]
        #expect(start.arguments == ["search", "--json", "--scope", "all", "--limit", "20", "--", "git"])
        #expect(start.environment["NO_COLOR"] == "1")

        start.onStdout(successJSON())
        start.onExit(0)
        try await waitUntil { model.searchState.response != nil }
        let response = try #require(model.searchState.response)
        #expect(response.hits.count == 1)
        #expect(response.hits[0].title == "Git")
        #expect(!model.isRunning)
        #expect(model.queueStatus == nil)
    }

    @Test func submitSearchSkipsDebounceAndCancelsPendingTimer() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "first"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        #expect(fake.starts[0].arguments.last == "first")

        // 再改一次输入但不提交，旧防抖被取消，不会多起进程。
        model.searchQuery = "second"
        try await Task.sleep(nanoseconds: 80_000_000)
        #expect(fake.starts.count == 1)
    }

    @Test func staleGenerationIsDroppedAndOldChildTerminated() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchTimeout = 5
        model.searchQuery = "old"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        let old = fake.starts[0]
        let terminationsBefore = fake.terminateCount

        model.searchQuery = "new"
        model.submitSearch()
        #expect(fake.starts.count == 2)
        #expect(fake.terminateCount > terminationsBefore)
        let current = fake.starts[1]
        #expect(current.arguments.last == "new")

        old.onStdout(successJSON(query: "old", title: "旧结果"))
        old.onExit(0)
        #expect(model.searchState.isLoading)
        #expect(model.searchState.response == nil)

        // 只改输入不提交时，旧代次响应仍未到达也不能覆盖。
        model.searchQuery = "newer"
        old.onStdout(successJSON(query: "old", title: "更旧结果"))
        old.onExit(0)
        #expect(model.searchState.isLoading)
        #expect(model.searchState.response == nil)

        current.onStdout(successJSON(query: "new", title: "新结果"))
        current.onExit(0)
        #expect(model.searchState.isLoading)
        #expect(model.searchState.response == nil)

        model.submitSearch()
        #expect(fake.starts.count == 3)
        let latest = fake.starts[2]
        #expect(latest.arguments.last == "newer")
        latest.onStdout(successJSON(query: "newer", title: "最新结果"))
        latest.onExit(0)
        let response = try #require(model.searchState.response)
        #expect(response.hits.first?.title == "最新结果")
    }

    @Test func scopeChangeTriggersImmediateSearch() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        model.searchScope = .wiki
        try await waitUntil { fake.starts.count == 2 }
        #expect(fake.starts[1].arguments.contains("wiki"))
    }

    @Test func timeoutFailsAndTerminatesChild() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 0
        model.searchTimeout = 0.05
        model.searchQuery = "slow"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        let before = fake.terminateCount
        try await waitUntil { model.searchState.errorMessage != nil }
        #expect(model.searchState.errorMessage?.contains("超时") == true)
        #expect(fake.terminateCount > before)
    }

    @Test func nonZeroExitReportsSanitizedStderr() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchQuery = "boom"
        model.submitSearch()
        let start = try #require(fake.starts.first)
        start.onStderr("Error: 第一行\n第二行\n")
        start.onExit(2)
        guard case let .failed(message) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(message.contains("第一行"))
        #expect(!message.contains("\n"))
    }

    @Test func invalidJSONOnExitZeroFails() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchQuery = "bad"
        model.submitSearch()
        let start = try #require(fake.starts.first)
        start.onStdout("not-json")
        start.onExit(0)
        #expect(model.searchState.errorMessage?.contains("解析") == true)
    }

    @Test func missingBinaryShowsUnavailableWithoutSpawning() async throws {
        let (model, fake, defaults, suite, home) = try makeModel(binary: nil)
        defer { cleanup(defaults, suite, home) }
        model.binaryResolver = { _ in nil }
        model.reload(scanVault: false)
        #expect(model.binaryURL == nil)
        model.searchQuery = "git"
        model.submitSearch()
        #expect(model.searchState == .unavailable)
        #expect(fake.starts.isEmpty)
    }

    @Test func blankQueryStaysIdleAndClearTerminates() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchQuery = "   "
        model.submitSearch()
        #expect(model.searchState == .idle)
        #expect(fake.starts.isEmpty)

        model.searchQuery = "git"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        let before = fake.terminateCount
        model.clearSearch()
        #expect(model.searchQuery.isEmpty)
        #expect(model.searchState == .idle)
        #expect(fake.terminateCount > before)
    }

    @Test func injectableOpenAndRevealClosuresReceiveHitURL() throws {
        let (model, _, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        var opened: [URL] = []
        var revealed: [URL] = []
        model.searchOpener = { opened.append($0) }
        model.searchRevealer = { revealed.append($0) }
        let hit = SearchHit(
            scope: "wiki",
            path: "/tmp/note.md",
            title: "Note",
            kind: "concept",
            source: "",
            day: "",
            updated: "2026-12-05",
            score: 1,
            snippet: ""
        )
        model.openSearchHit(hit)
        model.revealSearchHit(hit)
        #expect(opened == [URL(fileURLWithPath: "/tmp/note.md")])
        #expect(revealed == [URL(fileURLWithPath: "/tmp/note.md")])
    }

    @Test func cancelSearchWorkStopsChildAndPendingDebounce() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchQuery = "git"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        let before = fake.terminateCount
        model.cancelSearchWork()
        #expect(fake.terminateCount > before)

        // 防抖中取消后，即使等待也不会发起搜索。
        model.clearSearch()
        model.searchDebounce = 0.05
        let starts = fake.starts.count
        model.searchQuery = "later"
        model.cancelSearchWork()
        try await Task.sleep(nanoseconds: 120_000_000)
        #expect(fake.starts.count == starts)
    }

    @Test func UTF8StreamBufferHandlesSplitMultibyteCharacter() {
        let buffer = UTF8StreamBuffer()
        let data = Data("中文结果".utf8)
        let split = data.prefix(4) // 第二个字被切开
        let first = buffer.append(Data(split))
        #expect(first == "中")
        let rest = Data(data.dropFirst(4))
        let second = buffer.append(rest) + buffer.flush()
        #expect(second == "文结果")
    }
}
