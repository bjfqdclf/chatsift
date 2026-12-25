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
