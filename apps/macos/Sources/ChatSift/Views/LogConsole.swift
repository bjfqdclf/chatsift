import SwiftUI

/// 日志来源：普通命令、图谱服务、uv 安装动作各用一条流，互不串台。
enum LogConsoleSource {
    case run
    case wiki
    case cli
}

struct LogConsole: View {
    @EnvironmentObject private var model: AppModel
    var minHeight: CGFloat = 160
    var title: String = String(localized: "运行日志", bundle: AppLanguage.currentBundle)
    /// 活动页自己有一张进度卡，避免重复渲染。
    var showsProgress = true
    var source: LogConsoleSource = .run

    private var entries: [LogEntry] {
        switch source {
        case .run: model.logs
        case .wiki: model.wikiLogs
        case .cli: model.cliLogs
        }
    }

    /// 只有真的有子进程在跑时才给「中断」，否则按钮会点不动。
    private var isRunning: Bool {
        switch source {
        case .run: model.isRunning
        case .cli: model.isCLIRunning
        case .wiki: false
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            if showsProgress, let progress = model.progress {
                Divider().opacity(0.35)
                TaskProgressStrip(progress: progress)
                    .transition(.opacity)
            }
            if source == .run, let notice = model.secretWarningNotice, let caption = notice.caption() {
                Divider().opacity(0.35)
                Text(caption)
                    .font(DS.Typo.caption)
                    .foregroundStyle(model.secretWarningIsRedacted ? Color.secondary : DS.StatusColor.warn)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, DS.Space.md)
                    .padding(.vertical, DS.Space.sm)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityLabel(notice.accessibilityLabel() ?? caption)
            }
            Divider().opacity(0.4)
            console
        }
        .frame(minHeight: minHeight)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color(nsColor: .textBackgroundColor).opacity(0.55))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.045))
        }
        .clipShape(RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous))
        .animation(.easeOut(duration: 0.15), value: model.progress == nil)
    }

    private var header: some View {
        HStack(spacing: DS.Space.sm) {
            Text(title)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            if !entries.isEmpty {
                Text("\(entries.count)")
                    .font(DS.Typo.caption)
                    .monospacedDigit()
                    .foregroundStyle(.tertiary)
            }
            Spacer(minLength: DS.Space.sm)
            if isRunning {
                Button {
                    if source == .cli { model.cancelCLI() } else { model.cancel() }
                } label: {
                    Label(source == .cli ? "中断" : (model.isCancelling ? "中断中…" : "中断"),
                          systemImage: "stop.circle")
                }
                .buttonStyle(.pressable)
                .disabled(model.isCancelling)
                .help(source == .cli ? "中断正在跑的 uv 命令" : "中断当前任务（⌘.）：先 SIGINT 整棵进程树，不退出再升级")
            }
            CopyButton(help: String(localized: "复制全部", bundle: AppLanguage.currentBundle), disabled: entries.isEmpty) {
                copyAll()
            }
            Button {
                switch source {
                case .run: model.clearLogs()
                case .wiki: model.clearWikiLogs()
                case .cli: model.clearCLILogs()
                }
            } label: {
                Image(systemName: "trash")
                    .frame(width: 14, height: 14)
            }
            .buttonStyle(.pressable)
            .disabled(entries.isEmpty)
            .help("清空")
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
    }

    private var console: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 1) {
                    if entries.isEmpty {
                        Text("还没有输出")
                            .font(DS.Typo.mono)
                            .foregroundStyle(.tertiary)
                            .padding(.horizontal, DS.Space.md)
                            .padding(.vertical, DS.Space.md)
                    }
                    ForEach(entries) { entry in
                        LogRow(entry: entry)
                            .id(entry.id)
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, DS.Space.md)
                .padding(.vertical, DS.Space.sm)
            }
            .onAppear { proxy.scrollTo("bottom", anchor: .bottom) }
            .onChange(of: entries.last?.id) {
                proxy.scrollTo("bottom", anchor: .bottom)
            }
        }
    }

    private func copyAll() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(entries.map(\.text).joined(separator: "\n"), forType: .string)
    }
}

/// 进度条：阶段用小圆点串起来，右边是已用时间；不做假百分比。
struct TaskProgressStrip: View {
    @EnvironmentObject private var model: AppModel
    let progress: TaskProgress

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                ProgressView()
                    .controlSize(.small)
                    .scaleEffect(0.9)
                Text(progress.title)
                    .font(DS.Typo.rowTitle)
                    .lineLimit(1)
                Spacer(minLength: DS.Space.sm)
                TimelineView(.periodic(from: progress.startedAt, by: 0.5)) { context in
                    Text(Self.elapsed(from: progress.startedAt, to: context.date))
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }

            if !progress.steps.isEmpty {
                HStack(spacing: DS.Space.xs) {
                    ForEach(Array(progress.steps.enumerated()), id: \.offset) { index, step in
                        Text(step)
                            .font(.system(size: 10.5, weight: index == progress.stepIndex ? .semibold : .regular))
                            .foregroundStyle(color(for: index))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2.5)
                            .background {
                                Capsule().fill(background(for: index))
                            }
                        if index < progress.steps.count - 1 {
                            Rectangle()
                                .fill(Color.primary.opacity(0.08))
                                .frame(width: 10, height: 1)
                        }
                    }
                    Spacer(minLength: 0)
                }
            }

            if !progress.detail.isEmpty {
                Text(progress.detail)
                    .font(DS.Typo.mono)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
    }

    private func color(for index: Int) -> Color {
        if index < progress.stepIndex { return .secondary }
        if index == progress.stepIndex { return .white }
        return .secondary.opacity(0.55)
    }

    private func background(for index: Int) -> Color {
        if index == progress.stepIndex { return Color.accentColor }
        if index < progress.stepIndex { return Color.primary.opacity(0.07) }
        return Color.primary.opacity(0.035)
    }

    static func elapsed(from start: Date, to now: Date) -> String {
        let seconds = max(0, Int(now.timeIntervalSince(start)))
        if seconds < 60 { return "\(seconds)s" }
        return String(format: "%d:%02d", seconds / 60, seconds % 60)
    }
}

private struct LogRow: View {
    let entry: LogEntry

    var body: some View {
        Text(entry.text)
            .font(DS.Typo.mono)
            .foregroundStyle(color)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .lineSpacing(1.5)
    }

    private var color: Color {
        switch entry.kind {
        case .command: .accentColor
        case .success: .green
        case .failure: .red
        case .notice: .orange
        case .output: .primary
        }
    }
}
