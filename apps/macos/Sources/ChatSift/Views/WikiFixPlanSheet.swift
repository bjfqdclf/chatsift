import SwiftUI

/// Wiki 两阶段操作计划预览的共用内容：展示计划摘要、逐页修改与合并结果，应用前二次确认。
struct WikiPlanSheetContent: View {
    @EnvironmentObject private var model: AppModel
    let operation: WikiFixOperation
    let phase: WikiFlowPhase
    let onRegenerate: () -> Void
    let onDismiss: () -> Void

    @State private var confirmApply = false
    @State private var previewPath: String?

    private var isFix: Bool { operation == .fix }

    private var title: String {
        isFix ? String(localized: "AI 修复 Wiki", bundle: AppLanguage.currentBundle) : String(localized: "AI 合并重复页面", bundle: AppLanguage.currentBundle)
    }

    private var subtitle: String {
        isFix
            ? String(localized: "先生成只读计划，确认后才会写盘；写入前会重新校验页面未被改动并自动备份。", bundle: AppLanguage.currentBundle)
            : String(localized: "先生成只读合并计划，确认后才会改写链接、删除被合并页并备份；不会改动 raw/ 原文。", bundle: AppLanguage.currentBundle)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            header
            Divider().opacity(0.5)
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            Divider().opacity(0.5)
            footer
        }
        .padding(DS.Space.lg)
        .frame(minWidth: 680, minHeight: 540)
        .alert(isFix ? "应用修复计划并写入知识库？" : "应用合并计划并写入知识库？", isPresented: $confirmApply) {
            Button("取消", role: .cancel) {}
            Button(isFix ? "确认修复" : "确认合并") { applyCurrentPlan() }
        } message: {
            Text(isFix
                ? "将备份受影响页面到 Wiki 的 .backups 目录，按计划写入新内容并刷新元数据；若页面在此期间被修改会中止且不写盘。"
                : "将备份受影响页面，改写入链、删除被合并页并刷新元数据；若相关页面在此期间被修改会中止且不写盘。")
        }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            Image(systemName: isFix ? "wand.and.stars" : "doc.on.doc")
                .font(.system(size: 20, weight: .medium))
                .foregroundStyle(.tint)
                .frame(width: 40, height: 40)
                .background(Color.accentColor.opacity(0.12), in: RoundedRectangle(cornerRadius: DS.Radius.well))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(DS.Typo.display(19))
                Text(subtitle)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: DS.Space.sm)
            Button("关闭") { onDismiss() }
                .buttonStyle(.pressable)
                .keyboardShortcut(.cancelAction)
        }
    }

    @ViewBuilder
    private var content: some View {
        switch phase {
        case .idle, .planning:
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.small)
                    Text("正在只读分析并生成计划，可能需要几十秒…")
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                }
                if !model.wikiFlowProgress.isEmpty {
                    Text(model.wikiFlowProgress)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .textSelection(.enabled)
                        .accessibilityLabel("当前进度：\(model.wikiFlowProgress)")
                }
                Button("取消生成") { cancelCurrent() }
                    .buttonStyle(.pressable)
            }
            .padding(.vertical, DS.Space.md)
        case let .ready(plan):
            planView(plan)
        case let .applying(plan):
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.small)
                    Text("正在校验页面并应用计划…")
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                }
                Text(WikiFixCLI.fixPlanSummary(plan))
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }
            .padding(.vertical, DS.Space.md)
        case let .applied(result):
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                HStack(spacing: DS.Space.sm) {
                    StatusPill(text: String(localized: "已应用", bundle: AppLanguage.currentBundle), tone: .ok, symbol: "checkmark.circle.fill")
                    Text(WikiFixCLI.applySummary(result))
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                }
                if !result.backups.isEmpty {
                    Text("备份目录：\(result.backups)")
                        .font(DS.Typo.mono)
                        .foregroundStyle(.tertiary)
                        .textSelection(.enabled)
                }
                if !result.updated.isEmpty {
                    resultList(String(localized: "已更新", bundle: AppLanguage.currentBundle), paths: result.updated)
                }
                if !result.deleted.isEmpty {
                    resultList(String(localized: "已删除", bundle: AppLanguage.currentBundle), paths: result.deleted)
                }
            }
        case let .failed(failure):
            failureView(failure)
        }
    }

    private func resultList(_ title: String, paths: [String]) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            Text(title)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            ScrollView {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(paths, id: \.self) { path in
                        Text(path)
                            .font(DS.Typo.mono)
                            .textSelection(.enabled)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 140)
        }
    }

    private func planView(_ plan: WikiFixPlan) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                StatusPill(text: String(localized: "计划已就绪", bundle: AppLanguage.currentBundle), tone: .info, symbol: "doc.text.magnifyingglass")
                Text(isFix ? WikiFixCLI.fixPlanSummary(plan) : WikiFixCLI.dedupePlanSummary(plan))
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                if !plan.model.isEmpty {
                    Text("模型：\(plan.model)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                }
            }
            if plan.updates.isEmpty && plan.deletes.isEmpty {
                EmptyState(title: String(localized: "没有需要处理的页面", bundle: AppLanguage.currentBundle), detail: String(localized: "当前 Wiki 没有可自动修复的问题或可合并的重复页。", bundle: AppLanguage.currentBundle))
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: DS.Space.md) {
                        ForEach(plan.updates) { update in
                            updateCard(update)
                        }
                        if !plan.deletes.isEmpty {
                            VStack(alignment: .leading, spacing: DS.Space.xs) {
                                Label("将被删除（\(plan.deletes.count) 页）", systemImage: "trash")
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.secondary)
                                ForEach(plan.deletes) { item in
                                    Text(item.path)
                                        .font(DS.Typo.mono)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(DS.Space.sm)
                            .background(Color.primary.opacity(0.025), in: RoundedRectangle(cornerRadius: DS.Radius.control))
                        }
                        if !plan.guards.isEmpty {
                            Text("另保护 \(plan.guards.count) 个入链页面，应用前会一并校验是否被改动。")
                                .font(DS.Typo.caption)
                                .foregroundStyle(.tertiary)
                        }
                    }
                }
                .frame(maxHeight: 320)
            }
        }
    }

    private func updateCard(_ update: WikiFixUpdate) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(alignment: .top, spacing: DS.Space.sm) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(update.path)
                        .font(DS.Typo.mono)
                        .textSelection(.enabled)
                    if !update.summary.isEmpty {
                        Text(update.summary)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: DS.Space.sm)
                StatusPill(
                    text: update.actionTitle,
                    tone: update.action == "merge" ? .warn : .info,
                    symbol: update.action == "merge" ? "arrow.triangle.merge" : "wand.and.stars"
                )
            }
            if !update.issues.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Array(update.issues.enumerated()), id: \.offset) { _, issue in
                        Text("• \(issue.code.isEmpty ? issue.message : "\(issue.code)：\(issue.message)")")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if previewPath == update.path {
                ScrollView {
                    Text(update.afterContent)
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(.primary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(DS.Space.sm)
                }
                .frame(maxHeight: 200)
                .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.control))
            }
            Button(previewPath == update.path ? "收起预览" : "预览写入后的内容") {
                previewPath = previewPath == update.path ? nil : update.path
            }
            .buttonStyle(.pressable)
            .disabled(update.afterContent.isEmpty)
        }
        .padding(DS.Space.sm)
        .background(Color.primary.opacity(0.025), in: RoundedRectangle(cornerRadius: DS.Radius.control))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.control).strokeBorder(Color.primary.opacity(0.06))
        }
    }

    private func failureView(_ failure: WikiFlowFailure) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                StatusPill(text: failureTitle(failure.kind), tone: .warn, symbol: failureIcon(failure.kind))
                Text(failure.message)
                    .font(DS.Typo.body)
                    .foregroundStyle(.primary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !failure.conflicts.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    Text("发生改动的页面：")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                    ForEach(failure.conflicts, id: \.self) { path in
                        Text("• \(path)")
                            .font(DS.Typo.mono)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                }
                .padding(DS.Space.sm)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.primary.opacity(0.03), in: RoundedRectangle(cornerRadius: DS.Radius.control))
            }
            if failure.kind == .conflict {
                Text("为避免覆盖你的修改，本次未写入任何文件。请重新生成计划后再应用。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func failureTitle(_ kind: WikiFlowFailureKind) -> String {
        switch kind {
        case .conflict: String(localized: "内容已被修改", bundle: AppLanguage.currentBundle)
        case .busy: String(localized: "已有任务正在运行", bundle: AppLanguage.currentBundle)
        case .unsupported: String(localized: "CLI 需要更新", bundle: AppLanguage.currentBundle)
        case .timeout: String(localized: "超时", bundle: AppLanguage.currentBundle)
        case .generic: String(localized: "操作失败", bundle: AppLanguage.currentBundle)
        }
    }

    private func failureIcon(_ kind: WikiFlowFailureKind) -> String {
        switch kind {
        case .conflict: "exclamationmark.triangle.fill"
        case .busy: "hourglass"
        case .unsupported: "arrow.down.circle"
        case .timeout: "clock.badge.exclamationmark"
        case .generic: "xmark.octagon"
        }
    }

    private var footer: some View {
        HStack(spacing: DS.Space.sm) {
            switch phase {
            case let .ready(plan):
                Button("重新生成") { onRegenerate() }
                    .buttonStyle(.pressable)
                    .disabled(model.wikiFlowBusy)
                Spacer(minLength: 0)
                Button("取消") { onDismiss() }
                    .buttonStyle(.pressable)
                Button(isFix ? "应用修复…" : "应用合并…") {
                    confirmApply = true
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.wikiFlowBusy || (plan.updates.isEmpty && plan.deletes.isEmpty))
                .help(plan.updates.isEmpty && plan.deletes.isEmpty ? "计划没有可应用的改动" : "校验后写入并自动备份")
            case .idle, .planning, .applying:
                Spacer(minLength: 0)
                Text({
                    if case .applying = phase { String(localized: "正在应用…", bundle: AppLanguage.currentBundle) } else { String(localized: "正在生成计划…", bundle: AppLanguage.currentBundle) }
                }())
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            case .applied:
                Spacer(minLength: 0)
                Button("完成") { onDismiss() }
                    .buttonStyle(.pressableProminent)
            case let .failed(failure):
                if failure.isRetryable {
                    Button("重试") { onRegenerate() }
                        .buttonStyle(.pressable)
                }
                Spacer(minLength: 0)
                Button("关闭") { onDismiss() }
                    .buttonStyle(.pressableProminent)
            }
        }
    }

    private func cancelCurrent() {
        if isFix {
            model.cancelWikiFixFlow()
        } else {
            model.cancelWikiDedupeFlow()
        }
    }

    private func applyCurrentPlan() {
        guard let plan = phase.plan else { return }
        if isFix {
            model.applyWikiFixPlan(plan)
        } else {
            model.applyWikiDedupePlan(plan)
        }
    }
}

/// AI 修复计划 Sheet：读取 AppModel.wikiFixFlow。
struct WikiFixPlanSheet: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        WikiPlanSheetContent(
            operation: .fix,
            phase: model.wikiFixFlow,
            onRegenerate: { model.regenerateWikiFixPlan() },
            onDismiss: { model.dismissWikiFixSheet() }
        )
    }
}

/// AI 合并重复计划 Sheet：读取 AppModel.wikiDedupeFlow。
struct WikiDedupePlanSheet: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        WikiPlanSheetContent(
            operation: .dedupe,
            phase: model.wikiDedupeFlow,
            onRegenerate: { model.regenerateWikiDedupePlan() },
            onDismiss: { model.dismissWikiDedupeSheet() }
        )
    }
}
