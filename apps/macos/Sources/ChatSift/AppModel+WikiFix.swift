import Foundation

@MainActor
extension AppModel {
    private var wikiFixKnowledgeRoot: URL? {
        VaultScanner.knowledgeRoot(env: envForChild) ?? knowledgeRoot
    }

    private var wikiFixWikiRoot: URL? {
        guard let knowledge = wikiFixKnowledgeRoot else { return nil }
        return VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: envForChild)
    }

    /// 任一 Wiki 两阶段操作正在生成计划 / 应用时返回 true。
    var wikiFlowBusy: Bool {
        wikiFixFlow.isBusy || wikiDedupeFlow.isBusy
    }

    private var wikiFlowAnyBusy: Bool { wikiFlowBusy }

    private enum WikiFlowMode {
        case fixPlan
        case fixApply
        case dedupePlan
        case dedupeApply

        var isApply: Bool {
            self == .fixApply || self == .dedupeApply
        }
    }

    private struct WikiFlowContext {
        let mode: WikiFlowMode
        let generation: Int
    }

    // MARK: - 入口

    /// 打开「AI 修复」计划：显示 Sheet，立即以只读方式生成计划。
    func startWikiFixPlan(pages: [String] = []) {
        showsWikiFixSheet = true
        if wikiFixFlow.isBusy { return }
        wikiFixPendingPages = pages
        wikiFixFlow = .idle
        beginWikiFixPlan(pages: pages)
    }

    /// 重新生成修复计划；不传页面时沿用首次指定的页面范围。
    func regenerateWikiFixPlan(pages: [String] = []) {
        let target = pages.isEmpty ? wikiFixPendingPages : pages
        wikiFixPendingPages = target
        beginWikiFixPlan(pages: target)
    }

    /// 打开「AI 合并重复」计划：可指定一对页面，缺省自动查找近义重复候选。
    func startWikiDedupePlan(left: String? = nil, right: String? = nil) {
        showsWikiDedupeSheet = true
        if wikiDedupeFlow.isBusy { return }
        wikiDedupePendingPair = WikiDedupePair(left: left, right: right)
        wikiDedupeFlow = .idle
        beginWikiDedupePlan(left: left, right: right)
    }

    /// 重新生成合并计划；不指定新配对时沿用首次指定的页面配对。
    func regenerateWikiDedupePlan(left: String? = nil, right: String? = nil) {
        if left != nil || right != nil {
            wikiDedupePendingPair = WikiDedupePair(left: left, right: right)
        }
        let pair = wikiDedupePendingPair
        beginWikiDedupePlan(left: pair.left, right: pair.right)
    }

    private func beginWikiFixPlan(pages: [String]) {
        guard !wikiFlowAnyBusy else { return }
        guard let binary = binaryURL else {
            wikiFixFlow = .failed(WikiFlowFailure(message: WikiFixCLI.missingCLIMessage))
            return
        }
        guard validateWikiRootForFlow() else {
            wikiFixFlow = .failed(WikiFlowFailure(message: WikiFixCLI.missingWikiRootMessage))
            return
        }
        startWikiFlow(
            mode: .fixPlan,
            binary: binary,
            arguments: WikiFixCLI.fixPlanArguments(pages: pages)
        )
    }

    private func beginWikiDedupePlan(left: String?, right: String?) {
        guard !wikiFlowAnyBusy else { return }
        guard let binary = binaryURL else {
            wikiDedupeFlow = .failed(WikiFlowFailure(message: WikiFixCLI.missingCLIMessage))
            return
        }
        guard validateWikiRootForFlow() else {
            wikiDedupeFlow = .failed(WikiFlowFailure(message: WikiFixCLI.missingWikiRootMessage))
            return
        }
        startWikiFlow(
            mode: .dedupePlan,
            binary: binary,
            arguments: WikiFixCLI.dedupePlanArguments(left: left, right: right)
        )
    }

    private func validateWikiRootForFlow() -> Bool {
        guard let root = wikiFixWikiRoot else { return false }
        var isDirectory: ObjCBool = false
        return FileManager.default.fileExists(atPath: root.path, isDirectory: &isDirectory)
            && isDirectory.boolValue
    }

    /// 应用修复计划：调用方持有预览中的 plan；写入由 CLI 校验 SHA-256、备份并刷新索引。
    func applyWikiFixPlan(_ plan: WikiFixPlan) {
        guard !wikiFlowAnyBusy else { return }
        guard let binary = binaryURL else {
            wikiFixFlow = .failed(WikiFlowFailure(message: WikiFixCLI.missingCLIMessage))
            return
        }
        wikiFixFlow = .applying(plan)
        startWikiFlow(
            mode: .fixApply,
            binary: binary,
            arguments: WikiFixCLI.fixApplyArguments(planID: plan.id)
        )
    }

    func applyWikiDedupePlan(_ plan: WikiFixPlan) {
        guard !wikiFlowAnyBusy else { return }
        guard let binary = binaryURL else {
            wikiDedupeFlow = .failed(WikiFlowFailure(message: WikiFixCLI.missingCLIMessage))
            return
        }
        wikiDedupeFlow = .applying(plan)
        startWikiFlow(
            mode: .dedupeApply,
            binary: binary,
            arguments: WikiFixCLI.dedupeApplyArguments(planID: plan.id)
        )
    }

    /// 取消在途的计划 / 应用请求并清空状态。
    func cancelWikiFixFlow() {
        if wikiFixFlow.isBusy { cancelWikiFlow() }
        wikiFixFlow = .idle
    }

    func cancelWikiDedupeFlow() {
        if wikiDedupeFlow.isBusy { cancelWikiFlow() }
        wikiDedupeFlow = .idle
    }

    func dismissWikiFixSheet() {
        if wikiFixFlow.isBusy { cancelWikiFlow() }
        wikiFixFlow = .idle
        showsWikiFixSheet = false
    }

    func dismissWikiDedupeSheet() {
        if wikiDedupeFlow.isBusy { cancelWikiFlow() }
        wikiDedupeFlow = .idle
        showsWikiDedupeSheet = false
    }

    // MARK: - 子进程生命周期

    private func cancelWikiFlow() {
        wikiFlowTimeoutTask?.cancel()
        wikiFlowTimeoutTask = nil
        wikiFlowGeneration += 1
        wikiFixRunner.terminateAll()
        wikiFlowStdout = ""
        wikiFlowStderr = ""
        wikiFlowStderrPending = ""
        wikiFlowStdoutBytes = 0
        wikiFlowProgress = ""
    }

    private func setFlow(_ phase: WikiFlowPhase, for mode: WikiFlowMode) {
        switch mode {
        case .fixPlan, .fixApply: wikiFixFlow = phase
        case .dedupePlan, .dedupeApply: wikiDedupeFlow = phase
        }
    }

    private func startWikiFlow(mode: WikiFlowMode, binary: URL, arguments: [String]) {
        wikiFlowTimeoutTask?.cancel()
        wikiFlowTimeoutTask = nil
        wikiFlowGeneration += 1
        let generation = wikiFlowGeneration
        wikiFixRunner.terminateAll()
        wikiFlowStdout = ""
        wikiFlowStderr = ""
        wikiFlowStderrPending = ""
        wikiFlowStdoutBytes = 0
        wikiFlowProgress = ""
        let context = WikiFlowContext(mode: mode, generation: generation)
        setFlow(.planning, for: mode)
        var environment = envForChild
        if !mode.isApply {
            // 用环境变量开启进度（旧 CLI 会忽略未知环境变量，不会因新参数直接失败）。
            environment["SIFT_WIKI_PROGRESS"] = "1"
        }
        do {
            try wikiFixRunner.start(
                binary: binary,
                arguments: arguments,
                environment: environment,
                onStdout: { [weak self] chunk in
                    self?.appendWikiFlowStdout(chunk, context: context)
                },
                onStderr: { [weak self] chunk in
                    self?.appendWikiFlowStderr(chunk, context: context)
                },
                onExit: { [weak self] code in
                    self?.finishWikiFlow(context: context, exitCode: code)
                }
            )
        } catch {
            setFlow(
                .failed(WikiFlowFailure(message: WikiFixCLI.clip(String(localized: "无法启动 sift：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)))),
                for: mode
            )
            return
        }
        armWikiFlowTimeout(context: context)
    }

    /// 计划阶段按空闲超时计时：只要子进程持续输出（逐页 / 流式进度）就重置；
    /// 应用阶段只做本地校验与写盘，保持短的固定总超时。
    private func armWikiFlowTimeout(context: WikiFlowContext) {
        wikiFlowTimeoutTask?.cancel()
        let isApply = context.mode.isApply
        let timeout = max(0.01, isApply ? min(wikiFlowTimeout, 60) : wikiFlowTimeout)
        wikiFlowTimeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.timeoutWikiFlow(context: context)
        }
    }

    private func resetWikiFlowIdleTimeoutIfNeeded(context: WikiFlowContext) {
        guard !context.mode.isApply else { return }
        guard wikiFlowGeneration == context.generation else { return }
        armWikiFlowTimeout(context: context)
    }

    private func appendWikiFlowStderr(_ chunk: String, context: WikiFlowContext) {
        guard wikiFlowGeneration == context.generation else { return }
        guard wikiFixFlow.isBusy || wikiDedupeFlow.isBusy else { return }
        wikiFlowStderr += chunk
        if wikiFlowStderr.count > 8_192 {
            wikiFlowStderr = String(wikiFlowStderr.suffix(8_192))
        }
        wikiFlowStderrPending += chunk
        while let newline = wikiFlowStderrPending.firstIndex(of: "\n") {
            let line = String(wikiFlowStderrPending[..<newline])
            wikiFlowStderrPending = String(wikiFlowStderrPending[wikiFlowStderrPending.index(after: newline)...])
            if let progress = WikiFixCLI.progressText(from: line) {
                wikiFlowProgress = progress
            }
        }
        if wikiFlowStderrPending.count > 4_096 {
            wikiFlowStderrPending = String(wikiFlowStderrPending.suffix(4_096))
        }
        resetWikiFlowIdleTimeoutIfNeeded(context: context)
    }

    private func appendWikiFlowStdout(_ chunk: String, context: WikiFlowContext) {
        guard wikiFlowGeneration == context.generation else { return }
        guard wikiFixFlow.isBusy || wikiDedupeFlow.isBusy else { return }
        wikiFlowStdout += chunk
        wikiFlowStdoutBytes += chunk.utf8.count
        if wikiFlowStdoutBytes > WikiFixCLI.maxOutputBytes {
            wikiFlowGeneration += 1
            wikiFlowTimeoutTask?.cancel()
            wikiFlowTimeoutTask = nil
            wikiFixRunner.terminateAll()
            wikiFlowStdout = ""
            wikiFlowStderr = ""
            wikiFlowStderrPending = ""
            wikiFlowStdoutBytes = 0
            wikiFlowProgress = ""
            setFlow(.failed(WikiFlowFailure(message: WikiFixCLI.oversizedMessage)), for: context.mode)
            return
        }
        resetWikiFlowIdleTimeoutIfNeeded(context: context)
    }

    private func timeoutWikiFlow(context: WikiFlowContext) {
        guard wikiFlowGeneration == context.generation else { return }
        let wasApply = context.mode.isApply
        guard wikiFixFlow.isBusy || wikiDedupeFlow.isBusy else { return }
        wikiFlowGeneration += 1
        wikiFlowTimeoutTask = nil
        wikiFixRunner.terminateAll()
        wikiFlowStdout = ""
        wikiFlowStderr = ""
        wikiFlowStderrPending = ""
        wikiFlowStdoutBytes = 0
        wikiFlowProgress = ""
        setFlow(
            .failed(WikiFlowFailure(
                message: wasApply ? WikiFixCLI.applyTimeoutMessage : WikiFixCLI.timeoutMessage,
                kind: .timeout
            )),
            for: context.mode
        )
    }

    private func finishWikiFlow(context: WikiFlowContext, exitCode: Int32) {
        guard wikiFlowGeneration == context.generation else { return }
        wikiFlowTimeoutTask?.cancel()
        wikiFlowTimeoutTask = nil
        let out = wikiFlowStdout
        let err = wikiFlowStderr
        wikiFlowStdout = ""
        wikiFlowStderr = ""
        wikiFlowStderrPending = ""
        wikiFlowStdoutBytes = 0
        wikiFlowProgress = ""
        let expectedOperation: WikiFixOperation = (context.mode == .fixPlan || context.mode == .fixApply) ? .fix : .dedupe
        let isApply = context.mode == .fixApply || context.mode == .dedupeApply
        if exitCode == 0 {
            if isApply {
                guard let result = WikiFixCLI.parseApplyResult(out) else {
                    setFlow(.failed(WikiFlowFailure(message: WikiFixCLI.applyParseFailureMessage)), for: context.mode)
                    return
                }
                setFlow(.applied(result), for: context.mode)
                reload()
                if wikiLintState.isLoaded { checkWiki() }
            } else {
                guard let plan = WikiFixCLI.parsePlan(out, expectedOperation: expectedOperation) else {
                    setFlow(.failed(WikiFlowFailure(message: WikiFixCLI.planParseFailureMessage)), for: context.mode)
                    return
                }
                setFlow(.ready(plan), for: context.mode)
            }
            return
        }
        let failure = WikiFixCLI.failure(stderr: err, stdout: out, exitCode: exitCode)
        setFlow(.failed(failure), for: context.mode)
    }
}
