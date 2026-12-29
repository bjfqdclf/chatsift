import SwiftUI

/// 活动页分段：运行记录 / 模型用量。
enum ActivityTab: String, CaseIterable, Identifiable {
    case runs
    case usage

    var id: String { rawValue }

    var title: String {
        switch self {
        case .runs: String(localized: "运行记录", bundle: AppLanguage.currentBundle)
        case .usage: String(localized: "模型用量", bundle: AppLanguage.currentBundle)
        }
    }

    var symbol: String {
        switch self {
        case .runs: "waveform.path.ecg"
        case .usage: "chart.bar.xaxis"
        }
    }
}

/// 活动页：当前任务的进度与中断、完整日志、最近运行记录与模型用量。
struct ActivityView: View {
    @EnvironmentObject private var model: AppModel
    @State private var selectedRun: RunRecord.ID?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                CapsuleTabPicker(
                    selection: $model.activityTab,
                    options: ActivityTab.allCases,
                    accessibilityLabel: String(localized: "活动页内容", bundle: AppLanguage.currentBundle),
                    title: \.title,
                    symbol: \.symbol,
                    dotColor: { tab in
                        tab == .runs && model.isRunning && model.activityTab != .runs ? Color.accentColor : nil
                    }
                )

                switch model.activityTab {
                case .runs:
                    runsContent
                case .usage:
                    ModelUsageView(store: model.modelUsageStore)
                        .environmentObject(model)
                }
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.xl)
            // 与总结 / 总览一致：限宽后居中，不要把余量全堆在右边。
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder
    private var runsContent: some View {
        if let progress = model.progress {
            currentTask(progress)
        } else {
            idleHeader
        }
        LogConsole(minHeight: 280, showsProgress: false)
            .frame(minHeight: 280, maxHeight: 380)
        historySection
    }

    private var idleHeader: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("当前没有任务")
                    .font(DS.Typo.display(20))
                    .tracking(-0.4)
                Text("总结、汇总、编译、体检都会在这里显示进度，随时可以中断。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: DS.Space.lg)
            Button {
                model.section = .summarize
            } label: {
                Label("去总结页", systemImage: "arrow.right")
            }
            .buttonStyle(.pressable)
        }
    }

    private func currentTask(_ progress: TaskProgress) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            TaskProgressStrip(progress: progress)

            HStack(spacing: DS.Space.sm) {
                Button {
                    model.cancel()
                } label: {
                    Label(model.isCancelling ? "中断中…" : "中断任务", systemImage: "stop.fill")
                }
                .buttonStyle(.pressableProminent)
                .keyboardShortcut(".", modifiers: .command)
                .disabled(model.isCancelling)

                Text("先 SIGINT 整棵进程树（含 agent），2.5 秒不退升级 SIGTERM，再 5 秒 SIGKILL")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                Spacer(minLength: 0)
            }
        }
        .cardSurface()
    }

    private var historySection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader(String(localized: "最近运行", bundle: AppLanguage.currentBundle), symbol: "clock.arrow.circlepath", trailing: selectedRun == nil ? nil : AnyView(
                Button {
                    selectedRun = nil
                } label: {
                    Text("收起")
                }
                .buttonStyle(.pressable)
            ))

            if model.history.isEmpty {
                EmptyState(title: String(localized: "还没有运行记录", bundle: AppLanguage.currentBundle), detail: String(localized: "跑一次总结或体检，这里会留下耗时和结果。", bundle: AppLanguage.currentBundle))
                    .cardSurface()
            } else {
                VStack(spacing: 0) {
                    ForEach(model.history) { record in
                        historyRow(record)
                        if let tail = tail(for: record), !tail.isEmpty {
                            VStack(alignment: .leading, spacing: 2) {
                                ForEach(Array(tail.suffix(8).enumerated()), id: \.offset) { _, line in
                                    Text(line)
                                        .font(DS.Typo.mono)
                                        .foregroundStyle(.secondary)
                                        .textSelection(.enabled)
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(DS.Space.sm)
                            .background(
                                Color(nsColor: .textBackgroundColor).opacity(0.45),
                                in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            )
                            .padding(.horizontal, DS.Space.sm)
                            .padding(.bottom, DS.Space.sm)
                        }
                        if record.id != model.history.last?.id {
                            Divider().padding(.leading, 26).opacity(0.35)
                        }
                    }
                }
                .cardSurface(padding: DS.Space.sm)
            }
        }
    }

    private func historyRow(_ record: RunRecord) -> some View {
        let expanded = selectedRun == record.id
        let expandable = !record.tail.isEmpty
        return Button {
            guard expandable else { return }
            selectedRun = expanded ? nil : record.id
        } label: {
            HStack(spacing: DS.Space.md) {
                let status = ExitStatusPresentation.describe(code: record.exitCode, cancelled: record.cancelled)
                StatusDot(color: StatusTone(status.tone).color, size: 6)
                    .frame(width: 12)
                Text(record.title)
                    .font(DS.Typo.rowTitle)
                    .lineLimit(1)
                Spacer(minLength: DS.Space.sm)
                Text(Self.time.string(from: record.startedAt))
                    .font(DS.Typo.mono)
                    .foregroundStyle(.tertiary)
                Text(Self.duration(record.duration))
                    .font(DS.Typo.mono)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                    .frame(width: 46, alignment: .trailing)
                StatusPill(text: record.statusText, tone: StatusTone(ExitStatusPresentation.describe(code: record.exitCode, cancelled: record.cancelled).tone))
                    .frame(width: 104, alignment: .trailing)
                Image(systemName: expanded ? "chevron.down" : "chevron.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.tertiary)
                    .frame(width: 12)
                    .opacity(expandable ? 1 : 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .hoverRow()
        .help(expandable ? (expanded ? "收起输出摘要" : "点击展开输出摘要") : "")
    }

    private func tail(for record: RunRecord) -> [String]? {
        guard selectedRun == record.id else { return nil }
        return record.tail
    }

    private static let time: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = SiftDate.shanghai
        formatter.dateFormat = "MM-dd HH:mm"
        return formatter
    }()

    private static func duration(_ seconds: TimeInterval) -> String {
        let value = max(0, Int(seconds))
        if value < 60 { return "\(value)s" }
        return String(format: "%d:%02d", value / 60, value % 60)
    }
}
