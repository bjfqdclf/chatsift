import SwiftUI

/// 待办行密度：总览页标准密度，菜单栏紧凑密度；两处共用同一套交互与可访问性语义。
enum TodoRowDensity {
    case regular
    case compact

    var titleSize: CGFloat { self == .regular ? 12.5 : 12 }
    var actionHeight: CGFloat { self == .regular ? 26 : 24 }
    var actionIconSize: CGFloat { self == .regular ? 11 : 10 }
}

/// 总览与菜单栏共用的待办行：点击标题只读跳转，左侧一键完成，右侧置顶 / 延期 / 展开详情。
struct TodoItemRow: View {
    let item: TodoOverviewItem
    var density: TodoRowDensity = .regular
    let onOpen: () -> Void
    let onComplete: () -> Void
    let onPin: () -> Void
    let onSnooze: () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var detailsExpanded = false
    @State private var hovering = false

    private var score: TodoScorePresentation { TodoScorePresentation.score(for: item) }

    private var priorityTone: StatusTone {
        switch item.priority {
        case "高": .fail
        case "中": .warn
        case "低": .ok
        default: .neutral
        }
    }

    private var hasDetails: Bool {
        !item.detail.isEmpty || !item.duplicateDays.isEmpty || !item.dueAt.isEmpty
            || !item.expiresAt.isEmpty || item.mentions > 1 || !item.resolutionEvidence.isEmpty
    }

    private var accessibilityText: String {
        var parts = [item.day]
        if item.pinned { parts.append(String(localized: "已置顶", bundle: AppLanguage.currentBundle)) }
        if !item.priority.isEmpty { parts.append(String(localized: "优先级 \(item.priority)", bundle: AppLanguage.currentBundle)) }
        if !item.source.isEmpty { parts.append(String(localized: "来源 \(item.source)", bundle: AppLanguage.currentBundle)) }
        if !item.project.isEmpty { parts.append(String(localized: "项目 \(item.project)", bundle: AppLanguage.currentBundle)) }
        parts.append(String(localized: "重要度 \(score.value)", bundle: AppLanguage.currentBundle))
        if item.mentions > 1 { parts.append(String(localized: "累计出现 \(item.mentions) 天", bundle: AppLanguage.currentBundle)) }
        if item.isExpiringSoon { parts.append(item.status == "needs_confirm" ? String(localized: "待确认", bundle: AppLanguage.currentBundle) : String(localized: "即将到期", bundle: AppLanguage.currentBundle)) }
        parts.append(item.text)
        if !item.duplicateDays.isEmpty { parts.append(String(localized: "另见 \(item.duplicateDays.joined(separator: "、"))", bundle: AppLanguage.currentBundle)) }
        return parts.joined(separator: "，")
    }

    private func toggleDetails() {
        if reduceMotion {
            detailsExpanded.toggle()
        } else {
            withAnimation(.easeOut(duration: 0.15)) { detailsExpanded.toggle() }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: DS.Space.xs) {
                completeButton
                openButton
                if item.isLedgerItem {
                    snoozeButton
                }
                pinButton
                if hasDetails {
                    detailsButton
                }
            }
            if detailsExpanded {
                detailsView
            }
        }
        .padding(.trailing, DS.Space.xs)
        .overlay(alignment: .leading) {
            Capsule()
                .fill(score.tone.color.opacity(0.85))
                .frame(width: 3)
                .padding(.vertical, 3)
        }
        .background {
            if hovering {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .fill(Color.primary.opacity(density == .regular ? 0.035 : 0.06))
                    .padding(.horizontal, DS.Space.xs)
                    .padding(.vertical, 1)
            }
        }
        .onHover { hovering = $0 }
        .contextMenu {
            Button(item.pinned ? "取消置顶" : "置顶这条待办") { onPin() }
            if item.isLedgerItem {
                Button("延期 7 天") { onSnooze() }
            }
            Button("标记为完成") { onComplete() }
            Button("打开原待办") { onOpen() }
        }
    }

    private func metaChip(_ text: String) -> some View {
        Text(text)
            .font(DS.Typo.caption)
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .padding(.horizontal, 5)
            .padding(.vertical, 1.5)
            .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
    }

    private var completeButton: some View {
        Button(action: onComplete) {
            Image(systemName: "circle")
                .font(.system(size: density == .regular ? 14 : 12, weight: .medium))
                .foregroundStyle(.secondary)
                .frame(width: density == .regular ? 26 : 22, height: density.actionHeight)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("标记为完成（点击即完成，5 秒内可撤销；写前备份）")
        .accessibilityLabel("标记完成：\(item.text)")
        .accessibilityHint("立即标记完成并显示 5 秒撤销提示")
    }

    private var openButton: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: DS.Space.sm) {
                VStack(alignment: .leading, spacing: density == .regular ? DS.Space.xs : 2) {
                    metadataLine
                    Text(item.displayText)
                        .font(.system(size: density.titleSize, weight: .medium))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .multilineTextAlignment(.leading)
                }
                Spacer(minLength: DS.Space.sm)
                Image(systemName: "arrow.up.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.tertiary)
                    .padding(.top, 4)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, density == .regular ? 0 : DS.Space.sm)
            .padding(.vertical, density == .regular ? 4 : 5)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("\(item.text)\n原待办：\(item.url.path)")
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilityText)
        .accessibilityHint("打开 \(item.day) 的待办笔记")
    }

    private var metadataLine: some View {
        HStack(spacing: density == .regular ? DS.Space.sm : 5) {
            if item.pinned {
                Image(systemName: "pin.fill")
                    .font(.system(size: 9))
                    .foregroundStyle(DS.StatusColor.warn)
                    .accessibilityHidden(true)
            }
            Text(item.day)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(.secondary)
                .monospacedDigit()
            if !item.priority.isEmpty {
                StatusPill(text: item.priority, tone: priorityTone, symbol: "flag.fill")
                    .accessibilityLabel("优先级 \(item.priority)")
            }
            StatusPill(text: String(localized: "重要度 \(score.value)", bundle: AppLanguage.currentBundle), tone: score.tone, symbol: "gauge.with.dots.needle.67percent")
                .accessibilityLabel("重要度评分 \(score.value)")
            if !item.source.isEmpty {
                metaChip(item.source)
            }
            if !item.project.isEmpty, density == .regular {
                metaChip(String(localized: "项目：\(item.project)", bundle: AppLanguage.currentBundle))
            }
            if item.mentions > 1, density == .regular {
                metaChip(String(localized: "出现 \(item.mentions) 天", bundle: AppLanguage.currentBundle))
            }
            if item.isExpiringSoon {
                StatusPill(
                    text: item.status == "needs_confirm" ? String(localized: "待确认", bundle: AppLanguage.currentBundle) : String(localized: "临期", bundle: AppLanguage.currentBundle),
                    tone: .warn,
                    symbol: "clock.badge.exclamationmark"
                )
            } else if !item.dueAt.isEmpty {
                StatusPill(text: String(localized: "截止 \(item.dueAt)", bundle: AppLanguage.currentBundle), tone: .neutral, symbol: "calendar")
                    .monospacedDigit()
            }
        }
    }

    private var snoozeButton: some View {
        Button(action: onSnooze) {
            Text(density == .regular ? "+7天" : "+7")
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(.secondary)
                .padding(.horizontal, density == .regular ? 6 : 4)
                .padding(.vertical, 4)
                .frame(minHeight: density.actionHeight)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .opacity(hovering ? 1 : 0.55)
        .help("延期 7 天并恢复未完成")
        .accessibilityLabel("延期 7 天：\(item.text)")
    }

    private var pinButton: some View {
        Button(action: onPin) {
            Image(systemName: item.pinned ? "pin.fill" : "pin")
                .font(.system(size: density.actionIconSize, weight: .medium))
                .foregroundStyle(item.pinned ? DS.StatusColor.warn : .secondary)
                .frame(width: density == .regular ? 24 : 20, height: density.actionHeight)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .opacity(hovering || item.pinned ? 1 : 0.55)
        .help(item.pinned ? "取消置顶" : "置顶这条待办")
        .accessibilityLabel(item.pinned ? "取消置顶：\(item.text)" : "置顶：\(item.text)")
    }

    private var detailsButton: some View {
        Button(action: toggleDetails) {
            Image(systemName: detailsExpanded ? "chevron.up" : "chevron.down")
                .font(.system(size: density == .regular ? 10 : 9, weight: .semibold))
                .foregroundStyle(.secondary)
                .frame(width: density == .regular ? 22 : 18, height: density.actionHeight)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(detailsExpanded ? "收起详情" : "展开详情")
        .accessibilityLabel(detailsExpanded ? "收起待办详情" : "展开待办详情")
        .accessibilityAddTraits(detailsExpanded ? .isSelected : [])
    }

    private var detailsView: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            if !item.detail.isEmpty {
                Text(item.detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !item.dueAt.isEmpty || !item.expiresAt.isEmpty {
                HStack(spacing: DS.Space.sm) {
                    if !item.dueAt.isEmpty { Text("截止：\(item.dueAt)") }
                    if !item.expiresAt.isEmpty { Text("有效期至：\(item.expiresAt)") }
                    if let days = item.daysUntilExpiry {
                        Text(days < 0 ? "已超期 \(-days) 天" : "剩余 \(days) 天")
                    }
                }
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .monospacedDigit()
            }
            if !item.duplicateDays.isEmpty {
                Text("另见：\(item.duplicateDays.joined(separator: "、"))")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            if item.mentions > 1 {
                Text("累计出现 \(item.mentions) 天")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            if !item.resolutionEvidence.isEmpty {
                Text("自动判定：\(item.resolutionEvidence)")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.leading, density == .regular ? 30 : 26)
        .padding(.trailing, DS.Space.sm)
        .padding(.bottom, 6)
        .accessibilityElement(children: .combine)
    }
}
