import SwiftUI

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow

    /// 侧边栏两态：图标 + 标题，或只剩图标。
    /// 标题栏那枚按钮和拖动分隔条都能切换——拖动时宽度跨过
    /// `expandedMinSidebarWidth` 就收文字，拉回来再把文字放出来。
    @State private var isSidebarCompact = false

    /// 侧边栏当前实际宽度（用户可以把分隔条拖宽 / 拖窄），标题靠它补偿到窗口正中。
    @State private var sidebarWidth: CGFloat = Self.defaultSidebarWidth

    /// 按钮联动动画进行中：期间只跟踪宽度，不让回传的宽度再改一次状态。
    @State private var isTogglingSidebar = false

    /// 展开宽度、图标列宽度、图标 + 标题的最小宽度。
    /// 图标列宽度要能装下左上角那三个系统窗口按钮（最右到 x≈72），否则
    /// 红绿灯会跨在侧边栏 / 详情的分界线上，看着像被切开。
    private static let defaultSidebarWidth: CGFloat = 204
    private static let compactSidebarWidth: CGFloat = SidebarLimits.minWidth
    /// 窄于这个宽度就只能放图标：文字不再挤进去，而是淡出收回。
    /// 也就是「图标 + 标题」这一态的最小宽度。
    private static let expandedMinSidebarWidth: CGFloat = 176
    /// 拉宽过这条线才把文字放回来，和收起的阈值留一点回差，免得在边界上来回抖。
    private static let expandSidebarBackWidth: CGFloat = 184
    /// 两态互切时的弹性动画：文字淡出 / 淡入、图标位置微调都跟着它走。
    private static let sidebarAnimation = Animation.spring(response: 0.32, dampingFraction: 0.76)

    /// 收起时行内图标要落在列中线，随实际宽度算（80 宽时是 12.5）。
    private var compactRowLeadingInset: CGFloat {
        max(0, sidebarWidth / 2 - 27.5)
    }

    /// 拖动结束后如果已经切到图标列，就把宽度收到图标列的最小宽度。
    /// 拖动时分隔条可能停在内容的最小宽度上（比如 111），松手后补一段弹性
    /// 动画落到 80，才不会留一条比图标列宽的「半拉子」图标栏。
    /// 用延时任务而不是监听 mouseUp：分隔条拖动是系统自己的循环，本地事件
    /// 监听看不到那次松手，但主队列上的任务会等循环退出后才执行。
    /// 拖动结束后如果已经切到图标列，就把宽度收到图标列的最小宽度。
    /// 拖动时分隔条可能停在内容的最小宽度上（比如 111），松手后补一段弹性
    /// 动画落到 80，才不会留一条比图标列宽的「半拉子」图标栏。
    private func snapSidebarAfterDrag() {
        guard isSidebarCompact, !isTogglingSidebar else { return }
        guard sidebarWidth > Self.compactSidebarWidth + 1 else { return }
        isTogglingSidebar = true
        SidebarSplit.animate(to: Self.compactSidebarWidth) { _ in
        } completion: { _ in
            isTogglingSidebar = false
        }
    }

    /// 系统那枚「隐藏侧边栏」按钮 / 菜单项不接原动作：整列消失会丢掉图标列。
    /// 这里恒读全宽、写入一律忽略——拖动分隔条到底时系统也会试着写
    /// `.detailOnly`，忽略掉才能让拖动只改宽度，不会突然把布局切走。
    private var sidebarVisibility: Binding<NavigationSplitViewVisibility> {
        Binding(
            get: { .all },
            set: { _ in }
        )
    }

    private func toggleSidebar() {
        let targetWidth = isSidebarCompact ? Self.defaultSidebarWidth : Self.compactSidebarWidth
        isTogglingSidebar = true
        // 宽度是一步步推的：每推一步都让状态跟着当前宽度走，
        // 这样「文字什么时候出现 / 消失」和分隔条位置始终对得上。
        SidebarSplit.animate(to: targetWidth) { width in
            let shouldCompact = width < Self.expandedMinSidebarWidth
            guard shouldCompact != isSidebarCompact else { return }
            withAnimation(Self.sidebarAnimation) { isSidebarCompact = shouldCompact }
        } completion: { _ in
            isTogglingSidebar = false
        }
    }

    var body: some View {
        ZStack {
            NavigationSplitView(columnVisibility: sidebarVisibility) {
                sidebar
                    .toolbar(removing: .sidebarToggle)
                    // 三档都给足：min 是图标列宽度，max 允许往宽了拖；
                    // ideal 固定 204，不让状态切换顺手把列宽改掉——宽度只由
                    // 拖动和按钮的动画去推，否则会跟动画抢位置。
                    .navigationSplitViewColumnWidth(
                        min: Self.compactSidebarWidth,
                        ideal: Self.defaultSidebarWidth,
                        max: SidebarLimits.maxWidth
                    )
            } detail: {
                Group {
                    switch model.section {
                    case .dashboard: DashboardView()
                    case .summarize: SummarizeView()
                    case .schedule: ScheduleView()
                    case .activity: ActivityView()
                    case .graph: GraphView()
                    case .search: SearchView()
                    case .doctor: DoctorView()
                    case .cli: CLIView()
                    case .integrations: IntegrationView()
                    case .settings: SettingsView()
                    }
                }
                .background(Color(nsColor: .windowBackgroundColor))
                .navigationTitle(model.section.title)
                .removingSystemToolbarTitle()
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
                            .font(.system(size: 16, weight: .semibold))
                            // principal 是按详情列居中的；往左挪半个侧边栏宽度，
                            // 让标题落在窗口正中，展开 / 拖动 / 收起都不偏。
                            .offset(x: -sidebarWidth / 2)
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
                NotificationRouting.bind(model)
                guard !AppDelegate.isBackgroundNotificationLaunch else { return }
                // 把 openWindow 交给 WindowReopener：窗口关掉后点 Dock 图标要靠它重建。
                WindowReopener.openMain = { openWindow(id: "main") }
                model.startNotificationServices()
                model.presentGuideIfNeeded()
                model.startUpdateWatcher()
                // split view 是异步建出来的，等它建好再装分隔条把手。
                try? await Task.sleep(nanoseconds: 300_000_000)
                guard !AppDelegate.isBackgroundNotificationLaunch else { return }
                SidebarDividerHandle.installIfNeeded { snapSidebarAfterDrag() }
            }
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                guard !AppDelegate.isBackgroundNotificationLaunch else { return }
                model.refreshNotificationAuthorization()
            }

            if model.showsGuide { GuideOverlay().transition(.opacity) }
        }
        // 登记当前窗口，关掉之后点 Dock 图标才知道该不该重建。
        .background(WindowAccessor())
        .onPreferenceChange(SidebarWidthKey.self) { width in
            guard width > 1 else { return }
            if abs(width - sidebarWidth) > 0.5 { sidebarWidth = width }
            guard !isTogglingSidebar else { return }
            // 拖窄到放不下标题就只剩图标；再拉宽过回差线才把标题放回来。
            SidebarDividerHandle.installIfNeeded { snapSidebarAfterDrag() }
            if isSidebarCompact, width >= Self.expandSidebarBackWidth {
                withAnimation(Self.sidebarAnimation) { isSidebarCompact = false }
            } else if !isSidebarCompact, width < Self.expandedMinSidebarWidth {
                withAnimation(Self.sidebarAnimation) { isSidebarCompact = true }
            }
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
                        .transition(.opacity)
                }
            }
            .frame(maxWidth: .infinity, alignment: isSidebarCompact ? .center : .leading)
            .padding(.horizontal, DS.Space.lg)
            .padding(.vertical, DS.Space.md)

            List(selection: $model.section) {
                // 分组头不用 Section header：macOS 27 的侧边栏样式会给它挂一个
                // 折叠箭头，把整组变成可折叠的功能栏。这里改成 List 里的普通行，
                // 不参与选中，自然没有箭头也折叠不了。
                groupHeader("工作区")
                    .selectionDisabled(true)
                ForEach(AppSection.workspace, id: \.self) { section in
                    row(for: section)
                }
                groupHeader("维护", dividerWhenCompact: true)
                    .selectionDisabled(true)
                ForEach(AppSection.maintenance, id: \.self) { section in
                    row(for: section)
                }
            }
            .listStyle(.sidebar)
            .scrollContentBackground(.hidden)

            if isSidebarCompact {
                CompactSidebarStatus()
                    .padding(.vertical, DS.Space.md)
                    .frame(maxWidth: .infinity)
                    .transition(.opacity)
            } else {
                SidebarStatus()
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
        .animation(Self.sidebarAnimation, value: isSidebarCompact)
    }

    /// 分组标题；收起时「工作区」淡出，「维护」换成一条横线分隔两组图标。
    @ViewBuilder
    private func groupHeader(_ title: LocalizedStringKey, dividerWhenCompact: Bool = false) -> some View {
        if isSidebarCompact && dividerWhenCompact {
            Rectangle()
                .fill(Color.primary.opacity(0.14))
                .frame(height: 1)
                .frame(maxWidth: .infinity)
                .listRowInsets(EdgeInsets(top: 6, leading: 0, bottom: 6, trailing: 0))
                .listRowSeparator(.hidden)
                .listRowBackground(Color.clear)
                .accessibilityHidden(true)
        } else {
            Text(title)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
                .opacity(isSidebarCompact ? 0 : 1)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 6)
                .padding(.bottom, 2)
                .listRowSeparator(.hidden)
                .listRowBackground(Color.clear)
        }
    }

    private var cliVersionHint: String {
        guard let cli = model.cliVersion else { return String(localized: "客户端 \(BuildInfo.display) · 未检测到 sift 版本", bundle: AppLanguage.currentBundle) }
        return String(localized: "客户端 \(BuildInfo.display) · sift \(cli)", bundle: AppLanguage.currentBundle)
    }

    private func row(for section: AppSection) -> some View {
        let selected = model.section == section
        return HStack(spacing: 10) {
            Image(systemName: section.symbol)
                .font(.system(size: 16, weight: .medium))
                .symbolVariant(selected ? .fill : .none)
                .frame(width: 22)
                .overlay(alignment: .topTrailing) {
                    if isSidebarCompact, let dotColor = compactBadgeColor(for: section) {
                        StatusDot(color: dotColor, size: 6.5)
                            .offset(x: 3, y: -3)
                    }
                }
                .accessibilityHidden(true)
            if !isSidebarCompact {
                Text(section.title)
                    .font(.system(size: 14, weight: selected ? .semibold : .regular))
                    .lineLimit(1)
                    .transition(.opacity)
            }
            Spacer(minLength: 0)
            if !isSidebarCompact {
                trailingStatus(for: section)
                    .transition(.opacity)
            }
        }
        .padding(.leading, isSidebarCompact ? compactRowLeadingInset : 0)
        .frame(minHeight: 34)
        .contentShape(Rectangle())
        .help("\(section.title)（\(section.shortcutHint)）")
        .tag(section)
    }

    private func compactBadgeColor(for section: AppSection) -> Color? {
        if section == .activity && model.isRunning { return .accentColor }
        if section == .graph && model.wikiState.isBusy { return .accentColor }
        if section == .graph && model.wikiState.url != nil { return DS.StatusColor.ok }
        if section == .cli && model.binaryURL == nil { return DS.StatusColor.warn }
        return nil
    }

    @ViewBuilder
    private func trailingStatus(for section: AppSection) -> some View {
        if (section == .activity && model.isRunning) || (section == .graph && model.wikiState.isBusy) {
            ProgressView().controlSize(.small)
        } else if section == .graph && model.wikiState.url != nil {
            StatusDot(color: DS.StatusColor.ok)
                .accessibilityLabel("图谱在后台运行")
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

/// 侧边栏收起为图标列时底部的紧凑状态入口：保留一键打开知识库或前往补齐配置的能力。
private struct CompactSidebarStatus: View {
    @EnvironmentObject private var model: AppModel
    @State private var hovering = false

    private var ready: Bool { model.binaryURL != nil && model.knowledgeRoot != nil }
    private var missingCLI: Bool { model.binaryURL == nil }

    var body: some View {
        Button {
            if missingCLI {
                model.section = .cli
            } else if ready {
                model.openKnowledgeRoot()
            } else {
                model.section = .settings
            }
        } label: {
            Image(systemName: ready ? "folder.fill" : "exclamationmark.triangle.fill")
                .font(.system(size: 16))
                .foregroundStyle(ready ? Color.accentColor : DS.StatusColor.warn)
                .overlay(alignment: .topTrailing) {
                    StatusDot(color: ready ? DS.StatusColor.ok : DS.StatusColor.warn, size: 6)
                        .offset(x: 4, y: -3)
                }
                .frame(width: 38, height: 34)
                .background(
                    Color.primary.opacity(hovering ? 0.095 : 0.055),
                    in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                )
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(missingCLI ? "未安装 sift · 打开 CLI 页安装" : ready ? "在 Finder 中打开 \(model.knowledgeRoot?.path ?? "")" : "未配置知识库 · 打开设置")
        .accessibilityLabel(missingCLI ? "安装 CLI" : ready ? "打开知识库" : "前往设置")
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


/// 系统 `navigationTitle` 在 macOS 15+ 会作为默认标题项画在工具栏左边，
/// 和我们居中那枚 principal 标题重复；把系统标题项去掉，只留居中标题。
private extension View {
    @ViewBuilder
    func removingSystemToolbarTitle() -> some View {
        if #available(macOS 15.0, *) {
            toolbar(removing: .title)
        } else {
            self
        }
    }
}
