import SwiftUI

struct DashboardView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                vaultCard
                todayCard
                quickActionsCard
                recentCard
                LogConsole(minHeight: 150)
                    .frame(height: 190)
            }
            .padding(20)
            .frame(maxWidth: 900, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .onAppear { model.reload() }
    }

    private var vaultCard: some View {
        Card(title: "知识库", systemImage: "externaldrive") {
            VStack(alignment: .leading, spacing: 8) {
                if let root = model.snapshot.knowledgeRoot {
                    Text(root.path)
                        .font(.system(.callout, design: .monospaced))
                        .textSelection(.enabled)
                        .lineLimit(2)
                        .truncationMode(.middle)
                    HStack(spacing: 12) {
                        Label(model.snapshot.today, systemImage: "calendar")
                        Label("\(model.snapshot.totalNotes) 篇笔记", systemImage: "doc.text")
                        if let daily = model.snapshot.dailyRoot {
                            Label(daily.lastPathComponent, systemImage: "folder")
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                } else {
                    Label("还没配置 SIFT_HOME / SIFT_VAULT，去「设置」里指一个项目地址。", systemImage: "exclamationmark.triangle.fill")
                        .font(.callout)
                        .foregroundStyle(.orange)
                }
                HStack(spacing: 8) {
                    Button {
                        model.openKnowledgeRoot()
                    } label: {
                        Label("打开目录", systemImage: "folder")
                    }
                    .disabled(model.snapshot.knowledgeRoot == nil)
                    Button {
                        model.openConfigFile()
                    } label: {
                        Label("配置文件", systemImage: "doc.text.magnifyingglass")
                    }
                    Button {
                        model.reload()
                    } label: {
                        Label("刷新", systemImage: "arrow.clockwise")
                    }
                }
                .controlSize(.small)
            }
        }
    }

    private var todayCard: some View {
        Card(title: "今天 · \(model.snapshot.today)", systemImage: "sun.max") {
            VStack(spacing: 10) {
                ForEach(AgentSource.allCases) { source in
                    HStack(spacing: 10) {
                        Image(systemName: source.symbol)
                            .frame(width: 18)
                            .foregroundStyle(.secondary)
                        Text(source.title)
                        Spacer()
                        if let note = model.snapshot.todayNote(source) {
                            Text(SiftDate.displayFormatter.string(from: note.modified))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Button("打开") { model.openNote(note) }
                                .controlSize(.small)
                        } else if let latest = model.snapshot.latestNote(source) {
                            Text("最近：\(latest.day) 的记录")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        } else {
                            Text("还没有记录")
                                .font(.caption)
                                .foregroundStyle(.tertiary)
                        }
                        Button {
                            model.summarize(date: Date(), source: source)
                        } label: {
                            Image(systemName: "wand.and.stars")
                        }
                        .buttonStyle(.borderless)
                        .disabled(model.isRunning || model.binaryURL == nil)
                        .help("立即总结 \(source.title)")
                    }
                    if source != AgentSource.allCases.last { Divider() }
                }
            }
            HStack(spacing: 8) {
                Button {
                    model.summarizeToday()
                } label: {
                    Label("总结 \(model.summarizeSource.title)", systemImage: "play.fill")
                }
                .disabled(model.isRunning || model.binaryURL == nil)
                Button {
                    model.openTodayFolder()
                } label: {
                    Label("今日目录", systemImage: "folder")
                }
                .disabled(model.snapshot.dailyRoot == nil)
                Spacer()
                if model.isRunning {
                    ProgressView().controlSize(.small)
                }
            }
            .controlSize(.small)
        }
    }

    private var quickActionsCard: some View {
        Card(title: "一条龙", systemImage: "bolt.horizontal") {
            HStack(spacing: 8) {
                Button {
                    model.doctor()
                } label: {
                    Label("体检", systemImage: "stethoscope")
                }
                Button {
                    model.digestToday()
                } label: {
                    Label("合并汇总", systemImage: "arrow.triangle.merge")
                }
                Button {
                    model.compileWiki()
                } label: {
                    Label("编译 Wiki", systemImage: "square.stack.3d.up")
                }
                Button {
                    model.wikiLint()
                } label: {
                    Label("Wiki 体检", systemImage: "checkmark.seal")
                }
                Button {
                    model.section = .graph
                    model.startWiki()
                } label: {
                    Label("打开图谱", systemImage: "point.3.connected.trianglepath.dotted")
                }
                Spacer()
            }
            .controlSize(.small)
            .disabled(model.isRunning || model.binaryURL == nil)
        }
    }

    private var recentCard: some View {
        Card(title: "各来源最近一篇", systemImage: "clock.arrow.circlepath") {
            let items = AgentSource.allCases.compactMap { source -> (AgentSource, NoteInfo)? in
                guard let note = model.snapshot.latestNote(source) else { return nil }
                return (source, note)
            }
            if items.isEmpty {
                Text("还没有笔记。先去任意 agent 里做一次今日总结。")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(items, id: \.0) { source, note in
                        HStack(spacing: 10) {
                            Image(systemName: source.symbol).frame(width: 18).foregroundStyle(.secondary)
                            Text(source.title).frame(width: 110, alignment: .leading)
                            Text(note.day)
                                .font(.system(.caption, design: .monospaced))
                                .foregroundStyle(.secondary)
                            Spacer()
                            Button("打开") { model.openNote(note) }
                                .controlSize(.small)
                            Button {
                                model.revealInFinder(note.url)
                            } label: {
                                Image(systemName: "folder")
                            }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                        }
                    }
                }
            }
        }
    }
}

struct Card<Content: View>: View {
    let title: String
    var systemImage: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 6) {
                if let systemImage {
                    Image(systemName: systemImage).foregroundStyle(.secondary)
                }
                Text(title)
                    .font(.headline)
                Spacer()
            }
            content
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(nsColor: .controlBackgroundColor).opacity(0.6))
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.07))
        }
    }
}
