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
        wikiFixFlow = .idle
        beginWikiFixPlan(pages: pages)
    }

    /// 重新生成修复计划。
    func regenerateWikiFixPlan(pages: [String] = []) {
        beginWikiFixPlan(pages: pages)
    }

    /// 打开「AI 合并重复」计划：可指定一对页面，缺省自动查找近义重复候选。
    func startWikiDedupePlan(left: String? = nil, right: String? = nil) {
        showsWikiDedupeSheet = true
        if wikiDedupeFlow.isBusy { return }
        wikiDedupeFlow = .idle
        beginWikiDedupePlan(left: left, right: right)
    }

    func regenerateWikiDedupePlan(left: String? = nil, right: String? = nil) {
        beginWikiDedupePlan(left: left, right: right)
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
        wikiFlowStdoutBytes = 0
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
        wikiFlowStdoutBytes = 0
        let context = WikiFlowContext(mode: mode, generation: generation)
        setFlow(.planning, for: mode)
        do {
            try wikiFixRunner.start(
                binary: binary,
                arguments: arguments,
                environment: envForChild,
                onStdout: { [weak self] chunk in
                    self?.appendWikiFlowStdout(chunk, context: context)
                },
                onStderr: { [weak self] chunk in
                    guard let self, self.wikiFlowGeneration == context.generation else { return }
                    self.wikiFlowStderr += chunk
                    if self.wikiFlowStderr.count > 8_192 {
                        self.wikiFlowStderr = String(self.wikiFlowStderr.suffix(8_192))
                    }
                },
                onExit: { [weak self] code in
                    self?.finishWikiFlow(context: context, exitCode: code)
                }
            )
        } catch {
            setFlow(
                .failed(WikiFlowFailure(message: WikiFixCLI.clip("无法启动 sift：" + error.localizedDescription))),
                for: mode
            )
            return
        }
        let timeout = max(0.01, mode == .fixApply || mode == .dedupeApply ? min(wikiFlowTimeout, 60) : wikiFlowTimeout)
        wikiFlowTimeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.timeoutWikiFlow(context: context)
        }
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
            wikiFlowStdoutBytes = 0
            setFlow(.failed(WikiFlowFailure(message: WikiFixCLI.oversizedMessage)), for: context.mode)
        }
    }

    private func timeoutWikiFlow(context: WikiFlowContext) {
        guard wikiFlowGeneration == context.generation else { return }
        let wasApply = context.mode == .fixApply || context.mode == .dedupeApply
        guard wikiFixFlow.isBusy || wikiDedupeFlow.isBusy else { return }
        wikiFlowGeneration += 1
        wikiFlowTimeoutTask = nil
        wikiFixRunner.terminateAll()
        wikiFlowStdout = ""
        wikiFlowStderr = ""
        wikiFlowStdoutBytes = 0
        setFlow(
            .failed(WikiFlowFailure(
                message: wasApply ? WikiFixCLI.applyTimeoutMessage : WikiFixCLI.timeoutMessage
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
        wikiFlowStdoutBytes = 0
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
