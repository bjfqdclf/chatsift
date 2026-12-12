import SwiftUI

struct RootView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationSplitView {
            sidebar
                .navigationSplitViewColumnWidth(min: 176, ideal: 190, max: 250)
        } detail: {
            Group {
                switch model.section {
                case .dashboard: DashboardView()
                case .summarize: SummarizeView()
                case .activity: ActivityView()
                case .graph: GraphView()
                case .doctor: DoctorView()
                case .settings: SettingsView()
                }
            }
            .background(Color(nsColor: .windowBackgroundColor))
            .navigationTitle(model.section.title)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    if model.section != .dashboard, model.section != .summarize, model.section != .activity {
                        Button {
                            model.summarizeToday()
                        } label: {
                            Label("总结今天", systemImage: "sparkles")
                        }
                        .buttonStyle(.pressableProminent)
                        .disabled(model.isRunning || model.binaryURL == nil)
                        .help("用 \(model.summarizeSource.title) 总结今天")
                    }
                }
                ToolbarItem(placement: .status) {
                    HStack(spacing: DS.Space.sm) {
                        if model.isRunning {
                            Button {
                                model.section = .activity
                                model.cancel()
                            } label: {
                                Label(model.isCancelling ? "中断中…" : "中断", systemImage: "stop.fill")
                            }
                            .buttonStyle(.pressable)
                            .disabled(model.isCancelling)
                            .help("中断当前任务（⌘.）")
                        }
                        ActivityBadge()
                    }
                }
            }
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            List(selection: $model.section) {
                Section {
                    ForEach(AppSection.workspace, id: \.self) { section in
                        row(for: section)
                    }
                }
                Section("维护") {
                    ForEach(AppSection.maintenance, id: \.self) { section in
                        row(for: section)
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

    private func row(for section: AppSection) -> some View {
        HStack(spacing: DS.Space.sm) {
            Label(section.title, systemImage: section.symbol)
                .tag(section)
            Spacer(minLength: 0)
            if section == .activity, model.isRunning {
                ProgressView().controlSize(.mini)
            }
        }
    }
}

/// 侧边栏底部：一行回答「现在能不能用、库在哪」。
private struct SidebarStatus: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                StatusDot(color: model.binaryURL == nil ? DS.StatusColor.fail : DS.StatusColor.ok, size: 6)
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
            Text(task)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .frame(maxWidth: 220, alignment: .trailing)
        } else if model.wikiState.isBusy {
            Text("图谱启动中")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }
}
