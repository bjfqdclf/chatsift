import SwiftUI

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow
    @State private var columnVisibility: NavigationSplitViewVisibility = .all

    private var isSidebarCollapsed: Bool {
        columnVisibility == .detailOnly
    }

    var body: some View {
        ZStack {
            NavigationSplitView(columnVisibility: $columnVisibility) {
                sidebar
                    .navigationSplitViewColumnWidth(min: 176, ideal: 204, max: 250)
            } detail: {
                Group {
                    switch model.section {
                    case .dashboard: DashboardView()
                    case .summarize: SummarizeView()
                    case .activity: ActivityView()
                    case .graph: GraphView()
                    case .doctor: DoctorView()
                    case .cli: CLIView()
                    case .integrations: IntegrationView()
                    case .settings: SettingsView()
                    }
                }
                .safeAreaInset(edge: .leading, spacing: 0) {
                    if isSidebarCollapsed {
                        SidebarRail()
                    }
                }
                .background(Color(nsColor: .windowBackgroundColor))
                .navigationTitle(model.section.title)
                .toolbar {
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
            .task {
                // 把 openWindow 交给 WindowReopener：窗口关掉后点 Dock 图标要靠它重建。
                WindowReopener.openMain = { openWindow(id: "main") }
                model.presentGuideIfNeeded()
                model.startUpdateWatcher()
            }

            if model.showsGuide { GuideOverlay().transition(.opacity) }
        }
        // 登记当前窗口，关掉之后点 Dock 图标才知道该不该重建。
        .background(WindowAccessor())
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                BrandBadge(size: 32)
                    .accessibilityHidden(true)
                Text("ChatSift")
                    .font(.system(size: 18, weight: .semibold, design: .rounded))
            }
            .padding(.horizontal, DS.Space.lg)
            .padding(.vertical, DS.Space.md)

            List(selection: $model.section) {
                Section("工作区") {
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

            SidebarStatus()
                .padding(DS.Space.md)

            Text("ChatSift \(BuildInfo.display)")
                .font(.system(size: 10, design: .rounded))
                .monospacedDigit()
                .foregroundStyle(.tertiary)
                .textSelection(.enabled)
                .help(cliVersionHint)
                .frame(maxWidth: .infinity, alignment: .center)
                .padding(.bottom, DS.Space.sm)
        }
        .background(.ultraThinMaterial)
    }

    private var cliVersionHint: String {
        guard let cli = model.cliVersion else { return "客户端 \(BuildInfo.display) · 未检测到 sift 版本" }
        return "客户端 \(BuildInfo.display) · sift \(cli)"
    }

    private func row(for section: AppSection) -> some View {
        let selected = model.section == section
        return HStack(spacing: 10) {
            Image(systemName: section.symbol)
                .font(.system(size: 16, weight: .medium))
                .symbolVariant(selected ? .fill : .none)
                .frame(width: 22)
                .accessibilityHidden(true)
            Text(section.title)
                .font(.system(size: 14, weight: selected ? .semibold : .regular))
            Spacer(minLength: 0)
            if (section == .activity && model.isRunning) || (section == .graph && model.wikiState.isBusy) {
                ProgressView().controlSize(.small)
            } else if section == .cli && model.binaryURL == nil {
                StatusDot(color: DS.StatusColor.warn)
                    .accessibilityLabel("CLI 未安装")
            } else {
                Text(section.shortcutHint)
                    .font(.system(size: 11, weight: .medium, design: .rounded))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .frame(width: 30, height: 19)
                    .background(.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 5))
                    .accessibilityHidden(true)
            }
        }
        .frame(minHeight: 34)
        .contentShape(Rectangle())
        .help("\(section.title)（\(section.shortcutHint)）")
        .tag(section)
    }
}

private struct SidebarStatus: View {
    @EnvironmentObject private var model: AppModel

    private var ready: Bool { model.binaryURL != nil && model.knowledgeRoot != nil }
    /// 连 CLI 都没装时，先把人送去 CLI 页装好，再去配知识库。
    private var missingCLI: Bool { model.binaryURL == nil }

    var body: some View {
        HStack(spacing: DS.Space.xs) {
            Button {
                if missingCLI {
                    model.section = .cli
                } else if ready {
                    model.openKnowledgeRoot()
                } else {
                    model.section = .settings
                }
            } label: {
                HStack(spacing: DS.Space.sm) {
                    Image(systemName: ready ? "folder.fill" : "exclamationmark.triangle.fill")
                        .font(.system(size: 18))
                        .foregroundStyle(ready ? Color.accentColor : DS.StatusColor.warn)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: DS.Space.xs) {
                        Text(missingCLI ? "安装 CLI" : ready ? "知识库" : "前往设置")
                            .font(DS.Typo.rowTitle)
                        HStack(spacing: DS.Space.xs) {
                            StatusDot(color: ready ? DS.StatusColor.ok : DS.StatusColor.warn, size: 6)
                            Text(missingCLI ? "未安装 sift" : ready ? "sift 就绪" : "未配置库")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(missingCLI ? "打开 CLI 页安装 sift" : ready ? "在 Finder 中打开 \(model.knowledgeRoot?.path ?? "")" : "打开设置")

            Menu {
                if let root = model.knowledgeRoot {
                    Text(root.lastPathComponent)
                    Button("打开知识库目录") { model.openKnowledgeRoot() }
                }
                Button("打开今日目录") { model.openTodayFolder() }
                    .disabled(model.snapshot.dailyRoot == nil)
                Divider()
                Button("刷新知识库") { model.reload() }
                Button("知识库设置…") { model.section = .settings }
            } label: {
                Label("知识库操作", systemImage: "ellipsis.circle")
                    .labelStyle(.iconOnly)
                    .font(.system(size: 16))
                    .frame(width: 24, height: 30)
                    .contentShape(Rectangle())
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .help("今日目录、刷新与设置")
        }
        .padding(10)
        .background(.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }
}

/// 工具栏右侧：只在真的有事发生时出现文字，其余时间保持安静。
private struct ActivityBadge: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        if let task = model.runningTask {
            Button { model.section = .activity } label: {
                Text(task).font(DS.Typo.caption).lineLimit(1)
                    .frame(maxWidth: 220, alignment: .trailing)
            }
            .buttonStyle(.plain)
            .help("查看活动与日志")
        } else if model.wikiState.isBusy {
            Text("图谱启动中")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }
}
