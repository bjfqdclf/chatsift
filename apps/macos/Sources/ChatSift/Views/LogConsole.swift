import SwiftUI

struct LogConsole: View {
    @EnvironmentObject private var model: AppModel
    var minHeight: CGFloat = 200

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text("运行日志")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                if model.isRunning {
                    Button {
                        model.cancel()
                    } label: {
                        Label("中断", systemImage: "stop.circle")
                    }
                    .buttonStyle(.borderless)
                    .controlSize(.small)
                }
                Button {
                    copyAll()
                } label: {
                    Image(systemName: "doc.on.doc")
                }
                .buttonStyle(.borderless)
                .controlSize(.small)
                .help("复制全部日志")
                Button {
                    model.clearLogs()
                } label: {
                    Image(systemName: "trash")
                }
                .buttonStyle(.borderless)
                .controlSize(.small)
                .help("清空日志")
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 7)

            Divider()

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 2) {
                        if model.logs.isEmpty {
                            Text("还没有输出。跑一条命令试试。")
                                .font(.system(.caption, design: .monospaced))
                                .foregroundStyle(.tertiary)
                                .padding(12)
                        }
                        ForEach(model.logs) { entry in
                            LogRow(entry: entry)
                                .id(entry.id)
                        }
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                }
                .onChange(of: model.logs.count) {
                    withAnimation(.linear(duration: 0.1)) {
                        proxy.scrollTo("bottom", anchor: .bottom)
                    }
                }
            }
        }
        .frame(minHeight: minHeight)
        .background(Color(nsColor: .textBackgroundColor).opacity(0.55))
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.08))
        }
    }

    private func copyAll() {
        let text = model.logs.map(\.text).joined(separator: "\n")
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }
}

private struct LogRow: View {
    let entry: LogEntry

    var body: some View {
        Text(entry.text)
            .font(.system(size: 11.5, design: .monospaced))
            .foregroundStyle(color)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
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
