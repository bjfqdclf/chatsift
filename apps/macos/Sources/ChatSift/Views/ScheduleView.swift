import AppKit
import SwiftUI

/// 独立定时任务页：状态与下次执行概览 + 调度规则配置 + 运行日志。
///
/// 所有配置写入、系统调度注册（launchd / cron）与立即执行均交由 `sift schedule` 完成，
/// 客户端只负责收集输入、展示状态与日志预览。
struct ScheduleView: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirmRemove = false

    private var unavailable: Bool {
        model.isRunning || model.binaryURL == nil || model.isCheckingSchedulePreflight
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                heroCard
                if model.binaryURL == nil { missingCLI }
                if model.scheduleState.configured, model.scheduleState.error == nil {
                    preflightSection
                }
                ScheduleCard()
                historySection
                logSection
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        // 运行中的输出放在滚动内容之外的浮层里：以前按 `isRunningSchedule`
        // 直接插进 ScrollView，内容高度突变时若指针正停在窗口内，macOS 27
        // 的 SwiftUI 会在 layout ↔ hover/hit-test 间反复重排，主线程打满并卡死。
        .overlay(alignment: .bottom) {
            if model.isRunningSchedule {
                LogConsole(minHeight: 160, title: String(localized: "本次执行输出", bundle: AppLanguage.currentBundle))
                    .frame(maxWidth: DS.Layout.contentMaxWidth, maxHeight: 260)
                    .background {
                        RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                            .fill(Color(nsColor: .windowBackgroundColor))
                            .shadow(color: .black.opacity(0.12), radius: 12, y: 4)
                    }
                    .padding(DS.Space.lg)
            }
        }
        .task { model.refreshSchedule() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            if !model.isRunning { model.refreshSchedule() }
        }
        .alert("移除定时任务？", isPresented: $confirmRemove) {
            Button("取消", role: .cancel) {}
            Button("移除", role: .destructive) { model.removeSchedule() }
        } message: {
            Text("将同时移除系统定时调度和本地配置文件（schedule.json），后续需要重新配置。")
        }
        .alert(
            model.scheduleFreshRetryConfirmation?.alertTitle ?? String(localized: "强制全新重跑？", bundle: AppLanguage.currentBundle),
            isPresented: Binding(
                get: { model.scheduleFreshRetryConfirmation != nil },
                set: { presented in
                    if !presented { model.cancelScheduleFreshRetry() }
                }
            )
        ) {
            Button("取消", role: .cancel) { model.cancelScheduleFreshRetry() }
            Button(model.scheduleFreshRetryConfirmation?.confirmLabel ?? String(localized: "仍要全新重跑", bundle: AppLanguage.currentBundle)) {
                model.confirmScheduleFreshRetry()
            }
        } message: {
            Text(model.scheduleFreshRetryConfirmation?.message ?? "")
        }
    }

    // MARK: - 顶部概览卡（融合状态与下次执行态势）

    private var heroCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.lg) {
                Image(systemName: "clock.arrow.2.circlepath")
                    .font(.system(size: 22, weight: .semibold))
                    .foregroundStyle(.tint)
                    .frame(width: 48, height: 48)
                    .background(
                        LinearGradient(
                            colors: [Color.accentColor.opacity(0.20), Color.accentColor.opacity(0.08)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        in: RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    )
                    .overlay {
                        RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                            .strokeBorder(Color.accentColor.opacity(0.18))
                    }
                    .accessibilityHidden(true)

                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    HStack(spacing: DS.Space.sm) {
                        Text("定时任务").font(DS.Typo.display(22))
                        statusBadge
                    }
                    Text(headerSummary)
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }

                Spacer(minLength: 0)

                if model.isRunningSchedule {
                    ProgressView().controlSize(.small)
                    Text(model.runningTask ?? "")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }

                if model.scheduleState.configured {
                    Button {
                        model.runScheduleNow()
                    } label: {
                        Label("立即运行", systemImage: "play.fill")
                    }
                    .buttonStyle(.pressable)
                    .disabled(unavailable)
                    .help(model.scheduleHasUnsavedChanges
                          ? "按当前已保存的规则立即执行一次（未保存的修改不会生效）"
                          : "按当前规则立即执行一次定时任务")
                }

                Button {
                    model.refreshSchedule()
                } label: {
                    Label("刷新状态", systemImage: "arrow.clockwise").labelStyle(.iconOnly)
                }
                .buttonStyle(.pressable)
                .disabled(model.isRunning)
                .help("重新读取定时任务状态与日志")

                Menu {
                    Button("重新读取状态") { model.refreshSchedule() }
                        .disabled(model.isRunning)
                    if !model.scheduleState.logPath.isEmpty {
                        Button("打开日志文件") { model.openScheduleLog() }
                        Button("在访达中显示日志") { model.revealScheduleLog() }
                    }
                    if model.scheduleState.configured {
                        Divider()
                        Button("移除定时任务…", role: .destructive) { confirmRemove = true }
                            .disabled(unavailable)
                    }
                } label: {
                    Label("更多操作", systemImage: "ellipsis.circle").labelStyle(.iconOnly)
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .help("日志与移除操作")
            }

            if model.scheduleState.isActive, let next = model.scheduleState.nextRun {
                nextRunStrip(next: next)
            }

            if let last = model.scheduleState.lastRun {
                lastRunStrip(last)
            }
        }
        .cardSurface()
    }

    private func lastRunStrip(_ last: ScheduleLastRun) -> some View {
        let code = last.exit_code
        let failed = code != nil && code != 0
        let color: Color = code == nil ? DS.StatusColor.idle : (failed ? DS.StatusColor.fail : DS.StatusColor.ok)
        let when = formatRecordTime(last.started_at ?? last.finished_at)
        let target = last.date ?? "—"
        let errors = (last.errors ?? []).filter { !$0.isEmpty }
        let conflicts = (last.conflicts ?? []).filter { !$0.isEmpty }
        let statusText: String = {
            guard let code else { return String(localized: "结果未知", bundle: AppLanguage.currentBundle) }
            return code == 0 ? String(localized: "成功", bundle: AppLanguage.currentBundle) : ExitStatusPresentation.shortTitle(for: Int32(clamping: code))
        }()
        return VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                StatusDot(color: color, size: 6.5)
                Text("最近一次执行")
                    .font(DS.Typo.rowTitle)
                Text(statusText)
                    .font(DS.Typo.caption)
                    .foregroundStyle(code == nil ? Color.secondary : color)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(
                        (code == nil ? Color.secondary : color).opacity(0.12),
                        in: Capsule()
                    )
                Text("\(when) · \(lastRunTrigger(last)) · 目标 \(target)")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                    .lineLimit(1)
                Spacer(minLength: DS.Space.sm)
                if failed, let day = last.date, !day.isEmpty {
                    Button {
                        model.runScheduleRetry(day)
                    } label: {
                        Label("重新运行", systemImage: "arrow.clockwise")
                    }
                    .buttonStyle(.pressable)
                    .disabled(unavailable)
                    .help("重跑 \(day)（默认复用已成功来源）")
                    .accessibilityLabel(ScheduleRetryUI.defaultReuseAccessibilityLabel)

                    Button(ScheduleRetryUI.forceFreshEntryTitle) {
                        model.requestScheduleFreshRetry(day)
                    }
                    .buttonStyle(.pressable)
                    .disabled(!model.canRequestScheduleFreshRetry)
                    .help(ScheduleRetryUI.freshRetryHelp(cliVersion: model.cliVersion))
                    .accessibilityLabel(ScheduleRetryUI.forceFreshAccessibilityLabel)
                }
            }
            if let reusedLabel = ScheduleRetryUI.lastRunReusedLabel(last) {
                Text(reusedLabel)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .textSelection(.enabled)
                    .help(reusedLabel)
                    .accessibilityLabel(reusedLabel)
            }
            if failed {
                if let first = errors.first {
                    Text("错误：\(first)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(color)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !conflicts.isEmpty {
                    Text("冲突：\(conflicts.prefix(3).joined(separator: "；"))")
                        .font(DS.Typo.caption)
                        .foregroundStyle(color)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm + 2)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(color.opacity(failed ? 0.06 : 0.03))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(color.opacity(failed ? 0.20 : 0.10))
        }
    }

    private func lastRunTrigger(_ last: ScheduleLastRun) -> String {
        if let label = last.trigger_label, !label.isEmpty { return label }
        if let trigger = last.trigger, !trigger.isEmpty {
            return attemptTriggerLabel(trigger)
        }
        return String(localized: "执行", bundle: AppLanguage.currentBundle)
    }

    private func nextRunStrip(next: String) -> some View {
        HStack(spacing: DS.Space.lg) {
            metricItem(
                symbol: "calendar.badge.clock",
                title: String(localized: "下次执行", bundle: AppLanguage.currentBundle),
                value: formatNextRun(next),
                detail: "Asia/Shanghai"
            )
            Divider().frame(height: 30).opacity(0.45)
            metricItem(
                symbol: "doc.text.magnifyingglass",
                title: String(localized: "目标日期", bundle: AppLanguage.currentBundle),
                value: model.scheduleState.nextTarget ?? "—",
                detail: model.scheduleState.target == ScheduleCLI.yesterday ? String(localized: "总结前一天", bundle: AppLanguage.currentBundle) : String(localized: "总结当天", bundle: AppLanguage.currentBundle)
            )
            Divider().frame(height: 30).opacity(0.45)
            metricItem(
                symbol: "cpu",
                title: String(localized: "系统调度", bundle: AppLanguage.currentBundle),
                value: platformDisplay(model.scheduleState.platform),
                detail: String(localized: "到点后台自动触发", bundle: AppLanguage.currentBundle)
            )
            Spacer(minLength: 0)
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm + 2)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color.primary.opacity(0.035))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.055))
        }
    }

    private func metricItem(symbol: String, title: String, value: String, detail: String) -> some View {
        HStack(alignment: .center, spacing: DS.Space.sm) {
            Image(systemName: symbol)
                .font(.system(size: 13))
                .foregroundStyle(.secondary)
                .frame(width: 22)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: DS.Space.xs) {
                    Text(title)
                        .font(.system(size: 11))
                        .foregroundStyle(.tertiary)
                    Text("·")
                        .font(.system(size: 11))
                        .foregroundStyle(.quaternary)
                    Text(detail)
                        .font(.system(size: 11))
                        .foregroundStyle(.tertiary)
                }
                Text(value)
                    .font(.system(size: 13.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.primary)
                    .textSelection(.enabled)
            }
        }
    }

    private var statusBadge: some View {
        let info = scheduleBadgeInfo(state: model.scheduleState, dirty: model.scheduleHasUnsavedChanges)
        return HStack(spacing: 5) {
            StatusDot(color: info.color, size: 6.5)
            Text(info.text)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(info.tintText ? info.color : .secondary)
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 3.5)
        .background(info.color.opacity(info.tintText ? 0.13 : 0.08), in: Capsule())
        .overlay {
            Capsule().strokeBorder(info.color.opacity(info.tintText ? 0.25 : 0.12))
        }
    }

    private var headerSummary: String {
        let state = model.scheduleState
        if state.error != nil {
            return String(localized: "无法读取定时任务状态，请检查下方错误详情或 sift CLI 配置。", bundle: AppLanguage.currentBundle)
        }
        if !state.configured {
            return String(localized: "设定每天固定时间，自动完成对话总结、日报汇总与 Wiki 编译。", bundle: AppLanguage.currentBundle)
        }
        if !state.enabled {
            return String(localized: "定时任务已暂停，当前配置已保留，可随时重新启用。", bundle: AppLanguage.currentBundle)
        }
        if !state.installed {
            return String(localized: "配置已保存，但系统调度尚未注册，请点击下方按钮重新注册。", bundle: AppLanguage.currentBundle)
        }
        switch (state.target == ScheduleCLI.yesterday, state.pipeline) {
        case (true, true):
            return String(localized: "每天 \(state.time) 自动总结前一天对话，并汇总编译 Wiki。", bundle: AppLanguage.currentBundle)
        case (true, false):
            return String(localized: "每天 \(state.time) 自动总结前一天对话（仅生成总结）。", bundle: AppLanguage.currentBundle)
        case (false, true):
            return String(localized: "每天 \(state.time) 自动总结当天对话，并汇总编译 Wiki。", bundle: AppLanguage.currentBundle)
        case (false, false):
            return String(localized: "每天 \(state.time) 自动总结当天对话（仅生成总结）。", bundle: AppLanguage.currentBundle)
        }
    }

    // MARK: - 启用前预检状态（配置来源 agent 与汇总模型接口）

    private var preflightSection: some View {
        let issues = model.scheduleState.preflight
        return Group {
            if issues.isEmpty {
                HStack(spacing: DS.Space.sm) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 13))
                        .foregroundStyle(DS.StatusColor.ok)
                    Text("启用前检查通过")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, DS.Space.md)
                .padding(.vertical, DS.Space.sm)
                .background(
                    DS.StatusColor.ok.opacity(0.07),
                    in: RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                )
                .overlay {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .strokeBorder(DS.StatusColor.ok.opacity(0.18))
                }
            } else {
                VStack(alignment: .leading, spacing: DS.Space.sm) {
                    HStack(spacing: DS.Space.sm) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .font(.system(size: 13))
                            .foregroundStyle(DS.StatusColor.warn)
                        Text("启用前检查发现 \(issues.count) 个问题")
                            .font(DS.Typo.rowTitle)
                            .foregroundStyle(DS.StatusColor.warn)
                        Spacer(minLength: 0)
                        Text("保存或重新启用前请先处理")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                    }
                    ForEach(Array(issues.enumerated()), id: \.offset) { _, issue in
                        VStack(alignment: .leading, spacing: 2) {
                            Text("• \(issue.message)")
                                .font(DS.Typo.caption)
                                .foregroundStyle(.primary)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                            if !issue.hint.isEmpty {
                                Text("  建议：\(issue.hint)")
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.secondary)
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
                .padding(DS.Space.md)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    DS.StatusColor.warn.opacity(0.08),
                    in: RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                )
                .overlay {
                    RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                        .strokeBorder(DS.StatusColor.warn.opacity(0.24))
                }
            }
        }
    }

    // MARK: - 缺失 CLI 提示

    private var missingCLI: some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 20))
                .foregroundStyle(DS.StatusColor.warn)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("先安装 sift CLI").font(DS.Typo.rowTitle)
                Text("定时任务的写入、系统调度注册和到点执行都依赖 sift CLI；装好后回到这里刷新即可。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: DS.Space.sm)
            Button { model.section = .cli } label: {
                Label("去安装", systemImage: "arrow.down.circle")
            }
            .buttonStyle(.pressableProminent)
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: DS.Radius.card))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.card)
                .strokeBorder(DS.StatusColor.warn.opacity(0.28))
        }
    }

    // MARK: - 执行记录区（失败原因、补偿时间与一键重跑）

    private var historySection: some View {
        let records = model.scheduleState.records
        let manual = model.scheduleState.manualRecords
        return VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader(
                String(localized: "执行记录", bundle: AppLanguage.currentBundle),
                symbol: "clock.badge.checkmark"
            )

            if records.isEmpty && manual.isEmpty {
                EmptyState(
                    title: String(localized: "还没有执行记录", bundle: AppLanguage.currentBundle),
                    detail: String(localized: "到点自动触发、漏跑补跑、失败重试或点击右上角「立即运行」后，结果会记录在这里。", bundle: AppLanguage.currentBundle)
                )
            } else {
                VStack(alignment: .leading, spacing: DS.Space.md) {
                    if !records.isEmpty {
                        historyGroupHeader(String(localized: "自动执行", bundle: AppLanguage.currentBundle), count: records.count)
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(Array(records.enumerated()), id: \.element.id) { index, record in
                                if index > 0 {
                                    Divider().opacity(0.35)
                                }
                                historyRow(record)
                                    .padding(.vertical, DS.Space.sm)
                            }
                        }
                    }
                    if !manual.isEmpty {
                        historyGroupHeader(String(localized: "立即运行", bundle: AppLanguage.currentBundle), count: manual.count)
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(Array(manual.enumerated()), id: \.element.id) { index, record in
                                if index > 0 {
                                    Divider().opacity(0.35)
                                }
                                manualHistoryRow(record)
                                    .padding(.vertical, DS.Space.sm)
                            }
                        }
                    }
                }
            }
        }
        .cardSurface()
    }

    private func historyGroupHeader(_ title: String, count: Int) -> some View {
        HStack(spacing: DS.Space.xs) {
            Text(title)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            Text("\(count) 条")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
                .monospacedDigit()
        }
    }

    private func manualHistoryRow(_ record: ScheduleManualRecord) -> some View {
        let failed = record.isFailed
        let color = failed ? DS.StatusColor.fail : DS.StatusColor.ok
        return VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                StatusDot(color: color, size: 6.5)
                Text(record.target.isEmpty ? "—" : record.target)
                    .font(DS.Typo.rowTitle)
                    .monospacedDigit()
                Text(record.statusLabel)
                    .font(DS.Typo.caption)
                    .foregroundStyle(color)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(color.opacity(0.12), in: Capsule())
                Spacer(minLength: DS.Space.sm)
                historyLogButton(context: String(localized: "本次立即运行输出", bundle: AppLanguage.currentBundle))
            }

            HStack(spacing: DS.Space.md) {
                Text("开始 \(formatRecordTime(record.started_at, seconds: true))")
                Text("结束 \(formatRecordTime(record.finished_at, seconds: true))")
                if let sources = record.sources, !sources.isEmpty {
                    Text(sources.keys.sorted().map { "\($0) \(sources[$0] ?? "")" }.joined(separator: " · "))
                }
                Spacer(minLength: 0)
            }
            .font(DS.Typo.caption)
            .foregroundStyle(.secondary)
            .monospacedDigit()

            if failed {
                if let first = (record.errors ?? []).first(where: { !$0.isEmpty }) {
                    Text("失败原因：\(first)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(color)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let conflicts = record.conflicts?.filter({ !$0.isEmpty }), !conflicts.isEmpty {
                    Text("冲突：\(conflicts.prefix(3).joined(separator: "；"))")
                        .font(DS.Typo.caption)
                        .foregroundStyle(color)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func historyRow(_ record: ScheduleRecord) -> some View {
        let color = recordStatusColor(record.status)
        let retryable = record.retryable ?? false
        let history = record.history ?? []
        let showsAttemptLines = !history.isEmpty
            && (record.status != "ok" || history.count > 1)
        return VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                StatusDot(color: color, size: 6.5)
                Text(record.target)
                    .font(DS.Typo.rowTitle)
                    .monospacedDigit()
                Text(record.status_label ?? record.status ?? String(localized: "未知状态", bundle: AppLanguage.currentBundle))
                    .font(DS.Typo.caption)
                    .foregroundStyle(color)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(color.opacity(0.12), in: Capsule())
                Spacer(minLength: DS.Space.sm)
                historyLogButton(context: String(localized: "本次执行输出", bundle: AppLanguage.currentBundle))
                if retryable {
                    Button {
                        model.runScheduleRetry(record.target)
                    } label: {
                        Label("重新运行", systemImage: "arrow.clockwise")
                    }
                    .buttonStyle(.pressable)
                    .disabled(unavailable)
                    .help("绕过补跑窗口与重试上限，立即重跑 \(record.target)（默认复用已成功来源）")
                    .accessibilityLabel(ScheduleRetryUI.defaultReuseAccessibilityLabel)

                    Button(ScheduleRetryUI.forceFreshEntryTitle) {
                        model.requestScheduleFreshRetry(
                            record.target,
                            reusedSources: record.history?.last?.reused_sources
                        )
                    }
                    .buttonStyle(.pressable)
                    .disabled(!model.canRequestScheduleFreshRetry)
                    .help(ScheduleRetryUI.freshRetryHelp(cliVersion: model.cliVersion))
                    .accessibilityLabel(ScheduleRetryUI.forceFreshAccessibilityLabel)
                }
            }

            let trigger = record.history?.last?.trigger
            HStack(spacing: DS.Space.md) {
                Text("原定 \(formatRecordTime(record.slot_at))")
                Text("\(ScheduleRecordUI.startedLabel(trigger: trigger)) \(formatRecordTime(record.started_at, seconds: true))")
                if let delayText = ScheduleRecordUI.delayText(seconds: record.delay_seconds, trigger: trigger) {
                    Text(delayText)
                        .help(ScheduleRecordUI.delayHelp(seconds: record.delay_seconds, trigger: trigger))
                }
                Text(ScheduleRecordUI.attemptsText(
                    attempts: record.attempts,
                    autoAttempts: record.auto_attempts
                ))
                Spacer(minLength: 0)
            }
            .font(DS.Typo.caption)
            .foregroundStyle(.secondary)
            .monospacedDigit()

            if let reason = record.last_error, !reason.isEmpty {
                Text("失败原因：\(reason)")
                    .font(DS.Typo.caption)
                    .foregroundStyle(color)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if !showsAttemptLines,
               let reuseLabel = ScheduleRetryUI.latestAttemptReuseLabel(history) {
                Text(reuseLabel)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .help(reuseLabel)
                    .accessibilityLabel(reuseLabel)
            }

            if showsAttemptLines {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Array(history.enumerated()), id: \.offset) { index, attempt in
                        let when = formatRecordTime(attempt.started_at, seconds: true)
                        let finish = formatRecordTime(attempt.finished_at, seconds: true)
                        let trigger = attemptTriggerLabel(attempt.trigger)
                        let outcome = attempt.exit_code == 0 ? String(localized: "成功", bundle: AppLanguage.currentBundle) :
                            ((attempt.errors ?? []).isEmpty ? String(localized: "失败", bundle: AppLanguage.currentBundle) : (attempt.errors ?? []).joined(separator: "；"))
                        let line = ScheduleRetryUI.attemptRowText(
                            index: index + 1,
                            when: when,
                            finish: finish,
                            trigger: trigger,
                            outcome: outcome,
                            reusedSources: attempt.reused_sources
                        )
                        Text(line)
                            .font(DS.Typo.caption)
                            .foregroundStyle((attempt.exit_code == 0) ? Color.secondary : color)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.top, 2)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func historyLogButton(context: String) -> some View {
        if !model.scheduleState.logPath.isEmpty {
            Button {
                model.openScheduleLog()
            } label: {
                Label("查看日志", systemImage: "doc.text")
            }
            .buttonStyle(.pressable)
            .help("打开定时任务日志（含\(context)）：\(model.scheduleState.logPath)")
            .accessibilityLabel("打开定时任务日志")
        }
    }

    private func recordStatusColor(_ status: String?) -> Color {
        switch status {
        case "ok", "preexisting": return DS.StatusColor.ok
        case "failed_retry_pending": return DS.StatusColor.warn
        case "running": return DS.StatusColor.idle
        default: return DS.StatusColor.fail
        }
    }

    private func formatRecordTime(_ raw: String?, seconds: Bool = false) -> String {
        guard let raw, !raw.isEmpty else { return "—" }
        let cleaned = raw.replacingOccurrences(of: "T", with: " ")
        return String(cleaned.prefix(seconds ? 19 : 16))
    }

    private func attemptTriggerLabel(_ trigger: String?) -> String {
        switch trigger {
        case "scheduled": return String(localized: "到点执行", bundle: AppLanguage.currentBundle)
        case "catchup": return String(localized: "自动补跑", bundle: AppLanguage.currentBundle)
        case "retry": return String(localized: "自动重试", bundle: AppLanguage.currentBundle)
        case "manual": return String(localized: "手动重跑", bundle: AppLanguage.currentBundle)
        case "now": return String(localized: "立即运行", bundle: AppLanguage.currentBundle)
        default: return trigger ?? String(localized: "执行", bundle: AppLanguage.currentBundle)
        }
    }

    // MARK: - 运行日志区

    private var logSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader(
                String(localized: "运行日志", bundle: AppLanguage.currentBundle),
                symbol: "doc.text",
                trailing: AnyView(
                    HStack(spacing: DS.Space.xs) {
                        Button {
                            model.refreshScheduleLog()
                        } label: {
                            Label("刷新日志", systemImage: "arrow.clockwise").labelStyle(.iconOnly)
                        }
                        .buttonStyle(.pressable)
                        .help("重新读取 schedule.log")

                        if !model.scheduleState.logPath.isEmpty {
                            Button("打开日志") { model.openScheduleLog() }
                                .buttonStyle(.pressable)
                                .help(model.scheduleState.logPath)
                            Button {
                                model.revealScheduleLog()
                            } label: {
                                Label("在访达中显示", systemImage: "folder").labelStyle(.iconOnly)
                            }
                            .buttonStyle(.pressable)
                            .help("在访达中定位日志文件")
                        }
                    }
                )
            )

            if !model.scheduleState.logPath.isEmpty {
                HStack(spacing: DS.Space.xs) {
                    Image(systemName: "link")
                        .font(.system(size: 10.5))
                        .foregroundStyle(.tertiary)
                    Text(model.scheduleState.logPath)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .textSelection(.enabled)
                        .help(model.scheduleState.logPath)
                }
            }

            if let preview = model.scheduleLogPreview {
                ScrollView {
                    Text(preview)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .lineSpacing(2)
                        .padding(DS.Space.md)
                }
                .frame(maxHeight: 200)
                .background {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .fill(Color(nsColor: .textBackgroundColor).opacity(0.55))
                }
                .overlay {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .strokeBorder(Color.primary.opacity(0.055))
                }
            } else {
                EmptyState(
                    title: String(localized: "还没有定时运行记录", bundle: AppLanguage.currentBundle),
                    detail: String(localized: "到点自动触发或点击右上角「立即运行」后，执行记录会保存在这里。", bundle: AppLanguage.currentBundle)
                )
            }
        }
        .cardSurface()
    }

    private func formatNextRun(_ iso: String) -> String {
        String(iso.replacingOccurrences(of: "T", with: " ").prefix(16))
    }

    private func platformDisplay(_ raw: String) -> String {
        switch raw {
        case "launchd": "macOS launchd"
        case "cron": "Linux cron"
        default: raw.isEmpty ? String(localized: "系统调度", bundle: AppLanguage.currentBundle) : raw
        }
    }
}

/// 定时任务规则配置卡片：只在独立定时任务页使用。
struct ScheduleCard: View {
    @EnvironmentObject private var model: AppModel

    private static let presetTimes = ["09:00", "10:30", "22:00", "23:30"]
    private var unavailable: Bool { model.isRunning || model.binaryURL == nil }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            cardHeader

            if let error = model.scheduleState.error {
                HStack(alignment: .top, spacing: DS.Space.sm) {
                    Image(systemName: "exclamationmark.circle.fill")
                        .foregroundStyle(DS.StatusColor.fail)
                    Text(error)
                        .font(DS.Typo.caption)
                        .foregroundStyle(DS.StatusColor.fail)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(DS.Space.sm)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(DS.StatusColor.fail.opacity(0.09), in: RoundedRectangle(cornerRadius: DS.Radius.control))
            }

            VStack(alignment: .leading, spacing: DS.Space.lg) {
                timeSection
                targetSection
                pipelineSection
                sourcesSection
            }

            Divider().opacity(0.5)
            footerActions
        }
        .cardSurface()
        .task { model.refreshSchedule() }
        .alert(
            model.schedulePendingConfirmation?.alertTitle ?? String(localized: "启用前检查未通过", bundle: AppLanguage.currentBundle),
            isPresented: Binding(
                get: { model.schedulePendingConfirmation != nil },
                set: { presented in
                    if !presented { model.cancelSchedulePendingConfirmation() }
                }
            )
        ) {
            Button("取消", role: .cancel) { model.cancelSchedulePendingConfirmation() }
            Button(model.schedulePendingConfirmation?.confirmLabel ?? String(localized: "仍要继续", bundle: AppLanguage.currentBundle)) {
                model.confirmSchedulePendingConfirmation()
            }
        } message: {
            Text(model.schedulePendingConfirmation?.message ?? "")
        }
    }

    // MARK: - 卡片头

    private var cardHeader: some View {
        HStack(spacing: DS.Space.sm) {
            CardHeader(String(localized: "调度规则", bundle: AppLanguage.currentBundle), symbol: "slider.horizontal.3")
            if model.scheduleHasUnsavedChanges {
                HStack(spacing: 5) {
                    StatusDot(color: DS.StatusColor.warn, size: 6.5)
                    Text("有未保存的修改")
                        .font(DS.Typo.caption)
                        .foregroundStyle(DS.StatusColor.warn)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(DS.StatusColor.warn.opacity(0.12), in: Capsule())
            }
        }
    }

    // MARK: - 执行时间（大号时钟选择器 + 常用预设）

    private var timeSection: some View {
        section(String(localized: "执行时间", bundle: AppLanguage.currentBundle), subtitle: String(localized: "每天按 Asia/Shanghai 准点触发", bundle: AppLanguage.currentBundle)) {
            HStack(alignment: .center, spacing: DS.Space.md) {
                ScheduleTimePicker(time: $model.scheduleTime)

                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    Text("常用时间")
                        .font(.system(size: 11))
                        .foregroundStyle(.tertiary)
                    HStack(spacing: DS.Space.xs) {
                        ForEach(Self.presetTimes, id: \.self) { preset in
                            PresetTimeButton(
                                title: preset,
                                selected: normalizedDraftTime == preset
                            ) {
                                model.scheduleTime = preset
                            }
                        }
                    }
                }
                Spacer(minLength: 0)
            }
        }
    }

    // MARK: - 总结日期

    private var targetSection: some View {
        section(String(localized: "总结日期", bundle: AppLanguage.currentBundle), subtitle: String(localized: "到点时决定要整理哪一天的对话记录", bundle: AppLanguage.currentBundle)) {
            HStack(spacing: DS.Space.md) {
                targetOption(
                    tag: ScheduleCLI.today,
                    symbol: "sun.max",
                    title: String(localized: "总结当天", bundle: AppLanguage.currentBundle),
                    subtitle: String(localized: "到点总结今天截至目前的对话，适合晚间睡前执行", bundle: AppLanguage.currentBundle)
                )
                targetOption(
                    tag: ScheduleCLI.yesterday,
                    symbol: "moon.stars",
                    title: String(localized: "总结前一天", bundle: AppLanguage.currentBundle),
                    subtitle: String(localized: "到点总结昨天一整天的对话，适合次日上午执行", bundle: AppLanguage.currentBundle)
                )
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func targetOption(tag: String, symbol: String, title: String, subtitle: String) -> some View {
        TargetOptionCard(
            symbol: symbol,
            title: title,
            subtitle: subtitle,
            selected: model.scheduleTarget == tag
        ) {
            model.scheduleTarget = tag
        }
    }

    // MARK: - 运行步骤

    private var pipelineSection: some View {
        HStack(alignment: .center, spacing: DS.Space.md) {
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Text("运行步骤")
                    .font(DS.Typo.rowTitle)
                HStack(spacing: DS.Space.xs) {
                    stepPill(String(localized: "总结对话", bundle: AppLanguage.currentBundle), symbol: "text.bubble", active: true)
                    Image(systemName: "chevron.right")
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundStyle(.quaternary)
                    stepPill(String(localized: "汇总日报", bundle: AppLanguage.currentBundle), symbol: "doc.plaintext", active: model.schedulePipeline)
                    Image(systemName: "chevron.right")
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundStyle(.quaternary)
                    stepPill(String(localized: "编译 Wiki", bundle: AppLanguage.currentBundle), symbol: "books.vertical", active: model.schedulePipeline)
                }
                Text(model.schedulePipeline ? "总结完成后自动汇总日报并更新 Wiki 知识库" : "仅生成各来源总结，跳过汇总与 Wiki 编译")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: DS.Space.md)
            Toggle("总结后汇总并编译 Wiki", isOn: $model.schedulePipeline)
                .toggleStyle(.switch)
                .labelsHidden()
                .accessibilityLabel("总结后汇总并编译 Wiki")
                .help("开启后在总结完成时自动汇总并编译 Wiki")
        }
        .padding(DS.Space.md)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color.primary.opacity(0.025))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.06))
        }
    }

    private func stepPill(_ title: String, symbol: String, active: Bool) -> some View {
        HStack(spacing: 5) {
            Image(systemName: symbol)
                .font(.system(size: 11))
                .foregroundStyle(active ? Color.accentColor : Color.secondary.opacity(0.45))
            Text(title)
                .font(.system(size: 12, weight: active ? .medium : .regular))
                .foregroundStyle(active ? Color.primary : Color.secondary.opacity(0.5))
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 4)
        .background {
            Capsule().fill(active ? Color.primary.opacity(0.07) : Color.primary.opacity(0.025))
        }
        .overlay {
            Capsule().strokeBorder(active ? Color.primary.opacity(0.08) : Color.clear)
        }
    }

    // MARK: - 总结来源

    private var sourcesSection: some View {
        let state = model.scheduleState
        let configured = state.configured
        let saved = model.scheduleSavedSources
        let defaults = model.orderedDefaults
        let usesSaved = configured && !saved.isEmpty
        let drifted = model.scheduleSourcesDrifted
        let syncDisabled = model.isRunning || model.binaryURL == nil
            || model.isCheckingSchedulePreflight || defaults.isEmpty

        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                Text("总结来源")
                    .font(DS.Typo.rowTitle)
                Text(usesSaved
                     ? "定时任务实际保存的来源，空来源自动跳过"
                     : "首次保存将使用「常用设置」的默认来源，空来源自动跳过")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                Button("调整默认来源") { model.section = .settings }
                    .buttonStyle(.pressable)
                    .help("前往「设置 → 常用设置」修改默认来源")
            }

            if usesSaved {
                HStack(alignment: .firstTextBaseline, spacing: DS.Space.sm) {
                    Text("定时任务来源")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .frame(width: 100, alignment: .leading)
                    sourceChips(saved)
                }
                HStack(alignment: .firstTextBaseline, spacing: DS.Space.sm) {
                    Text("常用设置默认来源")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .frame(width: 100, alignment: .leading)
                    if defaults.isEmpty {
                        Text("未选择（可在「设置 → 常用设置」选择）")
                            .font(DS.Typo.caption)
                            .foregroundStyle(DS.StatusColor.warn)
                    } else {
                        Text(defaults.map(\.title).joined(separator: "、"))
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            } else if configured {
                VStack(alignment: .leading, spacing: DS.Space.sm) {
                    Label("已保存的定时任务来源为空（配置异常），保存时将回退为「常用设置」的默认来源。",
                          systemImage: "exclamationmark.triangle")
                        .font(DS.Typo.caption)
                        .foregroundStyle(DS.StatusColor.warn)
                        .fixedSize(horizontal: false, vertical: true)
                    if defaults.isEmpty {
                        Text("常用设置尚未选择默认来源，请先在「设置 → 常用设置」选择至少一个来源。")
                            .font(DS.Typo.caption)
                            .foregroundStyle(DS.StatusColor.warn)
                    } else {
                        sourceChips(defaults)
                    }
                }
            } else if defaults.isEmpty {
                Text("常用设置尚未选择默认来源，请先在「设置 → 常用设置」选择至少一个来源。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(DS.StatusColor.warn)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                sourceChips(defaults)
            }

            if drifted {
                HStack(alignment: .center, spacing: DS.Space.sm) {
                    Label("独立来源（与常用设置默认来源不同）", systemImage: "arrow.triangle.branch")
                        .font(DS.Typo.caption)
                        .foregroundStyle(DS.StatusColor.warn)
                    Spacer(minLength: DS.Space.sm)
                    Button("同步为默认来源") {
                        model.syncScheduleSourcesToDefaults()
                    }
                    .buttonStyle(.pressable)
                    .disabled(syncDisabled)
                    .help(defaults.isEmpty
                          ? "先在「设置 → 常用设置」选择默认来源"
                          : "确认后把定时任务来源更新为当前默认来源并立即保存")
                }
            }
        }
        .alert(
            model.scheduleSyncConfirmation?.alertTitle ?? String(localized: "同步为默认来源？", bundle: AppLanguage.currentBundle),
            isPresented: Binding(
                get: { model.scheduleSyncConfirmation != nil },
                set: { presented in
                    if !presented { model.cancelScheduleSourcesSyncToDefaults() }
                }
            )
        ) {
            Button("取消", role: .cancel) { model.cancelScheduleSourcesSyncToDefaults() }
            Button(model.scheduleSyncConfirmation?.confirmLabel ?? String(localized: "同步并保存", bundle: AppLanguage.currentBundle)) {
                model.confirmScheduleSourcesSyncToDefaults()
            }
        } message: {
            Text(model.scheduleSyncConfirmation?.message ?? "")
        }
    }

    private func sourceChips(_ sources: [AgentSource]) -> some View {
        HStack(spacing: DS.Space.xs) {
            ForEach(sources) { source in
                Text(source.title)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(.primary)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .fill(Color.primary.opacity(0.055))
                    }
                    .overlay {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .strokeBorder(Color.primary.opacity(0.07))
                    }
            }
        }
    }

    // MARK: - 底部动作栏

    private var footerActions: some View {
        HStack(spacing: DS.Space.sm) {
            footerHint
            Spacer(minLength: DS.Space.sm)

            if model.scheduleHasUnsavedChanges {
                Button("撤销修改") { model.discardScheduleDraft() }
                    .buttonStyle(.pressable)
                    .disabled(model.isRunning)
            }

            if model.scheduleState.isActive {
                Button("停用") { model.disableSchedule() }
                    .buttonStyle(.pressable)
                    .disabled(unavailable)
                    .help("暂停系统定时调度，保留当前配置")
            }

            Button(primaryButtonTitle) {
                performPrimaryAction()
            }
            .buttonStyle(.pressableProminent)
            .disabled(primaryButtonDisabled)
            .help(primaryButtonHelp)
        }
    }

    @ViewBuilder
    private var footerHint: some View {
        if model.isCheckingSchedulePreflight {
            HStack(spacing: DS.Space.xs) {
                ProgressView().controlSize(.small)
                Text("正在检查启用前配置…")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        } else if model.isRunningSchedule {
            HStack(spacing: DS.Space.xs) {
                ProgressView().controlSize(.small)
                Text(model.runningTask ?? String(localized: "正在处理…", bundle: AppLanguage.currentBundle))
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        } else {
            Text(model.scheduleTarget == ScheduleCLI.yesterday
                 ? "当前计划：每天 \(normalizedDraftTime) 总结前一天对话"
                 : "当前计划：每天 \(normalizedDraftTime) 总结当天对话")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .monospacedDigit()
        }
    }

    private var primaryButtonTitle: String {
        let state = model.scheduleState
        if !state.configured { return String(localized: "启用定时任务", bundle: AppLanguage.currentBundle) }
        if !state.enabled {
            return model.scheduleHasUnsavedChanges ? String(localized: "保存并启用", bundle: AppLanguage.currentBundle) : String(localized: "重新启用", bundle: AppLanguage.currentBundle)
        }
        if !state.installed { return String(localized: "重新注册调度", bundle: AppLanguage.currentBundle) }
        return model.scheduleHasUnsavedChanges ? String(localized: "保存修改", bundle: AppLanguage.currentBundle) : String(localized: "已保存", bundle: AppLanguage.currentBundle)
    }

    private var primaryButtonDisabled: Bool {
        if unavailable || !scheduleTimeValid { return true }
        let state = model.scheduleState
        if state.isActive && !model.scheduleHasUnsavedChanges { return true }
        return false
    }

    private var primaryButtonHelp: String {
        let state = model.scheduleState
        if !state.configured { return String(localized: "写入定时任务配置并注册到系统调度", bundle: AppLanguage.currentBundle) }
        if !state.enabled && !model.scheduleHasUnsavedChanges { return String(localized: "重新注册系统定时调度", bundle: AppLanguage.currentBundle) }
        if !state.installed { return String(localized: "把当前配置重新注册到系统调度", bundle: AppLanguage.currentBundle) }
        if model.scheduleHasUnsavedChanges { return String(localized: "保存修改并更新系统定时调度", bundle: AppLanguage.currentBundle) }
        return String(localized: "当前配置已与系统调度同步", bundle: AppLanguage.currentBundle)
    }

    private func performPrimaryAction() {
        let state = model.scheduleState
        if state.configured && !state.enabled && !model.scheduleHasUnsavedChanges {
            model.enableSchedule()
        } else {
            model.saveSchedule()
        }
    }

    // MARK: - 辅助

    private var normalizedDraftTime: String {
        ScheduleCLI.normalizeTime(model.scheduleTime) ?? model.scheduleTime
    }

    private var scheduleTimeValid: Bool {
        ScheduleCLI.normalizeTime(model.scheduleTime) != nil
    }

    private func section<Content: View>(
        _ title: String,
        subtitle: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(alignment: .firstTextBaseline, spacing: DS.Space.sm) {
                Text(title).font(DS.Typo.rowTitle)
                Text(subtitle).font(DS.Typo.caption).foregroundStyle(.secondary)
            }
            content()
        }
    }
}

/// 大号时钟选择器：直观展示 `HH : MM`，支持点击弹出时分网格/直输精确时间，以及左右上下微调。
private struct ScheduleTimePicker: View {
    @Binding var time: String
    @State private var showingPopover = false
    @State private var manualInput = ""

    private var parsed: (hour: Int, minute: Int) {
        ScheduleCLI.parseTime(time) ?? (23, 30)
    }

    var body: some View {
        HStack(spacing: DS.Space.xs) {
            stepperColumn(
                value: String(format: "%02d", parsed.hour),
                label: String(localized: "小时", bundle: AppLanguage.currentBundle),
                onIncrement: { update(hour: (parsed.hour + 1) % 24, minute: parsed.minute) },
                onDecrement: { update(hour: (parsed.hour + 23) % 24, minute: parsed.minute) }
            )

            Text(":")
                .font(.system(size: 24, weight: .semibold).monospacedDigit())
                .foregroundStyle(.secondary)
                .padding(.bottom, 2)

            stepperColumn(
                value: String(format: "%02d", parsed.minute),
                label: String(localized: "分钟", bundle: AppLanguage.currentBundle),
                onIncrement: { stepMinute(by: 5) },
                onDecrement: { stepMinute(by: -5) }
            )
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color.accentColor.opacity(0.10))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.accentColor.opacity(0.28))
        }
        .popover(isPresented: $showingPopover, arrowEdge: .bottom) {
            timePopover
        }
    }

    private func stepperColumn(
        value: String,
        label: String,
        onIncrement: @escaping () -> Void,
        onDecrement: @escaping () -> Void
    ) -> some View {
        HStack(spacing: 4) {
            Button {
                manualInput = ScheduleCLI.formatTime(hour: parsed.hour, minute: parsed.minute)
                showingPopover = true
            } label: {
                Text(value)
                    .font(.system(size: 28, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.primary)
                    .frame(minWidth: 42)
                    .padding(.vertical, 2)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("点击选择或输入精确时间（\(label)）")
            .accessibilityLabel("定时任务\(label)：\(value)")

            VStack(spacing: 2) {
                stepArrow("chevron.up", help: String(localized: "增加\(label)", bundle: AppLanguage.currentBundle), action: onIncrement)
                stepArrow("chevron.down", help: String(localized: "减少\(label)", bundle: AppLanguage.currentBundle), action: onDecrement)
            }
        }
    }

    private func stepArrow(_ symbol: String, help: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 9.5, weight: .bold))
                .foregroundStyle(.secondary)
                .frame(width: 20, height: 15)
                .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(help)
    }

    private var timePopover: some View {
        let minutePresets = stride(from: 0, through: 55, by: 5).map { $0 }
        let inputValid = ScheduleCLI.normalizeTime(manualInput) != nil

        return VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                TextField("HH:MM", text: $manualInput)
                    .font(.system(size: 16, weight: .medium).monospacedDigit())
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 96)
                    .onSubmit { applyManualInput() }
                Button("应用") { applyManualInput() }
                    .buttonStyle(.pressableProminent)
                    .disabled(!inputValid)
                Spacer(minLength: 0)
                Text("24 小时制")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }

            Divider().opacity(0.45)

            HStack(alignment: .top, spacing: DS.Space.lg) {
                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    Text("小时").font(DS.Typo.caption).foregroundStyle(.secondary)
                    LazyVGrid(columns: Array(repeating: GridItem(.fixed(34), spacing: 4), count: 6), spacing: 4) {
                        ForEach(0..<24, id: \.self) { hour in
                            gridCell(
                                text: String(format: "%02d", hour),
                                selected: parsed.hour == hour
                            ) {
                                update(hour: hour, minute: parsed.minute)
                            }
                        }
                    }
                }

                Divider().opacity(0.4)

                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    Text("分钟").font(DS.Typo.caption).foregroundStyle(.secondary)
                    LazyVGrid(columns: Array(repeating: GridItem(.fixed(34), spacing: 4), count: 3), spacing: 4) {
                        ForEach(minutePresets, id: \.self) { minute in
                            gridCell(
                                text: String(format: "%02d", minute),
                                selected: parsed.minute == minute
                            ) {
                                update(hour: parsed.hour, minute: minute)
                            }
                        }
                    }
                }
            }
        }
        .padding(DS.Space.md)
    }

    private func gridCell(text: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(text)
                .font(.system(size: 12.5, weight: selected ? .semibold : .regular).monospacedDigit())
                .foregroundStyle(selected ? Color.white : Color.primary)
                .frame(width: 34, height: 26)
                .background {
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(selected ? Color.accentColor : Color.primary.opacity(0.05))
                }
        }
        .buttonStyle(.plain)
    }

    private func stepMinute(by delta: Int) {
        let total = (parsed.hour * 60 + parsed.minute + delta + 1440) % 1440
        update(hour: total / 60, minute: total % 60)
    }

    private func update(hour: Int, minute: Int) {
        let formatted = ScheduleCLI.formatTime(hour: hour, minute: minute)
        time = formatted
        manualInput = formatted
    }

    private func applyManualInput() {
        guard let normalized = ScheduleCLI.normalizeTime(manualInput) else { return }
        time = normalized
        manualInput = normalized
        showingPopover = false
    }
}

private struct PresetTimeButton: View {
    let title: String
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .font(.system(size: 12, weight: selected ? .semibold : .medium).monospacedDigit())
            .foregroundStyle(selected ? Color.accentColor : (hovering ? Color.primary : Color.secondary))
            .padding(.horizontal, 10)
            .padding(.vertical, 5.5)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .fill(selected ? Color.accentColor.opacity(0.15) : Color.primary.opacity(hovering ? 0.085 : 0.05))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .strokeBorder(selected ? Color.accentColor.opacity(0.45) : Color.primary.opacity(hovering ? 0.14 : 0.06))
            }
            .contentShape(Rectangle())
            .onHover { hovering = $0 }
            .animation(.easeOut(duration: 0.12), value: hovering)
    }
}

private struct TargetOptionCard: View {
    let symbol: String
    let title: String
    let subtitle: String
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(alignment: .top, spacing: DS.Space.md) {
                Image(systemName: symbol)
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(selected ? Color.accentColor : Color.secondary)
                    .frame(width: 30, height: 30)
                    .background(
                        (selected ? Color.accentColor.opacity(0.16) : Color.primary.opacity(0.055)),
                        in: RoundedRectangle(cornerRadius: 8, style: .continuous)
                    )

                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: DS.Space.xs) {
                        Text(title)
                            .font(DS.Typo.rowTitle)
                            .foregroundStyle(.primary)
                        Spacer(minLength: 0)
                        Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                            .font(.system(size: 14))
                            .foregroundStyle(selected ? Color.accentColor : Color.secondary.opacity(0.45))
                    }
                    Text(subtitle)
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .lineSpacing(1.5)
                }
            }
            .padding(DS.Space.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .fill(selected ? Color.accentColor.opacity(0.10) : Color.primary.opacity(hovering ? 0.055 : 0.03))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .strokeBorder(
                        selected ? Color.accentColor.opacity(0.55) : Color.primary.opacity(hovering ? 0.16 : 0.08),
                        lineWidth: selected ? 1.2 : 1
                    )
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

private func scheduleBadgeInfo(state: ScheduleState, dirty: Bool) -> (color: Color, text: String, tintText: Bool) {
    if state.error != nil { return (DS.StatusColor.fail, String(localized: "读取失败", bundle: AppLanguage.currentBundle), true) }
    if !state.configured { return (DS.StatusColor.idle, String(localized: "未配置", bundle: AppLanguage.currentBundle), false) }
    if !state.enabled { return (DS.StatusColor.idle, String(localized: "已停用", bundle: AppLanguage.currentBundle), false) }
    if !state.installed { return (DS.StatusColor.warn, String(localized: "调度未注册", bundle: AppLanguage.currentBundle), true) }
    if dirty { return (DS.StatusColor.warn, String(localized: "未保存", bundle: AppLanguage.currentBundle), true) }
    return (DS.StatusColor.ok, String(localized: "已启用", bundle: AppLanguage.currentBundle), true)
}
