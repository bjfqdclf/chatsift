import Foundation
import Testing
@testable import ChatSift

private final class FakeUsageRunner: ModelUsageProcessRunning {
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

private let sampleUsageJSON = """
{
  "days": 30,
  "operation": null,
  "model": null,
  "totals": {
    "calls": 3,
    "ok": 2,
    "error": 1,
    "unavailable": 0,
    "prompt_tokens": 1000,
    "completion_tokens": 500,
    "total_tokens": 1500
  },
  "by_operation": {
    "digest": {"calls": 2, "ok": 2, "error": 0, "unavailable": 0, "prompt_tokens": 800, "completion_tokens": 400, "total_tokens": 1200},
    "compile": {"calls": 1, "ok": 0, "error": 1, "unavailable": 0, "prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300}
  },
  "by_model": {
    "gpt-test": {"calls": 3, "ok": 2, "error": 1, "unavailable": 0, "prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}
  },
  "by_date": {
    "2026-12-29": {"calls": 3, "ok": 2, "error": 1, "unavailable": 0, "prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}
  },
  "records": [
    {
      "timestamp": "2026-12-29T10:20:30+08:00",
      "date": "2026-12-29",
      "operation": "digest",
      "model": "gpt-test",
      "status": "ok",
      "prompt_tokens": 400,
      "completion_tokens": 200,
      "total_tokens": 600,
      "duration_ms": 1234
    },
    {
      "timestamp": "2026-12-29T10:21:30+08:00",
      "date": "2026-12-29",
      "operation": "compile",
      "model": "gpt-test",
      "status": "error",
      "prompt_tokens": null,
      "completion_tokens": null,
      "total_tokens": null,
      "duration_ms": null
    }
  ]
}
"""

@Suite("模型用量")
struct ModelUsageCLITests {
    @Test func argumentsIncludeDaysFiltersAndLimit() {
        #expect(
            ModelUsageCLI.arguments(days: 7, operation: "digest", model: "m1", limit: 20)
                == ["usage", "--json", "--days", "7", "--limit", "20", "--operation", "digest", "--model", "m1"]
        )
        #expect(
            ModelUsageCLI.arguments(days: 0, operation: " ", model: nil, limit: 5)
                == ["usage", "--json", "--days", "0", "--limit", "5"]
        )
        #expect(ModelUsageCLI.windowTitle(days: 0) == "全部时间")
        #expect(ModelUsageCLI.windowTitle(days: 30) == "最近 30 天")
    }

    @Test func parsesStructuredUsageJSONAndSortsBuckets() throws {
        let noisy = "log line before\n\(sampleUsageJSON)\nlog line after"
        let response = try #require(ModelUsageCLI.parse(noisy))
        #expect(response.days == 30)
        #expect(response.totals.calls == 3)
        #expect(response.totals.totalTokens == 1500)
        #expect(response.totals.error == 1)
        #expect(response.byOperation.map(\.title) == ["digest", "compile"])
        #expect(response.byModel.map(\.title) == ["gpt-test"])
        #expect(response.byDate.map(\.title) == ["2026-12-29"])
        #expect(response.records.count == 2)
        #expect(response.records[0].timestamp == "2026-12-29T10:20:30+08:00")
        #expect(response.records[0].totalTokens == 600)
        #expect(response.records[1].promptTokens == nil)
        #expect(response.records[1].durationMs == nil)
        #expect(response.records[0].id != response.records[1].id)
    }

    @Test func rejectsMalformedOrInvalidJSON() {
        #expect(ModelUsageCLI.parse("not json") == nil)
        #expect(ModelUsageCLI.parse("[]") == nil)
        #expect(ModelUsageCLI.parse("{\"totals\": {}}") == nil)
        #expect(ModelUsageCLI.parse("{\"totals\": {\"calls\": 1}, \"by_operation\": {}, \"by_model\": {}, \"by_date\": {}, \"records\": [{\"timestamp\": 1}]}") == nil)
    }

    @Test func formatsNumbersDurationsAndSemanticStatus() {
        #expect(ModelUsageCLI.tokenText(1500) == "1,500")
        #expect(ModelUsageCLI.tokenText(nil) == "用量未知")
        #expect(ModelUsageCLI.tokensText(0) == "0 tokens")
        #expect(ModelUsageCLI.durationText(890) == "890 ms")
        #expect(ModelUsageCLI.durationText(1234) == "1.23 s")
        #expect(ModelUsageCLI.durationText(nil) == "—")
        #expect(ModelUsageCLI.timestampDisplay("2026-12-29T10:20:30+08:00") == "2026-12-29 10:20")
        #expect(ModelUsageCLI.statusTitle("error") == "失败")
        #expect(ModelUsageCLI.statusTitle("unavailable") == "用量未知")
        let failure = ModelUsageCLI.failureMessage(stderr: "", stdout: "", exitCode: 4)
        #expect(failure.contains("内容已被修改"))
        #expect(!failure.contains("退出码"))
    }
}

@Suite("模型用量加载器")
@MainActor
struct ModelUsageStoreTests {
    @Test func loadParsesResponseAndUsesIndependentArguments() throws {
        let store = ModelUsageStore()
        let fake = FakeUsageRunner()
        store.runner = fake
        store.days = 7
        let binary = URL(fileURLWithPath: "/usr/bin/true")
        store.load(binary: binary, environment: ["SIFT_HOME": "/tmp/kb"])

        #expect(store.state == .loading)
        let start = try #require(fake.starts.first)
        #expect(start.binary == binary)
        #expect(start.arguments.contains("usage"))
        #expect(start.arguments.contains("--json"))
        #expect(start.arguments.contains("7"))
        #expect(!start.arguments.contains("--operation"))
        #expect(start.environment == ["SIFT_HOME": "/tmp/kb"])

        start.onStdout(sampleUsageJSON)
        start.onExit(0)
        guard case let .loaded(response) = store.state else {
            Issue.record("应进入 loaded")
            return
        }
        #expect(response.totals.totalTokens == 1500)
        #expect(response.records.count == 2)
        #expect(store.operationOptions == ["compile", "digest"])
        #expect(store.modelOptions == ["gpt-test"])

        // 切换筛选后只返回匹配项，但已有选项不丢失，且当前筛选项始终在列。
        store.operation = "digest"
        store.load(binary: binary, environment: [:])
        let filteredStart = try #require(fake.starts.last)
        #expect(filteredStart.arguments.contains("--operation"))
        #expect(filteredStart.arguments.contains("digest"))
        filteredStart.onStdout("""
        {
          "days": 7,
          "operation": "digest",
          "model": null,
          "totals": {"calls": 1, "ok": 1, "error": 0, "unavailable": 0, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
          "by_operation": {"digest": {"calls": 1, "ok": 1, "error": 0, "unavailable": 0, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
          "by_model": {"other-model": {"calls": 1, "ok": 1, "error": 0, "unavailable": 0, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
          "by_date": {},
          "records": []
        }
        """)
        filteredStart.onExit(0)
        #expect(store.operationOptions == ["compile", "digest"])
        #expect(store.modelOptions == ["gpt-test"])
        store.operation = nil
        store.load(binary: binary, environment: [:])
        let fullAgainStart = try #require(fake.starts.last)
        fullAgainStart.onStdout(sampleUsageJSON)
        fullAgainStart.onExit(0)
        #expect(store.operationOptions == ["compile", "digest"])
        #expect(store.modelOptions == ["gpt-test"])
    }

    @Test func mapsFailuresWithoutRawExitLabels() throws {
        let store = ModelUsageStore()
        let fake = FakeUsageRunner()
        store.runner = fake
        store.load(binary: URL(fileURLWithPath: "/usr/bin/true"), environment: [:])
        let start = try #require(fake.starts.first)
        start.onStderr("boom at /Users/secret/kb\n")
        start.onExit(1)
        let message = try #require(store.state.errorMessage)
        #expect(message.contains("boom at <路径>"))
        #expect(!message.contains("退出码"))

        store.load(binary: URL(fileURLWithPath: "/usr/bin/true"), environment: [:])
        fake.starts.last?.onExit(2)
        #expect(store.state.errorMessage == ModelUsageCLI.unsupportedMessage)

        store.load(binary: nil, environment: [:])
        #expect(store.state.errorMessage == ModelUsageCLI.missingCLIMessage)
    }

    @Test func cancelDropsStaleCallbacksAndTimeoutFails() async throws {
        let store = ModelUsageStore()
        let fake = FakeUsageRunner()
        store.runner = fake
        store.timeout = 0.05
        store.load(binary: URL(fileURLWithPath: "/usr/bin/true"), environment: [:])
        let start = try #require(fake.starts.first)
        store.cancel()
        #expect(store.state == .idle)
        start.onStdout(sampleUsageJSON)
        start.onExit(0)
        #expect(store.state == .idle)

        store.load(binary: URL(fileURLWithPath: "/usr/bin/true"), environment: [:])
        for _ in 0..<200 where store.state.errorMessage == nil {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        #expect(store.state.errorMessage == ModelUsageCLI.timeoutMessage)
    }

    @Test func openModelUsageSwitchesActivityTabAndLoadsOnce() throws {
        let suite = "ChatSiftUsageTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = AppModel(defaults: defaults)
        let fake = FakeUsageRunner()
        model.modelUsageStore.runner = fake
        model.binaryPathSetting = "/usr/bin/true"
        model.reload()
        model.openModelUsage()
        #expect(model.section == .activity)
        #expect(model.activityTab == .usage)
        #expect(fake.starts.count == 1)
        model.reloadModelUsageIfNeeded()
        #expect(fake.starts.count == 1)
        model.modelUsageStore.days = 0
        #expect(model.modelUsageStore.days == 0)
    }
}
