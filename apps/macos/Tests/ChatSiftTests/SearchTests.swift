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
        attempts: Int = 2000,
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
        #expect(fallback.contains("已有任务正在运行"))
        #expect(!fallback.contains("退出码"))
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

    private func makeHit(path: String = "/tmp/a.md", projects: [String] = []) -> SearchHit {
        SearchHit(
            scope: "wiki",
            path: path,
            title: "Hit",
            kind: "concept",
            source: "",
            day: "",
            updated: "2026-12-05",
            score: 1,
            snippet: "",
            projects: projects
        )
    }

    @Test func decodeProjectsToleratesMissingNullNonArrayAndMixedTypes() throws {
        let json = """
        {
          "query": "git",
          "scope": "all",
          "hits": [
            {"scope":"wiki","path":"/tmp/a.md","title":"A","kind":"concept","source":"","day":"","updated":"2026-12-05","score":1,"snippet":"","projects":["ChatSift","CollectBox"]},
            {"scope":"wiki","path":"/tmp/b.md","title":"B","kind":"concept","source":"","day":"","updated":"2026-12-05","score":1,"snippet":""},
            {"scope":"wiki","path":"/tmp/c.md","title":"C","kind":"concept","source":"","day":"","updated":"2026-12-05","score":1,"snippet":"","projects":null},
            {"scope":"wiki","path":"/tmp/d.md","title":"D","kind":"concept","source":"","day":"","updated":"2026-12-05","score":1,"snippet":"","projects":123},
            {"scope":"wiki","path":"/tmp/e.md","title":"E","kind":"concept","source":"","day":"","updated":"2026-12-05","score":1,"snippet":"","projects":"ChatSift"},
            {"scope":"wiki","path":"/tmp/f.md","title":"F","kind":"concept","source":"","day":"","updated":"2026-12-05","score":1,"snippet":"","projects":["ChatSift",123,"","  ",null,{"x":1},["nested"],"CollectBox"]}
          ]
        }
        """
        let response = try #require(SearchCLI.parseResponse(Data(json.utf8)))
        #expect(response.hits.count == 6)
        #expect(response.hits[0].projects == ["ChatSift", "CollectBox"])
        #expect(response.hits[1].projects.isEmpty)
        #expect(response.hits[2].projects.isEmpty)
        #expect(response.hits[3].projects.isEmpty)
        #expect(response.hits[4].projects.isEmpty)
        #expect(response.hits[5].projects == ["ChatSift", "CollectBox"])
    }

    @Test func argumentsIncludeProjectBeforeSeparatorAndKeepQueryAfter() {
        #expect(
            SearchCLI.arguments(scope: .wiki, query: "-dash 词", project: "ChatSift")
                == [
                    "search", "--json", "--scope", "wiki", "--limit", "20",
                    "--project", "ChatSift", "--", "-dash 词",
                ]
        )
        let legacy = ["search", "--json", "--scope", "all", "--limit", "20", "--", "git"]
        #expect(SearchCLI.arguments(scope: .all, query: "git", project: nil) == legacy)
        #expect(SearchCLI.arguments(scope: .all, query: "git", project: "   ") == legacy)
        #expect(SearchCLI.arguments(scope: .all, query: "git") == legacy)

        #expect(SearchCLI.isUnsupportedProjectFilter(
            exitCode: 2,
            stderr: "usage: sift search\nsift search: error: unrecognized arguments: --project ChatSift",
            stdout: ""
        ))
        #expect(SearchCLI.isUnsupportedProjectFilter(
            exitCode: 2,
            stderr: "",
            stdout: "error: invalid choice"
        ))
        #expect(!SearchCLI.isUnsupportedProjectFilter(
            exitCode: 1,
            stderr: "unrecognized arguments",
            stdout: ""
        ))
        #expect(!SearchCLI.isUnsupportedProjectFilter(
            exitCode: 2,
            stderr: "permission denied",
            stdout: ""
        ))
    }

    @Test func projectFilterOptionsDedupeAndMatchCaseInsensitively() {
        let hits = [
            makeHit(path: "/tmp/a.md", projects: ["ChatSift", "CollectBox"]),
            makeHit(path: "/tmp/b.md", projects: ["chatsift", "  ", "", "Manual"]),
            makeHit(path: "/tmp/c.md", projects: []),
        ]
        #expect(SearchProjectFilter.options(from: hits) == ["ChatSift", "CollectBox", "Manual"])
        #expect(SearchProjectFilter.matches("chatsift", project: "ChatSift"))
        #expect(!SearchProjectFilter.matches(nil, project: "ChatSift"))
        #expect(!SearchProjectFilter.matches("  ", project: "ChatSift"))
        #expect(SearchProjectFilter.options(from: []).isEmpty)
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

    @Test func projectChangeTriggersImmediateFilteredSearchAndDropsStale() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        let first = fake.starts[0]
        #expect(!first.arguments.contains("--project"))

        let terminationsBefore = fake.terminateCount
        model.searchProject = "ChatSift"
        #expect(fake.starts.count == 2)
        #expect(fake.terminateCount > terminationsBefore)
        let filtered = fake.starts[1]
        #expect(
            filtered.arguments
                == ["search", "--json", "--scope", "all", "--limit", "20", "--project", "ChatSift", "--", "git"]
        )

        first.onStdout(successJSON(query: "git", title: "旧结果"))
        first.onExit(0)
        #expect(model.searchState.isLoading)
        #expect(model.searchState.response == nil)

        filtered.onStdout(successJSON(query: "git", title: "筛选结果"))
        filtered.onExit(0)
        let response = try #require(model.searchState.response)
        #expect(response.hits.first?.title == "筛选结果")

        model.searchProject = "CollectBox"
        #expect(fake.starts.count == 3)
        #expect(fake.starts[2].arguments.contains("--project"))
        #expect(fake.starts[2].arguments[fake.starts[2].arguments.firstIndex(of: "--project")! + 1] == "CollectBox")
    }

    @Test func projectChangeCancelsPendingDebounceAndStartsImmediately() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        #expect(fake.starts.isEmpty)

        model.searchProject = "ChatSift"
        #expect(fake.starts.count == 1)
        #expect(fake.starts[0].arguments.last == "git")
        #expect(fake.starts[0].arguments.contains("--project"))
    }

    @Test func clearQueryKeepsProjectFilterPreferenceAcrossQueries() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        model.searchProject = "ChatSift"
        #expect(fake.starts.count == 2)

        model.clearSearch()
        #expect(model.searchQuery.isEmpty)
        #expect(model.searchProject == "ChatSift")
        #expect(model.searchState == .idle)

        // 下一次查询仍带上次保留的项目筛选。
        model.searchQuery = "next"
        model.submitSearch()
        #expect(fake.starts.count == 3)
        let next = fake.starts[2]
        #expect(next.arguments.contains("--project"))
        #expect(next.arguments[next.arguments.firstIndex(of: "--project")! + 1] == "ChatSift")

        // 偏好持久化在 UserDefaults，重建模型后仍保留。
        let recreated = AppModel(defaults: defaults)
        #expect(recreated.searchProject == "ChatSift")
        model.searchProject = nil
        #expect(defaults.string(forKey: "searchProjectPreference") == nil)
    }

    @Test func projectDictionaryParsesTolerantlyAndFeedsOptions() {
        let json = """
        {"projects":[
          {"name":"ChatSift","count":3},
          {"name":"  "},
          {"name":"CollectBox","count":1},
          {"name":"chatsift","count":9},
          {"bad":1}
        ]}
        """
        let parsed = SearchCLI.parseProjectDictionary(Data(json.utf8))
        #expect(parsed == ["ChatSift", "CollectBox"])
        #expect(
            SearchCLI.parseProjectDictionary(Data("{\"projects\":[\"A\",\"b\",\"B\"]}".utf8))
                == ["A", "b"]
        )
        #expect(SearchCLI.parseProjectDictionary(Data("not json".utf8)).isEmpty)

        let hits = [makeHit(path: "/tmp/a.md", projects: ["HitOnly", "CollectBox"])]
        #expect(
            SearchProjectFilter.options(from: hits, dictionary: ["ChatSift", "CollectBox"])
                == ["ChatSift", "CollectBox", "HitOnly"]
        )
        #expect(
            SearchProjectFilter.options(from: hits)
                == ["HitOnly", "CollectBox"]
        )
    }

    @Test func refreshProjectDictionaryLoadsCLIListAndKeepsOnFailure() throws {
        let (model, _, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        let dictionaryRunner = FakeSearchRunner()
        model.projectDictionaryRunner = dictionaryRunner
        model.refreshProjectDictionary()
        #expect(dictionaryRunner.starts.count == 1)
        #expect(dictionaryRunner.starts[0].arguments == ["projects", "list", "--json"])
        dictionaryRunner.starts[0].onStdout("{\"projects\":[{\"name\":\"ChatSift\"}]}")
        dictionaryRunner.starts[0].onExit(0)
        #expect(model.searchProjectDictionary == ["ChatSift"])

        // 失败（非零退出）保留已有词典。
        model.refreshProjectDictionary()
        dictionaryRunner.starts[1].onExit(1)
        #expect(model.searchProjectDictionary == ["ChatSift"])
    }

    @Test func unsupportedProjectFilterHintOnlyWhenFilteringOldCLI() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        let noProject = try #require(fake.starts.first)
        noProject.onStderr("usage: sift search\nsift search: error: unrecognized arguments: --project ChatSift\n")
        noProject.onExit(2)
        guard case let .failed(plainMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(plainMessage.hasPrefix("搜索失败"))
        #expect(!plainMessage.contains("不支持按项目筛选"))

        model.searchProject = "ChatSift"
        #expect(fake.starts.count == 2)
        let filtered = fake.starts[1]
        filtered.onStderr("usage: sift search\nsift search: error: unrecognized arguments: --project ChatSift\n")
        filtered.onExit(2)
        guard case let .failed(upgradeMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(upgradeMessage == "当前 sift CLI 不支持按项目筛选，请更新 CLI 或清除项目筛选")
        #expect(fake.starts.count == 2)

        // stdout 中的解析错误特征同样识别；其他错误保持原逻辑
        model.searchProject = "CollectBox"
        #expect(fake.starts.count == 3)
        let stdoutFailure = fake.starts[2]
        stdoutFailure.onStdout("error: invalid choice: --project\n")
        stdoutFailure.onExit(2)
        guard case let .failed(stdoutMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(stdoutMessage == "当前 sift CLI 不支持按项目筛选，请更新 CLI 或清除项目筛选")

        model.searchProject = "Other"
        #expect(fake.starts.count == 4)
        let otherCode = fake.starts[3]
        otherCode.onStderr("unrecognized arguments: --project")
        otherCode.onExit(1)
        guard case let .failed(codeMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(codeMessage != "当前 sift CLI 不支持按项目筛选，请更新 CLI 或清除项目筛选")

        model.searchProject = "Other2"
        #expect(fake.starts.count == 5)
        let otherError = fake.starts[4]
        otherError.onStderr("permission denied")
        otherError.onExit(2)
        guard case let .failed(errorMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(errorMessage != "当前 sift CLI 不支持按项目筛选，请更新 CLI 或清除项目筛选")
    }

    // MARK: - IDEA-0035 日期 / 来源 / 类型筛选（FR-07～FR-09）

    private func fixedCalendar() -> Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    private func fixedDate(_ year: Int, _ month: Int, _ day: Int, calendar: Calendar) -> Date {
        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = day
        components.hour = 12
        return calendar.date(from: components)!
    }

    @Test func searchDateRangeBoundsAndArguments() throws {
        let calendar = fixedCalendar()
        let today = fixedDate(2026, 12, 25, calendar: calendar)
        #expect(SearchDateRange.all.bounds(today: today, calendar: calendar) == nil)
        let week = try #require(SearchDateRange.last7Days.bounds(today: today, calendar: calendar))
        #expect(week.from == "2026-12-19")
        #expect(week.to == "2026-12-25")
        let month = try #require(SearchDateRange.last30Days.bounds(today: today, calendar: calendar))
        #expect(month.from == "2026-11-26")
        #expect(month.to == "2026-12-25")

        let newYear = fixedDate(2026, 1, 2, calendar: calendar)
        let crossYear = try #require(SearchDateRange.last7Days.bounds(today: newYear, calendar: calendar))
        #expect(crossYear.from == "2025-12-27")
        #expect(crossYear.to == "2026-01-02")

        let leap = fixedDate(2024, 3, 1, calendar: calendar)
        let leapWeek = try #require(SearchDateRange.last7Days.bounds(today: leap, calendar: calendar))
        #expect(leapWeek.from == "2024-02-24")
        #expect(leapWeek.to == "2024-03-01")

        #expect(SearchDateRange.all.title == "全部时间")
        #expect(SearchDateRange.last7Days.title == "最近 7 天")
        #expect(SearchDateRange.last30Days.title == "最近 30 天")

        let legacy = ["search", "--json", "--scope", "all", "--limit", "20", "--", "git"]
        #expect(SearchCLI.arguments(scope: .all, query: "git", today: today, calendar: calendar) == legacy)
        #expect(
            SearchCLI.arguments(
                scope: .all, query: "git", project: "ChatSift", filters: SearchFilters(),
                today: today, calendar: calendar
            )
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--project", "ChatSift", "--", "git",
                ]
        )
        #expect(
            SearchCLI.arguments(
                scope: .all, query: "git",
                filters: SearchFilters(dateRange: .last7Days),
                today: today, calendar: calendar
            )
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--from", "2026-12-19", "--to", "2026-12-25", "--", "git",
                ]
        )
        #expect(
            SearchCLI.arguments(
                scope: .all, query: "git",
                filters: SearchFilters(dateRange: .last30Days),
                today: today, calendar: calendar
            )
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--from", "2026-11-26", "--to", "2026-12-25", "--", "git",
                ]
        )
        let combined = SearchFilters(dateRange: .last7Days, source: "  codex  ", kind: "session")
        #expect(
            SearchCLI.arguments(
                scope: .all, query: "-dash 词", project: "ChatSift", filters: combined,
                today: today, calendar: calendar
            )
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--project", "ChatSift",
                    "--from", "2026-12-19", "--to", "2026-12-25",
                    "--source", "codex", "--kind", "session",
                    "--", "-dash 词",
                ]
        )
        let blankSource = SearchFilters(dateRange: .all, source: "   ", kind: nil)
        #expect(
            SearchCLI.arguments(scope: .all, query: "git", filters: blankSource, today: today, calendar: calendar)
                == legacy
        )
        #expect(!blankSource.hasFacetFilters)

        #expect(SearchDateRange.custom.title == "自定义日期")
        #expect(SearchDateRange.custom.bounds(today: today, calendar: calendar) == nil)
        let custom = SearchFilters(
            dateRange: .custom, customFrom: " 2026-12-01 ", customTo: "2026-12-05"
        )
        #expect(
            SearchCLI.arguments(scope: .all, query: "git", filters: custom, today: today, calendar: calendar)
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--from", "2026-12-01", "--to", "2026-12-05", "--", "git",
                ]
        )
        let customFromOnly = SearchFilters(dateRange: .custom, customFrom: "2026-12-02")
        #expect(
            SearchCLI.arguments(scope: .all, query: "git", filters: customFromOnly, today: today, calendar: calendar)
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--from", "2026-12-02", "--", "git",
                ]
        )
        let customToOnly = SearchFilters(dateRange: .custom, customTo: "2026-12-03")
        #expect(
            SearchCLI.arguments(scope: .all, query: "git", filters: customToOnly, today: today, calendar: calendar)
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--to", "2026-12-03", "--", "git",
                ]
        )

        let multi = SearchFilters(
            dateRange: .custom,
            customFrom: "2026-12-01",
            customTo: "2026-12-05",
            sources: ["codex", "  Claude ", "CODEX", " "],
            kinds: ["Session", "todo", "session"],
            excludeSources: ["gemini"],
            excludeKinds: ["daily-source", "TODO"]
        )
        #expect(multi.normalizedSources == ["codex", "Claude"])
        #expect(multi.normalizedKinds == ["session", "todo"])
        #expect(
            SearchCLI.arguments(scope: .all, query: "git", filters: multi, today: today, calendar: calendar)
                == [
                    "search", "--json", "--scope", "all", "--limit", "20",
                    "--from", "2026-12-01", "--to", "2026-12-05",
                    "--source", "codex", "--source", "Claude",
                    "--exclude-source", "gemini",
                    "--kind", "session", "--kind", "todo",
                    "--exclude-kind", "daily-source", "--exclude-kind", "todo",
                    "--", "git",
                ]
        )

        // 自定义日期校验：格式、真实日期、反序与空值
        #expect(SearchDateInput.isValid("2026-02-28", calendar: calendar))
        #expect(SearchDateInput.isValid("2024-02-29", calendar: calendar))
        #expect(!SearchDateInput.isValid("2026-2-1", calendar: calendar))
        #expect(!SearchDateInput.isValid("2026-02-30", calendar: calendar))
        #expect(!SearchDateInput.isValid("2025-02-29", calendar: calendar))
        #expect(!SearchDateInput.isValid("abc", calendar: calendar))
        #expect(SearchFilters(dateRange: .custom).validationError(calendar: calendar) != nil)
        #expect(
            SearchFilters(dateRange: .custom, customFrom: "2026-2-1").validationError(calendar: calendar) != nil
        )
        #expect(
            SearchFilters(dateRange: .custom, customFrom: "2026-12-05", customTo: "2026-12-01")
                .validationError(calendar: calendar) != nil
        )
        #expect(
            SearchFilters(dateRange: .custom, customFrom: "2026-12-01", customTo: "2026-12-01")
                .validationError(calendar: calendar) == nil
        )
        let invalidCustom = SearchFilters(dateRange: .custom, customFrom: "bad", customTo: "2026-12-01")
        #expect(
            SearchCLI.arguments(scope: .all, query: "git", filters: invalidCustom, today: today, calendar: calendar)
                == ["search", "--json", "--scope", "all", "--limit", "20", "--", "git"]
        )
    }

    @Test func searchFilterOptionsKindsSourcesAndSummary() {
        #expect(SearchFilterOptions.kinds(for: .all) == [
            "concept", "entity", "skill", "synthesis", "session", "todo", "daily-source",
        ])
        #expect(SearchFilterOptions.kinds(for: .wiki) == ["concept", "entity", "skill", "synthesis"])
        #expect(SearchFilterOptions.kinds(for: .daily) == ["session", "todo", "daily-source"])
        #expect(SearchFilterOptions.kinds(for: .all).map { SearchKind.label(for: $0) } == [
            "概念", "实体", "技能", "合成", "每日笔记", "待办", "日汇总",
        ])
        #expect(SearchFilterOptions.kinds(for: .wiki).count == 4)
        #expect(SearchFilterOptions.kinds(for: .daily).count == 3)

        let hits = [
            makeHit(path: "/tmp/a.md"),
            SearchHit(
                scope: "daily", path: "/tmp/b.md", title: "B", kind: "session",
                source: "  Codex ", day: "2026-12-01", updated: "2026-12-01",
                score: 1, snippet: ""
            ),
            SearchHit(
                scope: "daily", path: "/tmp/c.md", title: "C", kind: "session",
                source: "custom", day: "2026-12-01", updated: "2026-12-01",
                score: 1, snippet: ""
            ),
            SearchHit(
                scope: "daily", path: "/tmp/d.md", title: "D", kind: "session",
                source: "CODEX", day: "2026-12-01", updated: "2026-12-01",
                score: 1, snippet: ""
            ),
            SearchHit(
                scope: "daily", path: "/tmp/e.md", title: "E", kind: "session",
                source: "  ", day: "2026-12-01", updated: "2026-12-01",
                score: 1, snippet: ""
            ),
        ]
        #expect(SearchFilterOptions.sources(from: hits) == ["claude", "codex", "opencode", "gemini", "antigravity", "custom"])
        #expect(SearchFilterOptions.sources(from: []) == ["claude", "codex", "opencode", "gemini", "antigravity"])

        let empty = SearchFilters()
        #expect(!empty.hasFacetFilters)
        #expect(SearchFilterOptions.summaryText(for: empty).isEmpty)
        #expect(!SearchFilterOptions.hasActiveFilters(empty, project: "  "))
        #expect(SearchFilterOptions.hasActiveFilters(empty, project: "ChatSift"))

        let calendar = fixedCalendar()
        let today = fixedDate(2026, 12, 25, calendar: calendar)
        #expect(SearchFilters(dateRange: .last7Days).hasFacetFilters)
        #expect(SearchFilters(source: "codex").hasFacetFilters)
        #expect(SearchFilters(kind: "todo").hasFacetFilters)
        #expect(!SearchFilters(source: "  ", kind: " ").hasFacetFilters)

        let combo = SearchFilters(dateRange: .last7Days, source: "codex", kind: "todo")
        let summary = SearchFilterOptions.summaryText(for: combo, today: today, calendar: calendar)
        #expect(summary.contains("最近 7 天"))
        #expect(summary.contains("2026-12-19 ~ 2026-12-25"))
        #expect(summary.contains("来源：codex"))
        #expect(summary.contains("仅每日会话"))
        #expect(summary.contains("类型：待办"))
        #expect(!SearchFilterOptions.summaryText(for: SearchFilters(kind: "concept")).contains("时间"))

        let multi = SearchFilters(
            dateRange: .custom,
            customFrom: "2026-12-01",
            customTo: "2026-12-05",
            sources: ["codex", "claude"],
            kinds: ["session", "todo"],
            excludeSources: ["gemini"],
            excludeKinds: ["daily-source"]
        )
        let multiSummary = SearchFilterOptions.summaryText(for: multi, today: today, calendar: calendar)
        #expect(multiSummary.contains("自定义"))
        #expect(multiSummary.contains("2026-12-01 ~ 2026-12-05"))
        #expect(multiSummary.contains("来源：codex、claude"))
        #expect(multiSummary.contains("排除来源：gemini"))
        #expect(multiSummary.contains("类型：每日笔记、待办"))
        #expect(multiSummary.contains("排除类型：日汇总"))

        #expect(SearchFilterOptions.kindCounts(from: hits) == ["concept": 1, "session": 4])
        #expect(SearchFilterOptions.sourceCounts(from: hits) == ["codex": 2, "custom": 1])
        let facetSummary = SearchFilterOptions.facetSummary(from: hits)
        #expect(facetSummary.contains("类型 概念 1 / 每日笔记 4"))
        #expect(facetSummary.contains("来源 codex 2 / custom 1"))
    }

    @Test func facetFilterChangeImmediatelySearchesTerminatesOldAndDropsStale() async throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        let calendar = fixedCalendar()
        let today = fixedDate(2026, 12, 25, calendar: calendar)
        model.searchToday = { today }
        model.searchCalendar = calendar
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        #expect(fake.starts.count == 1)
        let old = fake.starts[0]
        #expect(!old.arguments.contains("--from"))

        let terminationsBefore = fake.terminateCount
        model.searchDateRange = .last7Days
        #expect(fake.starts.count == 2)
        #expect(fake.terminateCount > terminationsBefore)
        #expect(fake.starts[1].arguments.contains("--from"))
        #expect(fake.starts[1].arguments.contains("2026-12-19"))
        #expect(fake.starts[1].arguments.contains("2026-12-25"))
        old.onStdout(successJSON(query: "git", title: "旧结果"))
        old.onExit(0)
        #expect(model.searchState.isLoading)
        #expect(model.searchState.response == nil)

        model.searchSources = ["  codex  "]
        #expect(fake.starts.count == 3)
        #expect(fake.starts[2].arguments.contains("--source"))
        #expect(fake.starts[2].arguments[fake.starts[2].arguments.firstIndex(of: "--source")! + 1] == "codex")
        model.searchKinds = ["session"]
        #expect(fake.starts.count == 4)
        #expect(fake.starts[3].arguments.contains("--kind"))

        let current = fake.starts[3]
        current.onStdout(successJSON(query: "git", title: "筛选结果"))
        current.onExit(0)
        let response = try #require(model.searchState.response)
        #expect(response.hits.first?.title == "筛选结果")
        #expect(fake.starts.count == 4)
    }

    @Test func facetFilterChangeWithEmptyQueryDoesNotStartProcess() throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDateRange = .last30Days
        model.searchSources = ["codex"]
        model.searchKinds = ["todo"]
        #expect(fake.starts.isEmpty)
        #expect(model.searchState == .idle)
    }

    @Test func scopeChangeClearsConflictingFiltersAndStartsOnce() throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        model.searchSources = ["codex"]
        model.searchKinds = ["todo"]
        let before = fake.starts.count
        model.searchScope = .wiki
        #expect(fake.starts.count == before + 1)
        #expect(model.searchSources == [])
        #expect(model.searchKinds == [])
        #expect(!fake.starts.last!.arguments.contains("--source"))
        #expect(!fake.starts.last!.arguments.contains("--kind"))
        #expect(model.searchState.isLoading)

        // all/kind=concept 切 daily 后 kind 清除，且只启动一次
        model.searchScope = .all
        model.searchKinds = ["concept"]
        let beforeDaily = fake.starts.count
        model.searchScope = .daily
        #expect(fake.starts.count == beforeDaily + 1)
        #expect(model.searchKinds == [])
        #expect(model.searchSources == [])
    }

    @Test func clearSearchFiltersKeepsProjectAndPersistsAcrossLaunch() throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        let calendar = fixedCalendar()
        let today = fixedDate(2026, 12, 25, calendar: calendar)
        model.searchToday = { today }
        model.searchCalendar = calendar
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        model.searchProject = "ChatSift"
        model.searchDateRange = .last7Days
        model.searchSources = ["codex"]
        model.searchKinds = ["session"]

        model.clearSearchFilters()
        #expect(model.searchDateRange == .all)
        #expect(model.searchSources == [])
        #expect(model.searchKinds == [])
        #expect(model.searchProject == "ChatSift")
        #expect(fake.starts.last!.arguments.contains("--project"))
        #expect(!fake.starts.last!.arguments.contains("--from"))
        #expect(!fake.starts.last!.arguments.contains("--source"))
        #expect(!fake.starts.last!.arguments.contains("--kind"))
        #expect(defaults.string(forKey: "searchDateRangePreference") == "all")
        #expect(defaults.stringArray(forKey: "searchSourcesPreference") == nil)
        #expect(defaults.stringArray(forKey: "searchKindsPreference") == nil)

        // 新筛选跨启动持久化，重建模型后恢复日期 / 来源 / 类型 / 排除 / 自定义日期
        model.searchDateRange = .custom
        model.searchCustomFrom = "2026-12-01"
        model.searchCustomTo = "2026-12-05"
        model.searchSources = ["claude", "codex"]
        model.searchKinds = ["todo", "session"]
        model.searchExcludeSources = ["gemini"]
        model.searchExcludeKinds = ["daily-source"]
        let recreated = AppModel(defaults: defaults)
        #expect(recreated.searchDateRange == .custom)
        #expect(recreated.searchCustomFrom == "2026-12-01")
        #expect(recreated.searchCustomTo == "2026-12-05")
        #expect(recreated.searchSources == ["claude", "codex"])
        #expect(recreated.searchKinds == ["todo", "session"])
        #expect(recreated.searchExcludeSources == ["gemini"])
        #expect(recreated.searchExcludeKinds == ["daily-source"])
        #expect(recreated.searchProject == "ChatSift")

        let countBefore = fake.starts.count
        model.clearAllSearchFilters()
        #expect(model.searchProject == nil)
        #expect(model.searchDateRange == .all)
        #expect(model.searchCustomFrom == nil)
        #expect(model.searchCustomTo == nil)
        #expect(model.searchSources == [])
        #expect(model.searchKinds == [])
        #expect(model.searchExcludeSources == [])
        #expect(model.searchExcludeKinds == [])
        #expect(defaults.string(forKey: "searchProjectPreference") == nil)
        #expect(defaults.stringArray(forKey: "searchSourcesPreference") == nil)
        #expect(defaults.stringArray(forKey: "searchKindsPreference") == nil)
        #expect(defaults.string(forKey: "searchCustomFromPreference") == nil)
        #expect(fake.starts.count == countBefore + 1)
        #expect(fake.starts.last!.arguments == ["search", "--json", "--scope", "all", "--limit", "20", "--", "git"])
    }

    @Test func customDateValidationBlocksSearchUntilValidAndMultiFiltersAppendFlags() throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        let calendar = fixedCalendar()
        model.searchCalendar = calendar
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        let baseStarts = fake.starts.count

        model.searchDateRange = .custom
        #expect(fake.starts.count == baseStarts)
        model.searchCustomFrom = "2026-2-1"
        #expect(fake.starts.count == baseStarts)
        model.searchCustomFrom = "2026-12-05"
        #expect(fake.starts.count == baseStarts + 1)
        #expect(fake.starts.last!.arguments.contains("--from"))
        #expect(fake.starts.last!.arguments[fake.starts.last!.arguments.firstIndex(of: "--from")! + 1] == "2026-12-05")

        model.searchCustomTo = "2026-12-01"
        #expect(fake.starts.count == baseStarts + 1)
        model.searchCustomTo = "2026-12-10"
        #expect(fake.starts.count == baseStarts + 2)
        let withRange = fake.starts.last!.arguments
        #expect(withRange[fake.starts.last!.arguments.firstIndex(of: "--to")! + 1] == "2026-12-10")

        model.searchSources = ["codex", "claude"]
        model.searchExcludeSources = ["gemini"]
        model.searchKinds = ["session", "todo"]
        model.searchExcludeKinds = ["daily-source"]
        let args = fake.starts.last!.arguments
        let sourceFlags = args.enumerated().filter { $0.element == "--source" }.map { args[$0.offset + 1] }
        #expect(sourceFlags == ["codex", "claude"])
        let excludeSourceFlags = args.enumerated().filter { $0.element == "--exclude-source" }.map { args[$0.offset + 1] }
        #expect(excludeSourceFlags == ["gemini"])
        let kindFlags = args.enumerated().filter { $0.element == "--kind" }.map { args[$0.offset + 1] }
        #expect(kindFlags == ["session", "todo"])
        let excludeKindFlags = args.enumerated().filter { $0.element == "--exclude-kind" }.map { args[$0.offset + 1] }
        #expect(excludeKindFlags == ["daily-source"])
    }

    @Test func savedSearchesPersistApplyAndDelete() throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        let calendar = fixedCalendar()
        let today = fixedDate(2026, 12, 25, calendar: calendar)
        model.searchToday = { today }
        model.searchCalendar = calendar
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        model.searchProject = "ChatSift"
        model.searchDateRange = .last7Days
        model.searchSources = ["codex", "claude"]
        model.searchKinds = ["session"]
        model.searchExcludeKinds = ["todo"]

        model.saveCurrentSearch(named: "  Codex 周报  ")
        model.saveCurrentSearch(named: "   ")
        #expect(model.savedSearches.count == 1)
        let saved = try #require(model.savedSearches.first)
        #expect(saved.name == "Codex 周报")
        #expect(saved.project == "ChatSift")
        #expect(saved.filters.normalizedSources == ["codex", "claude"])
        #expect(saved.filters.normalizedKinds == ["session"])

        // 同名覆盖保留 id
        model.searchExcludeSources = ["gemini"]
        model.saveCurrentSearch(named: "codex 周报")
        #expect(model.savedSearches.count == 1)
        #expect(model.savedSearches.first?.id == saved.id)
        #expect(model.savedSearches.first?.filters.normalizedExcludeSources == ["gemini"])

        model.clearAllSearchFilters()
        let countBeforeApply = fake.starts.count
        model.applySavedSearch(saved.id)
        #expect(fake.starts.count == countBeforeApply + 1)
        #expect(model.searchProject == "ChatSift")
        #expect(model.searchDateRange == .last7Days)
        #expect(model.searchSources == ["codex", "claude"])
        #expect(model.searchKinds == ["session"])
        #expect(model.searchExcludeSources == ["gemini"])
        let args = fake.starts.last!.arguments
        #expect(args.contains("--project"))
        #expect(args.contains("2026-12-19"))
        #expect(args.filter { $0 == "--source" }.count == 2)
        #expect(args.contains("--exclude-source"))
        #expect(!args.contains("--kind") == false)

        // 跨启动持久化
        let recreated = AppModel(defaults: defaults)
        #expect(recreated.savedSearches == model.savedSearches)

        model.deleteSavedSearch(saved.id)
        #expect(model.savedSearches.isEmpty)
        let recreatedAfterDelete = AppModel(defaults: defaults)
        #expect(recreatedAfterDelete.savedSearches.isEmpty)
    }

    @Test func unsupportedFacetFilterHintAndProjectPromptPrecedence() throws {
        let (model, fake, defaults, suite, home) = try makeModel()
        defer { cleanup(defaults, suite, home) }
        model.searchDebounce = 5
        model.searchQuery = "git"
        model.submitSearch()
        let plain = try #require(fake.starts.first)
        plain.onStderr("usage: sift search\nsift search: error: unrecognized arguments: --project ChatSift\n")
        plain.onExit(2)
        guard case let .failed(plainMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(plainMessage.hasPrefix("搜索失败"))
        #expect(!plainMessage.contains("不支持日期、来源或类型筛选"))

        let newFilterPrompt = "当前 sift CLI 不支持日期、来源或类型筛选，请更新 CLI 或清除筛选"

        // 仅新筛选启用 + 退出码 2 解析错误 → 新筛选提示且不重试
        model.searchDateRange = .last7Days
        let startsAfterFilter = fake.starts.count
        let newFilterStart = try #require(fake.starts.last)
        newFilterStart.onStderr("usage: sift search\nsift search: error: unrecognized arguments: --from\n")
        newFilterStart.onExit(2)
        guard case let .failed(filterMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(filterMessage == newFilterPrompt)
        #expect(fake.starts.count == startsAfterFilter)

        // 仅项目启用 → 原项目提示
        model.clearSearchFilters()
        model.searchProject = "ChatSift"
        let projectOnly = try #require(fake.starts.last)
        projectOnly.onStderr("usage: sift search\nsift search: error: unrecognized arguments: --project\n")
        projectOnly.onExit(2)
        guard case let .failed(projectMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(projectMessage == "当前 sift CLI 不支持按项目筛选，请更新 CLI 或清除项目筛选")

        // 项目 + 新筛选同时启用 → 新筛选提示，不静默重搜
        model.searchKinds = ["session"]
        let startsCombined = fake.starts.count
        let combined = try #require(fake.starts.last)
        combined.onStdout("error: invalid choice: --kind\n")
        combined.onExit(2)
        guard case let .failed(combinedMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(combinedMessage == newFilterPrompt)
        #expect(fake.starts.count == startsCombined)

        // 退出码 1 或非解析错误 2 → 沿用 errorMessage 原文案
        model.searchDateRange = .last30Days
        let nonParse = try #require(fake.starts.last)
        nonParse.onStderr("permission denied")
        nonParse.onExit(2)
        guard case let .failed(permissionMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(permissionMessage != newFilterPrompt)
        #expect(permissionMessage.hasPrefix("搜索失败"))

        model.searchDateRange = .last7Days
        let codeOne = try #require(fake.starts.last)
        codeOne.onStderr("unrecognized arguments: --from")
        codeOne.onExit(1)
        guard case let .failed(codeMessage) = model.searchState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(codeMessage.hasPrefix("搜索失败"))
        #expect(codeMessage.contains("unrecognized arguments"))
        #expect(!codeMessage.contains("不支持日期、来源或类型筛选"))
        #expect(!codeMessage.contains("不支持按项目筛选"))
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

    @Test func searchDateInputParsingFormattingAndPresets() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try #require(TimeZone(secondsFromGMT: 8 * 3600))

        // 2026-12-25 是周五
        let friday = try #require(SearchDateInput.date(from: "2026-12-25", calendar: calendar))
        #expect(SearchDateInput.format(friday, calendar: calendar) == "2026-12-25")
        #expect(SearchDateInput.date(from: "2026-02-30", calendar: calendar) == nil)
        #expect(SearchDateInput.date(from: "2026-12-5", calendar: calendar) == nil)

        let todayBounds = SearchDateInput.presetBounds(.today, today: friday, calendar: calendar)
        #expect(todayBounds.from == "2026-12-25")
        #expect(todayBounds.to == "2026-12-25")

        let weekBounds = SearchDateInput.presetBounds(.thisWeek, today: friday, calendar: calendar)
        #expect(weekBounds.from == "2026-12-21")
        #expect(weekBounds.to == "2026-12-25")

        let monthBounds = SearchDateInput.presetBounds(.thisMonth, today: friday, calendar: calendar)
        #expect(monthBounds.from == "2026-12-01")
        #expect(monthBounds.to == "2026-12-25")
    }

    @Test func orderedFacetsPreserveKindOrderAndSortSourcesByCount() {
        let hits = [
            SearchHit(scope: "daily", path: "a.md", title: "A", kind: "session", source: "codex", day: "2026-12-25", updated: "", score: 10, snippet: ""),
            SearchHit(scope: "daily", path: "b.md", title: "B", kind: "session", source: "claude", day: "2026-12-25", updated: "", score: 9, snippet: ""),
            SearchHit(scope: "daily", path: "c.md", title: "C", kind: "session", source: "claude", day: "2026-12-24", updated: "", score: 8, snippet: ""),
            SearchHit(scope: "wiki", path: "d.md", title: "D", kind: "concept", source: "", day: "", updated: "2026-12-25", score: 7, snippet: ""),
        ]
        let kindFacets = SearchFilterOptions.orderedKindFacets(from: hits)
        #expect(kindFacets.map(\.key) == ["concept", "session"])
        #expect(kindFacets.map(\.count) == [1, 3])

        let sourceFacets = SearchFilterOptions.orderedSourceFacets(from: hits)
        #expect(sourceFacets.map(\.key) == ["claude", "codex"])
        #expect(sourceFacets.map(\.count) == [2, 1])
    }
}
