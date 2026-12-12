import SwiftUI
import WebKit

struct GraphView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: 12) {
            HStack(spacing: 8) {
                Button {
                    model.startWiki()
                } label: {
                    Label("启动服务", systemImage: "play.fill")
                }
                .disabled(model.wikiState.isBusy)
                Button {
                    model.stopWiki()
                } label: {
                    Label("停止", systemImage: "stop.fill")
                }
                .disabled(model.wikiState == .stopped)
                Button {
                    model.startWiki()
                } label: {
                    Label("重新加载", systemImage: "arrow.clockwise")
                }
                .disabled(model.wikiState.isBusy)
                Button {
                    model.openWikiInBrowser()
                } label: {
                    Label("浏览器打开", systemImage: "safari")
                }
                .disabled(model.wikiState.url == nil)
                Spacer()
                stateLabel
            }

            Group {
                switch model.wikiState {
                case let .running(url):
                    WikiWebView(url: url)
                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                case .starting:
                    placeholder("正在启动 sift wiki serve…", symbol: "hourglass")
                case .stopped:
                    placeholder("图谱服务未启动。点「启动服务」在本机拉起只读图谱。", symbol: "point.3.connected.trianglepath.dotted")
                case let .failed(message):
                    placeholder(message, symbol: "exclamationmark.triangle")
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            LogConsole(minHeight: 110)
                .frame(height: 140)
        }
        .padding(16)
        .onDisappear { model.stopWiki() }
    }

    @ViewBuilder
    private var stateLabel: some View {
        switch model.wikiState {
        case let .running(url):
            Text(url.absoluteString)
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
        case .starting:
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text("启动中").font(.caption).foregroundStyle(.secondary)
            }
        case .stopped:
            Text("已停止").font(.caption).foregroundStyle(.secondary)
        case let .failed(message):
            Text(message).font(.caption).foregroundStyle(.red).lineLimit(1)
        }
    }

    private func placeholder(_ text: String, symbol: String) -> some View {
        VStack(spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 34))
                .foregroundStyle(.tertiary)
            Text(text)
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: .textBackgroundColor).opacity(0.4))
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
    }
}

struct WikiWebView: NSViewRepresentable {
    let url: URL

    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        let web = WKWebView(frame: .zero, configuration: configuration)
        web.load(URLRequest(url: url))
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        if web.url?.absoluteString != url.absoluteString {
            web.load(URLRequest(url: url))
        }
    }
}
