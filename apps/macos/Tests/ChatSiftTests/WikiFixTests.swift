import Foundation
import Testing
@testable import ChatSift

private final class FakeWikiFixRunner: WikiLintProcessRunning {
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

private let fixPlanJSON = """
{
  "id": "plan-001",
  "operation": "fix",
  "created_at": "2026-12-29T10:00:00+08:00",
  "root": "/kb/wiki",
  "model": "test-model",
  "updates": [
    {
      "path": "concepts/a.md",
      "action": "fix",
      "summary": "补全 frontmatter",
      "issues": [{"level": "error", "code": "frontmatter.title", "message": "缺少 title"}],
      "after_content": "---\\ntitle: A\\n---\\n正文",
      "before_sha256": "abc"
    }
  ],
  "deletes": [],
  "guards": [{"path": "index.md", "before_sha256": "def"}]
}
"""

private let dedupePlanJSON = """
{
  "id": "plan-002",
  "operation": "dedupe",
  "created_at": "2026-12-29T10:05:00+08:00",
  "root": "/kb/wiki",
  "model": "test-model",
  "updates": [
    {"path": "concepts/keep.md", "action": "merge", "summary": "合并到保留页", "issues": [], "after_content": "合并后正文", "before_sha256": "aaa"},
    {"path": "concepts/other.md", "action": "link", "summary": "改写入链", "issues": [], "after_content": "改写后链接", "before_sha256": "bbb"}
  ],
  "deletes": [{"path": "concepts/dup.md", "before_sha256": "ccc"}],
  "guards": []
}
"""

@Suite("Wiki 两阶段操作解析")
struct WikiFixCLITests {
    @Test func argumentsMatchCLIContract() {
        #expect(
            WikiFixCLI.fixPlanArguments(pages: ["concepts/a.md"], model: "m1")
                == ["wiki", "fix", "--plan", "--json", "--page", "concepts/a.md", "--model", "m1"]
        )
        #expect(WikiFixCLI.fixPlanArguments() == ["wiki", "fix", "--plan", "--json"])
        #expect(WikiFixCLI.fixApplyArguments(planID: "p1") == ["wiki", "fix", "--apply", "p1", "--json"])
        #expect(
            WikiFixCLI.dedupePlanArguments(left: "a.md", right: "b.md", model: " m2 ")
                == ["wiki", "dedupe", "--plan", "--json", "--left", "a.md", "--right", "b.md", "--model", "m2"]
        )
        #expect(WikiFixCLI.dedupePlanArguments() == ["wiki", "dedupe", "--plan", "--json"])
        #expect(WikiFixCLI.dedupeApplyArguments(planID: "p2") == ["wiki", "dedupe", "--apply", "p2", "--json"])
    }

    @Test func parsesProgressLinesAndExcludesThemFromFailures() {
        #expect(WikiFixCLI.progressText(from: "  [修复 1/2] concepts/a.md  \n") == "[修复 1/2] concepts/a.md")
        #expect(WikiFixCLI.progressText(from: "[模型输出 1/2] concepts/a.md · 已收 12 字") != nil)
        #expect(WikiFixCLI.progressText(from: "[合并完成 1/1] a.md ↔ b.md") != nil)
        #expect(WikiFixCLI.progressText(from: "普通日志") == nil)
        let message = WikiFixCLI.failureMessage(
            stderr: "[修复 1/1] concepts/a.md\n[模型输出 1/1] concepts/a.md · 已收 12 字\n真实错误\n",
            exitCode: 1
        )
        #expect(message == "真实错误")
    }

    @Test func parsesPlanAndRejectsWrongOperationOrMissingID() throws {
        let noisy = "log\n" + fixPlanJSON + "\ntail"
        let plan = try #require(WikiFixCLI.parsePlan(noisy, expectedOperation: .fix))
        #expect(plan.id == "plan-001")
        #expect(plan.operation == "fix")
        #expect(plan.updates.count == 1)
        #expect(plan.updates[0].afterContent.contains("title: A"))
        #expect(plan.guards.count == 1)
        #expect(WikiFixCLI.parsePlan(fixPlanJSON, expectedOperation: .dedupe) == nil)
        #expect(WikiFixCLI.parsePlan("{\"id\":\"\",\"operation\":\"fix\",\"updates\":[]}", expectedOperation: .fix) == nil)
        #expect(WikiFixCLI.parsePlan("not json", expectedOperation: .fix) == nil)

        let dedupe = try #require(WikiFixCLI.parsePlan(dedupePlanJSON, expectedOperation: .dedupe))
        #expect(dedupe.updates.map(\.action) == ["merge", "link"])
        #expect(dedupe.deletes.map(\.path) == ["concepts/dup.md"])
        #expect(WikiFixCLI.dedupePlanSummary(dedupe).contains("合并 1 对"))
        #expect(WikiFixCLI.dedupePlanSummary(dedupe).contains("删除 1 页"))
        #expect(WikiFixCLI.dedupePlanSummary(dedupe).contains("改写 1 页入链"))
    }

    @Test func parsesApplyResultAndRequiresChanges() throws {
        let json = """
        {"plan_id": "p1", "operation": "fix", "updated": ["concepts/a.md"], "deleted": [], "backups": "/kb/wiki/.backups/wiki-fix/20261229-100000"}
        """
        let result = try #require(WikiFixCLI.parseApplyResult(json))
        #expect(result.planId == "p1")
        #expect(result.updated == ["concepts/a.md"])
        #expect(WikiFixCLI.applySummary(result) == "更新 1 页")
        #expect(WikiFixCLI.parseApplyResult("{\"plan_id\":\"p1\",\"updated\":[],\"deleted\":[]}") == nil)
        #expect(WikiFixCLI.parseApplyResult("nope") == nil)
    }

    @Test func classifiesFailuresWithConflictPayloadAndSemanticMessages() throws {
        let conflictJSON = "{\"error\": \"页面已被修改\", \"conflicts\": [\"/kb/wiki/concepts/a.md\"]}"
        let conflict = WikiFixCLI.failure(stderr: "", stdout: conflictJSON, exitCode: 4)
        #expect(conflict.kind == .conflict)
        #expect(conflict.message == "页面已被修改")
        #expect(conflict.conflicts.count == 1)
        #expect(conflict.isRetryable)

        let bareConflict = WikiFixCLI.failure(stderr: "", stdout: "", exitCode: 4)
        #expect(bareConflict.kind == .conflict)
        #expect(bareConflict.message == WikiFixCLI.conflictFallbackMessage)

        let busy = WikiFixCLI.failure(stderr: "", stdout: "", exitCode: 5)
        #expect(busy.kind == .busy)
        #expect(busy.message == WikiFixCLI.busyMessage)

        let unsupported = WikiFixCLI.failure(stderr: "", stdout: "", exitCode: 2)
        #expect(unsupported.kind == .unsupported)
        #expect(!unsupported.isRetryable)

        let generic = WikiFixCLI.failure(stderr: "模型超时 at /Users/me/kb\\n", exitCode: 1)
        #expect(generic.kind == .generic)
        #expect(generic.message.contains("<路径>"))
        #expect(!generic.message.contains("退出码"))

        let empty = WikiFixCLI.failure(stderr: "", stdout: "", exitCode: 1)
        #expect(!empty.message.contains("退出码"))
        #expect(empty.message.contains("执行失败"))
    }
}

@Suite("Wiki 两阶段操作状态机")
@MainActor
struct WikiFixFlowTests {
    private struct Harness {
        var model: AppModel
        var runner: FakeWikiFixRunner
        var defaults: UserDefaults
        var suite: String
        var home: URL

        func cleanup() {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
    }

    private func makeHarness(binary: String? = "/usr/bin/true") throws -> Harness {
        let suite = "ChatSiftWikiFixTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftWikiFixHome-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        let knowledge = home.appendingPathComponent("chatsift-knowledge", isDirectory: true)
        let wiki = knowledge.appendingPathComponent("wiki", isDirectory: true)
        try FileManager.default.createDirectory(at: wiki, withIntermediateDirectories: true)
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
        let fake = FakeWikiFixRunner()
        model.wikiFixRunner = fake
        model.wikiFlowTimeout = 2
        return Harness(model: model, runner: fake, defaults: defaults, suite: suite, home: home)
    }

    @Test func planFlowIsReadOnlyThenApplyReloads() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let logsBefore = model.logs.count
        let historyBefore = model.history.count

        model.startWikiFixPlan()
        #expect(model.showsWikiFixSheet)
        #expect(model.wikiFixFlow == .planning)
        #expect(!model.isRunning)
        #expect(harness.runner.starts.count == 1)
        let planStart = try #require(harness.runner.starts.first)
        #expect(planStart.arguments == ["wiki", "fix", "--plan", "--json"])
        #expect(!planStart.environment.isEmpty)
        #expect(planStart.environment["SIFT_WIKI_PROGRESS"] == "1")

        // 生成中不重复启动。
        model.startWikiFixPlan()
        #expect(harness.runner.starts.count == 1)

        planStart.onStdout(fixPlanJSON)
        planStart.onExit(0)
        guard case let .ready(plan) = model.wikiFixFlow else {
            Issue.record("应进入 ready")
            return
        }
        #expect(plan.id == "plan-001")
        #expect(!model.isRunning)
        #expect(model.logs.count == logsBefore)
        #expect(model.history.count == historyBefore)

        model.applyWikiFixPlan(plan)
        #expect(harness.runner.starts.count == 2)
        let applyStart = try #require(harness.runner.starts.last)
        #expect(applyStart.arguments == ["wiki", "fix", "--apply", "plan-001", "--json"])
        applyStart.onStdout("""
        {"plan_id": "plan-001", "operation": "fix", "updated": ["concepts/a.md"], "deleted": [], "backups": "/kb/wiki/.backups/wiki-fix/x"}
        """)
        applyStart.onExit(0)
        guard case let .applied(result) = model.wikiFixFlow else {
            Issue.record("应进入 applied")
            return
        }
        #expect(result.updated == ["concepts/a.md"])
        #expect(!model.wikiFlowBusy)
    }

    @Test func conflictAndBusyErrorsAreClassifiedWithoutWriting() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.startWikiDedupePlan(left: "a.md", right: "b.md")
        #expect(model.showsWikiDedupeSheet)
        let start = try #require(harness.runner.starts.first)
        #expect(start.arguments == ["wiki", "dedupe", "--plan", "--json", "--left", "a.md", "--right", "b.md"])
        start.onStdout(dedupePlanJSON)
        start.onExit(0)
        guard case let .ready(plan) = model.wikiDedupeFlow else {
            Issue.record("应进入 ready")
            return
        }
        #expect(plan.deletes.count == 1)

        model.applyWikiDedupePlan(plan)
        let applyStart = try #require(harness.runner.starts.last)
        #expect(applyStart.arguments == ["wiki", "dedupe", "--apply", "plan-002", "--json"])
        applyStart.onStdout("{\"error\": \"页面已被修改\", \"conflicts\": [\"concepts/dup.md\"]}")
        applyStart.onStderr("页面已被修改")
        applyStart.onExit(4)
        guard case let .failed(failure) = model.wikiDedupeFlow else {
            Issue.record("应进入 failed")
            return
        }
        #expect(failure.kind == .conflict)
        #expect(failure.conflicts == ["concepts/dup.md"])
        #expect(!failure.isRetryable == false)

        model.regenerateWikiDedupePlan()
        let retryStart = try #require(harness.runner.starts.last)
        #expect(retryStart.arguments == ["wiki", "dedupe", "--plan", "--json", "--left", "a.md", "--right", "b.md"])
        retryStart.onExit(5)
        guard case let .failed(busy) = model.wikiDedupeFlow else {
            Issue.record("应进入 failed")
            return
        }
        #expect(busy.kind == .busy)
        #expect(!busy.message.contains("退出码"))
    }

    @Test func regenerateKeepsExplicitFixPagesAndDedupePair() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model

        model.startWikiFixPlan(pages: ["concepts/a.md", "concepts/b.md"])
        let firstFix = try #require(harness.runner.starts.first)
        #expect(firstFix.arguments == ["wiki", "fix", "--plan", "--json", "--page", "concepts/a.md", "--page", "concepts/b.md"])
        firstFix.onExit(1)
        model.regenerateWikiFixPlan()
        let retryFix = try #require(harness.runner.starts.last)
        #expect(retryFix.arguments == ["wiki", "fix", "--plan", "--json", "--page", "concepts/a.md", "--page", "concepts/b.md"])
        model.dismissWikiFixSheet()

        model.startWikiDedupePlan(left: "concepts/x.md", right: "concepts/y.md")
        let firstDedupe = try #require(harness.runner.starts.last)
        #expect(firstDedupe.arguments == ["wiki", "dedupe", "--plan", "--json", "--left", "concepts/x.md", "--right", "concepts/y.md"])
        firstDedupe.onExit(1)
        model.regenerateWikiDedupePlan()
        let retryDedupe = try #require(harness.runner.starts.last)
        #expect(retryDedupe.arguments == ["wiki", "dedupe", "--plan", "--json", "--left", "concepts/x.md", "--right", "concepts/y.md"])
        // 显式传入新配对时覆盖旧配对。
        retryDedupe.onExit(1)
        model.regenerateWikiDedupePlan(left: "concepts/m.md", right: "concepts/n.md")
        let replaced = try #require(harness.runner.starts.last)
        #expect(replaced.arguments == ["wiki", "dedupe", "--plan", "--json", "--left", "concepts/m.md", "--right", "concepts/n.md"])
        model.dismissWikiDedupeSheet()

        // 自动查找模式重生成仍不带配对参数。
        model.startWikiDedupePlan()
        let auto = try #require(harness.runner.starts.last)
        #expect(auto.arguments == ["wiki", "dedupe", "--plan", "--json"])
        auto.onExit(1)
        model.regenerateWikiDedupePlan()
        let autoRetry = try #require(harness.runner.starts.last)
        #expect(autoRetry.arguments == ["wiki", "dedupe", "--plan", "--json"])
    }

    @Test func missingBinaryOrWikiRootFailsWithoutStarting() throws {
        let noBinary = try makeHarness(binary: nil)
        defer { noBinary.cleanup() }
        noBinary.model.startWikiFixPlan()
        #expect(noBinary.runner.starts.isEmpty)
        guard case let .failed(failure) = noBinary.model.wikiFixFlow else {
            Issue.record("缺二进制应 failed")
            return
        }
        #expect(failure.message == WikiFixCLI.missingCLIMessage)

        let noWiki = try makeHarness()
        defer { noWiki.cleanup() }
        noWiki.model.showsWikiDedupeSheet = false
        try FileManager.default.removeItem(at: noWiki.home.appendingPathComponent("chatsift-knowledge"))
        noWiki.model.startWikiDedupePlan()
        #expect(noWiki.runner.starts.isEmpty)
        guard case let .failed(rootFailure) = noWiki.model.wikiDedupeFlow else {
            Issue.record("缺 Wiki 根应 failed")
            return
        }
        #expect(rootFailure.message == WikiFixCLI.missingWikiRootMessage)
    }

    @Test func timeoutCancelAndDismissResetFlow() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.wikiFlowTimeout = 0.05
        model.startWikiFixPlan()
        for _ in 0..<200 {
            if case .failed = model.wikiFixFlow { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        guard case let .failed(failure) = model.wikiFixFlow else {
            Issue.record("超时应 failed")
            return
        }
        #expect(failure.kind == .timeout)
        #expect(failure.message == WikiFixCLI.timeoutMessage)
        #expect(harness.runner.terminateCount > 0)

        model.dismissWikiFixSheet()
        #expect(!model.showsWikiFixSheet)
        #expect(model.wikiFixFlow == .idle)

        model.wikiFlowTimeout = 2
        model.startWikiDedupePlan()
        #expect(model.wikiDedupeFlow == .planning)
        model.cancelWikiDedupeFlow()
        #expect(model.wikiDedupeFlow == .idle)
        // 取消后的旧回调不改变状态。
        harness.runner.starts.last?.onExit(0)
        #expect(model.wikiDedupeFlow == .idle)
    }

    @Test func progressUpdatesAndIdleTimeoutResetsOnOutput() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.wikiFlowTimeout = 0.4
        model.startWikiFixPlan()
        let start = try #require(harness.runner.starts.first)

        start.onStderr("[修复 1/2] concepts/")
        #expect(model.wikiFlowProgress.isEmpty)
        start.onStderr("a.md\n")
        #expect(model.wikiFlowProgress == "[修复 1/2] concepts/a.md")

        // 按原固定 0.4 秒总超时早该失败；进度输出会重置空闲计时。
        try? await Task.sleep(nanoseconds: 250_000_000)
        start.onStderr("[模型输出 1/2] concepts/a.md · 已收 12 字\n")
        #expect(model.wikiFlowProgress == "[模型输出 1/2] concepts/a.md · 已收 12 字")
        try? await Task.sleep(nanoseconds: 250_000_000)
        #expect(model.wikiFixFlow == .planning)

        start.onStdout(fixPlanJSON)
        start.onExit(0)
        guard case .ready = model.wikiFixFlow else {
            Issue.record("应进入 ready")
            return
        }
        #expect(model.wikiFlowProgress.isEmpty)
    }
}
