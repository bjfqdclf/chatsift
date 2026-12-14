import SwiftUI

/// 侧边栏收起后留在左侧的图标列：只显示图标，点击直接切换页面。
struct SidebarRail: View {
    var body: some View {
        VStack(spacing: 0) {
            VStack(spacing: DS.Space.xs) {
                ForEach(AppSection.workspace, id: \.self) { section in
                    RailButton(section: section)
                }
            }
            Divider()
                .padding(.horizontal, DS.Space.md)
                .padding(.vertical, DS.Space.sm)
            VStack(spacing: DS.Space.xs) {
                ForEach(AppSection.maintenance, id: \.self) { section in
                    RailButton(section: section)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, DS.Space.sm)
        .frame(width: 52)
        .frame(maxHeight: .infinity)
        .background(.ultraThinMaterial)
        .overlay(alignment: .trailing) {
            Rectangle()
                .fill(Color.primary.opacity(0.09))
                .frame(width: 1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("导航")
    }
}

private struct RailButton: View {
    @EnvironmentObject private var model: AppModel
    let section: AppSection
    @State private var hovering = false

    private var selected: Bool { model.section == section }
    private var busy: Bool {
        (section == .activity && model.isRunning) || (section == .graph && model.wikiState.isBusy)
    }
    private var missingCLI: Bool { section == .cli && model.binaryURL == nil }

    var body: some View {
        Button {
            model.section = section
        } label: {
            ZStack {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .fill(selected
                          ? Color.accentColor.opacity(0.14)
                          : Color.primary.opacity(hovering ? 0.06 : 0))
                Image(systemName: section.symbol)
                    .font(.system(size: 15, weight: selected ? .semibold : .medium))
                    .symbolVariant(selected ? .fill : .none)
                    .foregroundStyle(selected
                                     ? Color.accentColor
                                     : Color.primary.opacity(hovering ? 0.92 : 0.72))
            }
            .frame(width: 36, height: 34)
            .overlay(alignment: .bottomTrailing) {
                if busy {
                    ProgressView()
                        .controlSize(.mini)
                        .offset(x: 1, y: 1)
                } else if missingCLI {
                    StatusDot(color: DS.StatusColor.warn, size: 6)
                        .padding(4)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help("\(section.title)（\(section.shortcutHint)）")
        .accessibilityLabel(section.title)
        .accessibilityAddTraits(selected ? [.isSelected] : [])
    }
}
