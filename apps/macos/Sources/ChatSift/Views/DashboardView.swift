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
                LogConsole(minHeight: 140)
                    .frame(height: 168)
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.xl)
            .frame(maxWidth: 780, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .onAppear { model.reload() }
    }

    // MARK: - 今日状态

    private var hero: some View {
        let done = AgentSource.allCases.filter { model.snapshot.todayNote($0) != nil }
        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            Text("今天")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
                .tracking(0.2)
            Text(model.snapshot.today)
                .font(DS.Typo.display(28))
                .tracking(-0.7)
                .monospacedDigit()
            HStack(spacing: DS.Space.sm) {
                if done.isEmpty {
                    StatusDot(color: DS.StatusColor.idle)
                    Text("还没有总结。选一个来源，剩下的交给它自己跑。")
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                } else {
                    StatusDot(color: DS.StatusColor.ok)
                    Text("已完成 \(done.count) 个来源：" + done.map(\.title).joined(separator: "、"))
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                }
            }
            .animation(DS.Motion.state(reduceMotion), value: done.count)
        }
    }

    // MARK: - 今日各来源

    private var todaySection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("各来源", symbol: "square.stack.3d.up", trailing: AnyView(
                Button {
                    model.openTodayFolder()
                } label: {
                    Label("今日目录", systemImage: "folder")
                }
                .buttonStyle(.pressable)
                .disabled(model.snapshot.dailyRoot == nil)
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
                PipelineButton("合并汇总", "arrow.triangle.merge") { model.digestToday() }
                PipelineButton("编译 Wiki", "square.stack.3d.up") { model.compileWiki() }
                PipelineButton("Wiki 体检", "checkmark.seal") { model.wikiLint() }
                PipelineButton("环境体检", "stethoscope") { model.doctor() }
                Spacer(minLength: 0)
            }
            .disabled(model.isRunning || model.binaryURL == nil)
        }
    }

    // MARK: - 知识库

    private var knowledgeSection: some View {        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("知识库", symbol: "externaldrive")

            if let root = model.snapshot.knowledgeRoot {
                VStack(alignment: .leading, spacing: DS.Space.md) {
                    Text(root.path)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .lineLimit(2)
                        .truncationMode(.middle)
                    HStack(spacing: DS.Space.md) {
                        MetaItem(symbol: "doc.text", text: "\(model.snapshot.totalNotes) 篇笔记")
                        if let daily = model.snapshot.dailyRoot {
                            MetaItem(symbol: "folder", text: daily.lastPathComponent)
                        }
                        Spacer(minLength: 0)
                        Button { model.openKnowledgeRoot() } label: {
                            Label("打开目录", systemImage: "arrow.up.forward.app")
                        }
                        .buttonStyle(.pressable)
                        Button { model.openConfigFile() } label: {
                            Label("配置", systemImage: "doc.text")
                        }
                        .buttonStyle(.pressable)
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

private struct PipelineButton: View {
    let title: String
    let symbol: String
    let action: () -> Void

    init(_ title: String, _ symbol: String, action: @escaping () -> Void) {
        self.title = title
        self.symbol = symbol
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
        }
        .buttonStyle(.pressable)
    }
}

private struct MetaItem: View {    let symbol: String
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
