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
        let deadline = Date().addingTimeInterval(3)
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
        let deadline2 = Date().addingTimeInterval(3)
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

    @Test @MainActor func appModelUpdatesConfigPinsAndCompletesTodo() async throws {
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

        model.reload()
        let deadline = Date().addingTimeInterval(3)
        while model.snapshot.todoOverview == nil && Date() < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let first = try #require(model.snapshot.todoOverview?.items.first)

        model.updateTodoConfig { config in
            config.windowDays = 30
            config.groupBy = .project
            config.remind = true
        }
        let configDeadline = Date().addingTimeInterval(3)
        while model.snapshot.todoOverview?.windowDays != 30 && Date() < configDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let saved = TodoConfig.load(todoRoot: todo)
        #expect(saved.windowDays == 30 && saved.groupBy == .project && saved.remind)

        model.requestCompleteTodo(first)
        #expect(model.pendingTodoCompletion != nil)
        model.cancelTodoCompletion()
        #expect(model.pendingTodoCompletion == nil)
        #expect(try String(contentsOf: itemURL, encoding: .utf8).contains("- [ ] 勾选我"))

        model.requestCompleteTodo(first)
        model.confirmTodoCompletion()
        #expect(model.pendingTodoCompletion == nil)
        #expect(model.todoCompletionError == nil)
        #expect(try String(contentsOf: itemURL, encoding: .utf8).contains("- [x] 勾选我"))
        let backupRoot = knowledge.appendingPathComponent(".backups/todo", isDirectory: true)
        let backups = FileManager.default.enumerator(at: backupRoot, includingPropertiesForKeys: nil)?.allObjects as? [URL] ?? []
        #expect(backups.contains { $0.lastPathComponent == "\(SiftDate.today).md" })

        let afterDeadline = Date().addingTimeInterval(3)
        while (model.snapshot.todoOverview?.openCount ?? -1) != 0 && Date() < afterDeadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(model.snapshot.todoOverview?.openCount == 0)
    }

    @Test @MainActor func completionAndErrorDialogsOnlyTargetInitiatingSurface() async throws {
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
        let deadline = Date().addingTimeInterval(3)
        while model.snapshot.todoOverview == nil && Date() < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        let overview = try #require(model.snapshot.todoOverview)
        let item = try #require(overview.items.first)

        // 从菜单栏发起：只有菜单栏展示确认框，主窗口不弹第二个
        model.requestCompleteTodo(item, from: .menuBar)
        #expect(model.pendingTodoCompletion?.surface == .menuBar)
        #expect(model.isPresentingTodoCompletion(on: .menuBar))
        #expect(!model.isPresentingTodoCompletion(on: .dashboard))
        model.cancelTodoCompletion()
        #expect(model.pendingTodoCompletion == nil)

        model.requestCompleteTodo(item, from: .dashboard)
        #expect(model.pendingTodoCompletion?.surface == .dashboard)
        #expect(model.isPresentingTodoCompletion(on: .dashboard))
        #expect(!model.isPresentingTodoCompletion(on: .menuBar))
        model.cancelTodoCompletion()

        // 失败弹窗同样只展示在发起界面；非发起界面 clear 不误清
        let invalid = TodoOverviewItem(
            day: "2026/12/25",
            text: "坏日期",
            priority: "",
            source: "",
            url: todo.appendingPathComponent("bad.md")
        )
        model.requestCompleteTodo(invalid, from: .menuBar)
        model.confirmTodoCompletion()
        #expect(model.todoCompletionError != nil)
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
        let deadline = Date().addingTimeInterval(3)
        while !fired && Date() < deadline {
            try await Task.sleep(for: .milliseconds(30))
        }
        #expect(fired)
        monitor.stop()
        #expect(!monitor.isRunning)
        #expect(monitor.watchedPaths.isEmpty)
    }
}
