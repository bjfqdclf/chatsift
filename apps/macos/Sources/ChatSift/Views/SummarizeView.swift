import SwiftUI

struct SummarizeView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                dateHeader
                setupCard
                pipelineCard
                plannedCommands
                LogConsole(minHeight: 220)
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.xl)
            .frame(maxWidth: 820, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    // MARK: - 日期（第一步选）

    private var dateHeader: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            Text("日期")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
                .tracking(0.2)

            HStack(alignment: .center, spacing: DS.Space.md) {
                DatePicker("", selection: $model.summarizeDate, displayedComponents: .date)
                    .labelsHidden()
                    .datePickerStyle(.compact)
                Text(SiftDate.day(for: model.summarizeDate))
                    .font(DS.Typo.display(24))
                    .tracking(-0.6)
                    .monospacedDigit()
                Spacer(minLength: DS.Space.md)
                Button("昨天") { model.summarizeDate = SiftDate.offset(-1) }
                    .buttonStyle(.pressable)
                Button("今天") { model.summarizeDate = Date() }
                    .buttonStyle(.pressable)
                    .disabled(SiftDate.day(for: model.summarizeDate) == SiftDate.today)
            }

            Text(dayStatus)
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
        }
    }

    private var dayStatus: String {
        let day = SiftDate.day(for: model.summarizeDate)
        guard day == model.snapshot.today else {
            return "这一步会覆盖该日期已有的同名笔记。"
        }
        let done = AgentSource.allCases.filter { model.snapshot.todayNote($0) != nil }
        if done.isEmpty { return "今天还没有笔记，选好来源就能开始。" }
        return "今天已完成 \(done.count)/\(AgentSource.allCases.count) 个来源：" + done.map(\.title).joined(separator: "、")
    }

    // MARK: - 来源与模型

    private var setupCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                Text("来源")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                Text("\(model.summarizeSelection.count)/\(AgentSource.allCases.count)")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .monospacedDigit()
                Spacer(minLength: DS.Space.sm)
                Button(allSelected ? "清空" : "全选") {
                    model.setAllSources(selected: !allSelected)
                }
                .buttonStyle(.pressable)
            }

            HStack(spacing: DS.Space.sm) {
                ForEach(AgentSource.allCases) { source in
                    SourceChip(
                        source: source,
                        selected: model.summarizeSelection.contains(source)
                    ) {
                        model.toggleSummarySource(source)
                    }
                }
                Spacer(minLength: 0)
            }

            if model.summarizeSelection.isEmpty {
                Text("至少选一个来源，否则「总结」这一步不会执行。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(DS.StatusColor.warn)
            }

            Divider().opacity(0.4)

            HStack(alignment: .firstTextBaseline, spacing: DS.Space.md) {
                Text("模型")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .frame(width: 44, alignment: .leading)
                TextField("留空用 agent 默认，例如 sonnet / gpt-5.6-sol", text: $model.summarizeModel)
                    .textFieldStyle(.roundedBorder)
                    .frame(maxWidth: 340)
                Spacer(minLength: 0)
            }
        }
        .cardSurface(padding: DS.Space.lg)
    }

    private var allSelected: Bool {
        model.summarizeSelection.count == AgentSource.allCases.count
    }

    // MARK: - 流水线

    private var pipelineCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("流水线", symbol: "arrow.triangle.branch", trailing: AnyView(queueBadge))

            VStack(spacing: 0) {
                ForEach(Array(PipelineStep.allCases.enumerated()), id: \.element.id) { offset, step in
                    StepRow(step: step)
                    if offset < PipelineStep.allCases.count - 1 {
                        Divider().padding(.leading, DS.Space.lg).opacity(0.35)
                    }
                }
            }
            .cardSurface(padding: DS.Space.xs)

            actionRow
        }
    }

    @ViewBuilder
    private var queueBadge: some View {
        if let queue = model.queueStatus {
            HStack(spacing: DS.Space.xs) {
                ProgressView().controlSize(.mini)
                Text(queue.label)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
        }
    }

    private var actionRow: some View {
        HStack(spacing: DS.Space.sm) {
            Button {
                model.runPipeline(PipelineStep.allCases)
            } label: {
                Label("一键跑完三步", systemImage: "play.fill")
            }
            .buttonStyle(.pressableProminent)
            .keyboardShortcut(.return, modifiers: .command)
            .disabled(model.isRunning || model.binaryURL == nil || model.summarizeSelection.isEmpty)

            Button {
                model.cancel()
            } label: {
                Label(model.isCancelling ? "中断中…" : "中断", systemImage: "stop.fill")
            }
            .buttonStyle(.pressable)
            .disabled(!model.isRunning || model.isCancelling)

            Spacer(minLength: DS.Space.sm)

            if !model.isRunning, let exit = model.lastExit {
                HStack(spacing: DS.Space.xs) {
                    StatusDot(color: exit == 0 ? DS.StatusColor.ok : DS.StatusColor.fail, size: 6)
                    Text(exit == 0 ? "上次成功" : "上次退出码 \(exit)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                }
                .transition(.opacity)
                .animation(DS.Motion.state(reduceMotion), value: exit)
            }
        }
    }

    // MARK: - 等价命令

    private var plannedCommands: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                Text("一键会依次执行")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                Spacer(minLength: 0)
                Button("活动页看日志") { model.section = .activity }
                    .buttonStyle(.pressable)
            }
            Text(plannedText)
                .font(DS.Typo.mono)
                .foregroundStyle(.tertiary)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var plannedText: String {
        var lines: [String] = []
        for step in PipelineStep.allCases {
            for command in model.plannedCommands(for: step, date: model.summarizeDate) {
                lines.append("sift " + command.arguments.joined(separator: " "))
            }
        }
        return lines.isEmpty ? "（先选来源）" : lines.joined(separator: "\n")
    }
}

// MARK: - 组件

/// 多选来源用胶囊开关：选中加勾、加深底色，不改变行高。
private struct SourceChip: View {
    let source: AgentSource
    let selected: Bool
    let action: () -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: DS.Space.xs) {
                Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(selected ? Color.accentColor : Color.secondary.opacity(0.5))
                Text(source.title)
                    .font(DS.Typo.rowTitle)
                    .foregroundStyle(selected ? Color.primary : Color.secondary)
            }
            .padding(.horizontal, DS.Space.md)
            .padding(.vertical, 5.5)
            .background {
                Capsule().fill(
                    selected
                        ? Color.accentColor.opacity(0.13)
                        : Color.primary.opacity(hovering ? 0.06 : 0.03)
                )
            }
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: selected)
        .animation(.easeOut(duration: 0.12), value: hovering)
    }
}

/// 单步：说清这一步做什么、写到哪里，右侧单独「运行」。
private struct StepRow: View {
    @EnvironmentObject private var model: AppModel
    let step: PipelineStep

    var body: some View {
        HStack(spacing: DS.Space.md) {
            Text("\(step.index)")
                .font(.system(size: 10, weight: .bold))
                .foregroundStyle(.secondary)
                .frame(width: 16, height: 16)
                .background { Circle().fill(Color.primary.opacity(0.07)) }

            Image(systemName: step.symbol)
                .font(.system(size: 11))
                .foregroundStyle(.tertiary)
                .frame(width: 16)

            VStack(alignment: .leading, spacing: 1) {
                Text(step.title)
                    .font(DS.Typo.rowTitle)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
            }

            Spacer(minLength: DS.Space.sm)

            Button("运行") {
                model.runPipeline([step])
            }
            .buttonStyle(.pressable)
            .disabled(model.isRunning || model.binaryURL == nil || !enabledNow)
            .help("只跑第 \(step.index) 步")
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
        .hoverRow()
    }

    private var enabledNow: Bool {
        step == .summarize ? !model.summarizeSelection.isEmpty : true
    }

    private var detail: String {
        switch step {
        case .summarize:
            let count = model.summarizeSelection.count
            return count == 0
                ? "还没选来源"
                : "\(count) 个来源，依次跑 → \(step.writesTo)"
        default:
            return "\(step.command) → \(step.writesTo)"
        }
    }
}
