import SwiftUI
import WebKit

struct GraphView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: DS.Space.md) {
            controlBar
            content
            LogConsole(minHeight: 110, title: "服务输出")
                .frame(height: 128)
        }
        .padding(.horizontal, DS.Space.lg)
        .padding(.vertical, DS.Space.lg)
        .onDisappear { model.stopWiki() }
    }

    private var controlBar: some View {
        HStack(spacing: DS.Space.sm) {
            Button {
                model.startWiki()
            } label: {
                Label(model.wikiState == .stopped ? "启动服务" : "重新加载", systemImage: "play.fill")
            }
            .buttonStyle(.pressableProminent)
            .disabled(model.wikiState.isBusy)

            Button {
                model.stopWiki()
            } label: {
                Label("停止", systemImage: "stop.fill")
            }
            .buttonStyle(.pressable)
            .disabled(model.wikiState == .stopped)

            Button {
                model.openWikiInBrowser()
            } label: {
                Label("浏览器打开", systemImage: "safari")
            }
            .buttonStyle(.pressable)
            .disabled(model.wikiState.url == nil)

            Spacer(minLength: DS.Space.sm)
            stateLabel
        }
    }

    @ViewBuilder
    private var stateLabel: some View {
        switch model.wikiState {
        case let .running(url):
            HStack(spacing: DS.Space.xs) {
                StatusDot(color: DS.StatusColor.ok, size: 6)
                Text(url.absoluteString)
                    .font(DS.Typo.mono)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
        case .starting:
            HStack(spacing: DS.Space.sm) {
                ProgressView().controlSize(.small)
                Text("启动中")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        case .stopped:
            Text("未启动")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
        case let .failed(message):
            HStack(spacing: DS.Space.xs) {
                StatusDot(color: DS.StatusColor.fail, size: 6)
                Text(message)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
    }

    @ViewBuilder
    private var content: some View {
        switch model.wikiState {
        case let .running(url):
            WikiWebView(url: url)
                .clipShape(RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous))
        case .starting:
            placeholder("正在启动 sift wiki serve…")
        case .stopped:
            placeholder("图谱还没启动。它只读，不会改你的笔记。")
        case let .failed(message):
            placeholder(message)
        }
    }

    private func placeholder(_ text: String) -> some View {
        VStack(spacing: DS.Space.md) {
            Image(systemName: "point.3.connected.trianglepath.dotted")
                .font(.system(size: 26, weight: .light))
                .foregroundStyle(.quaternary)
            Text(text)
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color(nsColor: .textBackgroundColor).opacity(0.4))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.045))
        }
    }
}

struct WikiWebView: NSViewRepresentable {
    let url: URL

    func makeNSView(context: Context) -> WKWebView {
        let web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.load(URLRequest(url: url))
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        if web.url?.absoluteString != url.absoluteString {
            web.load(URLRequest(url: url))
        }
    }
}
