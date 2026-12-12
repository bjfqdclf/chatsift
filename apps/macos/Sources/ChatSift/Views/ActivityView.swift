import SwiftUI

/// 活动页：当前任务的进度与中断、完整日志、最近运行记录。
struct ActivityView: View {
    @EnvironmentObject private var model: AppModel
    @State private var selectedRun: RunRecord.ID?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            if let progress = model.progress {
                currentTask(progress)
            } else {
                idleHeader
            }

            LogConsole(minHeight: 280, showsProgress: false)

            historySection
        }
        .padding(.horizontal, DS.Space.xl)
        .padding(.vertical, DS.Space.xl)
        .frame(maxWidth: 860, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .topLeading)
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
                model.summarizeToday()
            } label: {
                Label("总结今天", systemImage: "sparkles")
            }
            .buttonStyle(.pressableProminent)
            .disabled(model.binaryURL == nil)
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
            CardHeader("最近运行", symbol: "clock.arrow.circlepath", trailing: model.history.isEmpty ? nil : AnyView(
                Button {
                    selectedRun = nil
                } label: {
                    Text("收起")
                }
                .buttonStyle(.pressable)
            ))

            if model.history.isEmpty {
                EmptyState(title: "还没有运行记录", detail: "跑一次总结或体检，这里会留下耗时和退出码。")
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
                                        .foregroundStyle(.tertiary)
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                }
                            }
                            .padding(.horizontal, DS.Space.md)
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
        Button {
            selectedRun = selectedRun == record.id ? nil : record.id
        } label: {
            HStack(spacing: DS.Space.md) {
                StatusDot(color: record.succeeded ? DS.StatusColor.ok : DS.StatusColor.fail, size: 6)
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
                Text(record.statusText)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .frame(width: 62, alignment: .trailing)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .hoverRow()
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
