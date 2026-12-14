import SwiftUI

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow

    /// 侧边栏收起后不整块消失：宽度收到图标列，图标留在原位，只有文字淡出。
    @State private var isSidebarCompact = false

    /// 侧边栏当前实际宽度（用户可以把分隔条拖宽 / 拖窄），标题靠它补偿到窗口正中。
    @State private var sidebarWidth: CGFloat = Self.defaultSidebarWidth

    /// 展开宽度，以及收起后只留图标列的宽度。
    /// 收起宽度要能装下左上角那三个系统窗口按钮（最右到 x≈72），否则
    /// 红绿灯会跨在侧边栏 / 详情的分界线上，看着像被切开。
    private static let defaultSidebarWidth: CGFloat = 204
    private static let compactSidebarWidth: CGFloat = 80
    /// 收起时行内图标右移的量：让 22pt 图标框（原本从 16.5 起）落在列中线。
    private static let compactRowLeadingInset: CGFloat = 12.5
    private static let sidebarAnimation = Animation.easeInOut(duration: 0.24)

    /// 系统那枚「隐藏侧边栏」按钮不接原动作：只把侧边栏收窄成图标列，
    /// 不让整列消失（所以读回来的永远是全宽状态）。
    private var sidebarVisibility: Binding<NavigationSplitViewVisibility> {
        Binding(
            get: { .all },
            set: { newValue in
                guard newValue != .all else { return }
                toggleSidebar()
            }
        )
    }

    private func toggleSidebar() {
        withAnimation(Self.sidebarAnimation) { isSidebarCompact.toggle() }
    }

    var body: some View {
        ZStack {
            NavigationSplitView(columnVisibility: sidebarVisibility) {
                sidebar
                    .toolbar(removing: .sidebarToggle)
                    .navigationSplitViewColumnWidth(
                        min: isSidebarCompact ? Self.compactSidebarWidth : 176,
                        ideal: isSidebarCompact ? Self.compactSidebarWidth : Self.defaultSidebarWidth,
                        max: isSidebarCompact ? Self.compactSidebarWidth : 250
                    )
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
                .background(Color(nsColor: .windowBackgroundColor))
                .navigationTitle(model.section.title)
                .toolbar {
                    // 系统那枚切换按钮住在侧边栏标题栏里（竖线左边），位置挪不动；
                    // 这里去掉它，自己在详情标题栏左边放一枚，落在竖线右边。
                    ToolbarItem(placement: .navigation) {
                        Button {
                            toggleSidebar()
                        } label: {
                            Image(systemName: "sidebar.leading")
                                .font(.system(size: 15, weight: .medium))
                        }
                        .help(isSidebarCompact ? "展开侧边栏" : "收起侧边栏")
                        .accessibilityLabel(isSidebarCompact ? "展开侧边栏" : "收起侧边栏")
                    }
                    ToolbarItem(placement: .principal) {
                        Text(model.section.title)
                            .font(.system(size: 13, weight: .semibold))
                            // principal 是按详情列居中的；补一个侧边栏宽度的尾padding，
                            // 让标题落在窗口正中，展开 / 拖动 / 收起都不偏。
                            .padding(.trailing, sidebarWidth)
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
        .onPreferenceChange(SidebarWidthKey.self) { width in
            guard width > 1, abs(width - sidebarWidth) > 0.5 else { return }
            sidebarWidth = width
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                BrandBadge(size: 32)
                    .accessibilityHidden(true)
                if !isSidebarCompact {
                    Text("ChatSift")
                        .font(.system(size: 18, weight: .semibold, design: .rounded))
                        .lineLimit(1)
                        .fixedSize(horizontal: true, vertical: false)
                        .transition(.opacity)
                }
            }
            .frame(maxWidth: .infinity, alignment: isSidebarCompact ? .center : .leading)
            .padding(.horizontal, DS.Space.lg)
            .padding(.vertical, DS.Space.md)

            List(selection: $model.section) {
                Section {
                    ForEach(AppSection.workspace, id: \.self) { section in
                        row(for: section)
                    }
                } header: {
                    groupHeader("工作区")
                }
                Section {
                    ForEach(AppSection.maintenance, id: \.self) { section in
                        row(for: section)
                    }
                } header: {
                    groupHeader("维护")
                }
            }
            .listStyle(.sidebar)
            .scrollContentBackground(.hidden)

            if !isSidebarCompact {
                SidebarStatus()
                    .fixedSize(horizontal: true, vertical: false)
                    .padding(DS.Space.md)
                    .transition(.opacity)

                Text("ChatSift \(BuildInfo.display)")
                    .font(.system(size: 10, design: .rounded))
                    .monospacedDigit()
                    .foregroundStyle(.tertiary)
                    .textSelection(.enabled)
                    .help(cliVersionHint)
                    .frame(maxWidth: .infinity, alignment: .center)
                    .padding(.bottom, DS.Space.sm)
                    .transition(.opacity)
            }
        }
        .background(.ultraThinMaterial)
        .background(
            GeometryReader { proxy in
                Color.clear.preference(key: SidebarWidthKey.self, value: proxy.size.width)
            }
        )
    }

    /// 收起时分组标题一并淡出，只留图标。
    private func groupHeader(_ title: String) -> some View {
        Text(title)
            .opacity(isSidebarCompact ? 0 : 1)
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
            if !isSidebarCompact {
                Text(section.title)
                    .font(.system(size: 14, weight: selected ? .semibold : .regular))
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
                    .transition(.opacity)
            }
            Spacer(minLength: 0)
            if !isSidebarCompact {
                trailingStatus(for: section)
                    .transition(.opacity)
            }
        }
        .padding(.leading, isSidebarCompact ? Self.compactRowLeadingInset : 0)
        .frame(minHeight: 34)
        .contentShape(Rectangle())
        .help("\(section.title)（\(section.shortcutHint)）")
        .tag(section)
    }

    @ViewBuilder
    private func trailingStatus(for section: AppSection) -> some View {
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
}

/// 侧边栏列宽，给标题栏的居中标题做补偿用。
private struct SidebarWidthKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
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
