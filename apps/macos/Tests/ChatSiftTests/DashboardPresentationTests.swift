import Testing
@testable import ChatSift

@Suite("总览来源筛选")
struct DashboardPresentationTests {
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
