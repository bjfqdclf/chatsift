import SwiftUI

struct RootView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationSplitView {
            sidebar
                .navigationSplitViewColumnWidth(min: 172, ideal: 186, max: 240)
        } detail: {
            Group {
                switch model.section {
                case .dashboard: DashboardView()
                case .summarize: SummarizeView()
                case .graph: GraphView()
                case .doctor: DoctorView()
                case .settings: SettingsView()
                }
            }
            .background(Color(nsColor: .windowBackgroundColor))
            .navigationTitle(model.section.title)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        model.summarizeToday()
                    } label: {
                        Label("总结今天", systemImage: "sparkles")
                    }
                    .buttonStyle(.pressableProminent)
                    .disabled(model.isRunning || model.binaryURL == nil)
                    .help("用 \(model.summarizeSource.title) 总结今天")
                }
                ToolbarItem(placement: .status) {
                    ActivityBadge()
                }
            }
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            List(selection: $model.section) {
                Section {
                    ForEach([AppSection.dashboard, .summarize, .graph], id: \.self) { section in
                        Label(section.title, systemImage: section.symbol)
                            .tag(section)
                    }
                }
                Section("维护") {
                    ForEach([AppSection.doctor, .settings], id: \.self) { section in
                        Label(section.title, systemImage: section.symbol)
                            .tag(section)
                    }
                }
            }
            .listStyle(.sidebar)
            .scrollContentBackground(.hidden)

            Divider().opacity(0.5)

            SidebarStatus()
                .padding(.horizontal, DS.Space.md)
                .padding(.vertical, DS.Space.md)
        }
        .background(.ultraThinMaterial)
    }
}

/// 侧边栏底部：一行回答「现在能不能用、库在哪」。
private struct SidebarStatus: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                StatusDot(color: model.binaryURL == nil ? DS.StatusColor.fail : DS.StatusColor.ok)
                Text(model.binaryURL == nil ? "未找到 sift" : "sift 就绪")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            if let root = model.snapshot.knowledgeRoot {
                Text(root.lastPathComponent)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
                    .truncationMode(.middle)
            } else {
                Text("知识库未配置")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// 工具栏右侧：只在真的有事发生时出现文字，其余时间保持安静。
private struct ActivityBadge: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        if let task = model.runningTask {
            HStack(spacing: DS.Space.sm) {
                ProgressView().controlSize(.small)
                Text(task)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        } else if model.wikiState.isBusy {
            Text("图谱启动中")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }
}
