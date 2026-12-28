import Foundation
import Testing
@testable import ChatSift

private let todoToday = "2026-12-25"

private func makeTempDir(_ label: String) throws -> URL {
    let url = FileManager.default.temporaryDirectory
        .appendingPathComponent("ChatSiftTodo-\(label)-\(UUID().uuidString)", isDirectory: true)
    try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

private func writeTodoFile(_ url: URL, _ text: String) throws {
    try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try text.write(to: url, atomically: true, encoding: .utf8)
}

private func seedTodoWindow(_ root: URL) throws -> URL {
    let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
    try writeTodoFile(
        todo.appendingPathComponent("2026-12-25.md"),
        """
        ## 今日完成

        - [ ] 今日完成里的不收集

        ## 待办

        - [ ] 未完成｜来源：刚合入｜优先级：高
        - [x] 已完成
        - [X] 大写完成
        - [-] 横线标记
          - [ ] 缩进不算
        * [ ] 星号不算
        - [ ]紧贴不算
        - [ ] 无字段
        - [ ] 半角字段｜来源:codex｜优先级: 低
        - [ ] 多字段｜来源：a｜优先级：高｜来源：b｜优先级：低
        - [ ] 空值字段｜优先级：｜来源：
        - [ ] （暂无）
        - [ ] 无
        - [ ] ｜来源：空文本
        - [ ]\t制表符
        ```text
        ## 今日完成
        - [ ] 围栏里不算
        ```
        - [ ] 围栏后仍收集
        ~~~
        - [ ] 波浪围栏里不算
        ~~~

        ## 未解决 / 待确认

        - [ ] 其他小节不算
        """
    )
    try writeTodoFile(todo.appendingPathComponent("2026-12-24.md"), "## 待办\n\n- [ ] 昨天第二条\n- [ ] 昨天第一条\n")
    try writeTodoFile(todo.appendingPathComponent("2026-12-12.md"), "## 待办\n\n- [ ] 边界日\n")
    try writeTodoFile(todo.appendingPathComponent("2026-12-11.md"), "## 待办\n\n- [ ] 太早\n")
    try writeTodoFile(todo.appendingPathComponent("2026-12-26.md"), "## 待办\n\n- [ ] 未来\n")
    try writeTodoFile(todo.appendingPathComponent("bad.md"), "## 待办\n\n- [ ] 文件名不对\n")
    try writeTodoFile(todo.appendingPathComponent("_summary.md"), "## 待办\n\n- [ ] 下划线\n")
    try writeTodoFile(todo.appendingPathComponent("2026-02-30.md"), "## 待办\n\n- [ ] 非法日期\n")
    try writeTodoFile(todo.appendingPathComponent(".2026-12-20.md"), "## 待办\n\n- [ ] 隐藏\n")
    try FileManager.default.createDirectory(at: todo.appendingPathComponent("2026-12-20.md"), withIntermediateDirectories: true)
    try Data([0xff, 0xfe, 0x00]).write(to: todo.appendingPathComponent("2026-12-21.md"))
    try FileManager.default.createSymbolicLink(
        at: todo.appendingPathComponent("2026-12-19.md"),
        withDestinationURL: todo.appendingPathComponent("2026-12-24.md")
    )
    return todo
}

@Suite("跨天未完成待办")
struct TodoOverviewTests {
    @Test func parseRulesFieldsAndOrder() throws {
        let root = try makeTempDir("parse")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = try seedTodoWindow(root)
        let before = try FileManager.default.contentsOfDirectory(at: todo, includingPropertiesForKeys: nil)
            .filter { !$0.hasDirectoryPath }
            .reduce(into: [String: Data]()) { result, url in
                result[url.lastPathComponent] = try? Data(contentsOf: url)
            }

        let overview = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday))
        #expect(overview.openCount == 10)
        #expect(overview.windowDays == 14)
        #expect(overview.todoRoot == todo)
        #expect(overview.pageURL == nil)
        #expect(overview.items.map { "\($0.day)|\($0.text)" } == [
            "2026-12-25|未完成",
            "2026-12-25|无字段",
            "2026-12-25|半角字段",
            "2026-12-25|多字段",
            "2026-12-25|空值字段",
            "2026-12-25|制表符",
            "2026-12-25|围栏后仍收集",
            "2026-12-24|昨天第二条",
            "2026-12-24|昨天第一条",
            "2026-12-12|边界日",
        ])
        let items = overview.items
        #expect(items[0].priority == "高" && items[0].source == "刚合入")
        #expect(items[0].url.lastPathComponent == "2026-12-25.md")
        #expect(items[1].priority.isEmpty && items[1].source.isEmpty)
        #expect(items[2].priority == "低" && items[2].source == "codex")
        #expect(items[3].priority == "高" && items[3].source == "a")
        #expect(items[4].priority.isEmpty && items[4].source.isEmpty)
        #expect(overview.recentItems(limit: 2).map(\.text) == ["未完成", "无字段"])
        #expect(overview.recentItems(limit: 0).isEmpty)

        // 只读：原文件字节不变
        for url in try FileManager.default.contentsOfDirectory(at: todo, includingPropertiesForKeys: nil)
            where !url.hasDirectoryPath {
            if let expected = before[url.lastPathComponent], let data = try? Data(contentsOf: url) {
                #expect(data == expected)
            }
        }
    }

    @Test func scanSkipsSymlinksHiddenAndBadEncodingWithoutModifyingFiles() throws {
        let root = try makeTempDir("readonly")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        let target = todo.appendingPathComponent("2026-12-25.md")
        let text = "## 待办\n\n- [ ] 原待办\n"
        try writeTodoFile(target, text)
        try FileManager.default.createSymbolicLink(
            at: todo.appendingPathComponent("2026-12-24.md"),
            withDestinationURL: target
        )
        try Data([0xff, 0xfe]).write(to: todo.appendingPathComponent("2026-12-23.md"))
        let attributesBefore = try FileManager.default.attributesOfItem(atPath: target.path)
        let mtimeBefore = try #require(attributesBefore[.modificationDate] as? Date)

        let overview = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday))
        #expect(overview.items.count == 1)
        #expect(overview.items.first?.text == "原待办")
        #expect(try String(contentsOf: target, encoding: .utf8) == text)
        let attributesAfter = try FileManager.default.attributesOfItem(atPath: target.path)
        let mtimeAfter = try #require(attributesAfter[.modificationDate] as? Date)
        #expect(mtimeAfter == mtimeBefore)
    }

    @Test func scanMissingEmptyAndInvalidDirectories() throws {
        let root = try makeTempDir("dirs")
        defer { try? FileManager.default.removeItem(at: root) }
        let missing = root.appendingPathComponent("raw/todo", isDirectory: true)
        #expect(TodoScanner.scan(todoRoot: missing, wikiRoot: nil, today: todoToday) == nil)

        try FileManager.default.createDirectory(at: missing, withIntermediateDirectories: true)
        let empty = try #require(TodoScanner.scan(todoRoot: missing, wikiRoot: nil, today: todoToday))
        #expect(empty.openCount == 0)
        #expect(empty.items.isEmpty)
        #expect(empty.windowDays == 14)

        try writeTodoFile(missing.appendingPathComponent("2026-12-25.md"), "## 待办\n\n- [x] 全完成\n- [ ] 无\n")
        let allSkipped = try #require(TodoScanner.scan(todoRoot: missing, wikiRoot: nil, today: todoToday))
        #expect(allSkipped.openCount == 0)
        #expect(allSkipped.items.isEmpty)
    }

    @Test func scannerResolvesRootsAndPageURL() throws {
        let root = try makeTempDir("roots")
        defer { try? FileManager.default.removeItem(at: root) }
        let knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        try FileManager.default.createDirectory(at: knowledge, withIntermediateDirectories: true)
        #expect(VaultScanner.todoRoot(knowledgeRoot: knowledge) == nil)
        #expect(VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: [:]) == nil)

        let legacyTodo = knowledge.appendingPathComponent("DailySiftTODO", isDirectory: true)
        try writeTodoFile(legacyTodo.appendingPathComponent("2026-12-25.md"), "## 待办\n\n- [ ] legacy\n")
        let legacyWiki = knowledge.appendingPathComponent("SiftWiki", isDirectory: true)
        try FileManager.default.createDirectory(at: legacyWiki, withIntermediateDirectories: true)
        #expect(VaultScanner.todoRoot(knowledgeRoot: knowledge)?.lastPathComponent == "DailySiftTODO")
        #expect(VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: [:])?.lastPathComponent == "SiftWiki")

        // raw/todo 与 wiki/ 优先
        let modernTodo = knowledge.appendingPathComponent("raw/todo", isDirectory: true)
        try writeTodoFile(modernTodo.appendingPathComponent("2026-12-25.md"), "## 待办\n\n- [ ] modern\n")
        let modernWiki = knowledge.appendingPathComponent("wiki", isDirectory: true)
        try FileManager.default.createDirectory(at: modernWiki, withIntermediateDirectories: true)
        #expect(VaultScanner.todoRoot(knowledgeRoot: knowledge)?.lastPathComponent == "todo")
        #expect(VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: [:])?.lastPathComponent == "wiki")

        let customWiki = root.appendingPathComponent("custom-wiki", isDirectory: true)
        try FileManager.default.createDirectory(at: customWiki, withIntermediateDirectories: true)
        let env = ["SIFT_WIKI_DIR": customWiki.path]
        #expect(VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: env) == customWiki)

        // pageURL：TODO.md 存在时为本地生成的页面
        let todoPage = modernWiki.appendingPathComponent("TODO.md")
        let noPage = try #require(
            TodoScanner.scan(
                todoRoot: modernTodo,
                wikiRoot: VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: [:]),
                today: todoToday
            )
        )
        #expect(noPage.pageURL == nil)
        try writeTodoFile(todoPage, "---\ntitle: 跨天未完成待办\n---\n")
        let withPage = try #require(
            TodoScanner.scan(
                todoRoot: modernTodo,
                wikiRoot: VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: [:]),
                today: todoToday
            )
        )
        #expect(withPage.pageURL?.path == todoPage.path)
        let custom = try #require(
            TodoScanner.scan(todoRoot: modernTodo, wikiRoot: customWiki, today: todoToday)
        )
        #expect(custom.pageURL == nil)
    }

    @Test func vaultScannerAttachesTodoOverviewWithoutDailyRoot() throws {
        let root = try makeTempDir("vault")
        defer { try? FileManager.default.removeItem(at: root) }
        let knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        try writeTodoFile(
            knowledge.appendingPathComponent("raw/todo/\(SiftDate.today).md"),
            "## 待办\n\n- [ ] 今日待办｜优先级：高\n"
        )

        let snapshot = VaultScanner.scan(env: ["SIFT_HOME": root.path])
        let overview = try #require(snapshot.todoOverview)
        #expect(overview.openCount == 1)
        #expect(overview.items.first?.text == "今日待办")
        #expect(overview.items.first?.priority == "高")
        #expect(snapshot.dailyRoot == nil)

        let nilSnapshot = VaultScanner.scan(env: [:])
        #expect(nilSnapshot.todoOverview == nil)
        let defaultSnapshot = VaultSnapshot(knowledgeRoot: nil, dailyRoot: nil, today: todoToday)
        #expect(defaultSnapshot.todoOverview == nil)
    }

    @Test @MainActor func appModelOpensTodoItemAndAllTodos() async throws {
        let root = try makeTempDir("appmodel")
        defer { try? FileManager.default.removeItem(at: root) }
        let knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        let todo = knowledge.appendingPathComponent("raw/todo", isDirectory: true)
        let item = todo.appendingPathComponent("\(SiftDate.today).md")
        try writeTodoFile(item, "## 待办\n\n- [ ] 打开我\n")
        let wiki = knowledge.appendingPathComponent("wiki", isDirectory: true)
        let page = wiki.appendingPathComponent("TODO.md")
        try writeTodoFile(page, "---\ntitle: 跨天未完成待办\n---\n")

        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(root.path, forKey: "siftHomeOverride")
        let model = AppModel(defaults: defaults)
        model.binaryResolver = { _ in nil }
        var opened: [URL] = []
        model.noteOpener = { opened.append($0) }

        model.reload()
        let deadline = Date().addingTimeInterval(10)
        while model.snapshot.todoOverview == nil && Date() < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let overview = try #require(model.snapshot.todoOverview)
        let first = try #require(overview.items.first)

        func samePath(_ a: URL, _ b: URL) -> Bool {
            a.resolvingSymlinksInPath().standardizedFileURL.path
                == b.resolvingSymlinksInPath().standardizedFileURL.path
        }

        model.openTodoItem(first)
        #expect(opened.count == 1 && samePath(opened[0], item))

        model.openAllTodos()
        #expect(opened.count == 2 && samePath(opened[1], page))

        // 生成页不存在时回退打开待办目录
        try FileManager.default.removeItem(at: page)
        model.reload()
        let deadline2 = Date().addingTimeInterval(10)
        while model.snapshot.todoOverview?.pageURL != nil && Date() < deadline2 {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(model.snapshot.todoOverview?.pageURL == nil)
        model.openAllTodos()
        #expect(opened.count == 3 && samePath(opened[2], todo))
    }
}

@Suite("待办 P1")
struct TodoOverviewP1Tests {
    @Test func configRoundtripAndInvalidFallback() throws {
        let root = try makeTempDir("config")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        try FileManager.default.createDirectory(at: todo, withIntermediateDirectories: true)

        var config = TodoConfig()
        #expect(config.windowDays == 14 && config.groupBy == .day && !config.remind)
        config.windowDays = 30
        config.windows = [7, 30]
        config.priority = "高"
        config.highOnly = false
        config.groupBy = .week
        config.dedupe = true
        config.title = "我的待办"
        config.pinned = ["置顶事项"]
        config.review = true
        config.remind = true
        config.ttlByPriority = ["高": 21, "中": 7, "低": 0, "": 7]
        config.dueGraceDays = 2
        config.autoExtendOnMention = false
        config.archiveRetentionDays = 45
        var auto = TodoAutoReconcileSettings()
        auto.enabled = true
        auto.maxLlmCallsPerDay = 5
        auto.minIntervalMinutes = 60
        auto.autoCompleteThreshold = 0.9
        auto.confirmThreshold = 0.6
        config.autoReconcile = auto
        config.syncMarkdownCheckbox = false
        try config.save(todoRoot: todo)
        #expect(TodoConfig.configURL(for: todo).path == root.appendingPathComponent(".chatsift-todo.json").path)
        #expect(TodoConfig.load(todoRoot: todo) == config)

        // 非法值回退默认，未知分组回退 day
        let parsed = TodoConfig.from(dictionary: [
            "window_days": 0,
            "windows": [7, 7, 999, "x"],
            "priority": "  高  ",
            "high_only": true,
            "group_by": "bad",
            "dedupe": 1,
            "title": "  ",
            "pinned": [" a ", "a", ""],
            "review": false,
            "remind": true,
        ])
        #expect(parsed.windowDays == 14)
        #expect(parsed.windows == [7])
        #expect(parsed.priority == "高")
        #expect(parsed.highOnly)
        #expect(parsed.groupBy == .day)
        #expect(parsed.dedupe)
        #expect(parsed.title == TodoConfig.defaultTitle)
        #expect(parsed.pinned == ["a"])
        #expect(parsed.remind)

        let parsedNew = TodoConfig.from(dictionary: [
            "ttl_by_priority": ["高": 30, "低": 0, "中": 9999, "": -1],
            "due_grace_days": 999,
            "auto_extend_on_mention": false,
            "archive_retention_days": 10000,
            "auto_reconcile": [
                "enabled": false,
                "max_llm_calls_per_day": 5,
                "min_interval_minutes": 60,
                "auto_complete_threshold": 0.7,
                "confirm_threshold": 0.9,
            ],
            "sync_markdown_checkbox": 0,
        ])
        #expect(parsedNew.ttlByPriority["高"] == 30)
        #expect(parsedNew.ttlByPriority["低"] == 0)
        #expect(parsedNew.ttlByPriority["中"] == 7)
        #expect(parsedNew.ttlByPriority[""] == 7)
        #expect(parsedNew.dueGraceDays == TodoConfig.defaultDueGraceDays)
        #expect(!parsedNew.autoExtendOnMention)
        #expect(parsedNew.archiveRetentionDays == TodoConfig.defaultArchiveRetentionDays)
        #expect(!parsedNew.autoReconcile.enabled)
        #expect(parsedNew.autoReconcile.maxLlmCallsPerDay == 5)
        #expect(parsedNew.autoReconcile.minIntervalMinutes == 60)
        #expect(parsedNew.autoReconcile.autoCompleteThreshold == 0.85)
        #expect(parsedNew.autoReconcile.confirmThreshold == 0.55)
        #expect(!parsedNew.syncMarkdownCheckbox)

        let configURL = TodoConfig.configURL(for: todo)
        try "{broken".write(to: configURL, atomically: true, encoding: .utf8)
        #expect(TodoConfig.load(todoRoot: todo) == TodoConfig())
    }

    @Test func scanAppliesFiltersDedupePinsAndProject() throws {
        let root = try makeTempDir("p1scan")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        try writeTodoFile(
            todo.appendingPathComponent("2026-12-25.md"),
            """
            ## 待办

            - [ ] 重复事项｜优先级：低｜来源：codex｜项目：ChatSift
            - [ ] 今日高优｜优先级：高｜来源：claude｜项目：ChatSift
            """
        )
        try writeTodoFile(
            todo.appendingPathComponent("2026-12-24.md"),
            "## 待办\n\n- [ ] 重复事项｜优先级：中｜来源：codex\n- [ ] 昨天中优｜优先级：中\n"
        )
        try writeTodoFile(
            todo.appendingPathComponent("2026-11-30.md"),
            "## 待办\n\n- [ ] 三十天内\n"
        )

        var config = TodoConfig()
        config.windowDays = 30
        config.highOnly = true
        let high = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday, config: config))
        #expect(high.items.map(\.text) == ["今日高优"])
        #expect(high.items.first?.project == "ChatSift")
        #expect(high.unfilteredCount == 5 && high.openCount == 1)

        config = TodoConfig()
        config.windowDays = 30
        config.highOnly = false
        config.dedupe = true
        config.pinned = ["昨天中优"]
        let deduped = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday, config: config))
        #expect(deduped.items.map(\.text) == ["昨天中优", "重复事项", "今日高优", "三十天内"])
        #expect(deduped.items[0].pinned && !deduped.items[1].pinned)
        let repeated = try #require(deduped.items.first { $0.text == "重复事项" })
        #expect(repeated.day == "2026-12-25")
        #expect(repeated.duplicateDays == ["2026-12-24"])
        #expect(repeated.source == "codex")
        #expect(repeated.project == "ChatSift")
    }

    @Test func groupingByWeekMonthSourceAndProject() throws {
        let root = try makeTempDir("group")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        try writeTodoFile(
            todo.appendingPathComponent("2026-12-25.md"),
            "## 待办\n\n- [ ] 置顶｜来源：claude｜项目：ChatSift\n- [ ] 第十四天｜来源：codex\n"
        )
        try writeTodoFile(
            todo.appendingPathComponent("2026-12-01.md"),
            "## 待办\n\n- [ ] 月初｜项目：ChatSift\n"
        )
        try writeTodoFile(
            todo.appendingPathComponent("2026-12-24.md"),
            "## 待办\n\n- [ ] 昨天\n"
        )
        var config = TodoConfig()
        config.windowDays = 30
        config.pinned = ["置顶"]
        let overview = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday, config: config))

        let byWeek = overview.groupedItems(by: .week)
        #expect(byWeek.first?.title == "置顶")
        #expect(byWeek.dropFirst().map(\.title) == ["2026-W52", "2026-W49"])
        #expect(TodoOverviewItem(day: "2026-12-25", text: "a", priority: "", source: "", url: todo).displayText == "a")

        let byMonth = overview.groupedItems(by: .month)
        #expect(byMonth.dropFirst().map(\.title) == ["2026-12"])

        let bySource = overview.groupedItems(by: .source)
        #expect(bySource.map(\.title) == ["置顶", "codex", "未标注来源"])

        let byProject = overview.groupedItems(by: .project)
        #expect(byProject.map(\.title) == ["置顶", "未标注项目", "ChatSift"])
    }

    @Test func completerBacksUpAndWritesOnlyMatchingLine() throws {
        let root = try makeTempDir("complete")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        let target = todo.appendingPathComponent("2026-12-25.md")
        let original = """
        ## 待办

        - [ ] 重复事项｜优先级：低｜来源：codex
        - [ ] 今日高优｜优先级：高｜项目：ChatSift
        """
        try writeTodoFile(target, original)

        let stamp = Date(timeIntervalSince1970: 1_797_000_000)
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        let stampText = formatter.string(from: stamp)

        try TodoCompleter.complete(todoRoot: todo, day: "2026-12-25", text: "重复事项", now: stamp)
        let updated = try String(contentsOf: target, encoding: .utf8)
        #expect(updated.contains("- [x] 重复事项｜优先级：低｜来源：codex"))
        #expect(updated.contains("- [ ] 今日高优｜优先级：高｜项目：ChatSift"))
        let backup = root.appendingPathComponent(".backups/todo/\(stampText)/raw/todo/2026-12-25.md")
        #expect(try String(contentsOf: backup, encoding: .utf8) == original)

        // 撤销完成（reopen）：把已完成行改回 - [ ]，同样写前备份
        try TodoCompleter.reopen(todoRoot: todo, day: "2026-12-25", text: "重复事项", now: stamp)
        let reopened = try String(contentsOf: target, encoding: .utf8)
        #expect(reopened == original)

        try TodoCompleter.complete(todoRoot: todo, day: "2026-12-25", text: "重复事项", now: stamp)
        do {
            try TodoCompleter.complete(todoRoot: todo, day: "2026-12-25", text: "重复事项", now: stamp)
            Issue.record("已完成的待办不应再次匹配")
        } catch let error as TodoCompletionError {
            #expect(error == .notFound(day: "2026-12-25", text: "重复事项"))
        }
        do {
            try TodoCompleter.complete(todoRoot: todo, day: "2026/12/25", text: "今日高优")
            Issue.record("非法日期应失败")
        } catch let error as TodoCompletionError {
            #expect(error == .invalidDay("2026/12/25"))
        }
        do {
            try TodoCompleter.complete(todoRoot: todo, day: "2026-12-23", text: "不存在")
            Issue.record("缺失文件应失败")
        } catch is TodoCompletionError {
            // expected
        }
    }

    @Test func todoReminderIsCountOnlyAndOptIn() {
        #expect(NotificationMessageBuilder.todoReminder(day: "2026-12-25", openCount: 0, highCount: 0) == nil)
        let message = NotificationMessageBuilder.todoReminder(
            day: "2026-12-25",
            openCount: 3,
            highCount: 1
        )
        #expect(message?.title == "未完成待办 3 条")
        #expect(message?.destination == .todo)
        #expect(message?.body.contains("2026-12-25") == true)
        #expect(message?.body.contains("高优先级 1 条") == true)
        #expect(message?.body.contains("待办正文") == false)
        #expect(TodoConfig().remind == false)
    }

    @Test @MainActor func appModelUpdatesConfigPinsAndCompletesTodoWithUndo() async throws {
        let root = try makeTempDir("p1model")
        defer { try? FileManager.default.removeItem(at: root) }
        let knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        let todo = knowledge.appendingPathComponent("raw/todo", isDirectory: true)
        let itemURL = todo.appendingPathComponent("\(SiftDate.today).md")
        try writeTodoFile(itemURL, "## 待办\n\n- [ ] 勾选我\n")

        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(root.path, forKey: "siftHomeOverride")
        let model = AppModel(defaults: defaults)
        model.binaryResolver = { _ in nil }
        model.noteOpener = { _ in }
        model.todoUndoDuration = 5

        model.reload()
        let deadline = Date().addingTimeInterval(10)
        while model.snapshot.todoOverview == nil && Date() < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let first = try #require(model.snapshot.todoOverview?.items.first)

        model.updateTodoConfig { config in
            config.windowDays = 30
            config.groupBy = .project
            config.remind = true
            config.ttlByPriority["高"] = 21
            config.dueGraceDays = 2
            config.autoReconcile.maxLlmCallsPerDay = 5
        }
        let configDeadline = Date().addingTimeInterval(10)
        while model.snapshot.todoOverview?.windowDays != 30 && Date() < configDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let saved = TodoConfig.load(todoRoot: todo)
        #expect(saved.windowDays == 30 && saved.groupBy == .project && saved.remind)
        #expect(saved.ttlByPriority["高"] == 21 && saved.dueGraceDays == 2)
        #expect(saved.autoReconcile.maxLlmCallsPerDay == 5)

        // 置顶写入配置 pinned（无账本旧行为）
        model.toggleTodoPin(first)
        let pinDeadline = Date().addingTimeInterval(10)
        while TodoConfig.load(todoRoot: todo).pinned.isEmpty && Date() < pinDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(TodoConfig.load(todoRoot: todo).pinned == ["勾选我"])

        // 点击即完成：无确认弹窗，直接落盘并出现撤销 Toast
        model.completeTodo(first, from: .dashboard)
        #expect(model.todoCompletionError == nil)
        #expect(model.todoUndo?.surface == .dashboard)
        #expect(model.todoUndo?.item.text == "勾选我")
        #expect(try String(contentsOf: itemURL, encoding: .utf8).contains("- [x] 勾选我"))
        let backupRoot = knowledge.appendingPathComponent(".backups/todo", isDirectory: true)
        let backups = FileManager.default.enumerator(at: backupRoot, includingPropertiesForKeys: nil)?.allObjects as? [URL] ?? []
        #expect(backups.contains { $0.lastPathComponent == "\(SiftDate.today).md" })

        let afterDeadline = Date().addingTimeInterval(10)
        while (model.snapshot.todoOverview?.openCount ?? -1) != 0 && Date() < afterDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(model.snapshot.todoOverview?.openCount == 0)

        // 5 秒内（测试缩短为 0.15s）可撤销
        model.undoTodoCompletion()
        #expect(model.todoUndo == nil)
        #expect(try String(contentsOf: itemURL, encoding: .utf8).contains("- [ ] 勾选我"))
        let undoDeadline = Date().addingTimeInterval(10)
        while (model.snapshot.todoOverview?.openCount ?? 0) != 1 && Date() < undoDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(model.snapshot.todoOverview?.openCount == 1)

        // Toast 到期自动消失
        let current = try #require(model.snapshot.todoOverview?.items.first)
        model.todoUndoDuration = 0.05
        model.completeTodo(current, from: .menuBar)
        #expect(model.todoUndo?.surface == .menuBar)
        let dismissDeadline = Date().addingTimeInterval(10)
        while model.todoUndo != nil && Date() < dismissDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(model.todoUndo == nil)
    }

    @Test @MainActor func completionErrorOnlyTargetsInitiatingSurface() async throws {
        let root = try makeTempDir("surface")
        defer { try? FileManager.default.removeItem(at: root) }
        let knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        let todo = knowledge.appendingPathComponent("raw/todo", isDirectory: true)
        try writeTodoFile(todo.appendingPathComponent("2026-12-25.md"), "## 待办\n\n- [ ] 待办\n")

        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(root.path, forKey: "siftHomeOverride")
        let model = AppModel(defaults: defaults)
        model.binaryResolver = { _ in nil }
        model.noteOpener = { _ in }
        model.reload()
        let deadline = Date().addingTimeInterval(10)
        while model.snapshot.todoOverview == nil && Date() < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }

        // 失败提示只展示在发起界面；非发起界面 clear 不误清
        let invalid = TodoOverviewItem(
            day: "2026/12/25",
            text: "坏日期",
            priority: "",
            source: "",
            url: todo.appendingPathComponent("bad.md")
        )
        model.completeTodo(invalid, from: .menuBar)
        #expect(model.todoCompletionError != nil)
        #expect(model.todoUndo == nil)
        #expect(model.isPresentingTodoError(on: .menuBar))
        #expect(!model.isPresentingTodoError(on: .dashboard))
        model.clearTodoError(for: .dashboard)
        #expect(model.todoCompletionError != nil)
        model.clearTodoError(for: .menuBar)
        #expect(model.todoCompletionError == nil)
    }

    @Test @MainActor func vaultFileMonitorNotifiesOnChangesAndStops() async throws {
        let root = try makeTempDir("monitor")
        defer { try? FileManager.default.removeItem(at: root) }
        let monitor = VaultFileMonitor()
        var fired = false
        monitor.start(paths: [root.path], latency: 0.1) { fired = true }
        #expect(monitor.isRunning)
        #expect(monitor.watchedPaths == [root.path])
        try await Task.sleep(for: .milliseconds(150))
        try "change".write(
            to: root.appendingPathComponent("TODO.md"),
            atomically: true,
            encoding: .utf8
        )
        let deadline = Date().addingTimeInterval(10)
        while !fired && Date() < deadline {
            try await Task.sleep(for: .milliseconds(30))
        }
        #expect(fired)
        monitor.stop()
        #expect(!monitor.isRunning)
        #expect(monitor.watchedPaths.isEmpty)
    }
}

@Suite("待办账本 App 适配")
struct TodoLedgerAppTests {
    private func makeLedgerItem(
        id: String,
        title: String,
        status: String = "open",
        pinned: Bool = false,
        detail: String = "",
        lastSeen: String = todoToday,
        created: String = "2026-12-24T09:00:00",
        ttlDays: Int? = 7,
        dueAt: String? = nil,
        expiresAt: String? = "2026-12-30",
        priority: String = "高",
        project: String = "ChatSift",
        resolution: TodoLedgerResolution = TodoLedgerResolution()
    ) -> TodoLedgerItem {
        TodoLedgerItem(
            id: id,
            version: 1,
            title: title,
            detail: detail,
            status: status,
            priority: priority,
            project: project,
            pinned: pinned,
            createdAt: created,
            updatedAt: created,
            lastSeenDay: lastSeen,
            seenDays: ["2026-12-24", lastSeen],
            sources: [
                TodoLedgerSource(
                    day: lastSeen,
                    file: "\(lastSeen).md",
                    rawText: "\(title)｜优先级：\(priority)",
                    agent: "codex"
                ),
            ],
            ttl: TodoLedgerTTL(
                ttlDays: ttlDays,
                dueAt: dueAt,
                expiresAt: expiresAt,
                autoExtendOnMention: true
            ),
            resolution: resolution
        )
    }

    @Test func configAndLedgerJSONContractMatchesPython() {
        let config = TodoConfig().dictionary
        #expect(Set(config.keys) == [
            "window_days", "windows", "priority", "high_only", "group_by", "dedupe",
            "title", "pinned", "review", "remind", "ttl_by_priority", "due_grace_days",
            "auto_extend_on_mention", "archive_retention_days", "auto_reconcile",
            "sync_markdown_checkbox",
        ])
        #expect((config["ttl_by_priority"] as? [String: Int]) == ["高": 14, "中": 7, "低": 3, "": 7])
        #expect(config["due_grace_days"] as? Int == 1)
        #expect(config["auto_extend_on_mention"] as? Bool == true)
        #expect(config["archive_retention_days"] as? Int == 30)
        #expect(config["sync_markdown_checkbox"] as? Bool == true)
        let auto = try! #require(config["auto_reconcile"] as? [String: Any])
        #expect(Set(auto.keys) == [
            "enabled", "max_llm_calls_per_day", "min_interval_minutes",
            "auto_complete_threshold", "confirm_threshold",
        ])
        #expect(auto["enabled"] as? Bool == true)
        #expect(auto["max_llm_calls_per_day"] as? Int == 3)
        #expect(auto["min_interval_minutes"] as? Int == 180)
        #expect(auto["auto_complete_threshold"] as? Double == 0.85)
        #expect(auto["confirm_threshold"] as? Double == 0.55)

        let ledger = TodoLedger().dictionary
        #expect(Set(ledger.keys) == ["schema_version", "updated_at", "budget", "items"])
        let budget = try! #require(ledger["budget"] as? [String: Any])
        #expect(Set(budget.keys) == ["date", "llm_calls_used", "last_reconcile_at", "last_evidence_hash"])
        let item = TodoLedgerItem().dictionary
        #expect(Set(item.keys) == [
            "id", "version", "title", "detail", "status", "priority", "project", "pinned",
            "created_at", "updated_at", "last_seen_day", "seen_days", "sources", "ttl",
            "resolution", "guard", "history",
        ])
        let ttl = try! #require(item["ttl"] as? [String: Any])
        #expect(Set(ttl.keys) == ["ttl_days", "due_at", "expires_at", "auto_extend_on_mention"])
        let resolution = try! #require(item["resolution"] as? [String: Any])
        #expect(Set(resolution.keys) == ["by", "confidence", "evidence", "evidence_ref", "resolved_at"])
        let guardValue = try! #require(item["guard"] as? [String: Any])
        #expect(Set(guardValue.keys) == ["user_locked_open", "rejected_evidence_hashes"])
    }

    @Test func scannerReadsLedgerAsSingleSourceAndFallsBackToMarkdown() throws {
        let root = try makeTempDir("ledger-scan")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        try FileManager.default.createDirectory(at: todo, withIntermediateDirectories: true)
        // 旧 Markdown 也有数据，但账本存在时必须优先账本
        try writeTodoFile(todo.appendingPathComponent("2026-12-25.md"), "## 待办\n\n- [ ] 旧 Markdown 不应出现\n")

        let resolution = TodoLedgerResolution(
            by: "llm",
            confidence: 0.72,
            evidence: "终端显示全部测试通过",
            evidenceRef: "sha256:abc",
            resolvedAt: "2026-12-25T08:00:00"
        )
        let ledger = TodoLedger(
            schemaVersion: 1,
            updatedAt: "2026-12-25T08:00:00",
            budget: TodoLedgerBudget(
                date: todoToday,
                llmCallsUsed: 2,
                lastReconcileAt: "2026-12-25T08:00:00",
                lastEvidenceHash: "sha256:evidence"
            ),
            items: [
                makeLedgerItem(
                    id: "todo-open1",
                    title: "给账本加详情",
                    detail: "保留精简标题，完整说明折叠",
                    lastSeen: todoToday,
                    ttlDays: 7,
                    dueAt: "2026-12-28",
                    expiresAt: "2026-12-30"
                ),
                makeLedgerItem(
                    id: "todo-confirm1",
                    title: "疑似已完成项",
                    status: "needs_confirm",
                    lastSeen: todoToday,
                    resolution: resolution
                ),
                makeLedgerItem(
                    id: "todo-auto1",
                    title: "自动完成项",
                    status: "auto_done",
                    lastSeen: "2026-12-24",
                    resolution: TodoLedgerResolution(
                        by: "llm",
                        confidence: 0.95,
                        evidence: "已合并提交",
                        evidenceRef: "sha256:def",
                        resolvedAt: "2026-12-25T08:00:00"
                    )
                ),
                makeLedgerItem(
                    id: "todo-overdue",
                    title: "截止日已过",
                    lastSeen: "2026-12-24",
                    ttlDays: 7,
                    dueAt: "2026-12-20",
                    expiresAt: "2026-12-30"
                ),
                makeLedgerItem(
                    id: "todo-old",
                    title: "窗口外旧条目",
                    lastSeen: "2026-11-01",
                    created: "2026-11-01T09:00:00",
                    expiresAt: "2026-12-30"
                ),
            ]
        )
        try TodoLedgerStore.save(ledger, todoRoot: todo, backup: false)

        let overview = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday))
        #expect(overview.ledgerUsed)
        #expect(overview.items.map(\.ledgerID) == ["todo-open1"])
        #expect(overview.items.first?.text == "给账本加详情")
        #expect(overview.items.first?.detail == "保留精简标题，完整说明折叠")
        #expect(overview.items.first?.dueAt == "2026-12-28")
        #expect(overview.items.first?.daysUntilExpiry == 3)
        #expect(overview.items.first?.mentions == 2)
        #expect(overview.needsConfirmItems.map(\.ledgerID) == ["todo-confirm1"])
        #expect(overview.needsConfirmItems.first?.resolutionConfidence == 0.72)
        #expect(overview.needsConfirmItems.first?.resolutionEvidence == "终端显示全部测试通过")
        #expect(Set(overview.handledItems.map(\.ledgerID)) == ["todo-auto1", "todo-overdue"])
        #expect(overview.autoDoneCount == 1 && overview.expiredCount == 1)
        #expect(overview.openCount == 2)
        #expect(overview.todayReconcileCalls == 2)
        #expect(overview.todayReconcileLimit == 3)

        // 账本删除后回退旧 Markdown 扫描
        try FileManager.default.removeItem(at: TodoLedgerStore.fileURL(for: todo))
        let fallback = try #require(TodoScanner.scan(todoRoot: todo, wikiRoot: nil, today: todoToday))
        #expect(!fallback.ledgerUsed)
        #expect(fallback.items.map(\.text) == ["旧 Markdown 不应出现"])
    }

    @Test func ledgerStoreCompleteReopenSnoozePinAndBackup() throws {
        let root = try makeTempDir("ledger-store")
        defer { try? FileManager.default.removeItem(at: root) }
        let todo = root.appendingPathComponent("raw/todo", isDirectory: true)
        let md = todo.appendingPathComponent("2026-12-25.md")
        try writeTodoFile(md, "## 待办\n\n- [ ] 账本条目｜优先级：高\n")
        let item = makeLedgerItem(id: "todo-open1", title: "账本条目")
        try TodoLedgerStore.save(
            TodoLedger(schemaVersion: 1, updatedAt: "2026-12-25T08:00:00", items: [item]),
            todoRoot: todo,
            backup: false
        )

        var config = TodoConfig()
        config.syncMarkdownCheckbox = true
        let done = try TodoLedgerStore.complete(todoRoot: todo, itemID: "todo-open1", config: config)
        #expect(done.status == "done")
        #expect(done.version == 2)
        #expect(done.resolution.by == "user")
        #expect(done.history.last?.event == "completed")
        #expect(try String(contentsOf: md, encoding: .utf8).contains("- [x] 账本条目"))
        #expect(FileManager.default.fileExists(atPath: TodoLedgerStore.fileURL(for: todo).path))
        let backupRoot = root.appendingPathComponent(".backups/todo-ledger", isDirectory: true)
        let backupFolders = try FileManager.default.contentsOfDirectory(at: backupRoot, includingPropertiesForKeys: nil)
        #expect(!backupFolders.isEmpty)

        // 延期：截止日 / 有效期顺延 7 天并恢复 open
        let snoozed = try TodoLedgerStore.snooze(
            todoRoot: todo,
            itemID: "todo-open1",
            days: 7,
            config: config,
            today: todoToday
        )
        #expect(snoozed.status == "open")
        #expect(snoozed.resolution.by.isEmpty)
        #expect(snoozed.history.last?.event == "snoozed")

        // 置顶
        let pinned = try TodoLedgerStore.setPinned(todoRoot: todo, itemID: "todo-open1", pinned: true)
        #expect(pinned.pinned)
        #expect(pinned.history.last?.event == "pinned")

        // 重开：LLM 判定过的条目写防误判锁
        let llmResolved = makeLedgerItem(
            id: "todo-confirm1",
            title: "疑似已完成项",
            status: "needs_confirm",
            resolution: TodoLedgerResolution(
                by: "llm",
                confidence: 0.7,
                evidence: "会话里说做完了",
                evidenceRef: "sha256:abc",
                resolvedAt: "2026-12-25T08:00:00"
            )
        )
        var ledger = try #require(TodoLedgerStore.load(todoRoot: todo))
        ledger.items.append(llmResolved)
        try TodoLedgerStore.save(ledger, todoRoot: todo, backup: false)
        let reopened = try TodoLedgerStore.reopen(
            todoRoot: todo,
            itemID: "todo-confirm1",
            config: config,
            note: "用户驳回疑似完成",
            today: todoToday
        )
        #expect(reopened.status == "open")
        #expect(reopened.guardLock.userLockedOpen)
        #expect(reopened.guardLock.rejectedEvidenceHashes.contains("sha256:abc"))
        #expect(reopened.history.last?.event == "rejected")
        _ = snoozed
    }

    @Test @MainActor func appModelCompletesWithUndoConfirmsRejectsAndRestoresLedger() async throws {
        let root = try makeTempDir("ledger-app")
        defer { try? FileManager.default.removeItem(at: root) }
        let knowledge = root.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        let todo = knowledge.appendingPathComponent("raw/todo", isDirectory: true)
        let md = todo.appendingPathComponent("\(todoToday).md")
        try writeTodoFile(md, "## 待办\n\n- [ ] 今天要做｜优先级：高\n")

        let open = makeLedgerItem(id: "todo-open1", title: "今天要做", lastSeen: todoToday)
        let confirm = makeLedgerItem(
            id: "todo-confirm1",
            title: "疑似完成",
            status: "needs_confirm",
            lastSeen: todoToday,
            resolution: TodoLedgerResolution(
                by: "llm",
                confidence: 0.7,
                evidence: "证据",
                evidenceRef: "sha256:abc",
                resolvedAt: "2026-12-25T08:00:00"
            )
        )
        let confirm2 = makeLedgerItem(
            id: "todo-confirm2",
            title: "再确认",
            status: "needs_confirm",
            lastSeen: todoToday
        )
        let auto = makeLedgerItem(
            id: "todo-auto1",
            title: "自动完成",
            status: "auto_done",
            lastSeen: todoToday,
            resolution: TodoLedgerResolution(
                by: "llm",
                confidence: 0.95,
                evidence: "已交付",
                evidenceRef: "sha256:def",
                resolvedAt: "2026-12-25T08:00:00"
            )
        )
        let handled = TodoLedger(
            schemaVersion: 1,
            updatedAt: "2026-12-25T08:00:00",
            budget: TodoLedgerBudget(date: todoToday, llmCallsUsed: 1),
            items: [open, confirm, confirm2, auto]
        )
        try TodoLedgerStore.save(handled, todoRoot: todo, backup: false)

        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(root.path, forKey: "siftHomeOverride")
        let model = AppModel(defaults: defaults)
        model.binaryResolver = { _ in nil }
        model.noteOpener = { _ in }
        model.todoUndoDuration = 5

        // 直接给快照注入不了，触发 reload 后等待扫描
        model.reload()
        let deadline = Date().addingTimeInterval(10)
        while model.snapshot.todoOverview == nil && Date() < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let overview = try #require(model.snapshot.todoOverview)
        let item = try #require(overview.items.first)
        let confirmItem = try #require(overview.needsConfirmItems.first { $0.ledgerID == "todo-confirm1" })
        let confirm2Item = try #require(overview.needsConfirmItems.first { $0.ledgerID == "todo-confirm2" })
        let autoItem = try #require(overview.handledItems.first)

        // 点击即完成 → 账本 done + Markdown [x] + 撤销 Toast
        model.completeTodo(item, from: .dashboard)
        #expect(model.todoCompletionError == nil)
        #expect(model.todoUndo?.item.ledgerID == "todo-open1")
        var after = try #require(TodoLedgerStore.load(todoRoot: todo))
        #expect(after.items.first { $0.id == "todo-open1" }?.status == "done")
        #expect(try String(contentsOf: md, encoding: .utf8).contains("- [x] 今天要做"))

        // 撤销 → open + Markdown 回流
        model.undoTodoCompletion()
        after = try #require(TodoLedgerStore.load(todoRoot: todo))
        #expect(after.items.first { $0.id == "todo-open1" }?.status == "open")
        #expect(try String(contentsOf: md, encoding: .utf8).contains("- [ ] 今天要做"))

        // needs_confirm：确认即完成
        model.confirmTodo(confirmItem, from: .dashboard)
        after = try #require(TodoLedgerStore.load(todoRoot: todo))
        #expect(after.items.first { $0.id == "todo-confirm1" }?.status == "done")

        // needs_confirm：未完成/驳回 → open + 防误判锁
        model.reopenTodo(confirm2Item, note: "用户驳回疑似完成", from: .dashboard)
        after = try #require(TodoLedgerStore.load(todoRoot: todo))
        let confirm2After = try #require(after.items.first { $0.id == "todo-confirm2" })
        #expect(confirm2After.status == "open")
        #expect(confirm2After.guardLock.userLockedOpen)

        // 自动处理区一键恢复：写防误判锁
        model.reopenTodo(autoItem, note: "用户恢复自动处理", from: .dashboard)
        after = try #require(TodoLedgerStore.load(todoRoot: todo))
        let autoAfter = try #require(after.items.first { $0.id == "todo-auto1" })
        #expect(autoAfter.status == "open")
        #expect(autoAfter.guardLock.userLockedOpen)

        // 置顶与 +7 天
        model.toggleTodoPin(autoItem, from: .dashboard)
        model.snoozeTodo(autoItem, days: 7, from: .dashboard)
        after = try #require(TodoLedgerStore.load(todoRoot: todo))
        let pinnedAndSnoozed = try #require(after.items.first { $0.id == "todo-auto1" })
        #expect(pinnedAndSnoozed.pinned)
        #expect(pinnedAndSnoozed.history.contains { $0.event == "snoozed" })
    }
}
