import SwiftUI
import WebKit

struct GraphView: View {
    @EnvironmentObject private var model: AppModel
    @State private var showLogs = false
    @State private var revision = 0

    var body: some View {
        VStack(spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                if let url = model.wikiState.url {
                    StatusDot(color: DS.StatusColor.ok)
                    Text(url.absoluteString)
                        .font(DS.Typo.mono).foregroundStyle(.secondary)
                        .lineLimit(1).textSelection(.enabled)
                    Spacer()
                    Button { revision += 1 } label: {
                        Label("刷新", systemImage: "arrow.clockwise")
                    }
                    .help("重新加载图谱，不重启服务")
                    Button { model.openWikiInBrowser() } label: {
                        Label("浏览器打开", systemImage: "safari")
                    }
                    Button { model.stopWiki() } label: {
                        Label("停止", systemImage: "stop.fill")
                    }
                } else {
                    CardHeader(String(localized: "知识图谱", bundle: AppLanguage.currentBundle), symbol: "point.3.connected.trianglepath.dotted")
                }
                Button { showLogs.toggle() } label: {
                    Label(showLogs ? "收起日志" : "服务日志", systemImage: "terminal")
                }
            }
            .buttonStyle(.pressable)

            if let url = model.wikiState.url {
                WikiWebView(url: url)
                    .id(revision)
                    .clipShape(RoundedRectangle(cornerRadius: DS.Radius.card))
            } else {
                launchPanel
            }

            if showLogs {
                LogConsole(minHeight: 130, title: String(localized: "图谱服务日志", bundle: AppLanguage.currentBundle), showsProgress: false, source: .wiki)
                    .frame(height: 154)
            }
        }
        .padding(DS.Space.xl)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var launchPanel: some View {
        VStack(spacing: DS.Space.md) {
            if model.wikiState.isBusy {
                ProgressView()
                Text("正在启动图谱…").font(DS.Typo.sectionTitle)
                Button("取消启动") { model.stopWiki() }.buttonStyle(.pressable)
            } else if case let .failed(message) = model.wikiState {
                Image(systemName: "exclamationmark.triangle").font(.largeTitle).foregroundStyle(.orange)
                Text("图谱连接失败").font(DS.Typo.display(21))
                Text(message).foregroundStyle(.secondary).textSelection(.enabled)
                HStack {
                    Button("查看设置") { model.section = .settings }.buttonStyle(.pressable)
                    Button("重试") { model.startWiki() }.buttonStyle(.pressableProminent)
                }
            } else {
                GraphIllustration()
                Text("探索笔记之间的联系").font(DS.Typo.display(23))
                Text("搜索知识点，筛选关联节点，点开节点阅读原文。")
                    .foregroundStyle(.secondary)
                if model.binaryURL == nil {
                    Button("前往设置配置 sift") { model.section = .settings }
                        .buttonStyle(.pressableProminent)
                } else {
                    Button { model.startWiki() } label: {
                        Label("启动图谱", systemImage: "play.fill").padding(.horizontal, DS.Space.sm)
                    }
                    .buttonStyle(.pressableProminent)
                }
                Text("本地只读服务 · 离开图谱页后继续在后台运行，可手动停止")
                    .font(DS.Typo.caption).foregroundStyle(.secondary)
            }
        }
        .multilineTextAlignment(.center)
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background {
            RadialGradient(colors: [.accentColor.opacity(0.09), .clear],
                           center: .center, startRadius: 0, endRadius: 310)
        }
        .cardSurface(padding: 0)
    }
}

private struct GraphIllustration: View {
    var body: some View {
        Canvas { context, _ in
            let nodes = [CGPoint(x: 88, y: 45), CGPoint(x: 41, y: 19), CGPoint(x: 26, y: 64),
                         CGPoint(x: 68, y: 83), CGPoint(x: 123, y: 12), CGPoint(x: 151, y: 52),
                         CGPoint(x: 126, y: 79)]
            let colors: [Color] = [.accentColor, .indigo, .teal, .cyan, .purple, .teal, .indigo]
            var links = Path()
            for (a, b) in [(0,1), (0,2), (0,3), (0,4), (0,5), (0,6), (1,2), (2,3), (4,5), (5,6)] {
                links.move(to: nodes[a])
                links.addLine(to: nodes[b])
            }
            context.stroke(links, with: .color(.accentColor.opacity(0.36)), lineWidth: 1.6)
            for (i, point) in nodes.enumerated() {
                let radius: CGFloat = i == 0 ? 13 : (i.isMultiple(of: 2) ? 5 : 8)
                let rect = CGRect(x: point.x - radius, y: point.y - radius, width: radius * 2, height: radius * 2)
                context.fill(Path(ellipseIn: rect.insetBy(dx: -5, dy: -5)), with: .color(colors[i].opacity(0.15)))
                context.fill(Path(ellipseIn: rect), with: .color(colors[i]))
            }
        }
        .frame(width: 176, height: 96)
        .accessibilityHidden(true)
    }
}

private struct WikiWebView: NSViewRepresentable {
    let url: URL

    func makeNSView(context: Context) -> WKWebView {
        let web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.load(URLRequest(url: url))
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {}
}
