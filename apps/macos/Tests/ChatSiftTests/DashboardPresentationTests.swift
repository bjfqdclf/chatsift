import Foundation
import Testing
@testable import ChatSift

@Suite("总览来源筛选")
struct DashboardPresentationTests {
    @Test func defaultFilterIsDefaultSources() {
        #expect(TodaySourceFilter.default == .defaults)
        #expect(TodaySourceFilter.default.title == "默认来源")
    }

    @Test func filterKeepsSourceOrderAndClassifiesDonePendingDefaults() {
        let sources = AgentSource.allCases
        let defaults: Set<AgentSource> = [.claude, .codex]
        let done: Set<AgentSource> = [.claude, .opencode]
        func filtered(_ filter: TodaySourceFilter) -> [AgentSource] {
            TodaySourceFilter.filtered(sources, defaults: defaults, isDone: { done.contains($0) }, filter: filter)
        }
        #expect(filtered(.all) == sources)
        #expect(filtered(.defaults) == [.claude, .codex])
        #expect(filtered(.done) == [.claude, .opencode])
        #expect(filtered(.pending) == sources.filter { !done.contains($0) })
        #expect(filtered(.pending).contains(.codex))
        #expect(!filtered(.done).contains(.codex))
    }

    @Test func todoScoreCombinesPriorityPinnedMentionsAndExpiry() {
        func item(
            priority: String = "",
            pinned: Bool = false,
            mentions: Int = 1,
            daysUntilExpiry: Int? = nil,
            dueAt: String = ""
        ) -> TodoOverviewItem {
            TodoOverviewItem(
                day: "2026-12-29",
                text: "待办",
                priority: priority,
                source: "codex",
                url: URL(fileURLWithPath: "/tmp/todo.md"),
                pinned: pinned,
                mentions: mentions,
                daysUntilExpiry: daysUntilExpiry,
                dueAt: dueAt
            )
        }
        #expect(TodoScorePresentation.score(for: item()).value == 10)
        #expect(TodoScorePresentation.score(for: item()).tone == .neutral)
        #expect(TodoScorePresentation.score(for: item(priority: "低")).value == 20)
        #expect(TodoScorePresentation.score(for: item(priority: "低")).tone == .ok)
        #expect(TodoScorePresentation.score(for: item(priority: "中")).tone == .ok)
        #expect(TodoScorePresentation.score(for: item(priority: "高")).value == 60)
        #expect(TodoScorePresentation.score(for: item(priority: "高")).tone == .warn)
        // 高分：高优 + 置顶 + 多次出现 + 临期 + 截止。
        let top = TodoScorePresentation.score(for: item(
            priority: "高",
            pinned: true,
            mentions: 20,
            daysUntilExpiry: 1,
            dueAt: "2026-12-30"
        ))
        #expect(top.value == 100)
        #expect(top.tone == .fail)
        // 累计出现加分封顶 10，不重复叠加超过上限。
        let many = TodoScorePresentation.score(for: item(priority: "中", mentions: 20))
        #expect(many.value == 50)
        #expect(many.tone == .warn)
        // 已过期不计临期加分。
        #expect(TodoScorePresentation.score(for: item(priority: "低", daysUntilExpiry: 5)).value == 20)
    }

    @Test func filterTitlesAndSymbolsAreDistinct() {
        let filters = TodaySourceFilter.allCases
        #expect(Set(filters.map(\.title)).count == filters.count)
        #expect(Set(filters.map(\.symbol)).count == filters.count)
        for filter in filters {
            #expect(!filter.title.isEmpty)
            #expect(!filter.symbol.isEmpty)
        }
    }
}
