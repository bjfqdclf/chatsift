import SwiftUI

struct RootView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationSplitView {
            List(selection: $model.section) {
                Section("工作区") {
                    ForEach([AppSection.dashboard, .summarize, .graph], id: \.self) { section in
                        Label(section.title, systemImage: section.symbol).tag(section)
                    }
                }
                Section("维护") {
                    ForEach([AppSection.doctor, .settings], id: \.self) { section in
                        Label(section.title, systemImage: section.symbol).tag(section)
                    }
                }
            }
            .listStyle(.sidebar)
            .navigationSplitViewColumnWidth(min: 170, ideal: 190, max: 240)
            .safeAreaInset(edge: .bottom) {
                SidebarFooter()
                    .padding(.horizontal, 12)
                    .padding(.bottom, 10)
            }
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
            .navigationTitle(model.section.title)
            .toolbar {
                ToolbarItem(placement: .status) {
                    StatusBadge()
                }
            }
        }
    }
}

private struct SidebarFooter: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Circle()
                    .fill(model.binaryURL == nil ? Color.red : Color.green)
                    .frame(width: 7, height: 7)
                Text(model.binaryURL == nil ? "未找到 sift" : "sift 已就绪")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            if let root = model.snapshot.knowledgeRoot {
                Text(root.lastPathComponent)
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct StatusBadge: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        if let task = model.runningTask {
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text(task).font(.caption)
            }
        } else if model.wikiState.isBusy {
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text("图谱启动中").font(.caption)
            }
        }
    }
}
