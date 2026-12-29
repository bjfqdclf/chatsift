import SwiftUI

/// 设计令牌：间距、圆角、字体、动效。所有页面只从这里取值。
enum DS {
    enum Space {
        static let xxs: CGFloat = 2
        static let xs: CGFloat = 4
        static let sm: CGFloat = 8
        static let md: CGFloat = 12
        static let lg: CGFloat = 16
        static let xl: CGFloat = 24
        static let xxl: CGFloat = 32
    }

    enum Radius {
        static let control: CGFloat = 7
        static let card: CGFloat = 12
        static let well: CGFloat = 10
    }

    enum Layout {
        /// 全站普通内容页统一最大宽度，切换侧边栏页面时视觉列宽保持一致。
        static let contentMaxWidth: CGFloat = 880
    }

    enum Typo {
        /// 大标题：字距收紧，行高压缩 —— 字号越大越要紧。
        static func display(_ size: CGFloat = 26) -> Font {
            .system(size: size, weight: .semibold)
        }
        static let sectionTitle = Font.system(size: 14, weight: .semibold)
        static let rowTitle = Font.system(size: 13, weight: .medium)
        static let body = Font.system(size: 12.5)
        static let caption = Font.system(size: 12)
        static let mono = Font.system(size: 11.5, design: .monospaced)
    }

    /// 键盘触发的动作一律不动画；其余状态变化用临界阻尼弹簧（无回弹）。
    enum Motion {
        static func state(_ reduceMotion: Bool) -> Animation? {
            reduceMotion ? nil : .spring(response: 0.34, dampingFraction: 1)
        }
    }

    /// 状态色只用于状态点、图标与极浅底色，不用于整块正文。
    enum StatusColor {
        static let ok = Color.green
        static let warn = Color.orange
        static let fail = Color.red
        static let idle = Color.secondary.opacity(0.45)
    }
}

/// 按下即有反馈：立刻缩放，松手回弹 —— 动效只服务反馈，不做装饰。
struct PressableStyle: ButtonStyle {
    var prominent = false

    func makeBody(configuration: Configuration) -> some View {
        Content(configuration: configuration, prominent: prominent)
    }

    private struct Content: View {
        let configuration: Configuration
        let prominent: Bool
        @Environment(\.isEnabled) private var isEnabled
        @Environment(\.accessibilityReduceMotion) private var reduceMotion
        @State private var hovering = false

        var body: some View {
            configuration.label
                .font(.system(size: 12.5, weight: prominent ? .semibold : .medium))
                .foregroundStyle(prominent ? Color.white : Color.primary)
                .padding(.horizontal, prominent ? 13 : 10)
                .padding(.vertical, prominent ? 6.5 : 5)
                .background(background)
                .opacity(isEnabled ? 1 : 0.45)
                .contentShape(Rectangle())
                .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
                .onHover { hovering = $0 }
        }

        @ViewBuilder
        private var background: some View {
            let shape = RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
            if prominent {
                shape.fill(Color.accentColor)
                    .brightness(configuration.isPressed ? -0.06 : (hovering ? 0.04 : 0))
            } else {
                shape.fill(Color.primary.opacity(configuration.isPressed ? 0.13 : (hovering ? 0.095 : 0.055)))
                    .overlay {
                        shape.strokeBorder(Color.primary.opacity(hovering ? 0.12 : 0.06))
                    }
            }
        }
    }
}

extension ButtonStyle where Self == PressableStyle {
    static var pressable: PressableStyle { PressableStyle() }
    static var pressableProminent: PressableStyle { PressableStyle(prominent: true) }
}

/// 卡片：柔和阴影 + 极轻描边，不用重边框分层。
struct CardSurface: ViewModifier {
    var padding: CGFloat = DS.Space.lg

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                    .fill(Color(nsColor: .controlBackgroundColor).opacity(0.88))
                    .shadow(color: .black.opacity(0.04), radius: 5, y: 2)
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08))
            }
    }
}

extension View {
    func cardSurface(padding: CGFloat = DS.Space.lg) -> some View {
        modifier(CardSurface(padding: padding))
    }


}

/// 分区标题：小而稳，靠留白而不是线来分隔。
struct CardHeader: View {
    let title: String
    var symbol: String?
    var trailing: AnyView?

    init(_ title: String, symbol: String? = nil, trailing: AnyView? = nil) {
        self.title = title
        self.symbol = symbol
        self.trailing = trailing
    }

    var body: some View {
        HStack(spacing: DS.Space.sm) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.tint)
            }
            Text(title)
                .font(DS.Typo.sectionTitle)
                .tracking(-0.1)
            Spacer(minLength: DS.Space.sm)
            if let trailing { trailing }
        }
    }
}

/// 状态点：颜色只表达状态，文字保持中性。
struct StatusDot: View {
    var color: Color
    var size: CGFloat = 7

    var body: some View {
        Circle()
            .fill(color)
            .frame(width: size, height: size)
            .overlay {
                Circle().strokeBorder(Color.black.opacity(0.08))
            }
    }
}


/// 语义色调：图标 / 状态点 / 浅底色使用颜色，文字保持可读性对比。
enum StatusTone {
    case ok
    case warn
    case fail
    case info
    case neutral

    var color: Color {
        switch self {
        case .ok: DS.StatusColor.ok
        case .warn: DS.StatusColor.warn
        case .fail: DS.StatusColor.fail
        case .info: Color.accentColor
        case .neutral: Color.secondary
        }
    }

    init(_ tone: ExitStatusTone) {
        switch tone {
        case .ok: self = .ok
        case .warn: self = .warn
        case .fail: self = .fail
        case .neutral: self = .neutral
        }
    }
}

/// 彩色状态标签：小圆点 / 图标 + 中性文字 + 浅色胶囊底。
struct StatusPill: View {
    let text: String
    var tone: StatusTone = .neutral
    var symbol: String?

    var body: some View {
        HStack(spacing: 4) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(tone.color)
                    .accessibilityHidden(true)
            } else {
                StatusDot(color: tone.color, size: 6)
                    .accessibilityHidden(true)
            }
            Text(text)
                .font(DS.Typo.caption)
                .foregroundStyle(.primary)
                .lineLimit(1)
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 2)
        .background(tone.color.opacity(0.12), in: Capsule())
        .overlay {
            Capsule().strokeBorder(tone.color.opacity(0.22))
        }
        .accessibilityElement(children: .combine)
    }
}

/// 行内状态说明：用于日志、列表行与表单摘要。
struct StatusInlineLabel: View {
    let text: String
    var tone: StatusTone = .neutral
    var symbol: String?

    var body: some View {
        HStack(spacing: 5) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(tone.color)
                    .accessibilityHidden(true)
            } else {
                StatusDot(color: tone.color, size: 6)
                    .accessibilityHidden(true)
            }
            Text(text)
                .lineLimit(1)
        }
        .accessibilityElement(children: .combine)
    }
}

/// 列表行悬浮高亮：指针设备上才有意义，且只改背景不改布局。
struct HoverRow: ViewModifier {
    @State private var hovering = false
    var radius: CGFloat = DS.Radius.control

    func body(content: Content) -> some View {
        content
            .padding(.horizontal, DS.Space.sm)
            .padding(.vertical, DS.Space.sm)
            .background {
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .fill(Color.primary.opacity(hovering ? 0.045 : 0))
            }
            .animation(.easeOut(duration: 0.12), value: hovering)
            .onHover { hovering = $0 }
    }
}

extension View {
    func hoverRow(radius: CGFloat = DS.Radius.control) -> some View {
        modifier(HoverRow(radius: radius))
    }
}

/// 空状态：靠排版和留白，而不是大图标堆叠。
struct EmptyState: View {
    let title: String
    var detail: String?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            Text(title)
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
            if let detail {
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, DS.Space.md)
    }
}

/// 带即时「已复制」反馈的复制按钮：点击后短暂切换为绿色对勾，避免静默复制。
struct CopyButton: View {
    var help: String = String(localized: "复制", bundle: AppLanguage.currentBundle)
    var disabled: Bool = false
    let action: () -> Void

    @State private var copied = false
    @State private var resetTask: Task<Void, Never>?

    var body: some View {
        Button {
            action()
            copied = true
            resetTask?.cancel()
            resetTask = Task {
                try? await Task.sleep(for: .seconds(1.5))
                guard !Task.isCancelled else { return }
                copied = false
            }
        } label: {
            Image(systemName: copied ? "checkmark" : "doc.on.doc")
                .foregroundStyle(copied ? DS.StatusColor.ok : Color.primary)
                .frame(width: 14, height: 14)
        }
        .buttonStyle(.pressable)
        .disabled(disabled)
        .help(copied ? String(localized: "已复制到剪贴板", bundle: AppLanguage.currentBundle) : help)
        .accessibilityLabel(copied ? String(localized: "已复制", bundle: AppLanguage.currentBundle) : help)
        .onDisappear { resetTask?.cancel() }
    }
}

/// 页面顶部胶囊分段切换：统一替代原生 segmented Picker，展示图标、对称等宽与顺滑滑动高亮。
struct CapsuleTabPicker<Selection: Hashable & Identifiable>: View {
    @Binding var selection: Selection
    let options: [Selection]
    let accessibilityLabel: String
    let title: (Selection) -> String
    let symbol: (Selection) -> String
    var dotColor: (Selection) -> Color? = { _ in nil }

    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var indicatorNamespace
    @State private var hoveredOption: Selection?

    private var switchAnimation: Animation? {
        reduceMotion ? nil : .spring(response: 0.28, dampingFraction: 0.86)
    }

    var body: some View {
        EqualWidthHStack(spacing: 2, minItemWidth: 108) {
            ForEach(options) { option in
                segment(for: option)
            }
        }
        .padding(3)
        .background {
            Capsule()
                .fill(colorScheme == .dark ? Color.white.opacity(0.06) : Color.black.opacity(0.05))
        }
        .overlay {
            Capsule()
                .strokeBorder(
                    colorScheme == .dark ? Color.white.opacity(0.075) : Color.black.opacity(0.055),
                    lineWidth: 1
                )
        }
        .fixedSize(horizontal: true, vertical: false)
        .animation(switchAnimation, value: selection)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(accessibilityLabel)
    }

    private func segment(for option: Selection) -> some View {
        let isSelected = selection == option
        let isHovered = hoveredOption == option && !isSelected
        let labelTitle = title(option)
        let statusDot = dotColor(option)

        return Button {
            guard selection != option else { return }
            withAnimation(switchAnimation) {
                selection = option
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: symbol(option))
                    .font(.system(size: 12, weight: isSelected ? .semibold : .medium))
                    .foregroundStyle(
                        isSelected
                            ? Color.accentColor
                            : (isHovered ? Color.primary.opacity(0.82) : Color.secondary)
                    )
                    .accessibilityHidden(true)

                ZStack {
                    Text(labelTitle)
                        .font(.system(size: 12.5, weight: .semibold))
                        .lineLimit(1)
                        .hidden()
                    Text(labelTitle)
                        .font(.system(size: 12.5, weight: isSelected ? .semibold : .medium))
                        .foregroundStyle(
                            isSelected
                                ? Color.primary
                                : (isHovered ? Color.primary.opacity(0.86) : Color.secondary)
                        )
                        .lineLimit(1)
                }

                if let statusDot {
                    StatusDot(color: statusDot, size: 5.5)
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6.5)
            .frame(maxWidth: .infinity)
            .background {
                if isSelected {
                    Capsule()
                        .fill(
                            colorScheme == .dark
                                ? Color.white.opacity(0.13)
                                : Color(nsColor: .controlBackgroundColor)
                        )
                        .overlay {
                            Capsule().strokeBorder(
                                colorScheme == .dark
                                    ? Color.white.opacity(0.12)
                                    : Color.black.opacity(0.06),
                                lineWidth: 0.75
                            )
                        }
                        .shadow(
                            color: .black.opacity(colorScheme == .dark ? 0.28 : 0.08),
                            radius: colorScheme == .dark ? 3 : 3,
                            y: 1
                        )
                        .shadow(
                            color: .black.opacity(colorScheme == .dark ? 0 : 0.03),
                            radius: 0.5,
                            y: 0.5
                        )
                        .matchedGeometryEffect(id: "capsule-tab-indicator", in: indicatorNamespace)
                } else if isHovered {
                    Capsule()
                        .fill(colorScheme == .dark ? Color.white.opacity(0.055) : Color.black.opacity(0.04))
                }
            }
            .contentShape(Capsule())
        }
        .buttonStyle(CapsuleSegmentButtonStyle())
        .onHover { hovering in
            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.12)) {
                if hovering {
                    hoveredOption = option
                } else if hoveredOption == option {
                    hoveredOption = nil
                }
            }
        }
        .accessibilityLabel(labelTitle)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

private struct CapsuleSegmentButtonStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.975 : 1)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.11), value: configuration.isPressed)
    }
}

/// 让所有子项共享最大自然宽度的水平布局，适合分段胶囊等对称控件。
private struct EqualWidthHStack: Layout {
    var spacing: CGFloat = 2
    var minItemWidth: CGFloat = 108

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard !subviews.isEmpty else { return .zero }
        let sizes = subviews.map { $0.sizeThatFits(.unspecified) }
        let maxWidth = max(minItemWidth, sizes.map(\.width).max() ?? 0)
        let maxHeight = sizes.map(\.height).max() ?? 0
        let totalWidth = maxWidth * CGFloat(subviews.count) + spacing * CGFloat(max(0, subviews.count - 1))
        let fittedWidth = proposal.width.map { min(totalWidth, $0) } ?? totalWidth
        return CGSize(width: fittedWidth, height: maxHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard !subviews.isEmpty else { return }
        let totalSpacing = spacing * CGFloat(max(0, subviews.count - 1))
        let itemWidth = max(0, bounds.width - totalSpacing) / CGFloat(subviews.count)
        let itemProposal = ProposedViewSize(width: itemWidth, height: bounds.height)
        var x = bounds.minX
        for subview in subviews {
            subview.place(
                at: CGPoint(x: x + itemWidth / 2, y: bounds.midY),
                anchor: .center,
                proposal: itemProposal
            )
            x += itemWidth + spacing
        }
    }
}
