import SwiftUI

struct LogConsole: View {
    @EnvironmentObject private var model: AppModel
    var minHeight: CGFloat = 160
    var title: String = "运行日志"

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider().opacity(0.4)
            console
        }
        .frame(minHeight: minHeight)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color(nsColor: .textBackgroundColor).opacity(0.55))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.045))
        }
        .clipShape(RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous))
    }

    private var header: some View {
        HStack(spacing: DS.Space.sm) {
            Text(title)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            if !model.logs.isEmpty {
                Text("\(model.logs.count)")
                    .font(DS.Typo.caption)
                    .monospacedDigit()
                    .foregroundStyle(.tertiary)
            }
            Spacer(minLength: DS.Space.sm)
            if model.isRunning {
                Button {
                    model.cancel()
                } label: {
                    Label("中断", systemImage: "stop.circle")
                }
                .buttonStyle(.pressable)
            }
            Button {
                copyAll()
            } label: {
                Image(systemName: "doc.on.doc")
            }
            .buttonStyle(.pressable)
            .help("复制全部")
            Button {
                model.clearLogs()
            } label: {
                Image(systemName: "trash")
            }
            .buttonStyle(.pressable)
            .help("清空")
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
    }

    private var console: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 1) {
                    if model.logs.isEmpty {
                        Text("还没有输出")
                            .font(DS.Typo.mono)
                            .foregroundStyle(.tertiary)
                            .padding(.horizontal, DS.Space.md)
                            .padding(.vertical, DS.Space.md)
                    }
                    ForEach(model.logs) { entry in
                        LogRow(entry: entry)
                            .id(entry.id)
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, DS.Space.md)
                .padding(.vertical, DS.Space.sm)
            }
            .onChange(of: model.logs.count) {
                proxy.scrollTo("bottom", anchor: .bottom)
            }
        }
    }

    private func copyAll() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(model.logs.map(\.text).joined(separator: "\n"), forType: .string)
    }
}

private struct LogRow: View {
    let entry: LogEntry

    var body: some View {
        Text(entry.text)
            .font(DS.Typo.mono)
            .foregroundStyle(color)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .lineSpacing(1.5)
    }

    private var color: Color {
        switch entry.kind {
        case .command: .accentColor
        case .success: .green
        case .failure: .red
        case .notice: .orange
        case .output: .primary
        }
    }
}
