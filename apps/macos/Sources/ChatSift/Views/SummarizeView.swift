import SwiftUI

struct SummarizeView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var showingCalendar = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                setupCard
                pipelineCard
                plannedCommands
            }
            .padding(DS.Space.xl)
            // 和总览 / CLI / 集成页一致：限宽但居中，再撑满让 ScrollView 铺满窗口。
            // 只写 `maxWidth: 820, alignment: .leading` 会让 ScrollView 自己也缩到 820，
            // 窗口宽时右边留一条空白、滚动条还悬在中间。
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            actionBar
        }
        .onChange(of: model.showsGuide) { _, shown in
            // 指引浮层打开时收掉月历，别让它浮在指引上面。
            if shown { showingCalendar = false }
        }
    }

    // MARK: - 日期与来源

    private var setupCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            dateSection
            Divider().opacity(0.55)
            sourceSection
        }
        .cardSurface()
    }

    private var dateSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("总结日期", symbol: "calendar")
            HStack(spacing: DS.Space.sm) {
                dayArrow(-1)
                Button {
                    showingCalendar = true
                } label: {
                    HStack(spacing: DS.Space.md) {
                        Text(selectedDay.replacingOccurrences(of: "-", with: "/"))
                            .font(DS.Typo.display(24))
                            .monospacedDigit()
                        Image(systemName: "chevron.down")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(.tint)
                    }
                    .padding(.horizontal, DS.Space.md)
                    .frame(height: 40)
                    .background(Color.accentColor.opacity(0.10), in: RoundedRectangle(cornerRadius: DS.Radius.control))
                }
                .buttonStyle(.plain)
                .help("打开月历选择总结日期")
                .popover(isPresented: $showingCalendar, arrowEdge: .bottom) {
                    SummaryCalendar(selection: model.summarizeDate) { date in
                        model.summarizeDate = date
                        showingCalendar = false
                    }
                }
                dayArrow(1)
                Spacer(minLength: 0)
                Button("昨天") { model.summarizeDate = SiftDate.offset(-1) }
                    .buttonStyle(.pressable)
                    .disabled(selectedDay == SiftDate.day(for: SiftDate.offset(-1)))
                Button("今天") { model.summarizeDate = Date() }
                    .buttonStyle(.pressable)
                    .disabled(selectedDay == SiftDate.today)
            }

            Label(dayStatus, systemImage: "info.circle")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func dayArrow(_ offset: Int) -> some View {
        let title = offset < 0 ? "前一天" : "后一天"
        return Button {
            model.summarizeDate = SiftDate.offset(offset, from: model.summarizeDate)
        } label: {
            Label(title, systemImage: offset < 0 ? "chevron.left" : "chevron.right")
                .labelStyle(.iconOnly)
                .frame(width: 14, height: 24)
        }
        .buttonStyle(.pressable)
        .help(title)
    }

    private var selectedDay: String { SiftDate.day(for: model.summarizeDate) }

    private var dayStatus: String {
        guard selectedDay == model.snapshot.today else {
            return "重新总结会覆盖所选日期和来源的同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。"
        }
        let done = AgentSource.allCases.filter { model.snapshot.todayNote($0) != nil }
        if done.isEmpty { return "今天还没有生成总结笔记（生成期间手改同名笔记会暂停写入；覆盖前自动备份）。" }
        let completed = "今天已生成 \(done.count)/\(AgentSource.allCases.count) 个来源的笔记。"
        let rewritesNote = done.contains { model.summarizeSelection.contains($0) }
        return rewritesNote
            ? completed + "重新总结会覆盖所选来源的同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。"
            : completed
    }

    private var sourceSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("对话来源", symbol: "bubble.left.and.bubble.right", trailing: AnyView(
                HStack(spacing: DS.Space.sm) {
                    if model.summarizeSelection != model.defaultSources {
                        Button("恢复默认") { model.summarizeSelection = model.defaultSources }
                    }
                    Button(allSelected ? "清空" : "全选") {
                        model.setAllSources(selected: !allSelected)
                    }
                }
                .buttonStyle(.pressable)
            ))

            LazyVGrid(columns: [GridItem(.adaptive(minimum: 145), spacing: DS.Space.sm)], spacing: DS.Space.sm) {
                ForEach(AgentSource.allCases) { source in
                    SourceChip(
                        source: source,
                        selected: model.summarizeSelection.contains(source)
                    ) {
                        model.toggleSummarySource(source)
                    }
                }
            }
        }
    }

    private var allSelected: Bool {
        model.summarizeSelection.count == AgentSource.allCases.count
    }

    // MARK: - 流水线

    private var pipelineCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("运行步骤", symbol: "arrow.triangle.branch")

            VStack(spacing: 0) {
                ForEach(Array(PipelineStep.allCases.enumerated()), id: \.element.id) { offset, step in
                    StepRow(step: step)
                    if offset < PipelineStep.allCases.count - 1 {
                        Divider().padding(.leading, 50).opacity(0.4)
                    }
                }
            }
            .cardSurface(padding: DS.Space.xs)
        }
    }

    private var actionBar: some View {
        VStack(spacing: 0) {
            Divider()
            HStack(spacing: DS.Space.md) {
                actionStatus
                Spacer(minLength: 0)

                if model.isRunning {
                    Button {
                        model.cancel()
                    } label: {
                        Label(model.isCancelling ? "中断中…" : "中断", systemImage: "stop.fill")
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.isCancelling)
                }

                Button {
                    model.runPipeline(PipelineStep.allCases)
                } label: {
                    Label("运行全部", systemImage: "play.fill")
                        .fixedSize()
                }
                .buttonStyle(.pressableProminent)
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(model.isRunning || model.binaryURL == nil || model.summarizeSelection.isEmpty)
                .help("依次运行总结、汇总和 Wiki 编译（⌘↩）")
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.md)
            // 和上面的卡片列同宽同位置，否则底栏内容会跑得比卡片更靠右。
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(.regularMaterial)
    }

    private var actionStatus: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            if model.isRunning {
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.mini)
                    Text(model.runningTask ?? "正在运行")
                        .font(DS.Typo.rowTitle)
                        .lineLimit(1)
                    if let queue = model.queueStatus {
                        Text("命令 \(queue.done)/\(queue.total)")
                            .monospacedDigit()
                            .fixedSize()
                    }
                }
            } else if model.binaryURL == nil {
                Button {
                    model.section = .settings
                } label: {
                    Label("未找到 sift · 前往设置", systemImage: "gearshape")
                }
                .buttonStyle(.pressable)
            } else if model.summarizeSelection.isEmpty {
                Label("选一个或多个来源后运行全部", systemImage: "info.circle")
            } else {
                HStack(spacing: DS.Space.sm) {
                    Label("\(selectedDay) · \(model.summarizeSelection.count) 个来源", systemImage: "calendar")
                    if let exit = model.lastExit {
                        StatusDot(color: exit == 0 ? DS.StatusColor.ok : DS.StatusColor.fail, size: 6)
                            .accessibilityHidden(true)
                        Text(exit == 0 ? "上次任务成功" : "上次退出码 \(exit)")
                    }
                }
                .monospacedDigit()
            }
        }
        .font(DS.Typo.caption)
        .foregroundStyle(.secondary)
        .lineLimit(1)
        .animation(DS.Motion.state(reduceMotion), value: model.lastExit)
    }

    // MARK: - 等价命令

    private var plannedCommands: some View {
        HStack(alignment: .top, spacing: DS.Space.sm) {
            DisclosureGroup {
                Text(plannedText)
                    .font(DS.Typo.mono)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.top, DS.Space.sm)
            } label: {
                Text("查看待执行命令")
                    .font(DS.Typo.rowTitle)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            Button {
                model.section = .activity
            } label: {
                Label("打开活动页", systemImage: "bolt.horizontal")
                    .fixedSize()
            }
            .buttonStyle(.pressable)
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

/// 翻月只改变浏览位置。点选日期时才修改任务。
private struct SummaryCalendar: View {
    let selection: Date
    let select: (Date) -> Void
    @State private var monthOffset = 0
    @State private var hovered: Date?

    private static let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        return calendar
    }()

    var body: some View {
        let calendar = Self.calendar
        let month = calendar.date(byAdding: .month, value: monthOffset, to: selection) ?? selection
        let first = calendar.dateInterval(of: .month, for: month)?.start ?? month
        let leading = calendar.component(.weekday, from: first) - 1
        let today = Date()
        VStack(spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                Text(verbatim: "\(calendar.component(.year, from: month))年\(calendar.component(.month, from: month))月")
                    .font(DS.Typo.display(21))
                Spacer()
                Button("今天") { select(today) }
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(.tint)
                monthArrow(-1)
                monthArrow(1)
            }
            .padding(.leading, DS.Space.md)
            Grid(horizontalSpacing: 0, verticalSpacing: 2) {
                GridRow {
                    ForEach(["日", "一", "二", "三", "四", "五", "六"], id: \.self) { weekday in
                        Text(weekday).font(.system(size: 14, weight: .medium))
                            .foregroundStyle(.secondary).frame(height: 30)
                    }
                }
                ForEach(0..<6, id: \.self) { row in
                    GridRow {
                        ForEach(0..<7, id: \.self) { column in
                            let index = row * 7 + column - leading
                            let date = SiftDate.offset(index, from: first)
                            dayButton(date, month: month, today: today)
                        }
                    }
                }
            }
        }
        .buttonStyle(.plain)
        .frame(width: 7 * 46)
        .padding(DS.Space.lg)
        .fixedSize()
    }

    private func monthArrow(_ offset: Int) -> some View {
        let title = offset < 0 ? "上个月" : "下个月"
        return Button { monthOffset += offset } label: {
            Label(title, systemImage: offset < 0 ? "chevron.left" : "chevron.right")
                .labelStyle(.iconOnly)
                .font(.system(size: 16, weight: .semibold))
                .frame(width: 36, height: 36)
                .contentShape(Rectangle())
        }
        .help(title)
    }

    private func dayButton(_ date: Date, month: Date, today: Date) -> some View {
        let calendar = Self.calendar
        let selected = calendar.isDate(date, inSameDayAs: selection)
        let current = calendar.isDate(date, inSameDayAs: today)
        let inMonth = calendar.isDate(date, equalTo: month, toGranularity: .month)
        return Button { select(date) } label: {
            Text(String(calendar.component(.day, from: date)))
                .font(.system(size: 17, weight: selected || current ? .bold : .medium))
                .monospacedDigit()
                .foregroundStyle(selected ? Color.white : current ? Color.accentColor : Color.primary)
                .opacity(inMonth || selected || current ? 1 : 0.42)
                .frame(width: 38, height: 38)
                .background(selected ? Color.accentColor : Color.primary.opacity(hovered == date ? 0.09 : 0), in: Circle())
                .frame(width: 46, height: 42)
                .contentShape(Rectangle())
        }
        .onHover { inside in
            if inside { hovered = date } else if hovered == date { hovered = nil }
        }
        .accessibilityLabel(SiftDate.day(for: date))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct SourceChip: View {
    let source: AgentSource
    let selected: Bool
    let action: () -> Void

    @State private var hovering = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Button(action: action) {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: source.symbol)
                    .foregroundStyle(selected ? Color.accentColor : .secondary)
                    .frame(width: 15)
                Text(source.title)
                    .lineLimit(1)
                Spacer(minLength: 0)
                Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                    .foregroundStyle(selected ? Color.accentColor : .secondary)
                    .accessibilityHidden(true)
            }
            .font(DS.Typo.rowTitle)
            .padding(.horizontal, DS.Space.sm)
            .frame(minHeight: 34)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.control)
                    .fill(selected ? Color.accentColor.opacity(0.13) : Color.primary.opacity(hovering ? 0.08 : 0.04))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control)
                    .strokeBorder(selected ? Color.accentColor.opacity(0.55) : Color.primary.opacity(0.08))
                    .allowsHitTesting(false)
            }
            .contentShape(RoundedRectangle(cornerRadius: DS.Radius.control))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(source.title)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .onHover { hovering = $0 }
        .animation(DS.Motion.state(reduceMotion), value: selected)
    }
}

/// 单步：说清这一步做什么、写到哪里，右侧单独「运行」。
private struct StepRow: View {
    @EnvironmentObject private var model: AppModel
    let step: PipelineStep

    var body: some View {
        HStack(spacing: DS.Space.md) {
            Image(systemName: step.symbol)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(Color.accentColor)
                .frame(width: 30, height: 30)
                .background(Color.accentColor.opacity(0.10), in: RoundedRectangle(cornerRadius: DS.Radius.control))
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                Text("\(step.index). \(step.title)")
                    .font(DS.Typo.rowTitle)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: DS.Space.sm)

            Button("运行") {
                model.runPipeline([step])
            }
            .buttonStyle(.pressable)
            .disabled(model.isRunning || model.binaryURL == nil || !enabledNow)
            .accessibilityLabel("运行\(step.title)")
            .help("只运行\(step.title)")
        }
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
