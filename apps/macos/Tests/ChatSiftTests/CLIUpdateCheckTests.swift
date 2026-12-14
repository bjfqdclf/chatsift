import Foundation
import Testing
@testable import ChatSift

/// 拦截 URLSession 请求，让「查最新版本」这条链路能在没有网络时也跑通。
final class StubURLProtocol: URLProtocol {
    nonisolated(unsafe) static var handler: ((URLRequest) -> (HTTPURLResponse, Data))?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let handler = Self.handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.unsupportedURL))
            return
        }
        let (response, data) = handler(request)
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    static func makeSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        return URLSession(configuration: configuration)
    }
}

@Suite(.serialized)
struct CLIUpdateCheckTests {
    @Test func fetchesLatestVersionFromReleaseJSON() async {
        StubURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil
            )!
            return (response, Data(#"{"tag_name":"v2.0.0"}"#.utf8))
        }
        let result = await CLIManager.fetchLatestVersion(session: StubURLProtocol.makeSession())
        #expect(result == .success("2.0.0"))
    }

    @Test func reportsHTTPFailureInsteadOfGuessing() async {
        StubURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 403, httpVersion: nil, headerFields: nil
            )!
            return (response, Data(#"{"message":"rate limited"}"#.utf8))
        }
        let result = await CLIManager.fetchLatestVersion(session: StubURLProtocol.makeSession())
        // 403 不再只丢一个状态码：先说限流，再带上网页兜底也失败的原因。
        guard case let .failure(reason) = result else {
            Issue.record("403 不该被当成成功")
            return
        }
        #expect(reason.contains("403"))
    }

    @Test func treatsClientNewerThanReleaseAsUpToDate() {
        // 客户端 2.0.0 + CLI 1.1.1：只要 1.1.1 就是最新 Release，就不该报警
        #expect(CLIManager.updateState(installed: "1.1.1", latest: "1.1.1") == .upToDate("1.1.1"))
        // 本地开发版本比 Release 还新，也算「已是最新」
        #expect(CLIManager.updateState(installed: "2.0.0", latest: "1.1.1") == .upToDate("1.1.1"))
    }
}
