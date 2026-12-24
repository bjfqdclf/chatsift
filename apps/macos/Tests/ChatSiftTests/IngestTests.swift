import Foundation
import Testing
@testable import ChatSift

private final class FakeIngestRunner: IngestProcessRunning {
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

@Suite("原文摄入")
@MainActor
struct IngestTests {
    private struct LaunchResult {
        var code: Int32
        var output: String?
        var hold: Bool = false
    }

    private final class LauncherBox {
        var calls: [[String]] = []
        var handler: (([String]) -> LaunchResult)?
        var pendingExit: ((Int32) -> Void)?
        var pendingOutput: ((String) -> Void)?
    }

    private struct Harness {
        var model: AppModel
        var preview: FakeIngestRunner
        var sender: RecordingNotificationSender
        var box: LauncherBox
        var defaults: UserDefaults
        var suite: String
        var home: URL

        func cleanup() {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: home)
        }
    }

    private func makeHarness(binary: String? = "/usr/bin/true") throws -> Harness {
        let suite = "ChatSiftIngestTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        if let binary {
            defaults.set(binary, forKey: "siftBinaryPath")
        }
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftIngestHome-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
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
        if binary == nil {
            model.binaryResolver = { _ in nil }
            model.reload(scanVault: false)
        }
        let fake = FakeIngestRunner()
        model.ingestRunner = fake
        model.ingestPreviewTimeout = 2
        let box = LauncherBox()
        model.runProcessLauncher = { _, arguments, _, onOutput, onExit in
            box.calls.append(arguments)
            let result = box.handler?(arguments) ?? LaunchResult(code: 0, output: nil)
            if let output = result.output { onOutput(output) }
            if result.hold {
                box.pendingExit = onExit
                box.pendingOutput = onOutput
            } else {
                DispatchQueue.main.async { onExit(result.code) }
            }
        }
        return Harness(
            model: model,
            preview: fake,
            sender: sender,
            box: box,
            defaults: defaults,
            suite: suite,
            home: home
        )
    }

    private func waitUntil(_ condition: @escaping () -> Bool, attempts: Int = 400) async throws {
        for _ in 0..<attempts {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        Issue.record("等待条件超时")
    }

    private func previewJSON(
        root: String = "/tmp/kb/wiki",
        dryRun: Bool = true,
        items: String
    ) -> String {
        """
        {"root":"\(root)","dry_run":\(dryRun ? "true" : "false"),"pages":[],"items":[\(items)]}
        """
    }

    private func loadPreview(
        _ harness: Harness,
        items: String
    ) throws {
        harness.model.refreshIngestPreview()
        let start = try #require(harness.preview.starts.last)
        start.onStdout(previewJSON(items: items))
        start.onExit(0)
        #expect(harness.model.ingestPreviewState == .loaded)
    }

    private func itemJSON(
        source: String,
        title: String,
        status: String,
        pages: [String] = [],
        log: String = "",
        error: String = ""
    ) -> String {
        let pagesJSON = pages.map { "\"\($0)\"" }.joined(separator: ",")
        return """
        {"source":"\(source)","title":"\(title)","status":"\(status)","pages":[\(pagesJSON)],"log":"\(log)","error":"\(error)"}
        """
    }

    // MARK: - 纯逻辑

    @Test func decodeResponseDefaultsToleranceAndStatusLabels() throws {
        let json = """
        {
          "root": "/tmp/kb/wiki",
          "dry_run": true,
          "extra": {"ignored": [1, 2]},
          "items": [
            {"source": "raw/articles/a.md", "title": "A", "status": "new", "pages": ["/tmp/kb/wiki/concepts/a.md"], "log": "新增", "error": "", "unknown": 1},
            {"source": "raw/articles/b.md", "status": "changed"},
            {"source": "raw/articles/c.md", "title": "", "status": "unchanged"},
            {"source": "raw/articles/d.md", "status": "weird-value"}
          ]
        }
        """
        let response = try #require(IngestCLI.parseResponse(Data(json.utf8)))
        #expect(response.root == "/tmp/kb/wiki")
        #expect(response.dryRun == true)
        #expect(response.pages == [])
        #expect(response.items.count == 4)
        #expect(response.items[0].status == .new)
        #expect(response.items[0].status.label == "新增")
        #expect(response.items[0].pages == ["/tmp/kb/wiki/concepts/a.md"])
        #expect(response.items[1].status == .changed)
        #expect(response.items[1].status.label == "有更新")
        #expect(response.items[1].title == "raw/articles/b.md")
        #expect(response.items[1].pages == [])
        #expect(response.items[1].log == "")
        #expect(response.items[1].error == "")
        #expect(response.items[2].title == "raw/articles/c.md")
        #expect(response.items[2].status == .unchanged)
        #expect(response.items[2].status.label == "未变化")
        #expect(response.items[3].status == .unknown("weird-value"))
        #expect(response.items[3].status.label == "weird-value")
        #expect(response.newCount == 1)
        #expect(response.changedCount == 1)
        #expect(response.unchangedCount == 1)
        #expect(response.pendingCount == 2)

        let minimal = try #require(IngestCLI.parseResponse(Data("{}".utf8)))
        #expect(minimal.dryRun == false)
        #expect(minimal.pages == [])
        #expect(minimal.items.isEmpty)
        #expect(IngestCLI.parseResponse(Data("not json".utf8)) == nil)
    }

    @Test func argumentsMatchCLIContract() {
        #expect(IngestCLI.previewArguments == ["ingest", "--dry-run", "--json"])
        #expect(IngestCLI.runArguments == ["ingest", "--json"])
        #expect(IngestCLI.resultLimit == 50)
        #expect(IngestCLI.maxErrorLength == 160)
    }

    @Test func errorMessageIsSingleLineBoundedAndPreservesIngestError() {
        let long = String(repeating: "错", count: 300)
        let clipped = IngestCLI.errorMessage(stderr: "\n  Error: \(long)  \nsecond line\n", exitCode: 2)
        #expect(clipped.contains("…"))
        #expect(!clipped.contains("second line"))
        #expect(!clipped.contains("\n"))
        #expect(clipped.count <= 160)

        let initMessage = "sift ingest 只支持标准知识库布局；先运行 sift init --home <目录>"
        let stderr = "报错原文已写入 /tmp/kb/outputs/logs/2026-12-24.log\n\(initMessage)\n"
        let preserved = IngestCLI.errorMessage(stderr: stderr, stdout: "", exitCode: 1)
        #expect(preserved == initMessage)

        let fallback = IngestCLI.errorMessage(stderr: "", stdout: "", exitCode: 7)
        #expect(fallback.contains("7"))

        let traceback = """
        Traceback (most recent call last):
          File "/tmp/a.py", line 1, in <module>
            raise IngestError("boom")
        ValueError: something went wrong
        """
        let tbMessage = IngestCLI.errorMessage(stderr: traceback, stdout: "", exitCode: 1)
        #expect(tbMessage.contains("ValueError: something went wrong"))
        #expect(!tbMessage.contains("\n"))
        #expect(tbMessage.count <= 160)

        #expect(IngestCLI.clipSingleLine("第一行\n第二行") == "第一行")
        #expect(IngestCLI.clipSingleLine(String(repeating: "长", count: 300)).count == 160)
    }

    @Test func detectsUnsupportedCLIAndEmptyResult() {
        #expect(IngestCLI.isUnsupportedCLI(
            exitCode: 2,
            stderr: "usage: sift [-h] ...\nsift: error: argument command: invalid choice: 'ingest'"
        ))
        #expect(IngestCLI.isUnsupportedCLI(exitCode: 2, stderr: "usage: sift ingest ..."))
        #expect(!IngestCLI.isUnsupportedCLI(exitCode: 1, stderr: "invalid choice"))
        #expect(!IngestCLI.isUnsupportedCLI(exitCode: 0, stderr: "invalid choice"))

        let emptyStderr = "报错原文已写入 /tmp/x.log\n/tmp/kb/raw 下没有可摄入的 Markdown（articles / clippings / notes / personal）\n"
        #expect(IngestCLI.isEmptyResult(stderr: emptyStderr))
        #expect(!IngestCLI.isEmptyResult(stderr: "其他错误"))
    }

    @Test func extractsOutermostJSONFromMixedOutput() throws {
        let json = """
        {"root":"/tmp/kb/wiki","dry_run":false,"pages":[],"items":[{"source":"raw/a.md","title":"含 } 与 { 的标题","status":"new","pages":[],"log":"说 \\\"引号\\\"","error":""}]}
        """
        let mixed = "报错原文已写入 /tmp/kb/outputs/logs/x.log\nwarn: starting\n\(json)\ntrailing { not json }\n"
        let extracted = try #require(IngestCLI.extractJSONObject(from: mixed))
        #expect(extracted.hasPrefix("{\"root\""))
        let response = try #require(IngestCLI.parseResponse(extracted))
        #expect(response.items.first?.title == "含 } 与 { 的标题")
        #expect(response.items.first?.log == "说 \"引号\"")

        #expect(IngestCLI.extractJSONObject(from: "no json here") == nil)
        #expect(IngestCLI.extractJSONObject(from: "{ broken") == nil)
    }

    @Test func summaryLinesCoverWrittenSkippedEmptyAndFailed() {
        let response = IngestResponse(
            root: "/tmp/kb/wiki",
            dryRun: false,
            pages: ["/tmp/kb/wiki/concepts/a.md"],
            items: [
                IngestItem(source: "raw/articles/a.md", title: "A", status: .new, pages: ["/tmp/kb/wiki/concepts/a.md"]),
                IngestItem(source: "raw/articles/b.md", title: "B", status: .unchanged),
                IngestItem(source: "raw/articles/c.md", title: "C", status: .new, log: "无值得沉淀的内容"),
                IngestItem(source: "raw/articles/d.md", title: "D", status: .new, error: "调用大模型失败：timeout\nstack")
            ]
        )
        let lines = IngestCLI.summaryLines(for: response)
        #expect(lines.count == 4)
        #expect(lines[0] == "摄入 raw/articles/a.md：写入 1 页（concepts/a.md）")
        #expect(lines[1] == "跳过（未变化）：raw/articles/b.md")
        #expect(lines[2] == "raw/articles/c.md：无值得沉淀的内容")
        #expect(lines[3] == "失败：raw/articles/d.md — 调用大模型失败：timeout")
        #expect(lines.allSatisfy { !$0.contains("\n") })
        #expect(response.failureCount == 1)
    }

    @Test func listLimitCapsVisibleRowsAt50AndReportsRemaining() {
        let items = (0..<60).map { index in
            IngestItem(
                source: String(format: "raw/articles/a-%02d.md", index),
                title: "A\(index)",
                status: index == 0 ? .changed : .new
            )
        }
        let response = IngestResponse(root: "/tmp/kb/wiki", dryRun: true, pages: [], items: items)
        #expect(IngestCLI.visibleItems(in: response).count == 50)
        #expect(IngestCLI.visibleItems(in: response).first?.source == "raw/articles/a-00.md")
        #expect(IngestCLI.visibleItems(in: response).last?.source == "raw/articles/a-49.md")
        #expect(IngestCLI.hiddenItemCount(in: response) == 10)
        #expect(response.pendingCount == 60)
        #expect(response.changedCount == 1)

        let under = IngestResponse(items: Array(items.prefix(50)))
        #expect(IngestCLI.visibleItems(in: under).count == 50)
        #expect(IngestCLI.hiddenItemCount(in: under) == 0)
    }

    // MARK: - 预览行为

    @Test func previewUsesReadonlyArgumentsAndEnvironmentWithoutTouchingMainState() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        #expect(!model.includeIngestInPipeline)
        #expect(!model.isRunning)
        let historyBefore = model.history.count
        let logsBefore = model.logs.count

        model.refreshIngestPreview()
        #expect(model.ingestPreviewState == .loading)
        #expect(model.logs.count == logsBefore)
        let start = try #require(harness.preview.starts.first)
        #expect(start.arguments == ["ingest", "--dry-run", "--json"])
        #expect(start.environment["NO_COLOR"] == "1")
        #expect(start.environment["TERM"] == "dumb")
        #expect(start.environment["CHATSIFT_NO_MACOS_NOTIFY_WAKE"] == "1")

        start.onStdout(previewJSON(items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new")))
        start.onExit(0)
        #expect(model.ingestPreviewState == .loaded)
        #expect(model.ingestPreview?.pendingCount == 1)
        #expect(!model.isRunning)
        #expect(model.queueStatus == nil)
        #expect(model.history.count == historyBefore)
        #expect(model.logs.count == logsBefore)
        #expect(harness.sender.messages.isEmpty)
    }

    @Test func previewStillCompletesWhileMainQueueBusyAndDoesNotTakeOverIsRunning() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { _ in LaunchResult(code: 0, output: nil, hold: true) }
        model.run("其他长任务", arguments: ["doctor"])
        #expect(model.isRunning)
        let historyBefore = model.history.count
        let logsBefore = model.logs.count

        model.refreshIngestPreview()
        let start = try #require(harness.preview.starts.first)
        start.onStdout(previewJSON(items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new")))
        start.onExit(0)
        #expect(model.ingestPreviewState == .loaded)
        #expect(model.isRunning)
        #expect(model.runningTask == "其他长任务")
        #expect(model.history.count == historyBefore)
        #expect(model.logs.count == logsBefore)
        #expect(harness.sender.messages.isEmpty)

        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
    }

    @Test func stalePreviewGenerationIsDroppedAndOldProcessTerminated() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.refreshIngestPreview()
        let old = try #require(harness.preview.starts.first)
        let terminationsBefore = harness.preview.terminateCount

        model.refreshIngestPreview()
        let current = try #require(harness.preview.starts.last)
        #expect(harness.preview.starts.count == 2)
        #expect(harness.preview.terminateCount > terminationsBefore)

        old.onStdout(previewJSON(items: itemJSON(source: "raw/articles/old.md", title: "旧", status: "new")))
        old.onExit(0)
        #expect(model.ingestPreviewState == .loading)
        #expect(model.ingestPreview == nil)

        current.onStdout(previewJSON(items: itemJSON(source: "raw/articles/new.md", title: "新", status: "new")))
        current.onExit(0)
        #expect(model.ingestPreviewState == .loaded)
        #expect(model.ingestPreview?.items.first?.source == "raw/articles/new.md")
    }

    @Test func previewTimeoutTerminatesAndCanRetry() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.ingestPreviewTimeout = 0.05
        model.refreshIngestPreview()
        let before = harness.preview.terminateCount
        try await waitUntil {
            if case let .failed(message) = model.ingestPreviewState {
                return message.contains("预览超时")
            }
            return false
        }
        #expect(harness.preview.terminateCount > before)
        #expect(!model.isRunning)

        model.refreshIngestPreview()
        let retry = try #require(harness.preview.starts.last)
        retry.onStdout(previewJSON(items: itemJSON(source: "raw/a.md", title: "A", status: "new")))
        retry.onExit(0)
        #expect(model.ingestPreviewState == .loaded)
    }

    @Test func missingBinaryDoesNotSpawnAndShowsSettingsHint() throws {
        let harness = try makeHarness(binary: nil)
        defer { harness.cleanup() }
        let model = harness.model
        #expect(model.binaryURL == nil)
        model.refreshIngestPreview()
        #expect(harness.preview.starts.isEmpty)
        guard case let .failed(message) = model.ingestPreviewState else {
            Issue.record("应进入 failed 状态")
            return
        }
        #expect(message == IngestCLI.missingCLIMessage)
        #expect(!model.isRunning)
    }

    @Test func previewEmptyStatesFromEmptyItemsAndCLIError() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model

        model.refreshIngestPreview()
        var start = try #require(harness.preview.starts.last)
        start.onStdout("{\"root\":\"/tmp/kb/wiki\",\"dry_run\":true,\"pages\":[],\"items\":[]}")
        start.onExit(0)
        #expect(model.ingestPreviewState == .empty)
        #expect(model.ingestPreview == nil)

        model.refreshIngestPreview()
        start = try #require(harness.preview.starts.last)
        start.onStderr("报错原文已写入 /tmp/kb/outputs/logs/x.log\n/tmp/kb/raw 下没有可摄入的 Markdown（articles / clippings / notes / personal）\n")
        start.onExit(1)
        #expect(model.ingestPreviewState == .empty)
        #expect(model.ingestPreview == nil)
    }

    @Test func previewOldCLIAndClippedError() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model

        model.refreshIngestPreview()
        var start = try #require(harness.preview.starts.last)
        start.onStderr("usage: sift [-h] ...\nsift: error: argument command: invalid choice: 'ingest'\n")
        start.onExit(2)
        #expect(model.ingestPreviewState == .failed(IngestCLI.unsupportedMessage))

        model.refreshIngestPreview()
        start = try #require(harness.preview.starts.last)
        start.onStderr("Error: \(String(repeating: "错", count: 300))\n第二行\n")
        start.onExit(1)
        let message = try #require(model.ingestPreviewState.errorMessage)
        #expect(message.count <= 160)
        #expect(!message.contains("\n"))
        #expect(!message.contains("第二行"))
        #expect(message.contains("…"))

        model.refreshIngestPreview()
        start = try #require(harness.preview.starts.last)
        start.onStderr("报错原文已写入 /tmp/x.log\nsift ingest 只支持标准知识库布局；先运行 sift init --home <目录>\n")
        start.onExit(1)
        #expect(model.ingestPreviewState == .failed("sift ingest 只支持标准知识库布局；先运行 sift init --home <目录>"))
    }

    @Test func cancelPreviewTerminatesProcessAndResetsLoading() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.refreshIngestPreview()
        #expect(model.ingestPreviewState == .loading)
        let before = harness.preview.terminateCount
        model.cancelIngestPreview()
        #expect(harness.preview.terminateCount > before)
        #expect(model.ingestPreviewState == .idle)
    }

    // MARK: - 确认与执行

    @Test func confirmFlowCancelSendsNoCommandAndConfirmEnqueuesExactlyOnce() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        #expect(model.ingestPendingCount == 1)

        model.requestIngestConfirmation()
        #expect(model.ingestConfirmationPending)
        model.cancelIngestConfirmation()
        #expect(!model.ingestConfirmationPending)
        #expect(harness.box.calls.isEmpty)

        let json = previewJSON(dryRun: false, items: itemJSON(
            source: "raw/articles/a.md", title: "A", status: "new",
            pages: ["/tmp/kb/wiki/concepts/a.md"]
        ))
        harness.box.handler = { _ in LaunchResult(code: 0, output: json, hold: true) }
        model.requestIngestConfirmation()
        model.confirmIngest()
        model.confirmIngest()
        #expect(harness.box.calls.count == 1)
        #expect(harness.box.calls[0] == ["ingest", "--json"])
        #expect(model.isRunning)
        #expect(model.runningTask == "摄入原文")
        #expect(model.section == .activity)
        #expect(model.logs.contains { $0.text.contains("排入 1 个步骤：摄入原文") })

        harness.box.pendingExit?(0)
        try await waitUntil { !model.isRunning }
        #expect(harness.box.calls.count == 1)
        #expect(model.ingestResult?.items.count == 1)
        #expect(harness.sender.messages.count == 1)
        #expect(harness.sender.messages[0].title == "摄入原文成功")
    }

    @Test func displayAllUnchangedDisablesPrimaryAction() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "unchanged"))
        #expect(model.ingestPendingCount == 0)
        #expect(!model.canRunIngest)
        model.requestIngestConfirmation()
        #expect(!model.ingestConfirmationPending)
        #expect(harness.box.calls.isEmpty)
    }

    @Test func mixedJSONOutputLogsSummariesWithoutRawJSONAndShowsResult() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        let previewStartsBefore = harness.preview.starts.count
        let json = previewJSON(dryRun: false, items: [
            itemJSON(source: "raw/articles/a.md", title: "A", status: "new", pages: ["/tmp/kb/wiki/concepts/a.md"]),
            itemJSON(source: "raw/articles/b.md", title: "B", status: "unchanged"),
            itemJSON(source: "raw/articles/c.md", title: "C", status: "new", log: "无值得沉淀的内容"),
            itemJSON(source: "raw/articles/d.md", title: "D", status: "new", error: "调用大模型失败：timeout")
        ].joined(separator: ","))
        harness.box.handler = { _ in
            LaunchResult(code: 1, output: json + "\n报错原文已写入 /tmp/kb/outputs/logs/x.log\n")
        }
        model.requestIngestConfirmation()
        model.confirmIngest()
        try await waitUntil { !model.isRunning && model.ingestResult != nil }

        let result = try #require(model.ingestResult)
        #expect(result.items.count == 4)
        #expect(result.failureCount == 1)
        let texts = model.logs.map(\.text)
        #expect(texts.contains("摄入 raw/articles/a.md：写入 1 页（concepts/a.md）"))
        #expect(texts.contains("跳过（未变化）：raw/articles/b.md"))
        #expect(texts.contains("raw/articles/c.md：无值得沉淀的内容"))
        #expect(texts.contains("失败：raw/articles/d.md — 调用大模型失败：timeout"))
        #expect(texts.contains("1 篇失败"))
        #expect(!texts.contains { $0.contains("\"dry_run\"") || $0.contains("\"items\"") })
        #expect(!texts.contains { $0.contains("\"root\":") })
        #expect(harness.preview.starts.count == previewStartsBefore + 1)
        #expect(model.ingestPreviewState == .loading)
    }

    @Test func invalidJSONFallsBackToSingleLineError() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        harness.box.handler = { _ in
            LaunchResult(code: 1, output: "not-json\nsecond line\n")
        }
        model.requestIngestConfirmation()
        model.confirmIngest()
        try await waitUntil { !model.isRunning }
        #expect(model.ingestResult == nil)
        let texts = model.logs.map(\.text)
        #expect(texts.contains { $0.hasPrefix("摄入失败：not-json") })
        #expect(!texts.contains { $0.contains("second line") })
        #expect(texts.allSatisfy { $0.count <= 160 || !$0.hasPrefix("摄入失败") })
    }

    @Test func ingestErrorWithoutJSONShowsReadableStderrLine() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        harness.box.handler = { _ in
            LaunchResult(
                code: 1,
                output: "报错原文已写入 /tmp/x.log\nsift ingest 只支持标准知识库布局；先运行 sift init --home <目录>\n"
            )
        }
        model.requestIngestConfirmation()
        model.confirmIngest()
        try await waitUntil { !model.isRunning }
        #expect(model.ingestResult == nil)
        #expect(model.logs.contains { $0.text == "sift ingest 只支持标准知识库布局；先运行 sift init --home <目录>" })
    }

    @Test func busyExitFiveDoesNotRetryOrLogFailure() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        harness.box.handler = { _ in
            LaunchResult(code: PipelineExit.operationBusy, output: "已有任务正在运行，请稍后再试\n")
        }
        model.requestIngestConfirmation()
        model.confirmIngest()
        try await waitUntil { !model.isRunning }
        try await Task.sleep(nanoseconds: 60_000_000)
        #expect(harness.box.calls.count == 1)
        #expect(model.ingestResult == nil)
        #expect(model.logs.contains { $0.text.contains("已有任务正在运行，请稍后再试") })
        #expect(!model.logs.contains { $0.text.hasPrefix("摄入失败") || $0.text.contains("完整报错") })
        #expect(harness.sender.messages.isEmpty)
    }

    @Test func cancelDuringIngestAbortsWithoutResultAndRefreshesPreview() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        let previewStartsBefore = harness.preview.starts.count
        harness.box.handler = { _ in LaunchResult(code: 0, output: nil, hold: true) }
        model.requestIngestConfirmation()
        model.confirmIngest()
        #expect(model.isRunning)
        let exit = try #require(harness.box.pendingExit)
        model.cancel()
        exit(130)
        try await waitUntil { !model.isRunning }
        #expect(model.ingestResult == nil)
        #expect(harness.sender.messages.isEmpty)
        #expect(!model.logs.contains { $0.text.hasPrefix("摄入失败") })
        #expect(harness.preview.starts.count == previewStartsBefore + 1)
    }

    // MARK: - 开关与运行全部

    @Test func includeIngestFlagDefaultsFalsePersistsAndPlannedTextFollowsIt() throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        #expect(!model.includeIngestInPipeline)
        #expect((harness.defaults.object(forKey: "includeIngestInPipeline") as? Bool ?? false) == false)

        let date = Date(timeIntervalSince1970: 1_766_000_000)
        let offText = model.plannedText(for: date)
        #expect(!offText.contains("ingest"))
        #expect(offText.contains("sift summarize"))
        #expect(offText.contains("sift digest"))
        #expect(offText.contains("sift compile"))

        model.includeIngestInPipeline = true
        #expect(harness.defaults.object(forKey: "includeIngestInPipeline") as? Bool == true)
        let onText = model.plannedText(for: date)
        #expect(onText.split(separator: "\n").last == "sift ingest --json")
        #expect(model.plannedText(for: date).hasSuffix("sift ingest --json"))

        let reloaded = AppModel(defaults: harness.defaults)
        #expect(reloaded.includeIngestInPipeline)
    }

    @Test func pipelineStepsStayThreeAndFlagOnlyAppendsIngestToRunAll() async throws {
        #expect(PipelineStep.allCases == [.summarize, .digest, .compile])
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        harness.box.handler = { _ in LaunchResult(code: 0, output: "{\"root\":\"\",\"dry_run\":false,\"pages\":[],\"items\":[]}") }

        model.includeIngestInPipeline = false
        model.runPipeline(PipelineStep.allCases)
        try await waitUntil { !model.isRunning && harness.box.calls.count == 3 }
        #expect(harness.box.calls.map { $0.first } == ["summarize", "digest", "compile"])
        #expect(harness.sender.messages.count == 1)
        #expect(harness.sender.messages[0].title == "运行全部成功")

        harness.box.calls.removeAll()
        harness.sender.messages.removeAll()
        model.includeIngestInPipeline = true
        model.runPipeline([.summarize])
        try await waitUntil { !model.isRunning && harness.box.calls.count == 1 }
        #expect(harness.box.calls.map { $0.first } == ["summarize"])
        #expect(harness.box.calls[0].first == "summarize")
        #expect(!harness.box.calls[0].contains("--json"))

        harness.box.calls.removeAll()
        model.runPipeline(PipelineStep.allCases)
        try await waitUntil { !model.isRunning && harness.box.calls.count == 4 }
        #expect(harness.box.calls.map { $0.first } == ["summarize", "digest", "compile", "ingest"])
        #expect(harness.box.calls[3] == ["ingest", "--json"])
        let notices = model.logs.map(\.text)
        #expect(notices.contains { $0.contains("排入 4 个步骤") })
    }

    @Test func allEmptyUpstreamStillSkipsIngestWhenFlagOn() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        model.includeIngestInPipeline = true
        harness.box.handler = { arguments in
            if arguments.first == "summarize" {
                return LaunchResult(code: PipelineExit.emptySource, output: nil)
            }
            return LaunchResult(code: 0, output: nil)
        }
        model.runPipeline(PipelineStep.allCases)
        try await waitUntil { !model.isRunning }
        try await Task.sleep(nanoseconds: 60_000_000)
        #expect(harness.box.calls.map { $0.first } == ["summarize"])
        #expect(harness.sender.messages.count == 1)
        #expect(harness.sender.messages[0].title == "运行全部已跳过")
    }

    // MARK: - 结果打开与路径校验

    @Test func resultOpenerRevealerValidateWikiPrefixAndMissingFile() async throws {
        let harness = try makeHarness()
        defer { harness.cleanup() }
        let model = harness.model
        let kb = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftIngestKB-\(UUID().uuidString)", isDirectory: true)
        let wiki = kb.appendingPathComponent("wiki", isDirectory: true)
        let page = wiki.appendingPathComponent("concepts/a.md")
        let rawFile = kb.appendingPathComponent("raw/a.md")
        try FileManager.default.createDirectory(at: page.deletingLastPathComponent(), withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: rawFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("# A\n".utf8).write(to: page)
        try Data("# raw\n".utf8).write(to: rawFile)
        defer { try? FileManager.default.removeItem(at: kb) }

        let json = previewJSON(
            root: wiki.path,
            dryRun: false,
            items: itemJSON(
                source: "raw/articles/a.md",
                title: "A",
                status: "new",
                pages: [page.path, rawFile.path, wiki.appendingPathComponent("../raw/a.md").path]
            )
        ).replacingOccurrences(of: "\"pages\":[]", with: "\"pages\":[\"\(page.path)\"]")
        harness.box.handler = { _ in LaunchResult(code: 0, output: json) }
        try loadPreview(harness, items: itemJSON(source: "raw/articles/a.md", title: "A", status: "new"))
        model.requestIngestConfirmation()
        model.confirmIngest()
        try await waitUntil { !model.isRunning && model.ingestResult != nil }

        var opened: [URL] = []
        var revealed: [URL] = []
        model.ingestOpener = { opened.append($0) }
        model.ingestRevealer = { revealed.append($0) }
        let stateBefore = model.ingestPreviewState
        let resultBefore = model.ingestResult
        #expect(model.ingestOpenNotice == nil)

        model.openIngestPage(page.path)
        model.revealIngestPage(page.path)
        #expect(opened == [page.standardizedFileURL])
        #expect(revealed == [page.standardizedFileURL])
        #expect(model.ingestOpenNotice == nil)

        model.openIngestPage(rawFile.path)
        #expect(model.ingestOpenNotice == IngestCLI.rejectedPathHint)
        model.revealIngestPage(rawFile.path)
        model.openIngestPage(wiki.appendingPathComponent("../raw/a.md").path)
        model.openIngestPage("/etc/passwd")
        #expect(opened.count == 1)
        #expect(revealed.count == 1)

        let link = page.deletingLastPathComponent().appendingPathComponent("link.md")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: rawFile)
        #expect(!IngestCLI.isPath(link.path, insideWikiRoot: wiki.path))
        model.openIngestPage(link.path)
        #expect(opened.count == 1)
        #expect(model.ingestOpenNotice == IngestCLI.rejectedPathHint)

        model.openIngestPage(page.path)
        #expect(opened.count == 2)
        #expect(model.ingestOpenNotice == nil)
        #expect(model.ingestPreviewState == stateBefore)
        #expect(model.ingestResult == resultBefore)

        #expect(IngestCLI.isPath(page.path, insideWikiRoot: wiki.path))
        #expect(!IngestCLI.isPath(rawFile.path, insideWikiRoot: wiki.path))
        #expect(!IngestCLI.isPath(wiki.path, insideWikiRoot: wiki.path))

        try FileManager.default.removeItem(at: page)
        model.openIngestPage(page.path)
        model.revealIngestPage(page.path)
        #expect(opened.count == 2)
        #expect(revealed.count == 1)
        #expect(model.ingestOpenNotice == IngestCLI.rejectedPathHint)
    }
}
