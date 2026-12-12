import SwiftUI

struct DashboardView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.xl) {
                hero
                todaySection
                pipelineSection
                knowledgeSection
                recentSection
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.xl)
            .frame(maxWidth: 820, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .onAppear { model.reload() }
    }

    // MARK: - 顶部状态

    private var hero: some View {
        let done = AgentSource.allCases.filter { model.snapshot.todayNote($0) != nil }
        let lastActivity = model.snapshot.latestNotes.values.map(\.modified).max()

        return VStack(alignment: .leading, spacing: DS.Space.lg) {
            HStack(alignment: .firstTextBaseline, spacing: DS.Space.md) {
                VStack(alignment: .leading, spacing: DS.Space.xxs) {
                    Text("今天")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                        .tracking(0.2)
                    Text(model.snapshot.today)
                        .font(DS.Typo.display(30))
                        .tracking(-0.8)
                        .monospacedDigit()
                }
                Spacer(minLength: DS.Space.lg)
                if model.isRunning {
                    HStack(spacing: DS.Space.sm) {
                        ProgressView().controlSize(.small)
                        Text(model.runningTask ?? "运行中")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                }
            }

            HStack(spacing: DS.Space.sm) {
                StatTile(
                    symbol: "checkmark.circle",
                    value: "\(done.count)/\(AgentSource.allCases.count)",
                    label: "今日已总结",
                    accent: done.isEmpty ? nil : DS.StatusColor.ok
                )
                StatTile(
                    symbol: "doc.text",
                    value: "\(model.snapshot.totalNotes)",
                    label: "笔记总数"
                )
                StatTile(
                    symbol: "clock",
                    value: lastActivity.map { SiftDate.day(for: $0) } ?? "—",
                    label: "最近一份"
                )
                Spacer(minLength: 0)
            }
            .animation(DS.Motion.state(reduceMotion), value: done.count)
        }
    }

    // MARK: - 今日来源

    private var todaySection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("今日来源", symbol: "square.stack.3d.up", trailing: AnyView(
                HStack(spacing: DS.Space.xs) {
                    Button {
                        model.openTodayFolder()
                    } label: {
                        Label("今日目录", systemImage: "folder")
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.snapshot.dailyRoot == nil)
                    Button {
                        model.section = .activity
                    } label: {
                        Label("日志", systemImage: "text.alignleft")
                    }
                    .buttonStyle(.pressable)
                }
            ))

            VStack(spacing: 0) {
                ForEach(AgentSource.allCases) { source in
                    SourceRow(source: source)
                    if source != AgentSource.allCases.last {
                        Divider().padding(.leading, 34).opacity(0.4)
                    }
                }
            }
            .cardSurface(padding: DS.Space.sm)
        }
    }

    // MARK: - 流水线

    private var pipelineSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("流水线", symbol: "arrow.triangle.branch")
            HStack(spacing: DS.Space.sm) {
                PipelineStep(
                    index: 1,
                    title: "合并汇总",
                    detail: "多个来源合成一份",
                    symbol: "arrow.triangle.merge"
                ) { model.digestToday() }
                Arrow()
                PipelineStep(
                    index: 2,
                    title: "编译 Wiki",
                    detail: "一概念一页",
                    symbol: "square.stack.3d.up"
                ) { model.compileWiki() }
                Arrow()
                PipelineStep(
                    index: 3,
                    title: "看图谱",
                    detail: "关系与孤岛",
                    symbol: "point.3.connected.trianglepath.dotted"
                ) {
                    model.section = .graph
                    model.startWiki()
                }
            }
            .disabled(model.isRunning || model.binaryURL == nil)
            .opacity(model.isRunning ? 0.55 : 1)

            HStack(spacing: DS.Space.xs) {
                Text("另外两个只读检查：")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                Button("Wiki 体检") { model.wikiLint() }
                    .buttonStyle(.pressable)
                Button("环境体检") { model.doctor() }
                    .buttonStyle(.pressable)
                Spacer(minLength: 0)
            }
            .disabled(model.isRunning || model.binaryURL == nil)
        }
    }

    // MARK: - 知识库

    private var knowledgeSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("知识库", symbol: "externaldrive")

            if let root = model.snapshot.knowledgeRoot {
                VStack(alignment: .leading, spacing: DS.Space.md) {
                    HStack(alignment: .firstTextBaseline, spacing: DS.Space.sm) {
                        Text(root.path)
                            .font(DS.Typo.mono)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Spacer(minLength: 0)
                        Button { model.openKnowledgeRoot() } label: {
                            Label("打开", systemImage: "arrow.up.forward.app")
                        }
                        .buttonStyle(.pressable)
                        Button { model.openConfigFile() } label: {
                            Label("配置", systemImage: "doc.text")
                        }
                        .buttonStyle(.pressable)
                    }
                    HStack(spacing: DS.Space.md) {
                        MetaItem(symbol: "doc.text", text: "\(model.snapshot.totalNotes) 篇")
                        if let daily = model.snapshot.dailyRoot {
                            MetaItem(symbol: "folder", text: daily.lastPathComponent)
                        }
                        Spacer(minLength: 0)
                    }
                }
                .cardSurface()
            } else {
                VStack(alignment: .leading, spacing: DS.Space.md) {
                    EmptyState(
                        title: "还没解析到知识库",
                        detail: "在「设置」里填 SIFT_HOME，或确认 ~/.config/chatsift/.env 里有这一项。"
                    )
                    Button { model.section = .settings } label: {
                        Label("去设置", systemImage: "gearshape")
                    }
                    .buttonStyle(.pressable)
                }
                .cardSurface()
            }
        }
    }

    // MARK: - 最近

    private var recentSection: some View {
        let items = AgentSource.allCases.compactMap { source -> (AgentSource, NoteInfo)? in
            guard let note = model.snapshot.latestNote(source) else { return nil }
            return (source, note)
        }
        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("最近一篇", symbol: "clock.arrow.circlepath")
            if items.isEmpty {
                EmptyState(title: "还没有笔记", detail: "在任意 agent 里做一次今日总结，或点右上角「总结今天」。")
                    .cardSurface()
            } else {
                VStack(spacing: 0) {
                    ForEach(items, id: \.0) { source, note in
                        HStack(spacing: DS.Space.md) {
                            Image(systemName: source.symbol)
                                .font(.system(size: 12))
                                .foregroundStyle(.tertiary)
                                .frame(width: 18)
                            Text(source.title)
                                .font(DS.Typo.rowTitle)
                                .frame(width: 108, alignment: .leading)
                            Text(note.day)
                                .font(DS.Typo.mono)
                                .foregroundStyle(.secondary)
                                .monospacedDigit()
                            Spacer(minLength: DS.Space.sm)
                            Button("打开") { model.openNote(note) }
                                .buttonStyle(.pressable)
                            Button {
                                model.revealInFinder(note.url)
                            } label: {
                                Image(systemName: "magnifyingglass")
                            }
                            .buttonStyle(.pressable)
                            .help("在 Finder 中显示")
                        }
                        .hoverRow()
                    }
                }
                .cardSurface(padding: DS.Space.sm)
            }
        }
    }
}

// MARK: - 组件

struct StatTile: View {
    let symbol: String
    let value: String
    let label: String
    var accent: Color?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xxs) {
            HStack(spacing: DS.Space.xs) {
                Image(systemName: symbol)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(accent ?? Color.secondary.opacity(0.6))
                Text(label)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            Text(value)
                .font(.system(size: 19, weight: .semibold))
                .tracking(-0.4)
                .monospacedDigit()
                .lineLimit(1)
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
        .frame(minWidth: 116, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                .fill(Color(nsColor: .controlBackgroundColor).opacity(0.72))
                .shadow(color: .black.opacity(0.04), radius: 6, y: 1)
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.045))
        }
    }
}

private struct PipelineStep: View {
    let index: Int
    let title: String
    let detail: String
    let symbol: String
    let action: () -> Void

    @State private var hovering = false

    init(index: Int, title: String, detail: String, symbol: String, action: @escaping () -> Void) {
        self.index = index
        self.title = title
        self.detail = detail
        self.symbol = symbol
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                HStack(spacing: DS.Space.xs) {
                    Text("\(index)")
                        .font(.system(size: 9.5, weight: .bold))
                        .foregroundStyle(.secondary)
                        .frame(width: 14, height: 14)
                        .background {
                            Circle().fill(Color.primary.opacity(0.07))
                        }
                    Image(systemName: symbol)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.tertiary)
                    Spacer(minLength: 0)
                }
                Text(title)
                    .font(DS.Typo.rowTitle)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            .padding(DS.Space.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                    .fill(Color.primary.opacity(hovering ? 0.07 : 0.035))
            }
            .contentShape(RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
    }
}

private struct Arrow: View {
    var body: some View {
        Image(systemName: "chevron.right")
            .font(.system(size: 10, weight: .bold))
            .foregroundStyle(.quaternary)
    }
}

/// 单行来源：状态用文字说清楚，动作只在需要时出现。
private struct SourceRow: View {
    @EnvironmentObject private var model: AppModel
    let source: AgentSource

    var body: some View {
        HStack(spacing: DS.Space.md) {
            Image(systemName: source.symbol)
                .font(.system(size: 12))
                .foregroundStyle(model.snapshot.todayNote(source) == nil ? Color.secondary : Color.accentColor)
                .frame(width: 18)

            Text(source.title)
                .font(DS.Typo.rowTitle)
                .frame(width: 108, alignment: .leading)

            Group {
                if let note = model.snapshot.todayNote(source) {
                    HStack(spacing: DS.Space.xs) {
                        StatusDot(color: DS.StatusColor.ok, size: 6)
                        Text(SiftDate.displayFormatter.string(from: note.modified))
                            .monospacedDigit()
                    }
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                } else if let latest = model.snapshot.latestNote(source) {
                    Text("上一份 \(latest.day)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                } else {
                    Text("没有记录")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                }
            }

            Spacer(minLength: DS.Space.sm)

            if let note = model.snapshot.todayNote(source) {
                Button("打开") { model.openNote(note) }
                    .buttonStyle(.pressable)
            }
            Button {
                model.summarize(date: Date(), source: source)
            } label: {
                Image(systemName: "sparkles")
            }
            .buttonStyle(.pressable)
            .disabled(model.isRunning || model.binaryURL == nil)
            .help("总结 \(source.title)")
        }
        .hoverRow()
    }
}

private struct MetaItem: View {
    let symbol: String
    let text: String

    var body: some View {
        HStack(spacing: DS.Space.xs) {
            Image(systemName: symbol)
                .font(.system(size: 10))
                .foregroundStyle(.tertiary)
            Text(text)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }
}
