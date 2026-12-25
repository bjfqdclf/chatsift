import SwiftUI

struct DoctorView: View {
    @EnvironmentObject private var model: AppModel
    @State private var filter: DoctorCheck.Level?
    @State private var showLogs = false

    private let levels: [DoctorCheck.Level] = [.fail, .warn, .ok]

    private var checking: Bool { model.progress?.command == "doctor" }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                header
                DisclosureGroup(isExpanded: $showLogs) {
                    LogConsole(minHeight: 220, showsProgress: false)
                        .frame(height: 240)
                        .padding(.top, DS.Space.md)
                } label: {
                    HStack {
                        Label("运行日志", systemImage: "text.alignleft")
                            .font(DS.Typo.sectionTitle)
                        Spacer()
                    }
                    .contentShape(Rectangle())
                    .onTapGesture { showLogs.toggle() }
                }
                .cardSurface()
                if model.doctorChecks.isEmpty {
                    emptyResults
                } else {
                    results
                }
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .onChange(of: checking) { _, active in
            if active { filter = nil }
        }
    }

    private var header: some View {
        HStack(spacing: DS.Space.lg) {
            Image(systemName: "stethoscope")
                .font(.system(size: 23, weight: .medium))
                .foregroundStyle(.tint)
                .frame(width: 48, height: 48)
                .background(Color.accentColor.opacity(0.13), in: RoundedRectangle(cornerRadius: DS.Radius.well))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("环境体检").font(DS.Typo.display(22))
                Text("检查知识库、Agent、Hook、Skill 和模型配置。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if checking {
                ProgressView().controlSize(.small)
                Button(model.isCancelling ? "中断中…" : "中断体检") { model.cancel() }
                    .buttonStyle(.pressable)
                    .disabled(model.isCancelling)
            } else if model.binaryURL == nil {
                Button("去设置") { model.section = .settings }
                    .buttonStyle(.pressableProminent)
            } else {
                Button {
                    filter = nil
                    model.doctor()
                } label: {
                    Label(model.doctorChecks.isEmpty ? "开始体检" : "重新体检", systemImage: "play.fill")
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.isRunning)
                .help(model.isRunning ? "等待当前任务结束" : "运行只读体检")
            }
            toolsMenu
        }
        .cardSurface()
    }

    private var toolsMenu: some View {
        Menu {
            Button("Wiki 体检") {
                showLogs = true
                model.wikiLint()
            }
            Divider()
            Button("Agent 集成…") { model.section = .integrations }
        } label: {
            Label("更多体检操作", systemImage: "ellipsis.circle")
                .labelStyle(.iconOnly)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(model.isRunning || model.binaryURL == nil)
        .help("Wiki 体检与 Agent 集成")
    }

    private var emptyResults: some View {
        let latest = model.history.first { $0.command == "doctor" }
        return EmptyState(
            title: checking ? "正在检查…" : "暂无体检结果",
            detail: model.binaryURL == nil ? "在设置中指定 sift 路径后即可开始体检。"
                : latest == nil || checking ? "体检结果会在这里按失败、提醒和通过显示。"
                : "最近一次体检没有返回检查项，可展开运行日志查看详情。"
        )
        .cardSurface()
    }

    private var results: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.md) {
                ForEach(levels, id: \.self) { level in
                    filterTile(level, count: model.doctorChecks.filter { $0.level == level }.count)
                }
            }
            HStack {
                CardHeader("检查结果", symbol: "list.bullet.clipboard")
                if checking {
                    Text("检查中…").font(DS.Typo.caption).foregroundStyle(.secondary)
                } else if let latest = model.history.first(where: { $0.command == "doctor" }), latest.cancelled {
                    Text("体检已中断").font(DS.Typo.caption).foregroundStyle(.secondary)
                }
                if filter != nil {
                    Button("显示全部") { filter = nil }.buttonStyle(.pressable)
                }
            }
            ForEach(filter.map { [$0] } ?? levels, id: \.self) { level in
                let checks = model.doctorChecks.filter { $0.level == level }
                if !checks.isEmpty {
                    checkGroup(level, checks: checks)
                }
            }
        }
    }

    private func filterTile(_ level: DoctorCheck.Level, count: Int) -> some View {
        let selected = filter == level
        return DoctorFilterTile(
            symbol: symbol(level),
            label: label(level),
            color: color(level),
            count: count,
            selected: selected
        ) {
            filter = selected ? nil : level
        }
    }

    private func checkGroup(_ level: DoctorCheck.Level, checks: [DoctorCheck]) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            Label(label(level), systemImage: symbol(level))
                .font(DS.Typo.sectionTitle)
                .foregroundStyle(color(level))
            ForEach(checks) { check in
                if check.id != checks.first?.id {
                    Divider().opacity(0.5)
                }
                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    Text(check.title).font(DS.Typo.rowTitle)
                    if !check.detail.isEmpty {
                        Text(check.detail)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                }
                .padding(.vertical, DS.Space.xs)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .cardSurface()
    }

    private func label(_ level: DoctorCheck.Level) -> String {
        switch level {
        case .fail: "失败"
        case .warn: "提醒"
        case .ok: "通过"
        }
    }

    private func color(_ level: DoctorCheck.Level) -> Color {
        switch level {
        case .fail: DS.StatusColor.fail
        case .warn: DS.StatusColor.warn
        case .ok: DS.StatusColor.ok
        }
    }

    private func symbol(_ level: DoctorCheck.Level) -> String {
        switch level {
        case .fail: "xmark.octagon"
        case .warn: "exclamationmark.triangle"
        case .ok: "checkmark.circle"
        }
    }
}

private struct DoctorFilterTile: View {
    let symbol: String
    let label: String
    let color: Color
    let count: Int
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: DS.Space.md) {
                Image(systemName: symbol)
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(color)
                    .accessibilityHidden(true)
                Text(label).font(DS.Typo.rowTitle)
                Spacer(minLength: DS.Space.sm)
                Text(count, format: .number)
                    .font(DS.Typo.display(20))
                    .monospacedDigit()
            }
            .padding(DS.Space.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                color.opacity(selected ? 0.18 : (hovering && count > 0 ? 0.12 : 0.075)),
                in: RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
            )
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                    .strokeBorder(
                        color.opacity(selected ? 0.55 : (hovering && count > 0 ? 0.25 : 0.10)),
                        lineWidth: selected ? 1.25 : 1
                    )
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(count == 0)
        .opacity(count == 0 ? 0.55 : 1)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .help(selected ? "清除筛选" : "仅显示\(label)项")
    }
}
